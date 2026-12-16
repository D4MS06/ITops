from contextlib import contextmanager
from copy import deepcopy

import pytest

from monitoring.tests.test_custom_service_owner_routes import _client


URL = "/admin/custom-services/existing/records/import/"
REQUEST = {"source": "records", "column_mappings": [
    {"source_column": "coordonn_es_gps", "target_field": "gps_coordinates"},
]}


@pytest.fixture
def inventory():
    client, store, actor = _client()
    store.rows["existing"]["fields"] = [
        {"field_key": "nom", "label": "Nom", "field_kind": "text", "required": True},
        {"field_key": "coordonn_es_gps", "label": "Ancien GPS", "field_kind": "text"},
        {"field_key": "gps_coordinates", "label": "Position GPS", "field_kind": "gps"},
        {"field_key": "password", "label": "Secret", "field_kind": "text"},
    ]
    rows = [{"id": str(i), "service_code": "existing",
             "values": {"nom": f"Panneau {i}", "coordonn_es_gps": f"43.6417{i:02}, 7.141642"}}
            for i in range(22)]
    store.list_custom_service_records = lambda **kw: deepcopy(rows)

    @contextmanager
    def transaction(*, service_code, inventory_ids):
        assert len(inventory_ids) == len(rows)
        backup = deepcopy(rows)
        try:
            yield store
        except Exception:
            rows[:] = backup
            raise

    def save(*, record_id, values, children, change_source, **kw):
        assert children is None and change_source == "import"
        row = rows[int(record_id)]
        row["values"] = values
        return row

    store.record_automation_transaction = transaction
    store.save_custom_service_record = save
    return client, store, actor, rows


def test_copy_all_by_id(inventory):
    client, store, _, rows = inventory
    del store.rows["existing"]["fields"][1]  # The old column disappeared from the schema.
    original = deepcopy(rows)
    discovery = client.post(URL + "preview", json={"source": "records"}).json()["internal"]
    assert discovery["filled"] == {"nom": 22, "coordonn_es_gps": 22, "gps_coordinates": 0}
    preview = client.post(URL + "preview", json=REQUEST).json()["internal"]
    assert preview["updates"] == 22 and len(preview["changes"]) == 20
    assert preview["changes"][0][0] == "Panneau 0"
    assert "password" not in preview["fields"]
    assert "coordonn_es_gps" not in preview["targets"]
    reverse = {"source_column": "gps_coordinates", "target_field": "coordonn_es_gps"}
    assert client.post(URL + "preview", json={**REQUEST, "column_mappings": [reverse]}).status_code == 422
    assert rows == original
    result = client.post(URL + "apply", json={**REQUEST, "preview_token": preview["token"]})
    assert result.json()["updated"] == 22
    for row, old in zip(rows, original):
        assert row["values"] == {**old["values"], "gps_coordinates": old["values"]["coordonn_es_gps"]}
    assert client.post(URL + "preview", json=REQUEST).json()["internal"]["updates"] == 0


def test_protection_and_conflict(inventory):
    client, _, actor, rows = inventory
    rows[0]["values"]["gps_coordinates"] = "43.658067, 7.124363"
    rows[1]["values"]["coordonn_es_gps"] = ""
    rows[2]["values"]["coordonn_es_gps"] = "incorrect"
    preview = client.post(URL + "preview", json=REQUEST).json()
    assert preview["issues"][0].startswith("Panneau 2")
    report = preview["internal"]
    assert report["invalid"] == report["protected"] == report["empty"] == 1
    assert not report.get("token")
    assert client.post(URL + "apply", json=REQUEST).status_code == 409
    rows[2]["values"]["coordonn_es_gps"] = rows[3]["values"]["coordonn_es_gps"]
    payload = {**REQUEST, "fill_missing_values_only": False}
    report = client.post(URL + "preview", json=payload).json()["internal"]
    assert report["duplicates"] == report["replacements"] == 1
    rows[0]["values"]["nom"] = "Modifié"
    assert client.post(URL + "apply", json={**payload, "preview_token": report["token"]}).status_code == 409
    assert "gps_coordinates" not in rows[3]["values"]
    for subject in ("carol", "bob"):
        actor["subject"] = subject
        assert client.post(URL + "preview", json=REQUEST).status_code == 403


def test_rollback(inventory):
    client, store, _, rows = inventory
    original = deepcopy(rows)
    token = client.post(URL + "preview", json=REQUEST).json()["internal"]["token"]
    save = store.save_custom_service_record

    def fail(**kw):
        if kw["record_id"] == "2":
            raise ValueError("Échec")
        return save(**kw)

    store.save_custom_service_record = fail
    assert client.post(URL + "apply", json={**REQUEST, "preview_token": token}).status_code == 422
    assert rows == original


def test_legacy_sources_require_configuration_access(inventory):
    client, store, actor, rows = inventory
    del store.rows["existing"]["fields"][1]
    rows[0]["values"]["old_password"] = "excluded"
    actor["subject"] = "carol"
    store.module_grants["carol"].add("read")
    assert client.post(URL + "preview", json=REQUEST).status_code == 422
    store.module_grants["carol"].add("configure")
    report = client.post(URL + "preview", json=REQUEST).json()["internal"]
    assert report["updates"] == 22
    assert "old_password" not in report["fields"]


def test_replaced_position_can_be_reused(inventory):
    client, _, _, rows = inventory
    rows[0]["values"]["gps_coordinates"] = rows[1]["values"]["coordonn_es_gps"]
    payload = {**REQUEST, "fill_missing_values_only": False}
    report = client.post(URL + "preview", json=payload).json()["internal"]
    assert report["duplicates"] == 0
    assert report["replacements"] == 1
    assert client.post(URL + "apply", json={**REQUEST, "preview_token": report["token"]}).status_code == 409
    assert "gps_coordinates" not in rows[1]["values"]
