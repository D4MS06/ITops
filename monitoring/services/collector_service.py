import asyncio
import hashlib
import json
import ipaddress
import logging
import time
import uuid
from typing import Annotated, Literal

from pydantic import Field, model_validator

from monitoring.config.settings import _secrets_store
from monitoring.config.settings_secrets import (
    read_credential_fields,
    store_credential_fields,
)
from monitoring.config.secrets_vault import default_secrets_directory
from monitoring.services.module_views import tile_config
from monitoring.services.snmp_collector import (
    Contract,
    Overrides,
    Profile,
    destination,
    poll,
)
from monitoring.storage.collector_store import (
    CollectorStore,
    collector_assignment,
    os_key,
)
from monitoring.services.module_permissions import custom_service_module_code
from monitoring.services.automation_engine import threshold_transition

Code = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class Access(Contract):
    code: Code
    networks: list[str] = Field(default_factory=list, max_length=32)
    version: Literal["v3", "v2c"] = "v3"
    auth_protocol: Literal["sha256", "sha1"] | None = None
    username: str = Field(default="", max_length=32)
    auth: str = Field(default="", max_length=255, repr=False)
    privacy: str = Field(default="", max_length=255, repr=False)
    community: str = Field(default="", max_length=255, repr=False)

    def approved_destination(self, approved_ip):
        # Without a CIDR filter, scope this read to the single approved host.
        return destination(approved_ip, self.networks or [approved_ip])

    @model_validator(mode="after")
    def check(self):
        for network in self.networks:
            if ipaddress.ip_network(network).prefixlen == 0:
                raise ValueError
        if self.version == "v3":
            if (
                not self.username.strip()
                or min(len(self.auth), len(self.privacy)) < 8
                or self.community
            ):
                raise ValueError
        elif (
            self.auth_protocol is not None
            or not self.community
            or self.username
            or self.auth
            or self.privacy
        ):
            raise ValueError
        return self


class Condition(Contract):
    field: Code
    op: Literal["eq", "in"]
    value: str | list[str]

    def matches(self, values):
        actual = values.get(self.field)
        choices = self.value if isinstance(self.value, list) else [self.value]
        return actual is not None and str(actual).strip().casefold() in {
            c.strip().casefold() for c in choices
        }


class OsRule(Overrides):
    module: Code
    os_name: str = Field(min_length=1, max_length=128)
    profile_id: Code
    enabled: bool = True


class DeviceMode(Contract):
    module: Code
    record_id: str = Field(min_length=1, max_length=128)
    disabled: bool
    approved_ip: str | None = None
    os_name: str | None = None


class Binding(Overrides):
    os_name: str | None = Field(default=None, min_length=1, max_length=128)
    owner: str = ""
    generation: str = ""
    code: Code
    source: Literal["custom", "device"]
    module: Code
    record_id: str = Field(min_length=1, max_length=128)
    profile_id: Code
    address_field: Code = "ip"
    approved_ip: str
    enabled: bool = False
    group: Code | None = None
    priority: int = Field(default=10, ge=0)
    condition: Condition | None = None
    mappings: dict[Code, Code] = Field(default_factory=dict)
    modes: dict[Code, Literal["dynamic", "fill", "sync", "review", "managed"]] = Field(
        default_factory=dict
    )

    @property
    def subject(self):
        return self.owner


class Defaults(Overrides):
    interval_s: int = Field(default=900, ge=30, le=86400)
    port: int = Field(default=161, ge=1, le=65535)
    timeout_s: int = Field(default=3, ge=1, le=10)
    retries: int = Field(default=1, ge=0, le=3)
    history: bool = False
    retention_days: int = Field(default=30, ge=1, le=365)


class Configuration(Contract):
    defaults: Defaults = Field(default_factory=Defaults)
    synology_initialized: bool = False
    disabled_devices: dict[Code, list[str]] = Field(default_factory=dict)

    def excluded(self, b):
        if b.source != "device":
            return False
        if b.record_id in self.disabled_devices.get(b.module, []):
            return True
        rule = self.os_rule(b.module, b.os_name) if b.os_name else None
        return bool(b.os_name and (not rule or not rule.enabled))

    @classmethod
    def load(cls, data):
        from monitoring.services.collector_profiles import synology

        cfg = cls.model_validate(data)
        # Preserve resolved vault references from earlier profile-based configurations.
        legacy = {p.code: p.credential_id for p in cfg.profiles if p.credential_id}
        if legacy:
            for rule in cfg.os_rules:
                if not rule.credential_id:
                    rule.credential_id = legacy.get(rule.profile_id)
            for binding in cfg.bindings:
                if not binding.os_name and not binding.credential_id:
                    binding.credential_id = legacy.get(binding.profile_id)
            for profile in cfg.profiles:
                profile.credential_id = None
        if not cfg.synology_initialized:
            if len(cfg.profiles) < 128 and not any(
                p.code == "synology_dsm" for p in cfg.profiles
            ):
                cfg.profiles.append(synology())
            cfg.synology_initialized = True
        return cfg

    os_rules: list[OsRule] = Field(default_factory=list, max_length=500)

    def os_rule(self, module, label):
        return next(
            (
                r
                for r in self.os_rules
                if r.module == module and os_key(r.os_name) == os_key(label)
            ),
            None,
        )

    def effective(self, b):
        rule = self.os_rule(b.module, b.os_name) if b.os_name else None
        if b.os_name and (
            not rule or b.source != "device" or rule.profile_id != b.profile_id
        ):
            raise ValueError("Affectation OS invalide")
        profile = next((p for p in self.profiles if p.code == b.profile_id), None)
        if profile is None:
            raise ValueError("Profil de collecte introuvable")
        values = {
            key: next(
                (
                    v
                    for v in (
                        getattr(b, key),
                        getattr(rule, key, None),
                        getattr(profile, key),
                        getattr(self.defaults, key),
                    )
                    if v is not None
                ),
                None,
            )
            for key in Overrides.model_fields
        }
        if not values["credential_id"]:
            raise ValueError("Identifiants manquants")
        metrics = [
            m.model_copy(update={"interval_s": m.interval_s or values["interval_s"]})
            for m in profile.metrics
            if m.enabled
        ]
        return b.model_copy(update=values), profile.model_copy(
            update={"metrics": metrics}
        )

    profiles: list[Profile] = Field(default_factory=list, max_length=128)
    bindings: list[Binding] = Field(default_factory=list, max_length=500)
    credential_labels: dict[Code, str] = Field(default_factory=dict)
    credentials: dict[Code, str] = Field(default_factory=dict)
    technical_accounts: dict[Code, str] = Field(default_factory=dict)
    paused: bool = True

    @model_validator(mode="after")
    def validate_references(self):
        if (
            self.technical_accounts.keys() - self.credentials.keys()
            or len(set(self.technical_accounts.values()))
            != len(self.technical_accounts)
            or not all(self.technical_accounts.values())
        ):
            raise ValueError("Compte technique invalide")
        profiles = {p.code: p for p in self.profiles}
        if len(profiles) != len(self.profiles) or len(
            {b.code for b in self.bindings}
        ) != len(self.bindings):
            raise ValueError
        seen = set()
        for rule in self.os_rules:
            key = rule.module, os_key(rule.os_name)
            if not key[1] or key in seen or rule.profile_id not in profiles:
                raise ValueError("Règle OS invalide")
            seen.add(key)
        for level in [self.defaults, *self.profiles, *self.os_rules]:
            if level.credential_id and level.credential_id not in self.credentials:
                raise ValueError("Identifiants inconnus")
        writers = {}
        priorities = set()
        fallbacks = set()
        inputs = {(b.source, b.module, b.address_field) for b in self.bindings}
        inputs.update(
            (b.source, b.module, b.condition.field)
            for b in self.bindings
            if b.condition
        )
        for b in self.bindings:
            group = (b.source, b.module, b.record_id, b.group or b.code)
            if (*group, b.priority) in priorities:
                raise ValueError
            priorities.add((*group, b.priority))
            if not b.condition:
                if group in fallbacks:
                    raise ValueError
                fallbacks.add(group)
            elif (b.condition.op == "in") != isinstance(b.condition.value, list):
                raise ValueError
            if (
                b.profile_id not in profiles
                or self.effective(b)[0].credential_id not in self.credentials
            ):
                raise ValueError
            if b.mappings.keys() - {m.key for m in profiles[b.profile_id].metrics}:
                raise ValueError
            if len(set(b.mappings.values())) != len(b.mappings):
                raise ValueError
            if b.modes.keys() - b.mappings.keys():
                raise ValueError
            for name, mode in b.modes.items():
                if mode == "dynamic":
                    continue
                if mode == "managed" and (b.condition or b.group):
                    raise ValueError("Une affectation gérée doit être indépendante.")
                field = b.mappings[name]
                metric = next(
                    m for m in profiles[b.profile_id].metrics if m.key == name
                )
                if (
                    (b.source, b.module, field) in inputs
                    or not metric.enabled
                    or metric.kind != "scalar"
                    or field.lower()
                    in {
                        "ip",
                        "id",
                        "login",
                        "password",
                        "device_login",
                        "device_password",
                        "web_direct_no_proxy",
                        "status",
                        "ad_object_guid",
                    }
                ):
                    raise ValueError
                target = (b.source, b.module, b.record_id, field)
                if b.enabled and target in writers and writers[target] != group:
                    raise ValueError
                if b.enabled:
                    writers[target] = group
            ipaddress.ip_address(b.approved_ip)
        return self


class Conflict(Exception):
    pass


class Busy(Exception):
    pass


def record_fingerprint(binding, original):
    fields = (
        original.get("values" if binding.source == "custom" else "custom_data") or {}
    )
    relevant = {k: fields.get(k) for k in binding.mappings.values()}
    relevant["__updated"] = original.get("updated_at")
    return hashlib.sha256(
        json.dumps(relevant, sort_keys=True, default=str).encode()
    ).hexdigest()


class Collector:
    def __init__(self, logs, vault=None, driver=poll, write=None, device_reader=None):
        self.logs = logs
        self.store = CollectorStore(logs)
        # Collector references have never existed in the legacy OS keyring.
        self.secrets = _secrets_store(
            vault=vault, legacy=False, vault_directory=default_secrets_directory()
        )
        self.driver = driver
        self.write = write
        self.device_reader = device_reader
        self.inflight = {}
        self.jobs = {}
        self.slots = asyncio.Semaphore(8)
        self.manual_requests = {}
        self._cached_snapshot = None

    def is_admin(self, subject):
        return subject.lower() == "sa" or self.logs.subject_has_auth_role(
            subject=subject, role_code="admin"
        )

    def permits(self, subject, binding, permission):
        return self.permits_source(subject, binding.source, binding.module, permission)

    def permits_source(self, subject, source, module, permission):
        if subject.lower() == "sa":
            return True
        modules = (
            [custom_service_module_code(module)]
            if source == "custom"
            else ["network_equipment", "monitoring"]
        )
        return any(
            self.logs.subject_has_module_permission(
                subject=subject, module_code=m, permission=permission
            )
            for m in modules
        )

    def can_read(self, subject, binding):
        if not self.permits(subject, binding, "read"):
            return False
        if binding.source != "custom":
            return True
        if self.logs.is_system_custom_service_code(binding.module):
            return False
        service = self.logs.get_custom_service(code=binding.module)
        if not service:
            return False
        try:
            settings = tile_config(service)
        except (ValueError, TypeError, AttributeError):
            return False
        return isinstance(settings, dict) and settings.get("snmp_enabled") is True

    def authorize(self, subject, binding):
        if (
            not subject
            or not self.is_admin(subject)
            or not self.can_read(subject, binding)
        ):
            raise PermissionError

    def validate_binding(self, b, cfg):
        if not b.enabled:
            return
        b, _ = cfg.effective(b)
        access = self._stored_access(cfg, b.credential_id)
        if access.approved_destination(b.approved_ip) != b.approved_ip:
            raise ValueError
        targets = {b.mappings[k] for k, mode in b.modes.items() if mode != "dynamic"}
        if not targets:
            return
        if not self.permits(b.owner, b, "update"):
            raise PermissionError
        if b.source == "device":
            fields = self.logs.list_type_fields(b.module)
            kinds = {"text", "textarea"}
        else:
            service = self.logs.get_custom_service(code=b.module)
            if (
                not service
                or self.logs.is_system_custom_service_code(b.module)
                or service.get("credentials_enabled")
            ):
                raise PermissionError
            fields = service["fields"]
            kinds = {"text", "decimal"}
        allowed = {
            f["field_key"]
            for f in fields
            if f.get("field_kind") in kinds and not f.get("unique_value")
        }
        if targets - allowed:
            raise ValueError

    def snapshot(self):
        with self.store.transaction() as cur:
            cached = self._cached_snapshot
            if cached:
                cur.execute("SELECT revision FROM collector_state WHERE scope='config'")
                revision = cur.fetchone()
                if revision and revision[0] == cached[1]:
                    return cached
            data, rev = self.store.config(cur)
        result = Configuration.load(data), rev
        self._cached_snapshot = result
        return result

    def _stored_access(self, cfg, code):
        try:
            access = Access.model_validate(
                read_credential_fields(self.secrets, cfg.credentials[code])
            )
            if access.code == code:
                return access
        except (KeyError, ValueError):
            pass
        raise KeyError("Accès SNMP indisponible")

    def technical_record(self, record_id):
        rows = self.logs.list_custom_service_records(
            service_code="technical_accounts", record_id=record_id
        )
        if not record_id or not rows or rows[0]["id"] != record_id:
            raise KeyError("Compte technique introuvable")
        return rows[0]

    def technical_identity(self, record_id):
        self.technical_record(record_id)
        cfg, revision = self.snapshot()
        code = next(
            (k for k, v in cfg.technical_accounts.items() if v == record_id), None
        )
        if not code:
            return dict(version="standard", revision=revision)
        access = self._stored_access(cfg, code)
        return dict(
            version=access.version,
            revision=revision,
            code=code,
            username=access.username,
            auth_protocol=access.auth_protocol or "sha256",
            restricted=bool(access.networks),
            in_use=any(
                level.credential_id == code
                for level in [cfg.defaults, *cfg.os_rules, *cfg.profiles, *cfg.bindings]
            ),
        )

    @staticmethod
    def _directory_account(record):
        return bool(
            record["values"].get("ad_object_guid")
            or record.get("sync_source_kind") == "active_directory"
        )

    def migrate_directory_access(self, source_id, target_id, revision):
        """Maintenance only. Keep the existing vault reference and all its consumers."""
        source = self.technical_record(source_id)
        target = self.technical_record(target_id)
        if not self._directory_account(source) or self._directory_account(target):
            raise ValueError
        with self.store.transaction() as cur:
            raw, current = self.store.config(cur, True)
            cfg = Configuration.load(raw)
            code = next(
                (k for k, v in cfg.technical_accounts.items() if v == source_id), None
            )
            if (
                revision != current
                or not code
                or target_id in cfg.technical_accounts.values()
            ):
                raise Conflict
            CollectorStore.set_access_label(
                cfg.credentials,
                cfg.credential_labels,
                code,
                target["values"]["account_name"],
            )
            cfg.technical_accounts[code] = target_id
            self.store.save(
                cur, Configuration.model_validate(cfg.model_dump()).model_dump()
            )
        return current + 1

    def set_technical_identity(self, record_id, data, revision, actor, *, link=None):
        if not self.is_admin(actor):
            raise PermissionError
        record = self.technical_record(record_id)
        if self._directory_account(record):
            raise PermissionError
        label = str(record["values"].get("account_name") or "").strip()
        cfg, current = self.snapshot()
        if type(revision) is not int or current != revision:
            raise Conflict
        existing = next(
            (k for k, v in cfg.technical_accounts.items() if v == record_id), None
        )
        if link is not None:
            if (
                existing
                or link in cfg.technical_accounts
                or link not in cfg.credentials
            ):
                raise Conflict
            self._stored_access(cfg, link)
            return self.change(
                "credentials",
                dict(code=link, label=label),
                revision,
                actor=actor,
                account=record_id,
            )
        if not isinstance(data, dict):
            raise ValueError
        if data == {"version": "standard"}:
            if not existing:
                return current
            return self.change(
                "credentials", existing, revision, True, actor, account=record_id
            )
        if data.get("version") not in ("v2c", "v3") or set(data) - {
            "version",
            "auth_protocol",
            "username",
            "auth",
            "privacy",
            "community",
        }:
            raise ValueError
        if existing:
            previous = self._stored_access(cfg, existing)
            if data.get("version") == previous.version:
                for key in (
                    ("auth", "privacy") if previous.version == "v3" else ("community",)
                ):
                    data.setdefault(key, getattr(previous, key))
        code = existing or "account_" + uuid.uuid4().hex
        return self.change(
            "credentials",
            dict(data, code=code, label=label),
            revision,
            actor=actor,
            account=record_id,
        )

    def account_inventory(self):
        cfg, _ = self.snapshot()
        result = []
        for code in cfg.credentials:
            os_names = sorted(
                {
                    rule.os_name
                    for rule in cfg.os_rules
                    if rule.enabled
                    and (rule.credential_id or cfg.defaults.credential_id) == code
                }
            )
            item = dict(
                id=code,
                record_id=cfg.technical_accounts.get(code),
                label=cfg.credential_labels.get(code, code),
                systems=", ".join(os_names),
            )
            try:
                access = self._stored_access(cfg, code)
            except KeyError:
                item.update(protocol="Indisponible")
            else:
                item.update(
                    version=access.version,
                    username=access.username,
                    protocol="SNMPv2c"
                    if access.version == "v2c"
                    else "SNMPv3 · "
                    + ("SHA-1" if access.auth_protocol == "sha1" else "SHA-256")
                    + " · AES-128",
                )
            result.append(item)
        return result

    def account_secret(self, code, field):
        cfg, _ = self.snapshot()
        access = self._stored_access(cfg, code)
        secrets = (
            {"auth": access.auth, "privacy": access.privacy}
            if access.version == "v3"
            else {"community": access.community}
        )
        return secrets[field]

    def record(self, source, module, record_id, actor, sequences=False):
        cfg, _ = self.snapshot()
        result = {}
        for b in cfg.bindings:
            if (source, module, record_id) != (
                b.source,
                b.module,
                b.record_id,
            ) or not b.enabled:
                continue
            try:
                _, profile, _, _, key, _ = self.resolve(b.code, True, actor)
            except (Conflict, KeyError, ValueError, PermissionError):
                continue
            rows = self.store.samples(key)
            if sequences:
                result[b.code] = rows[0]["sequence"] if rows else 0
                continue
            intervals = {m.key: m.interval_s for m in profile.metrics}
            values = rows[0]["values"] if rows else []
            for value in values:
                value["stale"] = (
                    time.time() - (value.get("last_success") or 0)
                    > 2 * intervals[value["metric"]]
                )
            result[b.code] = dict(
                label=profile.label,
                metrics={
                    m.key: m.model_dump(
                        include={
                            "label",
                            "kind",
                            "oid",
                            "category",
                            "display_order",
                            "highlight",
                        }
                    )
                    for m in profile.metrics
                },
                paused=cfg.paused,
                values=values,
                sequence=rows[0]["sequence"] if rows else 0,
            )
        return result

    def decide(self, code, sequence, metric, accept, actor):
        original = {}
        binding, profile, _, _, key, revision = self.resolve(
            code, False, actor, original
        )
        if not self.is_admin(actor) or type(accept) is not bool:
            raise PermissionError
        scope = hashlib.sha256(("decision:" + code).encode()).hexdigest()
        lease = self.store.lease(scope)
        if not lease:
            raise Conflict
        try:
            samples = self.store.samples(key)
            if not samples or samples[0]["sequence"] != sequence:
                raise Conflict
            rows = samples[0]["values"]
            item = next(
                (
                    v
                    for v in rows
                    if v["metric"] == metric and v.get("mode") == "review"
                ),
                None,
            )
            if not item or item.get("decision") or item["quality"] != "ok":
                raise Conflict
            if accept:
                interval = next(
                    m.interval_s for m in profile.metrics if m.key == metric
                )
                if time.time() - item["last_success"] > interval * 2 or item[
                    "fingerprint"
                ] != record_fingerprint(binding, original):
                    raise Conflict
                self.write(
                    binding.model_copy(update={"owner": actor}),
                    original,
                    {item["field"]: str(item["value"])},
                )
            item["decision"] = "accepted" if accept else "rejected"
            item["decided_by"] = actor
            if not self.store.decide(key, sequence, revision, rows):
                raise Conflict
            return {"decision": item["decision"]}
        finally:
            self.store.release(scope, lease)

    def _device_mode(self, cfg, mode, actor):
        if not self.is_admin(actor):
            raise PermissionError
        row = (
            self.device_reader(mode.module, mode.record_id)
            if self.device_reader
            else next(
                (
                    r
                    for r in self.logs.read_devices_map().get(mode.module, [])
                    if r["id"] == mode.record_id
                ),
                None,
            )
        )
        if not row:
            raise Conflict
        disabled = cfg.disabled_devices.setdefault(mode.module, [])
        if mode.disabled:
            if mode.record_id not in disabled:
                disabled.append(mode.record_id)
            return
        if mode.record_id in disabled:
            disabled.remove(mode.record_id)
        if not disabled:
            cfg.disabled_devices.pop(mode.module)
        if mode.approved_ip is None:
            return
        label = str(row.get("type") or row.get("device_subtype") or "")
        if (
            row.get("ip") != mode.approved_ip
            or not mode.os_name
            or os_key(label) != os_key(mode.os_name)
        ):
            raise Conflict
        rule = cfg.os_rule(mode.module, label)
        if not rule or not rule.enabled:
            raise Conflict
        current = [
            b
            for b in cfg.bindings
            if b.source == "device"
            and b.module == mode.module
            and b.record_id == mode.record_id
        ]
        if current:
            if (
                len(current) != 1
                or not current[0].os_name
                or current[0].mappings
                or current[0].condition
                or current[0].group
            ):
                raise Conflict
            binding = current[0]
            if (binding.approved_ip, binding.os_name, binding.profile_id) != (
                mode.approved_ip,
                rule.os_name,
                rule.profile_id,
            ):
                binding.generation = uuid.uuid4().hex
            binding.os_name = rule.os_name
            binding.profile_id = rule.profile_id
            binding.approved_ip = mode.approved_ip
            binding.enabled = True
        else:
            binding = Binding(
                owner=actor,
                source="device",
                module=mode.module,
                record_id=mode.record_id,
                code="snmp_" + uuid.uuid4().hex,
                generation=uuid.uuid4().hex,
                profile_id=rule.profile_id,
                os_name=rule.os_name,
                approved_ip=mode.approved_ip,
                enabled=True,
            )
            cfg.bindings.append(binding)
        self.authorize(actor, binding)
        self.validate_binding(binding, cfg)

    def change(self, section, data, revision, remove=False, actor="", *, account=None):
        if type(revision) is not int or type(remove) is not bool:
            raise ValueError
        if section == "os_rules":
            if not self.is_admin(actor):
                raise PermissionError
            rule = OsRule.model_validate(data)
            if not remove:
                fields = self.logs.list_type_fields(rule.module)
                options = next(
                    (f["options"] for f in fields if f["field_key"] == "type"), ""
                )
                if os_key(rule.os_name) not in {os_key(x) for x in options.split(",")}:
                    raise ValueError("OS absent du type")
        if section == "bindings" and not remove:
            data = dict(data, owner=actor)
            data["generation"] = uuid.uuid4().hex
            binding = Binding.model_validate(data)
            self.authorize(actor, binding)
            self.validate_binding(binding, self.snapshot()[0])
        obsolete = ref = None
        with self.store.transaction() as cur:
            raw, current = self.store.config(cur, True)
            if revision != current:
                raise Conflict
            cfg = Configuration.load(raw)
            if section == "device_mode":
                self._device_mode(cfg, DeviceMode.model_validate(data), actor)
            elif section == "os_rules":
                old = cfg.os_rule(rule.module, rule.os_name)
                if old:
                    cfg.os_rules.remove(old)
                if not remove:
                    cfg.os_rules.append(rule)
                    for b in cfg.bindings:
                        if (
                            b.os_name
                            and b.module == rule.module
                            and os_key(b.os_name) == os_key(rule.os_name)
                        ):
                            b.profile_id = rule.profile_id
            elif section == "settings":
                cfg.defaults = Defaults.model_validate(data["defaults"])
                if type(data["paused"]) is not bool:
                    raise ValueError
                cfg.paused = data["paused"]
            elif section == "paused":
                if type(data) is not bool:
                    raise ValueError
                cfg.paused = data
            elif section == "credentials":
                if not isinstance(data, str if remove else dict):
                    raise ValueError
                code = data if remove else data.get("code")
                if not isinstance(code, str):
                    raise ValueError
                if cfg.technical_accounts.get(code) not in (None, account):
                    raise PermissionError
                if account:
                    if remove:
                        if cfg.technical_accounts.get(code) != account:
                            raise Conflict
                        cfg.technical_accounts.pop(code)
                    else:
                        cfg.technical_accounts[code] = account
                if remove:
                    obsolete = cfg.credentials.pop(data)
                    cfg.credential_labels.pop(data, None)
                elif set(data) == {"code", "label"}:
                    CollectorStore.set_access_label(
                        cfg.credentials,
                        cfg.credential_labels,
                        data["code"],
                        data["label"],
                    )
                else:
                    data = dict(data)
                    label = data.pop("label", None)
                    if "networks" not in data and data.get("code") in cfg.credentials:
                        previous_access = self._stored_access(cfg, data["code"])
                        data["networks"] = previous_access.networks
                    access = Access.model_validate(data)
                    if label is not None:
                        CollectorStore.set_access_label(
                            cfg.credentials,
                            cfg.credential_labels,
                            access.code,
                            label,
                            creating=True,
                        )
                    for binding in cfg.bindings:
                        if (
                            binding.enabled
                            and cfg.effective(binding)[0].credential_id == access.code
                        ):
                            access.approved_destination(binding.approved_ip)
                    obsolete = cfg.credentials.get(access.code)
                    ref = "collector-" + uuid.uuid4().hex
                    cfg.credentials[access.code] = ref
            else:
                model = {"profiles": Profile, "bindings": Binding}[section]
                item = None if remove else model.model_validate(data)
                if section == "profiles" and item and item.credential_id:
                    raise ValueError("Associez les identifiants à l’OS ou à la fiche.")
                code = data if remove else item.code
                objects = getattr(cfg, section)
                previous = next((o for o in objects if o.code == code), None)
                if previous:
                    objects.remove(previous)
                if item:
                    objects.append(item)
                elif not previous:
                    raise KeyError
            cfg = Configuration.model_validate(cfg.model_dump())
            if section in ("profiles", "settings", "os_rules"):
                for item in cfg.bindings:
                    if item.enabled:
                        effective, _ = cfg.effective(item)
                        access = self._stored_access(cfg, effective.credential_id)
                        access.approved_destination(item.approved_ip)
            if ref:
                # A rejected configuration must never leave a new secret in the vault.
                store_credential_fields(self.secrets, ref, access.model_dump())
            self.store.save(cur, cfg.model_dump())
        if obsolete and obsolete.startswith("collector-"):
            self.secrets.delete_password(obsolete)
        return current + 1

    def resolve(self, code, preview=False, actor=None, capture=None):
        cfg, rev = self.snapshot()
        b = next((x for x in cfg.bindings if x.code == code), None)
        if not b:
            raise KeyError
        if cfg.excluded(b):
            raise Conflict
        self.authorize(b.owner, b)
        if actor is not None and not self.can_read(actor, b):
            raise PermissionError
        if not preview and any(
            v in {"fill", "managed", "sync"} for v in b.modes.values()
        ):
            if not self.permits(b.owner, b, "update") or (
                actor and not self.permits(actor, b, "update")
            ):
                raise PermissionError
        if not preview and (cfg.paused or not b.enabled):
            raise Conflict
        b, profile = cfg.effective(b)
        ref = cfg.credentials[b.credential_id]
        if b.credential_id in cfg.technical_accounts:
            self.technical_record(cfg.technical_accounts[b.credential_id])
        access = self._stored_access(cfg, b.credential_id)
        if b.source == "custom":
            records = self.logs.list_custom_service_records(
                service_code=b.module, record_id=b.record_id
            )
            fields = records[0]["values"] if records else {}
            if capture is not None and records:
                capture.update(records[0])
        else:
            if self.device_reader:
                row = self.device_reader(b.module, b.record_id) or {}
            else:
                records = self.logs.read_devices_map().get(b.module, [])
                row = next((r for r in records if r["id"] == b.record_id), {})
            if capture is not None:
                capture.update(row)
            if b.os_name:
                if os_key(
                    str(row.get("type") or row.get("device_subtype") or "")
                ) != os_key(b.os_name):
                    raise Conflict
            fields = {
                **(row.get("custom_data") or {}),
                "ip": row.get("ip"),
                "name": row.get("name"),
            }
        if b.enabled:
            candidates = [
                x
                for x in cfg.bindings
                if x.record_id == b.record_id
                and x.enabled
                and (x.source, x.module, x.group or x.code)
                == (b.source, b.module, b.group or b.code)
                and not cfg.excluded(x)
                and (not x.condition or x.condition.matches(fields))
            ]
            if (
                not candidates
                or min(candidates, key=lambda x: (x.condition is None, x.priority)).code
                != b.code
            ):
                raise Conflict
        ip = access.approved_destination(b.approved_ip)
        address = fields.get(b.address_field)
        if (
            not isinstance(address, str)
            or ip != b.approved_ip
            or str(ipaddress.ip_address(address)) != ip
        ):
            raise Conflict
        # Keep the original cache key for existing profiles on the standard port.
        keys = (
            "owner",
            "generation",
            "code",
            "source",
            "module",
            "record_id",
            "profile_id",
            "credential_id",
            "address_field",
            "approved_ip",
            "enabled",
            "history",
            "group",
            "priority",
            "condition",
            "mappings",
            "modes",
        )
        data = b.model_dump()
        signature = json.dumps(
            {k: data[k] for k in keys}, ensure_ascii=False, separators=(",", ":")
        )
        signature += (
            profile.model_dump_json(
                exclude={
                    **dict.fromkeys(
                        set(Overrides.model_fields)
                        | {"manufacturer", "device_type", "description"},
                        True,
                    ),
                    "metrics": {
                        "__all__": {"enabled", "category", "display_order", "highlight"}
                    },
                }
            )
            + ref
        )
        if b.port != 161:
            signature += f":{b.port}"
        key = (code, b.record_id, hashlib.sha256(signature.encode()).hexdigest())
        return b, profile, access, ip, key, rev

    def batch_plan(self, targets, actor):
        if not isinstance(targets, list) or not 1 <= len(targets) <= 100:
            raise ValueError
        cfg, _ = self.snapshot()
        if cfg.paused:
            raise Conflict
        plan = {}
        for target in targets:
            if not isinstance(target, dict):
                raise ValueError
            match = (target["source"], target["module"], target["record_id"])
            if not all(isinstance(s, str) and s for s in match):
                raise ValueError
            for binding in cfg.bindings:
                if (
                    not binding.enabled
                    or match != (binding.source, binding.module, binding.record_id)
                    or cfg.excluded(binding)
                ):
                    continue
                try:
                    self.resolve(binding.code, actor=actor)
                except Conflict:
                    continue
                plan[binding.code] = match
        if len(plan) > 100:
            raise ValueError
        return plan

    async def batch(self, targets, actor):
        plan = await asyncio.to_thread(self.batch_plan, targets, actor)
        if not plan:
            return []
        self.rate_limit(actor)

        async def run(code):
            try:
                values = await self.refresh(code, actor=actor, batch=True)
                quality = (
                    "ok"
                    if values and all(v["quality"] == "ok" for v in values)
                    else "partial"
                )
            except Exception:
                quality = "error"
            return dict(code=code, record_id=plan[code][2], quality=quality)

        return await asyncio.gather(*(run(code) for code in plan))

    def rate_limit(self, actor):
        if actor:
            now = time.monotonic()
            recent = [t for t in self.manual_requests.get(actor, []) if t > now - 60]
            if len(recent) >= 30 or len(self.inflight) >= 500:
                raise Busy
            self.manual_requests[actor] = [*recent, now]

    async def refresh(
        self, code, preview=False, actor=None, scheduled=False, batch=False
    ):
        if not batch:
            self.rate_limit(actor)
        if not isinstance(code, str):
            raise ValueError
        job_key = (code, preview, actor, scheduled)
        if job_key not in self.jobs:
            if len(self.jobs) >= 500:
                raise Busy
            task = asyncio.create_task(self._run_job(code, preview, actor, scheduled))
            self.jobs[job_key] = task
            task.add_done_callback(lambda _: self.jobs.pop(job_key, None))
        return await asyncio.shield(self.jobs[job_key])

    async def close(self):
        pending = [*self.jobs.values(), *self.inflight.values()]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def _run_job(self, code, preview, actor, scheduled):
        started = time.time()
        try:
            results = await self._refresh(code, preview, actor, scheduled)
        except (Conflict, PermissionError, KeyError, ValueError):
            raise
        except Exception:
            if not preview and hasattr(self.store, "log"):
                await asyncio.to_thread(
                    self.store.log, code, started, "error", actor or "scheduler"
                )
            raise
        if results and not preview and hasattr(self.store, "log"):
            qualities = {row["quality"] for row in results}
            status = (
                "success"
                if qualities == {"ok"}
                else ("partial" if "ok" in qualities else "error")
            )
            await asyncio.to_thread(
                self.store.log, code, started, status, actor or "scheduler"
            )
        return results

    async def _refresh(self, code, preview, actor, scheduled):
        original = {}
        b, profile, access, ip, key, rev = await asyncio.to_thread(
            self.resolve, code, preview, actor, original
        )
        previous = [] if preview else await asyncio.to_thread(self.store.samples, key)
        if previous and any("write_pending" in row for row in previous[0]["values"]):
            await self._resume_write(code, key, rev, actor, previous[0]["sequence"])
            original = {}
            b, profile, access, ip, key, rev = await asyncio.to_thread(
                self.resolve, code, preview, actor, original
            )
            previous = await asyncio.to_thread(self.store.samples, key)
        last = (
            {(v["metric"], v.get("instance", "")): v for v in previous[0]["values"]}
            if previous
            else {}
        )
        if scheduled and any(v["quality"] == "auth_error" for v in last.values()):
            return []
        attempts = {v["metric"]: v.get("attempt", 0) for v in last.values()}
        failures = {}
        for value in last.values():
            name = value["metric"]
            failures[name] = max(failures.get(name, 0), value.get("failures", 0))
        metrics = [
            m
            for m in profile.metrics
            if not scheduled
            or time.time()
            >= attempts.get(m.key, 0)
            + m.interval_s * 2 ** min(4, failures.get(m.key, 0))
        ]
        due = {m.key for m in metrics}
        for m in profile.metrics:
            if m.key in due:
                due.update(m.conversion.dependencies())
        metrics = [m for m in profile.metrics if m.key in due]
        if not metrics:
            return []
        identity = (
            ip,
            b.credential_id,
            profile.code,
            b.port,
            b.timeout_s,
            b.retries,
            rev,
            preview,
            tuple(m.key for m in metrics),
        )

        async def execute():
            async with self.slots:
                scope = hashlib.sha256(
                    (ip + "|" + b.credential_id).encode()
                ).hexdigest()
                token = await asyncio.to_thread(self.store.lease, scope)
                if token is None:
                    raise Conflict
                try:
                    if (await asyncio.to_thread(self.resolve, code, preview, actor))[
                        -2:
                    ] != (key, rev):
                        raise Conflict
                    started = time.time()
                    try:
                        return started, await self.driver(
                            ip,
                            dict(
                                access.model_dump(),
                                port=b.port,
                                timeout_s=b.timeout_s,
                                retries=b.retries,
                            ),
                            metrics,
                        )
                    except Exception as exc:
                        quality = (
                            "timeout"
                            if isinstance(exc, TimeoutError)
                            else "unavailable"
                        )
                        return started, [
                            dict(metric=m.key, quality=quality) for m in metrics
                        ]
                finally:
                    await asyncio.to_thread(self.store.release, scope, token)

        if identity not in self.inflight:
            task = asyncio.create_task(execute())
            self.inflight[identity] = task
            task.add_done_callback(lambda _: self.inflight.pop(identity, None))
        now, results = await asyncio.shield(self.inflight[identity])
        if (await asyncio.to_thread(self.resolve, code, preview, actor))[-2:] != (
            key,
            rev,
        ):
            raise Conflict
        if preview:
            return results
        rows = [v for v in last.values() if v["metric"] not in identity[-1]]
        thresholds = {m.key: m.threshold for m in metrics}
        for result in results:
            item = dict(
                result,
                attempt=now,
                field=b.mappings.get(result["metric"], result["metric"]),
            )
            item["mode"] = b.modes.get(result["metric"], "dynamic")
            if item["mode"] == "review":
                item["fingerprint"] = record_fingerprint(b, original)
            old = last.get((item["metric"], item.get("instance", "")), {})
            threshold = thresholds[item["metric"]]
            if item["quality"] == "ok":
                item["last_success"] = now
                if threshold:
                    item["alert"] = threshold_transition(
                        old.get("alert", {}), item["value"], **threshold.model_dump()
                    )
                if old.get("failures", 0) >= 3:
                    item["connection_event"] = "recovery"
            else:
                item["failures"] = old.get("failures", 0) + 1
                if item["failures"] == 3:
                    item["connection_event"] = "alert"
                if old.get("alert"):
                    item["alert"] = dict(old["alert"], transition="")
                item.update(
                    value=old.get("value"), last_success=old.get("last_success")
                )
            rows.append(item)
        failed = {r["metric"] for r in results if r["quality"] != "ok"}
        present = {(v["metric"], v.get("instance", "")) for v in rows}
        rows.extend(
            dict(
                v,
                quality="unavailable",
                attempt=now,
                connection_event="",
                alert=dict(v.get("alert", {}), transition=""),
            )
            for k, v in last.items()
            if k[0] in failed and k not in present
        )
        scope = hashlib.sha256(("decision:" + code).encode()).hexdigest()
        token = await asyncio.to_thread(self.store.lease, scope)
        if token is None:
            raise Conflict
        try:
            return await self._publish(b, key, rev, now, rows, original, metrics)
        finally:
            await asyncio.to_thread(self.store.release, scope, token)

    async def _resume_write(self, code, key, rev, actor, sequence):
        scope = hashlib.sha256(("decision:" + code).encode()).hexdigest()
        token = await asyncio.to_thread(self.store.lease, scope)
        if token is None:
            raise Conflict
        try:
            original = {}
            b, _, _, _, current, revision = await asyncio.to_thread(
                self.resolve, code, False, actor, original
            )
            if (current, revision) != (key, rev):
                raise Conflict
            latest = await asyncio.to_thread(self.store.samples, key)
            if not latest or latest[0]["sequence"] != sequence:
                raise Conflict
            await self._apply_pending(b, key, rev, latest[0], original)
        finally:
            await asyncio.to_thread(self.store.release, scope, token)

    async def _apply_pending(self, b, key, rev, sample, original):
        rows = sample["values"]
        pending = [row for row in rows if "write_pending" in row]
        if not pending:
            return rows
        fingerprint = record_fingerprint(b, original)
        now = time.time()
        valid = all(
            marker["revision"] == rev
            and marker["fingerprint"] == fingerprint
            and now <= marker["expires"]
            for marker in (row["write_pending"] for row in pending)
        )
        if valid:
            patch = inventory_patch(
                pending,
                original.get("values" if b.source == "custom" else "custom_data") or {},
                sample["observed_at"],
            )
            if patch:
                if not self.write or (await asyncio.to_thread(self.snapshot))[1] != rev:
                    raise Conflict
                with collector_assignment(b, patch):
                    await asyncio.to_thread(self.write, b, original, patch)
        for row in pending:
            del row["write_pending"]
            if not valid:
                row["write_status"] = "superseded"
        if not await asyncio.to_thread(
            self.store.decide, key, sample["sequence"], rev, rows
        ):
            raise Conflict
        return rows

    async def _publish(self, b, key, rev, now, rows, original, metrics):
        patch = inventory_patch(
            rows,
            original.get("values" if b.source == "custom" else "custom_data") or {},
            now,
        )
        if patch:
            intervals = {m.key: m.interval_s for m in metrics}
            for row in rows:
                if row.get("attempt") == now and row["field"] in patch:
                    row["write_pending"] = dict(
                        revision=rev,
                        fingerprint=record_fingerprint(b, original),
                        expires=now + 2 * intervals[row["metric"]],
                    )
        if not await asyncio.to_thread(
            self.store.publish, key, rev, now, rows, b.history
        ):
            cached = await asyncio.to_thread(self.store.samples, key)
            if cached and cached[0]["observed_at"] == now:
                return cached[0]["values"]
            raise Conflict
        if patch:
            latest = await asyncio.to_thread(self.store.samples, key)
            if not latest or latest[0]["observed_at"] != now:
                raise Conflict
            return await self._apply_pending(b, key, rev, latest[0], original)
        return rows

    async def run(self):
        while True:
            await asyncio.sleep(15)
            try:
                cfg, _ = await asyncio.to_thread(self.snapshot)
                if cfg.paused:
                    continue

                async def process(binding):
                    if not binding.enabled or cfg.excluded(binding):
                        return
                    try:
                        await self.refresh(binding.code, scheduled=True)
                    except (Conflict, KeyError, ValueError, PermissionError):
                        logging.getLogger(__name__).warning(
                            "Collecte SNMP suspendue pour %s", binding.code
                        )
                    except Exception:
                        logging.getLogger(__name__).warning(
                            "Collecte SNMP impossible pour %s", binding.code
                        )

                for start in range(0, len(cfg.bindings), 32):
                    await asyncio.gather(
                        *(process(b) for b in cfg.bindings[start : start + 32])
                    )
                await asyncio.to_thread(
                    self.store.retain, time.time() - cfg.defaults.retention_days * 86400
                )
            except Exception:
                logging.getLogger(__name__).warning("Planificateur SNMP indisponible")
                continue


def inventory_patch(rows, original, attempt):
    changes = {}
    for row in rows:
        if (
            row.get("mode") not in {"fill", "sync", "managed"}
            or row.get("attempt") != attempt
            or row["quality"] != "ok"
        ):
            continue
        field = row["field"]
        old = original.get(field)
        if row["mode"] == "fill" and old is not None and str(old).strip():
            continue
        value = row.get("value")
        if value is not None and str(value).strip() and str(value) != str(old):
            changes[field] = str(value)
    return changes
