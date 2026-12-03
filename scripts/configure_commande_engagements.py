"""Keep orders autonomous and group recurring orders under optional commitments."""

from datetime import datetime, timezone
from copy import deepcopy
import json
from pathlib import Path

from monitoring.services.automation_engine import normalize_rules, normalize_validation_rules
from monitoring.services.custom_service_documents import validate_document_sources
from monitoring.storage.mariadb_manager import MariaDBFileManager


LEGACY_CREATION_RULE_IDS = {f"commande_engagement_{event}" for event in
                            ("document_linked", "record_created", "record_updated", "field_changed")}


def order_rules() -> list[dict]:
    return [{"id": "commande_bon_emis", "enabled": True,
              "trigger": {"type": "document_linked", "field_key": "reference_bon_commande"},
              "conditions": [{"field_key": "statut", "operator": "not_equals", "value": value}
                             for value in ("Annulée", "Réception partielle", "Réception complète")],
              "actions": [{"type": "set_field", "field_key": "statut", "value": "Bon de commande émis"}]}]


def order_validation_rules() -> list[dict]:
    return [{"id": "commande_bon_donnees", "enabled": True,
             "condition": {"field_key": "statut", "operator": "equals", "value": "Bon de commande émis"},
             "required_field_keys": ["reference_bon_commande", "date_commande"],
             "message": "Renseignez la référence et la date d’envoi du bon de commande avant son émission."}]


def workflow_configuration(source: dict, target: dict, *, fields: list, relation_id: int) -> tuple[dict, dict]:
    """Replace only this installer's rules; preserve custom rules and legacy files."""
    source, target = deepcopy(source), deepcopy(target)
    rules = normalize_rules(order_rules(), fields)
    validations = normalize_validation_rules(order_validation_rules(), fields)
    managed_rules = LEGACY_CREATION_RULE_IDS | {rule["id"] for rule in rules}
    managed_validations = {"commande_engagement_donnees"} | {rule["id"] for rule in validations}
    source["automation_rules"] = [rule for rule in source.get("automation_rules", []) if rule.get("id") not in managed_rules] + rules
    source["validation_rules"] = [rule for rule in source.get("validation_rules", []) if rule.get("id") not in managed_validations] + validations
    # Incoming many-to-one projection displays all orders' purchase orders.
    documents = target.get("tile", {}).get("documents", {})
    entry = next((entry for entry in documents.get("entries", []) if entry.get("field_key") == "bon_de_commande"), None)
    if not documents.get("enabled") or entry is None:
        raise ValueError("Configurez la rubrique Bon de commande du module Engagements avant activation.")
    sources = entry.setdefault("related_sources", [])
    if not any(str(item.get("relation_id")) == str(relation_id) and item.get("field_key") == "reference_bon_commande" for item in sources):
        sources.append({"relation_id": str(relation_id), "field_key": "reference_bon_commande"})
    return source, target


def install():
    manager = MariaDBFileManager()
    code = "commandes_informatiques"
    source = manager.get_custom_service(code=code)
    target = manager.get_custom_service(code="engagements")
    relations = [row for row in manager.list_custom_service_relations(service_code=code)
                 if row["source_service_code"] == code and row["target_service_code"] == "engagements"
                 and row["is_active"] and row["cardinality"] == "many_to_one" and not row.get("required")]
    if not source or not target or len(relations) != 1:
        raise ValueError("Configurez une relation facultative plusieurs commandes vers un engagement avant activation.")
    with manager._connect() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT code,treeview_config FROM custom_services WHERE code IN (%s,%s) ORDER BY code FOR UPDATE", (code, "engagements"))
        original = {module: json.loads(config or "{}") for module, config in cursor.fetchall()}
        config, engagement_config = workflow_configuration(original[code], original["engagements"], fields=source["fields"], relation_id=relations[0]["id"])
        validate_document_sources(manager, service_code="engagements", tile_config=engagement_config.get("tile", {}))
        updated = {code: config, "engagements": engagement_config}
        if updated != original:
            folder = Path(__file__).resolve().parents[1] / "exports"
            folder.mkdir(exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
            backup = folder / f"commande_engagements_avant_{stamp}.json"
            backup.write_text(json.dumps({"modules": original}, ensure_ascii=False, indent=2), encoding="utf-8")
            for module, module_config in updated.items():
                if module_config != original[module]:
                    cursor.execute("UPDATE custom_services SET treeview_config=%s,updated_at=UTC_TIMESTAMP() WHERE code=%s",
                                   (json.dumps(module_config, ensure_ascii=False), module))
        conn.commit()
    print("Commandes autonomes et regroupement facultatif par contrat configurés. Fiches et liens existants conservés.")


if __name__ == "__main__":
    install()
