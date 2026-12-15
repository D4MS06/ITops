"""Shared provider request lifecycle and the Mail module's field adapter."""

from __future__ import annotations

import json
import re
from collections import Counter
from contextlib import nullcontext
from datetime import datetime

from monitoring.services.automation_engine import execute_rules
from monitoring.services.mail_templates import MAIL_VARIABLE, mail_template_cc, render_mail_template_text, resolve_exact_mail_template
from monitoring.services.mail_addresses import normalize_email_address


CREATION_PENDING = "Création en attente"
CREATION_REJECTED = "Création refusée"
EMAIL_STATUS_OPTIONS = ("Actif", CREATION_PENDING, CREATION_REJECTED, "A supprimer", "Supprime")


MAIL_ACTIONS = {
    "create": "Création d'un compte mail",
    "delete": "Suppression d'un compte mail",
    "reset_password": "Réinitialisation du mot de passe",
    "add_alias": "Création d'un alias",
}


GROUP_TASKS = {f"provider:{action}": f"provider:{action}:group" for action in MAIL_ACTIONS if action != "add_alias"}


class ProviderRequestError(ValueError):
    def __init__(self, detail: str, kind: str = "invalid") -> None:
        super().__init__(detail)
        self.kind = kind


def provider_display_name(store, recipient: str) -> str:
    address = recipient.strip().casefold()
    if not address:
        return ""
    matches = [
        values for row in store.list_custom_service_records(service_code="fournisseurs")
        if (values := row.get("values"))
        and str(values.get("email") or "").strip().casefold() == address
    ]
    return str(matches[0].get("raison_sociale") or "").strip() if len(matches) == 1 else ""


def list_provider_templates(store, *, existing_record: bool, grouped: bool = False, include_creation: bool = False) -> list[dict]:
    actions = set(MAIL_ACTIONS) if existing_record else {"create"}
    if existing_record and not include_creation:
        actions.remove("create")
    rows = [row for row in store.list_notification_templates(module_code="emails", limit=1000)
            if row.get("is_active") and row.get("module_code") == "emails"]
    tasks = {f"provider:{action}" for action in actions}
    if grouped:
        available = {row.get("task_type") for row in rows}
        tasks = {group if group in available else task for task, group in GROUP_TASKS.items() if task in tasks}
    return [row for row in rows if row.get("task_type") in tasks]


def validate_provider_group_template(module: str, task: str, subject: str, body: str) -> None:
    if task not in GROUP_TASKS.values():
        return
    if module != "emails":
        raise ProviderRequestError("Rattachez le modèle groupé au module Emails.")

    def list_count(text):
        return sum((match[1] or match[2]).strip() == "address_list" for match in MAIL_VARIABLE.finditer(text))

    if list_count(subject) or list_count(body) != 1:
        raise ProviderRequestError("Insérez {{address_list}} une seule fois dans le corps du modèle groupé et jamais dans l’objet.", "conflict")


def _resolve_provider_template(store, action: str, grouped: bool, code: str) -> dict:
    task = f"provider:{action}"
    if grouped:
        group_task = GROUP_TASKS[task]
        group = resolve_exact_mail_template(store, module_code="emails", task_type=group_task)
        if group:
            if not code or group.get("code") == code:
                return group
            task = group_task
    template = resolve_exact_mail_template(store, module_code="emails", task_type=task, template_code=code)
    if not template and code:
        raise ProviderRequestError("Modèle indisponible pour cette sélection. Rouvrez la demande et choisissez un modèle actif.", "conflict")
    if not template:
        raise ProviderRequestError(f"Configurez le modèle de demande « {MAIL_ACTIONS[action]} » avant l'envoi.", "conflict")
    return template


def _check_open_requests(store, action, items):
    load_open = getattr(store, "open_mail_provider_requests", None)
    if callable(load_open):
        pending = load_open()
    else:
        lister = getattr(store, "list_provider_requests", None)
        pending = lister(module_code="emails", limit=1000) if callable(lister) else []
    by_address = {item["target_value"]: item for item in items}
    by_id = {item["record_id"]: item for item in items if item["record_id"]}
    for row in pending:
        other = row.get("action_code")
        if other not in MAIL_ACTIONS or row.get("status") not in {"pending", "sent", "partial"}:
            continue
        same_address = by_address.get(str(row.get("target_value") or "").strip().lower())
        same_record = by_id.get(row.get("record_id"))
        if same_address and action == other:
            raise ProviderRequestError(f"{same_address['target_value']} — Une demande identique est déjà en cours.", "conflict")
        actions = {action, other}
        if (same_record and actions & {"create", "delete"}) or (same_address and actions & {"create", "add_alias"}):
            item = same_record or same_address
            raise ProviderRequestError(f"{item['target_value']} — Une demande incompatible est en cours. Vérifiez le suivi.", "conflict")


def _followup_transaction(store, rows):
    transaction = getattr(store, "record_automation_transaction", None)
    if not callable(transaction):
        if len(rows) > 1:
            raise ValueError("Transaction de groupe indisponible.")
        return nullcontext(store)
    record_id = min(row["record_id"] for row in rows)
    return transaction(service_code="emails", record_id=record_id, allow_missing=not record_id)


def save_provider_followups(store, data: dict, actor: str) -> list[dict]:
    """Reserve every account before the single SMTP delivery."""
    rows = data.get("targets") or [data]
    shared = {key: data[key] for key in ("module_code", "action_code", "reminder_due_at", "recipient", "cc", "subject", "body")}
    with _followup_transaction(store, rows) as transaction:
        if transaction is None:
            raise ValueError("Compte mail introuvable.")
        _check_open_requests(transaction, data["action_code"], rows)
        return [transaction.create_provider_request(
            **shared, requested_by=actor, record_id=row["record_id"], target_value=row["target_value"],
            expected_values=row["expected_values"], confirmed_values=row["confirmed_values"],
        ) for row in rows]


def _creation_event(request, records):
    record = records.get(request["record_id"])
    if request["record_id"] and not record:
        raise ValueError("Compte mail introuvable.")
    if not record:
        record = {"id": "", "values": {"address": request["target_value"],
                                       "type_compte": request["confirmed_values"]["type_compte"]}}
    return {"record": record, "event": {"type": "provider_creation_sent", "source": "provider_request",
                                        "request_id": request.get("id", "")}}


def mark_provider_followups_sent(store, rows: list[dict], actor: str, *, execute) -> list[dict]:
    with _followup_transaction(store, rows) as transaction:
        if transaction is None:
            raise ValueError("Compte mail introuvable.")
        sent = []
        service = None
        records = {}
        for row in rows:
            request = transaction.mark_provider_request_sent(request_id=row["id"], sent_by=actor)
            if request["module_code"] == "emails" and request["action_code"] == "create":
                if service is None:
                    service = transaction.get_custom_service(code="emails")
                    if not service:
                        raise ValueError("Module Emails introuvable.")
                    if request["record_id"]:
                        records = {item["id"]: item for item in transaction.list_custom_service_records(service_code="emails")}
                execute(transaction, service=service, actor=actor, **_creation_event(request, records))
                request = transaction.get_provider_request(request_id=request["id"])
            sent.append(request)
        return sent


def _match_primary_address(records, address: str) -> str:
    try:
        address = normalize_email_address(address)
    except ValueError as exc:
        raise ProviderRequestError(str(exc)) from exc
    matches = [
        row for row in records
        if str((row.get("values") or {}).get("address") or "").strip().lower() == address
    ]
    if len(matches) > 1:
        raise ProviderRequestError("Plusieurs fiches portent cette adresse. Vérifiez les doublons.", "conflict")
    if not matches:
        raise ProviderRequestError("Adresse principale introuvable dans Emails. Vérifiez la saisie ou sélectionnez la fiche. Un alias ne suffit pas.", "not_found")
    return str(matches[0]["id"])


def _prepare_target(occupied, by_id, action, record_id, target_value, account_type):
    record_id = str(record_id or "").strip()
    record = by_id.get(record_id) if record_id else None
    if (record_id or action != "create") and not record:
        raise ProviderRequestError("Compte mail introuvable.", "not_found")
    if action == "create" and record:
        account_type = str((record.get("values") or {}).get("type_compte") or "")
    try:
        target = mail_request_target(action=action, record=record, target_value=target_value)
    except ValueError as exc:
        raise ProviderRequestError(str(exc)) from exc
    # A selected creation already owns its primary address. Any other use
    # (including an alias on the same record) still blocks the request.
    if occupied is not None and occupied[target] > int(action == "create" and bool(record)):
        raise ProviderRequestError("Cette adresse ou cet alias existe déjà dans Emails.", "conflict")
    status = str(((record or {}).get("values") or {}).get("status") or "").strip().lower()
    if action != "create" and status in {CREATION_PENDING.lower(), CREATION_REJECTED.lower()}:
        raise ProviderRequestError("La création de ce compte n’est pas confirmée.", "conflict")
    if action != "create" and status == "supprime":
        raise ProviderRequestError("Ce compte est déjà supprimé.", "conflict")
    if action != "delete" and status == "a supprimer":
        raise ProviderRequestError("Ce compte est à supprimer. Vérifiez son statut avant cette opération.", "conflict")
    try:
        expected, confirmed = mail_request_changes(action=action, record=record, target_value=target, account_type=str(account_type or "").strip().lower())
    except ValueError as exc:
        raise ProviderRequestError(str(exc)) from exc
    if record and action in {"delete", "add_alias"}:
        expected["address"] = str(record["values"].get("address") or "")
    return {"record_id": record_id, "target_value": target, "expected_values": expected,
            "confirmed_values": confirmed, "account_type": str(account_type or "").strip().lower()}


def prepare_mail_provider_request(*, store, settings, action_code: str, record_id: str = "",
                                  target_value: str = "", account_type: str = "nominatif",
                                  note: str = "", reminder_due_at: str = "", requester: str = "", template_code: str = "",
                                  targets: list[dict] | None = None, account_address: str = "") -> dict:
    """Prepare a Mail request without sending it or changing a record."""
    action = str(action_code or "").strip().lower()
    if action not in MAIL_ACTIONS:
        raise ProviderRequestError("Action prestataire indisponible pour ce module.")
    records_lister = getattr(store, "list_custom_service_records", None)
    if not callable(records_lister) or not (callable(getattr(store, "find_notification_template_exact", None)) or callable(getattr(store, "list_notification_templates", None))):
        raise ProviderRequestError("Service de demandes indisponible.", "unavailable")
    records = list(records_lister(service_code="emails") or [])
    by_id = {str(row.get("id") or ""): row for row in records}
    account_address = account_address.strip()
    if targets and (record_id or target_value or account_address or action == "add_alias"):
        raise ProviderRequestError("Sélection incompatible avec cette demande.")
    if account_address and action == "create":
        raise ProviderRequestError("Indiquez uniquement la nouvelle adresse à créer.")
    if account_address or (not record_id and not targets and action in {"delete", "reset_password"}):
        matched_id = _match_primary_address(records, account_address or target_value)
        if record_id and matched_id != record_id:
            raise ProviderRequestError("La fiche a changé depuis l’aperçu. Vérifiez l’adresse.", "conflict")
        record_id = matched_id
    occupied = None
    if action in {"create", "add_alias"}:
        occupied = Counter(address for row in records for address in _mail_addresses(row.get("values") or {}))
    items = []
    seen = set()
    for entry in targets or [{"record_id": record_id, "target_value": target_value}]:
        key = entry["record_id"].strip()
        address = entry["target_value"].strip()
        if targets and (not key or not address):
            raise ProviderRequestError("Adresse ou identifiant manquant.")
        try:
            item = _prepare_target(occupied, by_id, action, key, address, account_type)
        except ProviderRequestError as exc:
            if not targets:
                raise
            raise ProviderRequestError(f"{address} — {exc}", exc.kind) from exc
        if item["target_value"] in seen:
            raise ProviderRequestError("Adresse sélectionnée plusieurs fois.")
        seen.add(item["target_value"])
        items.append(item)
    _check_open_requests(store, action, items)
    first = items[0]
    target = first["target_value"]
    record = by_id.get(first["record_id"])
    grouped = len(items) > 1
    due_at = str(reminder_due_at or "").strip() if action == "delete" else ""
    if due_at:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due_at):
            due_at += " 09:00:00"
        try:
            due_at = datetime.fromisoformat(due_at).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError as exc:
            raise ProviderRequestError("Date de rappel invalide.") from exc
    template = _resolve_provider_template(store, action, grouped, template_code)
    try:
        recipient = normalize_email_address(str(template.get("recipient") or getattr(settings, "provider_recipient", "") or ""))
    except ValueError as exc:
        raise ProviderRequestError("Configurez une adresse prestataire dans les paramètres d'envoi ou sur le modèle.", "conflict") from exc
    try:
        copies = [address for address in mail_template_cc(settings, template, sender_kind="provider") if address != recipient]
    except ValueError as exc:
        raise ProviderRequestError("Vérifiez les adresses en copie du modèle ou des paramètres mail.", "conflict") from exc
    address = target if action == "create" else str((record.get("values") or {}).get("address") or "").strip()
    if grouped:
        address = f"({len(items)} comptes)"
        template, listing = _group_template(template, action, items)
    variables = {"address": address, "account_type": first["account_type"] if action == "create" and not grouped else "",
                 "alias": target if action == "add_alias" else "", "note": str(note or ""),
                 "requester": str(requester or ""), "reminder_date": due_at[:10]}
    if grouped:
        variables["address_list"] = listing
        variables["account_type"] = "voir liste"
    try:
        subject, body = render_provider_template(template, variables)
    except ValueError as exc:
        raise ProviderRequestError(str(exc), "conflict") from exc
    if not subject or not body or len(subject) > 255 or "\n" in subject or "\r" in subject:
        raise ProviderRequestError("Le modèle produit un objet ou un message invalide.", "conflict")
    if len(body.encode("utf-8")) > 65535:
        raise ProviderRequestError("Message trop long pour le suivi. Réduisez la sélection ou les détails.")
    data = {"module_code": "emails", "action_code": action, "recipient": recipient, "cc": ", ".join(copies),
            "subject": subject, "body": body, "sender_address": str(template.get("sender_address") or ""),
            "reminder_due_at": due_at}
    if action == "create" and callable(getattr(store, "get_custom_service", None)):
        service = store.get_custom_service(code="emails") or {}
        rules = service.get("automation_rules")
        if rules is None:
            rules = json.loads(service.get("treeview_config") or "{}").get("automation_rules", [])
        data["automated_count"] = 0
        for item in items:
            context = _creation_event(item, by_id)
            results = execute_rules(rules, event=context["event"], values=context["record"]["values"])
            data["automated_count"] += int(any(result.matched for result in results))
    for item in items:
        item.pop("account_type")
    return {**data, "targets": items} if grouped else {**data, **first}


def _group_template(template: dict, action: str, items: list[dict]) -> tuple[dict, str]:
    """Keep the chosen template, expanding the address once in the body only."""
    lines = [
        "- " + item["target_value"] + (f" ({item['account_type']})" if action == "create" else "")
        for item in items
    ]
    listing = "\n".join(lines)
    task = template.get("task_type")
    if task == GROUP_TASKS[f"provider:{action}"]:
        validate_provider_group_template("emails", task, template["subject_template"], template["body_template"])
        return template, listing
    address = r"(?:\{\{\s*address\s*\}\}|\{address\})"
    account_type = r"(?:\{\{\s*account_type\s*\}\}|\{account_type\})"
    subject = str(template.get("subject_template") or "")
    body = str(template.get("body_template") or "")
    subject = re.sub(r"(?:du compte|de)\s+" + address, "— {{address}}", subject, flags=re.I)
    body = re.sub(r"le mot de passe du compte\s+" + address, "les mots de passe des comptes suivants {{address}}", body, flags=re.I)
    body = re.sub(r"le compte(?: mail)?\s+" + address, "les comptes suivants {{address}}", body, flags=re.I)
    body = re.sub(r" *\(type *: *" + account_type + r"\)", "", body, flags=re.I)
    body = body.replace("confirmer sa création", "confirmer leur création").replace("confirmer sa suppression", "confirmer leur suppression")
    body = body.replace("le nouveau secret", "les nouveaux secrets")
    if not re.search(address, body):
        body += "\n\nComptes concernés {{address}}"
    body = re.sub(r"(?m)^[ \t]*" + address + r"\.?[ \t]*$", "{{address_list}}", body, count=1)
    if "{{address_list}}" not in body:
        body = re.sub(address + r"\.?", lambda _: ":\n{{address_list}}", body, count=1)
    return {**template, "subject_template": subject, "body_template": body}, listing


def _mail_aliases(values: dict):
    for alias in re.split(r"[,;\n]+", str(values.get("alias") or "")):
        if alias.strip():
            yield alias.strip().lower()


def _mail_addresses(values: dict, *, include_primary: bool = True):
    if include_primary:
        yield str(values.get("address") or "").strip().lower()
    yield from _mail_aliases(values)


def mail_target_occupied(action: str, target: str, values: dict, *, same_record: bool) -> bool:
    if same_record and action == "add_alias":
        return False  # Own aliases are merged idempotently at confirmation.
    return target.lower() in _mail_addresses(values, include_primary=not same_record)


def mail_request_target(*, action: str, record: dict | None, target_value: str) -> str:
    if action not in MAIL_ACTIONS:
        raise ValueError("Type de demande inconnu.")
    if action == "create" and not record:
        return normalize_email_address(target_value)
    if not record:
        raise ValueError("Sélectionnez un compte mail existant.")
    values = dict(record.get("values") or {})
    if action == "add_alias":
        alias = normalize_email_address(target_value)
        if alias in _mail_addresses(values):
            raise ValueError("Cet alias est déjà présent sur le compte.")
        return alias
    address = normalize_email_address(str(values.get("address") or ""))
    if target_value and normalize_email_address(target_value) != address:
        raise ValueError("L’adresse a changé. Actualisez la sélection.")
    return address


def mail_request_changes(*, action: str, record: dict | None, target_value: str, account_type: str = "nominatif") -> tuple[dict[str, str], dict[str, str]]:
    """Return (expected values, changes after confirmation)."""
    if action == "create":
        if account_type not in {"nominatif", "generique", "technique", "partage"}:
            raise ValueError("Type de compte mail invalide.")
        if record:
            values = record["values"]
            return {key: str(values.get(key) or "") for key in ("address", "status", "type_compte")}, {"status": "Actif"}
        return {}, {"address": target_value, "type_compte": account_type, "status": "Actif"}
    values = dict((record or {}).get("values") or {})
    if action == "delete":
        return {"status": str(values.get("status") or "")}, {"status": "Supprime"}
    if action == "add_alias":
        current = str(values.get("alias") or "")
        aliases = [part.strip() for part in re.split(r"[,;\n]+", current) if part.strip()]
        return {"alias": current}, {"alias": ", ".join([*aliases, target_value])}
    return {}, {}


def mail_completion_action(old_status: str, new_status: str) -> str:
    return {
        (CREATION_PENDING.lower(), "actif"): "create",
        ("a supprimer", "supprime"): "delete",
    }.get((old_status.strip().lower(), new_status.strip().lower()), "")


def matches_mail_completion(request: dict, previous: dict, current: dict) -> bool:
    """Only the requested status may replace a protected snapshot value."""
    action = mail_completion_action(previous.get("status") or "", current.get("status") or "")
    target = request["target_value"].strip().lower()
    if not action or action != request["action_code"] or not target:
        return False
    if any(str(values.get("address") or "").strip().lower() != target for values in (previous, current)):
        return False
    expected = request["expected_values"]
    return (request["confirmed_values"] == {"status": current["status"]}
            and expected.get("status") == previous["status"]
            and all(str(current.get(key) or "") == value for key, value in expected.items() if key != "status"))


def confirmed_mail_changes(*, action: str, target_value: str, expected: dict[str, str], confirmed: dict[str, str], current: dict[str, str], accept_current: bool = False) -> dict[str, str]:
    """Validate a provider response against the latest Mail record values."""
    if action == "create" and str(current.get("address") or "").strip().lower() != target_value.lower():
        raise ValueError("L’adresse de la fiche ne correspond plus au compte créé.")
    _check_original_address(current, expected)
    for key, previous in expected.items():
        if str(current.get(key) or "") != str(previous or "") and not accept_current:
            raise ValueError(f"Le champ {key} a changé depuis la demande. Vérifiez la fiche avant validation.")
    if action == "add_alias":
        if target_value.lower() == str(current.get("address") or "").strip().lower():
            raise ValueError("Cet alias est devenu l'adresse principale du compte.")
        aliases = [part.strip() for part in re.split(r"[,;\n]+", str(current.get("alias") or "")) if part.strip()]
        if target_value.lower() in {item.lower() for item in aliases}:
            return {}
        return {"alias": ", ".join([*aliases, target_value])}
    return {key: str(value) for key, value in confirmed.items() if str(current.get(key) or "") != str(value)}


def _check_original_address(current, expected):
    if "address" in expected and str(current.get("address") or "").strip().lower() != expected["address"].strip().lower():
        raise ValueError("Adresse modifiée depuis la demande. Vérifiez la fiche avant de poursuivre.")


def rejected_mail_changes(*, action: str, current: dict[str, str], expected: dict[str, str], original: dict[str, str]) -> dict[str, str]:
    if action not in {"create", "delete"}:
        return {}
    _check_original_address(current, expected)
    if str(current.get("status") or "") != str(expected.get("status") or ""):
        raise ValueError("Le statut du compte a changé depuis la demande. Vérifiez la fiche avant de refuser.")
    initial = str(original.get("status") or "")
    if action == "create" and initial in {"", CREATION_PENDING}:
        return {"status": CREATION_REJECTED}
    return {"status": initial or "Actif"}


def render_provider_template(template: dict, variables: dict[str, str]) -> tuple[str, str]:
    details = str(variables.get("note") or "")
    template_variables = {**variables, "note": ""}
    body_template = str(template.get("body_template") or "")
    # Older starter templates embedded this label and token on a dedicated line.
    body_template, removed_legacy_note_lines = re.subn(
        r"(?im)^[ \t]*(?:(?:consignes|détails)\s*:\s*)?(?:\{\{\s*note\s*\}\}|\{note\})[ \t]*(?:\r?\n|$)",
        "",
        body_template,
    )
    body_template, removed_date_line = re.subn(
        r"(?im)^[ \t]*date (?:souhaitée|de rappel|prévue)[ \t]*:[ \t]*(?:\{\{\s*reminder_date\s*\}\}|\{reminder_date\})[ \t]*(?:\r?\n|$)",
        "",
        body_template,
    )
    template_variables["reminder_date"] = ""
    if removed_legacy_note_lines or removed_date_line:
        body_template = re.sub(r"(?:\r?\n){3,}", "\n\n", body_template)
    body = render_mail_template_text(body_template, template_variables, strict=True).strip()
    if details.strip():
        body = f"{body}\n\n{details}" if body else details
    return (
        render_mail_template_text(str(template.get("subject_template") or ""), template_variables, strict=True).strip(),
        body,
    )
