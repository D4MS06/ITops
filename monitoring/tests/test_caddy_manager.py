from pathlib import Path

import pytest

from monitoring.services.caddy_manager import CaddyManager


def test_export_prefers_current_certificate(tmp_path, monkeypatch):
    manager = CaddyManager()
    manager._shared_root_cert_path = tmp_path / "shared.crt"
    current = tmp_path / "current.crt"
    shared = manager._shared_root_cert_path
    shared.write_bytes(b"old")
    current.write_bytes(b"new")
    monkeypatch.setattr(manager, "_root_certificate_source_candidates", lambda: [current])
    target = tmp_path / "export" / "root.crt"
    assert manager.export_root_certificate(target) == target
    assert target.read_bytes() == b"new"
    assert shared.read_bytes() == b"new"
    current.write_bytes(b"")
    assert manager.locate_root_certificate() == shared
    assert manager.export_root_certificate(target).read_bytes() == b"new"


def test_export_with_read_only_shared_cache(tmp_path, monkeypatch):
    manager = CaddyManager()
    manager._shared_root_cert_path = tmp_path / "shared.crt"
    manager._shared_root_cert_path.write_bytes(b"old")
    current = tmp_path / "current.crt"
    current.write_bytes(b"new")
    monkeypatch.setattr(manager, "_root_certificate_source_candidates", lambda: [current])

    def denied(*args):
        raise PermissionError

    monkeypatch.setattr(Path, "replace", denied)
    assert manager.export_root_certificate(tmp_path / "export.crt").read_bytes() == b"new"
    assert manager._shared_root_cert_path.read_bytes() == b"old"
    assert not list(tmp_path.glob("*.tmp"))


def test_export_missing_certificate(tmp_path, monkeypatch):
    manager = CaddyManager()
    manager._shared_root_cert_path = tmp_path / "shared.crt"
    monkeypatch.setattr(manager, "_root_certificate_source_candidates", lambda: [tmp_path / "missing"])
    target = tmp_path / "root.crt"
    with pytest.raises(FileNotFoundError):
        manager.export_root_certificate(target)
    assert not target.exists()


def test_export_permission_denied(tmp_path, monkeypatch):
    manager = CaddyManager()
    manager._shared_root_cert_path = tmp_path / "shared.crt"
    source = tmp_path / "root.crt"
    source.write_bytes(b"cert")
    monkeypatch.setattr(manager, "_root_certificate_source_candidates", lambda: [source])

    def denied(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(Path, "open", denied)
    with pytest.raises(PermissionError):
        manager.locate_root_certificate()
