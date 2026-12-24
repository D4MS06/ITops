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


def test_linux_installation_uses_pinned_sftp_and_verifies_key(store, tmp_path, monkeypatch):
    from pathlib import Path
    from monitoring.repositories.mariadb_ssh_repository import ConnectionBinding
    from monitoring.services import ssh_personal

    monkeypatch.setattr(ssh_personal, "_secrets_store", lambda **kw: store)
    enrollment = ssh_personal.new_key("server1", "itops-enroll")
    host = asyncssh.generate_private_key("ssh-ed25519")
    root = tmp_path / "root"
    root.mkdir()
    attempts = []
    installed = []

    class Lab(asyncssh.SSHServer):
        def password_auth_supported(self):
            return True

        def validate_password(self, username, password):
            return username == "root" and password == "temporary"

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return (username == "itops-enroll" and bool(installed) and
                    key.export_public_key().decode().strip() == enrollment.public_key)

    async def execute(process):
        if process.command.startswith("test -x "):
            process.exit(0)
            return
        parts = process.command.split()
        contents = (root / Path(parts[2]).name).read_bytes()
        attempts.append((parts, contents, await process.stdin.readline()))
        if len(attempts) == 1:
            process.exit(1)
            return
        installed.append(True)
        process.exit(0)

    async def run():
        async with asyncssh.listen("127.0.0.1", 0, server_factory=Lab, server_host_keys=[host],
                                   sftp_factory=lambda ch: asyncssh.SFTPServer(ch, chroot=str(tmp_path)),
                                   process_factory=execute) as server:
            binding = ConnectionBinding("itops-enroll", "personal", "127.0.0.1", server.get_port(),
                                        host.export_public_key().decode(), "confirm", "personal",
                                        enrollment.reference, enrollment.public_key, enrollment.fingerprint)
            with pytest.raises(ValueError, match="Installation refus"):
                await ssh_personal.install_enrollment(binding, "server1", "temporary")
            assert not list(root.iterdir())
            await ssh_personal.install_enrollment(replace(binding, can_elevate=True), "server1", "temporary")
            assert not list(root.iterdir())
            assert attempts[0][0][3:] == ["--install"]
            assert attempts[1][0][3:] == ["--install", "--allow-admin"]
            assert attempts[1][2] == enrollment.public_key + "\n"
            assert attempts[1][1] == (Path(__file__).parents[2] / "scripts" / "itops_ssh_linux.py").read_bytes().replace(
                b"\r\n", b"\n")

    asyncio.run(asyncio.wait_for(run(), 15))


@pytest.mark.parametrize("mode", ["password", "nopasswd", "denied", "retry", "su"])
def test_linux_sudo_channel(mode):
    import hashlib
    import shlex
    from monitoring.services.ssh_personal import _sudo_install

    host = asyncssh.generate_private_key("ssh-ed25519")
    source = b"installer fixture\n"
    public = "ssh-ed25519 public"
    password = "temporary!"
    commands = []
    received = []

    class Lab(asyncssh.SSHServer):
        def password_auth_supported(self):
            return True

        def validate_password(self, username, supplied):
            return username == "operator" and supplied == password

    async def execute(process):
        args = shlex.split(process.command)
        commands.append(args)
        prompt = b"Password: " if mode == "su" else args[args.index("-p") + 1].encode()
        if mode == "denied":
            process.stderr.write(b"not authorized")
            process.exit(1)
            return
        if mode != "nopasswd":
            process.stderr.write(prompt)
            received.append(await process.stdin.readline())
            if mode == "retry":
                process.stderr.write(prompt)
                await process.stdin.read()
                process.exit(1)
                return
        process.stdout.write(b"ITOPS-INSTALL-READY\n")
        received.append(await process.stdin.read())
        process.exit(0)

    async def run():
        from monitoring.services.ssh_terminal import ssh_connection
        async with asyncssh.listen("127.0.0.1", 0, server_factory=Lab, server_host_keys=[host],
                                   process_factory=execute, encoding=None) as server:
            async with ssh_connection("127.0.0.1", server.get_port(), "operator",
                                      host.export_public_key(), password=password) as conn:
                if mode in ("denied", "retry"):
                    with pytest.raises(ValueError, match="Sudo"):
                        await _sudo_install(conn, source, public, password, True)
                else:
                    result = await _sudo_install(conn, source, public, password, True,
                                                 su_path="/bin/su" if mode == "su" else "")
                    assert result.exit_status == 0

    asyncio.run(asyncio.wait_for(run(), 8))
    assert len(commands) == 1 and password not in " ".join(commands[0])
    if mode == "su":
        assert commands[0][2:6] == ["/bin/su", "-", "root", "-c"]
        assert "--standard-only" in commands[0][-1] and "--allow-admin" not in commands[0][-1]
        assert received == [password.encode() + b"\n", source + public.encode() + b"\n"]
        return
    assert commands[0][-4:] == [hashlib.sha256(source).hexdigest(), str(len(source)), "--install", "--allow-admin"]
    expected = [password.encode() + b"\n"] if mode in ("password", "retry") else []
    if mode in ("password", "nopasswd"):
        expected.append(source + public.encode() + b"\n")
    assert received == expected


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


def test_linux_repair_only_restores_known_files(tmp_path, monkeypatch):
    import stat
    from types import SimpleNamespace
    from scripts import itops_ssh_linux as helper

    path = tmp_path / "authorized_keys"
    expected = b"managed public key"
    changes = []
    info = SimpleNamespace(st_mode=stat.S_IFREG | 0o400, st_uid=0, st_nlink=1, st_size=len(expected))
    monkeypatch.setattr(helper, "safe_directory", lambda directory: None)
    monkeypatch.setattr(helper, "os", SimpleNamespace(
        fchmod=lambda fd, mode: None, chmod=lambda path, mode: changes.append((path, mode))))
    helper.fixed_file(path, expected)
    assert path.read_bytes() == expected
    original = type(path).lstat
    monkeypatch.setattr(type(path), "lstat", lambda p: info if p == path else original(p))
    with pytest.raises(ValueError):
        helper.fixed_file(path, b"different key")
    assert path.read_bytes() == expected and not changes
    info.st_nlink = 2
    with pytest.raises(ValueError):
        helper.fixed_file(path, expected)
    info.st_nlink = 1
    info.st_uid = 1000
    with pytest.raises(ValueError):
        helper.fixed_file(path, expected)
    info.st_uid = 0
    helper.fixed_file(path, expected)
    assert changes == [(path, 0o644)]


def test_withdraw_linux_login_keeps_user_data_and_unrecognized_keys(tmp_path, monkeypatch):
    from scripts import itops_ssh_linux as helper
    from monitoring.services.ssh_personal import login_for
    import sys
    from types import SimpleNamespace
    import os

    name = login_for("alice", "1", False)
    home = tmp_path / name
    folder = home / ".ssh"
    folder.mkdir(parents=True)
    work = home / "work"
    work.mkdir()
    data = work / "notes"
    data.write_bytes(b"keep")
    key = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
    path = folder / "authorized_keys"
    path.write_bytes(b"not managed")
    monkeypatch.setattr(helper, "ROOT", tmp_path)
    monkeypatch.setattr(helper, "safe_directory", lambda p: None)
    monkeypatch.setattr(helper, "managed_bytes", lambda p: p.read_bytes() if p.exists() else b"")
    user = SimpleNamespace(pw_uid=1001, pw_gid=1001, pw_gecos="ITops managed SSH",
                           pw_dir=str(home), pw_shell="/bin/bash")
    monkeypatch.setitem(sys.modules, "pwd", SimpleNamespace(getpwnam=lambda _: user))
    monkeypatch.setattr(os, "getgrouplist", lambda *args: [1001], raising=False)
    calls = []
    monkeypatch.setattr(helper.subprocess, "run", lambda cmd, check: calls.append(cmd))
    with pytest.raises(ValueError):
        helper.remove_managed_login(name, key)
    assert path.read_bytes() == b"not managed" and not calls
    path.write_bytes(helper.authorized_line(name, key, False))
    user.pw_gecos = "Installation account"
    with pytest.raises(ValueError):
        helper.remove_managed_login(name, key)
    assert path.exists() and not calls
    user.pw_gecos = "ITops managed SSH"
    with pytest.raises(OSError):
        helper.remove_managed_login(name, key)
    assert not path.exists() and data.read_bytes() == b"keep" and not calls
    data.unlink()
    helper.remove_managed_login(name, key)
    assert calls == [["/usr/sbin/userdel", name]] and not home.exists()


def test_standalone_proxmox_excludes_cluster_and_unknown_formats(tmp_path):
    from scripts.itops_ssh_linux import check_standalone
    import json
    members = tmp_path / ".members"
    for extra in ({"cluster": {}}, {"nodelist": {"node": {}}}, {"unknown": 1}):
        members.write_text(json.dumps(dict(nodename="node", version=1, **extra)))
        with pytest.raises(ValueError):
            check_standalone(tmp_path)
    members.write_text(json.dumps(dict(nodename="node", version=1)))
    check_standalone(tmp_path)
    (tmp_path / "corosync.conf").touch()
    with pytest.raises(ValueError):
        check_standalone(tmp_path)


def test_linux_managed_root_keys_preserve_foreign_lines(tmp_path, monkeypatch):
    from scripts import itops_ssh_linux as helper
    from monitoring.services.ssh_personal import login_for
    import os

    login = login_for("alice", "1", True)
    source = "192.0.2.1"
    key = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
    path = tmp_path / "authorized_keys"
    path.write_bytes(b"# foreign\n")
    monkeypatch.setattr(helper, "ROOT", tmp_path)
    monkeypatch.setattr(helper, "root_path", lambda: path)
    monkeypatch.setattr(helper, "safe_directory", lambda p: None)
    monkeypatch.setattr(os, "fchmod", lambda *args: None, raising=False)
    real_stat = type(path).lstat

    def fake_stat(p):
        from types import SimpleNamespace
        info = real_stat(p)
        return SimpleNamespace(st_mode=0o100600, st_uid=0, st_nlink=1, st_size=info.st_size)

    monkeypatch.setattr(type(path), "lstat", fake_stat)
    helper.enroll([login, key], True, source)
    helper.enroll([login, key], True, source)
    assert path.read_bytes().count(key.encode()) == 1
    assert b'from="192.0.2.1"' in path.read_bytes() and b"--native-admin" in path.read_bytes()
    with pytest.raises(ValueError):
        helper.enroll(["revoke", login, key], True, "192.0.2.2")
    assert key.encode() in path.read_bytes()
    helper.enroll(["revoke", login, key], True, source)
    helper.enroll(["revoke", login, key], True, source)
    assert path.read_bytes() == b"# foreign\n"
    with pytest.raises(ValueError):
        helper.enroll([login, key], True, source)


def test_cleanup_retries_offline_host_and_deletes_only_matching_private_key(tmp_path, monkeypatch):
    from monitoring.services import ssh_personal
    from monitoring.config.settings_secrets import SettingsSecretsStore, read_credential_fields
    from types import SimpleNamespace

    monkeypatch.delenv("NMP_SECRETS_MASTER_KEY", raising=False)
    store = SettingsSecretsStore(keyring_impl=None, service_name="test", vault_directory=tmp_path / "vault")
    monkeypatch.setattr(ssh_personal, "_secrets_store", lambda **kw: store)
    login = ssh_personal.login_for("alice", "1", True)
    record = ssh_personal.new_key("1", login)
    with pytest.raises(PermissionError):
        ssh_personal.remove_private_key(record.reference, "2", login, record.public_key)
    assert read_credential_fields(store, "ssh-key:" + record.reference)
    finished = []
    binding = SimpleNamespace()
    manager = SimpleNamespace(pending_ssh_key_removals=lambda: [
        (record.reference, "1", login, record.public_key, bool(finished), binding)],
        finish_ssh_key_removal=lambda key, remote: finished.append(remote))
    monkeypatch.setattr(ssh_personal, "enrollment_signer", lambda *args: object())
    attempts = []

    async def request(selected, signer, payload):
        assert selected is binding and payload == ["revoke", login, record.public_key]
        attempts.append(True)
        if len(attempts) == 1:
            raise TimeoutError

    monkeypatch.setattr(ssh_personal, "enrollment_request", request)
    asyncio.run(ssh_personal.clean_personal_keys(manager))
    assert not read_credential_fields(store, "ssh-key:" + record.reference)
    assert finished == [False]
    asyncio.run(ssh_personal.clean_personal_keys(manager))
    assert finished == [False, True]


def test_root_profile_uses_different_named_keys_and_requires_admin(monkeypatch, store):
    from contextlib import asynccontextmanager
    from dataclasses import replace
    from types import SimpleNamespace
    from monitoring.repositories.mariadb_ssh_repository import ConnectionBinding
    from monitoring.services import ssh_personal

    monkeypatch.setattr(ssh_personal, "_secrets_store", lambda **kw: store)
    keys = {}
    def personal_key(device, login, create):
        if (device, login) not in keys:
            keys[device, login] = create()
        return keys[device, login]

    manager = SimpleNamespace(ssh_personal_key=personal_key)
    record = ssh_personal.new_key("1", "itops-enroll")
    binding = ConnectionBinding("itops-enroll", "personal", "127.0.0.1", 22, "host", "allow",
                                "personal", record.reference, record.public_key, record.fingerprint,
                                can_elevate=True, root_keys=True)
    connections = []

    @asynccontextmanager
    async def connect(host, port, user, approved, *, signer):
        connections.append((user, signer.get_fingerprint()))
        async def run(command, input, timeout):
            assert command == "itops-enroll" and user == "root"
            return SimpleNamespace(exit_status=0, stdout="OK")
        yield SimpleNamespace(run=run)

    monkeypatch.setattr(ssh_personal, "ssh_connection", connect)
    async def run():
        for admin in (False, True):
            login = ssh_personal.login_for("alice", "1", admin)
            async with ssh_personal.personal_connection(manager, replace(binding, elevated=admin), "1", login):
                pass
            assert connections[-2] == ("root", record.fingerprint)
            assert connections[-1] == ("root" if admin else login, keys["1", login].fingerprint)
        assert connections[1][1] != connections[3][1]
        with pytest.raises(PermissionError):
            async with ssh_personal.personal_connection(
                    manager, replace(binding, elevated=True, can_elevate=False), "1", login):
                pytest.fail("unexpected elevated session")
        assert len(connections) == 4

    asyncio.run(run())


def test_linux_interactive_choices():
    from types import SimpleNamespace
    from monitoring.services.ssh_terminal import linux_elevation_command, ElevationUnavailable

    class Host:
        probe = SimpleNamespace(exit_status=0, stderr="")

        async def run(self, cmd, timeout):
            if cmd.startswith("test -x "):
                return SimpleNamespace(exit_status=int(cmd[8:] not in available))
            assert cmd.startswith("LC_ALL=C /usr/bin/sudo -n -l ")
            return self.probe

    host = Host()
    available = set()
    with pytest.raises(ElevationUnavailable):
        asyncio.run(linux_elevation_command(host, "test"))
    available.add("/bin/su")
    method, command = asyncio.run(linux_elevation_command(host, "test"))
    assert method == "su" and command.startswith("/bin/su - root -c ")
    assert command.index("id -u") < command.index("ITOPS-ROOT-test")
    available.add("/usr/bin/sudo")
    assert asyncio.run(linux_elevation_command(host, "test"))[0] == "sudo"
    host.probe = SimpleNamespace(exit_status=1, stderr="sudo: a password is required")
    assert asyncio.run(linux_elevation_command(host, "test"))[0] == "sudo"
    host.probe = SimpleNamespace(exit_status=1, stderr="")
    assert asyncio.run(linux_elevation_command(host, "test"))[0] == "su"
    available.remove("/bin/su")
    assert asyncio.run(linux_elevation_command(host, "test"))[0] == "sudo"


def test_linux_enrollment_validates_logins_and_public_keys():
    from monitoring.services.ssh_personal import login_for
    from scripts.itops_ssh_linux import authorized_line

    user = login_for("alice@example.org", "1", False)
    admin = login_for("alice@example.org", "1", True)
    assert len(user) <= 32 and user != admin and user != login_for("alice@example.org", "2", False)
    key = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode().strip()
    from monitoring.services.ssh_personal import collection_login
    collection = collection_login("alice@example.org", "1")
    forced = authorized_line(collection, key, True)
    assert forced.replace(b"\\", b"/").startswith(b'restrict,command="/usr/bin/sudo -n /usr/local/sbin/itops-account --collect" ')
    assert b"pty" not in forced.split(b"ssh-ed25519")[0] and b"--admin" not in forced
    with pytest.raises(ValueError):
        authorized_line(collection, key, False)
    assert b"sudo" not in authorized_line(user, key, True)
    assert b"--admin" in authorized_line(admin, key, True)
    assert b"--enroll" in authorized_line("itops-enroll", key, False)
    with pytest.raises(ValueError):
        authorized_line(admin, key, False)
    for login in ("root", "admin", "../root", "ia-root"):
        with pytest.raises(ValueError):
            authorized_line(login, key, True)
    with pytest.raises(ValueError):
        authorized_line(user, key + "\n" + key, True)
