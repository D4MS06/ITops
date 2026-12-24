"""Event-loop owned PTYs. Only the authenticated HTTP endpoint issues attach tickets."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from secrets import token_urlsafe
from time import monotonic

import asyncssh

from monitoring.repositories.mariadb_ssh_repository import ConnectionBinding
from monitoring.services.ssh_personal import EnrollmentDenied
from monitoring.services.ssh_sessions import Target, TerminalSessions
from monitoring.services.ssh_terminal import AutomationDenied, ElevationUnavailable, authorized_terminal


def resolve(api, owner, subject, device, *, connect=False, expected_login=None, automation=False):
    session = api.auth.get_session(owner, refresh=False)
    if not session or session.subject != subject:
        raise PermissionError
    elevated = len(device) == 3
    device = device[:2]
    row = api.model.get_device_row(*device)
    if not row or (row["device_type"], row["id"]) != device:
        raise PermissionError
    fields, actions = api.device_types.load_schema(device[0])
    return authorized_terminal(manager=api.logs, devices=api.model._device_service, subject=subject,
                               row=row, fields=fields, actions=actions, check_only=not connect,
                               expected_login=expected_login, elevated=elevated, automation=automation)


@dataclass(repr=False)
class Admission:
    owner: str
    subject: str
    device: tuple[str, ...]
    binding: ConnectionBinding
    login: str
    confirmed: tuple
    expires: float
    resume: bool
    parent: str | None = None

    @property
    def target(self):
        return Target(self.device, self.binding.account_id,
                      self.binding.key_id or "password", self.binding.host_key, self.binding.elevated)


@dataclass(repr=False)
class Console:
    admission: Admission
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    failure_code: int = 4403
    process: object = None
    task: asyncio.Task | None = None

    def stop(self):
        self.ended.set()
        self.ready.set()
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()


class SshBroker:
    def __init__(self, *, resume_seconds=60, admin_idle_seconds=300):
        self.sessions = TerminalSessions(resume_seconds=resume_seconds, admin_idle_seconds=admin_idle_seconds)
        self.tickets = {}
        self.consoles = {}
        self.withdrawals = set()

    def _parent(self, owner, device, binding):
        from dataclasses import replace

        parent = self.consoles.get((owner, device[:2]))
        handle = self.sessions.existing(owner, device[:2])
        if (not parent or not handle or not parent.ready.is_set() or parent.ended.is_set()
                or not binding.elevated or not binding.can_elevate
                or parent.admission.binding != replace(binding, elevated=False)):
            raise PermissionError
        self.sessions.require_attached(owner, handle)
        return handle

    def record_input(self, admission, handle):
        if admission.parent:
            if self._parent(admission.owner, admission.device, admission.binding) != admission.parent:
                raise PermissionError
            self.sessions.user_input(admission.owner, admission.parent)
        self.sessions.user_input(admission.owner, handle)

    async def issue(self, api, session, device, confirmed, resume, *, password_rescue=False):
        owner = session.token
        binding, login = await asyncio.to_thread(resolve, api, owner, session.subject, device)
        if device[:2] in self.withdrawals:
            raise PermissionError
        if not resume and binding.method == "password" and not password_rescue:
            return None
        admission = Admission(owner, session.subject, device, binding, login, tuple(confirmed),
                              monotonic() + 15, resume)
        if len(device) == 3:
            if resume:
                raise PermissionError
            admission.parent = self._parent(owner, device, binding)
        elif not resume:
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
        # A ticket may already have left the queue when withdrawal closes the device.
        if admission.device[:2] in self.withdrawals:
            raise PermissionError
        if admission.parent and self._parent(admission.owner, admission.device, admission.binding) != admission.parent:
            raise PermissionError
        if current != (admission.binding, admission.login):
            raise PermissionError

    @asynccontextmanager
    async def automation(self, api, session, device, address, *, confirmed=False):
        """One private lease. Never attach a browser or request an administrator shell."""
        from monitoring.services.ssh_terminal import CollectionCommands, CollectionConfirmationRequired, CollectionSetupRequired

        owner, subject = session.token, session.subject
        binding, login = await asyncio.to_thread(resolve, api, owner, subject, device, automation=True)
        if binding.address != address or device in self.withdrawals:
            raise PermissionError
        if self.sessions.existing(owner, device):
            raise AutomationDenied("Fermez le terminal ouvert sur cet équipement puis réanalysez.")
        if not confirmed:
            raise CollectionConfirmationRequired("Confirmez votre mot de passe ITops pour cette opération.")
        admission = Admission(owner, subject, device, binding, login, (), monotonic() + 15, False)
        handle = self.sessions.register(owner, subject, admission.target,
                                        asyncio.current_task().cancel, policy=binding.policy)

        async def verify():
            current = await asyncio.to_thread(resolve, api, owner, subject, device, automation=True)
            self.sessions.require_attached(owner, handle)
            if device in self.withdrawals or current != (binding, login):
                raise PermissionError

        try:
            current, transport = await asyncio.to_thread(
                resolve, api, owner, subject, device, connect=True, expected_login=login, automation=True)
            if current != binding or device in self.withdrawals:
                raise PermissionError
            async with transport as connection:
                commands = CollectionCommands(connection, verify)
                try:
                    if await commands.operation("probe") != "ITops-collection-v1":
                        raise ValueError
                except ValueError:
                    raise CollectionSetupRequired("Mettez à jour le programme de préparation SSH sur cet hôte.") from None
                yield commands, verify
        finally:
            self.sessions.release(handle)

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
            self.close(*key)

    async def _run(self, api, key, console):
        admission = console.admission
        try:
            binding, transport = await asyncio.to_thread(
                resolve, api, admission.owner, admission.subject, admission.device, connect=True,
                expected_login=admission.login)
            if admission.device[:2] in self.withdrawals or binding != admission.binding:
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
            console.failure_code = 4409
        except ElevationUnavailable:
            console.failure_code = 4411
        except EnrollmentDenied:
            console.failure_code = 4410
        except Exception:
            # No exception text from the SSH peer or vault crosses the browser boundary.
            pass
        finally:
            console.ended.set()
            console.ready.set()

    def close(self, owner, device):
        self.sessions.revoke(lambda who, target: who == owner and target.device[:len(device)] == device)

    async def shutdown(self):
        tasks = [c.task for c in self.consoles.values() if c.task]
        self.sessions.revoke(lambda *_: True)
        self.tickets.clear()
        await asyncio.gather(*tasks, return_exceptions=True)

    def close_device(self, device):
        for token, admission in list(self.tickets.items()):
            if admission.device[:2] == device:
                del self.tickets[token]
        self.sessions.revoke(lambda owner, target: target.device[:2] == device)

    def logout(self, owner):
        self.sessions.revoke(lambda who, target: who == owner)
        for key, admission in list(self.tickets.items()):
            if admission.owner == owner:
                del self.tickets[key]
