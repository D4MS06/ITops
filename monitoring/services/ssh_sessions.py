"""Single event-loop registry. Never persist PTYs, session tokens or transcripts."""
from dataclasses import dataclass, field
from secrets import token_urlsafe
from time import monotonic
from typing import Callable


@dataclass(frozen=True)
class Target:
    device: tuple[str, ...]
    account_id: str
    credential_version: str
    host_key: str
    elevated: bool = False


@dataclass
class _Session:
    owner: str = field(repr=False)
    subject: str
    target: Target
    last_input: float
    close: Callable[[], None] = field(repr=False)
    detached: float | None = None


class ConcurrentSession(Exception):
    def __init__(self, users):
        self.users = users
        super().__init__("Confirmation requise")


class TerminalSessions:
    """Reserve the console before SSH authentication to serialize concurrent openings.

    The caller owns transport cleanup on rejection, repeats authorization on
    attachment and schedules expire() independently of browser traffic.
    """
    def __init__(self, *, resume_seconds=60, admin_idle_seconds=300, clock=monotonic):
        if type(resume_seconds) is not int or resume_seconds < 0:
            raise ValueError("Durée de reprise invalide")
        if type(admin_idle_seconds) is not int or not 1 <= admin_idle_seconds <= 900:
            raise ValueError("Durée administrateur invalide")
        self._admin_idle = admin_idle_seconds
        self._clock = clock
        self._resume = resume_seconds
        self._active: dict[str, _Session] = {}

    def release(self, handle):
        """Forget a completed operation without invoking its cancellation hook."""
        self._active.pop(handle, None)

    def _remove(self, handle):
        self._active.pop(handle).close()

    def expire(self):
        now = self._clock()
        for handle, session in list(self._active.items()):
            idle_limit = self._admin_idle if session.target.elevated else 900
            if now - session.last_input >= idle_limit or (
                session.detached is not None and now - session.detached >= self._resume
            ):
                self._remove(handle)

    def revoke(self, matches):
        for handle, session in list(self._active.items()):
            if matches(session.owner, session.target):
                self._remove(handle)

    def existing(self, owner, device):
        self.expire()
        return next((h for h, s in self._active.items()
                     if s.owner == owner and s.target.device == device), None)

    def check_concurrency(self, subject, target, policy, confirmed_users):
        self.expire()
        users = frozenset(s.subject for s in self._active.values()
                          if s.target.device == target.device and s.subject != subject)
        if users and policy == "deny":
            raise PermissionError("Equipement occupe")
        if users and policy == "confirm" and users != frozenset(confirmed_users):
            raise ConcurrentSession(users)

    def register(self, owner, subject, target, close, *, policy="confirm", confirmed_users=()):
        if not owner or not subject or policy not in ("confirm", "deny", "allow"):
            raise ValueError("Contexte de session invalide")
        if self.existing(owner, target.device):
            raise ValueError("Console déjà ouverte")
        self.check_concurrency(subject, target, policy, confirmed_users)
        handle = token_urlsafe()
        self._active[handle] = _Session(owner, subject, target, self._clock(), close)
        return handle

    def _owned(self, owner, handle):
        self.expire()
        session = self._active.get(handle)
        if not session or session.owner != owner:
            raise PermissionError("Console indisponible")
        return session

    def require_attached(self, owner, handle):
        session = self._owned(owner, handle)
        if session.detached is not None:
            raise PermissionError("Console détachée")
        return session

    def user_input(self, owner, handle):
        session = self.require_attached(owner, handle)
        session.last_input = self._clock()

    def detach(self, owner, handle):
        session = self._owned(owner, handle)
        if session.target.elevated:
            self._remove(handle)
            return
        if session.detached is None:
            session.detached = self._clock()

    def resume(self, owner, handle, authorized_target):
        session = self._owned(owner, handle)
        if session.detached is None or session.target != authorized_target:
            raise PermissionError("Reprise refusée")
        # Replace the attachment identifier so stale sockets cannot send input.
        del self._active[handle]
        session.detached = None
        new_handle = token_urlsafe()
        self._active[new_handle] = session
        return new_handle
