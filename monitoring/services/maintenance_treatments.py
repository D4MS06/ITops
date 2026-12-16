"""Preview, encrypted-backup authorization and transactional maintenance."""
import hashlib
import hmac
import json
import logging
import time
from threading import Lock

from monitoring.services.custom_service_index import delete_record_index, upsert_record_index
from monitoring.services.database_maintenance import gps, legacy_duplicates, legacy_key, maintenance_record_version
from monitoring.storage import database_maintenance as storage


_RECEIPTS = {}
_LOCK = Lock()
TTL = 900
_LOG = logging.getLogger(__name__)


class MaintenanceConflict(ValueError):
    pass


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _session_key(manager, session):
    return _digest([manager.db_name, session.subject, session.token])


def _eligible(action, fields, config, rows):
    source, target, kind = action.source, action.target, action.kind
    if not action.module or action.module != action.module.strip().lower():
        raise MaintenanceConflict("Code de module invalide.")
    if kind == "delete_record":
        row = next((row for row in rows if row[0] == action.record_id), None)
        if not row or maintenance_record_version(row) != action.record_version:
            raise MaintenanceConflict("Fiche absente ou modifiée. Rouvrez le constat.")
        return [action.record_id]
    if kind != "reindex":
        if not legacy_key(source) or source in {key.casefold() for key in fields} or source.casefold() in str(config).casefold():
            raise MaintenanceConflict("Champ configuré, protégé ou référencé par le module.")
        if kind == "legacy_gps" and fields.get(target) != "gps":
            raise MaintenanceConflict("La destination GPS n’est plus configurée.")
    selected = []
    for record_id, raw, _, sync, indexed in rows:
        try:
            values = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(values, dict):
            continue
        if kind == "reindex":
            if indexed != action.module:
                selected.append(record_id)
            continue
        if sync or source not in values:
            continue
        old = values[source]
        if kind == "empty_legacy":
            if old is None or isinstance(old, str) and not old.strip():
                selected.append(record_id)
        elif kind == "legacy_gps":
            position = gps(old)
            if position and position == gps(values.get(target)):
                selected.append(record_id)
    return selected


def link_details(manager, source, target):
    with manager._connect() as connection:
        rows = storage.orphan_links(manager, connection, source, target)
    version = maintenance_record_version(rows)
    for code, side in ((source, "left"), (target, "right")):
        if rows and manager.relation_system_entity_target_kind(code):
            records = manager._system_relation_records_map(
                service_code=code, record_ids=sorted({r[side] for r in rows}))
            for row in rows:
                values = records.get(row[side], {}).get("values", {})
                name = values.get("display_name") or values.get("name") or values.get("login")
                if name:
                    row[side] = f"{name} · {row[side]}"
    return [dict(id=str(r["id"]), comparison_version=version, label=r["left"], value=r["right"],
                 missing=", ".join(r["missing"]), eligible=not r["protected"],
                 treatment="Protégé" if r["protected"] else "Retrait possible")
            for r in rows]


def _orphans(manager, connection, action, *, lock=False):
    if action.kind == "orphan_indexes":
        return storage.index_orphans(connection, lock=lock)
    rows = storage.orphan_links(manager, connection, action.module, action.target, lock=lock)
    if action.record_version and action.record_version != maintenance_record_version(rows):
        raise MaintenanceConflict("Les liens ont changé. Rouvrez le constat avant de poursuivre.")
    return [row for row in rows if not row["protected"]]


def _plan(action, inputs):
    if action.kind == "legacy_duplicates":
        if action.record_version and action.record_version != maintenance_record_version(inputs):
            raise MaintenanceConflict("Les fiches ont changé. Rouvrez le constat avant de poursuivre.")
        candidates = [(key, keeper) for key, (_, keeper) in legacy_duplicates(action.source, inputs).items() if keeper]
    elif action.kind in {"orphan_indexes", "orphan_links"}:
        candidates = inputs
    else:
        candidates = _eligible(action, *inputs)
    if not candidates:
        raise MaintenanceConflict("Aucun élément admissible. Relancez l’audit. Les fiches synchronisées sont protégées du nettoyage.")
    result = {"count": len(candidates), "version": _digest([action.model_dump(), inputs])}
    if action.kind == "delete_record":
        result["trash"] = any(row[0] == action.record_id and row[3] for row in inputs[2])
    return result, candidates


def preview(manager, action):
    if action.kind in {"orphan_indexes", "orphan_links"}:
        with manager._connect() as connection:
            inputs = _orphans(manager, connection, action)
    elif action.kind == "legacy_duplicates":
        inputs = storage.duplicate_inputs(manager, action.module)
    else:
        inputs = storage.maintenance_rows(manager, action.module)
    return _plan(action, inputs)[0]


def _check(actual, expected):
    if actual["version"] != expected:
        raise MaintenanceConflict("Les données ont changé. Relancez l’audit et créez une nouvelle sauvegarde.")


def prepare_backup(manager, session, plan, create_verified):
    key = _session_key(manager, session)
    _check(preview(manager, plan.action), plan.version)
    content = create_verified()
    _check(preview(manager, plan.action), plan.version)
    digest = hashlib.sha256(content).hexdigest()
    with _LOCK:
        now = time.monotonic()
        for old in [k for k, item in _RECEIPTS.items() if item[0] <= now]:
            del _RECEIPTS[old]
        _RECEIPTS[key] = (now + TTL, plan.version, digest)
    return content


def _consume(manager, session, payload):
    key = _session_key(manager, session)
    with _LOCK:
        receipt = _RECEIPTS.get(key)
        if (not receipt or receipt[0] <= time.monotonic() or receipt[1] != payload.version
                or not hmac.compare_digest(receipt[2], payload.backup_sha256)):
            raise MaintenanceConflict("Sauvegarde obligatoire, expirée ou différente. Vérifiez le fichier de cette opération.")
        del _RECEIPTS[key]


def _apply_module(manager, action, version, delete=None):
    code = action.module
    rows = storage.maintenance_rows(manager, code)[2]
    with manager.record_automation_transaction(service_code=code, inventory_ids=[row[0] for row in rows]) as store:
        if store is None:
            raise MaintenanceConflict("Inventaire modifié. Relancez l’audit.")
        reader = storage.duplicate_inputs if action.kind == "legacy_duplicates" else storage.maintenance_rows
        inputs = reader(store, code, lock=True)
        plan, ids = _plan(action, inputs)
        _check(plan, version)
        if action.kind == "legacy_duplicates":
            for key, keeper in ids:
                storage.trash_duplicate(store, code, key, keeper)
                delete_record_index(manager=store, record_id=key)
            return len(ids)
        if action.kind == "delete_record":
            if delete is None:
                raise MaintenanceConflict("Suppression non autorisée.")
            delete(store, code, action.record_id)
            return 1
        service = store.get_custom_service(code=code)
        selected = set(ids)
        if action.kind != "reindex":
            for record_id in ids:
                storage.remove_legacy_value(store, code, record_id, action.source)
        for record in store.list_custom_service_records(service_code=code):
            if record["id"] in selected:
                if action.kind != "reindex" and action.source in record["values"]:
                    raise MaintenanceConflict("Vérification du nettoyage impossible.")
                upsert_record_index(manager=store, service=service, record=record)
                selected.remove(record["id"])
        if selected:
            raise MaintenanceConflict("Réindexation incomplète. Aucune modification appliquée.")
    return plan["count"]


def apply(manager, session, payload, delete=None):
    _consume(manager, session, payload)
    action = payload.action
    if action.kind in {"orphan_indexes", "orphan_links"}:
        with manager._connect() as connection:
            try:
                rows = _orphans(manager, connection, action, lock=True)
                plan, _ = _plan(action, rows)
                _check(plan, payload.version)
                if action.kind == "orphan_links":
                    storage.remove_link_orphans(connection, rows)
                else:
                    storage.remove_index_orphans(connection, rows)
                connection.commit()
                count = len(rows)
            except BaseException:
                connection.rollback()
                raise
    elif action.kind == "delete_record":
        count = _apply_module(manager, action, payload.version, delete)
    else:
        count = _apply_module(manager, action, payload.version)
    _LOG.info("Maintenance actor=%r action=%s module=%r source=%r count=%d",
              session.subject, action.kind, action.module, action.source, count)
    return {"updated": count}
