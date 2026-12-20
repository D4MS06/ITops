from dataclasses import replace

import pytest

from monitoring.services.ssh_sessions import ConcurrentSession, Target, TerminalSessions


TARGET = Target(("switch", "1"), "account", "v1", "host")


def test_resume_rotates_handle_and_keeps_idle_deadline():
    now = 0
    closed = []
    sessions = TerminalSessions(clock=lambda: now)
    handle = sessions.register("session", "a", TARGET, lambda: closed.append(True))
    now = 850
    sessions.detach("session", handle)
    with pytest.raises(PermissionError):
        sessions.resume("other", handle, TARGET)
    with pytest.raises(PermissionError):
        sessions.resume("session", handle, replace(TARGET, credential_version="v2"))
    now = 899
    current = sessions.resume("session", handle, TARGET)
    assert current != handle
    with pytest.raises(PermissionError):
        sessions.user_input("session", handle)
    now = 900
    sessions.expire()
    assert closed == [True]


def test_timeout_and_input():
    now = 0
    sessions = TerminalSessions(clock=lambda: now)
    handle = sessions.register("session", "a", TARGET, lambda: None)
    now = 899
    sessions.user_input("session", handle)
    now = 901
    sessions.detach("session", handle)
    now += 60
    with pytest.raises(PermissionError):
        sessions.resume("session", handle, TARGET)


def test_device_policy_and_revocation():
    sessions = TerminalSessions()
    handle = sessions.register("one", "a", TARGET, lambda: None)
    assert sessions.existing("one", TARGET.device) == handle
    assert sessions.existing("two", TARGET.device) is None
    with pytest.raises(ConcurrentSession) as warning:
        sessions.register("two", "b", TARGET, lambda: None)
    with pytest.raises(PermissionError):
        sessions.register("two", "b", TARGET, lambda: None, policy="deny")
    sessions.register("two", "b", TARGET, lambda: None, confirmed_users=warning.value.users)
    with pytest.raises(ConcurrentSession):
        sessions.register("three", "c", TARGET, lambda: None, confirmed_users=warning.value.users)
    sessions.revoke(lambda owner, target: target == TARGET)
    assert sessions.existing("two", TARGET.device) is None



def test_logout_before_transport_start(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from monitoring.services import ssh_broker

    session = SimpleNamespace(token="one", subject="alice")
    binding = SimpleNamespace(account_id="account", key_id="k", host_key="host", policy="confirm")
    monkeypatch.setattr(ssh_broker, "resolve", lambda *args, **kw: (binding, "alice"))

    async def run():
        broker = ssh_broker.SshBroker()
        ticket = await broker.issue(None, session, TARGET.device, [], False)
        _, console = await broker.attach(None, ticket)
        broker.logout(session.token)
        await broker.shutdown()
        assert console.ended.is_set() and console.ready.is_set()
        assert not broker.consoles and not broker.tickets
        assert broker.sessions.existing(session.token, TARGET.device) is None

    asyncio.run(run())
