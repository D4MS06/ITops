"""Configure an explicit audit view through the shared module schema (preview by default)."""
import argparse
from datetime import datetime, timezone
import inspect
import json
from pathlib import Path

from monitoring.services.module_views import DEFAULT_COLUMNS, normalize_module_views
from monitoring.storage.mariadb_manager import MariaDBFileManager


def configure(*, module: str, field: str, label: str, view_id: str = "audits-hebdomadaires", apply: bool = False) -> dict:
    store = MariaDBFileManager()
    if store.host not in {"127.0.0.1", "localhost"} or store.db_name != "network_monitoring":
        raise ValueError("Ce script est limité à la base locale de développement network_monitoring.")
    service = store.get_custom_service(code=module)
    if not service or store.is_system_custom_service_code(module):
        raise ValueError("Choisissez un module personnalisé existant.")
    fields = [dict(f) for f in service.get("fields", [])]
    tracked = next((f for f in fields if f["field_key"] == field and f.get("field_kind") == "list"), None)
    if tracked is None:
        raise ValueError("Choisissez un champ liste du module.")
    tracked["track_history"] = True
    config = json.loads(service.get("treeview_config") or "{}")
    tile = config.setdefault("tile", {})
    views = list(tile.get("linked_views") or [])
    existing = next((v for v in views if v.get("id") == view_id), None)
    if existing and (existing.get("field_key") != field or existing.get("source") != "audits"):
        raise ValueError("Une autre vue utilise cet identifiant ; aucune configuration n'a été remplacée.")
    if not existing:
        views.append({"id":view_id,"label":label,"source":"audits","field_key":field,
                      "group_by":"week_author","columns":DEFAULT_COLUMNS,"enabled":True,"allow_create":True})
    tile["linked_views"] = normalize_module_views(views, fields)
    report = {"module": module, "view": view_id, "field": field, "apply": apply,
              "new_view": not bool(existing), "records_modified": 0}
    if apply:
        backup_dir = Path(__file__).resolve().parents[1] / "exports"
        backup_dir.mkdir(exist_ok=True)
        backup = backup_dir / f"module_views_before_{module}_{datetime.now(timezone.utc):%Y%m%dT%H%M%S%f}.json"
        backup.write_text(json.dumps(service,ensure_ascii=False,indent=2),encoding="utf-8")
        args = {k:service[k] for k in inspect.signature(store.save_custom_service).parameters if k in service}
        args.update(fields=fields,treeview_config=json.dumps(config,ensure_ascii=False))
        store.save_custom_service(**args)
        saved = store.get_custom_service(code=module)
        assert json.loads(saved["treeview_config"])["tile"]["linked_views"] == tile["linked_views"]
        report["backup"] = str(backup)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module", required=True)
    parser.add_argument("--field", required=True)
    parser.add_argument("--label", default="Audits hebdomadaires")
    parser.add_argument("--view-id", default="audits-hebdomadaires")
    parser.add_argument("--apply", action="store_true")
    print(json.dumps(configure(**vars(parser.parse_args())),ensure_ascii=True))
