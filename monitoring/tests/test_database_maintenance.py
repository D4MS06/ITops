import json

import pytest

from monitoring.services import database_maintenance as maintenance
from monitoring.tests.test_admin_role_boundaries import _client


def test_audit_separates_recovery_redundancy_and_conflicts():
    audit = maintenance.DatabaseAudit()
    audit.schema({"demo": "Équipement"}, [
        ("demo", "nom", "Nom", "text", True, True),
        ("demo", "gps_coordinates", "Position", "gps", False, False),
        ("demo", "optional", "Option", "text", False, False),
    ])
    rows = [("demo", json.dumps({"nom": "PRIVATE", "old_password": "SECRET",
            "coordonn_es_gps": "43.641726,7.141642", "gps_coordinates": position}), "demo")
            for position in ("43.641726, 7.141642", "", "42, 4", "invalide")]
    audit.records([*rows, ("demo", "{broken", None)])
    result = audit.report()
    assert result["stats"]["records"] == 5
    assert result["stats"]["invalid_records"] == 1
    counts = {row["title"].split(" · ")[0]: row["count"] for row in result["findings"]}
    assert counts["Champ hors configuration"] == 4
    assert counts["Coordonnées équivalentes"] == counts["Coordonnées récupérables"] == 1
    assert counts["Coordonnées divergentes"] == 2
    assert counts["Position invalide"] == 1
    assert counts["Champ entièrement vide"] == 4
    assert counts["Valeurs uniques répétées"] == 3
    for secret in ("PRIVATE", "SECRET", "old_password", "43.641726"):
        assert secret not in str(result)


def test_legacy_comparison_preserves_conflicts_and_protected_records():
    def compare(other, unique=True, dependent=False):
        first = {"name":"same", "ref":"1", "state":"ok", "legacy":"old"}
        rows = [("a", json.dumps(first), "", "", ""), ("b", json.dumps(other), "", "", "")]
        inputs = ({"name","ref","state"}, "", rows, ["ref"] if unique else [], False,
                  {"a":("2020", dependent), "b":("2021", False)})
        return maintenance.legacy_duplicates("legacy", inputs)["a"][1]

    current = {"name":"same", "ref":"1", "state":"ok"}
    assert compare(current) == "b"
    assert compare(current, unique=False) is None
    assert compare(current, dependent=True) is None
    assert compare(dict(current, ref="2")) is None
    assert compare(dict(current, state="off")) is None
    assert compare(dict(current, legacy="different")) is None
    assert compare(dict(current, legacy="old"), unique=False) == "b"


def test_integrity_counts_exclude_external_endpoints():
    audit = maintenance.DatabaseAudit()
    audit.relations([("a", "ext", 3, 0, 3, 3), ("ext", "b", 2, 2, 1, 2),
                     ("a", "b", 2, 2, 2, 2), (None, None, 1, 1, 1, 1)], lambda code: code == "ext")
    audit.tables([("table", 512, 32, True), ("missing", 100, 0, False)])
    audit.history(4)
    audit.orphan_indexes(0)
    assert audit.stats["external_links"] == 5
    assert [row["count"] for row in audit.results] == [1, 2, 1, 1, 4]


def test_admin_only_and_concurrency(monkeypatch):
    client, store, actor = _client()
    path = "/admin/database/maintenance/audit"
    assert client.post(path).status_code == 403
    actor["subject"] = "root-admin"

    def inspect(manager, audit):
        assert manager is store
        with pytest.raises(maintenance.AuditBusy):
            maintenance.run_audit(manager)
        audit.tables([("demo", 512, 256, True)])

    monkeypatch.setattr(maintenance, "inspect_database", inspect)
    for _ in range(2):
        result = client.post(path)
        assert result.status_code == 200
        assert result.json()["tables"][0]["data"] == 512
    assert not store.changed


def test_index_candidates_respect_prefix_and_order():
    audit = maintenance.DatabaseAudit()
    audit.indexes([("demo", name, column, prefix, "A")
                   for name, prefix, columns in [("a", None, "xy"), ("b", None, "xy"),
                                                 ("c", 10, "xy"), ("d", None, "yx")]
                   for column in columns])
    assert len(audit.results) == 1
    assert audit.results[0]["title"].endswith("a, b")


def test_record_drilldown_respects_access_filters_and_sensitive_keys(monkeypatch):
    from monitoring.tests.test_custom_service_owner_routes import _client as module_client

    client, store, actor = module_client()
    store.rows["existing"]["fields"] = [
        {"field_key":"nom", "label":"Nom", "field_kind":"text"},
        {"field_key":"position", "label":"Position", "field_kind":"gps"},
        {"field_key":"ref", "label":"Référence", "field_kind":"text", "unique_value":True},
        {"field_key":"old_password", "label":"Privé", "field_kind":"text"},
    ]
    rows = [
        ("1",json.dumps({"nom":"Est","position":"invalid","ref":"A","old_password":"SECRET"})),
        ("2",json.dumps({"nom":"Sud","ref":"a","old":"43, 7"})),
        ("3",json.dumps({"nom":"Nord","ref":"B","position":"43, 7","old":"43, 7"})),
        ("4","broken"),
    ]
    monkeypatch.setattr(maintenance,"maintenance_rows",lambda *_: ({}, "", rows))
    url = "/admin/database/maintenance/records"
    def select(kind, field, target=""):
        return client.get(url, params={"module":"existing","kind":kind,"field":field,"target":target})

    assert select("missing","position").status_code == 403
    store.admins.add("bob")
    actor["subject"] = "bob"
    response = select("invalid","position")
    assert response.headers["cache-control"] == "no-store"
    def displayed(response):
        return [{k:v for k,v in row.items() if k != "record_version"} for row in response.json()]

    assert len(response.json()[0]["record_version"]) == 64
    assert displayed(response) == [{"id":"1","label":"Est","value":"invalid"}]
    assert [r["id"] for r in select("duplicate","ref").json()] == ["1","2"]
    assert displayed(select("missing","position")) == [{"id":"2","label":"Sud","value":""}]
    assert select("legacy","old_password").json() == []
    assert displayed(select("empty","old","position")) == [{"id":"2","label":"Sud","value":""}]
    assert select("same","old","position").json()[0]["id"] == "3"
    rows[1] = ("2",json.dumps({"nom":"Sud","position":"43, 7"}))
    assert select("missing","position").json() == []
