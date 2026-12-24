import json
import time
from contextlib import contextmanager
from contextvars import ContextVar


_approved = ContextVar("collector_assignment", default=None)


@contextmanager
def collector_assignment(binding, patch):
    token = _approved.set(
        (binding.source, binding.module, binding.record_id, dict(patch))
    )
    try:
        yield
    finally:
        _approved.reset(token)


def managed_fields(cur, source, module=None, record_id=None):
    sql = "SELECT module_code,record_id,field_key FROM collector_managed WHERE source_kind=%s"
    args = [source]
    if module is not None:
        sql += " AND module_code=%s AND record_id=%s"
        args.extend([module, record_id])
    cur.execute(sql + " LOCK IN SHARE MODE", tuple(args))
    return cur.fetchall()


def protect_fields(source, module, record_id, keys, old, new):
    approved = _approved.get()
    allowed = (
        approved[3] if approved and approved[:3] == (source, module, record_id) else {}
    )
    for key in keys:
        if old.get(key) != new.get(key) and (
            key not in allowed or new.get(key) != allowed[key]
        ):
            raise ValueError("Champ en lecture seule géré par SNMP.")


def protect_device(cur, module, record_id, new, managed=None):
    if managed is None:
        managed = managed_fields(cur, "device", module, record_id)
    if not managed:
        return
    cur.execute(
        "SELECT custom_data FROM devices WHERE dtype=%s AND id=%s FOR UPDATE",
        (module, record_id),
    )
    row = cur.fetchone()
    if row:
        protect_fields(
            "device",
            module,
            record_id,
            [r[2] for r in managed],
            json.loads(row[0] or "{}"),
            new,
        )


def os_key(label):
    value = " ".join(label.split()).casefold()
    return "synology dsm" if value == "dsm" else value


class CollectorStore:
    @staticmethod
    def set_access_label(credentials, labels, code, label, creating=False):
        if (
            not isinstance(code, str)
            or not isinstance(label, str)
            or not 1 <= len(label.strip()) <= 128
        ):
            raise ValueError("Nom d’accès invalide")
        if not creating and code not in credentials:
            raise KeyError(code)
        if any(
            other != code
            and labels.get(other, other).casefold() == label.strip().casefold()
            for other in credentials
        ):
            raise ValueError("Nom d’accès déjà utilisé")
        labels[code] = label.strip()

    @classmethod
    def rename_account(cls, cur, record_id, label):
        cfg, _ = cls.config(cur, True)
        code = next(
            (k for k, v in cfg.get("technical_accounts", {}).items() if v == record_id),
            None,
        )
        if code:
            cls.set_access_label(
                cfg["credentials"], cfg.setdefault("credential_labels", {}), code, label
            )
            cls.save(cur, cfg)

    @classmethod
    def detach(cls, cur, source, module=None, record_id=None):
        cfg, _ = cls.config(cur, True)
        if (
            source == "custom"
            and module == "technical_accounts"
            and record_id in cfg.get("technical_accounts", {}).values()
        ):
            raise ValueError(
                "Retirez les associations SNMP et repassez ce compte en Standard avant suppression."
            )
        bindings = cfg.get("bindings", [])
        remaining = [
            b
            for b in bindings
            if not (
                b["source"] == source
                and (module is None or b["module"] == module)
                and (record_id is None or b["record_id"] == record_id)
            )
        ]
        rules = cfg.get("os_rules", [])
        kept = [
            r
            for r in rules
            if not (
                source == "device"
                and record_id is None
                and (module is None or module == r["module"])
            )
        ]
        disabled = cfg.get("disabled_devices", {})
        changed = False
        if source == "device":
            for key, ids in list(disabled.items()):
                if module is not None and key != module:
                    continue
                if record_id is not None and record_id not in ids:
                    continue
                changed = True
                if record_id is None or len(ids) == 1:
                    del disabled[key]
                else:
                    ids.remove(record_id)
        if source == "device" and record_id is not None:
            for rule in kept[:]:
                if module is not None and rule["module"] != module:
                    continue
                if rule.get("record_id") == record_id:
                    kept.remove(rule)
                elif record_id in rule.get("members", {}):
                    del rule["members"][record_id]
                    changed = True
        if changed or len(remaining) != len(bindings) or len(kept) != len(rules):
            cls.save(cur, dict(cfg, bindings=remaining, os_rules=kept))

    @classmethod
    def check_schema(cls, cur, source, module, fields):
        cfg, _ = cls.config(cur, True)
        available = {f["field_key"]: f for f in fields}
        if source == "device":
            available.update({"ip": {}, "name": {}})
            options = available.get("type", {}).get("options") or ""
            labels = {os_key(x) for x in options.split(",")}
            if any(
                rule["module"] == module
                and rule.get("scope", "os") == "os"
                and os_key(rule["os_name"]) not in labels
                for rule in cfg.get("os_rules", [])
            ):
                raise ValueError(
                    "Détacher le profil SNMP avant de supprimer ou renommer cet OS."
                )
        for b in cfg.get("bindings", []):
            if b["source"] != source or b["module"] != module:
                continue
            required = {b["address_field"]}
            if b.get("condition"):
                required.add(b["condition"]["field"])
            for key, mode in b["modes"].items():
                if mode == "dynamic":
                    continue
                destination = b["mappings"][key]
                field = available.get(destination, {})
                kinds = (
                    ("text", "decimal") if source == "custom" else ("text", "textarea")
                )
                if (
                    field.get("unique_value")
                    or field.get("field_kind", "text") not in kinds
                ):
                    raise ValueError("Champ incompatible avec une affectation SNMP.")
                required.add(destination)
            if required - available.keys():
                raise ValueError(
                    "Un champ utilisé par SNMP doit être réaffecté avant suppression."
                )

    def __init__(self, manager):
        self.manager = manager

    @contextmanager
    def transaction(self):
        self.manager._ensure_database()
        with self.manager._connect() as conn, conn.cursor() as cur:
            yield cur
            conn.commit()

    @staticmethod
    def config(cur, lock=False):
        if lock:
            cur.execute(
                "INSERT IGNORE INTO collector_state(scope,payload) VALUES ('config','{}')"
            )
        cur.execute(
            "SELECT payload,revision FROM collector_state WHERE scope='config'"
            + (" FOR UPDATE" if lock else "")
        )
        row = cur.fetchone()
        return (json.loads(row[0]), row[1]) if row else ({}, 0)

    @staticmethod
    def save(cur, config):
        cur.execute("DELETE FROM collector_managed")
        managed = []
        for b in config["bindings"]:
            if not b["enabled"] or (
                b["source"] == "device"
                and b["record_id"]
                in config.get("disabled_devices", {}).get(b["module"], [])
            ):
                continue
            for name, mode in b["modes"].items():
                if mode == "managed":
                    managed.append(
                        (b["source"], b["module"], b["record_id"], b["mappings"][name])
                    )
        if managed:
            cur.executemany(
                "INSERT INTO collector_managed(source_kind,module_code,record_id,field_key) VALUES (%s,%s,%s,%s)",
                managed,
            )
        cur.execute(
            "UPDATE collector_state SET payload=%s, revision=revision+1 WHERE scope='config'",
            (json.dumps(config),),
        )

    def device_inventory(self, *, include_web=False, target=None):
        with self.transaction() as cur:
            columns = "dtype,id,name,ip,subtype"
            if include_web:
                columns += (
                    ",web_url,CASE WHEN dtype='switch' THEN "
                    "JSON_VALUE(custom_data, '$.web_direct_no_proxy') END"
                )
            where = " WHERE id=%s" if target is not None else ""
            cur.execute(f"SELECT {columns} FROM devices{where} ORDER BY dtype,name,id",
                        (target,) if target is not None else ())
            devices = []
            for t, i, n, ip, subtype, *web in cur.fetchall():
                device = dict(module=t, id=str(i), name=n or "", ip=ip or "", type=subtype or "")
                if include_web:
                    address, direct = web
                    # Keep credentials and session parameters out of the token catalog.
                    address = (address or "").partition("#")[0].partition("?")[0].strip()
                    if address and "@" not in address:
                        device["web_url"] = address
                        if direct is not None:
                            device["custom_data"] = {"web_direct_no_proxy": direct}
                devices.append(device)
            return devices

    def device_types(self):
        with self.transaction() as cur:
            cur.execute(
                "SELECT t.code,t.label,f.options FROM device_types t LEFT JOIN device_type_fields f "
                "ON f.type_code=t.code AND f.field_key='type' ORDER BY t.sort_order,t.label"
            )
            return [
                dict(
                    code=code,
                    label=label,
                    systems=[s.strip() for s in (opts or "").split(",") if s.strip()],
                )
                for code, label, opts in cur.fetchall()
            ]

    def latest_runs(self, codes):
        if not codes:
            return {}
        with self.transaction() as cur:
            cur.execute(
                "SELECT binding_id,started,outcome FROM (SELECT binding_id,started,outcome,"
                "ROW_NUMBER() OVER (PARTITION BY binding_id ORDER BY started DESC) AS position_in_runs "
                "FROM collector_runs WHERE binding_id IN %s) AS ranked WHERE position_in_runs=1",
                (tuple(codes),),
            )
            return {
                code: dict(started=started, outcome=outcome)
                for code, started, outcome in cur.fetchall()
            }

    def samples(self, key, limit=1):
        with self.transaction() as cur:
            cur.execute(
                "SELECT sequence,observed,payload FROM collector_samples WHERE "
                "binding_id=%s AND record_id=%s AND generation=%s ORDER BY sequence DESC LIMIT %s",
                (*key, limit),
            )
            return [
                dict(sequence=i, observed_at=t, values=json.loads(data))
                for i, t, data in cur.fetchall()
            ]

    def lease(self, scope, ttl=45):
        with self.transaction() as cur:
            cur.execute(
                "INSERT IGNORE INTO collector_state(scope,payload) VALUES (%s,'0')",
                (scope,),
            )
            cur.execute(
                "SELECT payload,revision FROM collector_state WHERE scope=%s FOR UPDATE",
                (scope,),
            )
            expiry, token = cur.fetchone()
            if float(expiry) > time.time():
                return None
            cur.execute(
                "UPDATE collector_state SET payload=%s, revision=revision+1 WHERE scope=%s",
                (str(time.time() + ttl), scope),
            )
            return token + 1

    def release(self, scope, token):
        with self.transaction() as cur:
            cur.execute(
                "UPDATE collector_state SET payload='0' WHERE scope=%s AND revision=%s",
                (scope, token),
            )

    def retain(self, cutoff):
        with self.transaction() as cur:
            cur.execute(
                "DELETE FROM collector_events WHERE observed<%s ORDER BY observed LIMIT 500",
                (cutoff,),
            )
            cur.execute(
                "DELETE FROM collector_runs WHERE started<%s ORDER BY started LIMIT 500",
                (time.time() - 14 * 86400,),
            )
            cur.execute(
                "SELECT a.sequence FROM collector_samples a WHERE a.observed<%s "
                "AND EXISTS (SELECT 1 FROM collector_samples b WHERE b.binding_id=a.binding_id "
                "AND b.record_id=a.record_id AND b.generation=a.generation AND b.sequence>a.sequence) "
                "ORDER BY a.observed LIMIT 500",
                (cutoff,),
            )
            ids = [row[0] for row in cur.fetchall()]
            if ids:
                cur.execute(
                    "DELETE FROM collector_samples WHERE sequence IN %s", (ids,)
                )

    def log(self, code, started, outcome, actor):
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO collector_runs(binding_id,started,duration_ms,outcome,actor) "
                "VALUES (%s,%s,%s,%s,%s)",
                (
                    code,
                    started,
                    max(0, int((time.time() - started) * 1000)),
                    outcome,
                    actor,
                ),
            )

    def reports(self, codes):
        if not codes:
            return {"summary": {}, "runs": []}
        with self.transaction() as cur:
            cur.execute(
                "SELECT outcome,COUNT(*),AVG(duration_ms) FROM collector_runs WHERE binding_id IN %s "
                "AND started>%s GROUP BY outcome",
                (codes, time.time() - 86400),
            )
            summary = {
                k: dict(count=n, average_ms=round(ms)) for k, n, ms in cur.fetchall()
            }
            cur.execute(
                "SELECT binding_id,started,duration_ms,outcome FROM collector_runs "
                "WHERE binding_id IN %s ORDER BY started DESC LIMIT 100",
                (codes,),
            )
            runs = [
                dict(code=c, started=t, duration_ms=d, outcome=o)
                for c, t, d, o in cur.fetchall()
            ]
            return dict(summary=summary, runs=runs)

    def events(self, key):
        with self.transaction() as cur:
            cur.execute(
                "SELECT id,observed,metric,instance_id,category,transition_kind FROM collector_events "
                "WHERE binding_id=%s AND generation=%s ORDER BY id DESC LIMIT 100",
                (key[0], key[2]),
            )
            return [
                dict(
                    id=str(i),
                    observed_at=t,
                    metric=m,
                    instance=n,
                    category=c,
                    transition=s,
                )
                for i, t, m, n, c, s in cur.fetchall()
            ]

    def decide(self, key, sequence, revision, rows):
        with self.transaction() as cur:
            if self.config(cur, True)[1] != revision:
                return False
            cur.execute(
                "SELECT MAX(sequence) FROM collector_samples WHERE binding_id=%s AND record_id=%s "
                "AND generation=%s",
                key,
            )
            if cur.fetchone()[0] != sequence:
                return False
            cur.execute(
                "UPDATE collector_samples SET payload=%s WHERE sequence=%s",
                (json.dumps(rows), sequence),
            )
            return True

    def publish(self, key, revision, now, rows, history):
        with self.transaction() as cur:
            if self.config(cur, True)[1] != revision:
                return False
            cur.execute(
                "SELECT observed,sequence,payload FROM collector_samples WHERE binding_id=%s AND record_id=%s "
                "AND generation=%s ORDER BY sequence DESC LIMIT 1",
                key,
            )
            latest = cur.fetchone()
            if latest and latest[0] >= now:
                return False
            if history and latest:
                # The newest sample is always complete. Keep only the points measured
                # in this cycle when it becomes a historical sample.
                previous = json.loads(latest[2])
                archive = [
                    v
                    for v in previous
                    if v.get("archive", True)
                    and v.get("attempt", latest[0]) == latest[0]
                ]
                if not archive:
                    cur.execute(
                        "DELETE FROM collector_samples WHERE sequence=%s", (latest[1],)
                    )
                elif len(archive) != len(previous):
                    cur.execute(
                        "UPDATE collector_samples SET payload=%s WHERE sequence=%s",
                        (json.dumps(archive), latest[1]),
                    )
            if not history:
                cur.execute(
                    "DELETE FROM collector_samples WHERE binding_id=%s AND record_id=%s",
                    key[:2],
                )
            cur.execute(
                "INSERT INTO collector_samples(binding_id,record_id,generation,observed,payload) "
                "VALUES (%s,%s,%s,%s,%s)",
                (*key, now, json.dumps(rows)),
            )
            sample_id = cur.lastrowid
            events = []
            for row in rows:
                if row.get("attempt") != now:
                    continue
                transitions = {
                    "threshold": row.get("alert", {}).get("transition"),
                    "availability": row.get("connection_event"),
                }
                for category, transition in transitions.items():
                    if transition:
                        events.append(
                            (
                                key[0],
                                key[2],
                                sample_id,
                                now,
                                row["metric"],
                                row.get("instance", ""),
                                category,
                                transition,
                            )
                        )
            if events:
                cur.executemany(
                    "INSERT INTO collector_events(binding_id,generation,sample_id,observed,"
                    "metric,instance_id,category,transition_kind) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    events,
                )
            return True
