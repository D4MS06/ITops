"""Event-loop owned PTYs. Only the authenticated HTTP endpoint issues attach tickets."""
import asyncio
from dataclasses import dataclass, field
from secrets import token_urlsafe
from time import monotonic

import asyncssh

from monitoring.repositories.mariadb_ssh_repository import ConnectionBinding
from monitoring.services.ssh_sessions import Target, TerminalSessions
from monitoring.services.ssh_terminal import authorized_terminal


def resolve(api, owner, subject, device, *, connect=False, expected_login=None):
    session = api.auth.get_session(owner, refresh=False)
    if not session or session.subject != subject:
        raise PermissionError
    row = api.model.get_device_row(*device)
    if not row or (row["device_type"], row["id"]) != device:
        raise PermissionError
    fields, actions = api.device_types.load_schema(device[0])
    return authorized_terminal(manager=api.logs, devices=api.model._device_service, subject=subject,
                               row=row, fields=fields, actions=actions, check_only=not connect,
                               expected_login=expected_login)


@dataclass(repr=False)
class Admission:
    owner: str
    subject: str
    device: tuple[str, str]
    binding: ConnectionBinding
    login: str
    confirmed: tuple
    expires: float
    resume: bool

    @property
    def target(self):
        return Target(self.device, self.binding.account_id,
                      self.binding.key_id or "password", self.binding.host_key)


@dataclass(repr=False)
class Console:
    admission: Admission
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    identity_error: bool = False
    process: object = None
    task: asyncio.Task | None = None

    def stop(self):
        self.ended.set()
        self.ready.set()
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()


class SshBroker:
    def __init__(self, *, resume_seconds=60):
        self.sessions = TerminalSessions(resume_seconds=resume_seconds)
        self.tickets = {}
        self.consoles = {}

    async def issue(self, api, session, device, confirmed, resume):
        owner = session.token
        binding, login = await asyncio.to_thread(resolve, api, owner, session.subject, device)
        admission = Admission(owner, session.subject, device, binding, login, tuple(confirmed),
                              monotonic() + 15, resume)
        if not resume:
            self.sessions.check_concurrency(session.subject, admission.target, binding.policy, confirmed)
        for key, previous in list(self.tickets.items()):
            if previous.expires <= monotonic() or (previous.owner == owner and previous.device == device):
                del self.tickets[key]
        ticket = token_urlsafe()
        self.tickets[ticket] = admission
        asyncio.get_running_loop().call_later(15, self.tickets.pop, ticket, None)
        return ticket

    async def verify(self, api, admission):
        current = await asyncio.to_thread(resolve, api, admission.owner, admission.subject, admission.device)
        if current != (admission.binding, admission.login):
            raise PermissionError

    async def attach(self, api, ticket):
        admission = self.tickets.pop(ticket, None)
        if not admission or admission.expires <= monotonic():
            raise PermissionError
        await self.verify(api, admission)
        owner, device = admission.owner, admission.device
        key = (owner, device)
        if admission.resume:
            previous = self.sessions.existing(owner, device)
            console = self.consoles.get(key)
            if not previous or not console or console.ended.is_set():
                raise PermissionError
            if (console.admission.binding, console.admission.login) != (admission.binding, admission.login):
                raise PermissionError
            handle = self.sessions.resume(owner, previous, admission.target)
        else:
            console = Console(admission)
            handle = self.sessions.register(owner, admission.subject, admission.target, console.stop,
                                            policy=admission.binding.policy, confirmed_users=admission.confirmed)
            self.consoles[key] = console
            console.task = asyncio.create_task(self._run(api, key, console))
            # Also clean up if cancelled before the coroutine starts.
            console.task.add_done_callback(lambda _: self._discard(key, console))
        return handle, console

    def _discard(self, key, console):
        if self.consoles.get(key) is console:
            self.consoles.pop(key)
            self.sessions.revoke(lambda owner, target: (owner, target.device) == key)

    async def _run(self, api, key, console):
        admission = console.admission
        try:
            binding, transport = await asyncio.to_thread(
                resolve, api, admission.owner, admission.subject, admission.device, connect=True,
                expected_login=admission.login)
            if binding != admission.binding:
                return
            async with transport as process:
                await self.verify(api, admission)
                console.process = process
                console.ready.set()
                while not process.is_closing():
                    await asyncio.sleep(3)
                    self.sessions.expire()
                    if console.ended.is_set():
                        return
                    await self.verify(api, admission)
        except asyncssh.HostKeyNotVerifiable:
            console.identity_error = True
        except Exception:
            # No exception text from the SSH peer or vault crosses the browser boundary.
            pass
        finally:
            console.ended.set()
            console.ready.set()

    def close(self, owner, device):
        self.sessions.revoke(lambda who, target: who == owner and target.device == device)

    async def shutdown(self):
        tasks = [c.task for c in self.consoles.values() if c.task]
        self.sessions.revoke(lambda *_: True)
        self.tickets.clear()
        await asyncio.gather(*tasks, return_exceptions=True)

    def logout(self, owner):
        self.sessions.revoke(lambda who, target: who == owner)
        for key, admission in list(self.tickets.items()):
            if admission.owner == owner:
                del self.tickets[key]
