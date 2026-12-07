import pytest

from monitoring.services.conditional_formatting import normalize_row_formatting


FIELDS = [{"field_key": "statut", "field_kind": "list", "options": "Actif,Arrêté"}]


def test_optional_colors_are_normalized_and_kept_when_disabled():
    value = {"enabled": True, "field_key": "statut", "colors": {"Actif": "#22C55E"}}
    assert normalize_row_formatting(value, FIELDS) == {**value, "colors": {"Actif": "#22c55e"}}
    value["enabled"] = False
    assert normalize_row_formatting(value, FIELDS)["colors"] == {"Actif": "#22c55e"}
    assert normalize_row_formatting({"enabled": False}, FIELDS)["field_key"] == ""
    assert normalize_row_formatting({**value, "colors": {}}, FIELDS)["colors"] == {}


@pytest.mark.parametrize("value", [
    [], {"enabled": "true"}, {"enabled": True},
    {"enabled": True, "field_key": "unknown", "colors": {}},
    {"enabled": True, "field_key": "statut", "colors": {"Absent": "#ffffff"}},
    {"enabled": True, "field_key": "statut", "colors": {"Actif": "red;display:none"}},
    {"enabled": True, "field_key": "statut", "colors": []},
    {"enabled": True, "field_key": "statut", "colors": {str(i): "#ffffff" for i in range(201)}},
])
def test_invalid_rules_are_rejected(value):
    with pytest.raises(ValueError):
        normalize_row_formatting(value, FIELDS)


def test_only_list_fields_can_be_used_and_sensitive_fields_are_excluded():
    for kind, key in [("text", "name"), ("list", "password")]:
        with pytest.raises(ValueError):
            normalize_row_formatting({"enabled": True, "field_key": key}, [{"field_key": key, "field_kind": kind}])


def test_shared_list_colors_use_stable_values_and_survive_removed_options():
    field = {"field_key": "entity", "field_kind": "list", "list_source_kind": "shared", "shared_list_code": "entities"}
    rule = {"enabled": True, "field_key": "entity", "colors": {"mairie": "#2563eb"}}
    assert normalize_row_formatting(rule, [field]) == rule
