"""Install the approved reminder rule without changing existing records or roles."""

from datetime import datetime, timezone
import json

from monitoring.services.automation_engine import normalize_rules
from monitoring.services.custom_service_documents import document_entries
from monitoring.storage.mariadb_manager import MariaDBFileManager


RULE_ID = "devis_relance_j7"
TEMPLATE_CODE = "demande_devis_relance"


def quote_reminder_rule(not_before: str) -> dict:
    return {
        "id": RULE_ID, "enabled": True,
        "trigger": {"type": "mail_followup", "offset_days": 7, "calendar": "fr_national",
                    "timezone": "Europe/Paris", "not_before": not_before},
        "conditions": [
            {"field_key": "statut", "operator": "equals", "value": "En attente du devis"},
            {"field_key": "date_reception_devis", "operator": "is_empty"},
        ],
        "actions": [{"type": "request_mail_reminder", "document_field_key": "reference_devis", "template_code": TEMPLATE_CODE}],
    }


def install():
    manager = MariaDBFileManager()
    code = "demandes_de_devis"
    service = manager.get_custom_service(code=code)
    if not service or not any(row.get("field_key") == "reference_devis" for row in document_entries(service)):
        raise ValueError("Configurez la rubrique documentaire Devis reçu avant les relances.")
    template = manager.get_notification_template(code=TEMPLATE_CODE)
    if template and (template["module_code"] != code or template["task_type"] != "record:preview"):
        raise ValueError("Le code de modèle de relance est déjà utilisé pour un autre usage.")
    if not template:
        manager.save_notification_template(code=TEMPLATE_CODE, label="Relance d’une demande de devis", module_code=code,
            task_type="record:preview", subject_template="Relance — demande de devis : {{record.fields.objet}}",
            body_template="Bonjour,\n\nNous revenons vers vous au sujet de notre demande de devis concernant : {{record.fields.objet}}.\n\nPourriez-vous nous indiquer où en est son traitement ?\n\nCordialement,",
            is_active=True, is_default=False)
    added = False
    with manager._connect() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT treeview_config FROM custom_services WHERE code=%s FOR UPDATE", (code,))
        config = json.loads(cursor.fetchone()[0] or "{}")
        rules = config.get("automation_rules") or []
        if not any(row.get("id") == RULE_ID for row in rules):
            config["automation_rules"] = rules + normalize_rules([
                quote_reminder_rule(datetime.now(timezone.utc).isoformat())
            ], service["fields"])
            cursor.execute("UPDATE custom_services SET treeview_config=%s,updated_at=UTC_TIMESTAMP() WHERE code=%s",
                           (json.dumps(config, ensure_ascii=False), code))
            added = True
        conn.commit()
    print("Relances J+7 ouvrés configurées pour les nouveaux courriers." if added
          else "La règle de relance existe déjà ; sa configuration est conservée.")


if __name__ == "__main__":
    install()
