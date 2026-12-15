from email.message import EmailMessage
import smtplib

from monitoring.config.settings import NotificationSettings
from monitoring.utils.notifications import send_alert_email


class DummySMTP:
    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.starttls_called = False
        self.login_called = False
        self.ehlo_called = 0
        self.sent = []
        self._has_auth = True

    def ehlo_or_helo_if_needed(self):
        self.ehlo_called += 1

    def has_extn(self, name):
        return self._has_auth if str(name).lower() == "auth" else False

    def starttls(self, context=None):
        self.starttls_called = True

    def login(self, user, password):
        self.login_called = True
        self.login_user = user
        self.login_password = password

    def send_message(self, msg: EmailMessage):
        self.sent.append(msg)

    def quit(self):
        pass


def test_smtp_leaves_two_blank_lines_before_server_footer(monkeypatch):
    from email import policy
    from email.parser import BytesParser

    smtp = DummySMTP("", 0)
    monkeypatch.setattr(smtplib, "SMTP", lambda *args, **kwargs: smtp)
    settings = NotificationSettings(smtp_host="smtp.example.org", smtp_auth_enabled=False,
                                    use_tls=False, user="it@example.org", recipients="a@example.org")
    for kind in ("provider", "internal"):
        for ending in ("", "\n", "\r\n \r\n\r\n\r\n"):
            send_alert_email("Test", "Bonjour,\n\nMerci à vous." + ending, settings=settings, sender_kind=kind)
            wire = smtp.sent[-1].as_bytes(policy=policy.SMTP)
            message = BytesParser(policy=policy.default).parsebytes(wire)
            assert message.get_content() == "Bonjour,\r\n\r\nMerci à vous.\r\n\r\n\r\n"


def test_send_alert_email_sends_with_auth(monkeypatch):
    smtp = DummySMTP("", 0)

    def smtp_factory(host, port, timeout=None):
        assert host == "smtp.example.com"
        assert port == 25
        return smtp

    monkeypatch.setattr("smtplib.SMTP", smtp_factory)

    settings = NotificationSettings(
        smtp_host="smtp.example.com",
        smtp_port=25,
        smtp_auth_enabled=True,
        user="user",
        password="pwd",
        use_tls=True,
        recipients="a@example.com",
    )

    send_alert_email("Sub", "Body", settings=settings)

    assert smtp.starttls_called is True
    assert smtp.login_called is True
    assert len(smtp.sent) == 1
    msg = smtp.sent[0]
    assert msg["Subject"] == "Sub"
    assert msg["To"] == "a@example.com"


def test_send_alert_email_sends_without_auth_when_disabled(monkeypatch):
    smtp = DummySMTP("", 0)

    def smtp_factory(host, port, timeout=None):
        return smtp

    monkeypatch.setattr("smtplib.SMTP", smtp_factory)

    settings = NotificationSettings(
        smtp_host="smtp.example.com",
        smtp_port=25,
        smtp_auth_enabled=False,
        user="user",
        password="pwd",
        use_tls=False,
        recipients="a@example.com",
    )

    send_alert_email("Sub", "Body", settings=settings)

    assert smtp.login_called is False
    assert len(smtp.sent) == 1


def test_send_alert_email_uses_distinct_sender_identities(monkeypatch):
    smtp = DummySMTP("", 0)
    monkeypatch.setattr("smtplib.SMTP", lambda *args, **kwargs: smtp)
    settings = NotificationSettings(
        smtp_host="smtp.example.com",
        user="login@example.com",
        recipients="agent@example.com",
        internal_sender_name="ITops Notifications",
        internal_sender_address="notifications@example.com",
        provider_sender_name="Service informatique - Demandes",
        provider_sender_address="demandes@example.com",
    )

    send_alert_email("Rappel", "Interne", settings=settings)
    send_alert_email("Demande", "Prestataire", settings=settings, recipients=["prestataire@example.com"], sender_kind="provider")

    assert smtp.sent[0]["From"] == "ITops Notifications <notifications@example.com>"
    assert smtp.sent[1]["From"] == "Service informatique - Demandes <demandes@example.com>"
    assert smtp.sent[1]["To"] == "prestataire@example.com"
    assert smtp.login_called is False


def test_send_alert_email_raises_when_auth_method_is_not_supported(monkeypatch):
    smtp = DummySMTP("", 0)

    def _login(_user, _password):
        raise smtplib.SMTPException("No suitable authentication method found.")

    smtp.login = _login  # type: ignore[assignment]

    def smtp_factory(host, port, timeout=None):
        return smtp

    monkeypatch.setattr("smtplib.SMTP", smtp_factory)

    settings = NotificationSettings(
        smtp_host="smtp.example.com",
        smtp_port=25,
        smtp_auth_enabled=True,
        user="user",
        password="pwd",
        use_tls=False,
        recipients="a@example.com",
    )

    try:
        send_alert_email("Sub", "Body", settings=settings)
    except RuntimeError as exc:
        assert "Echec SMTP" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError")
    assert len(smtp.sent) == 0


def test_send_alert_email_raises_when_authentication_fails(monkeypatch):
    smtp = DummySMTP("", 0)

    def _login(_user, _password):
        raise smtplib.SMTPAuthenticationError(535, b"5.7.3 Authentication unsuccessful")

    smtp.login = _login  # type: ignore[assignment]

    def smtp_factory(host, port, timeout=None):
        return smtp

    monkeypatch.setattr("smtplib.SMTP", smtp_factory)

    settings = NotificationSettings(
        smtp_host="smtp.example.com",
        smtp_port=25,
        smtp_auth_enabled=True,
        user="user",
        password="pwd",
        use_tls=False,
        recipients="a@example.com",
    )

    try:
        send_alert_email("Sub", "Body", settings=settings)
    except RuntimeError as exc:
        assert "Echec authentification SMTP (535)" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError")
    assert len(smtp.sent) == 0


def test_send_alert_email_auth_enabled_requires_credentials(monkeypatch):
    def fail(*a, **k):
        raise AssertionError("SMTP should not be called")

    monkeypatch.setattr("smtplib.SMTP", fail)

    settings = NotificationSettings(
        smtp_host="smtp.example.com",
        smtp_port=25,
        smtp_auth_enabled=True,
        recipients="a@example.com",
    )

    try:
        send_alert_email("Sub", "Body", settings=settings)
    except RuntimeError as exc:
        assert "identifiant ou mot de passe manquant" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError")


def test_send_alert_email_missing_params(monkeypatch):
    def fail(*a, **k):
        raise AssertionError("SMTP should not be called")

    monkeypatch.setattr("smtplib.SMTP", fail)

    settings = NotificationSettings()
    send_alert_email("S", "B", settings=settings)
