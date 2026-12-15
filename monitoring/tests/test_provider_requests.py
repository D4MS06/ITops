from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from monitoring.api.app import _execute_notification_task, _register_admin_routes
from monitoring.services.provider_requests import (
    ProviderRequestError, confirmed_mail_changes, mail_request_changes, mail_request_target,
    prepare_mail_provider_request, rejected_mail_changes, render_provider_template,
)
from monitoring.services.followup_requests import require_followup_transition, sync_followup_reminder
from monitoring.storage.mariadb_bootstrap import MariaDBBootstrapper


def test_provider_request_uses_selected_template_and_its_addresses():
    template = {"code": "alternate", "module_code": "emails", "task_type": "provider:create",
                "is_active": True, "recipient": "other@example.org", "sender_address": "sender@example.org",
                "subject_template": "Alternate {{address}}", "body_template": "Create {{address}}"}
    store = SimpleNamespace(list_custom_service_records=lambda **kwargs: [],
                            list_notification_templates=lambda **kwargs: [template],
                            get_notification_template=lambda **kwargs: template if kwargs["code"] == "alternate" else None)
    args = dict(store=store, settings=SimpleNamespace(provider_cc=""), action_code="create",
                target_value="new@example.org", template_code="alternate")
    result = prepare_mail_provider_request(**args)
    assert result["subject"] == "Alternate new@example.org"
    assert result["recipient"] == "other@example.org"
    assert result["sender_address"] == "sender@example.org"
    with pytest.raises(ProviderRequestError):
        prepare_mail_provider_request(**{**args, "template_code": "missing"})
    for key, value in (("is_active", False), ("module_code", "other"), ("task_type", "provider:delete")):
        previous = template[key]
        template[key] = value
        with pytest.raises(ProviderRequestError):
            prepare_mail_provider_request(**args)
        template[key] = previous


def test_mail_request_changes_keep_alias_pending_until_confirmation():
    record = {"values": {"address": "alice@example.org", "alias": "a@example.org", "status": "Actif"}}
    target = mail_request_target(action="add_alias", record=record, target_value="b@example.org")
    expected, confirmed = mail_request_changes(action="add_alias", record=record, target_value=target)
    assert expected == {"alias": "a@example.org"}
    assert confirmed == {"alias": "a@example.org, b@example.org"}
    assert record["values"]["alias"] == "a@example.org"


def test_mail_creation_preserves_selected_account_type():
    expected, confirmed = mail_request_changes(action="create", record=None, target_value="team@example.org", account_type="partage")
    assert expected == {}
    assert confirmed == {"address": "team@example.org", "type_compte": "partage", "status": "Actif"}


def test_followup_transitions_reject_confirmation_before_sending():
    require_followup_transition("pending", "sent")
    require_followup_transition("sent", "done")
    try:
        require_followup_transition("pending", "done")
    except ValueError:
        pass
    else:
        raise AssertionError("A pending request was confirmed before sending")


def test_shared_followup_reminder_links_to_request_in_any_module():
    scheduled, cancelled = [], []
    store = SimpleNamespace(
        upsert_notification_task=lambda **values: scheduled.append(values),
        cancel_notification_tasks_for_source=lambda **values: cancelled.append(values),
    )
    request = {"id": "request-7", "module_code": "assets", "record_id": "asset-1", "target_value": "Asset 1",
               "reminder_due_at": "2026-11-20 09:00:00", "status": "sent"}
    sync_followup_reminder(store, request)
    assert scheduled[0]["trigger_field_key"] == "followup_request"
    assert scheduled[0]["trigger_value"] == "request-7"
    sync_followup_reminder(store, {**request, "status": "done"})
    assert cancelled[0]["trigger_value"] == "request-7"


def test_closed_followup_reminder_is_cancelled_without_sending(monkeypatch):
    sent = []
    monkeypatch.setattr("monitoring.api.app.send_alert_email", lambda *_args, **_kwargs: sent.append(True))
    updated = []
    logs = SimpleNamespace(
        get_provider_request=lambda **_kwargs: {"status": "done"},
        set_notification_task_status=lambda **values: updated.append(values) or {"status": values["status"]},
    )
    task = {"id": "task-1", "status": "pending", "trigger_field_key": "followup_request", "trigger_value": "request-7"}
    result = _execute_notification_task(SimpleNamespace(logs=logs), task)
    assert result["status"] == "cancelled"
    assert sent == []


def test_mail_request_rejects_duplicate_alias_and_missing_record():
    record = {"values": {"address": "alice@example.org", "alias": "a@example.org"}}
    try:
        mail_request_target(action="add_alias", record=record, target_value="a@example.org")
    except ValueError as exc:
        assert "déjà présent" in str(exc)
    else:
        raise AssertionError("duplicate alias accepted")
    try:
        mail_request_target(action="delete", record=None, target_value="")
    except ValueError as exc:
        assert "existant" in str(exc)
    else:
        raise AssertionError("missing account accepted")


def test_provider_template_rejects_unknown_variable():
    try:
        render_provider_template({"subject_template": "{{unknown}}", "body_template": "Bonjour"}, {"address": "a@example.org"})
    except ValueError as exc:
        assert "unknown" in str(exc)
    else:
        raise AssertionError("unknown variable accepted")


def test_provider_details_are_appended_only_when_entered():
    template = {"subject_template": "Demande {{address}}", "body_template": "Bonjour {{requester}}."}
    variables = {"address": "alice@example.org", "requester": "Alice", "note": ""}
    assert render_provider_template(template, variables) == ("Demande alice@example.org", "Bonjour Alice.")
    variables["note"] = "  Ligne libre\nSans préfixe  "
    assert render_provider_template(template, variables) == (
        "Demande alice@example.org", "Bonjour Alice.\n\n  Ligne libre\nSans préfixe  "
    )


def test_legacy_provider_template_does_not_keep_consigne_label():
    template = {"subject_template": "Demande", "body_template": "Bonjour.\n\nConsignes : {{note}}\n\nMerci."}
    assert render_provider_template(template, {"note": ""}) == ("Demande", "Bonjour.\n\nMerci.")
    assert render_provider_template(template, {"note": "Texte libre"}) == (
        "Demande", "Bonjour.\n\nMerci.\n\nTexte libre"
    )


def test_internal_followup_date_never_appears_in_provider_message():
    template = {
        "subject_template": "Suppression {{address}}",
        "body_template": "Merci de supprimer {{address}}.\n\nDate souhaitée : {{reminder_date}}\n\nConfirmez l'opération.",
    }
    variables = {"address": "alice@example.org", "reminder_date": "", "note": ""}
    assert render_provider_template(template, variables)[1] == "Merci de supprimer alice@example.org.\n\nConfirmez l'opération."
    variables["reminder_date"] = "2026-11-20"
    assert render_provider_template(template, variables)[1] == "Merci de supprimer alice@example.org.\n\nConfirmez l'opération."


def test_starter_template_update_only_matches_unchanged_legacy_bodies():
    statements = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def executemany(self, query, rows):
            statements.append((query, rows))

    connection = SimpleNamespace(cursor=Cursor, commit=lambda: None)
    MariaDBBootstrapper.ensure_provider_mail_templates(connection)
    update_query, update_rows = statements[1]
    assert "WHERE code = %s AND body_template = %s" in update_query
    assert len(update_rows) == 5
    assert all("Consignes" not in new_body for new_body, _code, _old_body in update_rows)
    assert sum("Consignes : {{note}}" in old_body for _new_body, _code, old_body in update_rows) == 4
    assert any(code == "provider-mail-delete" and "Date souhaitée : {{reminder_date}}" in old_body
               for _new_body, code, old_body in update_rows)
    assert all("Date souhaitée" not in new_body for new_body, code, _old_body in update_rows if code == "provider-mail-delete")


def test_confirmation_preserves_new_aliases_only_after_explicit_conflict_acceptance():
    kwargs = dict(action="add_alias", target_value="new@example.org", expected={"alias": "old@example.org"},
                  confirmed={"alias": "old@example.org, new@example.org"},
                  current={"address": "main@example.org", "alias": "old@example.org, concurrent@example.org"})
    try:
        confirmed_mail_changes(**kwargs)
    except ValueError as exc:
        assert "a changé" in str(exc)
    else:
        raise AssertionError("concurrent edit silently overwritten")
    assert confirmed_mail_changes(**kwargs, accept_current=True) == {
        "alias": "old@example.org, concurrent@example.org, new@example.org"
    }


def test_rejected_deletion_restores_initial_status_only_when_unchanged():
    assert rejected_mail_changes(action="delete", current={"status": "A supprimer"},
                                 expected={"status": "A supprimer"}, original={"status": "Actif"}) == {"status": "Actif"}
    try:
        rejected_mail_changes(action="delete", current={"status": "Supprime"},
                              expected={"status": "A supprimer"}, original={"status": "Actif"})
    except ValueError as exc:
        assert "a changé" in str(exc)
    else:
        raise AssertionError("changed status overwritten")


class _Store:
    def __init__(self):
        self.record = {"id": "mail-1", "values": {"address": "alice@example.org", "alias": "", "status": "Actif"}}
        self.requests = {}
        self.template_recipient = "provider@example.org"
        self.template_action = "add_alias"
        self.tasks = []
        self.cancelled_tasks = []

    def get_custom_service(self, *, code):
        return {"code": "emails", "is_active": True, "fields": []} if code == "emails" else None

    def subject_has_module_permission(self, *, subject, module_code, permission):
        return subject == "editor" and module_code == "service_emails" and permission in {"read", "create", "update"}

    def list_custom_service_records(self, *, service_code):
        return [self.record] if service_code == "emails" else []

    def list_notification_templates(self, *, limit=1000, module_code=None):
        subject = "Alias {{alias}}" if self.template_action == "add_alias" else "Suppression {{address}}"
        body = "Créer {{alias}} pour {{address}}." if self.template_action == "add_alias" else "Merci de supprimer {{address}}.\n\nDate souhaitée : {{reminder_date}}\n\nConfirmez l'opération."
        return [{"code": "request-mail", "module_code": "emails", "task_type": f"provider:{self.template_action}", "is_active": True,
                 "is_default": True, "recipient": self.template_recipient, "subject_template": subject,
                 "body_template": body}]

    def get_notification_template(self, *, code):
        return next((row for row in self.list_notification_templates() if row["code"] == code), None)

    def upsert_notification_task(self, **values):
        self.tasks.append(values)

    def cancel_notification_tasks_for_source(self, **values):
        self.cancelled_tasks.append(values)

    def create_provider_request(self, **values):
        row = {"id": f"request-{len(self.requests) + 1}", **values, "status": "pending", "resolved_by": "", "resolution_note": ""}
        self.requests[row["id"]] = row
        return row

    def mark_provider_request_sent(self, *, request_id, sent_by=""):
        self.requests[request_id]["status"] = "sent"
        if self.requests[request_id]["action_code"] == "delete":
            self.record["values"]["status"] = "A supprimer"
        return self.requests[request_id]

    def get_provider_request(self, *, request_id):
        return self.requests.get(request_id)

    def resolve_provider_request(self, *, request_id, resolution, resolved_by, note, accept_current=False):
        row = self.requests[request_id]
        row.update(status=resolution, resolved_by=resolved_by, resolution_note=note)
        if resolution == "done":
            if row["action_code"] == "add_alias":
                self.record["values"]["alias"] = row["confirmed_values"]["alias"]
            if row["action_code"] == "delete":
                self.record["values"]["status"] = "Supprime"
        return row

    def list_provider_requests(self, *, module_code, record_id="", limit=1000):
        return [row for row in self.requests.values() if (not module_code or row["module_code"] == module_code) and (not record_id or row["record_id"] == record_id)]


@pytest.mark.parametrize("status", ["pending", "sent", "partial", "cancelled", "rejected"])
def test_planned_deletion_checks_open_followups(status):
    store = _Store()
    store.template_action = "delete"
    store.record["values"]["status"] = "A supprimer"
    store.requests["previous"] = {
        "module_code": "emails", "record_id": "mail-1", "action_code": "delete",
        "target_value": "alice@example.org", "status": status,
    }
    args = dict(store=store, settings=SimpleNamespace(provider_cc=""), action_code="delete", record_id="mail-1")
    if status in {"cancelled", "rejected"}:
        assert prepare_mail_provider_request(**args)["expected_values"] == {
            "status": "A supprimer", "address": "alice@example.org",
        }
    else:
        with pytest.raises(ProviderRequestError, match="demande identique"):
            prepare_mail_provider_request(**args)


@pytest.mark.parametrize("action", ["delete", "create", "reset_password"])
def test_group_sends_one_message_for_all_selected_accounts(monkeypatch, action):
    sent = []
    monkeypatch.setattr("monitoring.api.app.send_alert_email", lambda subject, body, **kw: sent.append((subject, body)))
    store = _Store()
    store.template_action = action
    store.record["values"]["type_compte"] = "partage"
    records = [store.record, {"id": "mail-2", "values": {
        "address": "bob@example.org", "status": "Actif", "type_compte": "technique",
    }}]
    store.list_custom_service_records = lambda **kwargs: records
    store.record_automation_transaction = lambda **kwargs: nullcontext(store)
    template = store.list_notification_templates()[0]
    template.update(subject_template="Demande {{address}}", body_template="Bonjour,\n{{address}}\nMerci.")
    store.get_notification_template = lambda **kwargs: template
    app = FastAPI()
    settings = SimpleNamespace(smtp_host="smtp.example.org", provider_cc="")
    api = SimpleNamespace(logs=store, settings_service=SimpleNamespace(get=lambda: settings))
    _register_admin_routes(app, lambda: api, lambda: SimpleNamespace(subject="editor"))
    client = TestClient(app)
    targets = [{"record_id": row["id"], "target_value": row["values"]["address"]} for row in records]
    payload = {"action_code": action, "targets": targets, "template_code": "request-mail", "note": "Détails communs"}
    for invalid in ([targets[0], targets[0]], [targets[0], {**targets[1], "record_id": "missing"}]):
        assert client.post("/provider-requests", json={**payload, "targets": invalid}).status_code in (404, 422)
    if action == "create":
        records[0]["values"]["alias"] = "other@example.org; BOB@example.org"
        assert client.post("/provider-requests/preview", json=payload).status_code == 409
        records[0]["values"]["alias"] = ""
    if action == "delete":
        records[1]["values"]["status"] = "Supprime"
        blocked = client.post("/provider-requests", json=payload)
        assert blocked.status_code == 409
        assert "déjà supprimé" in blocked.json()["detail"]
        records[1]["values"]["status"] = "A supprimer"
    preview = client.post("/provider-requests/preview", json=payload)
    assert preview.status_code == 200
    assert not sent and not store.requests
    message = preview.json()
    assert message["body"].count("Détails communs") == 1
    for target in targets:
        assert message["body"].count(target["target_value"]) == 1
    if action == "create":
        assert "alice@example.org (partage)" in message["body"]
        assert "bob@example.org (technique)" in message["body"]
    response = client.post("/provider-requests", json=payload)
    assert response.status_code == 201
    assert sent == [(message["subject"], message["body"])]
    assert len(set(response.json()["followup_ids"])) == 2
    assert {row["record_id"] for row in store.requests.values() if row["status"] == "sent"} == {"mail-1", "mail-2"}
    assert client.post("/provider-requests", json=payload).status_code == 409
    assert len(sent) == 1


@pytest.mark.parametrize("action", ["create", "delete", "reset_password"])
def test_group_template_catalog_and_preview(action):
    from monitoring.services.provider_requests import list_provider_templates

    store = _Store()
    store.template_action = action
    single = store.list_notification_templates()[0]
    group = {**single, "code": "group", "task_type": f"provider:{action}:group",
             "subject_template": "Groupe {{address}}", "body_template": "Notre formulation\n{{address_list}}"}
    store.list_notification_templates = lambda **kw: [single, group]
    records = [{"id": name, "values": {"address": f"{name}@example.org", "status": "Actif", "type_compte": "partage"}}
               for name in ("alice", "bob")]
    store.list_custom_service_records = lambda **kw: records
    targets = [{"record_id": row["id"], "target_value": row["values"]["address"]} for row in records]
    assert list_provider_templates(store, existing_record=action != "create") == [single]
    assert list_provider_templates(store, existing_record=action != "create", grouped=True) == [group]
    args = dict(store=store, settings=SimpleNamespace(provider_cc=""), action_code=action)
    for code in ("", "group"):
        preview = prepare_mail_provider_request(**args, targets=targets, template_code=code)
        assert preview["subject"] == "Groupe (2 comptes)"
        assert preview["body"].startswith("Notre formulation")
        assert all(preview["body"].count(t["target_value"]) == 1 for t in targets)
    with pytest.raises(ProviderRequestError):
        prepare_mail_provider_request(**args, targets=targets[:1], template_code="group")
    with pytest.raises(ProviderRequestError, match="indisponible"):
        prepare_mail_provider_request(**args, targets=targets, template_code=single["code"])
    group["body_template"] = "Sans liste"
    with pytest.raises(ProviderRequestError, match="address_list"):
        prepare_mail_provider_request(**args, targets=targets)
    group["is_active"] = False
    assert list_provider_templates(store, existing_record=action != "create", grouped=True) == [single]
    fallback = prepare_mail_provider_request(**args, targets=targets, template_code=single["code"])
    assert all(t["target_value"] in fallback["body"] for t in targets)


def test_combined_group_catalog_checks_permissions_and_skips_aliases():
    store = _Store()
    rows = [{"code": task, "module_code": "emails", "task_type": f"provider:{task}", "is_active": True}
            for task in ("create", "create:group", "delete:group", "reset_password", "add_alias")]
    store.list_notification_templates = lambda **kw: rows
    app = FastAPI()
    _register_admin_routes(app, lambda: SimpleNamespace(logs=store), lambda: SimpleNamespace(subject="editor"))
    client = TestClient(app)
    url = "/provider-requests/templates?grouped=true&existing_record=true&include_creation=true"
    response = client.get(url)
    assert response.status_code == 200
    assert {row["code"] for row in response.json()} == {"create:group", "delete:group", "reset_password"}
    for permission in ("create", "update"):
        store.subject_has_module_permission = lambda **kw: kw["permission"] != permission
        assert client.get(url).status_code == 403


def test_manual_account_must_identify_exactly_one_primary_address():
    store = _Store()
    store.template_action = "delete"
    store.record["values"]["alias"] = "alias@example.org"
    args = dict(store=store, settings=SimpleNamespace(provider_cc=""), action_code="delete")
    for address in ("alias@example.org", "unknown@example.org", "invalid"):
        with pytest.raises(ProviderRequestError):
            prepare_mail_provider_request(**args, account_address=address)
    with pytest.raises(ProviderRequestError, match="fiche a changé"):
        prepare_mail_provider_request(**args, account_address="alice@example.org", record_id="stale")
    store.list_custom_service_records = lambda **kwargs: [store.record, {**store.record, "id": "other"}]
    with pytest.raises(ProviderRequestError, match="Plusieurs fiches"):
        prepare_mail_provider_request(**args, account_address="alice@example.org")


@pytest.mark.parametrize("action", ["reset_password", "add_alias", "delete"])
def test_deleted_account_blocks_manual_changes(action):
    store = _Store()
    store.record["values"]["status"] = "Supprime"
    with pytest.raises(ProviderRequestError, match="déjà supprimé"):
        prepare_mail_provider_request(store=store, settings=SimpleNamespace(), action_code=action,
                                      account_address="alice@example.org",
                                      target_value="new@example.org" if action == "add_alias" else "")


@pytest.mark.parametrize("account_status", ["Création en attente", "Création refusée"])
@pytest.mark.parametrize("action", ["delete", "reset_password", "add_alias"])
def test_unconfirmed_creation_blocks_other_operations(account_status, action):
    store = _Store()
    store.record["values"]["status"] = account_status
    with pytest.raises(ProviderRequestError, match="pas confirmée"):
        prepare_mail_provider_request(store=store, settings=SimpleNamespace(), action_code=action,
                                      record_id="mail-1", target_value="new@example.org" if action == "add_alias" else "")


def test_open_creation_blocks_an_alias_with_the_same_address():
    store = _Store()
    store.requests["creation"] = dict(module_code="emails", record_id="", action_code="create",
                                      target_value="team@example.org", status="sent")
    with pytest.raises(ProviderRequestError, match="incompatible"):
        prepare_mail_provider_request(store=store, settings=SimpleNamespace(), action_code="add_alias",
                                      account_address="alice@example.org", target_value="team@example.org")


def test_address_change_cannot_be_overridden_on_deletion():
    with pytest.raises(ValueError, match="Adresse modifiée"):
        confirmed_mail_changes(action="delete", target_value="alice@example.org",
                               current={"address": "bob@example.org"}, expected={"address": "alice@example.org"},
                               confirmed={"status": "Supprime"}, accept_current=True)


def test_selected_creation_preserves_record_and_checks_permissions():
    store = _Store()
    store.template_action = "create"
    store.record["values"].update(status="Supprime", type_compte="partage", alias="team@example.org")
    app = FastAPI()
    api = SimpleNamespace(logs=store, settings_service=SimpleNamespace(get=lambda: SimpleNamespace(provider_cc="")))
    _register_admin_routes(app, lambda: api, lambda: SimpleNamespace(subject="editor"))
    client = TestClient(app)
    payload = {"action_code": "create", "record_id": "mail-1", "target_value": "alice@example.org"}
    response = client.post("/provider-requests/preview", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["record_id"] == "mail-1"
    assert data["expected_values"]["type_compte"] == "partage"
    assert data["confirmed_values"] == {"status": "Actif"}
    assert store.record["values"]["status"] == "Supprime"
    assert client.post("/provider-requests/preview", json={**payload, "record_id": "missing"}).status_code == 404
    for permission in ("create", "update"):
        store.subject_has_module_permission = lambda **kwargs: kwargs["permission"] != permission
        assert client.post("/provider-requests/preview", json=payload).status_code == 403


@pytest.mark.parametrize("action", ["create", "reset_password", "delete"])
def test_selected_address_must_still_match(action):
    with pytest.raises(ValueError, match="changé"):
        mail_request_target(action=action, record=_Store().record, target_value="changed@example.org")


def test_verified_creation_requires_create_permission():
    store = _Store()
    store.requests["pending"] = {"module_code": "emails", "action_code": "create", "status": "pending", "record_id": ""}
    store.subject_has_module_permission = lambda **kw: kw["permission"] == "update"
    app = FastAPI()
    _register_admin_routes(app, lambda: SimpleNamespace(logs=store), lambda: SimpleNamespace(subject="editor"))
    response = TestClient(app).post("/provider-requests/pending/mark-sent")
    assert response.status_code == 403
    assert store.requests["pending"]["status"] == "pending"


def test_preview_send_and_validation_are_separate(monkeypatch):
    sent = []
    monkeypatch.setattr("monitoring.api.app.send_alert_email", lambda subject, body, **kwargs: sent.append((subject, body, kwargs["recipients"])))
    store = _Store()
    actor = {"subject": "editor"}
    default_recipient = {"value": "default@example.org"}
    app = FastAPI()
    _register_admin_routes(app, lambda: SimpleNamespace(logs=store, settings_service=SimpleNamespace(get=lambda: SimpleNamespace(smtp_host="smtp.example.org", provider_recipient=default_recipient["value"]))), lambda: SimpleNamespace(subject=actor["subject"]))
    client = TestClient(app)
    payload = {"action_code": "add_alias", "record_id": "mail-1", "target_value": "alias@example.org", "note": "Merci"}

    catalog = client.get("/provider-requests/templates", params={"record_id": "mail-1"})
    assert catalog.status_code == 200
    assert [row["code"] for row in catalog.json()] == ["request-mail"]
    assert client.get("/provider-requests/templates").json() == []
    actor["subject"] = "reader"
    assert client.get("/provider-requests/templates", params={"record_id": "mail-1"}).status_code == 403
    actor["subject"] = "editor"
    selected = client.post("/provider-requests/preview", json={**payload, "template_code": "request-mail"})
    assert selected.status_code == 200
    assert selected.json()["recipient"] == "provider@example.org"
    assert client.post("/provider-requests/preview", json={**payload, "template_code": "missing"}).status_code == 409

    preview = client.post("/provider-requests/preview", json=payload)
    assert preview.status_code == 200
    assert preview.json()["recipient"] == "provider@example.org"
    assert store.record["values"]["alias"] == ""

    preview_without_details = client.post("/provider-requests/preview", json={**payload, "note": ""})
    assert preview_without_details.status_code == 200
    assert preview_without_details.json()["body"] == "Créer alias@example.org pour alice@example.org."

    store.template_recipient = ""
    preview_with_default = client.post("/provider-requests/preview", json=payload)
    assert preview_with_default.status_code == 200
    assert preview_with_default.json()["recipient"] == "default@example.org"
    default_recipient["value"] = ""
    assert client.post("/provider-requests/preview", json=payload).status_code == 409
    default_recipient["value"] = "default@example.org"
    store.template_recipient = "provider@example.org"

    created = client.post("/provider-requests", json=payload)
    assert created.status_code == 201
    assert created.json()["status"] == "sent"
    assert client.post("/provider-requests/preview", json=payload).status_code == 409
    assert sent == [("Alias alias@example.org", "Créer alias@example.org pour alice@example.org.\n\nMerci", ["provider@example.org"])]
    assert store.record["values"]["alias"] == ""

    resolved = client.put("/provider-requests/request-1/resolve", json={"resolution": "done"})
    assert resolved.status_code == 200
    assert store.record["values"]["alias"] == "alias@example.org"

    assert len(client.get("/followups").json()) == 1
    assert client.get("/followups/request-1").status_code == 200

    actor["subject"] = "reader"
    forbidden = client.post("/provider-requests/preview", json=payload)
    assert forbidden.status_code == 403
    assert client.get("/followups").json() == []
    assert client.get("/followups/request-1").status_code == 403


def test_deletion_request_without_date_sends_without_scheduling_reminder(monkeypatch):
    monkeypatch.setattr("monitoring.api.app.send_alert_email", lambda *_args, **_kwargs: None)
    store = _Store()
    store.template_action = "delete"
    app = FastAPI()
    _register_admin_routes(
        app,
        lambda: SimpleNamespace(logs=store, settings_service=SimpleNamespace(get=lambda: SimpleNamespace(smtp_host="smtp.example.org"))),
        lambda: SimpleNamespace(subject="editor"),
    )
    client = TestClient(app)
    payload = {"action_code": "delete", "record_id": "mail-1"}

    preview = client.post("/provider-requests/preview", json=payload)
    assert preview.status_code == 200
    assert preview.json()["reminder_due_at"] == ""
    assert "Date souhaitée" not in preview.json()["body"]
    created = client.post("/provider-requests", json=payload)
    assert created.status_code == 201
    assert store.tasks == []
    assert store.record["values"]["status"] == "A supprimer"


def test_deletion_request_with_date_keeps_scheduled_reminder(monkeypatch):
    monkeypatch.setattr("monitoring.api.app.send_alert_email", lambda *_args, **_kwargs: None)
    store = _Store()
    store.template_action = "delete"
    app = FastAPI()
    _register_admin_routes(
        app,
        lambda: SimpleNamespace(logs=store, settings_service=SimpleNamespace(get=lambda: SimpleNamespace(smtp_host="smtp.example.org"))),
        lambda: SimpleNamespace(subject="editor"),
    )
    client = TestClient(app)

    created = client.post("/provider-requests", json={"action_code": "delete", "record_id": "mail-1", "reminder_due_at": "2026-11-20"})
    assert created.status_code == 201
    assert store.tasks[0]["due_at"] == "2026-11-20 09:00:00"
    assert "Vérifier" in store.tasks[0]["title"]
    assert "2026-11-20" not in created.json()["body"]
    assert store.tasks[0]["trigger_field_key"] == "followup_request"
    assert store.tasks[0]["trigger_value"] == created.json()["id"]
    assert store.record["values"]["status"] == "A supprimer"

    resolved = client.put(f"/provider-requests/{created.json()['id']}/resolve", json={"resolution": "done"})
    assert resolved.status_code == 200
    assert store.record["values"]["status"] == "Supprime"
    assert any(item["trigger_field_key"] == "followup_request" and item["trigger_value"] == created.json()["id"]
               for item in store.cancelled_tasks)


def test_provider_name_requires_one_matching_supplier():
    from types import SimpleNamespace
    from monitoring.services.provider_requests import provider_display_name

    rows = [{"values": {"email": " Support@example.org ", "raison_sociale": "Entreprise A"}}]
    store = SimpleNamespace(list_custom_service_records=lambda service_code: rows)
    assert provider_display_name(store, "support@example.org") == "Entreprise A"
    assert provider_display_name(store, "other@example.org") == ""
    rows.append({"values": {"email": "support@example.org", "raison_sociale": "Entreprise B"}})
    assert provider_display_name(store, "support@example.org") == ""


def test_mail_completion_requires_matching_transition_and_snapshot():
    from monitoring.services.provider_requests import matches_mail_completion

    before = {"address": "a@example.org", "status": "A supprimer"}
    after = {**before, "status": "Supprime"}
    request = {"action_code": "delete", "expected_values": before, "target_value": before["address"],
               "confirmed_values": {"status": "Supprime"}}
    assert matches_mail_completion(request, before, after)
    assert not matches_mail_completion(request, before, {**after, "status": "Actif"})
    assert not matches_mail_completion(request, after, after)
    assert not matches_mail_completion({**request, "action_code": "reset_password"}, before, after)
    assert not matches_mail_completion({**request, "action_code": "add_alias"}, before, after)
