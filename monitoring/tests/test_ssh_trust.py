from types import SimpleNamespace

import asyncssh
import pytest

from monitoring.api.app import _stable_version_token, _assert_version_token
from monitoring.api.schemas import SSHSetupRequest
from monitoring.services import ssh_setup
from monitoring.services.ssh_trust import normalize_fingerprint, needs_confirmation, trust_settings


def test_putty_reference_and_fallback():
    fingerprint = asyncssh.generate_private_key("ssh-ed25519").get_fingerprint()
    assert normalize_fingerprint("ssh-ed25519 255 " + fingerprint) == fingerprint
    with pytest.raises(ValueError, match="diffère"):
        trust_settings({}, "trusted", fingerprint, observed=asyncssh.generate_private_key("ssh-ed25519").get_fingerprint())
    assert needs_confirmation({}, fingerprint)
    assert not needs_confirmation({"reference": fingerprint}, fingerprint)
    assert needs_confirmation({"trust_mode": "manual", "reference": fingerprint}, fingerprint)
    assert not needs_confirmation({"trust_mode": "tofu"}, fingerprint)
    for invalid in ("SHA256:short", "MD5:abc", fingerprint + "\n" + fingerprint):
        with pytest.raises(ValueError):
            normalize_fingerprint(invalid)


@pytest.mark.parametrize("mode", ["tofu", "trusted", "manual"])
def test_mode_cannot_weaken_pin(mode):
    host = asyncssh.generate_private_key("ssh-ed25519")
    wrong = asyncssh.generate_private_key("ssh-ed25519").get_fingerprint()
    for config in (dict(approved_key=host.export_public_key()), dict(reference=host.get_fingerprint())):
        with pytest.raises(ValueError):
            needs_confirmation(dict(config, trust_mode=mode), wrong)
        with pytest.raises(ValueError):
            trust_settings(config, mode, wrong)


def test_tofu_persists_even_when_authentication_fails(monkeypatch):
    cfg = dict(address="127.0.0.1", port=22, account_id=None, approved_key="", policy="confirm",
               eligible_roles=["tech"], trust_mode="tofu", reference="")
    host = asyncssh.generate_private_key("ssh-ed25519")
    attempts = []

    def config(update=None, trust_only=False, **kw):
        if update:
            assert trust_only
            cfg.update(reference=update(dict(cfg))["reference"])
        return dict(cfg)

    async def identity(*args):
        return host.export_public_key().decode().strip(), host.get_fingerprint()

    async def destination(*args):
        assert cfg["reference"] == host.get_fingerprint()
        attempts.append(True)
        raise PermissionError

    monkeypatch.setattr(ssh_setup, "host_identity", identity)
    monkeypatch.setattr(ssh_setup, "destination", destination)
    manager = SimpleNamespace(terminal_config=config, ssh_inventory=lambda **kw: [],
                              subject_module_grants=lambda **kw: {"tech": ["ssh_connect"]})
    devices = SimpleNamespace(get_access_credentials=lambda **kw: dict(login="operator", password="temporary"))

    def run():
        ssh_setup.prepare(manager, devices, "alice", dict(dtype="server", device_id="1"),
                          SSHSetupRequest(), _stable_version_token, _assert_version_token)

    with pytest.raises(PermissionError):
        run()
    host = asyncssh.generate_private_key("ssh-ed25519")
    with pytest.raises(ValueError, match="bloquée"):
        run()
    assert attempts == [True]
