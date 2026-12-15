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


@pytest.mark.parametrize("tracked", [True, False])
@pytest.mark.parametrize("inline", [True, False])
def test_control_views_are_independent_of_inventory_settings(tracked, inline):
    fields = [{**FIELDS[0], "track_history": tracked, "inline_editable": inline}]
    assert normalize_module_views([VIEW], fields)[0]["allow_create"]
    event = dict(fields=fields, old_values={"statut":"Actif"}, new_values={"statut":"Panne"})
    assert bool(build_field_history_events(**event)) == tracked
    assert len(build_field_history_events(**event, force_fields=["statut"])) == 1
    event["new_values"] = event["old_values"]
    assert not build_field_history_events(**event)
    assert len(build_field_history_events(**event, force_fields=["statut"])) == 1
    if not tracked:
        with pytest.raises(ValueError):
            normalize_module_views([{**VIEW, "source":"history"}], fields)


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


def test_audit_timestamp_with_explicit_offset_is_stored_in_utc():
    from monitoring.storage.mariadb_manager import MariaDBFileManager
    stored = MariaDBFileManager._normalize_custom_service_history_changed_at("2026-01-05T00:30:00+01:00")
    assert stored == "2026-01-04 23:30:00"
    assert MariaDBFileManager._audit_local_date(stored) == "2026-01-05"


def test_audit_dates_values_and_view_permissions_are_validated():
    service={"fields":FIELDS,"tile_config":{"linked_views":[VIEW]}}
    payload=SimpleNamespace(audit_view_id="audits",values={"statut":"Actif"},skip_history_changes=False,
        audit_request_id=str(uuid4()),history_changed_at="2026-01-05T08:30:00+01:00",audit_comment="Passage sans anomalie")
    assert audit_options(service,payload)["force_history_fields"] == ["statut"]
    reconfigured = {**service, "fields": [*FIELDS, {"field_key": "commentaire", "field_kind": "text"}]}
    with pytest.raises(ValueError, match="commentaire"):
        audit_options(reconfigured, payload, complete_batch=True)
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
    assert client.get(url, params={"result_filter":"invalid"}).status_code == 422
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
    fields = [*FIELDS[:1], {"field_key":"nom","label":"Nom","field_kind":"text","required":True},
              {"field_key":"note","label":"Note","field_kind":"text"}]
    store.rows["existing"].update(fields=fields,treeview_config=json.dumps({"tile":{"linked_views":[VIEW]}}))
    record={"id":"record","service_code":"existing","values":{"statut":"Actif","nom":"Test","note":"À conserver"},"children":[]}
    def read_record(*, service_code, record_id):
        assert service_code == "existing" and record_id == record["id"]
        return [record]

    store.list_custom_service_records = read_record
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
    assert calls[1]["values"] == record["values"]
    assert calls[1]["audit_performed_by"] == ""
    assert calls[1]["change_source"] == "audit" and calls[1]["changed_by"] == "alice"


    individual = {"values":{**record["values"],"statut":"Panne"}, "version_token":body["version_token"],
                  "confirm_history_changes":True, "audit_performed_by":"Alex Martin"}
    result = client.put(url, json=individual)
    assert result.status_code == 200, result.text
    assert calls[-1]["individual_controls"] == {"statut":""}
    assert calls[-1]["audit_performed_by"] == "Alex Martin"
    assert calls[-1]["record_id"] == "record"
    second = {**record, "id": "second"}
    store.list_custom_service_records = lambda **kw: [second if kw.get("record_id") == "second" else record]
    url = "/admin/custom-services/existing/views/audits/audits"
    batch = {"history_changed_at": body["history_changed_at"], "items": [
        {"record_id": row["id"], "version_token": _custom_service_record_version_token(row),
         "value": "Panne" if row is record else "Actif", "comment": "RAS", "request_id": str(uuid4())}
        for row in (record, second)]}
    calls.clear()
    actor["subject"] = "bob"
    assert client.post(url, json=batch).status_code == 403
    actor["subject"] = "alice"
    assert client.post(url, json={**batch, "items": batch["items"] * 2}).status_code == 422
    assert not calls
    result = client.post(url, json=batch)
    assert result.status_code == 200, result.text
    assert [row["value"] for row in result.json()["items"]] == ["Panne", "Actif"]
    assert calls[0]["transaction"]["inventory_ids"] == ["record", "second"]
    assert len(calls) == 3
    assert all(call["history_changed_at"] == body["history_changed_at"] for call in calls[1:])
    assert all(call["audit_performed_by"] == "" for call in calls[1:])
    batch["performed_by"] = "  Alex Martin  "
    assert client.post(url, json=batch).status_code == 200
    assert all(call["audit_performed_by"] == "Alex Martin" and call["changed_by"] == "alice" for call in calls[-2:])
    assert calls[-2]["values"] == {**record["values"], "statut":"Panne"}
    assert client.post(url, json={**batch,"performed_by":"x"*161}).status_code == 422
    fields.append({"field_key":"commentaire","label":"Commentaire","field_kind":"text"})
    record["values"]["commentaire"] = "Observation précédente"
    for item, original in zip(batch["items"], (record, second)):
        item["version_token"] = _custom_service_record_version_token(original)
    calls.clear()
    assert client.post(url, json=batch).status_code == 422
    assert client.post(url, json={**batch,"comment_field_key":"nom"}).status_code == 422
    batch["comment_field_key"] = "commentaire"
    incomplete = {**batch["items"][1]}
    del incomplete["comment"]
    assert client.post(url, json={**batch, "items": [batch["items"][0], incomplete]}).status_code == 422
    assert not calls
    batch["items"][1]["comment"] = ""
    result = client.post(url, json=batch)
    assert result.status_code == 200, result.text
    assert calls[-2]["values"]["commentaire"] == calls[-2]["history_comment"] == "RAS"
    assert calls[-1]["values"]["commentaire"] == calls[-1]["history_comment"] == ""
    assert [item["comment"] for item in result.json()["items"]] == ["RAS", ""]
    batch["items"][1]["version_token"] = "obsolete"
    assert client.post(url, json=batch).status_code == 409


def test_individual_observations_follow_the_active_field_and_comment_only():
    from monitoring.services.module_views import individual_controls
    service = {"fields":[*FIELDS,{"field_key":"commentaire","field_kind":"text"}],
               "tile_config":{"linked_views":[VIEW, {**VIEW,"id":"second"}]}}
    previous = {"statut":"Actif","commentaire":"RAS"}
    assert individual_controls(service, previous, {**previous,"nom":"Renommé"}) == {}
    assert individual_controls(service, previous, {**previous,"commentaire":"Éteint"}) == {"statut":"Éteint"}
    assert individual_controls(service, previous, {"statut":"Panne","commentaire":"Éteint"}) == {"statut":"Éteint"}
    for views in ([], [{**VIEW,"enabled":False}], [{**VIEW,"allow_create":False}], [{**VIEW,"source":"history"}]):
        service["tile_config"]["linked_views"] = views
        assert individual_controls(service, previous, {"statut":"Panne","commentaire":"Éteint"}) == {}


def test_complete_audit_uses_source_module_and_configured_field():
    from monitoring.services.module_views import AuditInventoryConflict, save_audit_batch

    service = {"code": "bibliotheque", "fields": [{**FIELDS[0], "field_key": "etat_reliure"}],
               "tile_config": {"linked_views": [{**VIEW, "id": "inspection", "field_key": "etat_reliure"}]}}
    inventory = {f"livre-{i}" for i in range(503)}
    items = [SimpleNamespace(record_id=key, request_id=str(uuid4())) for key in sorted(inventory)]

    @contextmanager
    def transaction(*, service_code, inventory_ids):
        assert service_code == "bibliotheque"
        yield manager if set(inventory_ids) == inventory else None

    manager = SimpleNamespace(record_automation_transaction=transaction)
    saved = []
    def save(store, key, item):
        assert store is manager and key == "etat_reliure"
        saved.append(item.record_id)

    with pytest.raises(AuditInventoryConflict):
        save_audit_batch(manager, service, "inspection", items[:500], save)
    assert not saved
    save_audit_batch(manager, service, "inspection", items, save)
    assert set(saved) == inventory


@pytest.mark.skipif(os.getenv("ITOPS_TEST_MARIADB") != "1", reason="requires local MariaDB; temporary tables only")
def test_real_audits_are_atomic_paginated_and_keep_unchanged_passages(monkeypatch):
    import re
    import json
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
        manager.save_custom_service_record(service_code=service["code"],record_id="second",values={"statut":"Actif"},children=[])
        for incomplete in (["audit-record"], ["second", "other"], ["second", "audit-record", "other"]):
            with manager.record_automation_transaction(service_code=service["code"], inventory_ids=incomplete) as store:
                assert store is None
        with pytest.raises(RuntimeError, match="batch"):
            with manager.record_automation_transaction(service_code=service["code"],inventory_ids=["second", "audit-record"]) as store:
                for target in ("audit-record", "second"):
                    store.save_custom_service_record(service_code=service["code"], record_id=target,
                        values={"statut":"Panne"},children=[],change_source="audit",
                        force_history_fields=["statut"],history_request_id=uuid4().hex)
                raise RuntimeError("batch")
        with connection.cursor() as cursor:
            cursor.execute("SELECT payload_json FROM custom_service_records")
            assert [json.loads(row[0])["statut"] for row in cursor.fetchall()] == ["Actif","Actif"]
        first_id=uuid4().hex
        def audit(state,request_id,date="2026-01-04T23:30:00Z"):
            with manager.record_automation_transaction(service_code=service["code"],record_id="audit-record") as store:
                return store.save_custom_service_record(service_code=service["code"],record_id="audit-record",
                    values={"statut":state},children=[],change_source="audit",changed_by="technicien",
                    history_changed_at=date,force_history_fields=["statut"],history_request_id=request_id,history_comment="Passage terrain",
                    audit_performed_by="Alex Martin")
        audit("Actif",first_id)
        def last_inspection():
            return manager._latest_custom_service_record_history_summary(
                service_code=service["code"], record_ids=["audit-record"])["audit-record"]["statut"]["last_audit_date"]
        assert last_inspection() == "2026-01-05"
        audit("Panne",uuid4().hex,"2026-01-06T09:00:00Z")
        with pytest.raises(ValueError,match="déjà"):
            audit("Actif",first_id)
        page=manager.query_custom_service_record_history(service_code=service["code"],field_key="statut",audits_only=True,limit=1)
        assert page["total"] == 2 and len(page["items"]) == 1
        assert page["groups"] == [{"id":"2026-01-05:technicien","week":"2026-01-05","changed_by":"technicien","total":2,"changes":1,"unchanged":1}]
        assert page["items"][0]["audit_comment"] == "Passage terrain"
        assert page["items"][0]["audit_performed_by"] == "Alex Martin"
        assert page["items"][0]["changed_by"] == "technicien"
        assert page["items"][0]["recorded_at"]
        weekly = {**service, "tile_config": {"linked_views": [VIEW]}}
        def detail(mode, author="technicien"):
            return load_view(manager, weekly, "audits", date_from="2026-01-05", date_to="2026-01-11",
                             author=author, result_filter=mode, limit=1, offset=0)
        summary = detail("summary")
        assert summary["items"] == [] and summary["groups"] == [{**page["groups"][0], "audit_dates": ["2026-01-05", "2026-01-06"]}]
        assert detail("changed")["items"][0]["observed_value"] == "Panne"
        unchanged = detail("unchanged")
        assert unchanged["total"] == 1 and unchanged["items"][0]["observed_value"] == "Actif"
        assert detail("all")["total"] == 2
        assert detail("all", "autre")["total"] == 0
        later=manager.query_custom_service_record_history(service_code=service["code"],field_key="statut",audits_only=True,
            date_from="2026-01-05",date_to="2026-01-05",offset=0)
        assert later["total"] == 1 and later["items"][0]["old_value"] == later["items"][0]["new_value"]
        ungrouped=manager.query_custom_service_record_history(service_code=service["code"],field_key="statut",audits_only=True,group_by="none",limit=1,offset=1)
        assert ungrouped["groups"] == [] and len(ungrouped["items"]) == 1
        history=manager.query_custom_service_record_history(service_code=service["code"],field_key="statut",audits_only=False,group_by="week")
        assert history["total"] == 3  # two initial values + changed control
        assert last_inspection() == "2026-01-06"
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
        audit("Panne", uuid4().hex, "2026-01-03T10:00:00Z")
        assert last_inspection() == "2026-01-06"
        records = load_view(manager, service, "overview", search="Fiche", limit=1, offset=0)
        assert records["total"] == 1
        assert records["items"] == [{"id":"audit-record","record_id":"audit-record","field:statut":"Panne"}]
        service["fields"][0] = {**FIELDS[0], "track_history": False, "inline_editable": False}
        service["tile_config"]["linked_views"] = [VIEW]
        audit("Panne", uuid4().hex, "2026-01-08T23:30:00Z")
        audit("Panne", uuid4().hex, "2026-01-02T10:00:00Z")
        summary = manager._latest_custom_service_record_history_summary(
            service_code=service["code"], record_ids=["audit-record"])["audit-record"]["statut"]
        assert summary["changed_at"] == "2026-01-06 09:00:00"
        assert summary["last_audit_date"] == "2026-01-09"
        assert summary["last_audit_performer"] == "Alex Martin"
        assert summary["last_audit_comment"] == "Passage terrain"
        assert load_view(manager, service, "audits", limit=10, offset=0)["total"] == 5
        service["fields"].append({"field_key":"commentaire","field_kind":"text","track_history":True})
        with manager.record_automation_transaction(service_code=service["code"],record_id="audit-record") as store:
            store.save_custom_service_record(service_code=service["code"], record_id="audit-record",
                values={"statut":"Panne","commentaire":"Réparation prévue"}, children=[], change_source="audit",
                force_history_fields=["statut"],history_comment="Réparation prévue",history_request_id=uuid4().hex)
        with connection.cursor() as cursor:
            cursor.execute("SELECT change_source, audit_request_id FROM custom_service_record_history WHERE field_key='commentaire'")
            assert cursor.fetchone() == ("manual", None)
            cursor.execute("SELECT COUNT(*) FROM custom_service_record_history WHERE audit_comment='Réparation prévue'")
            assert cursor.fetchone()[0] == 1
        for note in ("Réparé", "Contrôle visuel"):
            with manager.record_automation_transaction(service_code=service["code"],record_id="audit-record") as store:
                store.save_custom_service_record(service_code=service["code"],record_id="audit-record",
                    values={"statut":"Actif","commentaire":note},children=[],change_source="manual",
                    changed_by="alice",individual_controls={"statut":note})
        followup = load_view(manager, service, "audits", limit=20, offset=0)
        assert followup["total"] == 8
        latest, changed = followup["items"][:2]
        assert latest["new_value"] == changed["new_value"] == "Actif"
        assert latest["audit_comment"] == "Contrôle visuel" and latest["changed_by"] == "alice"
        assert changed["old_value"] == "Panne"
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM custom_service_record_history WHERE record_id='second' AND audit_local_date IS NOT NULL")
            assert cursor.fetchone()[0] == 0
