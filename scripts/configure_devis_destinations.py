"""Install quote destinations and renewal document sharing, without sending mail."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

from monitoring.services.automation_engine import normalize_rules, normalize_validation_rules
from monitoring.services.custom_service_documents import validate_document_sources
from monitoring.storage.mariadb_manager import MariaDBFileManager
from scripts.configure_devis_automations import (
    FOLLOWUP, HARDWARE, RENEWAL, LEGACY_HARDWARE, quote_rules, quote_validation_rules,
)


def renewal_reminder_rules() -> list[dict]:
    return [{"id": key, "enabled": True,
             "trigger": {"type": "date", "field_key": "date_echeance", "offset_days": offset},
             "conditions": [{"field_key": "statut", "operator": "equals", "value": previous}],
             "actions": [{"type": "set_field", "field_key": "statut", "value": state},
                         {"type": "notify", "recipient_kind": "module_followup", "title": title,
                          "message": message}]}
            for key, offset, previous, state, title, message in (
                ("echeance_j30", -30, "Actif", "À renouveler", "Renouvellement à préparer",
                 "L’échéance approche. Préparez une demande de devis liée à cet engagement. Aucune commande annuelle n’est nécessaire."),
                ("echeance_depassee", 0, "À renouveler", "Échu", "Échéance de l’engagement atteinte",
                 "Vérifiez le renouvellement de cet engagement et actualisez son échéance après confirmation. La réception d’un devis ne renouvelle pas le contrat."),
            )]


def destination_configuration(service: dict, commitment: dict, *, order_relation_id: int,
                              commitment_relation_id: int) -> tuple[list[dict], dict, dict]:
    fields = deepcopy(service["fields"])
    destination = next(field for field in fields if field["field_key"] == "suite_demande")
    destination.update(label="Destination de la demande", options=",".join((FOLLOWUP, HARDWARE, RENEWAL)),
                       help_text="Matériel : création d’une commande à réception. Renouvellement : rattachez l’engagement existant ; aucune commande ni reconduction automatique.")
    if destination.get("default_value") == LEGACY_HARDWARE:
        destination["default_value"] = HARDWARE
    if destination.get("quick_filter_default_value") == LEGACY_HARDWARE:
        destination["quick_filter_default_value"] = HARDWARE
    next(field for field in fields if field["field_key"] == "categorie")["required"] = False
    config = deepcopy(json.loads(service.get("treeview_config") or "{}"))
    rules = normalize_rules(quote_rules(order_relation_id), fields)
    validations = normalize_validation_rules(quote_validation_rules(), fields)
    config["automation_rules"] = [rule for rule in config.get("automation_rules", [])
                                  if rule.get("id") not in {item["id"] for item in rules}] + rules
    config["validation_rules"] = [rule for rule in config.get("validation_rules", [])
                                 if rule.get("id") not in {item["id"] for item in validations}] + validations
    target = deepcopy(json.loads(commitment.get("treeview_config") or "{}"))
    reminder_rules = normalize_rules(renewal_reminder_rules(), commitment["fields"])
    target["automation_rules"] = [rule for rule in target.get("automation_rules", [])
                                  if rule.get("id") not in {item["id"] for item in reminder_rules}] + reminder_rules
    entry = next(item for item in target["tile"]["documents"]["entries"] if item.get("field_key") == "devis")
    sources = entry.setdefault("related_sources", [])
    if not any(str(item.get("relation_id")) == str(commitment_relation_id) and item.get("field_key") == "reference_devis" for item in sources):
        sources.append({"relation_id": str(commitment_relation_id), "field_key": "reference_devis"})
    return fields, config, target


def install():
    manager = MariaDBFileManager()
    code = "demandes_de_devis"
    with manager.record_automation_transaction(service_code=code, record_id="configuration_destinations", allow_missing=True) as store:
        with store._connect() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT code FROM custom_services WHERE code IN (%s,%s) ORDER BY code FOR UPDATE", (code, "engagements"))
            if len(cursor.fetchall()) != 2:
                raise ValueError("Configurez Demandes de devis et Engagements avant activation.")
        service = store.get_custom_service(code=code)
        commitment = store.get_custom_service(code="engagements")
        relations = store.list_custom_service_relations(service_code=code)
        def relation_to(target):
            matches = [relation for relation in relations if relation["source_service_code"] == code
                       and relation["target_service_code"] == target and relation["is_active"]]
            if len(matches) != 1:
                raise ValueError(f"Configurez une relation sortante unique vers {target}.")
            return matches[0]
        order_relation = relation_to("commandes_informatiques")
        commitment_relation = relation_to("engagements")
        fields, config, target = destination_configuration(service, commitment,
            order_relation_id=order_relation["id"], commitment_relation_id=commitment_relation["id"])
        records = store.list_custom_service_records(service_code=code, include_trashed=True)
        migrated = [record for record in records if record["values"].get("suite_demande") == LEGACY_HARDWARE]
        changed = (fields != service["fields"] or config != json.loads(service["treeview_config"] or "{}")
                   or target != json.loads(commitment["treeview_config"] or "{}") or migrated
                   or commitment_relation["cardinality"] != "many_to_one"
                   or commitment_relation.get("display_label") != "Engagement à renouveler"
                   or commitment_relation.get("required") or order_relation.get("required")
                   or not next(field for field in commitment["fields"] if field["field_key"] == "date_echeance")["track_history"])
        if changed:
            folder = Path(__file__).resolve().parents[1] / "exports"
            folder.mkdir(exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
            (folder / f"devis_destinations_avant_{stamp}.json").write_text(json.dumps({
                "services": [service, commitment], "relations": [order_relation, commitment_relation], "records": migrated,
            }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            with store._connect() as connection, connection.cursor() as cursor:
                for field in fields:
                    cursor.execute("UPDATE custom_service_fields SET label=%s,options=%s,default_value=%s,required=%s,help_text=%s,quick_filter_default_value=%s WHERE service_code=%s AND field_key=%s",
                        (field["label"], field["options"], field["default_value"], int(field["required"]),
                         field.get("help_text", ""), field.get("quick_filter_default_value", ""), code, field["field_key"]))
                cursor.execute("UPDATE custom_service_relations SET cardinality='many_to_one',display_label=%s,required=0,updated_at=UTC_TIMESTAMP() WHERE id=%s",
                               ("Engagement à renouveler", commitment_relation["id"]))
                if order_relation.get("required"):
                    cursor.execute("UPDATE custom_service_relations SET required=0,updated_at=UTC_TIMESTAMP() WHERE id=%s", (order_relation["id"],))
                cursor.execute("UPDATE custom_service_fields SET track_history=1 WHERE service_code='engagements' AND field_key='date_echeance'")
                for module, module_config in ((code, config), ("engagements", target)):
                    cursor.execute("UPDATE custom_services SET treeview_config=%s,updated_at=UTC_TIMESTAMP() WHERE code=%s",
                                   (json.dumps(module_config, ensure_ascii=False), module))
            validate_document_sources(store, service_code="engagements", tile_config=target.get("tile", {}))
            for record in migrated:
                store.save_custom_service_record(service_code=code, record_id=record["id"],
                    values={**record["values"], "suite_demande": HARDWARE}, children=None,
                    sync_status=record["sync_status"], change_source="configuration", changed_by="configuration_destinations")
    print(f"Trois destinations configurées ; {len(migrated)} ancienne(s) valeur(s) renommée(s). Aucun document copié ni courrier envoyé.")


if __name__ == "__main__":
    install()
