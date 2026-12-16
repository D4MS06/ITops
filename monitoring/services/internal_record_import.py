"""Explicit field-to-field mappings for an import from the same inventory."""
import re
from collections import Counter

from monitoring.services.automation_engine import validate_conditional_rules
from monitoring.services.conditional_formatting import SENSITIVE_FIELD_KEY
from monitoring.services.custom_service_documents import document_record_label
from monitoring.services.custom_service_schema import validate_record_patch
from monitoring.services.custom_service_uniqueness import normalize_duplicate_value
from monitoring.services.tabular_mapping import normalize_column_mappings


def eligible_key(key):
    return (bool(key) and not SENSITIVE_FIELD_KEY.search(key)
            and key not in {"ad_object_guid", "agents_lies", "services_deduits"})


def import_fields(service):
    return {f["field_key"]: f for f in service.get("fields", [])
            if eligible_key(f.get("field_key"))
            and f.get("field_kind", "text") in {"text", "list", "date", "decimal", "gps", "ip", "url"}}


def explicit_mapping(sources, fields, mappings):
    pairs = {}
    for row in normalize_column_mappings(mappings):
        source, target = row["source_column"], row["target_field"]
        if target == "__ignore__":
            continue
        if source not in sources or target not in fields:
            raise ValueError("Champ source ou destination indisponible.")
        if target in pairs or source in pairs.values():
            raise ValueError("Chaque source et chaque destination ne peuvent être utilisées qu’une fois.")
        pairs[target] = source
    if set(pairs).intersection(pairs.values()):
        raise ValueError("Un champ source ne peut pas aussi servir de destination.")
    return pairs


def plan_record_import(service, records, payload, managed_fields, version, *, allow_legacy=False):
    fields = import_fields(service)
    labels = {key: field.get("label") or key for key, field in fields.items()}
    if allow_legacy:
        configured = {field.get("field_key") for field in service["fields"]}
        keys = set()
        for record in records:
            keys.update(record["values"])
        for key in sorted(keys - configured):
            if eligible_key(key) and re.fullmatch(r"[a-z][a-z0-9_]*", key):
                labels[key] = f"{key} (ancien champ)"
    pairs = explicit_mapping(labels, fields, payload.column_mappings)
    report = {"fields": labels, "targets": list(fields), "changes": [], "invalid": 0, "protected": 0,
              "empty": 0, "unchanged": 0, "updates": 0, "replacements": 0, "duplicates": 0}
    preview = {"detected_rows": len(records), "internal": report, "issues": []}
    updates = {}
    if not pairs:
        counts = Counter(key for record in records for key, value in record["values"].items()
                         if key in labels and value is not None and str(value).strip())
        report["filled"] = {key: counts[key] for key in labels}
        return preview, updates

    counters = {key: Counter() for key in pairs if fields[key].get("unique_value")
                or fields[key].get("field_kind") == "gps"}
    for key, counts in counters.items():
        for record in records:
            values = record["values"]
            value = normalize_duplicate_value(key, values.get(key))
            if value:
                counts[value] += 1

    label_service = {"fields": list(fields.values())}

    def display_label(record, number):
        return document_record_label(label_service, record) or f"Fiche n° {number}"

    for number, record in enumerate(records, start=1):
        values = record["values"]
        changes = {}
        protected = managed_fields(record)
        for target, source in pairs.items():
            raw = values.get(source)
            if raw is None or not str(raw).strip():
                report["empty"] += 1
            elif target in protected or (payload.fill_missing_values_only and str(values.get(target) or "").strip()):
                report["protected"] += 1
            else:
                changes[target] = raw
        if not changes:
            continue
        try:
            patch = validate_record_patch(fields=service["fields"], existing=values, changes=changes)
            errors = validate_conditional_rules(service.get("validation_rules") or [], {**values, **patch})
            if errors:
                raise ValueError(" ".join(errors))
            transitions = []
            for key, value in patch.items():
                if key not in counters:
                    continue
                new = normalize_duplicate_value(key, value)
                old = normalize_duplicate_value(key, values.get(key))
                if new == old:
                    continue
                if new and counters[key][new] and fields[key].get("unique_value"):
                    raise ValueError(f"Doublon sur le champ unique « {labels[key]} ».")
                transitions.append((key, old, new))
        except ValueError as exc:
            report["invalid"] += 1
            if len(preview["issues"]) < 20:
                preview["issues"].append(f"{display_label(record, number)} — {exc}")
            continue
        # Only valid rows participate in subsequent uniqueness checks.
        for key, old, new in transitions:
            if old:
                counters[key][old] -= 1
            if new:
                if counters[key][new]:
                    report["duplicates"] += 1
                counters[key][new] += 1
        for key, value in patch.items():
            before = str(values.get(key) or "")
            if before == value:
                report["unchanged"] += 1
                continue
            if before.strip():
                report["replacements"] += 1
            updates.setdefault(record["id"], {})[key] = value
            if len(report["changes"]) < 20:
                report["changes"].append([display_label(record, number), labels[key], before, value])
    report["updates"] = len(updates)
    if updates and not report["invalid"]:
        report["token"] = version(service, records, pairs, payload.fill_missing_values_only, updates)
    return preview, updates
