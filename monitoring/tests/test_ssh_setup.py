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
