import json
import os
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from monitoring.api.app import _register_admin_routes
from monitoring.services.sent_mail_archive import ArchivePreflightError
from monitoring.storage.mariadb_bootstrap import MariaDBBootstrapper
from monitoring.storage.mariadb_manager import MariaDBFileManager


@pytest.mark.skipif(os.getenv("ITOPS_TEST_TEMP_MARIADB") != "1", reason="requires temporary MariaDB tables")
def test_manual_mail_lifecycle_in_temporary_tables(monkeypatch):
    manager = MariaDBFileManager()
    assert manager.host in {"localhost", "127.0.0.1"}
    with manager._connect() as conn:
        with conn.cursor() as cursor:
            for name in ("provider_requests", "custom_service_records", "custom_service_record_history",
                         "custom_services", "custom_service_fields", "custom_service_children",
                         "app_settings", "app_data_migrations", "notification_templates"):
                cursor.execute(f"CREATE TEMPORARY TABLE shape_{name} LIKE {name}")
                cursor.execute(f"CREATE TEMPORARY TABLE {name} LIKE shape_{name}")
                cursor.execute(f"SELECT COUNT(*) FROM {name}")
                assert cursor.fetchone() == (0,)

        MariaDBBootstrapper.ensure_provider_mail_templates(conn)
        with conn.cursor() as cursor:
            cursor.execute("""UPDATE notification_templates SET recipient='support@example.org',
                              sender_address='it@example.org', cc='copy@example.org' WHERE task_type='provider:delete'""")
        MariaDBBootstrapper.ensure_group_provider_mail_templates(conn)
        with conn.cursor() as cursor:
            cursor.execute("""SELECT task_type, body_template, recipient, sender_address, cc FROM notification_templates
                              WHERE module_code='emails' AND task_type LIKE '%:group' AND is_active=1 AND is_default=1""")
            groups = {task: (body, recipient, sender, cc) for task, body, recipient, sender, cc in cursor.fetchall()}
            assert set(groups) == {"provider:create:group", "provider:delete:group", "provider:reset_password:group"}
            assert all(row[0].count("{{address_list}}") == 1 for row in groups.values())
            assert groups["provider:delete:group"][1:] == ("support@example.org", "it@example.org", "copy@example.org")
            cursor.execute("UPDATE notification_templates SET label='Local', is_active=0 WHERE code='provider-mail-delete-group'")
        MariaDBBootstrapper.ensure_group_provider_mail_templates(conn)
        with conn.cursor() as cursor:
            cursor.execute("SELECT label, is_active FROM notification_templates WHERE task_type='provider:delete:group'")
            assert list(cursor.fetchall()) == [("Local", 0)]

        MariaDBBootstrapper.ensure_email_service_rows(conn)
        MariaDBBootstrapper.ensure_email_creation_automation(conn)
        MariaDBBootstrapper.ensure_email_creation_automation(conn)

        class TestStore(MariaDBFileManager):
            def _ensure_database(self):
                pass

            def _connect(self):
                return nullcontext(self._transaction_connection or conn)

            def list_custom_service_records(self, *, service_code, record_id=None):
                with conn.cursor() as cursor:
                    cursor.execute("SELECT id, payload_json FROM custom_service_records WHERE service_code=%s",
                                   (service_code,))
                    return [{"id": key, "values": json.loads(raw)} for key, raw in cursor.fetchall()
                            if not record_id or key == record_id]

            def get_custom_service(self, **kwargs):
                with conn.cursor() as cursor:
                    cursor.execute("SELECT treeview_config FROM custom_services WHERE code='emails'")
                    return {"code": "emails", "treeview_config": cursor.fetchone()[0]}

            def upsert_custom_service_record_index(self, **kwargs):
                pass

            def find_notification_template_exact(self, **kwargs):
                return {"subject_template": "Test {{address}}", "body_template": "Test {{address}}",
                        "recipient": "provider@example.org"}

            def cancel_notification_tasks_for_source(self, **kwargs):
                pass

        store = TestStore()
        sent = []
        monkeypatch.setattr("monitoring.api.app.send_alert_email", lambda *args, **kwargs: sent.append(args))
        api = SimpleNamespace(logs=store, settings_service=SimpleNamespace(get=lambda: SimpleNamespace(smtp_host="test")))
        app = FastAPI()
        _register_admin_routes(app, lambda: api, lambda: SimpleNamespace(subject="sa"))
        client = TestClient(app)
        address = "alice@example.org"

        def records():
            return store.list_custom_service_records(service_code="emails")

        def send(action, **fields):
            response = client.post("/provider-requests", json={"action_code": action, **fields})
            assert response.status_code == 201, response.text
            return response.json()["id"]

        def resolve(key, resolution="done"):
            response = client.put(f"/provider-requests/{key}/resolve", json={"resolution": resolution})
            assert response.status_code == 200, response.text

        preview = client.post("/provider-requests/preview", json={
            "action_code": "create", "target_value": address, "account_type": "partage",
        })
        assert preview.json()["automated_count"] == 1
        assert not records() and not store.list_automation_execution_logs(service_code="emails")
        creation = send("create", target_value=address, account_type="partage")
        waiting, = records()
        assert waiting["values"]["status"] == "Création en attente"
        log, = store.list_automation_execution_logs(service_code="emails", record_id=waiting["id"])
        assert log["event_type"] == "provider_creation_sent"
        assert log["actions"] == [{"type": "ensure_request_record"}]
        assert store.get_provider_request(request_id=creation)["record_id"] == waiting["id"]
        resolve(creation, "partial")
        assert records() == [waiting]
        resolve(creation)
        original, = records()
        assert original["id"] == waiting["id"]
        assert original["values"] == {"address": address, "status": "Actif", "type_compte": "partage"}
        resolve(send("reset_password", account_address=address))
        assert records() == [original]
        alias = send("add_alias", account_address=address, target_value="alias@example.org")
        assert records() == [original]
        resolve(alias)
        assert records()[0]["values"]["alias"] == "alias@example.org"
        deletion = send("delete", account_address=address.upper())
        assert records()[0]["values"]["status"] == "A supprimer"
        resolve(deletion, "rejected")
        assert records()[0]["values"]["status"] == "Actif"
        resolve(send("delete", account_address=address))
        assert records()[0]["values"]["status"] == "Supprime"
        retry = send("create", record_id=original["id"], target_value=address)
        assert records()[0]["values"]["status"] == "Création en attente"
        resolve(retry)
        restored, = records()
        assert restored["id"] == original["id"]
        assert restored["values"] == {**original["values"], "alias": "alias@example.org"}
        assert len(sent) == 6

        second = "bob@example.org"
        resolve(send("create", target_value=second))
        group = [{"record_id": row["id"], "target_value": row["values"]["address"]} for row in records()]
        send("delete", targets=group)
        assert len(sent) == 8
        assert all(row["values"]["status"] == "A supprimer" for row in records())
        assert all(item["target_value"] in sent[-1][1] for item in group)
        for followup in store.open_mail_provider_requests():
            resolve(followup["id"], "rejected")
        assert all(row["values"]["status"] == "Actif" for row in records())

        manual = store.save_custom_service_record(service_code="emails", children=None, values={
            "address": "manual@example.org", "status": "Création en attente", "type_compte": "technique",
            "notes": "Conserver",
        })
        key = send("create", record_id=manual["id"], target_value="manual@example.org")
        assert len(records()) == 3
        resolve(key)
        assert store._provider_request_record(manual["id"])["values"] == {**manual["values"], "status": "Actif"}

        group = [{"record_id": row["id"], "target_value": row["values"]["address"]} for row in records()]
        send("create", targets=group)
        assert len(records()) == 3
        assert all(row["values"]["status"] == "Création en attente" for row in records())
        selected = records()[0]
        with store.record_automation_transaction(service_code="emails", record_id=selected["id"]) as tx:
            active = {**selected["values"], "status": "Actif"}
            tx.save_custom_service_record(service_code="emails", record_id=selected["id"], values=active, children=None)
            args = dict(record_id=selected["id"], action="create", previous=selected["values"], actor="agent")
            assert tx.complete_provider_request_from_record(**args, current={**active, "address": "other@example.org"}) is None
            completed = tx.complete_provider_request_from_record(**args, current=active)
            assert completed["status"] == "done" and completed["resolved_by"] == "agent"
            assert "fiche Emails" in completed["resolution_note"]
            assert tx.complete_provider_request_from_record(**args, current=active) is None
        assert len(store.open_mail_provider_requests()) == 2
        for followup in store.open_mail_provider_requests():
            resolve(followup["id"], "rejected")
        assert all(row["values"]["status"] == "Actif" for row in records())
        assert len(sent) == 10

        def fail(*args, **kwargs):
            raise ArchivePreflightError("Dossier IMAP inaccessible. Aucun mail envoyé.")

        monkeypatch.setattr("monitoring.api.app.send_alert_email", fail)
        monkeypatch.setattr("monitoring.api.app.log_with_timestamp", lambda *args, **kwargs: None)
        payload = {"action_code": "delete", "account_address": address}
        failure = client.post("/provider-requests", json=payload)
        assert failure.status_code == 502
        assert "Dossier IMAP inaccessible" in failure.json()["detail"]
        pending, = store.open_mail_provider_requests()
        assert pending["status"] == "pending"
        assert all(row["values"]["status"] == "Actif" for row in records())
        assert client.post("/provider-requests", json=payload).status_code == 409
        key = pending["id"]
        assert client.post(f"/provider-requests/{key}/cancel").status_code == 200
        assert not store.open_mail_provider_requests()
        assert all(row["values"]["status"] == "Actif" for row in records())

        payload = {"action_code": "create", "target_value": "delayed@example.org"}
        assert client.post("/provider-requests", json=payload).status_code == 502
        assert len(records()) == 3
        pending, = store.open_mail_provider_requests()
        key = pending["id"]
        assert client.post(f"/provider-requests/{key}/mark-sent").status_code == 200
        assert len(records()) == 4
        resolve(key, "rejected")
        linked = store.get_provider_request(request_id=key)["record_id"]
        assert store._provider_request_record(linked)["values"]["status"] == "Création refusée"

        legacy = store.create_provider_request(
            module_code="emails", action_code="create", record_id="", target_value="legacy@example.org",
            recipient="provider@example.org", subject="Test", body="Test", requested_by="sa",
            expected_values={}, confirmed_values={"address": "legacy@example.org", "type_compte": "generique", "status": "Actif"},
        )
        with conn.cursor() as cursor:
            cursor.execute("UPDATE provider_requests SET status='sent' WHERE id=%s", (legacy["id"],))
        conn.commit()
        assert len(records()) == 4  # Marking sent in SQL does not run an automation.
        with store.record_automation_transaction(service_code="emails", record_id="", allow_missing=True) as tx:
            recovered = tx.ensure_provider_creation_record(request_id=legacy["id"])
            assert tx.ensure_provider_creation_record(request_id=legacy["id"])["id"] == recovered["id"]
        assert len(records()) == 5
        resolve(legacy["id"])
        assert store._provider_request_record(recovered["id"])["values"]["status"] == "Actif"

        config = json.loads(store.get_custom_service()["treeview_config"])
        rule, = config["automation_rules"]
        rule["enabled"] = False
        with conn.cursor() as cursor:
            cursor.execute("UPDATE custom_services SET treeview_config=%s WHERE code='emails'", (json.dumps(config),))
        conn.commit()
        MariaDBBootstrapper.ensure_email_creation_automation(conn)
        monkeypatch.setattr("monitoring.api.app.send_alert_email", lambda *args, **kwargs: sent.append(args))
        preview = client.post("/provider-requests/preview", json={
            "action_code": "create", "target_value": "disabled@example.org",
        })
        assert preview.json()["automated_count"] == 0
        unlinked = send("create", target_value="disabled@example.org")
        assert not store.get_provider_request(request_id=unlinked)["record_id"]
        resolve(unlinked)
        assert len(records()) == 5
