"""Copy successful deliveries into the SMTP account's existing IMAP folder."""

import base64
import imaplib
import logging
import ssl
from contextlib import contextmanager
from collections.abc import Callable, Iterator
from email.message import EmailMessage
from email.policy import SMTP

from monitoring.config.settings import NotificationSettings

logger = logging.getLogger(__name__)


class ArchivePreflightError(RuntimeError):
    """Public diagnostic only. Never include a server response or credentials."""


def _mailbox_argument(folder: str) -> str:
    """Quote an IMAP modified UTF-7 mailbox name, including French folder names."""
    if not folder or any(ord(char) < 32 or ord(char) == 127 for char in folder):
        raise ValueError("Dossier IMAP invalide.")
    parts, pending = [], []

    def flush() -> None:
        if pending:
            raw = "".join(pending).encode("utf-16-be")
            encoded = base64.b64encode(raw, altchars=b"+,").decode("ascii").rstrip("=")
            parts.append(f"&{encoded}-")
            pending.clear()

    for char in folder:
        if 32 <= ord(char) <= 126:
            flush()
            parts.append("&-" if char == "&" else char)
        else:
            pending.append(char)
    flush()
    return '"' + "".join(parts).replace("\\", "\\\\").replace('"', '\\"') + '"'


@contextmanager
def sent_mail_archive(settings: NotificationSettings) -> Iterator[Callable[[EmailMessage], None]]:
    """Check IMAP before delivery; never turn an archive failure into an SMTP retry."""
    if not getattr(settings, "sent_copy_enabled", False):
        yield lambda message: None
        return
    host = str(settings.sent_copy_imap_host or "").strip()
    if not host or not settings.user or not settings.password:
        raise ArchivePreflightError("Copie des éléments envoyés : serveur IMAP ou identifiants manquants. Aucun mail envoyé.")
    try:
        folder = _mailbox_argument(settings.sent_copy_folder)
    except ValueError:
        raise ArchivePreflightError("Nom du dossier IMAP invalide. Aucun mail envoyé.") from None
    client = None
    try:
        failure = "Connexion au serveur IMAP impossible."
        try:
            client = imaplib.IMAP4_SSL(host, settings.sent_copy_imap_port,
                                      ssl_context=ssl.create_default_context(), timeout=20)
            failure = "Authentification IMAP impossible."
            status, _ = client.login(settings.user, settings.password)
            if status != "OK":
                raise RuntimeError("IMAP authentication failed")
            failure = "Dossier IMAP des éléments envoyés inaccessible. Vérifiez son nom dans les paramètres SMTP."
            status, _ = client.select(folder, readonly=True)
            if status != "OK":
                raise RuntimeError("IMAP folder unavailable")
        except (OSError, imaplib.IMAP4.error, RuntimeError, ValueError):
            raise ArchivePreflightError(f"{failure} Aucun mail envoyé.") from None

        def append(message: EmailMessage) -> None:
            try:
                status, _ = client.append(folder, "(\\Seen)", None, message.as_bytes(policy=SMTP))
                if status != "OK":
                    raise RuntimeError("IMAP append refused")
            except Exception:
                # SMTP already accepted the mail. Raising here would cause callers to resend it.
                logger.error("Mail accepté par SMTP, mais copie dans les éléments envoyés échouée. Ne pas renvoyer le mail pour corriger l'archivage.")

        yield append
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass
