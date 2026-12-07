"""Shared, opt-in cartography contract for custom modules (no viewer dependency)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import re

from monitoring.services.conditional_formatting import SENSITIVE_FIELD_KEY, normalize_list_color_mapping

GPS_FIELD_KEY = "gps_coordinates"
PREVIEW_LIMIT = 4
NEUTRAL_COLOR = "#64748b"


def preview_fields(fields: list[dict]) -> list[dict]:
    return [f for f in fields if f.get("show_in_list", True)
            and f.get("field_kind", "text") in {"text", "list", "date", "decimal"}
            and not SENSITIVE_FIELD_KEY.search(f.get("field_key", ""))]


def normalize_cartography_config(config: dict, fields: list[dict]) -> dict:
    if not isinstance(config, dict) or type(config.get("enabled", False)) is not bool:
        raise ValueError("L'activation de la cartographie doit être un booléen.")
    result = {"enabled": config.get("enabled", False)}
    if "preview_field_keys" in config:
        keys = config["preview_field_keys"]
        allowed = {f.get("field_key") for f in preview_fields(fields)}
        if (not isinstance(keys, list) or len(keys) > PREVIEW_LIMIT
                or any(not isinstance(k, str) or k not in allowed for k in keys)
                or len(set(keys)) != len(keys)):
            raise ValueError("Choisissez au maximum quatre champs visibles non sensibles pour l'aperçu.")
        result["preview_field_keys"] = list(keys)
    if "color_field_key" in config:
        key = config["color_field_key"]
        if not isinstance(key, str) or (key and not any(
                f.get("field_key") == key and f.get("field_kind") == "list"
                and not SENSITIVE_FIELD_KEY.search(key) for f in fields)):
            raise ValueError("La couleur cartographique doit référencer une liste du module.")
        result["color_field_key"] = key
    thematic = config.get("thematic")
    if thematic is not None and thematic != {}:
        result["thematic"] = normalize_list_color_mapping(thematic, fields)
    return result


def normalize_gps(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parts = text.split(",")
        if len(parts) != 2:
            raise ValueError
        if any(not re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{1,15})?", part.strip()) for part in parts):
            raise ValueError
        latitude, longitude = (Decimal(part.strip()) for part in parts)
        if not (latitude.is_finite() and longitude.is_finite()
                and -90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError
    except (ValueError, InvalidOperation):
        raise ValueError("Position GPS invalide : saisir latitude, longitude en degrés décimaux (WGS84).") from None
    return f"{format(latitude, 'f')}, {format(longitude, 'f')}"


def prepare_cartography_fields(fields: list[dict], tile: dict, existing_fields: list[dict]) -> list[dict]:
    """Keep the managed field across toggles and reject collisions instead of overwriting."""
    config = tile.get("cartography")
    if config is not None:
        tile["cartography"] = normalize_cartography_config(config, fields)
    enabled = bool(config and config.get("enabled") is True)
    previous = next((f for f in existing_fields if f.get("field_key") == GPS_FIELD_KEY), None)
    managed = previous is not None and previous.get("field_kind") == "gps"
    rows = [dict(f) for f in fields]
    current = next((f for f in rows if f.get("field_key") == GPS_FIELD_KEY), None)
    if not enabled and not managed:
        return rows
    if current is not None and current.get("field_kind") != "gps":
        raise ValueError("Le champ gps_coordinates existe déjà avec un autre type ; aucune donnée n'a été modifiée.")
    if previous is not None and not managed:
        raise ValueError("Le champ gps_coordinates est déjà utilisé par ce module.")
    if current is None:
        rows.append({**(previous or {}), "field_key": GPS_FIELD_KEY, "label": "Position GPS",
                     "field_kind": "gps", "sort_order": (len(rows) + 1) * 10})
    for field in rows:
        if field.get("field_key") == GPS_FIELD_KEY:
            field.update(required=False, default_value="", unique_value=False, inline_editable=False,
                         batch_editable=False, quick_filter=False)
    return rows


def normalize_gps_record_values(fields: list[dict], values: dict) -> dict:
    """Validate also direct storage callers (imports, synchronisations and automation)."""
    result = dict(values or {})
    for field in fields:
        key = field.get("field_key")
        if field.get("field_kind") == "gps" and key in result:
            result[key] = normalize_gps(result[key])
    return result


def project_records(service: dict, records: list[dict]) -> dict:
    """Minimal GeoJSON projection: never forward the record's values dictionary."""
    code = str(service["code"])
    tile = service.get("tile_config") or json.loads(service.get("treeview_config") or "{}").get("tile", {})
    config = tile.get("cartography") or {}
    thematic = config.get("thematic") or {}
    if "color_field_key" in config:
        mapping = tile.get("row_formatting") or {}
        thematic = mapping if config["color_field_key"] and mapping.get("field_key") == config["color_field_key"] else {}
    colors = thematic.get("colors") or {}
    color_keys = {}
    for key in colors:
        color_keys.setdefault(key.strip().lower(), key)
    fields = preview_fields(service.get("fields", []))
    if "preview_field_keys" in config:
        by_key = {f["field_key"]: f for f in fields}
        fields = [by_key[k] for k in config["preview_field_keys"] if k in by_key]
    counts = {}
    label_fields = [f["field_key"] for f in service.get("fields", [])
                    if f.get("show_in_list", True) and f.get("field_kind", "text") == "text"
                    and not SENSITIVE_FIELD_KEY.search(f.get("field_key", ""))]
    features, items, missing, invalid = [], [], 0, 0
    for record in records:
        values = record.get("values") or {}
        record_id = str(record["id"])
        label = next((str(values[k]) for k in label_fields if values.get(k)), record_id)
        item = {"id": f"{code}:{record_id}", "record_id": record_id, "label": label,
                "category": str(service.get("label") or code), "location": "located"}
        items.append(item)
        summary = []
        for field in fields:
            key = field.get("field_key", "")
            raw_value = values.get(key)
            value = str(raw_value if raw_value is not None else "").strip()
            if field.get("field_kind") == "list":
                value = str((field.get("option_labels") or {}).get(value, value))
            if (not field.get("show_in_list", True) or field.get("field_kind", "text") not in {"text", "list", "date", "decimal"}
                    or SENSITIVE_FIELD_KEY.search(key)
                    or not value or ("preview_field_keys" not in config and value == label)):
                continue
            summary.append({"label": str(field.get("label") or key), "value": value[:200]})
            if len(summary) == PREVIEW_LIMIT:
                break
        item["summary"] = summary
        raw = values.get(GPS_FIELD_KEY)
        if not raw:
            item["location"] = "missing"
            missing += 1
            continue
        try:
            latitude, longitude = (float(p) for p in normalize_gps(raw).split(","))
        except ValueError:
            item["location"] = "invalid"
            invalid += 1
            continue
        raw_legend_value = str(values.get(thematic.get("field_key")) or "").strip().lower()
        legend_value = color_keys.get(raw_legend_value, "")
        color = colors.get(legend_value, NEUTRAL_COLOR)
        counts[legend_value] = counts.get(legend_value, 0) + 1
        features.append({"type": "Feature", "id": f"{code}:{record_id}",
                         "geometry": {"type": "Point", "coordinates": [longitude, latitude]},
                         "properties": {"record_id": record_id, "module": code, "label": label,
                                        "category": str(service.get("label") or code),
                                        "color": color,
                                        "updated_at": str(record.get("updated_at") or "")}})
    color_field = next((f for f in service.get("fields", []) if f.get("field_key") == thematic.get("field_key")), {})
    legend = [{"value":value,"label":(color_field.get("option_labels") or {}).get(value, value),"color":color,"count":counts.get(value,0)} for value,color in colors.items()]
    if not legend or "" in counts:
        legend.append({"value":"","label":"Sans correspondance" if colors else "Équipements","color":NEUTRAL_COLOR,"count":counts.get("",0)})
    return {"type": "FeatureCollection", "features": features, "items": items, "legend":legend,
            "metadata": {"total": len(records), "missing": missing, "invalid": invalid,
                         "loaded_at": datetime.now(timezone.utc).isoformat()}}


def load_cartography(manager, service: dict, filters: str) -> dict:
    from monitoring.services.custom_service_index import backfill_record_index, normalize_record_query_filters
    requested = json.loads(filters)
    if not isinstance(requested, dict):
        raise ValueError("Filtres cartographiques invalides.")
    query_filters = normalize_record_query_filters(service, requested, strict=True)
    backfill_record_index(manager=manager, batch_size=500)
    records = []
    while True:
        page = manager.query_custom_service_record_index(service_code=service["code"], search="",
            field_filters=query_filters, limit=500, offset=len(records), sort="label", direction="asc")
        if int(page.get("total", 0)) > 10000:
            raise OverflowError("Plus de 10 000 fiches : réduisez le périmètre avec les filtres du module.")
        items = list(page.get("items") or [])
        records.extend(items)
        if not items or len(records) >= int(page.get("total", 0)):
            break
    from monitoring.services.cartography_backgrounds import local_backgrounds
    return {**project_records(service, records), **local_backgrounds()}
