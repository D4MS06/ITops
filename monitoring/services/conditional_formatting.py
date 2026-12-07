"""Declarative list/value colours shared by module presentation capabilities."""
from __future__ import annotations

import re

SENSITIVE_FIELD_KEY = re.compile(r"password|login|secret|token|api_key|mot_de_passe|mdp", re.I)


def normalize_list_color_mapping(value: dict, fields: list[dict]) -> dict:
    from monitoring.services.custom_service_schema import parse_list_options

    if not isinstance(value, dict):
        raise ValueError("Configuration des couleurs invalide.")
    field = next((f for f in fields if f.get("field_key") == value.get("field_key")
                  and f.get("field_kind") == "list"), None)
    colors = value.get("colors", {})
    if (field is None or SENSITIVE_FIELD_KEY.search(field.get("field_key", ""))
            or not isinstance(colors, dict) or len(colors) > 200):
        raise ValueError("Les couleurs doivent référencer un champ liste du module.")
    options = parse_list_options(field.get("options"))
    for option, color in colors.items():
        if (not isinstance(option, str) or not option.strip() or len(option) > 500
                or not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)
                or (field.get("list_source_kind", "local") != "shared" and option not in options)):
            raise ValueError("Valeur ou couleur de liste invalide.")
    return {"field_key": field["field_key"], "colors": {v: c.lower() for v, c in colors.items()}}


def normalize_row_formatting(value: dict, fields: list[dict]) -> dict:
    if not isinstance(value, dict) or type(value.get("enabled", False)) is not bool:
        raise ValueError("L'activation des couleurs de lignes doit être un booléen.")
    enabled = value.get("enabled", False)
    if not value.get("field_key") and not value.get("colors"):
        if enabled:
            raise ValueError("Choisissez un champ liste pour la couleur des lignes.")
        return {"enabled": False, "field_key": "", "colors": {}}
    return {"enabled": enabled, **normalize_list_color_mapping(value, fields)}
