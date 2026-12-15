"""Persistence and atomic confirmation of provider requests."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from zoneinfo import ZoneInfo

from monitoring.services.custom_service_index import upsert_record_index
from monitoring.services.followup_requests import require_followup_transition
from monitoring.services.custom_service_schema import validate_record_values
from monitoring.services.provider_requests import (
    CREATION_PENDING, confirmed_mail_changes, mail_request_changes, mail_target_occupied, matches_mail_completion, rejected_mail_changes,
)
from monitoring.services.record_reminders import REMINDER_ACTION, REMINDER_NOTIFICATION_FIELD, reminder_block_reason, reminder_metadata, require_current_reminder


_COLUMNS = ("id", "module_code", "record_id", "action_code", "target_value", "reminder_due_at", "recipient", "subject", "body", "expected_values_json", "original_values_json", "confirmed_values_json", "events_json", "requested_by", "resolved_by", "status", "resolution_note", "sent_at", "resolved_at", "created_at", "updated_at", "cc")
_SELECT = ", ".join(_COLUMNS)

_MAIL_TRANSITIONS = {
    "prepare": ({"", "awaiting_approval", "cancelled"}, "awaiting_approval"),
    "save": ({"awaiting_approval"}, "awaiting_approval"),
    "approve": ({"awaiting_approval"}, "sending"),
    "cancel": ({"awaiting_approval"}, "cancelled"),
    "delivered": ({"sending"}, "sent"),
    "verified": ({"sending", "pending"}, "sent"),
    "uncertain": ({"sending"}, "pending"),
    "retry": ({"sending", "pending"}, "awaiting_approval"),
}


def _row(row) -> dict | None:
    if not row:
        return None
    values = dict(row) if isinstance(row, dict) else dict(zip(_COLUMNS, row))
    for key in ("expected_values_json", "original_values_json", "confirmed_values_json", "events_json"):
        values[key.removesuffix("_json")] = json.loads(values.pop(key) or ("[]" if key == "events_json" else "{}"))
    return {key: str(value or "") if key not in {"expected_values", "original_values", "confirmed_values", "events"} else value for key, value in values.items()}


def _event(status: str, actor: str, note: str = "") -> dict[str, str]:
    return {"status": status, "actor": actor, "note": str(note or "")[:2000],
            "at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()}


class ProviderRequestMixin:
    def require_no_sending_record_reminder(self, *, module_code: str, record_id: str, cursor=None) -> None:
        def check(current):
            current.execute("""SELECT id FROM provider_requests WHERE module_code=%s AND record_id=%s
                AND action_code=%s AND status='sending' LIMIT 1 FOR UPDATE""", (module_code, record_id, REMINDER_ACTION))
            if current.fetchone():
                raise ValueError("Une relance est en cours d’envoi. Attendez sa confirmation ou vérifiez sa remise dans le suivi avant de modifier la fiche ou de rattacher le document.")
        if cursor is not None:
            check(cursor)
        else:
            with self._connect() as conn, conn.cursor() as current:
                check(current)

    def list_record_mail_reminders(self, *, module_code: str = "", record_id: str = "") -> list[dict]:
        clauses, params = ["action_code=%s"], [REMINDER_ACTION]
        if module_code:
            clauses.append("module_code=%s")
            params.append(module_code)
        if record_id:
            clauses.append("record_id=%s")
            params.append(record_id)
        self._ensure_database()
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE {' AND '.join(clauses)} ORDER BY created_at", params)
            return [_row(row) for row in cursor.fetchall()]

    def propose_record_mail_reminder(self, *, request: dict, template_code: str, recipient: str, title: str, due_at: str, now: str) -> dict:
        """The record transaction serializes proposal with receipt and approval."""
        if not getattr(self, "_transaction_connection", None):
            raise RuntimeError("Une proposition de relance nécessite le verrou de la fiche source.")
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id=%s FOR UPDATE", (request["id"],))
            saved = _row(cursor.fetchone())
            if saved is None:
                cursor.execute("""INSERT INTO provider_requests
                    (id,module_code,record_id,action_code,target_value,reminder_due_at,recipient,subject,body,
                     expected_values_json,original_values_json,confirmed_values_json,events_json,requested_by,status,resolution_note)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'','{}',%s,'{}',%s,'automation','awaiting_approval','')""",
                    (request["id"], request["module_code"], request["record_id"], REMINDER_ACTION, template_code, due_at,
                     recipient, title[:255], json.dumps(request["original_values"], ensure_ascii=False),
                     json.dumps([_event("awaiting_approval", "automation", "Échéance de relance atteinte.")], ensure_ascii=False)))
            elif saved["status"] == "deferred" and saved["reminder_due_at"] <= now:
                events = [*saved["events"], _event("awaiting_approval", "automation", "Échéance reportée atteinte.")]
                cursor.execute("UPDATE provider_requests SET status='awaiting_approval',events_json=%s WHERE id=%s",
                               (json.dumps(events, ensure_ascii=False), request["id"]))
            cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id=%s", (request["id"],))
            return _row(cursor.fetchone())

    def decide_record_mail_reminder(self, *, request_id: str, revision: int, decision: str, actor: str,
                                   due_at: str = "", note: str = "") -> dict:
        if decision not in {"deferred", "ignored", "cancelled"}:
            raise ValueError("Décision de relance invalide.")
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id=%s FOR UPDATE", (request_id,))
            request = _row(cursor.fetchone())
            if not request or request["action_code"] != REMINDER_ACTION:
                raise ValueError("Relance introuvable.")
            if request["status"] not in {"awaiting_approval", "deferred"} or len(request["events"]) != revision:
                raise ValueError("La relance a déjà changé. Actualisez le suivi.")
            if decision == "deferred":
                due = dt.datetime.fromisoformat(due_at.replace("Z", "+00:00"))
                if len(due_at) == 10:
                    due = due.replace(hour=9, tzinfo=ZoneInfo("Europe/Paris"))
                if due.tzinfo is None:
                    raise ValueError("Indiquez une échéance avec son fuseau horaire.")
                due = due.astimezone(dt.timezone.utc)
                if due <= dt.datetime.now(dt.timezone.utc):
                    raise ValueError("La nouvelle échéance doit être dans le futur.")
                due_at = due.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
                note = f"{note}\nNouvelle échéance UTC : {due_at}".strip()
            events = [*request["events"], _event(decision, actor, note)]
            cursor.execute("""UPDATE provider_requests SET status=%s,reminder_due_at=%s,events_json=%s,
                resolved_by=%s,resolution_note=%s,resolved_at=IF(%s='deferred',NULL,UTC_TIMESTAMP()) WHERE id=%s""",
                (decision, due_at or request["reminder_due_at"], json.dumps(events, ensure_ascii=False), actor, note[:2000], decision, request_id))
            self._cancel_notification_tasks(cursor, source_service_code=request["module_code"], source_record_id=request["record_id"],
                                             trigger_field_key=REMINDER_NOTIFICATION_FIELD, trigger_value_prefix=request_id + ":")
            cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id=%s", (request_id,))
            result = _row(cursor.fetchone())
            conn.commit()
            return result

    def close_quote_followup(self, cursor, module_code, record_id, values, *, actor, deleting):
        request_id = self.record_mail_id(module_code, record_id)
        cursor.execute("SELECT status, sent_at, events_json FROM provider_requests WHERE id=%s FOR UPDATE", (request_id,))
        mail = cursor.fetchone()
        if mail and mail[0] in {"sending", "pending"}:
            raise ValueError("Vérifiez la remise du courrier avant de poursuivre.")
        if deleting:
            if (values.get("statut") not in {"Brouillon", "À valider"} or values.get("date_envoi")
                    or (mail and (mail[1] or mail[0] not in {"cancelled", "awaiting_approval"}))):
                raise ValueError("Seul un brouillon sans envoi peut être supprimé. Utilisez Annuler la demande.")
            if mail:
                cursor.execute("DELETE FROM provider_requests WHERE id=%s", (request_id,))
        elif mail:
            events = json.loads(mail[2])
            events.append(_event("quote_cancelled", actor))
            cursor.execute("UPDATE provider_requests SET events_json=%s, status=IF(status='awaiting_approval','cancelled',status) WHERE id=%s",
                           (json.dumps(events, ensure_ascii=False), request_id))
        self._cancel_notification_tasks(cursor, source_service_code=module_code, source_record_id=record_id)

    @staticmethod
    def record_mail_id(module_code: str, record_id: str) -> str:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"itops:record-mail:{module_code.strip().lower()}:{record_id.strip().lower()}").hex

    def change_record_mail(self, *, module_code, record_id, actor, action, revision, content=None, reminder_id=""):
        """Serialize the initial letter and its approval against the source record."""
        request_id = reminder_id or self.record_mail_id(module_code, record_id)
        allowed, target = _MAIL_TRANSITIONS[action]
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                if action not in {"delivered", "uncertain"} and not (reminder_id and action == "verified"):
                    cursor.execute("""SELECT payload_json FROM custom_service_records WHERE service_code=%s AND id=%s
                        AND trashed_at IS NULL AND sync_status <> 'trashed' FOR UPDATE""", (module_code, record_id))
                    record = cursor.fetchone()
                    if not record:
                        raise ValueError("Fiche indisponible.")
                    if module_code == "demandes_de_devis" and json.loads(record[0]).get("statut") == "Annulée" and action in {"prepare", "approve", "save", "retry"}:
                        raise ValueError("La demande de devis est annulée.")
                cursor.execute("SELECT status, events_json FROM provider_requests WHERE id=%s FOR UPDATE", (request_id,))
                current = cursor.fetchone()
                current_status, raw_events = current or ("", "[]")
                if reminder_id:
                    cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id=%s", (request_id,))
                    reminder = _row(cursor.fetchone())
                    if not reminder or reminder["module_code"] != module_code or reminder["record_id"] != record_id or reminder["action_code"] != REMINDER_ACTION:
                        raise ValueError("Relance introuvable pour cette fiche.")
                    if action in {"prepare", "save", "approve"}:
                        require_current_reminder(self, reminder, record={"id": record_id, "values": json.loads(record[0])})
                    if action == "retry" and (reason := reminder_block_reason(self, reminder, record={"id": record_id, "values": json.loads(record[0])})):
                        raise ValueError(reason)
                    if content and "original_values" in content:
                        content = {**content, "original_values": {**content["original_values"], "mail_reminder": json.dumps(reminder_metadata(reminder))}}
                events = json.loads(raw_events)
                if current_status not in allowed or revision != len(events):
                    raise ValueError("Le courrier a changé. Rouvrez son aperçu.")
                events.append(_event(target, actor, action))
                history = json.dumps(events, ensure_ascii=False)
                if content is None:
                    cursor.execute("""UPDATE provider_requests SET events_json=%s, status=%s,
                        sent_at=IF(%s='sent', UTC_TIMESTAMP(), sent_at) WHERE id=%s""",
                                   (history, target, target, request_id))
                elif current:
                    cursor.execute("""UPDATE provider_requests SET target_value=%s, recipient=%s, subject=%s, body=%s,
                        events_json=%s, original_values_json=COALESCE(%s,original_values_json), status=%s WHERE id=%s""",
                                   (content["target_value"], content["recipient"], content["subject"], content["body"], history,
                                    json.dumps(content["original_values"], ensure_ascii=False) if "original_values" in content else None,
                                    target, request_id))
                else:
                    cursor.execute("""INSERT INTO provider_requests (id,module_code,record_id,action_code,target_value,
                        recipient,subject,body,events_json,original_values_json,requested_by,status,expected_values_json,
                        confirmed_values_json,resolution_note) VALUES (%s,%s,%s,'record_mail',%s,%s,%s,%s,%s,%s,%s,%s,'{}','{}','')""",
                                   (request_id, module_code, record_id, content["target_value"], content["recipient"],
                                    content["subject"], content["body"], history,
                                    json.dumps(content["original_values"], ensure_ascii=False), actor, target))
                if reminder_id and target != "awaiting_approval":
                    self._cancel_notification_tasks(cursor, source_service_code=module_code, source_record_id=record_id,
                                                     trigger_field_key=REMINDER_NOTIFICATION_FIELD, trigger_value_prefix=reminder_id + ":")
                cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id=%s", (request_id,))
                saved = _row(cursor.fetchone())
            conn.commit()
        return saved

    def _provider_request_record(self, record_id: str) -> dict | None:
        return next(iter(self.list_custom_service_records(service_code="emails", record_id=record_id)), None)

    @staticmethod
    def _save_email_changes(cursor, *, record_id: str, current: dict, changes: dict[str, str], actor: str) -> None:
        updated = dict(current)
        for key, value in changes.items():
            old_value = str(updated.get(key) or "")
            updated[key] = value
            if old_value != str(value):
                cursor.execute("""INSERT INTO custom_service_record_history
                    (service_code, record_id, field_key, old_value, new_value, changed_at, changed_by, change_source)
                    VALUES ('emails', %s, %s, %s, %s, UTC_TIMESTAMP(), %s, 'provider_request')""",
                    (record_id, key, old_value, value, actor))
        if changes:
            cursor.execute("UPDATE custom_service_records SET payload_json = %s, updated_at = UTC_TIMESTAMP() WHERE id = %s",
                           (json.dumps(updated, ensure_ascii=False), record_id))

    def open_mail_provider_requests(self) -> list[dict]:
        """Check all open account operations independently of history pagination."""
        self._ensure_database()
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute("""SELECT id, record_id, action_code, target_value, status FROM provider_requests
                              WHERE module_code = 'emails' AND status IN ('pending', 'sent', 'partial')
                              AND action_code IN ('create', 'delete', 'reset_password', 'add_alias')""")
            return [dict(zip(("id", "record_id", "action_code", "target_value", "status"), row))
                    for row in cursor.fetchall() or []]

    def list_provider_requests(self, *, module_code: str = "", record_id: str = "", limit: int = 500) -> list[dict]:
        self._ensure_database()
        conditions = []
        params: list[object] = []
        if module_code:
            conditions.append("module_code = %s")
            params.append(str(module_code).strip().lower())
        if record_id:
            conditions.append("record_id = %s")
            params.append(str(record_id).strip())
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(f"SELECT {_SELECT} FROM provider_requests{where} ORDER BY created_at DESC LIMIT %s", (*params, max(1, min(1000, int(limit)))))
                return [_row(item) for item in cursor.fetchall() or []]

    def get_provider_request(self, *, request_id: str) -> dict | None:
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id = %s", (str(request_id).strip(),))
                return _row(cursor.fetchone())

    def create_provider_request(self, *, module_code: str, record_id: str, action_code: str, target_value: str, reminder_due_at: str = "", recipient: str, subject: str, body: str, expected_values: dict, confirmed_values: dict, requested_by: str, cc: str = "") -> dict:
        from monitoring.services.mail_addresses import normalize_email_addresses
        cc = ", ".join(normalize_email_addresses(cc))
        request_id = uuid.uuid4().hex
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("""INSERT INTO provider_requests
                    (id, module_code, record_id, action_code, target_value, reminder_due_at, recipient, subject, body, cc,
                     expected_values_json, original_values_json, confirmed_values_json, events_json, requested_by, status, resolution_note)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', '')""",
                    (request_id, module_code, record_id, action_code, target_value, str(reminder_due_at or "").strip() or None, recipient, subject, body, cc,
                     json.dumps(expected_values, ensure_ascii=False), json.dumps(expected_values, ensure_ascii=False), json.dumps(confirmed_values, ensure_ascii=False),
                     json.dumps([_event("pending", requested_by)], ensure_ascii=False), requested_by))
                conn.commit()
        return self.get_provider_request(request_id=request_id)

    def _attach_pending_email(self, cursor, request: dict) -> dict:
        """Create and link the inventory record in the caller's transaction."""
        address = request["target_value"]
        cursor.execute("SELECT payload_json FROM custom_service_records WHERE service_code='emails' AND trashed_at IS NULL FOR UPDATE")
        if any(mail_target_occupied("create", address, json.loads(raw or "{}"), same_record=False)
               for (raw,) in cursor.fetchall()):
            raise ValueError("Cette adresse ou cet alias existe déjà dans Emails.")
        values = {**request["confirmed_values"], "address": address, "status": CREATION_PENDING}
        service = self.get_custom_service(code="emails")
        if service and service.get("fields"):
            values = validate_record_values(fields=service["fields"], values=values, fill_defaults=True)
        record = self.save_custom_service_record(
            service_code="emails", values=values, children=None,
            changed_by=request["requested_by"], change_source="automation",
        )
        expected, confirmed = mail_request_changes(
            action="create", record=record, target_value=address, account_type=values["type_compte"],
        )
        cursor.execute("""UPDATE provider_requests SET record_id=%s, expected_values_json=%s, confirmed_values_json=%s
                          WHERE id=%s AND record_id=''""",
                       (record["id"], json.dumps(expected, ensure_ascii=False),
                        json.dumps(confirmed, ensure_ascii=False), request["id"]))
        if cursor.rowcount != 1:
            raise ValueError("Cette demande est déjà rattachée à une fiche.")
        return record

    def _stage_email_status(self, cursor, request: dict, pending: str) -> None:
        cursor.execute("SELECT payload_json FROM custom_service_records WHERE id = %s AND service_code = 'emails' AND trashed_at IS NULL FOR UPDATE", (request["record_id"],))
        record_row = cursor.fetchone()
        if not record_row:
            raise ValueError("Compte mail introuvable.")
        values = json.loads(record_row[0] or "{}")
        if str(values.get("address") or "").strip().lower() != request["target_value"].strip().lower():
            raise ValueError("Adresse modifiée depuis la demande.")
        changes = confirmed_mail_changes(
            action=request["action_code"], target_value=request["target_value"],
            expected=request["expected_values"], confirmed={"status": pending}, current=values,
        )
        self._save_email_changes(cursor, record_id=request["record_id"], current=values,
                                 changes=changes, actor=request["requested_by"])
        request["expected_values"]["status"] = pending
        cursor.execute("UPDATE provider_requests SET expected_values_json = %s WHERE id = %s", (json.dumps(request["expected_values"], ensure_ascii=False), request["id"]))

    def _index_provider_email(self, record_id: str) -> dict:
        record = self._provider_request_record(record_id)
        service = self.get_custom_service(code="emails")
        if record and service:
            upsert_record_index(manager=self, service=service, record=record)
        return record

    def ensure_provider_creation_record(self, *, request_id: str) -> dict:
        """Automation action. Lock and recheck the delivered request before writing."""
        if not getattr(self, "_transaction_connection", None):
            raise ValueError("Transaction de création requise.")
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id=%s FOR UPDATE", (request_id,))
            request = _row(cursor.fetchone())
            if (not request or request["module_code"] != "emails" or request["action_code"] != "create"
                    or request["status"] not in {"sent", "partial"}):
                raise ValueError("Demande de création envoyée introuvable.")
            if not request["record_id"]:
                return self._attach_pending_email(cursor, request)
            self._stage_email_status(cursor, request, CREATION_PENDING)
        return self._index_provider_email(request["record_id"])

    def mark_provider_request_sent(self, *, request_id: str, sent_by: str = "") -> dict:
        """Record delivery and stage the corresponding inventory status."""
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id = %s FOR UPDATE", (request_id,))
                request = _row(cursor.fetchone())
                if not request:
                    raise ValueError("Demande introuvable.")
                if not (request["action_code"] in {"record_mail", REMINDER_ACTION} and request["status"] == "sending"):
                    require_followup_transition(request["status"], "sent")
                stage = request["module_code"] == "emails" and request["action_code"] == "delete"
                if stage:
                    self._stage_email_status(cursor, request, "A supprimer")
                events = [*request["events"], _event("sent", sent_by or request["requested_by"])]
                cursor.execute("UPDATE provider_requests SET status = 'sent', sent_at = UTC_TIMESTAMP(), events_json = %s WHERE id = %s", (json.dumps(events, ensure_ascii=False), request_id))
                conn.commit()
        if stage:
            self._index_provider_email(request["record_id"])
        return self.get_provider_request(request_id=request_id)

    def cancel_pending_provider_request(self, *, request_id: str, resolved_by: str) -> dict:
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id = %s FOR UPDATE", (request_id,))
                request = _row(cursor.fetchone())
                if not request:
                    raise ValueError("Demande introuvable.")
                require_followup_transition(request["status"], "cancelled")
                events = [*request["events"], _event("cancelled", resolved_by)]
                cursor.execute("""UPDATE provider_requests SET status = 'cancelled', resolved_by = %s,
                    resolved_at = UTC_TIMESTAMP(), events_json = %s WHERE id = %s""", (resolved_by, json.dumps(events, ensure_ascii=False), request_id))
                conn.commit()
        return self.get_provider_request(request_id=request_id)

    @staticmethod
    def _save_resolution(cursor, request, resolution, resolved_by, note):
        request_id = request["id"]
        events = [*request["events"], _event(resolution, resolved_by, note)]
        cursor.execute("""UPDATE provider_requests SET status = %s, resolved_by = %s,
            resolution_note = CASE WHEN %s <> '' THEN %s ELSE resolution_note END,
            resolved_at = CASE WHEN %s = 'partial' THEN NULL ELSE UTC_TIMESTAMP() END,
            events_json = %s WHERE id = %s""",
            (resolution, resolved_by, str(note or "")[:2000], str(note or "")[:2000], resolution,
             json.dumps(events, ensure_ascii=False), request_id))

    def complete_provider_request_from_record(self, *, record_id, action, previous, current, actor):
        """Participate in the manual record transaction without writing the record again."""
        if not getattr(self, "_transaction_connection", None):
            raise ValueError("Transaction de fiche requise.")
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute(f"""SELECT {_SELECT} FROM provider_requests
                WHERE module_code='emails' AND record_id=%s AND action_code=%s
                AND status IN ('sent', 'partial') FOR UPDATE""", (record_id, action))
            rows = cursor.fetchall()
            if len(rows) != 1:
                return None
            request = _row(rows[0])
            if not matches_mail_completion(request, previous, current):
                return None
            if action == "create" and self._mail_target_occupied(cursor, request):
                return None
            require_followup_transition(request["status"], "done")
            self._save_resolution(cursor, request, "done", actor,
                                  f"Réalisation validée depuis la fiche Emails ({previous['status']} → {current['status']}).")
            return self.get_provider_request(request_id=request["id"])

    @staticmethod
    def _mail_target_occupied(cursor, request):
        cursor.execute("SELECT id, payload_json FROM custom_service_records WHERE service_code = 'emails' AND trashed_at IS NULL FOR UPDATE")
        return any(mail_target_occupied(
            request["action_code"], request["target_value"], json.loads(raw_values or "{}"),
            same_record=str(existing_id) == request["record_id"],
        ) for existing_id, raw_values in cursor.fetchall() or [])

    def resolve_provider_request(self, *, request_id: str, resolution: str, resolved_by: str, note: str = "", accept_current: bool = False) -> dict:
        if resolution not in {"done", "partial", "rejected"}:
            raise ValueError("Décision invalide.")
        self._ensure_database()
        changed_record_id = ""
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(f"SELECT {_SELECT} FROM provider_requests WHERE id = %s FOR UPDATE", (request_id,))
                request = _row(cursor.fetchone())
                if not request:
                    raise ValueError("Demande introuvable.")
                require_followup_transition(request["status"], resolution)
                if resolution == "done":
                    if request["module_code"] != "emails":
                        raise ValueError("Module sans adaptateur de validation.")
                    changes = request["confirmed_values"]
                    if request["record_id"] and request["action_code"] in {"create", "add_alias"}:
                        if self._mail_target_occupied(cursor, request):
                            raise ValueError("Cette adresse ou cet alias existe déjà dans Emails.")
                    if changes and request["record_id"]:
                        changed_record_id = request["record_id"]
                        cursor.execute("SELECT payload_json FROM custom_service_records WHERE id = %s AND service_code = 'emails' AND trashed_at IS NULL FOR UPDATE", (changed_record_id,))
                        record_row = cursor.fetchone()
                        if not record_row:
                            raise ValueError("Compte mail introuvable.")
                        values = json.loads(record_row[0] or "{}")
                        changes = confirmed_mail_changes(
                            action=request["action_code"], target_value=request["target_value"],
                            expected=request["expected_values"], confirmed=changes,
                            current=values, accept_current=accept_current,
                        )
                        self._save_email_changes(cursor, record_id=changed_record_id, current=values,
                                                 changes=changes, actor=resolved_by)
                elif (resolution == "rejected" and request["module_code"] == "emails"
                      and request["record_id"] and request["action_code"] in {"create", "delete"}):
                    changed_record_id = request["record_id"]
                    cursor.execute("SELECT payload_json FROM custom_service_records WHERE id = %s AND service_code = 'emails' AND trashed_at IS NULL FOR UPDATE", (changed_record_id,))
                    record_row = cursor.fetchone()
                    if not record_row:
                        raise ValueError("Compte mail introuvable.")
                    values = json.loads(record_row[0] or "{}")
                    changes = rejected_mail_changes(
                        action=request["action_code"], current=values,
                        expected=request["expected_values"], original=request["original_values"],
                    )
                    self._save_email_changes(cursor, record_id=changed_record_id, current=values,
                                             changes=changes, actor=resolved_by)
                self._save_resolution(cursor, request, resolution, resolved_by, note)
                conn.commit()
        if changed_record_id:
            self._index_provider_email(changed_record_id)
        return self.get_provider_request(request_id=request_id)
