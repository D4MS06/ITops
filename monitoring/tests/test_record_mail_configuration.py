import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from monitoring.api.app import _register_admin_routes
from monitoring.services.mail_templates import record_mail_config, validate_record_mail_config


def test_record_mail_is_opt_in_and_roundtrips_persisted_module_config():
    assert record_mail_config({}) == {"enabled": False, "template_code": ""}
    assert not record_mail_config({"tile_config": {"record_mail": {"enabled": "true"}}})["enabled"]
    stored = {"tile": {"record_mail": {"enabled": True, "template_code": "My-Template"}}}
    assert record_mail_config({"treeview_config": json.dumps(stored)}) == {"enabled": True, "template_code": "my-template"}


@pytest.mark.parametrize("template", [None,
    {"is_active": False, "module_code": "school", "task_type": "record:preview"},
    {"is_active": True, "module_code": "other", "task_type": "record:preview"},
    {"is_active": True, "module_code": "school", "task_type": "other"}])
def test_default_mail_template_must_be_active_and_belong_to_module(template):
    store = SimpleNamespace(get_notification_template=lambda **kw: template)
    with pytest.raises(ValueError):
        validate_record_mail_config(store, service_code="school", value={"enabled": True, "template_code": "template"})


def test_valid_configuration_and_disabling_keep_existing_template_choice():
    store = SimpleNamespace(get_notification_template=lambda **kw: {"is_active": True, "module_code": "school", "task_type": "record:preview"})
    assert validate_record_mail_config(store, service_code="school", value={"enabled": True, "template_code": "template"})["enabled"]
    assert validate_record_mail_config(store, service_code="school", value={"enabled": False, "template_code": "deleted-template"})["template_code"] == "deleted-template"
    with pytest.raises(ValueError):
        validate_record_mail_config(store, service_code="school", value={"enabled": "false"})


@pytest.mark.parametrize("action,payload", [
    ("prepare", {"revision": 0, "template_code": "template", "recipient": "test@example.org"}),
    ("approve", {"revision": 1, "recipient": "test@example.org", "subject": "Subject", "body": "Body"}),
])
def test_disabled_module_cannot_bypass_ui_to_prepare_or_send(action, payload, monkeypatch):
    writes, deliveries = [], []
    store = SimpleNamespace(subject_has_module_permission=lambda **kw: True,
        get_custom_service=lambda **kw: {"code": "school", "tile_config": {"record_mail": {"enabled": False}}},
        change_record_mail=lambda **kw: writes.append(kw))
    monkeypatch.setattr("monitoring.api.app.send_alert_email", lambda *a, **kw: deliveries.append(kw))
    api = SimpleNamespace(logs=store)
    app = FastAPI()
    _register_admin_routes(app, lambda: api, lambda: SimpleNamespace(subject="editor"))
    response = TestClient(app).post(f"/admin/custom-services/school/records/r/mail/{action}", json=payload)
    assert response.status_code == 409, response.text
    assert not writes and not deliveries
