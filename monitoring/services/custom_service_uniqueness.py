"""Shared enforcement of declared unique field values."""
import re
import unicodedata
from collections.abc import Iterable


def normalize_duplicate_value(field_key: str, value: object) -> str:
    normalized = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    normalized = " ".join(normalized.split())
    stable_key = re.sub(r"[^a-z0-9]", "", str(field_key or "").casefold())
    if any(token in stable_key for token in ("serial", "serie", "srie", "inventaire", "asset", "mac")):
        if re.fullmatch(r"\d+\.0+", normalized):
            normalized = normalized.split(".", 1)[0]
        normalized = re.sub(r"[\s._:-]", "", normalized)
    return normalized


def validate_unique_values(*, fields: list[dict], values: dict, records: Iterable[dict], record_id: str) -> None:
    candidates = []
    for field in fields:
        if not field.get("unique_value"):
            continue
        key = field["field_key"]
        value = normalize_duplicate_value(key, values.get(key))
        if value:
            candidates.append((key, field.get("label") or key, value))
    if not candidates:
        return
    for row in records:
        if str(row["id"]) == record_id:
            continue
        for key, label, value in candidates:
            if normalize_duplicate_value(key, row["values"].get(key)) == value:
                raise ValueError(f"Une fiche avec cette valeur existe déjà pour « {label} ». Modifiez la fiche existante.")
