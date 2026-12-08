"""Address validation shared by mail templates, settings and SMTP delivery."""
from __future__ import annotations

import re


def normalize_email_address(value: str) -> str:
    address = str(value or "").strip().lower()
    if len(address) > 254 or not re.fullmatch(r"[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+", address):
        raise ValueError("Adresse e-mail invalide.")
    return address


def normalize_email_addresses(value: str) -> list[str]:
    raw = str(value or "")
    if len(raw) > 2000 or any(char in raw for char in "\r\n"):
        raise ValueError("Liste d'adresses e-mail invalide.")
    addresses = list(dict.fromkeys(normalize_email_address(part) for part in re.split(r"[,;]", raw) if part.strip()))
    if len(", ".join(addresses)) > 2000:
        raise ValueError("Liste d'adresses e-mail trop longue apres normalisation.")
    return addresses
