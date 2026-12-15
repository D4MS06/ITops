import imaplib
from email import message_from_bytes
from types import SimpleNamespace

import pytest

from monitoring.config.settings import NotificationSettings
from monitoring.config.settings_codec import build_notification_settings_kwargs, build_settings_payload
from monitoring.services.sent_mail_archive import ArchivePreflightError, _mailbox_argument
from monitoring.utils.notifications import send_alert_email


def setup_transports(monkeypatch, *, login_error=False, smtp_error=False, append_status="OK", folder_status="OK"):
    events, copies, deliveries = [], [], []

    class Imap:
        def __init__(self, host, port, **kwargs):
            assert (host, port) == ("exchange.example.org", 993)
            assert kwargs["ssl_context"].check_hostname
            events.append("connect")

        def login(self, user, password):
            assert (user, password) == ("account@example.org", "secret")
            if login_error:
                raise imaplib.IMAP4.error("secret server diagnostic")
            return "OK", []

        def select(self, folder, readonly):
            assert folder == '"Sent Items"' and readonly
            events.append("select")
            return folder_status, []

        def append(self, folder, flags, date, message):
            events.append("append")
            if isinstance(append_status, Exception):
                raise append_status
            copies.append(message)
            assert flags == "(\\Seen)"
            return append_status, []

        def logout(self):
            events.append("logout")

    def deliver(message):
        events.append("send")
        if smtp_error:
            raise OSError("SMTP down")
        deliveries.append(message)

    monkeypatch.setattr("monitoring.services.sent_mail_archive.imaplib.IMAP4_SSL", Imap)
    monkeypatch.setattr("smtplib.SMTP", lambda *args, **kwargs: SimpleNamespace(
        ehlo_or_helo_if_needed=lambda: None, send_message=deliver, quit=lambda: None))
    settings = NotificationSettings(smtp_host="smtp.example.org", user="account@example.org", password="secret",
                                    recipients="recipient@example.org", sent_copy_enabled=True,
                                    sent_copy_imap_host="exchange.example.org")
    return settings, events, copies, deliveries


@pytest.mark.parametrize("kind", ["internal", "provider"])
def test_all_sender_kinds_archive_same_message_after_smtp(monkeypatch, kind):
    settings, events, copies, deliveries = setup_transports(monkeypatch)
    send_alert_email("Subject", "Body", settings=settings, sender_kind=kind, cc=["copy@example.org"])
    assert events == ["connect", "select", "send", "append", "logout"]
    copied = message_from_bytes(copies[0])
    for header in ("Message-ID", "Date", "From", "To", "Cc", "Subject"):
        assert copied[header] == deliveries[0][header]
    assert copied.get_payload(decode=True).decode().strip() == "Body"


@pytest.mark.parametrize("failure", [{"login_error": True}, {"folder_status": "NO"}])
def test_imap_preflight_failure_blocks_delivery(monkeypatch, failure):
    settings, events, copies, deliveries = setup_transports(monkeypatch, **failure)
    with pytest.raises(ArchivePreflightError, match="Aucun mail envoyé") as error:
        send_alert_email("Subject", "Body", settings=settings)
    expected = "Authentification IMAP" if "login_error" in failure else "Dossier IMAP"
    assert expected in str(error.value)
    assert "secret" not in str(error.value)
    assert "logout" in events
    assert copies == deliveries == []


def test_smtp_failure_does_not_create_sent_copy(monkeypatch):
    settings, events, copies, _ = setup_transports(monkeypatch, smtp_error=True)
    with pytest.raises(RuntimeError, match="SMTP"):
        send_alert_email("Subject", "Body", settings=settings)
    assert copies == []
    assert events[-1] == "logout"


@pytest.mark.parametrize("failure", ["NO", ValueError("secret diagnostic")])
def test_append_failure_is_logged_without_triggering_resend(monkeypatch, caplog, failure):
    settings, _, _, deliveries = setup_transports(monkeypatch, append_status=failure)
    send_alert_email("Subject", "Body", settings=settings)
    assert len(deliveries) == 1
    assert "copie dans les éléments envoyés échouée" in caplog.text
    assert "secret" not in caplog.text


def test_disabled_archive_does_not_connect_to_imap(monkeypatch):
    settings, events, copies, deliveries = setup_transports(monkeypatch)
    settings.sent_copy_enabled = False
    send_alert_email("Subject", "Body", settings=settings)
    assert events == ["send"]
    assert copies == [] and len(deliveries) == 1


def test_settings_roundtrip_preserves_archive_without_exposing_password():
    settings = NotificationSettings(sent_copy_enabled=True, sent_copy_imap_host="exchange.example.org",
                                    sent_copy_imap_port=1993, sent_copy_folder="Éléments envoyés", password="secret")
    payload = build_settings_payload(settings)
    assert "secret" not in str(payload)
    restored = NotificationSettings(**build_notification_settings_kwargs(payload))
    assert restored.sent_copy_enabled
    assert restored.sent_copy_imap_host == settings.sent_copy_imap_host
    assert restored.sent_copy_imap_port == 1993
    assert restored.sent_copy_folder == "Éléments envoyés"


def test_mailbox_names_are_encoded_and_quoted():
    assert _mailbox_argument("\u03ee") == '"&A+4-"'
    assert _mailbox_argument("Éléments envoyés") == '"&AMk-l&AOk-ments envoy&AOk-s"'
    assert _mailbox_argument('Sent & "copy"') == '"Sent &- \\"copy\\""'
    with pytest.raises(ValueError):
        _mailbox_argument("Sent\r\nInjected")
