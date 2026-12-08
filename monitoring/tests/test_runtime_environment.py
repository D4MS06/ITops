import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from monitoring.api.app import _register_ui_routes
from monitoring.config import runtime_environment
from monitoring.config.settings import NotificationSettings


@pytest.fixture
def local_file(tmp_path, monkeypatch):
    config = tmp_path / "environment.local.json"
    monkeypatch.setattr(runtime_environment,"LOCAL_ENVIRONMENT_FILE",config)
    monkeypatch.delenv("NMP_ENVIRONMENT",raising=False)
    return config


def test_banner_is_off_without_explicit_local_configuration(local_file):
    assert runtime_environment.environment_banner_label() == ""
    local_file.write_text('{"environment":"development","label":"DEV local"}',encoding="utf-8")
    assert runtime_environment.environment_banner_label() == "DEV local"


@pytest.mark.parametrize("value", ["production", "", "unknown"])
def test_server_environment_disables_the_local_override(local_file, monkeypatch, value):
    local_file.write_text('{"environment":"development","label":"DEV local"}',encoding="utf-8")
    monkeypatch.setenv("NMP_ENVIRONMENT",value)
    assert runtime_environment.environment_banner_label() == ""


@pytest.mark.parametrize("content", ['invalid', '[]', '{}', '{"environment":"production"}',
    '{"environment":"development","label":null}', '{"environment":"development","label":""}',
    json.dumps({"environment":"development","label":"x"*161}),
    json.dumps({"environment":"development","label":"bad\nlabel"}), 'x'*4097])
def test_invalid_local_configuration_fails_closed(local_file, content):
    local_file.write_text(content,encoding="utf-8")
    assert runtime_environment.environment_banner_label() == ""


def test_ui_config_exposes_only_the_label_and_never_caches_it(local_file, monkeypatch):
    local_file.write_text(json.dumps({"environment":"development","label":"DEV local","private":"NEVER-EXPOSE"}),encoding="utf-8")
    services = SimpleNamespace(settings_service=SimpleNamespace(get=lambda:NotificationSettings()))
    app = FastAPI()
    session = lambda:SimpleNamespace(subject="user")
    _register_ui_routes(app,lambda:services,session,session)
    client = TestClient(app)
    for path in ("/ui/config","/ui/auth-config"):
        response = client.get(path)
        assert response.status_code == 200,response.text
        assert response.json()["environment_label"] == "DEV local"
        assert response.headers["cache-control"] == "no-store"
        assert "NEVER-EXPOSE" not in response.text
        monkeypatch.setenv("NMP_ENVIRONMENT","production")
        assert client.get(path).json()["environment_label"] == ""
        monkeypatch.delenv("NMP_ENVIRONMENT")
