"""Internal SSH primitives. Call only with authorized inventory and vault records."""
import shlex
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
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


class ElevationUnavailable(PermissionError):
    """The target offers neither sudo nor su."""


async def linux_elevation_command(connection, token, su_path=""):
    """Choose one interactive method. Never retry authentication with another tool."""
    from monitoring.services.ssh_prerequisites import missing_tools

    # Only an elevated child emits the per-channel marker. Never parse prompts.
    script = ('[ "$(PATH=/usr/bin:/bin id -u)" = 0 ] && cd /root || exit 1; '
              f"printf '\\036ITOPS-ROOT-{token}\\037'; "
              'if [ -x /bin/bash ]; then exec /bin/bash -il; fi; exec /bin/sh -i')
    if su_path:
        if su_path not in ("/usr/bin/su", "/bin/su"):
            raise ElevationUnavailable
        su, sudo = su_path, None
    else:
        paths = ("/usr/bin/sudo", "/bin/sudo", "/usr/bin/su", "/bin/su")
        missing = await missing_tools(connection, paths)
        sudo = next((path for path in paths[:2] if path not in missing), None)
        su = next((path for path in paths[2:] if path not in missing), None)
    if sudo:
        args = ["-u", "root", "--", "/bin/sh", "-c", script]
        if su:
            probe = await connection.run("LC_ALL=C " + shlex.join([sudo, "-n", "-l", *args]), timeout=8)
            if probe.exit_status not in (0, 1):
                raise ElevationUnavailable
            # A password challenge is inconclusive, not a denial of sudo access.
            if probe.exit_status == 1 and "password is required" not in probe.stderr:
                sudo = None
        if sudo:
            return "sudo", shlex.join([sudo, "-H", *args])
    if su:
        return "su", shlex.join([su, "-", "root", "-c", script])
    raise ElevationUnavailable


@asynccontextmanager
async def interactive_root(connection, su_path=""):
    token = uuid4().hex
    method, command = await linux_elevation_command(connection, token, su_path)
    async with connection.create_process(command=command, term_type="xterm-256color",
                                         term_size=(80, 24), encoding=None) as process:
        process.channel.set_extra_info(itops_root_marker=f"\x1eITOPS-ROOT-{token}\x1f".encode(),
                                       itops_method=method)
        yield process


@asynccontextmanager
async def open_terminal(host, port, login, host_public_key, *, signer=None, password=None, elevated=False):
    if elevated and (not signer or password is not None):
        raise PermissionError
    async with ssh_connection(host, port, login, host_public_key, signer=signer, password=password) as connection:
        if elevated:
            async with interactive_root(connection) as process:
                yield process
            return
        async with connection.create_process(term_type="xterm-256color", term_size=(80, 24),
                                             encoding=None) as process:
            yield process


class AutomationDenied(PermissionError):
    """Fixed, user-facing SSH prerequisites. Never include remote output."""


class CollectionCommands:
    """One forced SSH command per operation, with no PTY and no shell input."""

    def __init__(self, connection, verify):
        self.connection = connection
        self.verify = verify

    async def operation(self, op, **fields):
        import json

        await self.verify()
        result = await self.connection.run("itops-collect", input=json.dumps(dict(op=op, **fields)) + "\n",
                                           timeout=15, check=False)
        if result.exit_status:
            raise ValueError("Opération de collecte refusée.")
        return json.loads(result.stdout)


class CollectionSetupRequired(AutomationDenied):
    """The host lacks the restricted helper."""


class CollectionConfirmationRequired(AutomationDenied):
    """The caller must confirm their ITops password for this device."""


class CollectionPolicyRequired(AutomationDenied):
    """The effective SSH policy cannot authorize collection yet."""


class PersonalAutomationDenied(AutomationDenied):
    """Personal terminal setup cannot resolve this automation refusal."""


def authorized_terminal(*, manager, devices, subject, row, fields, actions, check_only=False, expected_login=None,
                        elevated=False, automation=False):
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
    if automation:
        from monitoring.services.ssh_personal import collection_login, personal_connection
        if row["ip"] != binding.address or elevated:
            raise PermissionError
        if binding.method != "personal":
            raise CollectionPolicyRequired("Accès SSH partagé. Configurez un accès nominatif avec élévation pour votre rôle.")
        if not binding.can_elevate:
            raise CollectionPolicyRequired("Accès nominatif sans élévation. Vérifiez la politique de cet équipement et le droit d’élévation du rôle.")
        if binding.root_keys:
            raise PersonalAutomationDenied("Migration des clés root gérées requise. Conservez votre accès de secours.")
        if binding.su_path:
            raise CollectionSetupRequired("Préparez le serveur avec sudo restreint. Le mode su reste disponible au terminal.")
        login = collection_login(subject, device_id)
        if expected_login is not None and login != expected_login:
            raise PermissionError
        return binding, login if check_only else personal_connection(manager, binding, device_id, login)
    if row["ip"] != binding.address:
        raise PermissionError("Adresse modifiee")
    if elevated and (binding.method not in {"personal", "key"} or not binding.can_elevate):
        raise PermissionError
    if binding.method == "personal":
        from monitoring.services.ssh_personal import login_for, personal_terminal

        login = login_for(subject, device_id, elevated and not binding.su_path)
        if expected_login is not None and login != expected_login:
            raise PermissionError
        binding = replace(binding, elevated=elevated)
        return binding, login if check_only else personal_terminal(manager, binding, device_id, login)
    account = "" if binding.slot == "access-ssh" else binding.account_id
    if not binding.account_id or binding.slot != devices._access_slot("ssh", account):
        raise PermissionError("Association invalide")
    pair = devices.get_access_credentials(dtype=dtype, device_id=device_id, access="ssh",
                                          ssh_account_id=account)
    login = pair["login"]
    if not login.strip() or (expected_login is not None and expected_login != login):
        raise PermissionError("Compte SSH absent")
    if binding.method == "key" and binding.can_elevate:
        if elevated and login == "root":
            raise PermissionError
        binding = replace(binding, elevated=elevated, can_elevate=login != "root")
    if binding.method == "password" and not pair["password"]:
        raise PermissionError("Mot de passe SSH absent")
    if check_only:
        return binding, login
    args = (binding.address, binding.port, login, binding.host_key)
    if binding.method == "key":
        record = KeyRecord(binding.key_id, binding.public_key, binding.fingerprint)
        signer = load_signer(_secrets_store(legacy=False), record, device_id, binding.account_id, login)
        return binding, open_terminal(*args, signer=signer, elevated=elevated)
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
