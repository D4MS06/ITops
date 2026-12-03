"""Shared, approved-only mail reminders driven by No-Code rules."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import uuid

from monitoring.services.automation_engine import condition_matches, normalize_rule
from monitoring.services.business_calendar import business_deadline, utc_datetime
from monitoring.services.custom_service_documents import document_entries, document_record_label, list_record_documents
from monitoring.utils.logger import log_with_timestamp


REMINDER_ACTION = "record_mail_reminder"
REMINDER_NOTIFICATION_FIELD = "mail_reminder"
OPEN_REMINDER_STATUSES = {"awaiting_approval", "deferred"}


def reminder_rules(service: dict) -> list[dict]:
    rules = service.get("automation_rules")
    if rules is None:
        rules = json.loads(service.get("treeview_config") or "{}").get("automation_rules", [])
    return [normalize_rule(rule) for rule in rules or [] if (rule.get("trigger") or {}).get("type") == "mail_followup"]


def policy_signature(rule: dict) -> str:
    trigger = rule["trigger"]
    policy = {"id": rule["id"], "enabled": rule["enabled"],
              "trigger": {key: trigger.get(key) for key in ("offset_days", "calendar", "timezone", "not_before")},
              "conditions": sorted(rule["conditions"], key=lambda item: json.dumps(item, sort_keys=True)),
              "actions": [{key: action.get(key, "") for key in ("type", "document_field_key", "template_code")}
                          for action in rule["actions"]]}
    return sha256(json.dumps(policy, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def reminder_metadata(request: dict) -> dict:
    raw = (request.get("original_values") or {}).get("mail_reminder") or {}
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def reminder_notification_cycle(request: dict) -> int:
    return sum(event.get("status") == "awaiting_approval" and event.get("actor") == "automation"
               for event in request.get("events") or [])


def reminder_block_reason(store, request: dict, *, record: dict | None = None) -> str:
    """Recheck live rules, original confirmed delivery and actual linked files."""
    service = store.get_custom_service(code=request["module_code"])
    return _reminder_block_reason(store, request, record=record, service=service, rules=None)


def _reminder_block_reason(store, request: dict, *, record: dict | None, service: dict | None,
                           rules: list[dict] | None) -> str:
    """Reuse the current record transaction's definition, never a global cache."""
    if request.get("action_code") != REMINDER_ACTION:
        return "Ce courrier n’est pas une relance."
    if not service or not service.get("is_active", True):
        return "Le module est indisponible ou désactivé."
    meta = reminder_metadata(request)
    rule = next((row for row in (rules if rules is not None else reminder_rules(service)) if row["id"] == meta.get("rule_id")), None)
    if not rule or not rule["enabled"] or policy_signature(rule) != meta.get("policy_signature"):
        return "La règle de relance a été modifiée ou désactivée."
    initial = store.get_provider_request(request_id=meta.get("initial_mail_id", ""))
    if not initial or initial["status"] != "sent" or initial["sent_at"] != meta.get("initial_sent_at"):
        return "L’envoi initial n’est pas confirmé."
    if record is None:
        rows = store.list_custom_service_records(service_code=request["module_code"], record_id=request["record_id"])
        record = rows[0] if rows else None
    if not record:
        return "La fiche source est indisponible ou archivée."
    values = record.get("values") or {}
    if not all(condition_matches(condition, values, {}) for condition in rule["conditions"]):
        return "La fiche ne remplit plus les conditions de relance."
    action = next((action for action in rule["actions"] if action["type"] == "request_mail_reminder"), {})
    field = action.get("document_field_key")
    if not field or not any((entry.get("field_key") or entry.get("folder_field_key")) == field for entry in document_entries(service)):
        return "La rubrique documentaire de suivi est indisponible."
    if list_record_documents(store, service=service, record_ids=[request["record_id"]], field_key=field,
                             can_read=lambda _code: True)[request["record_id"]]:
        return "Le document attendu a déjà été reçu."
    return ""


def require_current_reminder(store, request: dict, *, record: dict | None = None, allow_deferred: bool = False) -> None:
    reason = reminder_block_reason(store, request, record=record)
    if reason:
        raise ValueError(reason)
    if request.get("status") not in OPEN_REMINDER_STATUSES:
        raise ValueError("Cette relance a déjà été traitée ou son envoi est à vérifier.")
    if request.get("status") == "deferred" and not allow_deferred:
        raise ValueError("Cette relance est reportée. Attendez sa nouvelle échéance.")


def sync_record_reminders(store, *, service: dict, record: dict, now: datetime | None = None, propose: bool = False) -> None:
    """Cancel obsolete approvals; only the scheduler may propose a due reminder."""
    rules = reminder_rules(service)
    lister = getattr(store, "list_record_mail_reminders", None)
    if not callable(lister):
        return
    module, record_id = service["code"], record["id"]
    requests = {request["id"]: request for request in lister(module_code=module, record_id=record_id)}
    for request in requests.values():
        if request["status"] in OPEN_REMINDER_STATUSES and (reason := _reminder_block_reason(
                store, request, record=record, service=service, rules=rules)):
            store.decide_record_mail_reminder(request_id=request["id"], revision=len(request["events"]),
                                              decision="cancelled", actor="automation", note=reason)
    if not propose or not service.get("is_active", True) or not any(rule["enabled"] for rule in rules):
        return
    now = utc_datetime(now or datetime.now(timezone.utc))
    initial = store.get_provider_request(request_id=store.record_mail_id(module, record_id))
    if not initial or initial["status"] != "sent" or not initial.get("sent_at"):
        return
    for rule in rules:
        if not rule["enabled"]:
            continue
        trigger = rule["trigger"]
        if trigger.get("not_before") and utc_datetime(initial["sent_at"]) < utc_datetime(trigger["not_before"]):
            continue
        due = business_deadline(initial["sent_at"], days=trigger["offset_days"], calendar=trigger["calendar"], timezone_name=trigger["timezone"])
        if due > now:
            continue
        action = next((action for action in rule["actions"] if action["type"] == "request_mail_reminder"), None)
        if not action:
            continue
        signature = policy_signature(rule)
        request_id = uuid.uuid5(uuid.NAMESPACE_URL, f"itops:mail-reminder:{module}:{record_id}:{rule['id']}:{initial['sent_at']}:{signature}").hex
        if request_id in requests and requests[request_id]["status"] not in OPEN_REMINDER_STATUSES:
            continue
        candidate = {"id": request_id, "module_code": module, "record_id": record_id, "action_code": REMINDER_ACTION,
                     "original_values": {"linked_service_code": (initial.get("original_values") or {}).get("linked_service_code", ""),
                                         "mail_reminder": json.dumps({"rule_id": rule["id"], "policy_signature": signature,
                                         "initial_mail_id": initial["id"], "initial_sent_at": initial["sent_at"]})}}
        if _reminder_block_reason(store, candidate, record=record, service=service, rules=rules):
            continue
        request = store.propose_record_mail_reminder(
            request=candidate, template_code=action.get("template_code") or "", recipient=initial["recipient"],
            title=document_record_label(service, record) or service.get("label") or module,
            due_at=due.strftime("%Y-%m-%d %H:%M:%S"), now=now.strftime("%Y-%m-%d %H:%M:%S"),
        )
        if request["status"] == "awaiting_approval":
            store.upsert_notification_task(
                source_service_code=module, source_record_id=record_id,
                trigger_field_key=REMINDER_NOTIFICATION_FIELD, trigger_value=f"{request_id}:{reminder_notification_cycle(request)}",
                title=f"Relance à valider — {request['subject']}"[:255],
                message="Une relance est à examiner dans le suivi des demandes. Vous pouvez préparer le courrier, reporter ou ignorer cette échéance.",
                due_at=now.strftime("%Y-%m-%d %H:%M:%S"),
            )


def process_record_reminders(store, *, now: datetime | None = None) -> None:
    """One scheduler pass; record locks serialize all workers and user actions."""
    pending = set()
    for request in store.list_record_mail_reminders():
        if request["status"] in OPEN_REMINDER_STATUSES:
            pending.add((request["module_code"], request["record_id"]))
    for service in store.list_custom_services():
        try:
            if service.get("is_active", True) and any(rule["enabled"] for rule in reminder_rules(service)):
                for record in store.list_custom_service_records(service_code=service["code"]):
                    pending.add((service["code"], record["id"]))
        except Exception as exc:
            log_with_timestamp(f"Configuration de suivi invalide pour {service.get('code')}: {type(exc).__name__}", level="WARNING")
    for module, record_id in sorted(pending):
        try:
            with store.record_automation_transaction(service_code=module, record_id=record_id) as locked:
                if locked is None:
                    for request in store.list_record_mail_reminders(module_code=module, record_id=record_id):
                        if request["status"] in OPEN_REMINDER_STATUSES:
                            store.decide_record_mail_reminder(request_id=request["id"], revision=len(request["events"]),
                                decision="cancelled", actor="automation", note="La fiche source est indisponible ou archivée.")
                    continue
                current = locked.list_custom_service_records(service_code=module, record_id=record_id)[0]
                definition = locked.get_custom_service(code=module) or {"code": module, "is_active": False}
                sync_record_reminders(locked, service=definition, record=current, now=now, propose=True)
        except Exception as exc:
            log_with_timestamp(f"Suivi non traité pour {module}/{record_id}: {type(exc).__name__}", level="WARNING")
