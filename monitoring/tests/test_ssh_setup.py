import asyncio
import stat
from types import SimpleNamespace

import asyncssh
import pytest

from monitoring.api.schemas import SSHSetupRequest
from monitoring.services import ssh_setup
from monitoring.services.ssh_accounts import PVE_KEYS, append_public_key, key_destination


def test_host_identity_before_authentication():
    attempts = []

    class Server(asyncssh.SSHServer):
        def begin_auth(self, username):
            attempts.append(username)
            return True

    async def run():
        key = asyncssh.generate_private_key("ssh-ed25519")
        async with asyncssh.listen("127.0.0.1", 0, server_factory=Server, server_host_keys=[key]) as server:
            public, fingerprint = await ssh_setup.host_identity("127.0.0.1", server.get_port())
            assert fingerprint == key.get_fingerprint()
            assert public == key.export_public_key().decode().strip()
            assert not attempts

    asyncio.run(run())


def test_setup_approval_bound_to_host_and_role(monkeypatch):
    from monitoring.api.app import _stable_version_token, _assert_version_token

    config = dict(address="127.0.0.1", port=22, account_id=None, approved_key="", policy="confirm",
                  eligible_roles=["tech", "outsider"])
    manager = SimpleNamespace(terminal_config=lambda **kw: config, ssh_inventory=lambda **kw: [],
                              subject_module_grants=lambda **kw: {"tech": ["ssh_connect"]})
    credentials = dict(login="user", password="temporary")
    devices = SimpleNamespace(get_access_credentials=lambda **kw: credentials)

    def prepare(**kw):
        return ssh_setup.prepare(manager, devices, "alice", dict(dtype="server", device_id="1"),
                                 SSHSetupRequest(**kw), _stable_version_token, _assert_version_token)

    async def discover(*args):
        return "public", "fingerprint"

    monkeypatch.setattr(ssh_setup, "host_identity", discover)
    config["inherited"] = {"tech": "deny"}
    with pytest.raises(PermissionError):
        prepare()
    config.pop("inherited")
    assert prepare(preview_progress=True) == {"step": "preparing", "initial": True}
    challenge = prepare()
    assert challenge["step"] == "trust" and challenge["roles"] == ["tech"]
    assert challenge["mode_version"] == _stable_version_token(config)
    config["trust_configured"] = True
    assert prepare()["mode_version"] is None
    config.pop("trust_configured")
    config["trust_mode"] = "manual"
    assert prepare()["mode_version"] is None
    config.pop("trust_mode")
    assert "temporary" not in repr(challenge)
    config["address"] = "127.0.0.2"
    with pytest.raises(ValueError):
        prepare(trust=challenge["token"])
    credentials.clear()
    credentials.update(login="", password="")
    assert prepare()["step"] == "credentials"
    config["eligible_roles"] = ["outsider"]
    with pytest.raises(PermissionError):
        prepare()


def test_new_restricted_host_pins_without_saving_credentials(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from monitoring.api.app import _stable_version_token, _assert_version_token

    cfg = dict(address="192.0.2.1", port=22, policy="deny", account_id=None,
               host_enabled=False, approved_key="", scope={"os": "ProxmoxVE"})
    writes = []

    def config(update=None, **kw):
        if update:
            writes.append(update(cfg))
        return cfg

    manager = SimpleNamespace(terminal_config=config, ssh_inventory=lambda **kw: [])
    identity = AsyncMock(return_value=("key", "fingerprint"))
    monkeypatch.setattr(ssh_setup, "host_identity", identity)

    def prepare(mode, token=""):
        request = SSHSetupRequest(restricted_setup=True, enrollment=mode, scope=token)
        return ssh_setup.prepare(manager, None, "alice", dict(dtype="server", device_id="1"),
                                 request, _stable_version_token, _assert_version_token)

    preview = prepare("preview")
    assert not writes and preview["step"] == "trust"
    identity.return_value = ("other", "changed")
    with pytest.raises(HTTPException):
        prepare("install", preview["token"])
    assert not writes
    identity.return_value = ("key", "fingerprint")
    assert prepare("install", preview["token"])["step"] == "pinned"
    assert writes == [dict(approved_key="key", roles=[], enabled=True, policy="deny", port=22, personal_only=True)]


def test_personal_install_uses_server_config_and_current_grant(monkeypatch):
    from fastapi import HTTPException
    from monitoring.api.app import _stable_version_token, _assert_version_token
    from monitoring.services import ssh_personal

    target = dict(dtype="server", device_id="1")
    from dataclasses import replace
    from monitoring.repositories.mariadb_ssh_repository import ConnectionBinding
    binding = ConnectionBinding("itops-enroll", "personal", "127.0.0.1", 22, "host", "allow",
                                "personal", "key", "public", "fingerprint", can_elevate=True)
    config = dict(host_enabled=True, scope={"os": "Linux"}, approved_key="host",
                  address=binding.address, port=22, enrollment_key="public")
    manager = SimpleNamespace(terminal_config=lambda **kw: config, resolve_ssh_binding=lambda **kw: binding)
    devices = SimpleNamespace(get_access_credentials=lambda **kw: dict(login="root", password="stored"))
    manager.save_ssh_linux_profile = lambda *args: None
    calls = []

    async def install(selected, device_id, password, *, login, install_sudo):
        calls.append((selected, device_id, password, login))

    verified = []

    async def verify(repository, selected, device_id, subject):
        verified.append((device_id, subject))

    monkeypatch.setattr(ssh_personal, "verify_enrollment", verify)
    monkeypatch.setattr(ssh_personal, "install_enrollment", install)

    def prepare(**kw):
        return ssh_setup.prepare(manager, devices, "alice", target, SSHSetupRequest(**kw),
                                 _stable_version_token, _assert_version_token)

    preview = prepare(enrollment="preview")
    assert preview["allow_admin"] and "stored" not in repr(preview) and not calls
    binding = replace(binding, can_elevate=False)
    with pytest.raises(HTTPException) as conflict:
        prepare(enrollment="install", scope=preview["token"])
    assert conflict.value.status_code == 409 and not calls
    binding = replace(binding, can_elevate=True)
    assert prepare(enrollment="install", scope=preview["token"])["method"] == "personal"
    assert calls == [(binding, "1", "stored", "root")]
    with pytest.raises(HTTPException) as conflict:
        prepare(enrollment="install", scope=preview["token"], install_sudo=True)
    assert conflict.value.status_code == 409
    from monitoring.services.ssh_prerequisites import SudoRequired

    async def need_sudo(*args, install_sudo, **kw):
        if not install_sudo:
            raise SudoRequired

    with monkeypatch.context() as override:
        override.setattr(ssh_personal, "install_enrollment", need_sudo)
        challenge = prepare(enrollment="install", scope=preview["token"])
        assert challenge["step"] == "sudo_required" and challenge["token"] != preview["token"]
        assert prepare(enrollment="install", scope=challenge["token"], install_sudo=True)["method"] == "personal"
    assert verified.pop() == ("1", "alice")
    devices.get_access_credentials = lambda **kw: dict(login="operator", password="stored")
    with pytest.raises(HTTPException):
        prepare(enrollment="install", scope=preview["token"])
    preview = prepare(enrollment="preview")
    assert preview["sudo"] and preview["login"] == "operator"
    with pytest.raises(PermissionError):
        prepare(enrollment="install", scope=challenge["token"], install_sudo=True)
    prepare(enrollment="install", scope=preview["token"])
    assert calls[-1] == (binding, "1", "stored", "operator")
    assert verified == [("1", "alice"), ("1", "alice")]
    users = ["alice", "bob"]
    events = []
    manager.ssh_personal_subjects = lambda **kw: list(users)
    manager.ssh_personal_key = lambda device, name, create: SimpleNamespace(public_key="pub")
    manager.save_ssh_linux_profile = lambda *args: events.append(args[-2])

    async def native_install(*args, native=None, **kw):
        if not native:
            raise ssh_personal.NativeRequired("/bin/su")
        assert set(native[1]) == {ssh_personal.login_for(u, "1", False) for u in users}
        assert native[2] == "linux"
        events.append("installed")

    monkeypatch.setattr(ssh_personal, "install_enrollment", native_install)
    challenge = prepare(enrollment="install", scope=prepare(enrollment="preview")["token"])
    assert challenge["step"] == "native" and challenge["users"] == users and not events
    params = dict(enrollment="install", native_accounts=True, su_path="/bin/su", scope=challenge["token"])
    with pytest.raises(PermissionError):
        prepare(**params)
    users.pop()
    with pytest.raises(HTTPException):
        prepare(**params, password="linux")
    assert not events
    users.append("bob")
    assert prepare(**params, password="linux")["step"] == "ready"
    assert events == ["installed", "/bin/su"]
    devices.get_access_credentials = lambda **kw: dict(login="root", password="stored")
    manager.save_ssh_linux_profile = lambda *args: events.append(args[-1])
    async def install_root(*args, root_keys=False, native=None, **kw):
        if not native:
            raise ssh_personal.NativeRequired("/bin/su")
        assert root_keys and not native[1]
        events.append("root")

    monkeypatch.setattr(ssh_personal, "install_enrollment", install_root)
    challenge = prepare(enrollment="install", scope=prepare(enrollment="preview")["token"])
    params.update(root_keys=True, scope=challenge["token"])
    with pytest.raises(HTTPException):
        prepare(**params)
    params["scope"] = challenge["root_token"]
    assert prepare(**params)["step"] == "ready"
    assert events[-2:] == ["root", True]
    from contextlib import asynccontextmanager
    from unittest.mock import AsyncMock

    async def limited_install(selected, device_id, password, **kwargs):
        assert kwargs["restricted"] and password == "ephemeral" and kwargs["login"] == "installer"

    @asynccontextmanager
    async def probe(repo, selected, device, login):
        assert login.startswith("ic-") and not selected.su_path
        yield SimpleNamespace(run=AsyncMock(return_value=SimpleNamespace(
            exit_status=0, stdout='"ITops-collection-v1"')))

    monkeypatch.setattr(ssh_personal, "install_enrollment", limited_install)
    monkeypatch.setattr(ssh_personal, "personal_connection", probe)
    binding = replace(binding, su_path="/bin/su", root_keys=False)
    options = dict(restricted_setup=True, login="installer")
    scope = prepare(enrollment="preview", **options)["token"]
    with pytest.raises(ValueError):
        prepare(enrollment="install", scope=scope, **options)
    with pytest.raises(HTTPException):
        prepare(enrollment="install", scope=scope, restricted_setup=True, login="root", password="ephemeral")
    assert prepare(enrollment="install", scope=scope, password="ephemeral", **options)["step"] == "ready"
    config["host_enabled"] = False
    with pytest.raises(PermissionError):
        prepare(enrollment="preview")


@pytest.mark.parametrize("unsafe", ["home", "directory", "link", "denied", "collision"])
def test_linux_creation_refuses_unsafe_paths(unsafe):
    from monitoring.services.ssh_accounts import prepare_key_files

    class Files:
        async def lstat(self, path):
            if path == ".":
                return SimpleNamespace(permissions=stat.S_IFDIR | (0o777 if unsafe == "home" else 0o700))
            if path == ".ssh":
                if unsafe == "denied":
                    raise asyncssh.SFTPPermissionDenied("denied")
                return SimpleNamespace(permissions=stat.S_IFDIR | (0o777 if unsafe == "directory" else 0o700))
            if unsafe == "link":
                return SimpleNamespace(permissions=stat.S_IFLNK)
            raise asyncssh.SFTPNoSuchFile("absent")

        def open(self, path, flags, *, attrs, encoding):
            assert unsafe == "collision" and path == ".ssh/authorized_keys"
            assert flags & asyncssh.FXF_EXCL and not flags & asyncssh.FXF_TRUNC
            assert attrs.permissions == 0o600
            raise asyncssh.SFTPFileAlreadyExists("concurrent creation")

    with pytest.raises((ValueError, asyncssh.SFTPPermissionDenied, asyncssh.SFTPFileAlreadyExists)):
        asyncio.run(prepare_key_files(Files(), "operator"))


def test_shared_proxmox_path_requires_separate_consent():
    class FakeSftp:
        writes = 0
        target = PVE_KEYS

        async def lstat(self, path):
            mode = {".ssh": stat.S_IFDIR, ".ssh/authorized_keys": stat.S_IFLNK,
                    "/etc/pve/.members": stat.S_IFREG, "/etc/pve/priv": stat.S_IFDIR}
            return SimpleNamespace(permissions=mode.get(path, stat.S_IFREG), size=0)

        async def realpath(self, path):
            return "/root" if path == "." else self.target

        def open(self, *args, **kwargs):
            self.writes += 1
            raise AssertionError("Unexpected file access")

    async def run():
        sftp = FakeSftp()
        assert await key_destination(sftp, "root") == "shared"
        assert await key_destination(sftp, "user") == "manual"
        with pytest.raises(ValueError):
            await append_public_key(sftp, "ssh-ed25519 test")
        sftp.target = "/other"
        assert await key_destination(sftp, "root") == "manual"
        with pytest.raises(ValueError):
            await append_public_key(sftp, "ssh-ed25519 test", shared_path=True)
        assert not sftp.writes

    asyncio.run(run())


def test_unsupported_host_is_not_offered_for_pinning(monkeypatch):
    async def discover(*args, **kwargs):
        return SimpleNamespace(get_algorithm=lambda: "unsupported")

    monkeypatch.setattr(asyncssh, "get_server_host_key", discover)
    with pytest.raises(ValueError, match="non pris en charge"):
        asyncio.run(ssh_setup.host_identity("127.0.0.1", 22))
