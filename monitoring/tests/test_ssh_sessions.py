from dataclasses import replace

import pytest

from monitoring.services.ssh_sessions import ConcurrentSession, Target, TerminalSessions


TARGET = Target(("switch", "1"), "account", "v1", "host")


def test_withdrawal_closes_all_consoles_and_tickets_for_only_one_device():
    from types import SimpleNamespace
    from monitoring.services.ssh_broker import SshBroker

    broker = SshBroker()
    other = replace(TARGET, device=("switch", "2"))
    admin = replace(TARGET, device=(*TARGET.device, "admin"), elevated=True)
    closed = []
    for name, item in (("normal", TARGET), ("admin", admin), ("unrelated", other)):
        broker.tickets[name] = SimpleNamespace(device=item.device)
        broker.sessions.register(name, name, item, lambda name=name: closed.append(name))
    broker.close_device(TARGET.device)
    assert sorted(closed) == ["admin", "normal"]
    assert list(broker.tickets) == ["unrelated"]


@pytest.mark.parametrize("device", [TARGET.device, (*TARGET.device, "admin")])
def test_withdrawal_blocks_ticket_already_being_verified(monkeypatch, device):
    import asyncio
    from monitoring.services import ssh_broker

    broker = ssh_broker.SshBroker()
    admission = ssh_broker.Admission("owner", "subject", device, object(), "user", (),
                                     ssh_broker.monotonic() + 15, False)
    broker.tickets["pending"] = admission

    async def resolve_during_withdrawal(*args):
        broker.withdrawals.add(TARGET.device)
        broker.close_device(TARGET.device)
        return admission.binding, admission.login

    monkeypatch.setattr(asyncio, "to_thread", resolve_during_withdrawal)
    with pytest.raises(PermissionError):
        asyncio.run(broker.attach(None, "pending"))
    assert not broker.tickets and not broker.consoles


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
    binding = SimpleNamespace(account_id="account", key_id=None, host_key="host", policy="confirm", elevated=False, method="password")
    monkeypatch.setattr(ssh_broker, "resolve", lambda *args, **kw: (binding, "alice"))

    async def run():
        broker = ssh_broker.SshBroker()
        assert await broker.issue(None, session, TARGET.device, [], False) is None
        assert not broker.tickets
        ticket = await broker.issue(None, session, TARGET.device, [], False, password_rescue=True)
        _, console = await broker.attach(None, ticket)
        broker.logout(session.token)
        await broker.shutdown()
        assert console.ended.is_set() and console.ready.is_set()
        assert not broker.consoles and not broker.tickets
        assert broker.sessions.existing(session.token, TARGET.device) is None

    asyncio.run(run())


def test_elevated_timeout_and_disconnect_are_final():
    now = 0
    sessions = TerminalSessions(clock=lambda: now)
    target = replace(TARGET, device=(*TARGET.device, "admin"), elevated=True)
    closed = []
    normal = sessions.register("one", "alice", TARGET, lambda: None)
    handle = sessions.register("one", "alice", target, lambda: closed.append("timeout"))
    now = 299
    assert sessions.existing("one", target.device) == handle
    now = 300
    sessions.expire()
    assert closed == ["timeout"]
    handle = sessions.register("one", "alice", target, lambda: closed.append("disconnect"))
    sessions.detach("one", handle)
    with pytest.raises(PermissionError):
        sessions.resume("one", handle, target)
    assert closed == ["timeout", "disconnect"]
    assert sessions.existing("one", TARGET.device) == normal
