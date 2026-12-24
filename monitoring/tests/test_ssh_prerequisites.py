"""Exercise package decisions without invoking a real package manager."""
import asyncio
from types import SimpleNamespace

import pytest

from monitoring.services.ssh_prerequisites import SudoRequired, check_prerequisites, sudo_only


PLAN = "Inst sudo (1.9.16p2-3+deb13u1 Debian:13 [amd64])\nConf sudo (1.9.16p2-3+deb13u1 Debian:13 [amd64])"


def test_native_before_any_package_operation():
    host = Host()
    host.missing.add("/usr/bin/su")
    assert asyncio.run(check_prerequisites(host, allow_package=True, confirmed=False, detect_native=True)) == "/bin/su"
    assert all(c.startswith("test -x ") for c in host.commands)
    with pytest.raises(ValueError):
        asyncio.run(check_prerequisites(host, allow_package=True, confirmed=True, detect_native=True))
    host.missing.remove("/usr/bin/sudo")
    with pytest.raises(ValueError):
        asyncio.run(check_prerequisites(host, allow_package=True, confirmed=False, detect_native=True))


class Host:
    def __init__(self):
        self.commands = []
        self.missing = {"/usr/bin/sudo", "/usr/sbin/visudo"}
        self.policy = "0 0"
        self.plan = PLAN
        self.refresh_error = False

    async def run(self, cmd, timeout):
        self.commands.append(cmd)
        code, output = 0, ""
        if cmd.startswith("test -x "):
            code = int(cmd[8:] in self.missing)
        elif "dpkg-query -W" in cmd:
            code = 1
        elif cmd.startswith("/usr/bin/python3 -I -c"):
            output = self.policy
        elif "--simulate" in cmd:
            output = self.plan
        elif cmd.endswith(" update"):
            code = int(self.refresh_error)
        elif "--assume-yes" in cmd:
            self.missing.clear()
        return SimpleNamespace(exit_status=code, stdout=output)


@pytest.mark.parametrize(("detail", "expected"), [
    ("Temporary failure resolving", "DNS"),
    ("Could not get lock /var/lib/apt/lists/lock", "occupé"),
    ("401  Unauthorized", "401/403"),
    ("NO_PUBKEY", "Signature"),
    ("Certificate verification failed", "TLS"),
    ("Network is unreachable", "passerelle"),
    ("404  Not Found", "introuvable"),
    ("unexpected", "non identifiée"),
])
def test_refresh_diagnostic_is_redacted(detail, expected):
    from monitoring.services.ssh_prerequisites import apt_refresh_error

    result = SimpleNamespace(stdout="https://login:secret@example.invalid", stderr=detail + " secret")
    message = apt_refresh_error(result, debian_only=True)
    assert expected in message and "debian.sources uniquement" in message
    assert "secret" not in message and "example.invalid" not in message


def test_confirmed_install_only_and_recheck():
    host = Host()
    with pytest.raises(SudoRequired):
        asyncio.run(check_prerequisites(host, allow_package=True, confirmed=False))
    assert not any(" update" in cmd or "install sudo" in cmd for cmd in host.commands)
    asyncio.run(check_prerequisites(host, allow_package=True, confirmed=True))
    installs = [cmd for cmd in host.commands if "--assume-yes" in cmd]
    assert len(installs) == 1 and installs[0].endswith("install sudo=1.9.16p2-3+deb13u1")
    assert "--no-remove" in installs[0] and "debian.sources" in installs[0]
    assert host.commands[-1] == "test -x /usr/sbin/visudo"
    host.commands.clear()
    asyncio.run(check_prerequisites(host, allow_package=True, confirmed=True))
    assert all(cmd.startswith("test -x ") for cmd in host.commands)


@pytest.mark.parametrize("extra", ["Inst other (1 repo)", "Remv kernel", "Conf other", "Purg package"])
def test_other_changes_block_install(extra):
    with pytest.raises(ValueError):
        sudo_only(PLAN + "\n" + extra)


@pytest.mark.parametrize("reason", ["denied", "group", "rules", "missing", "refresh", "dependency"])
def test_no_package_when_unsafe(reason):
    host = Host()
    if reason == "group":
        host.policy = "1 0"
    if reason == "rules":
        host.policy = "0 1"
    if reason == "missing":
        host.missing.add("/usr/bin/python3")
    if reason == "refresh":
        host.refresh_error = True
    if reason == "dependency":
        host.plan += "\nInst extra (1 repo)"
    with pytest.raises(ValueError):
        asyncio.run(check_prerequisites(host, allow_package=reason != "denied", confirmed=True))
    assert not any("--assume-yes" in cmd for cmd in host.commands)
    if reason not in ("refresh", "dependency"):
        assert not any(" update" in cmd for cmd in host.commands)
