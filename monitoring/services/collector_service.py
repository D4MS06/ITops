import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import hashlib
import json
import ipaddress
import logging
import re
import time
import uuid
from typing import Annotated, Literal

from pydantic import Field, PrivateAttr, model_validator
from monitoring.services import collector_tls

from monitoring.config.settings import _secrets_store
from monitoring.config.settings_secrets import (
    read_credential_fields,
    store_credential_fields,
)
from monitoring.config.secrets_vault import default_secrets_directory
from monitoring.services.module_views import tile_config
from monitoring.services.collector_models import (
    Contract,
    Metric,
    Overrides,
    Profile,
    destination,
)
from monitoring.services.snmp_collector import poll
from monitoring.services.collector_protocols import IDENTITY, proxmox
from monitoring.storage.collector_store import (
    CollectorStore,
    collector_assignment,
    os_key,
)
from monitoring.services.module_permissions import custom_service_module_code
from monitoring.services.automation_engine import threshold_transition

Code = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


def proxmox_server(module, row):
    from monitoring.services.snmp_agent import agent_system

    return (
        module == "server"
        and agent_system(row.get("type") or row.get("device_subtype") or "")
        == "proxmox"
    )


# Connector capability -> accepted vault identity. Legacy individual accounts
# retain their own selection policy, separate from shared assignment resolution.
def validate_proxmox_token(username, secret=None):
    if (
        not isinstance(username, str)
        or not re.fullmatch(
            r"[a-zA-Z0-9._-]+@[a-zA-Z0-9._-]+![a-zA-Z0-9._-]+", username
        )
        or (
            secret is not None
            and (
                not isinstance(secret, str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{8,255}", secret)
            )
        )
    ):
        raise ValueError("Jeton Proxmox invalide")


TOKEN_PROTOCOLS = {"proxmox": validate_proxmox_token}


def require_token_protocol(profile, username, secret=None):
    validate = TOKEN_PROTOCOLS.get(profile.protocol)
    if not validate:
        raise ValueError("Profil incompatible avec un jeton API")
    validate(username, secret)


def device_key(module, rid):
    return f"{module}:{rid}"


class TokenHeader(Contract):
    code: Code
    version: str
    username: str = Field(min_length=1, max_length=128)
    networks: list[str] = Field(default_factory=list)
    auth_protocol: None = None

    def require_protocol(self, profile):
        require_token_protocol(profile, self.username)


class Access(Contract):
    _trusted_certificate: str | None = PrivateAttr(default=None)
    code: Code
    networks: list[str] = Field(default_factory=list, max_length=32)
    version: Literal["v3", "v2c", "proxmox", "api_token"] = "v3"
    auth_protocol: Literal["sha256", "sha1"] | None = None
    username: str = Field(default="", max_length=128)
    auth: str = Field(default="", max_length=255, repr=False)
    privacy: str = Field(default="", max_length=255, repr=False)
    community: str = Field(default="", max_length=255, repr=False)

    def require_protocol(self, profile):
        if self.version == "api_token":
            return require_token_protocol(profile, self.username, self.auth)
        if profile is None or profile.protocol != (
            "proxmox" if self.version == "proxmox" else "snmp"
        ):
            raise ValueError("Compte incompatible avec le protocole du profil")

    def approved_destination(self, approved_ip):
        # Without a CIDR filter, scope this read to the single approved host.
        return destination(approved_ip, self.networks or [approved_ip])

    @model_validator(mode="after")
    def check(self):
        for network in self.networks:
            if ipaddress.ip_network(network).prefixlen == 0:
                raise ValueError
        if self.version in ("api_token", "proxmox"):
            if (
                not self.auth.strip()
                or not self.username.strip()
                or self.auth_protocol
                or self.privacy
                or self.community
            ):
                raise ValueError("Jeton invalide")
            if self.version == "proxmox":
                validate_proxmox_token(self.username, self.auth)
        elif self.version == "v3":
            if (
                not self.username.strip()
                or len(self.username) > 32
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
    # Existing OS associations have no owner. They retain their approved targets
    # until an administrator explicitly confirms the central assignment.
    module: Code
    scope: Literal["type", "os", "device"] = "os"
    os_name: str = Field(default="", max_length=128)
    record_id: str = Field(default="", max_length=128)
    profile_id: Code
    enabled: bool = True
    owner: str = ""
    include_future: bool = False
    members: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_target(self):
        if (self.scope == "os") != bool(self.os_name.strip()) or (
            self.scope == "device"
        ) != bool(self.record_id):
            raise ValueError("Cible SNMP invalide")
        return self

    @property
    def target(self):
        return (
            self.module,
            self.scope,
            os_key(self.os_name) if self.scope == "os" else self.record_id,
        )

    def matches(self, module, row):
        if self.module != module:
            return False
        if self.scope == "device":
            return str(row["id"]) == self.record_id
        return self.scope == "type" or os_key(
            row.get("type") or row.get("device_subtype") or ""
        ) == os_key(self.os_name)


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


class AppliedBinding(Binding):
    # Computed for the current inventory, never stored as an individual override.
    origin: Literal["os", "type", "device"]


ClockTime = Annotated[str, Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]


class Defaults(Overrides):
    interval_s: int = Field(default=900, ge=30, le=86400)
    port: int = Field(default=161, ge=1, le=65535)
    timeout_s: int = Field(default=3, ge=1, le=10)
    retries: int = Field(default=1, ge=0, le=3)
    history: bool = False
    concurrency: int = Field(default=8, ge=1, le=32)
    window_start: ClockTime | None = None
    window_end: ClockTime | None = None

    @model_validator(mode="after")
    def validate_window(self):
        if (self.window_start is None) != (self.window_end is None) or (
            self.window_start and self.window_start == self.window_end
        ):
            raise ValueError("Plage horaire invalide")
        return self

    def next_open(self, stamp):
        if not self.window_start:
            return stamp
        local = datetime.fromtimestamp(stamp)
        clock = local.strftime("%H:%M")
        start, end = self.window_start, self.window_end
        inside = (
            (start <= clock < end) if start < end else (clock >= start or clock < end)
        )
        if inside:
            return stamp
        hour, minute = map(int, start.split(":"))
        opening = local.replace(
            hour=hour, minute=minute, second=0, microsecond=0, fold=0
        )
        if opening <= local:
            opening += timedelta(days=1)
        return opening.timestamp()

    smart_refresh: bool = True
    freshness_s: int = Field(default=300, ge=30, le=86400)
    retention_days: int = Field(default=30, ge=1, le=365)


class DeviceTokens(Contract):
    """One vault reference per equipment. Only references belong in configuration."""

    refs: dict[str, str] = Field(default_factory=dict, max_length=500)
    single: bool = False
    filter_type: str = Field(default="", max_length=128)
    filter_os: str = Field(default="", max_length=255)

    @model_validator(mode="before")
    @classmethod
    def migrate(cls, raw):
        if (
            isinstance(raw, dict)
            and "module" in raw
            and isinstance(raw.get("refs"), dict)
        ):
            raw = dict(raw)
            module = raw.pop("module")
            raw["refs"] = {
                device_key(module, rid): ref for rid, ref in raw["refs"].items()
            }
        return raw

    @model_validator(mode="after")
    def check_refs(self):
        if self.single and len(self.refs) != 1:
            raise ValueError("Un seul équipement est requis")
        if (
            any(
                not key.partition(":")[0] or not key.partition(":")[2]
                for key in self.refs
            )
            or len(set(self.refs.values())) != len(self.refs)
            or not all(self.refs.values())
        ):
            raise ValueError("Jetons invalides")
        return self


class Configuration(Contract):
    trusted_certificates: list[collector_tls.TrustedCertificate] = Field(
        default_factory=list, max_length=500
    )

    def trust_certificate(self, data):
        self.trusted_certificates = [
            t for t in self.trusted_certificates
            if (t.module, t.record_id) != (data.module, data.record_id)
        ] + [data]

    def trusted_certificate(self, module, record_id, ip):
        return next(
            (
                t.pem
                for t in self.trusted_certificates
                if (t.module, t.record_id, t.ip) == (module, record_id, ip)
            ),
            None,
        )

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
                if r.scope == "os"
                and r.module == module
                and os_key(r.os_name) == os_key(label)
            ),
            None,
        )

    def resolved_profile(self, code, *, automatic=True):
        profiles = {p.code: p for p in self.profiles}
        chain = []
        if not code:
            raise ValueError("Profil absent")
        while code:
            if (
                code not in profiles
                or len(chain) >= 8
                or any(p.code == code for p in chain)
            ):
                raise ValueError("Profil parent absent, cycle ou plus de huit niveaux")
            current = profiles[code]
            if chain and (
                current.protocol != chain[0].protocol or current.switch_family
            ):
                raise ValueError("Parent incompatible")
            chain.append(current)
            code = current.parent_code
        profile = chain[0]
        if profile.switch_family and not chain[1].detect_switch:
            raise ValueError("Le parent doit reconnaître les switchs")
        metrics = {}
        inherited = {}
        for level in reversed(chain):
            for m in level.metrics:
                if level.switch_family and m.key in metrics:
                    raise ValueError(
                        "Une extension automatique exige des clés distinctes"
                    )
                metrics[m.key] = m
            for key in ("interval_s", "history", "port", "timeout_s", "retries"):
                if getattr(level, key) is not None:
                    inherited[key] = getattr(level, key)
        if automatic and profile.detect_switch:
            for child in self.profiles:
                if child.parent_code != profile.code or not child.switch_family:
                    continue
                for m in child.metrics:
                    if m.key in metrics:
                        raise ValueError("Clé déjà utilisée dans le profil automatique")
                    item = m.model_copy()
                    item._family = child.switch_family
                    metrics[m.key] = item
        if not profile.parent_code and len(metrics) == len(profile.metrics):
            return profile
        return Profile.model_validate(
            {**profile.model_dump(), **inherited, "metrics": list(metrics.values())}
        )

    def effective(self, b):
        rule = self.os_rule(b.module, b.os_name) if b.os_name else None
        if b.os_name and (
            not rule or b.source != "device" or rule.profile_id != b.profile_id
        ):
            raise ValueError("Affectation OS invalide")
        profile = self.resolved_profile(b.profile_id)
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
        if profile.protocol in TOKEN_PROTOCOLS:
            selected = b.credential_id or getattr(rule, "credential_id", None)
            values["credential_id"] = (
                self.token_for(b.module, b.record_id, selected)
                if b.source == "device"
                else None
            )
        if not values["credential_id"]:
            raise ValueError("Identifiants manquants")

        def interval(m):
            if m.interval_s:
                return m.interval_s
            if m.policy == "inventory":
                return 86400
            if m.policy == "inherit":
                return values["interval_s"]
            return (
                b.interval_s
                or getattr(rule, "interval_s", None)
                or profile.interval_s
                or 300
            )

        metrics = [
            m.model_copy(update={"interval_s": interval(m)})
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
    token_sets: dict[Code, DeviceTokens] = Field(default_factory=dict)
    proxmox_targets: dict[Code, str] = Field(default_factory=dict)
    paused: bool = True

    def token_for(self, module, rid, selected=None):
        if selected in self.token_sets:
            return (
                selected
                if device_key(module, rid) in self.token_sets[selected].refs
                else None
            )
        if module == "server":
            return next(
                (
                    code
                    for code, target in self.proxmox_targets.items()
                    if target == rid and selected in (None, code)
                ),
                None,
            )

    def access_ref(self, code, module, rid):
        group = self.token_sets.get(code)
        if group is None:
            return self.credentials[code]
        return group.refs[device_key(module, rid)]

    @model_validator(mode="after")
    def validate_references(self):
        occupied = {device_key("server", rid) for rid in self.proxmox_targets.values()}
        used = set(self.credentials.values())
        for code, group in self.token_sets.items():
            if (
                code not in self.technical_accounts
                or code in self.proxmox_targets
                or code not in self.credentials
                or (group.refs and self.credentials[code] not in group.refs.values())
            ):
                raise ValueError("Compte multi-jetons invalide")
            for rid, ref in group.refs.items():
                key = rid
                if key in occupied or (ref in used and ref != self.credentials[code]):
                    raise ValueError("Jeton déjà associé")
                occupied.add(key)
                used.add(ref)
        if (
            self.proxmox_targets.keys() - self.technical_accounts.keys()
            or len(set(self.proxmox_targets.values())) != len(self.proxmox_targets)
            or not all(self.proxmox_targets.values())
            or self.technical_accounts.keys() - self.credentials.keys()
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
        variants = [
            (p.parent_code, p.switch_family) for p in self.profiles if p.switch_family
        ]
        if len(set(variants)) != len(variants):
            raise ValueError("Une seule extension par modèle")
        profiles = {code: self.resolved_profile(code) for code in profiles}
        seen = set()
        for rule in self.os_rules:
            key = rule.target
            if key in seen or rule.profile_id not in profiles:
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
            if b.mappings.keys() - {
                m.key for m in profiles[b.profile_id].metrics if not m._family
            }:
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
        self.drivers = {"snmp": driver, "proxmox": proxmox}
        self.write = write
        self.device_reader = device_reader
        self.inflight = {}
        self.preview_cache = {}
        self.jobs = {}
        self.slot_condition = asyncio.Condition()
        self.active_reads = 0
        self.last_cycle = None
        self.next_check = None
        self.running_cycle = False
        self.deadlines = {}
        self.manual_requests = {}
        self._cached_snapshot = None
        self._projection = None

    @property
    def driver(self):
        return self.drivers["snmp"]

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
        b, profile = cfg.effective(b)
        access = self._stored_access(cfg, b.credential_id, b.module, b.record_id)
        access.require_protocol(profile)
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

    @staticmethod
    def winning_rule(cfg, module, row):
        candidates = [
            r
            for r in cfg.os_rules
            if r.matches(module, row)
            and (not r.owner or r.include_future or str(row["id"]) in r.members)
        ]
        return min(
            candidates,
            key=lambda r: ("device", "os", "type").index(r.scope),
            default=None,
        )

    def token_candidates(self, cfg, devices):
        """Use the same precedence, address approval and exceptions as projection."""
        result = {}
        occupied = self._token_owners(cfg)
        projected = self.project(cfg, devices, include_pending=True)
        for binding in projected.bindings:
            if (
                not isinstance(binding, AppliedBinding)
                or not binding.enabled
                or cfg.excluded(binding)
            ):
                continue
            code = binding.credential_id
            key = device_key(binding.module, binding.record_id)
            if code in cfg.token_sets and occupied.get(key, code) == code:
                result.setdefault(code, []).append(key)
        return result

    def runtime_snapshot(self, *, refresh=False):
        cfg, revision = self.snapshot()
        if not any(r.owner for r in cfg.os_rules):
            return cfg, revision
        cached = self._projection
        if not refresh and cached and cached[0] is cfg:
            return cached[1], revision
        devices = self.store.device_inventory()
        projected = self.project(cfg, devices)
        self._projection = (cfg, projected)
        return projected, revision

    def project(self, cfg, devices, *, include_pending=False):
        bindings = []
        api_profiles = {p.code for p in cfg.profiles if p.protocol in TOKEN_PROTOCOLS}
        manual = set()
        inherited = {}
        for b in cfg.bindings:
            key = b.module, b.record_id
            if (
                b.source == "device"
                and b.os_name
                and not (b.group or b.condition or b.mappings or b.credential_id)
            ):
                inherited[key] = b
            else:
                bindings.append(b)
                if b.source == "device":
                    manual.add(key)
        for row in devices:
            module, rid = row["module"], str(row["id"])
            key = module, rid
            if key in manual:
                continue
            rule = self.winning_rule(cfg, module, row)
            prior = inherited.get(key)
            if not rule or not rule.owner:
                if prior and rule and os_key(prior.os_name) == os_key(rule.os_name):
                    bindings.append(prior)
                continue
            try:
                ip = destination(row["ip"], [row["ip"]])
            except (TypeError, ValueError):
                continue
            if not rule.include_future and rule.members.get(rid) != ip:
                continue
            keep = (
                prior
                and rule.scope == "os"
                and os_key(prior.os_name) == os_key(rule.os_name)
                and prior.approved_ip == ip
            )
            digest = hashlib.sha256(
                json.dumps([rule.target, rid, ip]).encode()
            ).hexdigest()[:40]
            overrides = (
                ({k: getattr(prior, k) for k in Overrides.model_fields} if keep else {})
                if rule.scope == "os"
                else {k: getattr(rule, k) for k in Overrides.model_fields}
            )
            if rule.profile_id in api_profiles:
                if rule.credential_id in cfg.token_sets:
                    token = rule.credential_id
                    if not include_pending and not cfg.token_for(module, rid, token):
                        continue
                else:
                    token = cfg.token_for(module, rid)
                    if not token or not proxmox_server(module, row):
                        continue
                overrides["credential_id"] = token
            bindings.append(
                AppliedBinding(
                    source="device",
                    module=module,
                    record_id=rid,
                    owner=rule.owner,
                    code=prior.code if keep else "auto_" + digest,
                    generation=prior.generation if keep else digest,
                    approved_ip=ip,
                    os_name=rule.os_name or None,
                    profile_id=rule.profile_id,
                    enabled=rule.enabled and (not keep or prior.enabled),
                    origin=rule.scope,
                    **overrides,
                )
            )
        return cfg.model_copy(update={"bindings": bindings})

    def _inventory_catalog(self, actor, *, include_web=False, target=None):
        if not self.is_admin(actor) or not self.permits_source(
            actor, "device", "", "read"
        ):
            raise PermissionError
        return dict(
            types=self.store.device_types() if target is None else [],
            devices=self.store.device_inventory(include_web=include_web, target=target),
        )

    @staticmethod
    def _token_owners(cfg):
        owners = {
            device_key("server", rid): code for code, rid in cfg.proxmox_targets.items()
        }
        owners.update(
            {key: code for code, group in cfg.token_sets.items() for key in group.refs}
        )
        return owners

    def token_catalog(self, actor):
        catalog = self._inventory_catalog(actor, include_web=True)
        cfg, _ = self.snapshot()
        catalog["owners"] = self._token_owners(cfg)
        # Existing individual Proxmox accounts retain their automatic selection.
        catalog["hypervisors"] = [
            d["id"] for d in catalog["devices"] if proxmox_server(d["module"], d)
        ]
        return catalog

    def assignment_catalog(self, actor, *, scripts=False):
        catalog = self._inventory_catalog(actor)
        if scripts:
            cfg, revision = self.snapshot()
            from monitoring.services.collector_deployment import deployments

            candidates = self.token_candidates(cfg, catalog["devices"])
            catalog.update(
                deployments=deployments(self, cfg, catalog["devices"], candidates),
                revision=revision,
                proxmox_targets=cfg.proxmox_targets,
                token_sets={k: list(group.refs) for k, group in cfg.token_sets.items()},
                token_candidates=candidates,
                token_protocols=list(TOKEN_PROTOCOLS),
                hypervisors=[
                    d["id"]
                    for d in catalog["devices"]
                    if proxmox_server(d["module"], d)
                ],
                agent_scripts=self.agent_targets(cfg, catalog["devices"]),
            )
        return catalog

    def agent_targets(self, cfg, devices):
        from monitoring.services.snmp_agent import agent_system, supports_agent

        targets = {}
        accounts = {}
        servers = {str(d["id"]): d for d in devices if d["module"] == "server"}

        def add(key, source, systems, credential):
            if (
                source.module != "server"
                or not source.enabled
                or len(systems) != 1
                or None in systems
            ):
                return
            if credential not in cfg.technical_accounts:
                return
            profile = cfg.resolved_profile(source.profile_id)
            if (
                source.port or profile.port or cfg.defaults.port
            ) != 161 or not supports_agent(profile):
                return
            if credential not in accounts:
                try:
                    accounts[credential] = (
                        self._stored_access(cfg, credential).version == "v3"
                    )
                except KeyError:
                    accounts[credential] = False
            if accounts[credential]:
                targets[key] = dict(
                    system=next(iter(systems)), credential_id=credential
                )

        for i, rule in enumerate(cfg.os_rules):
            if rule.module != "server":
                continue
            systems = (
                {agent_system(rule.os_name)}
                if rule.scope == "os"
                else {
                    agent_system(d["type"])
                    for ident, d in servers.items()
                    if rule.matches("server", d)
                    and (not rule.owner or rule.include_future or ident in rule.members)
                }
            )
            add(
                "rule" + str(i),
                rule,
                systems,
                rule.credential_id or cfg.defaults.credential_id,
            )
        for binding in cfg.bindings:
            if (
                binding.source == "device"
                and binding.module == "server"
                and binding.record_id in servers
                and not cfg.excluded(binding)
            ):
                effective, _ = cfg.effective(binding)
                add(
                    "binding" + binding.code,
                    effective,
                    {agent_system(servers[binding.record_id]["type"])},
                    effective.credential_id,
                )
        return targets

    def _assignment(self, cfg, data, actor, remove):
        if (
            not remove
            and isinstance(data, dict)
            and set(data) == {"module", "scope", "os_name", "record_id", "enabled"}
        ):
            if type(data["enabled"]) is not bool:
                raise ValueError
            target = OsRule.model_validate(dict(data, profile_id="toggle")).target
            saved = next((x for x in cfg.os_rules if x.target == target), None)
            if not saved:
                raise KeyError
            saved.enabled = data["enabled"]
            return
        if not isinstance(data, dict) or set(data) - {
            "module",
            "scope",
            "os_name",
            "record_id",
            "profile_id",
            "credential_id",
            "include_future",
            "enabled",
        }:
            raise ValueError
        rule = OsRule.model_validate(data)
        old = next((x for x in cfg.os_rules if x.target == rule.target), None)
        if remove and not old:
            raise KeyError
        if old:
            cfg.os_rules.remove(old)
        if remove:
            if old.scope == "os":
                affected = [
                    b
                    for b in cfg.bindings
                    if b.module == old.module
                    and b.os_name
                    and os_key(b.os_name) == os_key(old.os_name)
                ]
                if any(
                    b.mappings or b.group or b.condition or b.credential_id
                    for b in affected
                ):
                    raise Conflict
                cfg.bindings = [b for b in cfg.bindings if b not in affected]
            return
        profile = cfg.resolved_profile(rule.profile_id)
        access = None
        if profile.protocol in TOKEN_PROTOCOLS:
            if rule.credential_id:
                if rule.credential_id not in cfg.token_sets:
                    raise ValueError("Compte multi-jetons requis")
                require_token_protocol(
                    profile, self._stored_access(cfg, rule.credential_id).username
                )
        else:
            if not rule.credential_id:
                raise ValueError
            access = self._stored_access(cfg, rule.credential_id)
            access.require_protocol(profile)
        catalog = self.assignment_catalog(actor)
        dtype = next(
            (item for item in catalog["types"] if item["code"] == rule.module), None
        )
        if not dtype or (
            rule.scope == "os"
            and os_key(rule.os_name) not in map(os_key, dtype["systems"])
        ):
            raise ValueError
        if old:
            for field in ("port", "history", "timeout_s", "retries", "interval_s"):
                setattr(rule, field, getattr(old, field))
        rule.owner = actor
        if rule.scope == "device":
            rule.include_future = False
        if not rule.include_future:
            for row in catalog["devices"]:
                if rule.matches(row["module"], row):
                    try:
                        rule.members[row["id"]] = destination(row["ip"], [row["ip"]])
                    except (TypeError, ValueError):
                        continue
            if rule.scope == "device":
                if not rule.members:
                    raise ValueError
                if access:
                    access.approved_destination(rule.members[rule.record_id])
        for b in cfg.bindings:
            if b.source != "device" or b.module != rule.module:
                continue
            if (
                rule.scope == "device"
                and b.record_id == rule.record_id
                and not b.os_name
            ):
                raise Conflict
            if (
                rule.scope == "os"
                and b.os_name
                and os_key(b.os_name) == os_key(rule.os_name)
            ):
                b.profile_id = rule.profile_id
        cfg.os_rules.append(rule)

    @asynccontextmanager
    async def read_slot(self):
        def available():
            limit = (
                self._cached_snapshot[0].defaults.concurrency
                if self._cached_snapshot
                else 8
            )
            return self.active_reads < limit

        async with self.slot_condition:
            await self.slot_condition.wait_for(available)
            self.active_reads += 1
        try:
            yield
        finally:
            async with self.slot_condition:
                self.active_reads -= 1
                self.slot_condition.notify_all()

    async def _read_metrics(self, ip, settings, metrics, protocol="snmp"):
        if (settings.get("version") in {"proxmox", "api_token"}) != (
            protocol in TOKEN_PROTOCOLS
        ):
            raise ValueError
        try:
            return await self.drivers[protocol](ip, settings, metrics)
        except Exception as exc:
            quality = "timeout" if isinstance(exc, TimeoutError) else "unavailable"
            return [dict(metric=m.key, quality=quality) for m in metrics]

    def agent_script(self, data, actor):
        from monitoring.services.snmp_agent import generate_script

        if not self.is_admin(actor):
            raise PermissionError
        cfg, revision = self.snapshot()
        if data["revision"] != revision:
            raise Conflict
        if "assignment" in data:
            catalog = self.assignment_catalog(actor)
            target = self.agent_targets(cfg, catalog["devices"]).get(data["assignment"])
            if not target:
                raise Conflict
        else:
            target = data
        code = target["credential_id"]
        self.technical_record(cfg.technical_accounts[code])
        access = self._stored_access(cfg, code)
        if access.version != "v3":
            return {"error": "Sélectionnez un compte technique SNMPv3."}
        return generate_script(
            target["system"], data["source_ip"], access.username, access.auth_protocol
        )

    async def probe_assignment(self, data, actor):
        self.rate_limit(actor)

        def prepare():
            catalog = self.assignment_catalog(actor)
            row = next(
                (
                    r
                    for r in catalog["devices"]
                    if r["module"] == data["module"] and r["id"] == data["record_id"]
                ),
                None,
            )
            cfg, revision = self.snapshot()
            if (
                not row
                or row["ip"] != data["ip"]
                or row["id"] in cfg.disabled_devices.get(row["module"], [])
            ):
                raise Conflict
            credential = data.get("credential_id")
            if cfg.resolved_profile(data["profile_id"]).protocol in TOKEN_PROTOCOLS:
                credential = cfg.token_for(
                    row["module"],
                    row["id"],
                    credential,
                )
                if credential in cfg.token_sets:
                    allowed = self.token_candidates(cfg, [row]).get(credential, [])
                    if device_key(row["module"], row["id"]) not in allowed:
                        raise Conflict
                elif not credential or not proxmox_server(row["module"], row):
                    raise ValueError("Jeton Proxmox manquant")
            if credential in cfg.technical_accounts:
                self.technical_record(cfg.technical_accounts[credential])
            access = self._stored_access(cfg, credential, row["module"], row["id"])
            ip = access.approved_destination(row["ip"])
            profile = cfg.resolved_profile(data["profile_id"])
            access.require_protocol(profile)
            return (
                ip,
                profile,
                revision,
                dict(
                    access.model_dump(),
                    trusted_certificate=cfg.trusted_certificate(
                        row["module"], row["id"], ip
                    )
                    if profile.protocol == "proxmox"
                    else None,
                    port=profile.port or cfg.defaults.port,
                    timeout_s=profile.timeout_s or cfg.defaults.timeout_s,
                    retries=0,
                ),
            )

        async with self.read_slot():
            ip, profile, revision, settings = await asyncio.to_thread(prepare)
            approval = data.get("approve_certificate")
            if approval is not None:
                if profile.protocol != "proxmox" or data.get("revision") != revision:
                    raise Conflict
                pem = await collector_tls.inspect_certificate(ip, settings["timeout_s"])
                if approval != collector_tls.fingerprint(pem):
                    raise Conflict
                collector_tls.describe(pem)
                latest_ip, _, latest, _ = await asyncio.to_thread(prepare)
                if latest_ip != ip or latest != revision:
                    raise Conflict
                trust = collector_tls.TrustedCertificate(
                    module=data["module"],
                    record_id=data["record_id"],
                    ip=ip,
                    pem=pem,
                    approved_by=actor,
                    approved_at=time.time(),
                )
                revision = await asyncio.to_thread(
                    self.change, "certificate", trust, revision, actor=actor
                )
                settings["trusted_certificate"] = pem
            if profile.detect_switch:
                metrics = [m for m in profile.metrics if m.key in IDENTITY]
            elif profile.protocol == "snmp":
                metrics = [
                    Metric(key="uptime", label="Uptime", oid="1.3.6.1.2.1.1.3.0")
                ]
            else:
                metrics = [next(m for m in profile.metrics if m.enabled)]
            rows = await self._read_metrics(ip, settings, metrics, profile.protocol)
            if (
                not approval
                and profile.protocol == "proxmox"
                and rows
                and rows[0]["quality"]
                in {"tls_identity", "tls_untrusted", "tls_changed"}
            ):
                try:
                    pem = await collector_tls.inspect_certificate(
                        ip, settings["timeout_s"]
                    )
                    info = collector_tls.describe(pem)
                except (OSError, ValueError, TimeoutError):
                    return {"quality": rows[0]["quality"]}
                previous = settings["trusted_certificate"]
                if previous == pem:
                    return {"quality": "tls_invalid"}
                return dict(
                    quality=rows[0]["quality"],
                    certificate=info,
                    revision=revision,
                    previous=collector_tls.fingerprint(previous) if previous else None,
                )
        result = {"quality": rows[0]["quality"] if rows else "unavailable"}
        if any(row["quality"] == "ok" for row in rows):
            result["quality"] = "ok"
        if profile.detect_switch:
            result["model"] = next((r["model"] for r in rows if r.get("model")), None)
        if approval:
            result["revision"] = revision
        return result

    def _stored_access(self, cfg, code, module=None, rid=None):
        try:
            model = (
                TokenHeader
                if module is None
                and code in cfg.token_sets
                and not cfg.token_sets[code].refs
                else Access
            )
            ref = cfg.access_ref(code, module, rid) if module is not None else cfg.credentials[code]
            fields = read_credential_fields(self.secrets, ref)
            managed = fields.pop("deployment", None)
            if managed and module is not None:
                fields["username"] = managed["username"]
            access = model.model_validate(fields)
            if access.code == code:
                return access
        except (KeyError, ValueError):
            pass
        raise KeyError("Accès de collecte indisponible")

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
        group = cfg.token_sets.get(code)
        return dict(
            single=bool(group and group.single),
            filter_type=group.filter_type if group else "",
            filter_os=group.filter_os if group else "",
            version="api_token" if code in cfg.token_sets else access.version,
            revision=revision,
            code=code,
            username=access.username,
            auth_protocol=access.auth_protocol or "sha256",
            restricted=bool(access.networks),
            multi_token=code in cfg.token_sets,
            device_ids=list(cfg.token_sets[code].refs)
            if code in cfg.token_sets
            else [],
            device_key=device_key("server", cfg.proxmox_targets[code])
            if code in cfg.proxmox_targets
            else "",
            device_id=cfg.proxmox_targets.get(code, ""),
            in_use=code in cfg.token_sets
            or code in cfg.proxmox_targets
            or any(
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

    def set_technical_identity(self, record_id, data, revision, actor, *, link=None, deployment=None):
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
        data = dict(data)
        if data.get("multi_token") is True:
            if data.get("version") not in {"api_token", "proxmox"} or set(data) - {
                "multi_token",
                "version",
                "username",
                "tokens",
                "remove_ids",
                "single",
                "filter_type",
                "filter_os",
            }:
                raise ValueError
            updates = data.get("tokens", {})
            if not isinstance(updates, dict):
                raise ValueError
            owners = self._token_owners(cfg)
            changed = {
                device_key(row["module"], row["id"]): row
                for row in self._inventory_catalog(actor)["devices"]
                if device_key(row["module"], row["id"]) in updates
            }
            if updates.keys() - changed.keys() or any(
                owners.get(key) not in (None, existing) for key in updates
            ):
                raise ValueError("Équipement indisponible")
            if updates and existing in cfg.token_sets:
                # A shared account can serve different connectors.
                projected = self.project(cfg, changed.values(), include_pending=True)
                profiles = {profile.code: profile for profile in cfg.profiles}
                for binding in projected.bindings:
                    if (
                        isinstance(binding, AppliedBinding)
                        and binding.enabled
                        and binding.credential_id == existing
                        and not cfg.excluded(binding)
                    ):
                        key = device_key(binding.module, binding.record_id)
                        require_token_protocol(
                            profiles[binding.profile_id], data["username"], updates[key]
                        )
            return self._save_device_tokens(
                cfg, revision, record_id, existing, label, data, deployment=deployment
            )
        if existing in cfg.token_sets:
            if data != {"version": "standard", "detach": True}:
                raise Conflict
            if any(
                level.credential_id == existing
                for level in [cfg.defaults, *cfg.os_rules, *cfg.bindings]
            ):
                raise ValueError("Retirez les associations du compte")
            return self.change(
                "credentials",
                existing,
                revision,
                True,
                actor,
                account=record_id,
                detach_set=True,
            )
        if existing in cfg.proxmox_targets and data.get("version") != "proxmox":
            if data.pop("detach", None) is not True:
                raise Conflict
        if data == {"version": "standard"}:
            if not existing:
                return current
            return self.change(
                "credentials", existing, revision, True, actor, account=record_id
            )
        target = None
        if data.get("version") == "proxmox":
            target = data.pop("device_id", cfg.proxmox_targets.get(existing))
            if not target or not any(
                row["id"] == target and proxmox_server(row["module"], row)
                for row in self.assignment_catalog(actor)["devices"]
            ):
                raise ValueError("Hyperviseur Proxmox requis")
            if cfg.token_for("server", target) not in (None, existing):
                raise Conflict
        if data.get("version") not in ("v2c", "v3", "proxmox") or set(data) - {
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
                    ("auth", "privacy")
                    if previous.version == "v3"
                    else ("auth",)
                    if previous.version == "proxmox"
                    else ("community",)
                ):
                    data.setdefault(key, getattr(previous, key))
        code = existing or "account_" + uuid.uuid4().hex
        return self.change(
            "credentials",
            dict(data, code=code, label=label),
            revision,
            actor=actor,
            account=record_id,
            target=target,
        )

    def _save_device_tokens(self, snapshot, revision, record_id, existing, label, data, *, deployment=None):
        """Apply a partial update. Omitted devices keep their exact vault reference."""
        updates = data.get("tokens", {})
        removed = data.get("remove_ids", [])
        if not isinstance(removed, list) or not all(
            isinstance(r, str) for r in removed
        ):
            raise ValueError
        code = existing or "account_" + uuid.uuid4().hex
        cfg = snapshot.model_copy(deep=True)
        group = cfg.token_sets.get(code)
        refs = dict(group.refs) if group else {}
        previous = None
        if existing:
            previous = self._stored_access(cfg, code)
            if previous.version not in {"api_token", "proxmox"}:
                raise ValueError
            if not group:
                rid = cfg.proxmox_targets.pop(code, None)
                if not rid:
                    raise ValueError
                refs[device_key("server", rid)] = cfg.credentials[code]
        if set(removed) - refs.keys() or set(removed) & updates.keys():
            raise ValueError
        old = set(refs.values())
        if existing:
            old.add(cfg.credentials[code])
        for rid in removed:
            del refs[rid]
        username = data["username"]
        if not isinstance(username, str) or not username.strip():
            raise ValueError("Identifiant requis")
        if previous and username != previous.username and refs.keys() - updates.keys():
            raise ValueError("Remplacez les jetons pour modifier l’identifiant commun")
        pending = {}
        for rid, secret in updates.items():
            access = Access(
                code=code,
                version="api_token",
                username=username,
                auth=secret,
                networks=previous.networks if previous else [],
            )
            ref = ("collector-managed-" if deployment else "collector-") + uuid.uuid4().hex
            refs[rid] = ref
            pending[ref] = access
        if deployment:
            if len(updates) != 1 or removed:
                raise ValueError
            if deployment.trust:
                cfg.trust_certificate(deployment.trust)
        cfg.technical_accounts[code] = record_id
        cfg.token_sets[code] = DeviceTokens(
            refs=refs,
            single=data.get("single", False),
            filter_type=data.get("filter_type", group.filter_type if group else ""),
            filter_os=data.get("filter_os", group.filter_os if group else ""),
        )
        if refs:
            cfg.credentials[code] = next(iter(refs.values()))
        else:
            ref = "collector-" + uuid.uuid4().hex
            pending[ref] = TokenHeader(
                code=code,
                version="api_token",
                username=username,
                networks=previous.networks if previous else [],
            )
            cfg.credentials[code] = ref
        CollectorStore.set_access_label(
            cfg.credentials, cfg.credential_labels, code, label, creating=True
        )
        cfg = Configuration.model_validate(cfg.model_dump())
        written = []
        try:
            with self.store.transaction() as cur:
                _, current = self.store.config(cur, True)
                if revision != current:
                    raise Conflict
                for ref, access in pending.items():
                    written.append(ref)
                    fields = access.model_dump()
                    if deployment:
                        fields["deployment"] = deployment.metadata
                    store_credential_fields(self.secrets, ref, fields)
                self.store.save(cur, cfg.model_dump())
        except Exception:
            for ref in written:
                self.secrets.delete_password(ref)
            raise
        for ref in old - set(refs.values()) - {cfg.credentials[code]}:
            if ref.startswith("collector-"):
                self.secrets.delete_password(ref)
        return revision + 1

    def account_inventory(self):
        cfg, _ = self.snapshot()
        result = []
        systems = {}
        snmp_profiles = {p.code for p in cfg.profiles if p.protocol == "snmp"}
        for rule in cfg.os_rules:
            if (
                rule.scope == "os"
                and rule.enabled
                and (
                    rule.profile_id in snmp_profiles
                    or rule.credential_id in cfg.token_sets
                )
            ):
                systems.setdefault(
                    rule.credential_id or cfg.defaults.credential_id, set()
                ).add(rule.os_name)
        for code in cfg.credentials:
            os_names = sorted(systems.get(code, ()))
            item = dict(
                id=code,
                record_id=cfg.technical_accounts.get(code),
                label=cfg.credential_labels.get(code, code),
                multi_token=code in cfg.token_sets,
                single=code in cfg.token_sets and cfg.token_sets[code].single,
                systems="ProxmoxVE"
                if code in cfg.proxmox_targets
                else ", ".join(os_names),
            )
            try:
                access = self._stored_access(cfg, code)
            except KeyError:
                item.update(protocol="Indisponible")
            else:
                item.update(
                    version=access.version,
                    username=access.username,
                    protocol=f"API · {len(cfg.token_sets[code].refs)} jeton(s)"
                    if code in cfg.token_sets
                    else "API Proxmox VE"
                    if access.version == "proxmox"
                    else "SNMPv2c"
                    if access.version == "v2c"
                    else "SNMPv3 · "
                    + ("SHA-1" if access.auth_protocol == "sha1" else "SHA-256")
                    + " · AES-128",
                )
            result.append(item)
        return result

    def account_secret(self, code, field):
        cfg, _ = self.snapshot()
        group = cfg.token_sets.get(code)
        if group:
            if group.single and field == "auth":
                field = "token-" + next(iter(group.refs))
            if not field.startswith("token-"):
                raise KeyError
            self.technical_record(cfg.technical_accounts[code])
            module, _, rid = field[6:].partition(":")
            return self._stored_access(cfg, code, module, rid).auth
        access = self._stored_access(cfg, code)
        secrets = (
            {"auth": access.auth, "privacy": access.privacy}
            if access.version == "v3"
            else {"auth": access.auth}
            if access.version == "proxmox"
            else {"community": access.community}
        )
        return secrets[field]

    @staticmethod
    def consultation_due(profile, values, defaults, *, temporary=False):
        if not defaults.smart_refresh:
            return set()
        attempts = {}
        for row in values:
            if row["quality"] == "auth_error" and (
                not temporary
                or time.time() - (row.get("attempt") or 0) < defaults.freshness_s
            ):
                return set()
            attempts[row["metric"]] = max(
                row.get("attempt") or 0, attempts.get(row["metric"], 0)
            )
        now = time.time()
        return {
            m.key
            for m in profile.metrics
            if now - attempts.get(m.key, 0)
            >= (
                m.interval_s
                if m.policy == "inventory"
                or m.interval_s > defaults.interval_s
                or (m.policy != "inherit" and m.interval_s > 300)
                else min(m.interval_s, defaults.freshness_s)
            )
        }

    def record(self, source, module, record_id, actor, sequences=False):
        cfg, _ = self.runtime_snapshot()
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
                protocol=profile.protocol,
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
                refresh_due=bool(self.consultation_due(profile, values, cfg.defaults)),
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
        if not rule or rule.owner or not rule.enabled:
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

    def change(
        self,
        section,
        data,
        revision,
        remove=False,
        actor="",
        *,
        account=None,
        target=None,
        detach_set=False,
    ):
        if type(revision) is not int or type(remove) is not bool:
            raise ValueError
        if section == "assignments" and (
            not self.is_admin(actor)
            or not self.permits_source(actor, "device", "", "read")
        ):
            raise PermissionError
        if section == "os_rules":
            if not self.is_admin(actor):
                raise PermissionError
            rule = OsRule.model_validate(data)
            if rule.scope != "os" or rule.owner or rule.members or rule.include_future:
                raise ValueError
            if not remove:
                fields = self.logs.list_type_fields(rule.module)
                options = next(
                    (f["options"] for f in fields if f["field_key"] == "type"), ""
                )
                if os_key(rule.os_name) not in {os_key(x) for x in options.split(",")}:
                    raise ValueError("OS absent du type")
        if section == "bindings" and not remove:
            data = dict(data, owner=actor)
            if str(data.get("code", "")).startswith("auto_"):
                raise ValueError
            data["generation"] = uuid.uuid4().hex
            binding = Binding.model_validate(data)
            self.authorize(actor, binding)
            self.validate_binding(binding, self.snapshot()[0])
        obsolete_set = set()
        obsolete = ref = None
        with self.store.transaction() as cur:
            raw, current = self.store.config(cur, True)
            if revision != current:
                raise Conflict
            cfg = Configuration.load(raw)
            if section == "certificate":
                if not isinstance(
                    data, collector_tls.TrustedCertificate
                ) or not self.is_admin(actor):
                    raise PermissionError
                cfg.trust_certificate(data)
            elif section == "device_mode":
                self._device_mode(cfg, DeviceMode.model_validate(data), actor)
            elif section == "assignments":
                self._assignment(cfg, data, actor, remove)
            elif section == "os_rules":
                old = cfg.os_rule(rule.module, rule.os_name)
                if old and old.owner:
                    raise Conflict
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
                if code in cfg.token_sets:
                    if not (
                        remove
                        and detach_set
                        and account
                        and cfg.technical_accounts.get(code) == account
                    ):
                        raise PermissionError
                    obsolete_set = set(cfg.token_sets.pop(code).refs.values())
                if cfg.technical_accounts.get(code) not in (None, account):
                    raise PermissionError
                if account:
                    if remove:
                        if cfg.technical_accounts.get(code) != account:
                            raise Conflict
                        cfg.proxmox_targets.pop(code, None)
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
                    if account:
                        cfg.proxmox_targets.pop(access.code, None)
                        if access.version == "proxmox" and target:
                            cfg.proxmox_targets[access.code] = target
                            for rule in cfg.os_rules:
                                if (
                                    rule.credential_id == access.code
                                    and cfg.resolved_profile(rule.profile_id).protocol
                                    == "proxmox"
                                ):
                                    rule.credential_id = None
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
                            access.require_protocol(
                                cfg.resolved_profile(binding.profile_id)
                            )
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
            if section in ("profiles", "settings", "os_rules", "credentials"):
                for rule in cfg.os_rules:
                    if (
                        not rule.credential_id
                        and cfg.resolved_profile(rule.profile_id).protocol
                        in TOKEN_PROTOCOLS
                    ):
                        continue
                    credential = rule.credential_id or cfg.defaults.credential_id
                    if not credential or (
                        section == "credentials"
                        and (not ref or credential != access.code)
                    ):
                        continue
                    linked = access if ref else self._stored_access(cfg, credential)
                    profile = cfg.resolved_profile(rule.profile_id)
                    if credential in cfg.token_sets:
                        require_token_protocol(profile, linked.username)
                    else:
                        linked.require_protocol(profile)
            if section in ("profiles", "settings", "os_rules"):
                for item in cfg.bindings:
                    if item.enabled:
                        effective, profile = cfg.effective(item)
                        access = self._stored_access(
                            cfg, effective.credential_id, item.module, item.record_id
                        )
                        access.require_protocol(profile)
                        access.approved_destination(item.approved_ip)
            if ref:
                # A rejected configuration must never leave a new secret in the vault.
                store_credential_fields(self.secrets, ref, access.model_dump())
            self.store.save(cur, cfg.model_dump())
        if obsolete:
            obsolete_set.add(obsolete)
        for ref in obsolete_set:
            if ref.startswith("collector-"):
                self.secrets.delete_password(ref)
        return current + 1

    def resolve(self, code, preview=False, actor=None, capture=None):
        cfg, rev = self.runtime_snapshot()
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
        ref = cfg.access_ref(b.credential_id, b.module, b.record_id)
        if b.credential_id in cfg.technical_accounts:
            self.technical_record(cfg.technical_accounts[b.credential_id])
        access = self._stored_access(cfg, b.credential_id, b.module, b.record_id)
        access.require_protocol(profile)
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
            if (
                profile.protocol == "proxmox"
                and b.credential_id not in cfg.token_sets
                and not proxmox_server(b.module, row)
            ):
                raise Conflict
            if isinstance(b, AppliedBinding):
                winning = self.winning_rule(cfg, b.module, {**row, "id": b.record_id})
                if (
                    not b.enabled
                    or not winning
                    or winning.scope != b.origin
                    or not winning.enabled
                ):
                    raise Conflict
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
                        | {
                            "manufacturer",
                            "device_type",
                            "description",
                            "parent_code",
                            "switch_family",
                            "detect_switch",
                        },
                        True,
                    ),
                    "metrics": {
                        "__all__": {
                            "enabled",
                            "category",
                            "display_order",
                            "highlight",
                            "policy",
                        }
                    },
                }
            )
            + ref
        )
        if profile.detect_switch:
            signature += ":switch:" + json.dumps(
                [(m.key, m._family) for m in profile.metrics]
            )
        if b.port != 161:
            signature += f":{b.port}"
        key = (code, b.record_id, hashlib.sha256(signature.encode()).hexdigest())
        if profile.protocol == "proxmox" and b.source == "device":
            access._trusted_certificate = cfg.trusted_certificate(
                b.module, b.record_id, ip
            )
        return b, profile, access, ip, key, rev

    def batch_plan(self, targets, actor):
        if not isinstance(targets, list) or not 1 <= len(targets) <= 100:
            raise ValueError
        cfg, _ = self.runtime_snapshot()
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
            quality = await self._collect_one(code, actor, scheduled=False)
            return dict(
                code=code,
                record_id=plan[code][2],
                quality="partial" if quality == "skipped" else quality,
            )

        return await asyncio.gather(*(run(code) for code in plan))

    async def _collect_one(self, code, actor, scheduled):
        try:
            values = await self.refresh(
                code, actor=actor, scheduled=scheduled, batch=True
            )
            if not values:
                return "skipped"
            return "ok" if all(v["quality"] == "ok" for v in values) else "partial"
        except Exception:
            self.deadlines.pop(code, None)
            logging.getLogger(__name__).warning(
                "Collecte SNMP impossible pour %s", code
            )
            return "error"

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

    @staticmethod
    def metric_deadlines(profile, rows):
        attempts = {}
        failures = {}
        for value in rows:
            if value["quality"] == "auth_error":
                return {}, {}
            name = value["metric"]
            attempts[name] = max(attempts.get(name, 0), value.get("attempt") or 0)
            failures[name] = max(failures.get(name, 0), value.get("failures", 0))
        return attempts, {
            m.key: attempts.get(m.key, 0)
            + m.interval_s * 2 ** min(4, failures.get(m.key, 0))
            for m in profile.metrics
        }

    def next_collection(self, cfg, revision, b):
        if cfg.paused or not b.enabled or cfg.excluded(b):
            return None
        version, deadline = self.deadlines.get(b.code, (None, None))
        if version != revision:
            # Until the first evaluation, no exact deadline is available.
            return None
        if deadline is None:
            return None
        return cfg.defaults.next_open(max(time.time(), self.next_check or 0, deadline))

    def schedule_status(self, cfg, revision, bindings):
        active = [b for b in bindings if b.enabled and not cfg.excluded(b)]
        dates = [self.next_collection(cfg, revision, b) for b in active]
        return dict(
            last_cycle=self.last_cycle,
            running=self.running_cycle,
            next_cycle=None
            if cfg.paused or not active or not self.next_check
            else cfg.defaults.next_open(max(time.time(), self.next_check)),
            next_collection=min((d for d in dates if d is not None), default=None),
            targets=len({(b.source, b.module, b.record_id) for b in active}),
            timezone=time.strftime("%Z"),
        )

    async def _refresh(self, code, preview, actor, scheduled):
        original = {}
        b, profile, access, ip, key, rev = await asyncio.to_thread(
            self.resolve, code, preview, actor, original
        )
        smart = preview and scheduled
        previous = (
            []
            if preview and not smart
            else await asyncio.to_thread(self.store.samples, key)
        )
        if (
            not preview
            and previous
            and any("write_pending" in row for row in previous[0]["values"])
        ):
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
        attempts, deadlines = self.metric_deadlines(profile, last.values())
        if not preview:
            self.deadlines[code] = (rev, min(deadlines.values(), default=None))
        if scheduled and not deadlines:
            return []
        metrics = [
            m
            for m in profile.metrics
            if not scheduled or deadlines[m.key] <= time.time()
        ]
        cached = []
        if smart:
            defaults = (await asyncio.to_thread(self.snapshot))[0].defaults
            wanted = self.consultation_due(profile, last.values(), defaults)
            cached = [
                v
                for v in self.preview_cache.get((key, rev), [])
                if v["metric"] in wanted and v["attempt"] > attempts.get(v["metric"], 0)
            ]
            missing = (
                self.consultation_due(profile, cached, defaults, temporary=True)
                & wanted
            )
            metrics = [m for m in profile.metrics if m.key in missing]
        due = {m.key for m in metrics}
        if profile.detect_switch and (
            any(m._family for m in metrics) or due.intersection(IDENTITY)
        ):
            due.update(m.key for m in profile.metrics if m._family or m.key in IDENTITY)
        for m in profile.metrics:
            if m.key in due:
                due.update(m.conversion.dependencies())
        metrics = [m for m in profile.metrics if m.key in due]
        if not metrics:
            return cached
        identity = (
            ip,
            b.credential_id,
            profile.code,
            b.port,
            b.timeout_s,
            b.retries,
            rev,
            access._trusted_certificate,
            (b.module, b.record_id) if profile.protocol in TOKEN_PROTOCOLS else None,
            tuple(m.key for m in metrics),
        )

        async def execute():
            async with self.read_slot():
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
                    if scheduled and not preview:
                        current, current_rev = await asyncio.to_thread(self.snapshot)
                        if (
                            current_rev != rev
                            or current.defaults.next_open(started) > started
                        ):
                            raise Conflict
                    return started, await self._read_metrics(
                        ip,
                        dict(
                            access.model_dump(),
                            trusted_certificate=access._trusted_certificate,
                            port=b.port,
                            timeout_s=b.timeout_s,
                            retries=b.retries,
                        ),
                        metrics,
                        profile.protocol,
                    )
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
            if scheduled or actor:
                fresh = [dict(r, attempt=now) for r in results]
                # Only preview rows, no credentials or write decisions. Never persist these readings.
                if len(self.preview_cache) >= 128:
                    self.preview_cache.pop(next(iter(self.preview_cache)))
                merged = [v for v in cached if v["metric"] not in due] + fresh
                self.preview_cache[key, rev] = merged
                if smart:
                    return merged
            return results
        rows = [v for v in last.values() if v["metric"] not in identity[-1]]
        policies = {m.key: m.policy for m in metrics}
        thresholds = {m.key: m.threshold for m in metrics}
        for result in results:
            item = dict(
                result,
                attempt=now,
                field=b.mappings.get(result["metric"], result["metric"]),
            )
            item["archive"] = policies[item["metric"]] in ("inherit", "performance")
            item["mode"] = b.modes.get(result["metric"], "dynamic")
            if item["mode"] == "review":
                item["fingerprint"] = record_fingerprint(b, original)
            old = last.get((item["metric"], item.get("instance", "")), {})
            threshold = thresholds[item["metric"]]
            if item["quality"] == "ok":
                item["last_success"] = now
                if threshold and not item.get("skipped"):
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
            result = await self._publish(b, key, rev, now, rows, original, metrics)
            _, deadlines = self.metric_deadlines(profile, rows)
            self.deadlines[code] = (rev, min(deadlines.values(), default=None))
            return result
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

    async def collect_cycle(self, actor=None, revision=None):
        manual = actor is not None
        if manual:
            if not await asyncio.to_thread(self.is_admin, actor):
                raise PermissionError
            self.rate_limit(actor)
        if self.running_cycle:
            raise Busy
        self.running_cycle = True
        try:
            cfg, rev = await asyncio.to_thread(self.runtime_snapshot, refresh=True)
            if manual and (cfg.paused or type(revision) is not int or revision != rev):
                raise Conflict
            now = time.time()
            if cfg.paused or (not manual and cfg.defaults.next_open(now) > now):
                return
            self.last_cycle = now
            active = [b for b in cfg.bindings if b.enabled and not cfg.excluded(b)]
            if manual:
                active = await asyncio.to_thread(
                    lambda: [b for b in active if self.can_read(actor, b)]
                )
            codes = {b.code for b in active}
            if not manual:
                self.deadlines = {
                    k: v
                    for k, v in self.deadlines.items()
                    if k in codes and v[0] == rev
                }

            counts = dict(ok=0, error=0, skipped=0)
            if not manual:
                # Avoid loading a fresh snapshot per batch when nothing is due.
                now = time.time()
                pending = [
                    b
                    for b in active
                    if b.code not in self.deadlines
                    or (self.deadlines[b.code][1] or 0) <= now
                ]
                counts["skipped"] = len(active) - len(pending)
                active = pending
            for start in range(0, len(active), 32):
                current, current_rev = await asyncio.to_thread(self.snapshot)
                now = time.time()
                if current_rev != rev or (
                    not manual and current.defaults.next_open(now) > now
                ):
                    counts["skipped"] += len(active) - start
                    break
                batch = active[start : start + 32]
                for status in await asyncio.gather(
                    *(
                        self._collect_one(b.code, actor, scheduled=not manual)
                        for b in batch
                    )
                ):
                    counts["error" if status == "partial" else status] += 1
            return counts
        finally:
            self.running_cycle = False

    async def run(self):
        while True:
            self.next_check = time.time() + 15
            await asyncio.sleep(15)
            self.next_check = None
            try:
                cfg, _ = await asyncio.to_thread(self.snapshot)
                if cfg.paused:
                    continue
                await self.collect_cycle()
                await asyncio.to_thread(
                    self.store.retain, time.time() - cfg.defaults.retention_days * 86400
                )
            except Busy:
                continue
            except Exception:
                logging.getLogger(__name__).warning("Planificateur SNMP indisponible")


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
