"""Import the supplied JEI inventory into the local development database only."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import uuid

from monitoring.services.cartography import prepare_cartography_fields
from monitoring.services.custom_service_records_tabular import infer_custom_service_records_from_rows
from monitoring.services.custom_service_schema import normalize_service_fields, validate_record_values
from monitoring.services.tabular_io import normalize_header_key, parse_tabular_file
from monitoring.storage.mariadb_manager import MariaDBFileManager

CODE = "journaux_electroniques"
LABEL = "Journaux électroniques d’information (JEI)"


def prepare_inventory(source: Path) -> tuple[list[dict], list[dict]]:
    headers, rows = parse_tabular_file(filename=source.name, content_bytes=source.read_bytes())
    prefixes = {"nom": "nom", "matricule": "matricule", "date_aquisition": "date_acquisition",
                "date_acquisition": "date_acquisition", "coordonnees_gps": "gps_coordinates",
                "sens_de_la_tournee": "ordre_tournee", "statut": "statut", "commentaire": "commentaire"}
    mappings = []
    for header in headers:
        normalized = normalize_header_key(header)
        target = next((target for prefix, target in prefixes.items() if normalized.startswith(prefix)), None)
        if target is None:
            raise ValueError(f"Colonne non reconnue : {header}")
        mappings.append({"source_column": header, "target_field": target})
    if {m["target_field"] for m in mappings} != set(prefixes.values()):
        raise ValueError("L'inventaire ne contient pas les sept colonnes attendues.")
    status_header = next(i for i, m in enumerate(mappings) if m["target_field"] == "statut")
    statuses = list(dict.fromkeys(row[status_header] for row in rows if len(row) > status_header and row[status_header]))
    fields = normalize_service_fields(prepare_cartography_fields([
        {"field_key": "nom", "label": "Nom", "required": True},
        {"field_key": "matricule", "label": "Matricule", "required": True, "unique_value": True},
        {"field_key": "date_acquisition", "label": "Date d’acquisition", "field_kind": "date"},
        {"field_key": "ordre_tournee", "label": "Ordre de tournée", "field_kind": "decimal"},
        {"field_key": "statut", "label": "Statut", "field_kind": "list", "options": ",".join(statuses), "quick_filter": True},
        {"field_key": "commentaire", "label": "Commentaire"},
    ], {"cartography": {"enabled": True}}, []))
    parsed, _count, _columns, issues = infer_custom_service_records_from_rows(
        headers=headers, rows=rows, fields=fields, column_mappings=mappings)
    errors = [issue for issue in issues if issue != "Mapping manuel applique."]
    if errors:
        raise ValueError(" ; ".join(errors))
    records, seen = [], set()
    for row in parsed:
        values = validate_record_values(fields=fields, values=row["values"], fill_defaults=True)
        reference = values["matricule"].strip().casefold()
        if reference in seen:
            raise ValueError(f"Matricule en doublon : {values['matricule']}")
        seen.add(reference)
        records.append({"id": uuid.uuid5(uuid.NAMESPACE_URL, f"itops/{CODE}/{reference}").hex, "values": values})
    return fields, records


def install(source: Path, *, apply: bool = False) -> dict:
    if os.environ.get("NMP_MARIADB_HOST") not in {"127.0.0.1", "localhost"} or os.environ.get("NMP_DEV_SKIP_SETUP_WIZARD") != "1":
        raise ValueError("Importer uniquement avec la configuration explicite de développement local.")
    fields, records = prepare_inventory(source)
    store = MariaDBFileManager()
    existing = store.get_custom_service(code=CODE)
    previous_records = store.list_custom_service_records(service_code=CODE, include_trashed=True) if existing else []
    previous = {str(r["id"]): r for r in previous_records}
    if existing:
        if existing.get("label") != LABEL or not json.loads(existing.get("treeview_config") or "{}").get("tile", {}).get("cartography", {}).get("enabled"):
            raise ValueError("Un module de même code existe avec une autre configuration ; aucun écrasement.")
        for record in previous_records:
            expected = next((r for r in records if r["id"] == str(record["id"])), None)
            if expected is None or any(str(record.get("values", {}).get(k, "")) != v for k, v in expected["values"].items()) or record.get("trashed_at"):
                raise ValueError("Les fiches existantes diffèrent de la source ; aucun écrasement.")
    report = {"module": CODE, "source": source.name, "rows": len(records),
              "geolocated": sum(bool(r["values"]["gps_coordinates"]) for r in records),
              "create": sum(r["id"] not in previous for r in records), "apply": apply}
    if not apply:
        return report
    backup = Path(__file__).resolve().parents[1] / "exports" / f"jei_avant_{datetime.now(timezone.utc):%Y%m%d_%H%M%S_%f}.json"
    backup.parent.mkdir(exist_ok=True)
    backup.write_text(json.dumps({"source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "module": existing, "records": previous_records, "import": report}, ensure_ascii=False, indent=2), encoding="utf-8")
    if not existing:
        store.save_custom_service(code=CODE, label=LABEL, is_active=True, credentials_enabled=False,
            child_enabled=False, child_label="Éléments liés", sort_order=1000, fields=fields,
            icon="screen", color="#2563eb", owner_subject="sa", create_only=True,
            treeview_config=json.dumps({"tile": {"cartography": {"enabled": True}, "show_count": True,
                "form_layout": {"multiline_field_keys": ["commentaire"]}}}, ensure_ascii=False))
    for record in records:
        if record["id"] not in previous:
            store.save_custom_service_record(service_code=CODE, record_id=record["id"], values=record["values"],
                children=[], change_source="import", changed_by="sa")
    saved = store.list_custom_service_records(service_code=CODE)
    if len(saved) != len(records):
        raise RuntimeError("Le nombre de fiches enregistrées diffère du nombre attendu.")
    report["saved"] = len(saved)
    report["backup"] = str(backup)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--apply", action="store_true", help="Sans cette option, prévisualisation uniquement.")
    args = parser.parse_args()
    print(json.dumps(install(args.source, apply=args.apply), ensure_ascii=False))
