from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4
import os

import pytest

from monitoring.services.custom_service_history import build_field_history_events
from monitoring.services.module_views import audit_options, load_view, normalize_module_views

FIELDS = [{"field_key":"statut","label":"Statut","field_kind":"list","options":"Actif,Panne","track_history":True},
          {"field_key":"password","field_kind":"list","options":"secret","track_history":True}]
VIEW = {"id":"audits","label":"Audits hebdomadaires","source":"audits","field_key":"statut"}


def test_view_contract_keeps_explicit_audits_and_defaults():
    view, = normalize_module_views([VIEW], FIELDS)
    assert view["group_by"] == "week_author"
    assert view["allow_create"] and view["enabled"]
    assert normalize_module_views([{**VIEW,"source":"history","allow_create":True}],FIELDS)[0]["allow_create"] is False
    assert build_field_history_events(fields=FIELDS,old_values={"statut":"Actif"},new_values={"statut":"Actif"}) == []
    assert build_field_history_events(fields=FIELDS,old_values={"statut":"Actif"},new_values={"statut":"Actif"},force_fields=["statut"]) == [{"field_key":"statut","old_value":"Actif","new_value":"Actif"}]


@pytest.mark.parametrize("patch", [{"source":[]},{"field_key":[]},{"field_key":"password"},{"group_by":"month"},
    {"enabled":"yes"},{"columns":[]},{"columns":["new_value","new_value"]},{"columns":["password"]},{"id":"../view"}])
def test_invalid_views_are_rejected(patch):
    with pytest.raises(ValueError):
        normalize_module_views([{**VIEW,**patch}],FIELDS)


def test_record_views_use_module_fields_and_inventory_query_without_exposing_other_values():
    fields = [*FIELDS, {"field_key":"name","label":"Nom","field_kind":"text"}]
    view = {"id":"overview","label":"Synthèse","source":"records","columns":["field:name", "field:statut"]}
    configured, = normalize_module_views([view], fields)
    assert configured["field_key"] == "" and configured["group_by"] == "none"
    assert configured["allow_create"] is False
    calls = []
    def query(**kwargs):
        calls.append(kwargs)
        return {"total":1, "items":[{"id":"one", "values":{"name":"Fiche A","statut":"Actif","password":"NEVER"},
                                    "children":[{"private":"NEVER"}]}]}
    store = SimpleNamespace(query_custom_service_record_index=query)
    service = {"code":"example", "fields":fields, "tile_config":{"linked_views":[view]}}
    result = load_view(store, service, "overview", search="Fiche", limit=50, offset=0)
    assert calls == [{"service_code":"example", "search":"Fiche", "limit":50, "offset":0}]
    assert result["items"] == [{"id":"one", "record_id":"one", "field:name":"Fiche A", "field:statut":"Actif"}]
    assert result["groups"] == []
    assert result["columns"] == [{"key":"field:name","label":"Nom"},{"key":"field:statut","label":"Statut"}]
    for patch in ({"columns":["field:password"]},{"columns":["new_value"]},{"group_by":"week"}):
        with pytest.raises(ValueError):
            normalize_module_views([{**view, **patch}], fields)
    with pytest.raises(ValueError):
        load_view(store, service, "overview", author="someone")
    assert len(calls) == 1


def test_history_column_labels_are_neutral_and_old_configs_remain_valid():
    from monitoring.services.module_views import DEFAULT_COLUMNS, view_columns
    view, = normalize_module_views([{**VIEW, "source":"history", "columns":DEFAULT_COLUMNS}], FIELDS)
    assert view["columns"] == DEFAULT_COLUMNS
    labels = view_columns("history", FIELDS)
    assert labels["new_value"] == "Nouvelle valeur" and labels["changed_by"] == "Modifié par"


def test_audit_dates_values_and_view_permissions_are_validated():
    service={"fields":FIELDS,"tile_config":{"linked_views":[VIEW]}}
    payload=SimpleNamespace(audit_view_id="audits",values={"statut":"Actif"},skip_history_changes=False,
        audit_request_id=str(uuid4()),history_changed_at="2026-01-05T08:30:00+01:00",audit_comment="Passage sans anomalie")
    assert audit_options(service,payload)["force_history_fields"] == ["statut"]
    for attr,value in (("skip_history_changes",True),("history_changed_at","2099-01-01T10:00:00Z"),
                       ("history_changed_at","2026-01-05T08:30:00"),("audit_request_id","bad"),("values",{"password":"secret"})):
        changed=deepcopy(payload);setattr(changed,attr,value)
        with pytest.raises(ValueError):
            audit_options(service,changed)
    with pytest.raises(ValueError):
        audit_options({**service,"tile_config":{"linked_views":[{**VIEW,"allow_create":False}]}},payload)


def test_view_reader_preserves_zero_change_controls_and_validates_periods():
    calls=[]
    def query(**kwargs):
        calls.append(kwargs)
        return {"items":[{"id":"1","old_value":"Actif","new_value":"Actif"}],"total":1,"groups":[]}
    store=SimpleNamespace(query_custom_service_record_history=query)
    service={"code":"parc","fields":FIELDS,"tile_config":{"linked_views":[VIEW]}}
    assert load_view(store,service,"audits",date_from="2026-01-05")["items"][0]["result"] == "Valeur inchangée"
    assert calls[0]["audits_only"] is True
    for filters in ({"date_from":"bad"},{"date_from":"2026-02-01","date_to":"2026-01-01"}):
        with pytest.raises(ValueError):
            load_view(store,service,"audits",**filters)
    assert len(calls) == 1


def test_audit_week_uses_paris_date_at_utc_sunday_boundary():
    from monitoring.storage.mariadb_manager import MariaDBFileManager
    assert MariaDBFileManager._audit_local_date("2026-01-04 23:30:00") == "2026-01-05"


def test_module_view_api_permissions_roundtrip_and_pagination():
    from monitoring.tests.test_custom_service_owner_routes import _client
    from monitoring.api.app import _custom_service_version_token
    client,store,actor=_client()
    payload={"code":"existing","label":"Parc","fields":FIELDS[:1],"tile_config":{"linked_views":[VIEW]},
             "version_token":_custom_service_version_token(store.rows["existing"])}
    saved=client.put("/admin/custom-services/existing",json=payload)
    assert saved.status_code == 200,saved.text
    assert saved.json()["tile_config"]["linked_views"][0]["source"] == "audits"
    calls=[]
    store.query_custom_service_record_history=lambda **kw:(calls.append(kw) or {"items":[],"groups":[],"total":0})
    actor["subject"]="bob"
    url="/admin/custom-services/existing/views/audits"
    assert client.get(url).status_code == 403
    assert not calls
    actor["subject"]="alice"
    result=client.get(url,params={"offset":50,"author":"technicien"})
    assert result.status_code == 200,result.text
    assert result.headers["cache-control"] == "no-store"
    assert calls[0]["offset"] == 50 and calls[0]["author"] == "technicien"


def test_record_view_api_uses_shared_inventory_with_module_read_permission():
    from monitoring.tests.test_custom_service_owner_routes import _client
    client, store, actor = _client()
    store.rows["existing"].update(fields=FIELDS[:1], tile_config={"linked_views":[
        {"id":"overview","label":"Synthèse","source":"records","columns":["field:statut"]}]})
    # The test store persists config in the same representation as MariaDB.
    import json
    store.rows["existing"]["treeview_config"] = json.dumps({"tile":store.rows["existing"].pop("tile_config")})
    calls = []
    store.query_custom_service_record_index = lambda **kw: (calls.append(kw) or {
        "items":[{"id":"one","values":{"statut":"Actif","password":"NEVER"}}],"total":1})
    actor["subject"] = "bob"
    assert client.get('/admin/custom-services/existing/views/overview').status_code == 403
    assert not calls
    actor["subject"] = "alice"
    response = client.get('/admin/custom-services/existing/views/overview', params={"search":"Actif","offset":50})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["items"] == [{"id":"one","record_id":"one","field:statut":"Actif"}]
    assert calls == [{"service_code":"existing","search":"Actif","limit":50,"offset":50}]


def test_single_record_reader_checks_permissions_and_returns_a_fresh_version():
    from monitoring.tests.test_custom_service_owner_routes import _client
    client,store,actor=_client()
    store.rows["existing"].update(fields=FIELDS[:1])
    calls=[]
    def records(**kwargs):
        calls.append(kwargs)
        return [{"id":"one","service_code":"existing","values":{"statut":"Actif","device_password":"NEVER"},"children":[]}]
    store.list_custom_service_records=records
    actor["subject"]="bob"
    assert client.get('/admin/custom-services/existing/records/one').status_code == 403
    assert not calls
    actor["subject"]="alice"
    result=client.get('/admin/custom-services/existing/records/one')
    assert result.status_code == 200,result.text
    assert calls == [{"service_code":"existing","record_id":"one"}]
    assert result.headers['cache-control'] == 'no-store'
    assert result.json()['version_token'] and 'NEVER' not in result.text


def test_audit_save_reuses_record_mutation_and_actor_and_forces_transaction():
    import json
    from monitoring.tests.test_custom_service_owner_routes import _client
    from monitoring.api.app import _custom_service_record_version_token
    client,store,actor=_client()
    store.rows["existing"].update(fields=FIELDS[:1],treeview_config=json.dumps({"tile":{"linked_views":[VIEW]}}))
    record={"id":"record","service_code":"existing","values":{"statut":"Actif"},"children":[]}
    store.list_custom_service_records=lambda **kw:[record]
    calls=[]
    def save(**kw):
        calls.append(kw)
        return {**record,"values":kw["values"]}
    store.save_custom_service_record=save
    @contextmanager
    def transaction(**kw):
        calls.append({"transaction":kw})
        yield store
    store.record_automation_transaction=transaction
    body={"values":{"statut":"Actif"},"audit_view_id":"audits","audit_comment":"État confirmé",
          "audit_request_id":str(uuid4()),"history_changed_at":"2026-01-05T10:00:00Z",
          "confirm_history_changes":True,"version_token":_custom_service_record_version_token(record)}
    actor["subject"]="bob"
    url="/admin/custom-services/existing/records/record"
    assert client.put(url,json=body).status_code == 403
    assert not calls
    actor["subject"]="alice"
    result=client.put(url,json=body)
    assert result.status_code == 200,result.text
    assert "transaction" in calls[0]
    assert calls[1]["force_history_fields"] == ["statut"]
    assert calls[1]["change_source"] == "audit" and calls[1]["changed_by"] == "alice"


@pytest.mark.skipif(os.getenv("ITOPS_TEST_MARIADB") != "1", reason="requires local MariaDB; temporary tables only")
def test_real_audits_are_atomic_paginated_and_keep_unchanged_passages(monkeypatch):
    import re
    from contextlib import nullcontext
    from monitoring.storage.mariadb_manager import MariaDBFileManager
    manager=MariaDBFileManager()
    manager._ensure_database()
    service={"code":"test_audit_views","fields":FIELDS[:1],"treeview_config":'{}'}
    with manager._connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("CREATE TEMPORARY TABLE custom_services(code VARCHAR(64) PRIMARY KEY) ENGINE=InnoDB")
            cursor.execute("CREATE TEMPORARY TABLE custom_service_fields(service_code VARCHAR(64),unique_value TINYINT) ENGINE=InnoDB")
            cursor.execute("INSERT INTO custom_services VALUES ('test_audit_views')")
            cursor.execute("SELECT COLLATION_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME='custom_service_record_history' AND COLUMN_NAME='record_id'", (manager.db_name,))
            collation=cursor.fetchone()[0]
            assert re.fullmatch(r"utf8mb4_[a-z0-9_]+",collation)
            cursor.execute(f"CREATE TEMPORARY TABLE custom_service_record_index(record_id VARCHAR(191) PRIMARY KEY,service_code VARCHAR(64),label_value VARCHAR(500),search_blob TEXT) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE={collation}")
            for table in ("custom_service_records","custom_service_children","custom_service_record_history"):
                cursor.execute(f"CREATE TEMPORARY TABLE schema_{table} LIKE {table}")
                cursor.execute(f"CREATE TEMPORARY TABLE {table} LIKE schema_{table}")
        connection.commit()
        monkeypatch.setattr(manager,"_ensure_database",lambda:None)
        monkeypatch.setattr(manager,"_open_connection",lambda:nullcontext(connection))
        monkeypatch.setattr(manager,"get_custom_service",lambda **kw:service)
        monkeypatch.setattr(manager,"upsert_custom_service_record_index",lambda **kw:None)
        monkeypatch.setattr(manager,"require_no_sending_record_reminder",lambda **kw:None)
        monkeypatch.setattr(manager,"_validate_relation_unique_value_update",lambda **kw:None)
        manager.save_custom_service_record(service_code=service["code"],record_id="audit-record",values={"statut":"Actif"},children=[])
        first_id=uuid4().hex
        def audit(state,request_id,date="2026-01-04T23:30:00Z"):
            with manager.record_automation_transaction(service_code=service["code"],record_id="audit-record") as store:
                return store.save_custom_service_record(service_code=service["code"],record_id="audit-record",
                    values={"statut":state},children=[],change_source="audit",changed_by="technicien",
                    history_changed_at=date,force_history_fields=["statut"],history_request_id=request_id,history_comment="Passage terrain")
        audit("Actif",first_id)
        audit("Panne",uuid4().hex,"2026-01-06T09:00:00Z")
        with pytest.raises(ValueError,match="déjà"):
            audit("Actif",first_id)
        page=manager.query_custom_service_record_history(service_code=service["code"],field_key="statut",audits_only=True,limit=1)
        assert page["total"] == 2 and len(page["items"]) == 1
        assert page["groups"] == [{"id":"2026-01-05:technicien","week":"2026-01-05","changed_by":"technicien","total":2,"changes":1,"unchanged":1}]
        assert page["items"][0]["audit_comment"] == "Passage terrain"
        assert page["items"][0]["recorded_at"]
        later=manager.query_custom_service_record_history(service_code=service["code"],field_key="statut",audits_only=True,
            date_from="2026-01-05",date_to="2026-01-05",offset=0)
        assert later["total"] == 1 and later["items"][0]["old_value"] == later["items"][0]["new_value"]
        ungrouped=manager.query_custom_service_record_history(service_code=service["code"],field_key="statut",audits_only=True,group_by="none",limit=1,offset=1)
        assert ungrouped["groups"] == [] and len(ungrouped["items"]) == 1
        history=manager.query_custom_service_record_history(service_code=service["code"],field_key="statut",audits_only=False,group_by="week")
        assert history["total"] == 2  # initial value + changed control; unchanged control excluded
        with pytest.raises(RuntimeError,match="rollback"):
            with manager.record_automation_transaction(service_code=service["code"],record_id="audit-record") as store:
                store.save_custom_service_record(service_code=service["code"],record_id="audit-record",values={"statut":"Actif"},children=[],
                    change_source="audit",changed_by="technicien",force_history_fields=["statut"],history_request_id=uuid4().hex)
                raise RuntimeError("rollback")
        with connection.cursor() as cursor:
            cursor.execute("SELECT payload_json FROM custom_service_records WHERE id='audit-record'")
            assert 'Panne' in cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM custom_service_record_history WHERE change_source='audit'")
            assert cursor.fetchone()[0] == 2
            cursor.execute("INSERT INTO custom_service_record_index VALUES (%s,%s,%s,%s)",
                           ("audit-record",service["code"],"Fiche de test","Fiche de test"))
        connection.commit()
        service["tile_config"] = {"linked_views":[{"id":"overview","label":"Synthèse","source":"records",
                                                    "columns":["field:statut"]}]}
        records = load_view(manager, service, "overview", search="Fiche", limit=1, offset=0)
        assert records["total"] == 1
        assert records["items"] == [{"id":"audit-record","record_id":"audit-record","field:statut":"Panne"}]
