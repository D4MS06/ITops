import asyncio
from dataclasses import replace

import asyncssh
import pytest

from monitoring.config.settings_secrets import SettingsSecretsStore
from monitoring.services.ssh_terminal import load_signer, open_terminal, provision_key


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("NMP_SECRETS_MASTER_KEY", raising=False)
    return SettingsSecretsStore(keyring_impl=None, service_name="test", vault_directory=tmp_path)


def test_keys(store, tmp_path):
    binding = ("switch", "account", "user")
    old = provision_key(store, *binding)
    new = provision_key(store, *binding, algorithm="rsa-3072")
    assert new.reference != old.reference
    assert load_signer(store, new, *binding).get_algorithm() == "ssh-rsa"
    assert load_signer(store, old, *binding).get_fingerprint() == old.fingerprint
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"PRIVATE KEY" not in path.read_bytes()
    with pytest.raises(ValueError):
        load_signer(store, old, "other", *binding[1:])
    with pytest.raises(ValueError):
        load_signer(store, old, *binding[:2], "other")
    with pytest.raises(ValueError):
        load_signer(store, replace(old, fingerprint=new.fingerprint), *binding)
    with pytest.raises(ValueError, match="incohérente"):
        load_signer(store, replace(old, public_key=new.public_key), *binding)


def test_import(store):
    key = asyncssh.generate_private_key("ssh-ed25519")
    source = key.export_private_key(passphrase="temporary")
    record = provision_key(store, "d", "a", "u", source=source, passphrase="temporary")
    assert record.fingerprint == key.get_fingerprint()
    with pytest.raises(ValueError):
        provision_key(store, "d", "a", "u", source=source, passphrase="wrong")


def test_local_pty(store):
    host = asyncssh.generate_private_key("ssh-ed25519")
    binding = ("device", "account", "user")
    signer = load_signer(store, provision_key(store, *binding), *binding)

    class Server(asyncssh.SSHServer):
        def password_auth_supported(self):
            return True

        def validate_password(self, username, password):
            return username == "user" and password == "temporary"

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return username == "user" and key == signer.convert_to_public()

    async def echo(process):
        process.stdout.write(await process.stdin.readexactly(3))
        process.exit(0)

    async def run():
        async with asyncssh.listen("127.0.0.1", 0, server_factory=Server,
                                   server_host_keys=[host], process_factory=echo, encoding=None) as server:
            args = ("127.0.0.1", server.get_port(), "user")
            async with open_terminal(*args, host.export_public_key(), signer=signer) as shell:
                shell.stdin.write(b"\x1b[A")
                assert await shell.stdout.readexactly(3) == b"\x1b[A"
            async with open_terminal(*args, host.export_public_key(), password="temporary") as shell:
                shell.stdin.write(b"abc")
                assert await shell.stdout.readexactly(3) == b"abc"
            with pytest.raises(asyncssh.PermissionDenied):
                async with open_terminal(*args, host.export_public_key(), password="wrong"):
                    pytest.fail("incorrect password")
            with pytest.raises(asyncssh.HostKeyNotVerifiable):
                async with open_terminal(*args, signer.export_public_key(), signer=signer):
                    pytest.fail("untrusted host")

    asyncio.run(asyncio.wait_for(run(), 10))
