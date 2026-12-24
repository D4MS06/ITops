"""Generate SMB units in isolation, including on development hosts without systemd."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace


def test_smb_network_dependencies_on_create_and_update(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[2] / "scripts/linux/itops_storage_helper.py"
    spec = importlib.util.spec_from_file_location("storage_helper", script)
    helper = importlib.util.module_from_spec(spec)
    user = SimpleNamespace(pw_uid=1000, pw_gid=1000)
    with monkeypatch.context() as imports:
        imports.setitem(sys.modules, "pwd", SimpleNamespace(getpwnam=lambda _: user))
        spec.loader.exec_module(helper)

    helper.MOUNT_ROOT = helper.SYSTEMD_DIR = tmp_path
    helper.os = SimpleNamespace(chown=lambda *_: None)
    helper._write_credentials = lambda **_: tmp_path / "credentials"
    helper._systemd_mount_unit_name = lambda _: "data.mount"
    helper._run = lambda _: None
    helper._probe_path = lambda *args, **kwargs: True
    payload = dict(target_id="data", mount_path=str(tmp_path / "data"))
    for share in ("initial", "updated"):
        result = helper.ensure_smb_mount(dict(payload, remote_path="//nas/" + share))
        mount = (tmp_path / result["unit"]).read_text(encoding="utf-8").splitlines()
        auto = tmp_path / result["automount_unit"]
        assert "After=network-online.target" in mount
        assert "Wants=network-online.target" in mount
        assert "What=//nas/" + share in mount
        content = auto.read_text(encoding="utf-8")
        assert "network-online.target" not in content
        assert "[Automount]" in content and "TimeoutIdleSec=60" in content
        if share == "initial":
            # Simulate the legacy file before changing the share.
            auto.write_text("[Unit]\nAfter=network-online.target\n", encoding="utf-8")
