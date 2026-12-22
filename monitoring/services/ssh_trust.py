"""Initial SSH host trust. Never replace an enrolled identity on discovery."""
import base64
import re

import asyncssh


def normalize_fingerprint(value):
    """Accept an SHA256 fingerprint or the single-line PuTTY/OpenSSH display."""
    text = value.strip()
    if not text:
        return ""
    match = re.fullmatch(r"(?:(?:ssh-|ecdsa-)[\w@.-]+ +\d+ +|\d+ +)?SHA256:([a-zA-Z0-9+/]{43})=?(?: [^\r\n]*)?", text)
    if not match or text.count("SHA256:") != 1:
        raise ValueError("Empreinte SHA256 invalide. Copiez une seule empreinte vérifiée.")
    raw = match.group(1)
    if base64.b64encode(base64.b64decode(raw + "=")).decode().rstrip("=") != raw:
        raise ValueError("Empreinte SHA256 invalide.")
    return "SHA256:" + raw


def verify_identity(config, fingerprint):
    expected = config.get("reference", "")
    pinned = config.get("approved_key")
    if (expected and fingerprint != expected) or (
        pinned and asyncssh.import_public_key(pinned).get_fingerprint() != fingerprint
    ):
        raise ValueError("L’empreinte de l’hôte a changé. Connexion bloquée. Faites vérifier l’empreinte sur la console du serveur avant de modifier le coffre.")


def trust_settings(current, mode, reference, *, observed=""):
    if mode not in {"trusted", "manual", "tofu"}:
        raise ValueError("Mode SSH invalide.")
    reference = normalize_fingerprint(reference)
    if reference:
        if observed and normalize_fingerprint(observed) != reference:
            raise ValueError("La référence diffère de l’empreinte présentée. Connexion bloquée.")
        verify_identity(current, reference)
    old = current.get("reference", "")
    if old and reference != old:
        raise ValueError("La référence enregistrée ne peut pas être effacée ou remplacée.")
    return dict(mode=mode, reference=reference)


def needs_confirmation(config, fingerprint):
    verify_identity(config, fingerprint)
    mode = config.get("trust_mode", "trusted")
    return not (mode == "tofu" or (mode == "trusted" and config.get("reference")))
