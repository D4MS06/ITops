"""Exercise renewal against a local SFTP chroot with a disposable SSH host."""
import asyncio

import asyncssh
import pytest

from monitoring.config.settings_secrets import SettingsSecretsStore
from monitoring.services.ssh_accounts import verify_rotation, verify_retirement
from monitoring.services.ssh_terminal import provision_key


@pytest.mark.parametrize("initial", ["existing", "missing_directory", "missing_file"])
def test_rotation_preserves_existing_authorizations(tmp_path, monkeypatch, initial):
    monkeypatch.delenv("NMP_SECRETS_MASTER_KEY", raising=False)
    store = SettingsSecretsStore(keyring_impl=None, service_name="test", vault_directory=tmp_path / "vault")
    root = tmp_path / "remote"
    folder = root / ".ssh"
    root.mkdir(mode=0o700)
    if initial != "missing_directory":
        folder.mkdir(mode=0o700)
    path = folder / "authorized_keys"
    existing = ["# existing configuration"] if initial == "existing" else []
    if existing:
        path.write_bytes(existing[0].encode())
    host = asyncssh.generate_private_key("ssh-ed25519")
    account = dict(address="127.0.0.1", host_key=host.export_public_key().decode(), device_id="1",
                   login="operator", account_id="a", method="password", keys=[], linux_server=True)

    def generate():
        record = provision_key(store, "1", "a", "operator")
        return dict(id=record.reference, public_key=record.public_key, fingerprint=record.fingerprint)

    class Server(asyncssh.SSHServer):
        def password_auth_supported(self):
            return True

        def validate_password(self, username, password):
            return username == "operator" and password == "temporary"

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return username == "operator" and path.exists() and key.export_public_key().strip() in path.read_bytes().splitlines()

    class Files(asyncssh.SFTPServer):
        async def lstat(self, path):
            attrs = asyncssh.SFTPAttrs.from_local(super().lstat(path))
            attrs.permissions &= ~0o022
            return attrs

    async def shell(process):
        process.exit(0)

    async def run():
        async with asyncssh.listen("127.0.0.1", 0, server_factory=Server,
                                   server_host_keys=[host], process_factory=shell,
                                   sftp_factory=lambda chan: Files(chan, chroot=str(root))) as server:
            account["port"] = server.get_port()
            first = generate()
            with pytest.raises(asyncssh.PermissionDenied):
                await verify_rotation(account, first, store, False, "")
            await verify_rotation(account, first, store, True, "temporary")
            account.update(method="key", keys=[dict(first, state="active")], active_key=first["id"])
            second = generate()
            await verify_rotation(account, second, store, True, "")
            await verify_rotation(account, second, store, True, "")
            assert path.read_text().splitlines() == existing + [first["public_key"], second["public_key"]]

            account.update(keys=[dict(first, state="retired"), dict(second, state="active")],
                           active_key=second["id"])
            with pytest.raises(ValueError, match="toujours présente"):
                await verify_retirement(account, account["keys"][0], store)
            path.write_bytes((second["public_key"] + "\n").encode())
            await verify_retirement(account, account["keys"][0], store)

            from monitoring.services.ssh_withdrawal import clean_account
            other = asyncssh.generate_private_key("ssh-ed25519").export_public_key()
            if initial == "existing":
                path.write_bytes(other + path.read_bytes())
            pair = dict(login="operator", password="temporary")
            assert await clean_account(account, pair, store) is True
            if initial == "existing":
                assert path.read_bytes() == other
            else:
                assert not path.exists()
            with pytest.raises(asyncssh.PermissionDenied):
                await verify_rotation(account, second, store, False, "")
            await clean_account(account, pair, store)

    asyncio.run(asyncio.wait_for(run(), 15))



def test_withdrawal_preserves_unmanaged_lines_and_refuses_changed_key():
    from monitoring.services.ssh_withdrawal import without_keys
    key = "ssh-ed25519 example"
    existing = b"# comment\r\nssh-ed25519 foreign label\r\n"
    assert without_keys(existing + key.encode(), [key]) == existing
    with pytest.raises(ValueError):
        without_keys(b'restrict,pty ssh-ed25519 example modified\n', [key])


def test_withdrawal_refuses_cluster():
    from monitoring.services.ssh_withdrawal import check_pve

    class Cluster:
        async def lstat(self, path):
            assert path == "/etc/pve/corosync.conf"
            return object()

    with pytest.raises(ValueError, match="cluster"):
        asyncio.run(check_pve(Cluster()))


def test_retirement_on_shared_proxmox_is_read_only(monkeypatch):
    import stat
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from monitoring.services import ssh_accounts

    reads = []
    data = b"ssh-ed25519 old-key\n"

    class Sftp:
        async def lstat(self, path):
            mode = {".ssh": stat.S_IFDIR, ".ssh/authorized_keys": stat.S_IFLNK,
                    "/etc/pve/priv": stat.S_IFDIR}.get(path, stat.S_IFREG)
            return SimpleNamespace(permissions=mode, size=len(data))

        async def realpath(self, path):
            return "/root" if path == "." else ssh_accounts.PVE_KEYS

        @asynccontextmanager
        async def open(self, path, mode):
            assert (path, mode) == (ssh_accounts.PVE_KEYS, "rb")
            reads.append(path)
            yield self

        async def read(self, size):
            return data[:size]

    @asynccontextmanager
    async def sftp():
        yield Sftp()

    @asynccontextmanager
    async def connection(*args, **kwargs):
        yield SimpleNamespace(start_sftp_client=sftp)

    monkeypatch.setattr(ssh_accounts, "ssh_connection", connection)
    monkeypatch.setattr(ssh_accounts, "signer", lambda *args: object())
    account = dict(login="root", address="127.0.0.1", port=22, host_key="host",
                   active_key="new", keys=[dict(id="new", state="active")])
    old = dict(state="retired", public_key="ssh-ed25519 old-key")
    with pytest.raises(ValueError, match="toujours présente"):
        asyncio.run(verify_retirement(account, old, None))
    data = b"ssh-ed25519 new-key\n"
    asyncio.run(verify_retirement(account, old, None))
    assert len(reads) == 2


@pytest.mark.parametrize("state", ["removed", "revoked"])
def test_cannot_revoke_a_closed_key(state, monkeypatch):
    from types import SimpleNamespace
    from monitoring.services import ssh_accounts
    from monitoring.services.device_service import DeviceService
    from monitoring.api.app import _stable_version_token, _assert_version_token

    monkeypatch.setattr(ssh_accounts, "_secrets_store", lambda **kwargs: None)
    devices = SimpleNamespace(_access_slot=DeviceService._access_slot,
                              get_access_credentials=lambda **kwargs: {"login": "tech"})
    account = dict(dtype="switch", device_id="1", account_id="a", slot="access-ssh",
                   keys=[dict(id="k", state=state, verified="")])
    token = _stable_version_token(dict(account, login="tech"))
    manager = SimpleNamespace(ssh_inventory=lambda **kwargs: [account])
    command = SimpleNamespace(action="revoke", account_id="a", key_id="k", roles=[], days=365,
                              version_token=token)
    with pytest.raises(ValueError, match="déjà"):
        ssh_accounts.manage_account(manager, devices, {"dtype": "switch", "device_id": "1"},
                                    command, _stable_version_token, _assert_version_token)
