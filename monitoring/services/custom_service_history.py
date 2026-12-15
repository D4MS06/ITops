from __future__ import annotations


def build_field_history_events(
    *,
    fields: list[dict],
    old_values: dict[str, object] | None,
    new_values: dict[str, object] | None,
    force_fields: list[str] | None = None,
) -> list[dict[str, str]]:
    old_source = old_values if isinstance(old_values, dict) else {}
    new_source = new_values if isinstance(new_values, dict) else {}
    events: list[dict[str, str]] = []
    for field in list(fields or []):
        field_key = str((field or {}).get("field_key") or "").strip()
        forced = field_key in (force_fields or ())
        if not field_key or (not forced and not field.get("track_history")):
            continue
        old_value = str(old_source.get(field_key) or "")
        new_value = str(new_source.get(field_key) or "")
        if old_value == new_value and not forced:
            continue
        events.append(
            {
                "field_key": field_key,
                "old_value": old_value,
                "new_value": new_value,
            }
        )
    return events
