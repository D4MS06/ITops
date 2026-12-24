import base64
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from monitoring.api.app import _register_devices_routes
from monitoring.config import settings
from monitoring.services.device_service import DeviceService
from monitoring.services.device_action_policy import default_device_access


def test_access_credentials_permissions_and_action_scope(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "CONFIG_FILE", tmp_path / "settings.json")
    service = DeviceService(object())
    grants = {"read", "credentials_view"}
    enrolled = set()
    row = {"id": "1", "name": "Test", "ip": "192.0.2.1", "description": "", "notify": True, "device_type": "switch", "device_subtype": "Linux", "device_login": "ancien", "device_password": "ancien-secret"}
    fields = [{"field_key": key} for key in ("device_login", "device_password", "device_subtype")]
    actions = [{"action_key": "ssh", "target_kind": "builtin", "target_value": "ssh", "os_scope": "Linux"}]
    api = SimpleNamespace(
        logs=SimpleNamespace(ssh_enrollment_devices=lambda: enrolled, subject_module_grants=lambda **kw: {"tech": grants}),
        model=SimpleNamespace(get_device_row=lambda *_: row, is_config_download_type=lambda *_: False, _device_service=service),
        device_types=SimpleNamespace(load_schema=lambda *_: (fields, actions)),
        auth=SimpleNamespace(verify_user_password=lambda subject, password: password == "session"),
    )
    def permission(*, api, session, permission):
        if permission not in grants:
            raise HTTPException(status_code=403, detail="Interdit")
    app = FastAPI()
    _register_devices_routes(app, lambda: api, lambda: SimpleNamespace(subject="alice"), lambda *_: None, permission)
    client = TestClient(app)
    url = "/devices/switch/1/access-credentials"
    assert client.get(url).status_code == 200
    assert "teamviewer" not in [entry["access"] for entry in client.get(url).json()["items"]]
    assert client.put(url + "/ssh", json={"login": "admin", "password": "secret"}).status_code == 403
    grants.add("credentials_manage")
    assert client.put(url + "/teamviewer", json={"login": "x"}).status_code == 422
    assert client.put(url + "/web", json={"login": "admin", "password": "secret"}).status_code == 422
    assert client.post(url + "/ssh/copy-legacy", json={"session_password": "incorrect"}).status_code == 403
    assert client.post(url + "/ssh/copy-legacy", json={"session_password": "session"}).status_code == 200
    assert client.post(url + "/ssh/copy-legacy", json={"session_password": "session"}).status_code == 409
    assert client.put(url + "/ssh", json={"login": "admin", "password": "secret"}).status_code == 200
    device = client.get("/devices/switch/1")
    assert device.json()["device_login"] == "admin"
    assert device.json()["has_device_password"] is True
    assert "secret" not in device.text
    grants.remove("credentials_view")
    assert client.get("/devices/switch/1").json()["device_login"] == ""
    grants.add("credentials_view")
    response = client.get(url)
    assert "secret" not in response.text
    assert client.post(url + "/ssh/reveal", json={"session_password": "invalid"}).status_code == 403
    assert client.post(url + "/ssh/reveal", json={"session_password": "session"}).json()["device_password"] == "secret"
    enrolled.add("1")
    assert client.get("/devices/switch/1").json()["has_device_password"] is False
    assert next(item for item in client.get(url).json()["items"] if item["access"] == "ssh")["protected"]
    for path in (url + "/ssh/reveal", url + "/SSH/reveal", "/devices/switch/1/credentials/reveal",
                 url + "/ssh/copy-legacy"):
        assert client.post(path, json={"session_password": "session"}).status_code == 403
    assert client.put(url + "/ssh", json={"login": "other"}).status_code == 403
    device = dict(id="1", enabled=True, enrollment=True, pending_roles=[], overrides={}, inherited={"tech":"user"})
    api.logs.ssh_enrollment_status = lambda: [device]
    grants.update({"ssh_connect", "ssh_elevate", "ssh_manage_privileges"})
    assert client.post(url + "/ssh/reveal", json={"session_password": "session"}).status_code == 403
    device["overrides"] = {"tech":"admin"}
    assert client.post(url + "/ssh/reveal", json={"session_password": "session"}).status_code == 200
    row["device_subtype"] = "Windows"
    assert client.put(url + "/ssh", json={"login": "other"}).status_code == 422
    assert client.post(url + "/ssh/reveal", json={"session_password": "session"}).status_code == 200
    grants.clear()
    assert client.get(url).status_code == 403


def test_switch_import_writes_web_credentials_and_requires_permission(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "CONFIG_FILE", tmp_path / "settings.json")
    service = DeviceService(object())
    calls = []
    grants = {"import"}
    model = SimpleNamespace(type_definitions={"switch": {}}, list_devices=lambda: [], _device_service=service,
                            add_device=lambda **kwargs: calls.append(kwargs) or "sw-1")
    fields = [{"field_key": "device_login"}, {"field_key": "device_password"}]
    api = SimpleNamespace(model=model, device_types=SimpleNamespace(load_schema=lambda *_: (fields, [])))
    def permission(*, api, session, permission):
        if permission not in grants:
            raise HTTPException(status_code=403, detail="Interdit")
    app = FastAPI()
    _register_devices_routes(app, lambda: api, lambda: SimpleNamespace(subject="alice"), lambda *_: None, permission)
    client = TestClient(app)
    payload = {"filename": "devices.csv", "content_base64": base64.b64encode(b"name,ip,device_login,device_password\nSwitch,192.0.2.1,admin,secret\n").decode(), "default_device_type": "switch"}
    assert client.post("/devices/import/apply", json=payload).status_code == 403
    assert calls == []
    grants.add("credentials_manage")
    response = client.post("/devices/import/apply", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1
    assert calls[0]["device_login"] is None and calls[0]["device_password"] is None
    assert service.get_access_credentials(dtype="switch", device_id="sw-1", access="web") == {"login": "admin", "password": "secret"}


def test_legacy_device_password_update_requires_manage_permission():
    changes = []
    permissions = set()
    model = SimpleNamespace(get_device_row=lambda *_: {"id": "1"}, _device_service=object(),
                            update_legacy_credential_password=lambda *args: changes.append(args) or True)
    fields = [{"field_key": "device_login"}, {"field_key": "device_password"}]
    api = SimpleNamespace(model=model, device_types=SimpleNamespace(load_schema=lambda *_: (fields, [])))
    def permission(*, api, session, permission):
        if permission not in permissions:
            raise HTTPException(status_code=403, detail="Interdit")
    app = FastAPI()
    _register_devices_routes(app, lambda: api, lambda: SimpleNamespace(subject="alice"), lambda *_: None, permission)
    client = TestClient(app)
    url = "/devices/server/1/credentials/password"
    assert client.put(url, json={"password": "secret"}).status_code == 403
    permissions.add("credentials_manage")
    assert client.put(url, json={"password": ""}).status_code == 409
    assert changes == []
    assert client.put("/devices/switch/1/credentials/password", json={"password": "secret"}).status_code == 409


def test_default_credentials_follow_normalized_action_and_platform_defaults():
    fields = [{"field_key": "action_default_by_os", "default_value": '{"linux":"SECURE_SHELL"}'}]
    actions = [
        {"action_key": "WEB", "target_kind": "BUILTIN", "is_default": True, "sort_order": 1},
        {"action_key": "Secure_Shell", "target_kind": "BUILTIN", "target_value": "SSH", "os_scope": "linux"},
    ]
    assert default_device_access(fields=fields, actions=actions, row={"device_subtype": "Linux"}) == "ssh"
    assert default_device_access(fields=fields, actions=actions, row={"device_subtype": "Linux", "action_double_click": " WEB "}) == "web"
    assert default_device_access(fields=fields, actions=actions, row={"device_subtype": "Windows"}) == "web"
    assert default_device_access(fields=fields, actions=actions, row={"device_subtype": "Linux", "action_double_click": "absent"}) == "ssh"

def test_terminal_config_requires_explicit_rights_and_current_revision(monkeypatch, tmp_path):
    import asyncssh

    monkeypatch.setattr(settings, "CONFIG_FILE", tmp_path / "settings.json")
    grants = {"credentials_manage", "ssh_manage_keys"}
    current = {"enabled": False, "port": 22, "roles": [], "eligible_roles": ["tech"]}
    service = SimpleNamespace(get_access_credentials=lambda **kw: {"login": "tech", "password": "device-secret"})

    def config(*, update=None, **kw):
        if update:
            current.update(update(current))
        return current

    api = SimpleNamespace(
        model=SimpleNamespace(get_device_row=lambda *_: {"device_subtype": "Linux", "device_type": "switch", "id": "1"},
                              _device_service=service),
        logs=SimpleNamespace(terminal_config=config, subject_effective_module_permissions=lambda **kw: grants,
                             subject_has_module_permission=lambda permission, **kw: permission in grants),
        device_types=SimpleNamespace(load_schema=lambda *_: (
            [{"field_key": "device_login"}, {"field_key": "device_password"}, {"field_key": "device_subtype"}],
            [{"action_key": "ssh", "target_kind": "builtin", "target_value": "ssh", "os_scope": "Linux"}])),
        auth=SimpleNamespace(verify_user_password=lambda subject, password: password == "session"),
    )
    app = FastAPI()
    _register_devices_routes(app, lambda: api, lambda: SimpleNamespace(subject="alice"), lambda *_: None,
                             lambda **kw: None)
    url = "/devices/switch/1/terminal-config"
    assert TestClient(app).get(url).status_code == 403
    client = TestClient(app, base_url="https://testserver")
    assert client.get(url).status_code == 403
    grants.add("ssh_verify_hosts")
    assert client.get("/devices/switch/2/terminal-config").status_code == 404
    assert client.post("/devices/switch/1/terminal-setup", json={}).json() == {"step": "ready"}
    result = client.get(url)
    assert result.status_code == 200 and "device-secret" not in result.text
    assert result.headers["cache-control"] == "no-store"
    with TestClient(app, base_url="http://localhost") as remote:
        assert remote.get(url).status_code == 403
    invalid = client.post("/devices/switch/1/terminal-setup", json={"password": "device-secret" * 500})
    assert invalid.status_code == 422 and "device-secret" not in invalid.text
    data = dict(enabled=True, port=22, roles=["tech"], policy="confirm", approved_key="invalid",
                session_password="wrong", version_token=result.json()["version_token"])
    assert client.put(url, json=data).status_code == 403
    data["session_password"] = "session"
    assert client.put(url, json=data).status_code == 422
    data["approved_key"] = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode()
    assert client.put(url, json={**data, "port": 70000}).status_code == 422
    assert client.put(url, json=data).status_code == 200
    assert "session_password" not in current and current["enabled"] is True
    assert client.put(url, json=data).status_code == 409
    personal = "/devices/switch/1/ssh-personal"
    params = dict(roles={"tech": False}, session_password="session",
                  version_token=client.get(url).json()["version_token"])
    refused = client.put(personal, json=params)
    assert refused.status_code == 403
    assert isinstance(refused.json()["detail"], str)
    denied = client.get("/ssh/policies")
    assert denied.status_code == 403
    assert denied.json()["detail"] == [
        {"loc": ["permissions", "ssh_manage_privileges"], "msg": "Configurer les accès nominatifs et sudo"}
    ]
    grants.remove("ssh_verify_hosts")
    denied = client.get("/ssh/policies")
    assert {item["loc"][1] for item in denied.json()["detail"]} == {"ssh_verify_hosts", "ssh_manage_privileges"}
    grants.add("ssh_verify_hosts")
    setup_url = "/devices/switch/1/terminal-setup"
    install = dict(enrollment="install", session_password="session")
    assert client.post(setup_url, json=install).status_code == 403
    grants.update({"ssh_connect", "ssh_deploy_keys"})
    assert client.post(setup_url, json=install).status_code == 403
    grants.add("ssh_manage_privileges")
    assert client.post(setup_url, json=dict(install, session_password="wrong")).status_code == 403
    api.logs.ssh_policies = lambda update=None: update({}) if update else {}
    token = client.get("/ssh/policies").json()["version_token"]
    policy = dict(action="save", session_password="wrong", version_token=token)
    assert client.post("/ssh/policies", json=policy).status_code == 403
    policy["session_password"] = "session"
    assert client.post("/ssh/policies", json=dict(policy, version_token="old")).status_code == 409
    assert client.post("/ssh/policies", json=policy).status_code == 200
    assert client.put(personal, json={**params, "session_password":"wrong"}).status_code == 403
    assert client.put(personal, json={**params, "roles":{"tech":"false"}}).status_code == 422
    assert client.put(personal, json={**params, "version_token":"obsolete"}).status_code == 409
    assert client.put(personal, json=params).status_code == 200
    removal = "/devices/switch/1/ssh-withdrawal"
    api.logs.subject_module_grants = lambda **kw: {"admin": grants, "other": {"ssh_elevate"}}
    payload = dict(action="withdraw", session_password="wrong", version_token="old")
    assert client.get(removal).status_code == 403
    grants.add("ssh_elevate")
    assert client.post(removal, json=payload).status_code == 403
    api.logs.ssh_withdrawal = lambda target: dict(config=dict(address="127.0.0.1", port=22, withdrawal=""),
                                                   accounts=[], personal=[], su_path="")
    summary = client.get(removal)
    assert summary.status_code == 200 and "device-secret" not in summary.text
    from monitoring.services.ssh_broker import SshBroker
    app.state.ssh_broker = SshBroker()
    payload.update(session_password="session")
    assert client.post(removal, json=payload).status_code == 409
    grants.remove("ssh_manage_keys")
    assert client.post(removal, json=payload).status_code == 403
    assert client.put(url, json=data).status_code == 403
