"""Configured module views over the shared record index, history and field controls."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import re
from uuid import UUID

from monitoring.services.conditional_formatting import SENSITIVE_FIELD_KEY

COLUMNS = {
    "week": "Semaine", "record_label": "Fiche", "field_label": "Champ",
    "old_value": "Valeur précédente", "new_value": "Valeur constatée", "changed_at": "Date du contrôle",
    "changed_by": "Réalisé par", "audit_comment": "Commentaire", "result": "Évolution",
}
DEFAULT_COLUMNS = ["record_label", "old_value", "new_value", "changed_at", "changed_by", "audit_comment", "result"]


def view_columns(source: str, fields: list[dict]) -> dict[str, str]:
    if source == "records":
        return {f"field:{f['field_key']}": f.get("label") or f["field_key"]
                for f in fields if f.get("field_key") and not SENSITIVE_FIELD_KEY.search(f["field_key"])
                and f.get("field_kind", "text") in {"text", "list", "decimal", "date"}}
    if source == "history":
        return {k: {"new_value": "Nouvelle valeur", "changed_at": "Modifié le", "changed_by": "Modifié par"}.get(k, v)
                for k, v in COLUMNS.items()}
    return dict(COLUMNS)


def eligible_fields(fields: list[dict]) -> list[dict]:
    return [f for f in fields if f.get("track_history") and f.get("field_key")
            and not SENSITIVE_FIELD_KEY.search(f["field_key"])
            and f.get("field_kind", "text") in {"text", "list", "decimal", "date"}]


def normalize_module_views(value: object, fields: list[dict]) -> list[dict]:
    if not isinstance(value, list) or len(value) > 20:
        raise ValueError("Les vues liées doivent être une liste de vingt vues au maximum.")
    available = {f["field_key"]: f for f in eligible_fields(fields)}
    result, ids = [], set()
    for row in value:
        if not isinstance(row, dict):
            raise ValueError("Définition de vue liée invalide.")
        key, label = row.get("id", ""), row.get("label", "")
        source, field = row.get("source", "audits"), row.get("field_key", "")
        allowed_columns = view_columns(source, fields) if isinstance(source, str) else {}
        default_columns = (list(allowed_columns) if source == "records" else
                           [c for c in DEFAULT_COLUMNS if source != "history" or c not in {"audit_comment", "result"}])
        columns = row.get("columns", default_columns)
        grouping = row.get("group_by", "none" if source == "records" else "week_author")
        if (not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", key) or key in ids
                or not isinstance(label, str) or not label.strip() or len(label) > 120
                or not isinstance(source, str) or source not in {"audits", "history", "records"}
                or not isinstance(field, str) or (source != "records" and field not in available)
                or (source == "audits" and available[field].get("field_kind") != "list")
                or not isinstance(grouping, str) or grouping not in {"none", "week", "week_author"}
                or (source == "records" and grouping != "none")
                or not isinstance(columns, list) or not columns or len(columns) > len(allowed_columns)
                or any(not isinstance(c, str) or c not in allowed_columns for c in columns)
                or len(set(columns)) != len(columns)
                or type(row.get("enabled", True)) is not bool
                or type(row.get("allow_create", source == "audits")) is not bool):
            raise ValueError("Vue liée invalide : vérifiez la source, ses champs et les colonnes sélectionnées.")
        result.append({"id": key, "label": label.strip(), "source": source, "field_key": "" if source == "records" else field,
                       "group_by": grouping, "columns": list(columns), "enabled": row.get("enabled", True),
                       "allow_create": source == "audits" and row.get("allow_create", True)})
        ids.add(key)
    return result


def tile_config(service: dict) -> dict:
    return service.get("tile_config") or json.loads(service.get("treeview_config") or "{}").get("tile", {})


def resolve_view(service: dict, view_id: str) -> dict:
    views = normalize_module_views(tile_config(service).get("linked_views", []), service.get("fields", []))
    view = next((v for v in views if v["id"] == view_id and v["enabled"]), None)
    if view is None:
        raise ValueError("Cette vue n'est plus disponible. Rechargez le module.")
    return view


def audit_options(service: dict, payload) -> dict:
    view = resolve_view(service, payload.audit_view_id)
    if view["source"] != "audits" or not view["allow_create"]:
        raise ValueError("Cette vue n'autorise pas l'enregistrement de contrôles.")
    if set(payload.values) != {view["field_key"]} or payload.skip_history_changes:
        raise ValueError("Un contrôle porte uniquement sur le champ de la vue et doit être historisé.")
    try:
        request_id = UUID(payload.audit_request_id).hex
        performed = datetime.fromisoformat(payload.history_changed_at.replace("Z", "+00:00"))
        if performed.tzinfo is None:
            raise ValueError
        if performed > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Identifiant du contrôle ou date du passage invalide (date future interdite).") from None
    return {"force_history_fields": [view["field_key"]], "history_comment": payload.audit_comment,
            "history_request_id": request_id}


def load_view(manager, service: dict, view_id: str, **filters) -> dict:
    view = resolve_view(service, view_id)
    columns = view_columns(view["source"], service.get("fields", []))
    if view["source"] == "records":
        if any(filters.get(k) for k in ("author", "date_from", "date_to")):
            raise ValueError("Les filtres de période et d'auteur sont réservés aux événements historisés.")
        page = manager.query_custom_service_record_index(service_code=service["code"],
            **{key: value for key, value in filters.items() if key in {"search", "limit", "offset"}})
        fields = {f"field:{f['field_key']}": f for f in service.get("fields", []) if f.get("field_key")}
        items = []
        for record in page["items"]:
            row = {"id": record["id"], "record_id": record["id"]}
            for key in view["columns"]:
                value = (record.get("values") or {}).get(fields[key]["field_key"], "")
                labels = fields[key].get("option_labels") or {}
                row[key] = labels.get(str(value), value)
            items.append(row)
        return {**page, "items": items, "groups": [], "view": view,
                "columns": [{"key": key, "label": columns[key]} for key in view["columns"]]}
    for key in ("date_from", "date_to"):
        if filters.get(key):
            try:
                filters[key] = datetime.strptime(filters[key], "%Y-%m-%d").date().isoformat()
            except ValueError:
                raise ValueError("Période invalide : utilisez une date au format année-mois-jour.") from None
    if filters.get("date_from") and filters.get("date_to") and filters["date_from"] > filters["date_to"]:
        raise ValueError("La date de début doit précéder la date de fin.")
    page = manager.query_custom_service_record_history(service_code=service["code"],
        field_key=view["field_key"], audits_only=view["source"] == "audits", group_by=view["group_by"], **filters)
    field = next(f for f in eligible_fields(service.get("fields", [])) if f["field_key"] == view["field_key"])
    labels = field.get("option_labels") or {}
    for row in page["items"]:
        row["field_label"] = field.get("label") or field["field_key"]
        row["result"] = "Valeur inchangée" if row["old_value"] == row["new_value"] else "Valeur modifiée"
        for key in ("old_value", "new_value"):
            row[key] = labels.get(row[key], row[key])
    return {**page, "view": view, "columns": [{"key": key, "label": columns[key]} for key in view["columns"]]}
