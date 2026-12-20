"""Internal SSH primitives. Call only with authorized inventory and vault records."""
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import uuid4

import asyncssh

from monitoring.config.settings_secrets import read_credential_fields, store_credential_fields


@dataclass(frozen=True)
class KeyRecord:
    reference: str
    public_key: str
    fingerprint: str


def provision_key(store, device_id: str, account_id: str, login: str, *,
                  algorithm="ssh-ed25519", source=None, passphrase=None) -> KeyRecord:
    """Stage a fresh version without replacing the current credential."""
    if not all(value.strip() for value in (device_id, account_id, login)):
        raise ValueError("Association SSH incomplète")
    if source is not None:
        if not source or len(source) > 65536:
            raise ValueError("Taille de clé invalide")
        key = asyncssh.import_private_key(source, passphrase)
    elif algorithm == "ssh-ed25519":
        key = asyncssh.generate_private_key(algorithm)
    elif algorithm in ("rsa-3072", "rsa-4096"):
        key = asyncssh.generate_private_key("ssh-rsa", key_size=int(algorithm[4:]))
    else:
        raise ValueError("Algorithme non pris en charge")
    if key.get_algorithm() == "ssh-rsa":
        if key.pyca_key.key_size not in (3072, 4096):
            raise ValueError("Taille RSA non autorisée")
    elif key.get_algorithm() != "ssh-ed25519":
        raise ValueError("Algorithme non autorisé")
    key.set_comment(None)
    record = KeyRecord(uuid4().hex, key.export_public_key().decode().strip(), key.get_fingerprint())
    store_credential_fields(store, "ssh-key:" + record.reference, {
        "device": device_id, "account": account_id, "login": login,
        "private": key.export_private_key().decode("ascii"),
    })
    return record


def load_signer(store, record: KeyRecord, device_id: str, account_id: str, login: str):
    fields = read_credential_fields(store, "ssh-key:" + record.reference)
    if (fields.get("device"), fields.get("account"), fields.get("login")) != (device_id, account_id, login):
        raise ValueError("Association SSH invalide")
    key = asyncssh.import_private_key(fields["private"])
    if key.get_fingerprint() != record.fingerprint:
        raise ValueError("Empreinte de clé utilisateur invalide")
    if key.export_public_key().decode().strip() != record.public_key:
        raise ValueError("Clé publique incohérente.")
    return key


@asynccontextmanager
async def ssh_connection(host, port, login, host_public_key, *, signer=None, password=None):
    """Use one explicitly chosen credential and a previously approved host key."""
    if (signer is None and not password) or (signer is not None and password is not None):
        raise ValueError("Choisir une seule méthode SSH")
    trusted = asyncssh.import_public_key(host_public_key)
    async with asyncssh.connect(
        host, port, username=login, config=None, known_hosts=([trusted], [], []),
        client_keys=[signer] if signer else None, agent_path=None, agent_forwarding=False,
        password=password, preferred_auth="publickey" if signer else "password",
        disable_trivial_auth=True, kbdint_auth=False, connect_timeout=10, login_timeout=15,
    ) as connection:
        yield connection


@asynccontextmanager
async def open_terminal(host, port, login, host_public_key, *, signer=None, password=None):
    async with ssh_connection(host, port, login, host_public_key, signer=signer, password=password) as connection:
        async with connection.create_process(term_type="xterm-256color", term_size=(80, 24),
                                             encoding=None) as process:
            yield process


def authorized_terminal(*, manager, devices, subject, row, fields, actions, check_only=False, expected_login=None):
    """Resolve server-side inventory data before constructing an SSH transport.

    Call outside the event loop. Never accept a browser-supplied row or schema.
    """
    from monitoring.config.settings import _secrets_store
    from monitoring.services.device_action_policy import active_builtin_accesses

    if not subject or "ssh" not in active_builtin_accesses(fields=fields, actions=actions, row=row):
        raise PermissionError("Terminal SSH indisponible")
    dtype = row["device_type"]
    device_id = row["id"]
    binding = manager.resolve_ssh_binding(subject=subject, dtype=dtype, device_id=device_id)
    if row["ip"] != binding.address:
        raise PermissionError("Adresse modifiee")
    account = "" if binding.slot == "access-ssh" else binding.account_id
    if not binding.account_id or binding.slot != devices._access_slot("ssh", account):
        raise PermissionError("Association invalide")
    pair = devices.get_access_credentials(dtype=dtype, device_id=device_id, access="ssh",
                                          ssh_account_id=account)
    login = pair["login"]
    if not login.strip() or (expected_login is not None and expected_login != login):
        raise PermissionError("Compte SSH absent")
    if binding.method == "password" and not pair["password"]:
        raise PermissionError("Mot de passe SSH absent")
    if check_only:
        return binding, login
    args = (binding.address, binding.port, login, binding.host_key)
    if binding.method == "key":
        record = KeyRecord(binding.key_id, binding.public_key, binding.fingerprint)
        signer = load_signer(_secrets_store(legacy=False), record, device_id, binding.account_id, login)
        return binding, open_terminal(*args, signer=signer)
    if binding.method != "password":
        raise PermissionError("Identifiant SSH indisponible")
    return binding, open_terminal(*args, password=pair["password"])


def validate_terminal_config(values, credentials):
    """Only accept a single public host key from an independently trusted source."""
    if values["enabled"]:
        if not credentials["login"].strip() or not credentials["password"]:
            raise ValueError("Enregistrez d’abord les identifiants SSH de cet équipement.")
        if not values["roles"]:
            raise ValueError("Sélectionnez un rôle autorisé.")
    raw = values["approved_key"].strip()
    if not raw and not values["enabled"]:
        return {**values, "approved_key": ""}
    if len(raw.splitlines()) != 1 or not raw.startswith(("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-")):
        raise ValueError("Une clé publique d’hôte OpenSSH est requise.")
    try:
        key = asyncssh.import_public_key(raw)
    except (ValueError, asyncssh.KeyImportError) as exc:
        raise ValueError("Clé publique d’hôte invalide.") from exc
    return {**values, "approved_key": canonical_host_key(key)}


def canonical_host_key(key):
    """Apply the same policy before discovery, pinning and manual enrollment."""
    algorithm = key.get_algorithm()
    if algorithm not in {"ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256",
                         "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521"}:
        raise ValueError("Type de clé d’hôte non pris en charge.")
    if algorithm == "ssh-rsa" and key.pyca_key.key_size < 2048:
        raise ValueError("Clé RSA trop courte.")
    key.set_comment(None)
    return key.export_public_key().decode().strip()
