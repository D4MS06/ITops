"""Offline Debian prerequisites. Catalog entries are untrusted until checked on the host."""

import asyncio
import json
import os
import re
import tempfile
from pathlib import Path
from contextlib import asynccontextmanager
from secrets import token_hex

import asyncssh

from monitoring.utils.app_paths import app_data_root

from scripts.linux.prepare_sudo_bundle import (
    KEYRINGS,
    MAX_UPLOAD,
    digest,
    read_parts,
    require,
    validate,
)

DETECT = """LC_ALL=C /usr/bin/python3 -I -c 'import json,subprocess,shlex
d={}
for line in open("/etc/os-release"):
 k,_,v=line.partition("=")
 if k in ("ID","VERSION_ID","VERSION_CODENAME"): d[k]=shlex.split(v)[0]
d["arch"]=subprocess.check_output(["/usr/bin/dpkg","--print-architecture"],text=True).strip()
print(json.dumps(d))'"""


async def identify(conn):
    result = await conn.run(DETECT, timeout=10)
    try:
        info = json.loads(result.stdout)
        values = [info[k] for k in ("ID", "VERSION_CODENAME", "arch", "VERSION_ID")]
        if result.exit_status or not all(
            re.fullmatch(r"[a-z0-9][a-z0-9.]{0,30}", v) for v in values
        ):
            raise ValueError
        return dict(zip(("distribution", "codename", "arch", "version"), values))
    except (ValueError, KeyError, TypeError, IndexError):
        raise ValueError(
            "Impossible d’identifier la distribution ou l’architecture Debian."
        ) from None


def folder():
    return app_data_root() / "offline-prerequisites"


def import_bundle(data):
    parts = read_parts(data)
    info = validate(parts, parts["InRelease"].decode())
    ident = digest(data)
    root = folder()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = "-".join(info[k] for k in ("distribution", "codename", "arch"))
    dest = root / (name + "-" + ident + ".zip")
    if not dest.exists() and len(list(root.glob("*.zip"))) >= 32:
        raise ValueError(
            "Catalogue plein. Archivez les anciens lots hors du catalogue."
        )
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as file:
        tmp = Path(file.name)
        file.write(data)
    try:
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dict(info, id=ident)


def catalog(target):
    prefix = "-".join(target[k] for k in ("distribution", "codename", "arch")) + "-"
    result = []
    for path in sorted(
        folder().glob(prefix + "*.zip"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        ident = path.stem[len(prefix) :]
        if re.fullmatch("[a-f0-9]{64}", ident):
            result.append(ident)
    return result


def read_bundle(ident, target):
    require(ident in catalog(target))
    prefix = "-".join(target[k] for k in ("distribution", "codename", "arch"))
    with (folder() / (prefix + "-" + ident + ".zip")).open("rb") as file:
        data = file.read(MAX_UPLOAD + 1)
    require(digest(data) == ident)
    return read_parts(data)


@asynccontextmanager
async def staged_file(conn, data, suffix):
    path = "/root/.itops-" + token_hex(16) + suffix
    async with conn.start_sftp_client() as sftp:
        flags = asyncssh.FXF_WRITE | asyncssh.FXF_CREAT | asyncssh.FXF_EXCL
        output = await sftp.open(
            path, flags, attrs=asyncssh.SFTPAttrs(permissions=0o600), encoding=None
        )
        try:
            async with output:
                await output.write(data)
            yield path
        finally:
            await sftp.remove(path)


async def install_offline(conn, ident, target):
    from monitoring.services.ssh_prerequisites import (
        INSTALL,
        check_existing_policy,
        sudo_only,
    )

    parts = await asyncio.to_thread(read_bundle, ident, target)
    ring = KEYRINGS.get(target["distribution"])
    require(ring)
    async with staged_file(conn, parts["InRelease"], ".asc") as signed:
        result = await conn.run(
            "LC_ALL=C /usr/bin/gpgv --keyring " + ring + " --output - " + signed,
            timeout=30,
        )
        if result.exit_status:
            raise ValueError(
                "Signature non validée. Vérifiez gpgv et le trousseau officiel de la cible."
            )
        info = await asyncio.to_thread(validate, parts, result.stdout, target)
    audit = await conn.run("LC_ALL=C /usr/bin/dpkg --audit", timeout=15)
    require(audit.exit_status == 0 and not audit.stdout.strip())
    async with staged_file(conn, parts["sudo.deb"], ".deb") as package:
        checksum = await conn.run("/usr/bin/sha256sum " + package, timeout=15)
        require(
            not checksum.exit_status
            and checksum.stdout.startswith(digest(parts["sudo.deb"]) + " ")
        )
        command = (
            "LC_ALL=C /usr/bin/apt-get --simulate --no-download -o Dir::Etc::sourcelist=/dev/null "
            "-o Dir::Etc::sourceparts=- " + INSTALL.removesuffix("sudo") + package
        )
        plan = await conn.run(command, timeout=30)
        if plan.exit_status:
            raise ValueError(
                "Simulation hors ligne impossible. Vérifiez les dépendances de sudo sur la cible."
            )
        require(sudo_only(plan.stdout) == info["package_version"])
        await check_existing_policy(conn)
        result = await conn.run(
            "LC_ALL=C DEBIAN_FRONTEND=noninteractive /usr/bin/dpkg --install "
            + package,
            timeout=150,
        )
        if result.exit_status:
            raise ValueError(
                "Installation locale de sudo interrompue. Vérifiez dpkg depuis la console de secours."
            )
