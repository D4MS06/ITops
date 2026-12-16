import hashlib
import os
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from monitoring.api.schemas import MaintenanceAction, MaintenanceApply, MaintenancePlan
from monitoring.services import maintenance_treatments as ops
from monitoring.tests.test_admin_role_boundaries import _client


def test_routes_require_admin():
    client, _, _ = _client()
    plan = {"action": {"kind": "orphan_indexes"}, "version": "0"*64}
    for path, body in [("maintenance/preview", plan["action"]),
                       ("maintenance/apply", {**plan, "backup_sha256": "1"*64}),
                       ("backup", {"maintenance": plan, "backup_password": "example-local-only"})]:
        assert client.post("/admin/database/" + path, json=body).status_code == 403


def test_receipt_requires_verified_backup_exact_file_session_and_version(monkeypatch):
    manager = SimpleNamespace(db_name="test")
    user = SimpleNamespace(subject="sa", token="A")
    plan = MaintenancePlan(action={"kind": "reindex", "module": "demo"}, version="a"*64)
    monkeypatch.setattr(ops, "preview", lambda *_: {"version": plan.version})
    monkeypatch.setattr(ops, "_apply_module", lambda *_: 1)
    monkeypatch.setattr(ops, "_RECEIPTS", {})
    content = b"fixture"
    request = MaintenanceApply(**plan.model_dump(), backup_sha256=hashlib.sha256(content).hexdigest())
    with pytest.raises(ops.MaintenanceConflict):
        ops.apply(manager, user, request)
    with pytest.raises(RuntimeError):
        ops.prepare_backup(manager, user, plan, lambda: (_ for _ in ()).throw(RuntimeError()))
    assert not ops._RECEIPTS
    ops.prepare_backup(manager, user, plan, lambda: content)
    for field in ("version", "backup_sha256"):
        with pytest.raises(ops.MaintenanceConflict):
            ops.apply(manager, user, request.model_copy(update={field:"b"*64}))
    with pytest.raises(ops.MaintenanceConflict):
        ops.apply(manager, SimpleNamespace(subject="sa", token="B"), request)
    assert ops.apply(manager, user, request)["updated"] == 1
    with pytest.raises(ops.MaintenanceConflict):
        ops.apply(manager, user, request)
    ops.prepare_backup(manager, user, plan, lambda: content)
    monkeypatch.setattr(ops, "TTL", -1)
    ops.prepare_backup(manager, user, plan, lambda: content)
    with pytest.raises(ops.MaintenanceConflict):
        ops.apply(manager, user, request)


def test_cleanup_only_unconfigured_equal_positions_without_sync():
    action = MaintenanceAction(kind="legacy_gps", module="demo", source="old", target="position")
    fields = {"position":"gps"}
    rows = [("a", '{"old":"43,7","position":"43, 7"}', None, "", "demo"),
            ("b", '{"old":"43,7","position":"43, 8"}', None, "", "demo"),
            ("c", '{"old":"43,7","position":"43, 7"}', None, "active_directory", "demo"),
            ("d", '{"old":"invalid","position":"invalid"}', None, "", "demo")]
    assert ops._eligible(action, fields, "{}", rows) == ["a"]
    for schema, config in [({**fields,"old":"text"}, "{}"), (fields, '{"key":"old"}')]:
        with pytest.raises(ops.MaintenanceConflict):
            ops._eligible(action, schema, config, rows)


@pytest.mark.skipif(os.getenv("ITOPS_TEST_MARIADB") != "1", reason="temporary MariaDB tables")
def test_transaction_recheck_rollback_and_repair(monkeypatch):
    from monitoring.storage.mariadb_manager import MariaDBFileManager
    manager = MariaDBFileManager()
    with manager._connect() as connection:
        with connection.cursor() as cursor:
            for table in ("custom_service_records", "custom_service_children", "custom_service_record_history",
                          "custom_services", "custom_service_fields", "provider_requests",
                          "custom_service_reminder_tasks", "notification_tasks",
                          "custom_service_relation_links", "custom_service_relations"):
                cursor.execute(f"CREATE TEMPORARY TABLE template_{table} LIKE {table}")
                cursor.execute(f"CREATE TEMPORARY TABLE {table} LIKE template_{table}")
            cursor.execute("SELECT COLLATION_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='custom_service_records' AND COLUMN_NAME='id'")
            collation = cursor.fetchone()[0]
            assert collation.startswith("utf8mb4_") and collation.isidentifier()
            cursor.execute(f"""CREATE TEMPORARY TABLE custom_service_record_index(
                record_id VARCHAR(191) PRIMARY KEY,service_code VARCHAR(64),label_value VARCHAR(500),
                search_blob TEXT,indexed_at DATETIME DEFAULT CURRENT_TIMESTAMP) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE={collation}""")
            cursor.execute("INSERT INTO custom_services(code,label,treeview_config,description) VALUES ('demo','Demo','{}','')")
            cursor.execute("""INSERT INTO custom_service_fields(service_code,field_key,label,field_kind,options,default_value,placeholder,help_text)
                              VALUES ('demo','position','Position','gps','','','','')""")
            cursor.execute("""INSERT INTO custom_service_records(id,service_code,payload_json,created_at,updated_at,trash_reason)
                              VALUES ('a','demo','{"old":"43,7","position":"43, 7","empty":""}',NOW(),NOW(),'')""")
            cursor.execute("""INSERT INTO custom_service_record_index(record_id,service_code,label_value,search_blob)
                              VALUES ('ghost','demo','','')""")
        connection.commit()
        monkeypatch.setattr(manager, "_open_connection", lambda: nullcontext(connection))
        monkeypatch.setattr(manager, "_ensure_database", lambda: None)
        monkeypatch.setattr(manager, "get_custom_service", lambda **kw: {"code":"demo","fields":[{"field_key":"position"}]})
        action = MaintenanceAction(kind="legacy_gps", module="demo", source="old", target="position")
        version = ops.preview(manager, action)["version"]
        with pytest.raises(ops.MaintenanceConflict):
            ops._apply_module(manager, action, "0"*64)
        with monkeypatch.context() as patch:
            patch.setattr(ops, "upsert_record_index", lambda **kw: (_ for _ in ()).throw(RuntimeError()))
            with pytest.raises(RuntimeError):
                ops._apply_module(manager, action, version)
        assert ops.preview(manager, action)["version"] == version
        for item in (MaintenanceAction(kind="reindex", module="demo"), action,
                     MaintenanceAction(kind="empty_legacy", module="demo", source="empty"),
                     MaintenanceAction(kind="orphan_indexes")):
            plan = MaintenancePlan(action=item, version=ops.preview(manager, item)["version"])
            user = SimpleNamespace(subject="sa", token="fixture")
            content = ops.prepare_backup(manager, user, plan, lambda: b"fixture")
            request = MaintenanceApply(**plan.model_dump(), backup_sha256=hashlib.sha256(content).hexdigest())
            assert ops.apply(manager, user, request)["updated"] == 1
        assert manager.list_custom_service_records(service_code="demo")[0]["values"] == {"position":"43, 7"}
        assert not ops.storage.index_orphans(connection)
        # All record, relation and index tables here are connection-local copies.
        with connection.cursor() as cursor:
            cursor.execute("""INSERT INTO custom_service_relations(id,source_service_code,target_service_code,track_history)
                              VALUES (1,'demo','utilisateurs',0),(2,'demo','services',1)""")
            cursor.execute("""INSERT INTO custom_service_relation_links(relation_id,source_record_id,target_record_id,created_at,updated_at)
                              VALUES (1,'a','user',NOW(),NOW()),(1,'ghost','user2',NOW(),NOW()),
                                     (2,'ghost','service',NOW(),NOW())""")
            connection.commit()
            links = MaintenanceAction(kind="orphan_links", module="demo", target="utilisateurs")
            assert ops.storage.orphan_links(manager, connection, "demo", "services")[0]["protected"]
            with pytest.raises(ops.MaintenanceConflict, match="liens ont changé"):
                ops.preview(manager, links.model_copy(update={"record_version": "f"*64}))
            preview = ops.preview(manager, links)
            assert preview["count"] == 1
            plan = MaintenancePlan(action=links, version=preview["version"])
            payload = MaintenanceApply(**plan.model_dump(), backup_sha256=hashlib.sha256(b"test").hexdigest())
            ops.prepare_backup(manager, user, plan, lambda: b"test")
            cursor.execute("UPDATE custom_service_relations SET required=1 WHERE id=1")
            connection.commit()
            with pytest.raises(ops.MaintenanceConflict):
                ops.apply(manager, user, payload)
            cursor.execute("UPDATE custom_service_relations SET required=0 WHERE id=1")
            connection.commit()
            ops.prepare_backup(manager, user, plan, lambda: b"test")
            assert ops.apply(manager, user, payload)["updated"] == 1
            cursor.execute("SELECT target_record_id FROM custom_service_relation_links ORDER BY relation_id")
            assert [r[0] for r in cursor.fetchall()] == ["user", "service"]
        with connection.cursor() as cursor:
            cursor.execute("UPDATE custom_service_fields SET unique_value=1 WHERE service_code='demo'")
            cursor.execute("""INSERT INTO custom_service_records(id,service_code,payload_json,created_at,updated_at,trash_reason)
                              VALUES ('copy','demo','{"position":"43, 7","retired":"old"}',NOW(),NOW(),''),
                                     ('solo','demo','{"position":"44, 7","retired":"old"}',NOW(),NOW(),'')""")
            connection.commit()
            batch = MaintenanceAction(kind="legacy_duplicates", module="demo", source="retired")
            plan = MaintenancePlan(action=batch, version=ops.preview(manager, batch)["version"])
            payload = MaintenanceApply(**plan.model_dump(), backup_sha256=hashlib.sha256(b"test").hexdigest())
            with pytest.raises(ops.MaintenanceConflict):
                ops.apply(manager, user, payload)
            ops.prepare_backup(manager, user, plan, lambda: b"test")
            assert ops.apply(manager, user, payload)["updated"] == 1
            cursor.execute("SELECT id,sync_status FROM custom_service_records ORDER BY id")
            assert list(cursor.fetchall()) == [("a","active"),("copy","trashed"),("solo","active")]
            with pytest.raises(ops.MaintenanceConflict):
                ops.preview(manager, batch)
        row = ops.storage.maintenance_rows(manager, "demo")[2][0]
        removal = MaintenanceAction(kind="delete_record", module="demo", record_id="a",
                                    record_version=ops.maintenance_record_version(row))
        preview = ops.preview(manager, removal)
        assert not preview["trash"]
        plan = MaintenancePlan(action=removal, version=preview["version"])
        payload = MaintenanceApply(**plan.model_dump(), backup_sha256=hashlib.sha256(b"test").hexdigest())

        def delete(store, code, record_id):
            assert store.delete_custom_service_record(service_code=code, record_id=record_id, changed_by="sa") == 1

        with pytest.raises(ops.MaintenanceConflict):
            ops.apply(manager, user, payload, delete)
        ops.prepare_backup(manager, user, plan, lambda: b"test")
        assert ops.apply(manager, user, payload, delete)["updated"] == 1
        assert [r["id"] for r in manager.list_custom_service_records(service_code="demo")] == ["solo"]
        assert not ops.storage.index_orphans(connection)


def test_encrypted_backup_route_gates_treatment(monkeypatch, tmp_path):
    import importlib
    from cryptography.fernet import Fernet
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from monitoring.tests.test_admin_role_boundaries import _Store

    app_module = importlib.import_module("monitoring.api.app")
    manager = _Store()
    manager.db_name = "fixture"
    session = SimpleNamespace(subject="root-admin", token="session")
    app = FastAPI()
    app_module._register_admin_routes(app, lambda: SimpleNamespace(logs=manager), lambda: session)
    client = TestClient(app)
    key = Fernet.generate_key()
    material = {"vault": Fernet(key).encrypt(b"{}"), "master_key": key}
    vault = SimpleNamespace(export_recovery_material=lambda: material,
                            validate_recovery_material=lambda vault_data, master_key: Fernet(master_key).decrypt(vault_data))
    monkeypatch.setattr(app_module, "_secrets_store", lambda: SimpleNamespace(_vault=vault))
    path = tmp_path / "fake.sql"
    monkeypatch.setattr(app_module, "_create_database_backup_file", lambda manager: path)
    monkeypatch.setattr(ops, "_RECEIPTS", {})
    monkeypatch.setattr(ops, "preview", lambda *_: {"version":"a"*64})
    monkeypatch.setattr(ops, "_apply_module", lambda *_: 1)
    plan = {"action":{"kind":"reindex", "module":"demo"}, "version":"a"*64}
    options = {"backup_password":"fixture-password", "maintenance":plan}
    apply_url = "/admin/database/maintenance/apply"
    backup_url = "/admin/database/backup"
    path.write_text("SELECT 1;")
    assert client.post(backup_url, json=options).status_code == 422
    assert not ops._RECEIPTS
    sql = "".join(f"CREATE TABLE `custom_service{suffix}` (id INT);\n"
                  for suffix in ("s","_fields","_records","_record_history","_record_index"))
    path.write_bytes(sql.encode())
    ordinary = client.post(backup_url, json={"backup_password":"fixture-password"})
    assert ordinary.status_code == 200 and not ops._RECEIPTS
    path.write_bytes(sql.encode())
    response = client.post(backup_url, json=options)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert not path.exists()
    assert app_module._read_complete_backup(response.content,backup_password="fixture-password")[0] == sql.encode()
    payload = {**plan, "backup_sha256":hashlib.sha256(ordinary.content).hexdigest()}
    assert client.post(apply_url,json=payload).status_code == 409
    payload["backup_sha256"] = hashlib.sha256(response.content).hexdigest()
    assert client.post(apply_url,json=payload).json() == {"updated":1}
    assert client.post(apply_url,json=payload).status_code == 409


def test_delete_requires_module_permission_and_current_record(monkeypatch):
    from monitoring.tests.test_custom_service_owner_routes import _client as module_client
    client, store, actor = module_client()
    actor["subject"] = "admin-user"
    monkeypatch.setattr(store, "subject_has_module_permission", lambda **kw: kw["permission"] == "read")
    for kind in ("legacy_gps", "empty_legacy", "legacy_duplicates"):
        response = client.post("/admin/database/maintenance/preview", json={"kind":kind, "module":"existing", "source":"old"})
        assert response.status_code == 403
    action = {"kind":"delete_record", "module":"existing", "record_id":"one", "record_version":"a"*64}
    plan = {"action":action,"version":"b"*64}
    for path, body in [("maintenance/preview",action), ("maintenance/apply",{**plan,"backup_sha256":"a"*64}),
                       ("backup",{"maintenance":plan,"backup_password":"fixture-password"})]:
        assert client.post("/admin/database/"+path, json=body).status_code == 403
    monkeypatch.setattr(store, "subject_has_module_permission", lambda **kw: True)
    row = ("one", "{}", None, "active_directory", "existing")
    monkeypatch.setattr(ops.storage,"maintenance_rows",lambda *_: ({}, "", [row]))
    url = "/admin/database/maintenance/preview"
    assert client.post(url, json=action).status_code == 409
    action["record_version"] = ops.maintenance_record_version(row)
    result = client.post(url, json=action).json()
    assert result["count"] == 1 and result["trash"] is True
    action["record_id"] = "other"
    assert client.post(url, json=action).status_code == 409
