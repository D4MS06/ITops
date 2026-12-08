"""Exercise the shared installer without installing packages or touching production assets."""
import base64
import hashlib
from io import BytesIO
import json
from pathlib import Path
import shutil
import tarfile

import pytest

from scripts.install_runtime_assets import ensure_assets, current


PROJECT = Path(__file__).resolve().parents[2]
VERSION = "1.147.0"


def archive_bytes(*, omit="", extra=None):
    files = {"package/Build/Cesium/Cesium.js":b"window.Cesium={};",
             "package/Build/Cesium/Widgets/widgets.css":b".cesium {}",
             "package/Build/Cesium/Workers/test.js":b"worker",
             "package/Build/Cesium/Assets/test.json":b"{}",
             "package/Build/Cesium/ThirdParty/test.wasm":b"\x00asm",
             "package/LICENSE.md":b"Apache-2.0"}
    output = BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, content in files.items():
            if name == omit:
                continue
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, BytesIO(content))
        if extra is not None:
            archive.addfile(extra, BytesIO(b""))
    return output.getvalue()


def manifest(root, archive, version=VERSION):
    spec = {"version":version,"url":f"https://registry.npmjs.org/cesium/-/cesium-{version}.tgz",
            "integrity":"sha512-"+base64.b64encode(hashlib.sha512(archive).digest()).decode()}
    (root / "deployment").mkdir(exist_ok=True)
    (root / "deployment/runtime-assets.json").write_text(json.dumps({"cesium":spec}),encoding="utf-8")
    return spec


def offline(*args, **kwargs):
    raise AssertionError("A validated installation or cache must not use the network")


def test_install_and_recheck_are_idempotent_and_keep_all_runtime_resources(tmp_path):
    archive = archive_bytes()
    spec = manifest(tmp_path, archive)
    calls = []
    def download(request, **kwargs):
        calls.append(request.full_url)
        return BytesIO(archive)
    assert ensure_assets(tmp_path,opener=download)["status"] == "installed"
    target = tmp_path / "monitoring/web/assets/cesium" / VERSION
    assert (target / "ThirdParty/test.wasm").read_bytes() == b"\x00asm"
    assert (target / "LICENSE.md").read_text() == "Apache-2.0"
    assert current(target,spec)
    assert ensure_assets(tmp_path,check=True,opener=offline)["status"] == "verified"
    assert ensure_assets(tmp_path,opener=offline)["status"] == "verified"
    assert calls == [spec["url"]]


@pytest.mark.parametrize("missing", ["Workers/test.js","Widgets/widgets.css","LICENSE.md"])
def test_incomplete_installation_is_detected_and_repaired_from_verified_cache(tmp_path, missing):
    archive = archive_bytes()
    manifest(tmp_path,archive)
    ensure_assets(tmp_path,opener=lambda *args,**kwargs:BytesIO(archive))
    target = tmp_path / "monitoring/web/assets/cesium" / VERSION
    (target / missing).unlink()
    with pytest.raises(ValueError,match="absent ou incomplet"):
        ensure_assets(tmp_path,check=True,opener=offline)
    assert ensure_assets(tmp_path,opener=offline)["status"] == "installed"
    assert (target / missing).is_file()


def test_corrupt_content_is_repaired_and_version_change_keeps_old_assets(tmp_path):
    archive = archive_bytes()
    manifest(tmp_path,archive)
    ensure_assets(tmp_path,opener=lambda *args,**kwargs:BytesIO(archive))
    previous = tmp_path / "monitoring/web/assets/cesium" / VERSION
    (previous / "Cesium.js").write_text("corrupt",encoding="utf-8")
    assert ensure_assets(tmp_path,opener=offline)["status"] == "installed"
    assert (previous / "Cesium.js").read_bytes() == b"window.Cesium={};"
    manifest(tmp_path,archive,version="1.148.0")
    assert ensure_assets(tmp_path,opener=lambda *args,**kwargs:BytesIO(archive))["cesium"] == "1.148.0"
    assert (previous / "Cesium.js").is_file()


def test_bad_download_never_replaces_existing_assets(tmp_path):
    archive = archive_bytes()
    manifest(tmp_path,archive)
    ensure_assets(tmp_path,opener=lambda *args,**kwargs:BytesIO(archive))
    target = tmp_path / "monitoring/web/assets/cesium" / VERSION
    (target / "Cesium.js").write_text("previous",encoding="utf-8")
    cached = tmp_path / ".cache/cesium" / f"cesium-{VERSION}.tgz"
    cached.unlink()
    with pytest.raises(ValueError,match="SHA-512"):
        ensure_assets(tmp_path,opener=lambda *args,**kwargs:BytesIO(b"bad download"))
    assert (target / "Cesium.js").read_text() == "previous"
    assert not cached.exists()


@pytest.mark.parametrize("kind", ["traversal","symlink","incomplete","truncated"])
def test_invalid_archives_are_rejected_without_writing_outside_the_target(tmp_path, kind):
    extra = tarfile.TarInfo("package/Build/Cesium/../../escaped") if kind == "traversal" else None
    if kind == "symlink":
        extra = tarfile.TarInfo("package/Build/Cesium/Workers/link")
        extra.type = tarfile.SYMTYPE
        extra.linkname = "/outside"
    archive = (b"truncated" if kind == "truncated" else
               archive_bytes(extra=extra,omit="package/LICENSE.md" if kind == "incomplete" else ""))
    manifest(tmp_path,archive)
    with pytest.raises((ValueError,tarfile.TarError)):
        ensure_assets(tmp_path,opener=lambda *args,**kwargs:BytesIO(archive))
    assert not (tmp_path / "monitoring/web/assets/cesium" / VERSION).exists()
    assert not list(tmp_path.rglob("escaped"))


def test_check_missing_assets_is_read_only(tmp_path):
    manifest(tmp_path,archive_bytes())
    with pytest.raises(ValueError):
        ensure_assets(tmp_path,check=True,opener=offline)
    assert not (tmp_path / ".cache").exists()
    assert not (tmp_path / "monitoring").exists()


def test_failed_replacement_restores_the_previous_directory(tmp_path, monkeypatch):
    archive = archive_bytes()
    manifest(tmp_path,archive)
    ensure_assets(tmp_path,opener=lambda *args,**kwargs:BytesIO(archive))
    target = tmp_path / "monitoring/web/assets/cesium" / VERSION
    (target / "Cesium.js").write_text("previous",encoding="utf-8")
    rename = Path.rename
    def fail_install(path, destination):
        if path.name == "payload":
            raise OSError("replacement denied")
        return rename(path,destination)
    monkeypatch.setattr(Path,"rename",fail_install)
    with pytest.raises(OSError,match="replacement denied"):
        ensure_assets(tmp_path,opener=offline)
    assert (target / "Cesium.js").read_text() == "previous"


def test_browser_and_installer_use_the_same_pinned_cesium():
    spec = json.loads((PROJECT / "deployment/runtime-assets.json").read_text(encoding="utf-8"))["cesium"]
    browser = (PROJECT / "monitoring/web/shared_cartography.js").read_text(encoding="utf-8")
    assert f'assets/cesium/{spec["version"]}/' in browser


def test_real_cached_distribution_can_be_installed_offline(tmp_path):
    cached = PROJECT / ".cache/cesium" / f"cesium-{VERSION}.tgz"
    if not cached.is_file():
        pytest.skip("real npm archive not cached locally")
    (tmp_path / "deployment").mkdir()
    shutil.copyfile(PROJECT / "deployment/runtime-assets.json", tmp_path / "deployment/runtime-assets.json")
    destination = tmp_path / ".cache/cesium" / cached.name
    destination.parent.mkdir(parents=True)
    shutil.copyfile(cached,destination)
    assert ensure_assets(tmp_path,opener=offline)["status"] == "installed"
    assert ensure_assets(tmp_path,check=True,opener=offline)["status"] == "verified"
