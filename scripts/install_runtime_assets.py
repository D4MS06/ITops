"""Install pinned browser dependencies on Windows and Linux, without npm."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tarfile
import tempfile
from urllib.request import Request, urlopen


REQUIRED_FILES = ("Cesium.js", "Widgets/widgets.css", "LICENSE.md")
REQUIRED_DIRS = ("Assets", "ThirdParty", "Widgets", "Workers")
RECEIPT = ".itops-integrity.json"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def contained(base: Path, relative: str) -> Path:
    parts = PurePosixPath(relative)
    if parts.is_absolute() or ".." in parts.parts or "\\" in relative or ":" in relative:
        raise ValueError("Chemin de ressource invalide.")
    target = base.joinpath(*parts.parts)
    if not target.resolve().is_relative_to(base.resolve()):
        raise ValueError("Une ressource sort du dossier d'installation.")
    return target


def complete(directory: Path) -> bool:
    return (all((directory / name).is_file() and (directory / name).stat().st_size for name in REQUIRED_FILES)
            and all((directory / name).is_dir() and any(path.is_file() for path in (directory / name).rglob("*"))
                    for name in REQUIRED_DIRS))


def current(directory: Path, spec: dict) -> bool:
    try:
        receipt = json.loads((directory / RECEIPT).read_text(encoding="utf-8"))
        return (receipt["source"] == spec and complete(directory) and bool(receipt["files"])
                and all(contained(directory, name).is_file() and sha256(contained(directory, name)) == checksum
                        for name, checksum in receipt["files"].items())
                and all(name in receipt["files"] for name in REQUIRED_FILES))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def verified_archive(path: Path, integrity: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        digest = base64.b64encode(hashlib.file_digest(stream, "sha512").digest()).decode("ascii")
    return integrity == "sha512-" + digest


def download_archive(cache: Path, spec: dict, *, opener=urlopen) -> None:
    if verified_archive(cache, spec["integrity"]):
        return
    cache.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="download-", dir=cache.parent) as temp:
        downloaded = Path(temp) / "cesium.tgz"
        request = Request(spec["url"], headers={"User-Agent":"ITops-runtime-installer"})
        with opener(request, timeout=60) as response, downloaded.open("wb") as output:
            total = 0
            while chunk := response.read(1024 * 1024):
                total += len(chunk)
                if total > 128 * 1024 * 1024:
                    raise ValueError("Archive Cesium trop volumineuse.")
                output.write(chunk)
        if not verified_archive(downloaded, spec["integrity"]):
            raise ValueError("Empreinte SHA-512 Cesium incorrecte ; installation annulee.")
        downloaded.replace(cache)


def extract_archive(archive: Path, destination: Path) -> None:
    prefix = "package/Build/Cesium/"
    with tarfile.open(archive, "r:gz") as package:
        for member in package:
            relative = ("LICENSE.md" if member.name == "package/LICENSE.md" else
                        member.name[len(prefix):] if member.name.startswith(prefix) else "")
            if not relative:
                continue
            target = contained(destination, relative)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not member.isfile():
                raise ValueError("Lien ou fichier special interdit dans l'archive Cesium.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.extractfile(member) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)
            target.chmod(0o644)
    if not complete(destination):
        raise ValueError("Distribution Cesium incomplete (script, widgets, workers, assets ou licence manquants).")


def ensure_assets(root: Path, *, check: bool = False, opener=urlopen) -> dict:
    root = root.resolve()
    spec = json.loads((root / "deployment/runtime-assets.json").read_text(encoding="utf-8"))["cesium"]
    version = spec["version"]
    if (not re.fullmatch(r"\d+\.\d+\.\d+", version)
            or spec["url"] != f"https://registry.npmjs.org/cesium/-/cesium-{version}.tgz"
            or not re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", spec["integrity"])):
        raise ValueError("Manifeste Cesium invalide.")
    target = contained(root, f"monitoring/web/assets/cesium/{version}")
    if current(target, spec):
        return {"cesium":version, "status":"verified"}
    if check:
        raise ValueError(f"Cesium {version} absent ou incomplet. Relancez l'installation des dependances.")
    archive = contained(root, f".cache/cesium/cesium-{version}.tgz")
    download_archive(archive, spec, opener=opener)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.parent.chmod(0o755)
    with tempfile.TemporaryDirectory(prefix=".cesium-install-", dir=target.parent) as temp:
        staging = Path(temp) / "payload"
        staging.mkdir()
        extract_archive(archive, staging)
        receipt = {"source":spec, "files":{path.relative_to(staging).as_posix():sha256(path)
                   for path in staging.rglob("*") if path.is_file()}}
        (staging / RECEIPT).write_text(json.dumps(receipt, sort_keys=True), encoding="utf-8")
        # Readable by the service account, even with a restrictive root umask.
        for directory in [staging, *[path for path in staging.rglob("*") if path.is_dir()]]:
            directory.chmod(0o755)
        (staging / RECEIPT).chmod(0o644)
        previous = Path(temp) / "previous"
        if target.exists():
            target.rename(previous)
        try:
            staging.rename(target)
        except OSError:
            if previous.exists():
                previous.rename(target)
            raise
    return {"cesium":version, "status":"installed"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--check", action="store_true", help="Verify local files without downloading or writing.")
    args = parser.parse_args()
    try:
        print(json.dumps(ensure_assets(args.root, check=args.check)))
        return 0
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError) as exc:
        print(f"Installation des ressources web impossible : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
