from datetime import date, timedelta
import importlib
import json
import os
from types import SimpleNamespace

import pytest

from monitoring.api.app import _execute_custom_service_automation_event, _execute_notification_task, _run_custom_service_automation_processor
from monitoring.services.custom_service_documents import list_record_documents
from monitoring.tests.test_linked_record_automation import temporary_automation_store
from scripts.configure_devis_automations import FOLLOWUP, HARDWARE, LEGACY_HARDWARE, RENEWAL, quote_rules
from scripts.configure_devis_destinations import destination_configuration, renewal_reminder_rules


database = pytest.mark.skipif(os.getenv("ITOPS_TEST_MARIADB") != "1", reason="requires temporary MariaDB tables")


def test_three_destinations_configuration_is_idempotent_and_preserves_custom_rules():
    fields = [{"field_key": key, "label": key, "required": True, "default_value": ""} for key in
              "suite_demande categorie mode_achat objet priorite statut date_envoi date_reception_devis reference_devis".split()]
    fields[0]["default_value"] = LEGACY_HARDWARE
    service = {"fields": fields, "treeview_config": json.dumps({"automation_rules": [{"id": "custom", "enabled": False}]})}
    target = {"fields": [{"field_key": key} for key in ("statut", "date_echeance")], "treeview_config": json.dumps({
        "automation_rules": [{"id": "custom_contract", "enabled": False}],
        "tile": {"documents": {"entries": [{"field_key": "devis", "storage_root_id": "legacy"}]}}})}
    updated_fields, config, target_config = destination_configuration(service, target, order_relation_id=53, commitment_relation_id=54)
    assert updated_fields[0]["options"].split(",") == [FOLLOWUP, HARDWARE, RENEWAL]
    assert updated_fields[0]["default_value"] == HARDWARE
    assert not updated_fields[1]["required"] and fields[1]["required"]
    assert config["automation_rules"][0]["id"] == "custom"
    assert target_config["automation_rules"][0]["id"] == "custom_contract"
    assert target_config["tile"]["documents"]["entries"][0]["storage_root_id"] == "legacy"
    assert destination_configuration({**service, "fields": updated_fields, "treeview_config": json.dumps(config)},
        {**target, "treeview_config": json.dumps(target_config)}, order_relation_id=53, commitment_relation_id=54) == (updated_fields, config, target_config)


def quote_definitions():
    source = {"code": "quotes", "is_active": True, "fields": [{"field_key": key} for key in
              "suite_demande categorie mode_achat objet priorite statut date_envoi date_reception_devis".split()],
              "automation_rules": quote_rules(53)}
    target = {"code": "orders", "is_active": True, "fields": [{"field_key": key, "required": True} for key in
              "objet categorie mode_achat".split()] + [{"field_key": key} for key in
              "priorite statut date_demande_devis date_reception_devis".split()]}
    relation = {"id": 53, "is_active": True, "source_service_code": "quotes", "target_service_code": "orders", "cardinality": "one_to_one"}
    return source, target, relation


@database
@pytest.mark.parametrize("destination,category,expected", [
    (FOLLOWUP, "", 0), (RENEWAL, "Logiciel ou service", 0), (HARDWARE, "Matériel", 1),
    (LEGACY_HARDWARE, "Matériel", 1), (HARDWARE, "Logiciel ou service", 0),
])
def test_receipt_only_creates_orders_for_hardware(monkeypatch, destination, category, expected):
    source, target, relation = quote_definitions()
    with temporary_automation_store(monkeypatch, source, target, relation) as store:
        store.save_custom_service_record(service_code="quotes", record_id="q", children=[], values={
            "objet": "Test", "suite_demande": destination, "categorie": category, "mode_achat": "Hors marché",
            "statut": "En attente du devis", "date_envoi": "2026-11-01"})
        def authorize(code, permission):
            assert expected == 1 and code == "orders"
        for repeat in range(2):
            with store.document_link_transaction(service_code="quotes", record_id="q") as transaction:
                record, = transaction.list_custom_service_records(service_code="quotes", record_id="q")
                _execute_custom_service_automation_event(transaction, service=source, record=record, actor="tech", authorize=authorize,
                    event={"type": "document_linked", "field_key": "reference_devis", "linked_at": "2026-11-30", "source": "manual"})
        assert len(store.list_custom_service_records(service_code="orders")) == expected
        current, = store.list_custom_service_records(service_code="quotes")
        assert current["values"]["statut"] == "Devis reçu"


@database
@pytest.mark.parametrize("destination", [FOLLOWUP, RENEWAL])
def test_non_hardware_mail_does_not_change_an_existing_related_order(monkeypatch, destination):
    source, target, relation = quote_definitions()
    with temporary_automation_store(monkeypatch, source, target, relation) as store:
        store.save_custom_service_record(service_code="quotes", record_id="q", children=[], values={"objet": "Test", "suite_demande": destination, "statut": "Brouillon"})
        order = store.save_custom_service_record(service_code="orders", record_id="o", children=[], values={"statut": "Brouillon"})
        store.save_custom_service_record_relation_link(service_code="quotes", record_id="q", relation_id=53, linked_record_id="o")
        with store.record_automation_transaction(service_code="quotes", record_id="q") as transaction:
            record, = transaction.list_custom_service_records(service_code="quotes")
            _execute_custom_service_automation_event(transaction, service=source, record=record,
                event={"type": "mail_sent", "sent_at": "2026-11-30", "source": "manual"})
        assert store.list_custom_service_records(service_code="orders")[0]["values"] == order["values"]


@database
def test_same_contract_keeps_multiple_renewal_quotes_without_changing_its_deadline(monkeypatch):
    source, _, _ = quote_definitions()
    source["tile_config"] = {"documents": {"enabled": True, "entries": [{"field_key": "reference_devis"}]}}
    target = {"code": "contracts", "is_active": True, "fields": [{"field_key": "date_echeance"}],
              "tile_config": {"documents": {"enabled": True, "entries": [{"field_key": "devis", "related_sources": [{"relation_id": "54", "field_key": "reference_devis"}]}]}}}
    relation = {"id": 54, "is_active": True, "source_service_code": "quotes", "target_service_code": "contracts", "cardinality": "many_to_one"}
    with temporary_automation_store(monkeypatch, source, target, relation) as store:
        original = store.save_custom_service_record(service_code="contracts", record_id="c", children=[], values={"date_echeance": "2027-01-01"})
        for record_id in ("q1", "q2"):
            store.save_custom_service_record(service_code="quotes", record_id=record_id, children=[], values={"suite_demande": RENEWAL, "statut": "En attente du devis", "date_envoi": "2026-11-01"})
            store.save_custom_service_record_relation_link(service_code="quotes", record_id=record_id, relation_id=54, linked_record_id="c")
            with store.document_link_transaction(service_code="quotes", record_id=record_id) as transaction:
                transaction.upsert_linked_file(file_id=record_id, owner_kind="custom_service_record", owner_id=record_id,
                    module_code="quotes", category="document_reference_devis", filename=f"{record_id}.pdf", stored_path=f"test/{record_id}.pdf")
                record, = transaction.list_custom_service_records(service_code="quotes", record_id=record_id)
                _execute_custom_service_automation_event(transaction, service=source, record=record,
                    event={"type": "document_linked", "field_key": "reference_devis", "linked_at": "2026-11-30", "source": "manual"})
        assert store.list_custom_service_records(service_code="contracts")[0]["values"] == original["values"]
        documents = list_record_documents(store, service=target, record_ids=["c"], field_key="devis", can_read=lambda _: True)
        assert len(documents["c"]) == 2 and all(row["document_source"]["readonly"] for row in documents["c"])


@database
def test_renewal_reminders_repeat_per_deadline_and_cancel_obsolete_notifications(monkeypatch):
    today = date.today()
    source = {"code": "contracts", "is_active": True, "fields": [{"field_key": "statut"}, {"field_key": "date_echeance", "track_history": True}],
              "treeview_config": json.dumps({"automation_rules": renewal_reminder_rules()})}
    target = {"code": "unused", "fields": []}
    with temporary_automation_store(monkeypatch, source, target, {}) as store:
        monkeypatch.setattr(store, "list_custom_services", lambda: [source])
        monkeypatch.setattr(store, "list_module_followup_subjects", lambda **_: ["tech"])
        monkeypatch.setattr(store, "list_directory_notification_contacts", lambda: [{"identifiers": ["tech"], "email": "tech@example.org"}])
        services = SimpleNamespace(logs=store, settings_service=SimpleNamespace(get=lambda: SimpleNamespace()))
        deliveries = []
        monkeypatch.setattr(importlib.import_module("monitoring.api.app"), "send_alert_email", lambda *args, **kwargs: deliveries.append(kwargs))
        def save(deadline, state="Actif"):
            return store.save_custom_service_record(service_code="contracts", record_id="c", children=[], values={"statut": state, "date_echeance": deadline.isoformat()})
        first_deadline = today + timedelta(days=30)
        save(first_deadline)
        _run_custom_service_automation_processor(services)
        stale, = store.list_notification_tasks()
        assert store.list_custom_service_records(service_code="contracts")[0]["values"]["statut"] == "À renouveler"
        _run_custom_service_automation_processor(services)
        assert len(store.list_notification_tasks()) == 1
        save(first_deadline + timedelta(days=365))
        assert _execute_notification_task(services, stale)["status"] == "cancelled"
        class NextYear(date):
            @classmethod
            def today(cls):
                return today + timedelta(days=365)
        monkeypatch.setattr(importlib.import_module("monitoring.services.automation_engine"), "date", NextYear)
        _run_custom_service_automation_processor(services)
        current = next(task for task in store.list_notification_tasks() if task["status"] == "pending")
        assert current["id"] != stale["id"]
        assert _execute_notification_task(services, current)["status"] == "sent"
        assert deliveries[0]["recipients"] == ["tech@example.org"]
        for state in ("Terminé", "Annulé"):
            save(today - timedelta(days=10), state)
            _run_custom_service_automation_processor(services)
            assert store.list_custom_service_records(service_code="contracts")[0]["values"]["statut"] == state
        assert len(store.list_notification_tasks()) == 2 and len(deliveries) == 1
