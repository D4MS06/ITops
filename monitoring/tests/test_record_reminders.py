from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import importlib
import json
import os
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from monitoring.api.app import _execute_custom_service_automation_event, _execute_notification_task, _register_admin_routes
from monitoring.services.business_calendar import business_deadline, french_national_holidays
from monitoring.services.custom_service_documents import remove_record_document
from monitoring.services.record_reminders import process_record_reminders
from monitoring.storage.mariadb_manager import MariaDBFileManager


@pytest.mark.parametrize("start,calendar,expected", [
    ("2026-03-27 15:00:00", "fr_national", "2026-04-08T14:00:00+00:00"),
    ("2026-03-27 15:00:00", "weekdays", "2026-04-07T14:00:00+00:00"),
    ("2026-04-30 08:00:00", "fr_national", "2026-05-13T08:00:00+00:00"),
    ("2026-12-24 09:00:00", "fr_national", "2027-01-06T09:00:00+00:00"),
])
def test_deadline_counts_business_days_and_preserves_paris_time(start, calendar, expected):
    assert business_deadline(start, days=7, calendar=calendar).isoformat() == expected
    assert len(french_national_holidays(2026)) == 11


@contextmanager
def reminder_app(monkeypatch):
    manager = MariaDBFileManager()
    rule = {"id": "followup", "enabled": True,
            "trigger": {"type": "mail_followup", "offset_days": 7, "calendar": "fr_national"},
            "conditions": [{"field_key": "status", "operator": "equals", "value": "Waiting"}],
            "actions": [{"type": "request_mail_reminder", "document_field_key": "quote", "template_code": "reminder"}]}
    service = {"code": "quotes", "label": "Demandes", "is_active": True,
               "fields": [{"field_key": "objet", "label": "Objet"}, {"field_key": "status", "label": "Statut"}, {"field_key": "quote", "label": "Devis"}],
               "tile_config": {"record_mail": {"enabled": True}, "documents": {"enabled": True, "entries": [{"field_key": "quote", "storage_root_id": "test"}]}},
               "automation_rules": [rule]}
    deliveries, allowed = [], {"read", "update"}
    with manager._connect() as conn:
        with conn.cursor() as cursor:
            for table in ("custom_service_records", "provider_requests", "notification_tasks", "notification_templates", "linked_files"):
                cursor.execute(f"CREATE TEMPORARY TABLE schema_{table} LIKE {table}")
                cursor.execute(f"CREATE TEMPORARY TABLE {table} LIKE schema_{table}")
            cursor.execute("""INSERT INTO custom_service_records(id,service_code,payload_json,trash_reason,created_at,updated_at)
                VALUES('r','quotes',%s,'',UTC_TIMESTAMP(),UTC_TIMESTAMP())""", (json.dumps({"objet": "Matériel", "status": "Waiting"}),))
        conn.commit()
        monkeypatch.setattr(manager, "_open_connection", lambda: nullcontext(conn))
        monkeypatch.setattr(manager, "_bootstrap_completed", True)
        monkeypatch.setattr(manager, "get_custom_service", lambda **kwargs: service if kwargs["code"] == "quotes" else None)
        monkeypatch.setattr(manager, "list_custom_services", lambda: [service])
        monkeypatch.setattr(manager, "list_custom_service_relations", lambda **kwargs: [])
        monkeypatch.setattr(manager, "subject_has_module_permission", lambda **kwargs: kwargs["permission"] in allowed)
        monkeypatch.setattr(manager, "list_module_followup_subjects", lambda **kwargs: ["editor"])
        monkeypatch.setattr(manager, "list_directory_notification_contacts", lambda: [{"identifiers": ["editor"], "email": "editor@example.org"}])
        monkeypatch.setattr(importlib.import_module("monitoring.api.app"), "send_alert_email",
                            lambda subject, body, **kwargs: deliveries.append((subject, body, kwargs)))
        content = {"target_value": "initial", "recipient": "supplier@example.org", "subject": "Demande initiale", "body": "Texte initial", "original_values": {}}
        manager.change_record_mail(module_code="quotes", record_id="r", actor="editor", action="prepare", revision=0, content=content)
        manager.change_record_mail(module_code="quotes", record_id="r", actor="editor", action="approve", revision=1, content=content)
        manager.change_record_mail(module_code="quotes", record_id="r", actor="editor", action="delivered", revision=2)
        with conn.cursor() as cursor:
            cursor.execute("UPDATE provider_requests SET sent_at='2026-03-27 15:00:00' WHERE action_code='record_mail'")
        conn.commit()
        manager.save_notification_template(code="reminder", label="Relance", module_code="quotes", task_type="record:preview",
                                           subject_template="Relance {{record.fields.objet}}", body_template="Merci de répondre à notre demande.")
        services = SimpleNamespace(logs=manager, settings_service=SimpleNamespace(get=lambda: SimpleNamespace(smtp_host="test.invalid")))
        app = FastAPI()
        _register_admin_routes(app, lambda: services, lambda: SimpleNamespace(subject="editor"))
        yield SimpleNamespace(store=manager, client=TestClient(app), service=service, rule=rule, deliveries=deliveries,
                              allowed=allowed, services=services, conn=conn)


def due_pass(store):
    process_record_reminders(store, now=datetime(2026, 4, 9, tzinfo=timezone.utc))


requires_database = pytest.mark.skipif(os.getenv("ITOPS_TEST_MARIADB") != "1", reason="requires ITops MariaDB")


@requires_database
def test_due_reminder_is_unique_shared_and_never_sends_the_external_mail(monkeypatch):
    with reminder_app(monkeypatch) as env:
        initial = env.store.get_provider_request(request_id=env.store.record_mail_id("quotes", "r"))
        process_record_reminders(env.store, now=datetime(2026, 4, 8, 13, tzinfo=timezone.utc))
        assert env.store.list_record_mail_reminders() == []
        due_pass(env.store)
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        assert request["status"] == "awaiting_approval"
        task, = env.store.list_notification_tasks()
        _execute_notification_task(env.services, task)
        assert len(env.deliveries) == 1
        assert env.deliveries[0][2]["recipients"] == ["editor@example.org"]
        path = "/admin/custom-services/quotes/records/r/mail"
        params = {"reminder_id": request["id"]}
        prepare = env.client.post(path + "/prepare", params=params,
                                  json={"template_code": "reminder", "recipient": request["recipient"], "revision": len(request["events"])})
        assert prepare.status_code == 200, prepare.text
        draft = prepare.json()
        due_pass(env.store)
        assert len(env.store.list_notification_tasks()) == 1
        approval = {"revision": len(draft["events"]), "recipient": draft["recipient"], "subject": draft["subject"], "body": "Texte ajusté"}
        sent = env.client.post(path + "/approve", params=params, json=approval)
        assert sent.status_code == 200, sent.text
        assert sent.json()["status"] == "sent"
        assert env.client.post(path + "/approve", params=params, json=approval).status_code == 409
        assert len(env.deliveries) == 2 and env.deliveries[1][2]["recipients"] == ["supplier@example.org"]
        assert env.store.get_provider_request(request_id=initial["id"]) == initial
        due_pass(env.store)
        assert len(env.store.list_record_mail_reminders()) == 1


@requires_database
@pytest.mark.parametrize("stop", ["document", "cancelled", "rule_disabled", "rights"])
def test_receipt_cancellation_and_rights_stop_approval_before_smtp(monkeypatch, stop):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        if stop == "document":
            env.store.upsert_linked_file(file_id="pdf", owner_kind="custom_service_record", owner_id="r", module_code="quotes",
                                        category="document_quote", filename="quote.pdf", stored_path="test/quote.pdf", size_bytes=1)
        elif stop == "cancelled":
            with env.conn.cursor() as cursor:
                cursor.execute("UPDATE custom_service_records SET payload_json=%s WHERE id='r'", (json.dumps({"objet": "Matériel", "status": "Cancelled"}),))
            env.conn.commit()
        elif stop == "rule_disabled":
            env.rule["enabled"] = False
        else:
            env.allowed.remove("update")
        response = env.client.post("/admin/custom-services/quotes/records/r/mail/approve", params={"reminder_id": request["id"]},
                                   json={"revision": len(request["events"]), "recipient": request["recipient"], "subject": "Relance", "body": "Texte"})
        assert response.status_code == (403 if stop == "rights" else 409), response.text
        assert env.deliveries == []
        if stop != "rights":
            due_pass(env.store)
            assert env.store.get_provider_request(request_id=request["id"])["status"] == "cancelled"
            assert env.store.list_notification_tasks()[0]["status"] == "cancelled"


@requires_database
def test_deferral_and_ignore_are_revision_checked_and_not_reactivated(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        path = f"/followups/{request['id']}/reminder-decision"
        response = env.client.post(path, json={"decision": "defer", "revision": 1, "due_at": "2099-05-10", "note": "Attendre le fournisseur"})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "deferred"
        assert response.json()["reminder_due_at"] == "2099-05-10 07:00:00"
        assert env.client.post(path, json={"decision": "ignore", "revision": 1}).status_code == 409
        due_pass(env.store)
        assert env.store.list_record_mail_reminders()[0]["status"] == "deferred"
        process_record_reminders(env.store, now=datetime(2099, 5, 11, tzinfo=timezone.utc))
        current = env.store.get_provider_request(request_id=request["id"])
        assert current["status"] == "awaiting_approval"
        response = env.client.post(path, json={"decision": "ignore", "revision": len(current["events"])})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "ignored"
        process_record_reminders(env.store, now=datetime(2099, 5, 12, tzinfo=timezone.utc))
        assert env.store.list_record_mail_reminders()[0]["status"] == "ignored"
        assert env.deliveries == []


@requires_database
def test_deferred_reminder_can_be_rescheduled_or_ignored_but_cannot_be_sent_early(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        path = f"/followups/{request['id']}/reminder-decision"
        deferred = env.client.post(path, json={"decision": "defer", "revision": 1, "due_at": "2099-05-10"})
        assert deferred.status_code == 200
        current = deferred.json()
        approval = env.client.post("/admin/custom-services/quotes/records/r/mail/approve",
            params={"reminder_id": request["id"]}, json={"revision": len(current["events"]),
            "recipient": request["recipient"], "subject": "Relance", "body": "Texte"})
        assert approval.status_code == 409
        postponed = env.client.post(path, json={"decision": "defer", "revision": len(current["events"]), "due_at": "2099-05-12"})
        assert postponed.status_code == 200, postponed.text
        assert postponed.json()["reminder_due_at"] == "2099-05-12 07:00:00"
        stale = env.client.post(path, json={"decision": "ignore", "revision": len(current["events"])})
        assert stale.status_code == 409
        ignored = env.client.post(path, json={"decision": "ignore", "revision": len(postponed.json()["events"])})
        assert ignored.status_code == 200, ignored.text
        process_record_reminders(env.store, now=datetime(2099, 5, 13, tzinfo=timezone.utc))
        assert env.store.get_provider_request(request_id=request["id"])["status"] == "ignored"
        assert env.deliveries == []


@requires_database
def test_stale_notification_snapshot_cannot_overwrite_confirmed_delivery(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        snapshot, = env.store.list_notification_tasks()
        delivered = _execute_notification_task(env.services, snapshot)
        assert delivered["status"] == "sent"
        env.rule["enabled"] = False
        due_pass(env.store)
        with pytest.raises(ValueError, match="prise en charge"):
            _execute_notification_task(env.services, snapshot)
        current, = env.store.list_notification_tasks()
        assert current["status"] == "sent" and current["sent_at"] == delivered["sent_at"]
        assert len(env.deliveries) == 1


@requires_database
@pytest.mark.parametrize("metadata", ["{invalid", "[]", "null", '"text"'])
def test_invalid_reminder_metadata_blocks_delivery_and_is_cancelled_cleanly(monkeypatch, metadata):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        with env.conn.cursor() as cursor:
            cursor.execute("UPDATE provider_requests SET original_values_json=%s WHERE id=%s",
                           (json.dumps({"mail_reminder": metadata}), request["id"]))
        env.conn.commit()
        response = env.client.post("/admin/custom-services/quotes/records/r/mail/approve",
            params={"reminder_id": request["id"]}, json={"revision": len(request["events"]),
            "recipient": request["recipient"], "subject": "Relance", "body": "Texte"})
        assert response.status_code == 409, response.text
        due_pass(env.store)
        assert env.store.get_provider_request(request_id=request["id"])["status"] == "cancelled"
        assert env.deliveries == []


@requires_database
def test_notification_lease_and_unknown_smtp_delivery_never_resend_automatically(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        task, = env.store.list_notification_tasks()
        def fail(*args, **kwargs):
            raise OSError("SMTP outcome unknown")
        monkeypatch.setattr(importlib.import_module("monitoring.api.app"), "send_alert_email", fail)
        with pytest.raises(OSError):
            _execute_notification_task(env.services, task)
        assert env.store.list_notification_tasks()[0]["status"] == "delivery_unknown"
        with pytest.raises(ValueError, match="prise en charge"):
            _execute_notification_task(env.services, task)
        due_pass(env.store)
        assert env.store.list_notification_tasks()[0]["status"] == "delivery_unknown"


@requires_database
def test_reminder_cannot_overwrite_another_record_and_initial_delivery_is_preserved(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        response = env.client.get("/admin/custom-services/quotes/records/other/mail", params={"reminder_id": request["id"]})
        assert response.status_code == 404
        env.rule["trigger"]["not_before"] = "2026-11-27T00:00:00+00:00"
        due_pass(env.store)
        assert env.store.get_provider_request(request_id=request["id"])["status"] == "cancelled"
        assert env.deliveries == []


@requires_database
@pytest.mark.parametrize("remove_rule", [False, True])
def test_record_and_document_changes_wait_for_an_inflight_reminder(monkeypatch, remove_rule):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        content = {"target_value": "reminder", "recipient": request["recipient"], "subject": "Relance", "body": "Texte"}
        def check_inflight(*args, **kwargs):
            if remove_rule:
                env.service["automation_rules"] = []
            with pytest.raises(ValueError, match="cours d’envoi"):
                env.store.require_no_sending_record_reminder(module_code="quotes", record_id="r")
            with pytest.raises(ValueError, match="cours d’envoi"):
                env.store.save_custom_service_record(service_code="quotes", record_id="r", values={"status": "Received"}, children=[])
            with pytest.raises(ValueError, match="cours d’envoi"):
                env.store.delete_custom_service_record(service_code="quotes", record_id="r")
            with pytest.raises(ValueError, match="cours d’envoi"):
                remove_record_document(env.store, service=env.service, record_id="r", file_id="other", actor="editor")
            assert env.store.get_linked_file(file_id="other") is not None
        env.store.upsert_linked_file(file_id="other", owner_kind="custom_service_record", owner_id="r", module_code="quotes",
                                    category="document_other", filename="other.pdf", stored_path="test/other.pdf", size_bytes=1)
        monkeypatch.setattr(importlib.import_module("monitoring.api.app"), "send_alert_email", check_inflight)
        response = env.client.post("/admin/custom-services/quotes/records/r/mail/approve", params={"reminder_id": request["id"]},
                                   json={**{key: content[key] for key in ("recipient", "subject", "body")}, "revision": len(request["events"])})
        assert response.status_code == 200, response.text
        env.store.require_no_sending_record_reminder(module_code="quotes", record_id="r")


@requires_database
def test_document_receipt_and_reminder_cancellation_share_the_record_transaction(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        with pytest.raises(RuntimeError, match="rollback"):
            with env.store.record_automation_transaction(service_code="quotes", record_id="r") as store:
                store.upsert_linked_file(file_id="pdf", owner_kind="custom_service_record", owner_id="r", module_code="quotes",
                    category="document_quote", filename="quote.pdf", stored_path="test/quote.pdf", size_bytes=1)
                record, = store.list_custom_service_records(service_code="quotes", record_id="r")
                _execute_custom_service_automation_event(store, service=env.service, record=record,
                    event={"type": "document_linked", "field_key": "quote", "source": "manual"}, actor="editor")
                assert store.get_provider_request(request_id=request["id"])["status"] == "cancelled"
                raise RuntimeError("rollback")
        assert env.store.get_provider_request(request_id=request["id"])["status"] == "awaiting_approval"
        assert env.store.list_notification_tasks()[0]["status"] == "pending"


@requires_database
def test_unknown_external_delivery_requires_verification_and_a_new_human_approval(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        def fail(*args, **kwargs):
            raise OSError("SMTP outcome unknown")
        monkeypatch.setattr(importlib.import_module("monitoring.api.app"), "send_alert_email", fail)
        path = "/admin/custom-services/quotes/records/r/mail"
        params = {"reminder_id": request["id"]}
        response = env.client.post(path + "/approve", params=params, json={"revision": len(request["events"]),
                                   "recipient": request["recipient"], "subject": "Relance", "body": "Texte"})
        assert response.status_code == 502
        uncertain = env.store.get_provider_request(request_id=request["id"])
        assert uncertain["status"] == "pending"
        due_pass(env.store)
        assert env.store.get_provider_request(request_id=request["id"])["status"] == "pending"
        result = env.client.post(path + "/retry", params={**params, "revision": len(uncertain["events"])})
        assert result.status_code == 200, result.text
        assert result.json()["status"] == "awaiting_approval"
        assert env.deliveries == []
        monkeypatch.setattr(importlib.import_module("monitoring.api.app"), "send_alert_email",
                            lambda *args, **kwargs: env.deliveries.append(kwargs))
        resumed = result.json()
        response = env.client.post(path + "/approve", params=params, json={"revision": len(resumed["events"]),
                                   "recipient": request["recipient"], "subject": "Relance vérifiée", "body": "Texte"})
        assert response.status_code == 200
        assert len(env.deliveries) == 1


@requires_database
def test_verified_reminder_never_creates_a_legacy_global_provider_notification(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        request, = env.store.list_record_mail_reminders()
        env.store.change_record_mail(module_code="quotes", record_id="r", actor="editor", action="approve",
                                    reminder_id=request["id"], revision=len(request["events"]),
                                    content={"target_value": "reminder", "recipient": request["recipient"], "subject": "Relance", "body": "Texte"})
        response = env.client.post(f"/provider-requests/{request['id']}/mark-sent")
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "sent"
        assert env.deliveries == []
        assert all(task["trigger_field_key"] != "followup_request" for task in env.store.list_notification_tasks())


@requires_database
def test_new_rule_excludes_old_mail_until_retroactive_scope_is_explicitly_selected(monkeypatch):
    with reminder_app(monkeypatch) as env:
        env.rule["trigger"]["not_before"] = "2026-11-27T00:00:00+00:00"
        process_record_reminders(env.store, now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        assert env.store.list_record_mail_reminders() == []
        env.rule["trigger"].pop("not_before")
        process_record_reminders(env.store, now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        assert env.store.list_record_mail_reminders()[0]["status"] == "awaiting_approval"


@requires_database
def test_policy_change_replaces_stale_approval_once_and_ignores_unrelated_editor_fields(monkeypatch):
    with reminder_app(monkeypatch) as env:
        due_pass(env.store)
        first, = env.store.list_record_mail_reminders()
        env.rule["actions"][0].update(field_key="", value="", recipient_kind="", recipient_value="")
        due_pass(env.store)
        assert len(env.store.list_record_mail_reminders()) == 1
        assert env.store.get_provider_request(request_id=first["id"])["status"] == "awaiting_approval"
        env.rule["trigger"]["calendar"] = "weekdays"
        due_pass(env.store)
        due_pass(env.store)
        rows = env.store.list_record_mail_reminders()
        assert len(rows) == 2
        assert {row["status"] for row in rows} == {"cancelled", "awaiting_approval"}
