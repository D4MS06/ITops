"""Export the public Caddy root certificate for authenticated web clients."""

import os
from pathlib import Path
from uuid import uuid4


class CaddyManager:
    _shared_root_cert_path = Path("/var/lib/itops/caddy/certs/root.crt") if os.name == "posix" else None

    def _root_certificate_source_candidates(self) -> list[Path]:
        if os.name == "nt":
            # A local developer can run Caddy under their own account.
            appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
            return [appdata / "Caddy/pki/authorities/local/root.crt"]
        return [
            Path("/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt"),
            Path("/var/lib/caddy/pki/authorities/local/root.crt"),
            Path("/root/.local/share/caddy/pki/authorities/local/root.crt"),
            Path.home() / ".local/share/caddy/pki/authorities/local/root.crt",
        ]

    def locate_root_certificate(self) -> Path:
        denied = False
        candidates = self._root_certificate_source_candidates()
        if self._shared_root_cert_path is not None:
            candidates = [*candidates, self._shared_root_cert_path]
        for candidate in candidates:
            try:
                if candidate.is_file():
                    with candidate.open("rb") as handle:
                        if handle.read(1):
                            return candidate
            except PermissionError:
                denied = True
        if denied:
            raise PermissionError("Le service ITops ne peut pas lire le certificat racine Caddy.")
        raise FileNotFoundError("Aucun certificat racine Caddy disponible.")

    def export_root_certificate(self, destination: Path) -> Path:
        source = self.locate_root_certificate()
        data = source.read_bytes()
        shared = self._shared_root_cert_path
        if data and shared is not None and source != shared:
            # A read-only service account must still be able to export the current certificate.
            temporary = shared.with_name(f".root-{uuid4().hex}.tmp")
            try:
                shared.parent.mkdir(parents=True, exist_ok=True)
                temporary.write_bytes(data)
                temporary.replace(shared)
            except OSError:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        return destination
