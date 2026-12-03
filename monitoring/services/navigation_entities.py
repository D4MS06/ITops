"""Shared navigation views; grouping and opening filters never grant permissions."""
import re
import json
from monitoring.services.shared_list_sources import resolve_field_options

from monitoring.services.custom_service_schema import parse_list_options, CUSTOM_SERVICE_CREDENTIAL_PURGE_KEYS

SETTINGS_KEY = "module_navigation"


def entity_color(row: dict) -> str:
    value = row.get('color', '#eab308' if row.get('code') == 'ecole' else '')
    if not isinstance(value, str) or (value and not re.fullmatch(r'#[0-9a-fA-F]{6}', value)):
        raise ValueError('La couleur doit être un code hexadécimal valide.')
    return value.lower()


def module_filter_catalog(store) -> list[dict]:
    result = []
    for row in store.list_auth_modules():
        code = str(row.get("code") or "")
        route = str(row.get("route_path") or "")
        if not route or code in {"admin", "users_admin", "module_builder", "imprimantes", "comptes", "interventions"}:
            continue
        service_code = route.split("#service=", 1)[1].split("&", 1)[0] if "#service=" in route else (code[8:] if code.startswith("service_") else "")
        service = store.get_custom_service(code=service_code) if service_code else None
        fields = []
        service_fields = (service or {}).get("fields", [])
        if callable(getattr(store, "list_shared_list_items", None)):
            service_fields = resolve_field_options(store, service_fields)
        for field in service_fields:
            if field.get("quick_filter") and field.get("field_key") not in CUSTOM_SERVICE_CREDENTIAL_PURGE_KEYS:
                fields.append({"key":field["field_key"], "label":field.get("label") or field["field_key"],
                    "options":parse_list_options(field.get("options")) if field.get("field_kind") == "list" else [],
                    "option_labels": field.get("option_labels", {}),
                    "kind":"year" if field.get("quick_filter_mode") == "date_year" else "text"})
        if code == "monitoring":
            types = list(getattr(store, "list_device_types", lambda: [])() or [])
            fields = [{"key":"status","label":"État","options":["online","offline","inactive"],"option_labels":{"online":"En ligne","offline":"Hors ligne","inactive":"Inactif"}},
                      {"key":"filter","label":"Type d’équipement","options":[row["code"] for row in types],"option_labels":{row["code"]:row.get("label") or row["code"] for row in types}},
                      {"key":"query","label":"Recherche","options":[]}]
        elif code == 'network_equipment':
            types = list(getattr(store, 'list_device_types', lambda: [])() or [])
            fields = [{'key': 'device_type', 'label': 'Type d’équipement', 'options': [row['code'] for row in types],
                       'option_labels': {row['code']: row.get('label') or row['code'] for row in types}}]
        elif code == 'directory_agents':
            fields = [{'key': '__directory_agent_view', 'label': 'État des agents', 'options': ['all', 'active', 'disabled'],
                       'option_labels': {'all': 'Tous', 'active': 'Actifs', 'disabled': 'Désactivés'}}]
        result.append({"code":code,"label":row.get("label") or code,"fields":fields,"is_active":bool(row.get("is_active"))})
    return result


def normalize_entities(rows: list, catalog: list[dict], previous_entities: list[dict] | None = None) -> list[dict]:
    modules = {row["code"]:row for row in catalog}
    previous_views = {(entity["code"],view["module_code"]):view for entity in previous_entities or [] for view in entity.get("modules",[])}
    entities, seen = [], set()
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("La navigation accepte au maximum 100 entités.")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Entité de navigation invalide.")
        code = str(row.get("code") or "").strip().lower()
        label = str(row.get("label") or "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", code) or code in seen or not label or len(label) > 100:
            raise ValueError("Chaque entité doit avoir un code unique et un nom de 1 à 100 caractères.")
        seen.add(code)
        views, assigned = [], set()
        if not isinstance(row.get("modules", []), list) or len(row.get("modules", [])) > 300:
            raise ValueError("Liste des modules de l’entité invalide.")
        for view in row.get("modules", []):
            if not isinstance(view, dict):
                raise ValueError("Affectation de module invalide.")
            module = str(view.get("module_code") or "").strip().lower()
            if module not in modules or module in assigned:
                raise ValueError("Un module existant peut être affecté une seule fois à chaque entité.")
            assigned.add(module)
            previous = previous_views.get((code,module))
            # A schema change must not prevent administrators from repairing
            # affected views one at a time. Preserve unchanged existing views;
            # every new or edited assignment still validates its current schema.
            if previous is not None and view.get("filters",{}) == previous.get("filters",{}):
                views.append({"module_code":module,"filters":dict(previous.get("filters",{}))})
                continue
            allowed = {field["key"]:field for field in modules[module]["fields"]}
            filters = view.get("filters", {})
            if not isinstance(filters, dict):
                raise ValueError("Filtres de navigation invalides.")
            normalized = {}
            for key, value in filters.items():
                if key not in allowed or not isinstance(value, str) or len(value) > 500:
                    raise ValueError("Un filtre n’existe plus dans ce module. Vérifiez son paramétrage.")
                if value.strip():
                    field = allowed[key]
                    if field.get("options") and value not in field["options"]:
                        raise ValueError("La valeur choisie n’appartient pas aux options du filtre.")
                    if field.get("kind") == "year" and not re.fullmatch(r"\d{4}",value):
                        raise ValueError("Le filtre d’année attend quatre chiffres.")
                normalized[key] = value.strip()
            views.append({"module_code":module,"filters":normalized})
        previous = next((entity for entity in previous_entities or [] if entity['code'] == code), {})
        color = entity_color(row if 'color' in row or not previous else previous)
        entities.append({"code":code,"label":label,"color":color,"modules":views})
    return entities


def visible_entities(document: dict, modules: list[dict], entity_codes: list[str] | None = None) -> list[dict]:
    allowed = {str(row.get("code")) for row in modules if row.get("granted") and row.get("is_active")}
    result = []
    for entity in document.get("entities", []):
        if entity_codes is not None and entity["code"] not in entity_codes:
            continue
        views = [view for view in entity.get("modules", []) if view.get("module_code") in allowed]
        if views:
            result.append({"code":entity["code"],"label":entity["label"],"color":entity_color(entity),"modules":views})
    return result


def decode_role_entities(raw: str | None) -> list[str] | None:
    """SQL NULL retains legacy visibility; malformed values never mean all."""
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return []
    return sorted({code for code in value if isinstance(code,str)}) if isinstance(value,list) else []


def combine_role_entities(selections: list[list[str] | None]) -> list[str] | None:
    if any(value is None for value in selections):
        return None
    return sorted({code for values in selections for code in values})


def validate_role_entities(codes: list[str] | None, document: dict) -> list[str] | None:
    if codes is None:
        return None
    known = {entity["code"] for entity in document.get("entities",[])}
    normalized = sorted({str(code).strip().lower() for code in codes})
    if any(code not in known for code in normalized):
        raise ValueError("Une entité sélectionnée n’existe plus. Rechargez la liste des rôles.")
    return normalized
