"""Construct an offline sudo bundle using Python 3.11+ on a connected workstation."""

import hashlib
import io
import lzma
import re
import zipfile
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

MIB = 1024 * 1024
MAX_UPLOAD = 32 * MIB
PARTS = {"InRelease": MIB, "Packages.xz": 22 * MIB, "sudo.deb": 8 * MIB}
KEYRINGS = {
    "debian": "/usr/share/keyrings/debian-archive-keyring.gpg",
    "ubuntu": "/usr/share/keyrings/ubuntu-archive-keyring.gpg",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition):
    if not condition:
        raise ValueError("Lot sudo incomplet, incompatible ou altéré.")


def read_parts(data):
    require(0 < len(data) <= MAX_UPLOAD)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            require(sorted(archive.namelist()) == sorted(PARTS))
            parts = {}
            for entry in archive.infolist():
                require(
                    entry.compress_type == zipfile.ZIP_STORED
                    and not entry.flag_bits & 1
                )
                require(
                    0 < entry.file_size == entry.compress_size <= PARTS[entry.filename]
                )
                parts[entry.filename] = archive.read(entry)
            return parts
    except (zipfile.BadZipFile, RuntimeError, OSError, EOFError):
        raise ValueError("Archive ZIP sudo invalide.") from None


def index_record(index, arch):
    reader = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=128 * MIB)
    try:
        raw = reader.decompress(index, max_length=128 * MIB)
    except lzma.LZMAError:
        raise ValueError("Index XZ invalide.") from None
    require(reader.eof and not reader.unused_data)
    match = re.search(rb"(?m)^Package: sudo\n", raw)
    require(match)
    end = raw.find(b"\n\n", match.end())
    require(0 < end - match.end() < 65536)
    fields = dict(
        re.findall(r"(?m)^([A-Za-z0-9-]+): (.+)$", raw[match.start() : end].decode())
    )
    require(
        fields.get("Architecture") == arch
        and re.fullmatch(r"[a-zA-Z0-9.+:~-]+", fields.get("Version", ""))
    )
    return fields


def validate(parts, release, target=None):
    """Use only the plaintext emitted by gpgv for the final authorization."""

    def field(name):
        values = re.findall(r"(?m)^" + name + r": (.+)$", release)
        require(len(values) == 1)
        return values[0]

    distro = field("Origin").lower()
    codename = field("Codename")
    require(
        distro in KEYRINGS
        and re.fullmatch(r"[a-z]{2,30}(?:-security|-updates)?", codename)
    )
    codename = codename.removesuffix("-security").removesuffix("-updates")
    index = parts["Packages.xz"]
    checksum = digest(index)
    entries = re.findall(
        r"(?m)^ +([a-f0-9]{64}) +([0-9]+) +main/binary-([a-z0-9]+)/Packages\.xz$",
        release,
    )
    arch = next(
        (a for h, n, a in entries if n == str(len(index)) and h == checksum), None
    )
    require(arch)
    if target:
        require(
            (distro, codename, arch)
            == tuple(target[k] for k in ("distribution", "codename", "arch"))
        )
    now = datetime.now(timezone.utc)
    try:
        issued = parsedate_to_datetime(field("Date"))
        expiry = (
            parsedate_to_datetime(field("Valid-Until"))
            if "\nValid-Until:" in release
            else issued + timedelta(days=180)
        )
        valid = (
            now - timedelta(days=180) <= issued <= now + timedelta(minutes=10)
            and now < expiry
        )
    except (ValueError, TypeError, OverflowError):
        valid = False
    if not valid:
        raise ValueError(
            "Métadonnées expirées ou horloge incorrecte. Préparez un lot récent."
        )
    record = index_record(index, arch)
    package = parts["sudo.deb"]
    require(
        record.get("Size") == str(len(package))
        and record.get("SHA256") == digest(package)
    )
    return dict(
        distribution=distro,
        codename=codename,
        arch=arch,
        package_version=record["Version"],
    )


def build(distribution, codename, arch, source="security"):
    from urllib.request import urlopen

    require(re.fullmatch(r"[a-z]{2,30}", codename) and arch in {"amd64", "arm64"})
    require(distribution in KEYRINGS and source in {"base", "security", "updates"})
    suite = codename if source == "base" else codename + "-" + source
    if distribution == "debian":
        base = (
            "https://deb.debian.org/debian-security"
            if source == "security"
            else "https://deb.debian.org/debian"
        )
    elif arch == "arm64":
        base = "https://ports.ubuntu.com/ubuntu-ports"
    else:
        base = (
            "https://security.ubuntu.com/ubuntu"
            if source == "security"
            else "https://archive.ubuntu.com/ubuntu"
        )

    def fetch(path, part):
        limit = PARTS[part]
        with urlopen(base + "/" + path, timeout=60) as response:
            require(response.geturl().startswith("https://"))
            data = response.read(limit + 1)
            require(0 < len(data) <= limit)
            return data

    prefix = "dists/" + suite + "/"
    release = fetch(prefix + "InRelease", "InRelease")
    index = fetch(prefix + "main/binary-" + arch + "/Packages.xz", "Packages.xz")
    record = index_record(index, arch)
    filename = record.get("Filename", "")
    require(
        re.fullmatch(
            r"pool/(?:updates/)?main/s/sudo/sudo_[a-zA-Z0-9.+~%:-]+_" + arch + r"\.deb",
            filename,
        )
    )
    parts = {
        "InRelease": release,
        "Packages.xz": index,
        "sudo.deb": fetch(filename, "sudo.deb"),
    }
    validate(
        parts,
        release.decode(),
        dict(distribution=distribution, codename=codename, arch=arch),
    )
    name = f"sudo-{distribution}-{suite}-{arch}-{digest(parts['sudo.deb'])[:12]}.zip"
    with zipfile.ZipFile(name, "x", compression=zipfile.ZIP_STORED) as archive:
        for key, data in parts.items():
            archive.writestr(key, data)
    return name


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Préparer sudo sur un poste connecté. La cible vérifiera la signature avant installation."
    )
    parser.add_argument("distribution", choices=KEYRINGS)
    parser.add_argument(
        "codename", help="Nom de code Debian ou Ubuntu affiché par ITops"
    )
    parser.add_argument("arch", choices=["amd64", "arm64"])
    parser.add_argument(
        "--source", choices=["security", "updates", "base"], default="security"
    )
    try:
        print(build(**vars(parser.parse_args())))
    except (ValueError, OSError) as exc:
        parser.exit(
            1,
            f"Création impossible ({exc}). Vérifiez la distribution et la disponibilité de sudo dans la suite sélectionnée.\n",
        )
