"""SSH account provisioning. Only validated public material leaves this service."""
import asyncio
import stat
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import asyncssh

from monitoring.config.settings import _secrets_store
from monitoring.services.ssh_terminal import KeyRecord, load_signer, open_terminal, provision_key, ssh_connection


def credentials(devices, row):
    slot = "" if row["slot"] == "access-ssh" else row["account_id"]
    if devices._access_slot("ssh", slot) != row["slot"]:
        raise ValueError("Association de compte invalide.")
    return dict(dtype=row["dtype"], device_id=row["device_id"], access="ssh", ssh_account_id=slot)


def describe(rows, devices, version):
    for row in rows:
        row["login"] = devices.get_access_credentials(**credentials(devices, row))["login"]
        row["version_token"] = version(row)
        for key in row["keys"]:
            if key["verified"]:
                due = datetime.fromisoformat(key["verified"]) + timedelta(days=key["days"])
                key["due"] = due.date().isoformat()
                key["remaining"] = (due.date() - datetime.now(timezone.utc).date()).days
    return rows


def signer(store, account, key):
    record = KeyRecord(key["id"], key["public_key"], key["fingerprint"])
    return load_signer(store, record, account["device_id"], account["account_id"], account["login"])


PVE_KEYS = "/etc/pve/priv/authorized_keys"


async def key_destination(sftp, login):
    try:
        directory = await sftp.lstat(".ssh")
    except asyncssh.SFTPNoSuchFile:
        return "missing_directory"
    if not stat.S_ISDIR(directory.permissions or 0) or directory.permissions & 0o022:
        return "manual"
    path = ".ssh/authorized_keys"
    try:
        attrs = await sftp.lstat(path)
    except asyncssh.SFTPNoSuchFile:
        return "missing_file"
    if stat.S_ISLNK(attrs.permissions or 0):
        if (login == "root" and await sftp.realpath(".") == "/root"
                and await sftp.realpath(path) == PVE_KEYS
                and await sftp.realpath(PVE_KEYS) == PVE_KEYS):
            marker = await sftp.lstat("/etc/pve/.members")
            if stat.S_ISREG(marker.permissions or 0):
                return "shared"
        return "manual"
    if stat.S_ISREG(attrs.permissions or 0) and not attrs.permissions & 0o022:
        return "local"
    return "manual"


async def prepare_key_files(sftp, login):
    """Create only missing local OpenSSH paths, never replace an existing entry."""
    kind = await key_destination(sftp, login)
    if kind in {"missing_directory", "missing_file"}:
        home = await sftp.lstat(".")
        if not stat.S_ISDIR(home.permissions or 0) or home.permissions & 0o022:
            raise ValueError("Répertoire personnel SSH non sécurisé.")
    if kind == "missing_directory":
        await sftp.mkdir(".ssh", asyncssh.SFTPAttrs(permissions=0o700))
        kind = await key_destination(sftp, login)
    if kind == "missing_file":
        flags = asyncssh.FXF_WRITE | asyncssh.FXF_CREAT | asyncssh.FXF_EXCL
        async with sftp.open(".ssh/authorized_keys", flags, attrs=asyncssh.SFTPAttrs(permissions=0o600),
                             encoding=None):
            pass
        kind = await key_destination(sftp, login)
    if kind != "local":
        raise ValueError("Destination SSH incompatible ou modifiée. Vérifiez le dossier .ssh et authorized_keys.")


async def authorized_keys(sftp, *, shared_path=False):
    path = PVE_KEYS if shared_path else ".ssh/authorized_keys"
    if shared_path and await key_destination(sftp, "root") != "shared":
        raise ValueError("La destination Proxmox a changé.")
    directory = await sftp.lstat("/etc/pve/priv" if shared_path else ".ssh")
    attrs = await sftp.lstat(path)
    if (not stat.S_ISDIR(directory.permissions or 0) or not stat.S_ISREG(attrs.permissions or 0)
            or (directory.permissions | attrs.permissions) & 0o022 or attrs.size is None or attrs.size > 1048576):
        raise ValueError("Vérifiez les droits et le type du fichier authorized_keys.")
    async with sftp.open(path, "rb") as source:
        contents = await source.read(1048577)
    if len(contents) != attrs.size:
        raise ValueError("Fichier modifié pendant la lecture.")
    return path, contents


async def append_public_key(sftp, public_key, *, shared_path=False):
    path, contents = await authorized_keys(sftp, shared_path=shared_path)
    line = public_key.encode("ascii")
    if line.split()[1] in contents.split():
        return
    prefix = b"" if not contents or contents.endswith(b"\n") else b"\n"
    if len(contents) + len(prefix) + len(line) + 1 > 1048576:
        raise ValueError("Fichier authorized_keys trop volumineux pour cet ajout.")
    async with sftp.open(path, asyncssh.FXF_WRITE | asyncssh.FXF_APPEND, encoding=None) as output:
        await output.write(prefix + line + b"\n")


async def verify_retirement(account, previous, store):
    active = next((k for k in account["keys"] if k["id"] == account["active_key"]
                   and k["state"] == "active"), None)
    if not active or previous["state"] != "retired":
        raise ValueError("Aucune rotation en attente de vérification.")
    async with asyncio.timeout(30):
        async with ssh_connection(account["address"], account["port"], account["login"],
                                  account["host_key"], signer=signer(store, account, active)) as connection:
            async with connection.start_sftp_client() as sftp:
                kind = await key_destination(sftp, account["login"])
                if kind not in {"local", "shared"}:
                    raise ValueError("Impossible de vérifier le fichier authorized_keys sur cet équipement.")
                _, contents = await authorized_keys(sftp, shared_path=kind == "shared")
                if previous["public_key"].encode("ascii").split()[1] in contents:
                    raise ValueError("Ancienne clé toujours présente dans authorized_keys.")


async def verify_rotation(account, pending, store, deploy, password, *, shared_path=False):
    if not account["host_key"] or not account["login"].strip():
        raise ValueError("Validez la clé de l’hôte et le compte avant le test.")
    args = account["address"], account["port"], account["login"], account["host_key"]
    candidate = signer(store, account, pending)
    async with asyncio.timeout(35):
        if deploy:
            if account["method"] == "key":
                old = next((k for k in account["keys"] if k["id"] == account["active_key"]
                            and k["state"] == "active"), None)
                if not old:
                    raise ValueError("Aucune clé active pour le déploiement.")
                auth = {"signer": signer(store, account, old)}
            else:
                auth = {"password": password}
            async with ssh_connection(*args, **auth) as connection:
                async with connection.start_sftp_client() as sftp:
                    if shared_path and account["login"] != "root":
                        raise PermissionError
                    if not shared_path and account.get("linux_server"):
                        await prepare_key_files(sftp, account["login"])
                    await append_public_key(sftp, pending["public_key"], shared_path=shared_path)
        async with open_terminal(*args, signer=candidate):
            pass


def manage_account(manager, devices, target, payload, version, assert_version):
    store = _secrets_store(legacy=False)
    action = payload.action

    def checked(rows):
        account = next((row for row in rows if row["account_id"] == payload.account_id), None)
        if not account:
            raise ValueError("Compte SSH inconnu.")
        describe([account], devices, version)
        assert_version(expected=account["version_token"], received=payload.version_token, resource_label="SSH")
        if action == "add" and any(
            devices.get_access_credentials(**credentials(devices, r))["login"] == payload.login.strip() for r in rows
        ):
            raise ValueError("Compte deja present.")
        if action in ("assign", "add"):
            for other in rows:
                if action == "assign" and other is account:
                    continue
                if set(other["roles"]).intersection(payload.roles):
                    raise ValueError("Ce rôle est déjà associé à un autre compte de cet équipement.")
        return account

    rows = manager.ssh_inventory(**target)
    account = checked(rows)
    change = dict(action=action, roles=payload.roles, key_id=payload.key_id, days=payload.days)
    if action == "add":
        login = payload.login.strip()
        if not login or not payload.password:
            raise ValueError("Identifiant et mot de passe requis.")
        change["new_id"] = uuid4().hex
        # Do not create a secret until SQL constraints and role checks have succeeded.
        change["persist_credentials"] = lambda: devices.set_access_credentials(
            **target, access="ssh", ssh_account_id=change["new_id"], login=login, password=payload.password
        )
    elif action == "password":
        if not payload.password or account["slot"] == "access-ssh":
            raise ValueError("Compte ou mot de passe incorrect.")
        change["persist_credentials"] = lambda: devices.set_access_credentials(
            **credentials(devices, account), login=None, password=payload.password
        )
    elif action == "generate":
        if any(k["state"] == "pending" for k in account["keys"]):
            raise ValueError("Testez ou révoquez d’abord la clé en attente.")
        change["record"] = provision_key(store, target["device_id"], payload.account_id,
                                         account["login"], algorithm=payload.algorithm)
    elif action in ("activate", "deploy", "revoke", "check_removed"):
        key = next((k for k in account["keys"] if k["id"] == payload.key_id), None)
        if not key:
            raise ValueError("Clé inconnue.")
        if action == "revoke" and key["state"] in {"removed", "revoked"}:
            raise ValueError("Cette clé est déjà retirée ou révoquée.")
        if action == "check_removed":
            try:
                asyncio.run(verify_retirement(account, key, store))
            except (asyncssh.Error, OSError) as exc:
                raise ValueError("Retrait non vérifié. Contrôlez le compte et le service SFTP.") from exc
        elif action != "revoke":
            if key["state"] != "pending":
                raise ValueError("Clé non disponible pour activation.")
            pair = devices.get_access_credentials(**credentials(devices, account))
            try:
                asyncio.run(verify_rotation(account, key, store, action == "deploy", pair["password"],
                                             shared_path=getattr(payload, "shared_path", False)))
            except (asyncssh.Error, OSError, TimeoutError) as exc:
                raise ValueError("Échec du test SSH. Vérifiez la présence de la clé publique sur la cible.") from exc
            change["action"] = "activate"
    manager.ssh_inventory(**target, change=change, check=checked)
