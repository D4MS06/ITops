"""Aggregate diagnostics and on-demand record details for authorized readers."""
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import groupby
from threading import Lock

from monitoring.services.cartography import normalize_gps
from monitoring.services.custom_service_uniqueness import normalize_duplicate_value
from monitoring.services.custom_service_documents import document_record_label
from monitoring.services.internal_record_import import eligible_key
from monitoring.storage.database_maintenance import duplicate_inputs, inspect_database, maintenance_rows


_running = Lock()


class AuditBusy(Exception):
    pass


def run_audit(manager):
    if not _running.acquire(blocking=False):
        raise AuditBusy
    try:
        audit = DatabaseAudit()
        inspect_database(manager, audit)
        return audit.report()
    finally:
        _running.release()


def legacy_key(key):
    return eligible_key(key) and bool(re.fullmatch(r"[a-z][a-z0-9_]{0,190}", key))


def gps(value):
    try:
        return normalize_gps(value)
    except ValueError:
        return ""


def maintenance_record_version(row):
    return hashlib.sha256(json.dumps(row, default=str).encode()).hexdigest()


def legacy_duplicates(field, inputs):
    """Compare within one inventory, keeping a stable survivor in each exact group."""
    fields, config, rows, unique, protected, metadata = inputs
    if not legacy_key(field) or field in {key.casefold() for key in fields}:
        return {}
    groups = defaultdict(list)
    decisions = {}
    protected = protected or field.casefold() in str(config).casefold()
    comparable_fields = {k for k in fields if eligible_key(k)}
    for key, raw, _, sync, _ in rows:
        values = record_values(raw)
        if values is None:
            continue
        old = has_value(values.get(field))
        if old:
            decisions[key] = ("Conservée · aucun doublon confirmé", None)
        populated = {k for k in comparable_fields if type(values.get(k)) in (str, int, float)
                     and has_value(values[k])}
        identity = not populated.isdisjoint(unique)
        if not identity and len(populated) < 3:
            continue
        # Without a declared identity even the obsolete value must match.
        comparable = dict(values)
        if identity:
            comparable.pop(field, None)
        signature = hashlib.sha256(json.dumps(comparable, sort_keys=True).encode()).digest()
        created, dependent = metadata.get(key, ("", True))
        blocked = (protected or dependent or sync
                   or any(not eligible_key(k) and has_value(v) for k, v in values.items()))
        groups[signature].append((old, created, key, blocked, json.dumps(values.get(field), sort_keys=True)))
    for group in groups.values():
        if len(group) < 2:
            continue
        current = [r for r in group if not r[0]]
        ambiguous = len(current) > 1 or (not current and len({r[4] for r in group}) > 1)
        keeper = max(group, key=lambda r: (not r[0], bool(r[3]), r[1], r[2]))[2]
        for old, _, key, blocked, _ in group:
            if not old:
                continue
            if ambiguous:
                decisions[key] = ("Conservée · correspondance ambiguë", None)
            elif blocked:
                decisions[key] = ("Conservée · dépendance ou protection", None)
            elif key == keeper:
                decisions[key] = ("Conservée · fiche de référence", None)
            else:
                decisions[key] = ("Doublon · mise à la corbeille proposée", keeper)
    return decisions


def affected_records(manager, service, *, kind, field, target=""):
    """Read fresh labels only for the selected inventory. Keep sensitive data server-side."""
    code = service["code"]
    fields = {f["field_key"]: f for f in service["fields"] if eligible_key(f["field_key"])}
    column = fields.get(field)
    if not fields or kind not in {"missing", "duplicate", "invalid", "empty", "different", "same", "legacy"}:
        return []
    if kind == "legacy":
        if column or not legacy_key(field):
            return []
    elif kind in {"empty", "different", "same"}:
        if (fields.get(target, {}).get("field_kind") != "gps" or target == field
                or not (column or legacy_key(field))):
            return []
    elif not column or (kind == "duplicate" and not column.get("unique_value")):
        return []
    elif kind == "invalid" and column.get("field_kind") != "gps":
        return []

    display = {"fields": list(fields.values())}
    result = []
    groups = defaultdict(list)
    inputs = duplicate_inputs(manager, code) if kind == "legacy" else maintenance_rows(manager, code)
    comparisons = legacy_duplicates(field, inputs) if kind == "legacy" else {}
    labels = {}
    if comparisons:
        comparison_version = maintenance_record_version(inputs)
        for index, (key, raw, *_) in enumerate(inputs[2], 1):
            name = document_record_label(display, {"values": record_values(raw) or {}, "id": key})
            labels[key] = f"{name or 'Fiche'} · n° {index}"
    for number, row in enumerate(inputs[2], 1):
        record_id, raw = row[:2]
        values = record_values(raw)
        if values is None:
            continue
        value = values.get(field)
        filled = has_value(value)
        if kind == "duplicate":
            normalized = normalize_duplicate_value(field, value) if filled else ""
            if not normalized:
                continue
        elif kind == "missing":
            if filled:
                continue
        elif kind == "invalid":
            if not filled or gps(value):
                continue
        elif kind == "legacy":
            if not filled:
                continue
        elif position_comparison(gps(value), gps(values.get(target)), values.get(target)) != kind:
            continue
        record = {"values": values, "id": record_id}
        label = labels.get(record_id) or document_record_label(display, record) or f"Fiche n° {number}"
        item = {"id": record_id, "label": label, "record_version": maintenance_record_version(row),
                "value": str(value) if column and column.get("show_in_list", True) and filled else ""}
        if kind == "legacy":
            reason, keeper = comparisons.get(record_id, ("Conservée", None))
            item.update(comparison_version=comparison_version if comparisons else "", treatment=reason, eligible=bool(keeper),
                        keeper=labels.get(keeper, ""))
        if kind == "duplicate":
            groups[normalized].append(item)
        else:
            result.append(item)
    if kind == "duplicate":
        return [row for group in groups.values() if len(group) > 1 for row in group]
    return result


def record_values(raw):
    try:
        values = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return values if isinstance(values, dict) else None


def has_value(value):
    return value is not None and bool(str(value).strip())


def position_comparison(old, current, raw):
    if not old:
        return None
    if old == current:
        return "same"
    return "different" if has_value(raw) else "empty"


class DatabaseAudit:
    def __init__(self):
        self.modules = {}
        self.fields = defaultdict(dict)
        self.results = []
        self.sizes = []
        self.stats = Counter(records=0, links=0, external_links=0, invalid_records=0)

    def finding(self, area, scope, title, count, advice, level="review", action=None, records=None):
        if count:
            self.results.append(dict(area=area, scope=scope, title=title, count=int(count),
                                     advice=advice, level=level, action=action, records=records))

    def tables(self, rows):
        for name, data, indexes, primary in rows:
            self.sizes.append(dict(name=name, data=int(data), indexes=int(indexes)))
            if not primary:
                self.finding("MariaDB", name, "Table sans clé primaire", 1,
                             "Vérifier la clé métier et les index uniques avant toute modification du schéma.")

    def indexes(self, rows):
        signatures = defaultdict(list)
        for (table, name), parts in groupby(rows, key=lambda row: row[:2]):
            columns = tuple(part[2:] for part in parts)
            if all(column[0] for column in columns):
                signatures[table, columns].append(name)
        for (table, _), names in signatures.items():
            if len(names) > 1:
                self.finding("MariaDB", table, "Index de même définition · " + ", ".join(names),
                             len(names) - 1, "Comparer les plans de requêtes, les clés étrangères et les usages explicites de ces index avant de consolider les index non uniques.")

    def schema(self, modules, fields):
        self.modules = modules
        for code, key, label, kind, required, unique in fields:
            if eligible_key(key):
                self.fields[code][key] = (label, kind, required, unique)

    def history(self, count):
        self.finding("Historique", "Base", "Événements sans fiche actuelle", count,
                     "Vérifier les suppressions passées et la durée de conservation. Ces traces peuvent être légitimes.", "info")

    def orphan_indexes(self, count):
        self.finding("Recherche", "Base", "Entrées d’index sans fiche", count,
                     "Contrôler les suppressions et reconstruire les entrées concernées après sauvegarde.",
                     action={"kind": "orphan_indexes"})

    def relations(self, rows, external):
        for source, target, total, left, right, either in rows:
            self.stats["links"] += total
            if source is None:
                self.finding("Relations", "Base", "Liens sans définition", total,
                             "Retrouver la définition de relation dans une sauvegarde.", "error")
                continue
            skip_left, skip_right = external(source), external(target)
            if skip_left or skip_right:
                self.stats["external_links"] += total
            if skip_left and skip_right:
                continue
            missing = right if skip_left else left if skip_right else either
            self.finding("Relations", f"{source} → {target}", "Liens sans fiche locale", missing,
                         "Une fiche locale manque ou appartient à un autre module. Si elle doit être conservée, "
                         "vérifiez les migrations et restaurez-la depuis une sauvegarde avant de relancer l’audit. "
                         "Sinon, retirez les liens obsolètes. Les fiches et les comptes sont conservés.", "error",
                         action=dict(kind="orphan_links", module=source, target=target),
                         records=dict(kind="orphan_links", module=source, target=target, field=""))

    def records(self, rows):
        for code, records in groupby(rows, key=lambda row: row[0]):
            self._inventory(code, records)

    def _inventory(self, code, records):
        scope = f"{self.modules.get(code, code)} ({code})"
        fields = self.fields[code]
        positions = [key for key, (_, kind, _, _) in fields.items() if kind == "gps"]
        totals, filled, invalid, duplicates, legacy = (Counter() for _ in range(5))
        empty_legacy = Counter()
        seen = defaultdict(set)
        matches = defaultdict(Counter)
        for _, raw, indexed in records:
            self.stats["records"] += 1
            if indexed != code:
                totals["index"] += 1
            values = record_values(raw)
            if values is None:
                totals["broken"] += 1
                self.stats["invalid_records"] += 1
                continue
            totals["valid"] += 1
            current = {key: gps(values.get(key)) for key in positions}
            for key, value in values.items():
                if not has_value(value):
                    if key not in fields and legacy_key(key):
                        empty_legacy[key] += 1
                    continue
                if key not in fields:
                    if not legacy_key(key):
                        continue
                    legacy[key] += 1
                else:
                    filled[key] += 1
                    if key in current and not current[key]:
                        invalid[key] += 1
                    if fields[key][3]:
                        normalized = normalize_duplicate_value(key, value)
                        if normalized and normalized in seen[key]:
                            duplicates[key] += 1
                        seen[key].add(normalized)
                if positions and key not in current and "," in str(value):
                    old = gps(value)
                    if old:
                        for target, position in current.items():
                            outcome = position_comparison(old, position, values.get(target))
                            matches[key, target][outcome] += 1

        def selector(kind, field, target=""):
            if code in self.modules:
                return dict(module=code, kind=kind, field=field, target=target)

        add = self.finding
        if code not in self.modules:
            add("Modules", code, "Fiches sans module", totals["valid"] + totals["broken"],
                "Retrouver la configuration du module avant toute migration.", "error")
        add("Modules", scope, "Contenu JSON illisible", totals["broken"],
            "Comparer ces fiches à la dernière sauvegarde valide avant restauration.", "error")
        add("Recherche", scope, "Index absent ou associé à un autre module", totals["index"],
            "Réindexer les fiches concernées pour les rendre accessibles dans la recherche.",
            action={"kind": "reindex", "module": code} if code in self.modules else None)
        for key, count in empty_legacy.items():
            add("Modules", scope, f"Ancien champ vide · {key}", count,
                "Retirer uniquement les clés vides hors configuration. Les valeurs renseignées sont conservées.", "info",
                action={"kind": "empty_legacy", "module": code, "source": key} if code in self.modules else None)
        for key, count in legacy.items():
            add("Modules", scope, f"Champ hors configuration · {key}", count,
                "Comparaison avec les fiches actives de ce module. Les fiches sans doublon confirmé restent dans "
                "l’inventaire. Utilisez l’import interne pour reprendre une ancienne valeur.",
                action=dict(kind="legacy_duplicates", module=code, source=key) if code in self.modules else None,
                records=selector("legacy", key))
        for key, (label, kind, required, _) in fields.items():
            name = f"{label} ({key})"
            if required:
                add("Modules", scope, f"Champ obligatoire vide · {name}", totals["valid"] - filled[key],
                    "Compléter les fiches ou revoir le caractère obligatoire du champ.", "error", records=selector("missing", key))
            elif not filled[key]:
                add("Modules", scope, f"Champ entièrement vide · {name}", totals["valid"],
                    "Vérifier les imports, activités et automatisations avant d’envisager son retrait.", "info", records=selector("missing", key))
            add("Modules", scope, f"Valeurs uniques répétées · {name}", duplicates[key],
                "Examiner les doublons dans l’inventaire. Le compteur exclut la première occurrence.", "error",
                records=selector("duplicate", key))
            if kind == "gps":
                add("Cartographie", scope, f"Position invalide · {name}", invalid[key],
                    "Corriger les coordonnées en respectant le format latitude, longitude.", "error", records=selector("invalid", key))
                if not required and filled[key]:
                    add("Cartographie", scope, f"Position manquante · {name}", totals["valid"] - filled[key],
                        "Compléter les coordonnées pour faire apparaître ces fiches sur la carte.", records=selector("missing", key))
        for (source, target), counts in matches.items():
            pair = f"{source} → {target}"
            add("Cartographie", scope, f"Coordonnées équivalentes · {pair}", counts["same"],
                "Les positions normalisées coïncident. Vérifier le rôle du champ source et ses dépendances avant tout nettoyage.", "info",
                action={"kind": "legacy_gps", "module": code, "source": source, "target": target}
                if source not in fields and code in self.modules else None,
                records=selector("same", source, target))
            add("Cartographie", scope, f"Coordonnées récupérables · {pair}", counts["empty"],
                "Dans Importer > Fiches existantes du module, prévisualiser cette correspondance sans activer le remplacement.",
                records=selector("empty", source, target))
            add("Cartographie", scope, f"Coordonnées divergentes · {pair}", counts["different"],
                "Comparer les deux sources et déterminer laquelle est à jour avant toute modification.",
                records=selector("different", source, target))

    def report(self):
        priority = {"error": 0, "review": 1, "info": 2}
        self.results.sort(key=lambda row: (priority[row["level"]], row["area"], row["scope"], row["title"]))
        self.sizes.sort(key=lambda row: row["data"] + row["indexes"], reverse=True)
        return dict(completed_at=datetime.now(timezone.utc).isoformat(), modules=len(self.modules),
                    stats=dict(self.stats), tables=self.sizes, findings=self.results)
