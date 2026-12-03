from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
import importlib
import json
import os
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from monitoring.api.app import _custom_service_record_version_token, _execute_custom_service_automation_event, _register_admin_routes, _register_config_routes
from monitoring.services.custom_service_documents import list_record_documents
from monitoring.services.record_reminders import process_record_reminders
from monitoring.storage.mariadb_manager import MariaDBFileManager
from monitoring.services.module_permissions import custom_service_module_code
from scripts.configure_devis_automations import quote_rules, quote_validation_rules
from scripts.configure_commande_engagements import order_rules, order_validation_rules, workflow_configuration


pytestmark = pytest.mark.skipif(os.getenv("ITOPS_TEST_MARIADB") != "1", reason="requires the ITops MariaDB schema")


def test_related_document_owners_resolve_both_directions_and_exclude_trashed_records(monkeypatch):
    source = {"code": "requests", "fields": []}
    target = {"code": "orders", "fields": []}
    relation = {"id": 53, "is_active": True, "cardinality": "one_to_one",
                "source_service_code": "requests", "target_service_code": "orders"}
    with temporary_automation_store(monkeypatch, source, target, relation) as manager:
        manager.save_custom_service_record(service_code="requests", record_id="q", values={}, children=[])
        manager.save_custom_service_record(service_code="orders", record_id="o", values={}, children=[])
        manager.save_custom_service_record_relation_link(service_code="requests", record_id="q",
            relation_id=53, linked_record_id="o")
        assert manager.related_custom_service_record_ids(service_code="orders", record_ids=["o", "direct"],
                                                        relation=relation) == {"o": ["q"], "direct": []}
        assert manager.related_custom_service_record_ids(service_code="requests", record_ids=["q"],
                                                        relation=relation) == {"q": ["o"]}
        with manager._connect() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE custom_service_records SET sync_status='trashed' WHERE id='q'")
            conn.commit()
        assert manager.related_custom_service_record_ids(service_code="orders", record_ids=["o"],
                                                        relation=relation) == {"o": []}


@contextmanager
def temporary_automation_store(monkeypatch, source, target, relation):
    manager = MariaDBFileManager()
    with manager._connect() as conn:
        with conn.cursor() as cursor:
            for table in ("custom_service_records", "provider_requests", "custom_service_children", "custom_service_record_history",
                          "custom_service_relation_links", "custom_service_record_index", "linked_files",
                          "notification_tasks", "app_settings"):
                if table == "custom_service_record_index":
                    cursor.execute(f"CREATE TEMPORARY TABLE schema_{table} ENGINE=InnoDB AS SELECT * FROM {table} LIMIT 0")
                    cursor.execute(f"ALTER TABLE schema_{table} ADD PRIMARY KEY(record_id)")
                else:
                    cursor.execute(f"CREATE TEMPORARY TABLE schema_{table} LIKE {table}")
                cursor.execute(f"CREATE TEMPORARY TABLE {table} LIKE schema_{table}")
        monkeypatch.setattr(manager, "_open_connection", lambda: nullcontext(conn))
        monkeypatch.setattr(manager, "_bootstrap_completed", True)
        monkeypatch.setattr(manager, "get_custom_service", lambda code: source if code == source["code"] else target)
        monkeypatch.setattr(manager, "list_custom_service_relations", lambda **_: [relation])
        monkeypatch.setattr(manager, "_get_custom_service_relation_by_id", lambda **_: relation)
        monkeypatch.setattr(manager, "save_automation_execution_log", lambda **_: None)
        yield manager


def test_quote_receipt_withdrawal_replacement_preserve_order_dates_and_stop_reminders(monkeypatch, tmp_path):
    source_code, target_code = "demandes_de_devis", "commandes_informatiques"
    source = {"code": source_code, "label": "Demandes", "is_active": True, "fields": [],
              "automation_rules": quote_rules(1) + [{
                  "id": "followup", "trigger": {"type": "mail_followup", "offset_days": 7},
                  "conditions": [{"field_key": "statut", "operator": "equals", "value": "En attente du devis"}],
                  "actions": [{"type": "request_mail_reminder", "document_field_key": "reference_devis"}],
              }],
              "tile_config": {"documents": {"enabled": True, "entries": [{
                  "field_key": "reference_devis", "storage_root_id": "local:linked_files", "folder_field_key": "objet",
              }]}}}
    target = {"code": target_code, "label": "Commandes", "is_active": True, "fields": [],
              "tile_config": {"documents": {"enabled": True, "entries": [{
                  "field_key": "reference_devis", "related_sources": [{"relation_id": "1", "field_key": "reference_devis"}],
              }]}}}
    for service in (source, target):
        service["fields"] = [{"field_key": key} for key in
                             "objet categorie priorite mode_achat statut suite_demande date_envoi date_demande_devis date_reception_devis reference_devis".split()]
    relation = {"id": 1, "cardinality": "one_to_one", "is_active": True,
                "source_service_code": source_code, "target_service_code": target_code}
    with temporary_automation_store(monkeypatch, source, target, relation) as manager:
        del manager.save_automation_execution_log  # Exercise the real transactional journal.
        monkeypatch.setattr(manager, "list_custom_services", lambda: [source, target])
        monkeypatch.setattr(manager, "list_module_followup_subjects", lambda **_: [])
        grants = {"read", "update", "create", "delete"}
        monkeypatch.setattr(manager, "subject_has_module_permission", lambda **kw: kw["permission"] in grants)
        manager.save_custom_service_record(service_code=source_code, record_id="q", children=[], values={
            "objet": "Acme", "statut": "En attente du devis", "date_envoi": "2026-11-01",
            "suite_demande": "Circuit d'achat", "reference_devis": "Référence texte conservée",
        })
        content = {"target_value": "initial", "recipient": "supplier@example.org", "subject": "Demande", "body": "Texte", "original_values": {}}
        for action, revision in (("prepare", 0), ("approve", 1), ("delivered", 2)):
            manager.change_record_mail(module_code=source_code, record_id="q", actor="tech", action=action,
                                       revision=revision, content=None if action == "delivered" else content)
        with manager._connect() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE provider_requests SET sent_at='2026-11-01 09:00:00'")
            conn.commit()
        def scheduler():
            process_record_reminders(manager, now=datetime(2027, 1, 1, tzinfo=timezone.utc))
        scheduler()
        reminder, = manager.list_record_mail_reminders()
        assert reminder["status"] == "awaiting_approval"
        manager.change_record_mail(module_code=source_code, record_id="q", actor="tech", action="prepare",
                                   revision=len(reminder["events"]), reminder_id=reminder["id"], content=content)
        folder = tmp_path / "Acme"
        folder.mkdir()
        original = folder / "quote.pdf"
        original.write_bytes(b"original PDF")
        replacement = folder / "replacement.pdf"
        replacement.write_bytes(b"replacement PDF")
        api = SimpleNamespace(logs=manager, device_config_files=SimpleNamespace(local_storage_root_dir=lambda: tmp_path))
        app = FastAPI()
        session = lambda: SimpleNamespace(subject="tech")
        _register_config_routes(app, lambda: api, session, session)
        client = TestClient(app, raise_server_exceptions=False)
        url = f"/admin/custom-services/{source_code}/records/q/document-links"
        def attach(name):
            return client.post(url, json={"root_id": "local:linked_files", "path": f"Acme/{name}", "document_field_key": "reference_devis"})
        def documents(order):
            return list_record_documents(manager, service=target, record_ids=[order["id"]],
                                         field_key="reference_devis", can_read=lambda _: True)[order["id"]]

        first = attach("quote.pdf")
        assert first.status_code == 200, first.text
        first_id = first.json()["id"]
        order, = manager.list_custom_service_records(service_code=target_code)
        received, = manager.list_custom_service_records(service_code=source_code, record_id="q")
        assert received["values"]["reference_devis"] == "Référence texte conservée"
        assert order["values"]["date_demande_devis"] == "2026-11-01"
        assert order["values"]["date_reception_devis"] == received["values"]["date_reception_devis"]
        assert documents(order)[0]["id"] == first_id
        assert manager.get_provider_request(request_id=reminder["id"])["status"] == "cancelled"
        assert all(task["status"] == "cancelled" for task in manager.list_notification_tasks())
        assert attach("quote.pdf").json()["id"] == first_id
        assert len(manager.list_automation_execution_logs(service_code=source_code)) == 3
        inherited_url = f"/admin/custom-services/{target_code}/records/{order['id']}/document-links/{first_id}"
        assert client.delete(inherited_url).status_code == 404
        grants.remove("delete")
        assert client.delete(url + "/" + first_id, params={"delete_physical_file": True}).status_code == 403
        grants.add("delete")
        # Database failure after staging must restore both the original link and binary.
        def fail_journal(*args, **kwargs):
            raise RuntimeError("Injected journal failure")
        for owner, method in ((MariaDBFileManager, "save_automation_execution_log"), (conn, "commit")):
            with monkeypatch.context() as patch:
                patch.setattr(owner, method, fail_journal)
                response = client.delete(url + "/" + first_id, params={"delete_physical_file": True})
                assert response.status_code == 500
            assert original.read_bytes() == b"original PDF"
            assert manager.get_linked_file(file_id=first_id)
            assert not list(folder.glob(".itops-delete-*"))
        with monkeypatch.context() as patch:
            def deny_rename(*args):
                raise PermissionError("Read-only storage")
            patch.setattr(Path, "rename", deny_rename)
            assert client.delete(url + "/" + first_id, params={"delete_physical_file": True}).status_code == 403
        assert original.is_file() and manager.get_linked_file(file_id=first_id)
        assert client.delete(url + "/" + first_id).status_code == 200
        assert original.is_file() and documents(order) == []
        scheduler()
        assert manager.get_provider_request(request_id=reminder["id"])["status"] == "cancelled"
        assert attach("replacement.pdf").status_code == 200
        current_order, = manager.list_custom_service_records(service_code=target_code)
        assert current_order["id"] == order["id"] and current_order["values"] == order["values"]
        assert manager.list_custom_service_records(service_code=source_code, record_id="q")[0]["values"] == received["values"]
        document, = documents(order)
        assert document["filename"] == "replacement.pdf"
        assert client.delete(url + "/" + document["id"], params={"delete_physical_file": True}).status_code == 200
        assert not replacement.exists() and original.is_file()
        assert documents(order) == []
        scheduler()
        assert len(manager.list_record_mail_reminders()) == 1
        assert manager.list_record_mail_reminders()[0]["status"] == "cancelled"
        events = manager.list_automation_execution_logs(service_code=source_code)
        assert sum(event["event_type"] == "document_unlinked" for event in events) == 2
        assert events[0]["actions"][0]["actor"] == "tech"


def test_quote_workflow_atomic_creation_and_existing_order(monkeypatch):
    source_code, target_code = "demandes_de_devis", "commandes_informatiques"
    source = {"code": source_code, "label": "Demande", "fields": [], "tile_config": {"record_mail": {"enabled": True}}, "automation_rules": quote_rules(1)}
    target = {"code": target_code, "label": "Commande", "is_active": True, "fields": []}
    for service, keys in [(source, "objet categorie priorite mode_achat date_envoi date_reception_devis statut suite_demande"),
                          (target, "objet categorie priorite mode_achat date_demande_devis date_reception_devis statut")]:
        service["fields"] = [{"field_key": k, "label": k, "required": k == "categorie"} for k in keys.split()]
    relation = {"id": 1, "cardinality": "one_to_one", "source_service_code": source_code,
                "target_service_code": target_code, "is_active": True}
    with temporary_automation_store(monkeypatch, source, target, relation) as manager:
        allowed = {"read", "update", "create"}

        def authorize(code, permission):
            assert code == target_code
            if permission not in allowed:
                raise HTTPException(403)

        def event(kind, record_id="r"):
            with manager.record_automation_transaction(service_code=source_code, record_id=record_id) as store:
                record, = store.list_custom_service_records(service_code=source_code, record_id=record_id)
                return _execute_custom_service_automation_event(store, service=source, record=record, actor="test",
                    authorize=authorize, event={"type": kind, "field_key": "reference_devis" if kind == "document_linked" else "",
                                                "sent_at": "2026-11-01", "linked_at": "2026-11-04"})

        values = {"objet": "Test", "suite_demande": "Circuit d'achat", "statut": "Brouillon", "categorie": "Matériel", "mode_achat": "Hors marché"}
        manager.save_custom_service_record(service_code=source_code, record_id="r", values=values, children=[])
        source["treeview_config"] = json.dumps({"automation_rules": source["automation_rules"],
                                               "validation_rules": quote_validation_rules()})
        manager.save_custom_service_record(service_code=source_code, record_id="unsent",
            values={**values, "categorie": "Matériel"}, children=[])
        with pytest.raises(HTTPException) as unsent:
            event("document_linked", "unsent")
        assert unsent.value.status_code == 422
        assert not manager.list_custom_service_records(service_code=target_code)
        assert manager.list_custom_service_records(service_code=source_code, record_id="unsent")[0]["values"]["statut"] == "Brouillon"
        blocked = set()
        monkeypatch.setattr(manager, "subject_has_module_permission", lambda **kw: kw["permission"] in allowed and kw["module_code"] not in blocked)
        monkeypatch.setattr(manager, "get_notification_template", lambda code: {"code": code, "is_active": True,
            "module_code": source_code, "task_type": "record:preview", "subject_template": "Test", "body_template": "Bonjour"})
        deliveries = []
        monkeypatch.setattr(importlib.import_module("monitoring.api.app"), "send_alert_email", lambda *args, **kwargs: deliveries.append(args))
        app = FastAPI()
        _register_admin_routes(app, lambda: SimpleNamespace(logs=manager, settings_service=SimpleNamespace(
            get=lambda: SimpleNamespace(smtp_host="smtp.invalid"))), lambda: SimpleNamespace(subject="test"))
        client = TestClient(app)
        path = f"/admin/custom-services/{source_code}/records/r/mail"
        assert client.post(path + "/prepare", json={"template_code": "exemple", "revision": 0}).status_code == 200
        assert manager.list_custom_service_records(service_code=source_code, record_id="r")[0]["values"]["statut"] == "À valider"
        approval = {"revision": 1, "subject": "Test", "body": "Bonjour", "recipient": "test@example.org"}
        blocked.add(custom_service_module_code(target_code))
        assert client.post(path + "/approve", json=approval).status_code == 403
        assert deliveries == []
        blocked.clear()
        response = client.post(path + "/approve", json=approval)
        assert response.status_code == 200, response.text
        assert len(deliveries) == 1
        sent = manager.list_custom_service_records(service_code=source_code, record_id="r")[0]["values"]
        assert sent["statut"] == "En attente du devis" and sent["date_envoi"] == response.json()["sent_at"][:10]
        missing = {**sent, "categorie": ""}
        manager.save_custom_service_record(service_code=source_code, record_id="r", values=missing, children=[])
        with pytest.raises(HTTPException, match="categorie"):
            event("document_linked")
        assert not manager.list_custom_service_records(service_code=target_code)
        assert manager.list_custom_service_records(service_code=source_code, record_id="r")[0]["values"] == missing
        manager.save_custom_service_record(service_code=source_code, record_id="r", values={**sent, "categorie": "Matériel"}, children=[])
        allowed.remove("create")
        with pytest.raises(HTTPException) as denied:
            event("document_linked")
        assert denied.value.status_code == 403
        allowed.add("create")
        def fail_link(**kwargs):
            raise RuntimeError("Liaison interrompue")

        with monkeypatch.context() as patch:
            patch.setattr(manager, "save_custom_service_record_relation_link", fail_link)
            with pytest.raises(RuntimeError, match="Liaison interrompue"):
                event("document_linked")
        assert not manager.list_custom_service_records(service_code=target_code)
        event("document_linked")
        event("document_linked")
        order, = manager.list_custom_service_records(service_code=target_code)
        assert order["values"]["date_reception_devis"] == "2026-11-04"
        assert order["values"]["statut"] == "Devis reçu"
        assert order["values"]["date_demande_devis"] == sent["date_envoi"]
        waiting = {**order["values"], "statut": "Demande de devis", "objet": "Objet ajusté", "date_reception_devis": ""}
        manager.save_custom_service_record(service_code=target_code, record_id=order["id"], values=waiting, children=[])
        event("document_linked")
        existing, = manager.list_custom_service_records(service_code=target_code)
        assert existing["id"] == order["id"] and existing["values"]["objet"] == "Objet ajusté"
        assert existing["values"]["statut"] == "Devis reçu" and existing["values"]["date_reception_devis"] == "2026-11-04"
        later = {**order["values"], "statut": "Bon de commande émis"}
        manager.save_custom_service_record(service_code=target_code, record_id=order["id"], values=later, children=[])
        event("document_linked")
        assert manager.list_custom_service_records(service_code=target_code)[0]["values"] == later
        manager.save_custom_service_record(service_code=source_code, record_id="free",
            values={**values, "suite_demande": "Suivi uniquement", "date_envoi": sent["date_envoi"]}, children=[])
        assert event("document_linked", "free")["values"]["statut"] == "Devis reçu"
        assert len(manager.list_custom_service_records(service_code=target_code)) == 1


def test_commitment_creation_requires_reference_date_and_permissions_before_any_write(monkeypatch):
    source = {"code": "orders", "fields": [{"field_key": key} for key in ("objet", "reference", "date_debut")]}
    target = {"code": "engagements", "is_active": True, "fields": [
        {"field_key": "objet", "required": True},
        {"field_key": "reference", "required": True},
        {"field_key": "date_debut", "required": True, "field_kind": "date"},
    ]}
    relation = {"id": 39, "cardinality": "many_to_one", "source_service_code": source["code"],
                "target_service_code": target["code"], "is_active": True}
    source["automation_rules"] = [{"trigger": {"type": "document_linked", "field_key": "document"}, "actions": [{
        "type": "write_linked_record", "relation_id": "39", "create_if_missing": True,
        "mapping": {key: {"source": key, "existing": "empty"} for key in ("objet", "reference", "date_debut")},
    }]}]
    with temporary_automation_store(monkeypatch, source, target, relation) as manager:
        permissions = {"read", "create", "update"}
        def authorize(code, permission):
            if permission not in permissions:
                raise HTTPException(403, "Permission manquante.")
        def apply():
            with manager.record_automation_transaction(service_code="orders", record_id="o") as store:
                record, = store.list_custom_service_records(service_code="orders", record_id="o")
                return _execute_custom_service_automation_event(store, service=source, record=record, actor="tech",
                    authorize=authorize, event={"type": "document_linked", "field_key": "document"})
        for values in ({"objet": "Test"}, {"objet": "Test", "reference": "ENG-TEST"},
                       {"objet": "Test", "reference": "ENG-TEST", "date_debut": "invalid"}):
            manager.save_custom_service_record(service_code="orders", record_id="o", values=values, children=[])
            with pytest.raises(HTTPException) as failure:
                apply()
            assert failure.value.status_code == 422
            assert manager.list_custom_service_records(service_code="engagements") == []
            assert manager.list_custom_service_record_relation_links(service_code="orders", record_id="o", relation_id=39) == []
        values = {"objet": "Test", "reference": "ENG-TEST", "date_debut": "2027-01-15"}
        manager.save_custom_service_record(service_code="orders", record_id="o", values=values, children=[])
        permissions.remove("create")
        with pytest.raises(HTTPException) as forbidden:
            apply()
        assert forbidden.value.status_code == 403
        assert manager.list_custom_service_records(service_code="engagements") == []
        permissions.add("create")
        apply()
        apply()
        engagement, = manager.list_custom_service_records(service_code="engagements")
        assert engagement["values"] == values
        link, = manager.list_custom_service_record_relation_links(service_code="orders", record_id="o", relation_id=39)
        assert link["linked_record"]["id"] == engagement["id"]


def test_orders_update_only_their_linked_commitment(monkeypatch):
    source = {"code": "commandes_informatiques", "label": "Commandes", "fields": [{"field_key": "objet"}]}
    target = {"code": "engagements", "label": "Engagements", "is_active": True, "fields": [{"field_key": "objet"}]}
    relation = {"id": 39, "cardinality": "many_to_one", "source_service_code": source["code"],
                "target_service_code": target["code"], "is_active": True}
    mapping = {"objet": {"source": "objet", "existing": "empty"}}
    action = {"type": "write_linked_record", "relation_id": "39", "create_if_missing": False, "mapping": mapping}
    source["automation_rules"] = [{"trigger": {"type": "document_linked", "field_key": "devis"}, "actions": [action]}]
    with temporary_automation_store(monkeypatch, source, target, relation) as manager:
        def receive(record_id):
            with manager.record_automation_transaction(service_code=source["code"], record_id=record_id) as store:
                row, = store.list_custom_service_records(service_code=source["code"], record_id=record_id)
                _execute_custom_service_automation_event(store, service=source, record=row, actor="test",
                    authorize=lambda code, permission: None, event={"type": "document_linked", "field_key": "devis"})

        for key in ("A", "B", "C"):
            manager.save_custom_service_record(service_code=source["code"], record_id=key, values={"objet": key}, children=[])
        receive("A")
        assert not manager.list_custom_service_records(service_code=target["code"])
        action["create_if_missing"] = True
        receive("A")
        shared, = manager.list_custom_service_records(service_code=target["code"])
        manager.save_custom_service_record_relation_link(service_code=source["code"], record_id="B",
            relation_id=39, linked_record_id=shared["id"])
        receive("B")
        assert manager.list_custom_service_records(service_code=target["code"])[0]["values"]["objet"] == "A"
        mapping["objet"]["existing"] = "replace"
        receive("B")
        receive("C")
        receive("C")
        records = manager.list_custom_service_records(service_code=target["code"])
        assert len(records) == 2
        assert {r["values"]["objet"] for r in records} == {"B", "C"}
        assert next(r for r in records if r["id"] == shared["id"])["values"]["objet"] == "B"
        for multiple in ("one_to_many", "many_to_many"):
            relation["cardinality"] = multiple
            with pytest.raises(HTTPException, match="cible unique"):
                receive("A")


@contextmanager
def commitment_app(monkeypatch, tmp_path, *, explicit_linked_creation=False):
    source = {"code": "orders", "label": "Commandes", "is_active": True, "fields": [
        {"field_key": "objet", "required": True, "track_history": True},
        {"field_key": "statut", "field_kind": "list", "default_value": "Brouillon", "track_history": True,
         "options": "Brouillon,Devis reçu,Bon de commande émis,Réception partielle,Réception complète,Annulée"},
        {"field_key": "reference_bon_commande"}, {"field_key": "date_commande", "field_kind": "date"},
    ]}
    target = {"code": "engagements", "label": "Engagements", "is_active": True, "fields": [
        {"field_key": "objet", "required": True}, {"field_key": "reference", "required": True},
        {"field_key": "date_debut", "field_kind": "date", "required": True},
        {"field_key": "statut", "field_kind": "list", "options": "Brouillon,Actif", "default_value": "Brouillon"},
    ]}
    rules = [{"id": "date_bon", "trigger": {"type": "document_linked", "field_key": "reference_bon_commande"},
              "actions": [{"type": "set_field_from_event", "field_key": "date_commande", "only_if_empty": True}]}] + order_rules()
    if explicit_linked_creation:
        # Generic engine regression: an administrator can still configure a linked write.
        mapping = {key: {"source": value, "existing": "skip"} for key, value in (
            ("objet", "objet"), ("reference", "reference_bon_commande"), ("date_debut", "date_commande"))}
        mapping["statut"] = {"constant": "Brouillon", "existing": "skip"}
        for event in ("record_created", "record_updated"):
            rules.append({"id": f"explicit_{event}", "trigger": {"type": event},
                "conditions": [{"field_key": "statut", "operator": "equals", "value": "Bon de commande émis"}],
                "actions": [{"type": "write_linked_record", "relation_id": "39", "create_if_missing": True, "mapping": mapping}]})
    source["treeview_config"] = json.dumps({"automation_rules": rules, "validation_rules": order_validation_rules()})
    source["tile_config"] = {"documents": {"enabled": True, "entries": [{
        "field_key": "reference_bon_commande", "storage_root_id": "local:linked_files", "folder_field_key": "objet"}]}}
    relation = {"id": 39, "cardinality": "many_to_one", "is_active": True,
                "source_service_code": "orders", "target_service_code": "engagements"}
    target["tile_config"] = {"documents": {"enabled": True, "entries": [{"field_key": "bon_de_commande",
        "related_sources": [{"relation_id": "39", "field_key": "reference_bon_commande"}]}]}}
    with temporary_automation_store(monkeypatch, source, target, relation) as manager:
        del manager.save_automation_execution_log
        target_grants = {"read", "create", "update"}
        monkeypatch.setattr(manager, "subject_has_module_permission", lambda **kw:
            kw["module_code"] != custom_service_module_code("engagements") or kw["permission"] in target_grants)
        api = SimpleNamespace(logs=manager, device_config_files=SimpleNamespace(local_storage_root_dir=lambda: tmp_path))
        app = FastAPI()
        session = lambda: SimpleNamespace(subject="tech")
        _register_admin_routes(app, lambda: api, session)
        _register_config_routes(app, lambda: api, session, session)
        yield SimpleNamespace(store=manager, client=TestClient(app, raise_server_exceptions=False), grants=target_grants)


def test_explicit_linked_creation_on_manual_order_save_is_atomic_and_preserves_existing_target(monkeypatch, tmp_path):
    with commitment_app(monkeypatch, tmp_path, explicit_linked_creation=True) as env:
        manager, client = env.store, env.client
        manager.save_custom_service_record(service_code="orders", record_id="o", values={"objet": "Order", "statut": "Brouillon"}, children=[])
        values = {"objet": "Order updated", "statut": "Bon de commande émis", "reference_bon_commande": "BC-2027", "date_commande": "2027-01-15"}
        def update(data):
            current, = manager.list_custom_service_records(service_code="orders", record_id="o")
            return client.put("/admin/custom-services/orders/records/o", json={"values": data,
                "confirm_history_changes": True, "version_token": _custom_service_record_version_token(current)})
        assert update({**values, "reference_bon_commande": ""}).status_code == 422
        env.grants.remove("create")
        assert update(values).status_code == 403
        assert manager.list_custom_service_records(service_code="orders", record_id="o")[0]["values"]["statut"] == "Brouillon"
        assert manager.list_custom_service_records(service_code="engagements") == []
        env.grants.add("create")
        with monkeypatch.context() as patch:
            def fail(*args, **kwargs):
                raise RuntimeError("Injected journal failure")
            patch.setattr(MariaDBFileManager, "save_automation_execution_log", fail)
            assert update(values).status_code == 500
        assert manager.list_custom_service_records(service_code="engagements") == []
        assert manager.list_custom_service_records(service_code="orders", record_id="o")[0]["values"]["statut"] == "Brouillon"
        success = update(values)
        assert success.status_code == 200, success.text
        engagement, = manager.list_custom_service_records(service_code="engagements")
        assert engagement["values"] == {"objet": "Order updated", "reference": "BC-2027", "date_debut": "2027-01-15", "statut": "Brouillon"}
        assert update(values).status_code == 200
        assert update({**values, "reference_bon_commande": "OTHER"}).status_code == 200
        assert manager.list_custom_service_records(service_code="engagements")[0]["values"] == engagement["values"]
        assert len(manager.list_custom_service_records(service_code="engagements")) == 1
        # A new order can reuse a shared commitment, even without target creation rights.
        env.grants.remove("create")
        shared = client.post("/admin/custom-services/orders/records", json={"values": values,
            "relation_links": {"39": [engagement["id"]]}})
        assert shared.status_code == 200, shared.text
        assert len(manager.list_custom_service_records(service_code="engagements")) == 1
        standalone = client.post("/admin/custom-services/orders/records", json={"values": values})
        assert standalone.status_code == 403
        assert len(manager.list_custom_service_records(service_code="orders")) == 2
        env.grants.add("create")
        standalone = client.post("/admin/custom-services/orders/records", json={"values": values})
        assert standalone.status_code == 200, standalone.text
        assert len(manager.list_custom_service_records(service_code="engagements")) == 2


def test_purchase_order_document_never_creates_commitment_and_preserves_advanced_status(monkeypatch, tmp_path):
    with commitment_app(monkeypatch, tmp_path) as env:
        env.grants.clear()
        folder = tmp_path / "Order"
        folder.mkdir()
        (folder / "bc.pdf").write_bytes(b"purchase order")
        (folder / "replacement.pdf").write_bytes(b"replacement purchase order")
        env.store.save_custom_service_record(service_code="orders", record_id="o", children=[], values={
            "objet": "Order", "statut": "Devis reçu", "reference_bon_commande": "BC-2027", "date_commande": "2027-01-15"})
        def attach(name):
            return env.client.post("/admin/custom-services/orders/records/o/document-links", json={
                "root_id": "local:linked_files", "path": f"Order/{name}", "document_field_key": "reference_bon_commande"})
        response = attach("bc.pdf")
        assert response.status_code == 200, response.text
        assert attach("bc.pdf").json()["id"] == response.json()["id"]
        order, = env.store.list_custom_service_records(service_code="orders")
        assert env.store.list_custom_service_records(service_code="engagements") == []
        assert order["values"]["statut"] == "Bon de commande émis"
        assert order["values"]["date_commande"] == "2027-01-15"
        env.store.save_custom_service_record(service_code="orders", record_id="o", children=[],
            values={**order["values"], "statut": "Réception complète"})
        assert attach("replacement.pdf").status_code == 200
        assert env.store.list_custom_service_records(service_code="orders")[0]["values"]["statut"] == "Réception complète"
        assert env.store.list_custom_service_records(service_code="engagements") == []


def test_standalone_order_does_not_require_commitment_rights(monkeypatch, tmp_path):
    with commitment_app(monkeypatch, tmp_path) as env:
        env.grants.clear()
        values = {"objet": "One-off purchase", "statut": "Bon de commande émis",
                  "reference_bon_commande": "BC-ONE", "date_commande": "2027-01-15"}
        created = env.client.post("/admin/custom-services/orders/records", json={"values": values})
        assert created.status_code == 200, created.text
        response = env.client.put(f"/admin/custom-services/orders/records/{created.json()['id']}",
            json={"values": {**values, "objet": "Updated purchase"}, "confirm_history_changes": True,
                  "version_token": created.json()["version_token"]})
        assert response.status_code == 200, response.text
        assert env.store.list_custom_service_records(service_code="engagements") == []


def test_recurring_orders_share_contract_and_expose_their_purchase_orders_without_copy(monkeypatch, tmp_path):
    with commitment_app(monkeypatch, tmp_path) as env:
        contract = env.store.save_custom_service_record(service_code="engagements", record_id="contract", children=[],
            values={"objet": "Maintenance 2027-2030", "reference": "CONTRACT", "date_debut": "2027-01-01", "statut": "Actif"})
        env.grants.discard("create")
        for number in (1, 2):
            values = {"objet": f"Order {number}", "statut": "Bon de commande émis",
                      "reference_bon_commande": f"BC-{number}", "date_commande": "2027-01-15"}
            created = env.client.post("/admin/custom-services/orders/records", json={"values": values,
                "relation_links": {"39": [contract["id"]]}})
            assert created.status_code == 200, created.text
            folder = tmp_path / values["objet"]
            folder.mkdir()
            (folder / "bc.pdf").write_bytes(f"BC {number}".encode())
            attached = env.client.post(f"/admin/custom-services/orders/records/{created.json()['id']}/document-links",
                json={"root_id": "local:linked_files", "path": f"{values['objet']}/bc.pdf", "document_field_key": "reference_bon_commande"})
            assert attached.status_code == 200, attached.text
        current, = env.store.list_custom_service_records(service_code="engagements")
        assert current["values"] == contract["values"]
        url = "/admin/custom-services/engagements/records/contract/document-links"
        result = env.client.get(url, params={"document_field_key": "bon_de_commande"})
        assert result.status_code == 200, result.text
        assert len(result.json()) == 2
        assert all(row["module_code"] == "orders" and row["document_source"]["readonly"] for row in result.json())
        assert result.json()[0]["owner_id"] != result.json()[1]["owner_id"]
        with env.store._connect() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM linked_files")
            assert cursor.fetchone()[0] == 2
        assert env.client.delete(url + "/" + result.json()[0]["id"]).status_code == 404
        permissions = env.store.subject_has_module_permission
        monkeypatch.setattr(env.store, "subject_has_module_permission", lambda **kw:
            False if kw["module_code"] == custom_service_module_code("orders") and kw["permission"] == "read" else permissions(**kw))
        assert env.client.get(url, params={"document_field_key": "bon_de_commande"}).json() == []


def test_workflow_migration_retires_only_managed_creation_and_preserves_custom_configuration():
    original = {"automation_rules": [
        {"id": "commande_engagement_record_created", "actions": [{"type": "write_linked_record"}]},
        {"id": "commande_engagement_record_updated"}, {"id": "commande_engagement_document_linked"},
        {"id": "commande_engagement_field_changed"}, {"id": "commande_engagement_custom", "enabled": False},
        {"id": "custom", "enabled": False}], "validation_rules": [{"id": "commande_engagement_donnees"}, {"id": "custom_validation"}]}
    target = {"automation_rules": [{"id": "renewal"}], "tile": {"documents": {"enabled": True,
              "entries": [{"field_key": "bon_de_commande", "storage_root_id": "legacy-root"}]}}}
    source_fields = [{"field_key": key} for key in ("reference_bon_commande", "date_commande", "statut")]
    source, commitment = workflow_configuration(original, target, fields=source_fields, relation_id=39)
    assert [rule["id"] for rule in source["automation_rules"]] == ["commande_engagement_custom", "custom", "commande_bon_emis"]
    assert [rule["id"] for rule in source["validation_rules"]] == ["custom_validation", "commande_bon_donnees"]
    assert commitment["automation_rules"] == target["automation_rules"]
    assert commitment["tile"]["documents"]["entries"][0]["storage_root_id"] == "legacy-root"
    assert "related_sources" not in target["tile"]["documents"]["entries"][0]
    assert workflow_configuration(source, commitment, fields=source_fields, relation_id=39) == (source, commitment)
