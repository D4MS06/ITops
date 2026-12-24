"""Isolated API and SSH admission checks for managed collector setup."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from monitoring.api.app import _register_admin_routes
from monitoring.services import ssh_broker
from monitoring.services.collector_deployment import DeploymentJobs
from monitoring.services.proxmox_deployment import ProxmoxDeployment


def test_ssh_failure_diagnostics():
    import asyncssh
    from monitoring.services.collector_deployment import ssh_failure
    from monitoring.services.ssh_terminal import AutomationDenied

    assert ssh_failure(AutomationDenied("Accès nominatif")) == "Accès nominatif"
    assert "Empreinte" in ssh_failure(asyncssh.HostKeyNotVerifiable("fixture"))
    assert "refusé la clé" in ssh_failure(asyncssh.PermissionDenied("fixture"))
    assert "port" in ssh_failure(TimeoutError())
    assert "fixture" not in ssh_failure(PermissionError("fixture"))


@pytest.mark.parametrize("method, message", [("key", "partagé"), ("personal", "sans élévation")])
def test_collection_policy_before_connection(monkeypatch, method, message):
    from monitoring.services import device_action_policy
    from monitoring.services.ssh_terminal import CollectionPolicyRequired, authorized_terminal

    monkeypatch.setattr(device_action_policy, "active_builtin_accesses", lambda **kw: {"ssh"})
    binding = SimpleNamespace(method=method, address="192.0.2.7", can_elevate=False)
    manager = SimpleNamespace(resolve_ssh_binding=lambda **kw: binding)
    with pytest.raises(CollectionPolicyRequired, match=message):
        authorized_terminal(manager=manager, devices=None, subject="test", fields=[], actions=[],
                            row=dict(device_type="server", id="p1", ip=binding.address), automation=True)


def test_ssh_remedies():
    import asyncssh
    from monitoring.services.collector_deployment import ssh_remedy
    from monitoring.services.ssh_terminal import CollectionPolicyRequired, PersonalAutomationDenied

    assert ssh_remedy(CollectionPolicyRequired("rôle")) == "policy"
    assert ssh_remedy(PersonalAutomationDenied("nominatif")) == "manual"
    assert ssh_remedy(asyncssh.HostKeyNotVerifiable("host")) == "settings"
    assert ssh_remedy(asyncssh.PermissionDenied("key")) == "restricted"
    assert ssh_remedy(TimeoutError()) == "retry"


def test_transport_confirmation_and_scope(monkeypatch):
    app = FastAPI()
    # Include the generic POST /collectors/{operation} to catch route shadowing.
    app.state.collector = SimpleNamespace()
    services = SimpleNamespace(
        logs=SimpleNamespace(subject_has_module_permission=lambda **kw: True)
    )
    _register_admin_routes(
        app, lambda: services, lambda: SimpleNamespace(subject="sa", token="s")
    )
    start = AsyncMock(return_value={"job": "test"})
    monkeypatch.setattr(DeploymentJobs, "start", start)
    body = dict(
        assignment="rule0", action="deploy", revision=2, id="p1", ip="192.0.2.1"
    )
    url = "/collectors/deployments"
    with TestClient(app) as client:
        assert client.post(url, json=body).status_code == 403
    with TestClient(app, base_url="https://testserver") as client:
        assert client.post(url, json=body).status_code == 422
        assert (
            client.post(
                url, json=dict(body, confirmed=True, command="unused")
            ).status_code
            == 422
        )
        assert client.post(url, json=dict(body, confirmed="true")).status_code == 422
        start.assert_not_called()
        assert client.post(url, json=dict(body, confirmed=True)).json() == {
            "job": "test"
        }
        assert client.get(url + "/unknown").status_code == 404
        app.state.services = services
        services.auth = SimpleNamespace(verify_user_password=lambda subject, pwd: pwd == "test-only")
        start.reset_mock()
        assert client.post(url, json=dict(body, confirmed=True, session_password="wrong")).status_code == 403
        start.assert_not_called()
        assert client.post(url, json=dict(body, confirmed=True, session_password="test-only")).status_code == 200
        assert start.await_args.kwargs == {"elevated": True}


def test_restricted_lease(monkeypatch):
    from dataclasses import replace
    from monitoring.services.ssh_terminal import CollectionConfirmationRequired
    from monitoring.repositories.mariadb_ssh_repository import ConnectionBinding

    session = SimpleNamespace(token="s", subject="admin")
    device = ("server", "p1")
    broker = ssh_broker.SshBroker()
    binding = ConnectionBinding("a", "personal", "192.0.2.1", 22, "verified", "deny",
                                "personal", "k", None, None, can_elevate=True)
    remote = AsyncMock(return_value=SimpleNamespace(exit_status=0, stdout='"ITops-collection-v1"'))

    @asynccontextmanager
    async def transport():
        yield SimpleNamespace(run=remote)

    def resolve(api, owner, subject, endpoint, **kw):
        assert kw["automation"] and endpoint == device
        return binding, transport() if kw.get("connect") else "ic-test"

    monkeypatch.setattr(ssh_broker, "resolve", resolve)

    async def run():
        nonlocal binding
        with pytest.raises(CollectionConfirmationRequired):
            async with broker.automation(None, session, device, binding.address):
                pytest.fail()
        remote.assert_not_called()
        async with broker.automation(None, session, device, binding.address, confirmed=True) as (conn, verify):
            assert not broker.consoles and not broker.tickets
            await verify()
            assert remote.await_args.args == ("itops-collect",)
            binding = replace(binding, can_elevate=False)
            with pytest.raises(PermissionError):
                await conn.operation("version")
            assert remote.await_count == 1

        async def revoke():
            async with broker.automation(None, session, device, binding.address, confirmed=True):
                broker.logout("s")
                await asyncio.sleep(0)

        binding = replace(binding, can_elevate=True)
        with pytest.raises(asyncio.CancelledError):
            await asyncio.create_task(revoke())
        assert not broker.sessions.existing("s", device)

    asyncio.run(run())


def test_host_operations_are_closed(monkeypatch):
    from scripts import itops_ssh_linux as helper
    from unittest.mock import Mock

    runner = Mock(return_value=SimpleNamespace(stdout='[{"userid":"admin@pve"}]'))
    monkeypatch.setattr(helper, "subprocess", SimpleNamespace(run=runner, DEVNULL=-3))
    assert helper.collection_operation({"op": "probe"}) == "ITops-collection-v1"
    for user in ("root@pam", "-bad@pve", "x;id@pve", "admin@pve"):
        with pytest.raises(ValueError):
            helper.collection_operation(dict(op="issue", user=user, marker="ITops-"+"0"*32, token="read"))
    assert runner.call_count == 1 and runner.call_args.args[0][1:3] == ["user", "list"]


def test_connector_rejects_external_user_and_changed_certificate(monkeypatch):
    from monitoring.services import collector_tls

    for login in ("-bad@pve!read", "user@pam!read", "user@pve!bad token"):
        with pytest.raises(ValueError):
            ProxmoxDeployment(None, login, None)
    monkeypatch.setattr(
        collector_tls, "inspect_certificate", AsyncMock(return_value="live")
    )
    monkeypatch.setattr(collector_tls, "describe", lambda pem: {})
    monkeypatch.setattr(collector_tls, "fingerprint", lambda pem: pem)
    for pin in ("changed", "live"):
        connection = SimpleNamespace(
            operation=AsyncMock(side_effect=["pve-manager/8.4.0/test", ValueError()])
        )
        adapter = ProxmoxDeployment(connection, "user@pve!read", None)
        with pytest.raises(ValueError):
            asyncio.run(
                adapter.inspect(
                    SimpleNamespace(ip="192.0.2.1"), pin, "sa", lambda: None
                )
            )
        assert connection.operation.call_count == (1 if pin == "changed" else 2)
        assert not adapter.created
