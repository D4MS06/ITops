import asyncio
import io
import lzma
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.utils import format_datetime
from types import SimpleNamespace

import pytest

from monitoring.services import ssh_offline as offline
from scripts.linux.prepare_sudo_bundle import build, digest, validate


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(offline, "folder", lambda: tmp_path / "catalog")
    package = b"fixture"
    index = lzma.compress(
        f"""Package: sudo
Version: 1.9.16
Architecture: amd64
Size: {len(package)}
SHA256: {digest(package)}
Filename: pool/updates/main/s/sudo/sudo_1.9.16_amd64.deb

""".encode()
    )
    release = f"""Origin: Debian
Codename: trixie-security
Date: {format_datetime(datetime.now(timezone.utc))}
SHA256:
 {digest(index)} {len(index)} main/binary-amd64/Packages.xz
"""

    def fetch(url, timeout):
        data = (
            release.encode()
            if url.endswith("InRelease")
            else index
            if url.endswith(".xz")
            else package
        )
        stream = io.BytesIO(data)
        stream.geturl = lambda: url
        return stream

    monkeypatch.setattr("urllib.request.urlopen", fetch)
    path = tmp_path / build("debian", "trixie", "amd64")
    info = offline.import_bundle(path.read_bytes())
    assert info == offline.import_bundle(path.read_bytes())
    assert offline.catalog(info) == [info["id"]]
    return info, release, offline.read_bundle(info["id"], info)


def test_integrity(bundle):
    info, release, parts = bundle
    validate(parts, release.replace("-security", "-updates"), info)
    with pytest.raises(ValueError):
        validate(parts, release, dict(info, arch="arm64"))
    with pytest.raises(ValueError):
        validate(parts, release + "Valid-Until: Mon, 01 Jan 2001 00:00:00 UTC\n")
    for key in ("sudo.deb", "Packages.xz"):
        with pytest.raises(ValueError):
            validate({**parts, key: b"tampered"}, release)


@pytest.mark.parametrize("failure", ["signature", "dependency", "checksum", None])
def test_install(bundle, failure, monkeypatch):
    info, release, parts = bundle
    active = []
    calls = []

    @asynccontextmanager
    async def stage(conn, data, suffix):
        active.append(suffix)
        try:
            yield "/root/test" + suffix
        finally:
            active.pop()

    async def run(command, timeout):
        calls.append(command)
        out = ""
        if "gpgv" in command:
            return SimpleNamespace(
                exit_status=int(failure == "signature"), stdout=release
            )
        if "sha256sum" in command:
            out = (
                "bad" if failure == "checksum" else digest(parts["sudo.deb"]) + "  test"
            )
        if "--simulate" in command:
            assert "--no-download" in command
            out = "Inst sudo (1.9.16 local)\nConf sudo (1.9.16 local)"
            if failure == "dependency":
                out += "\nInst extra"
        if "python3" in command:
            out = "0 0"
        return SimpleNamespace(exit_status=0, stdout=out)

    monkeypatch.setattr(offline, "staged_file", stage)
    operation = offline.install_offline(SimpleNamespace(run=run), info["id"], info)
    if failure:
        with pytest.raises(ValueError):
            asyncio.run(operation)
    else:
        asyncio.run(operation)
    assert not active
    assert not any("apt-get update" in cmd for cmd in calls)
    assert sum("dpkg --install" in cmd for cmd in calls) == int(not failure)
