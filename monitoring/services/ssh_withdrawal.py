"""Confirmed removal of a complete ITops SSH binding, with durable retry phases."""
import asyncio
import json
from uuid import uuid4

import asyncssh

from monitoring.config.settings import _secrets_store
from monitoring.services.ssh_accounts import authorized_keys, credentials, key_destination, signer
from monitoring.services.ssh_personal import installer_source, _root_install, _sudo_install, remove_private_key
from monitoring.services.ssh_terminal import ssh_connection


def preview(state, devices, target, version):
    cfg = state["config"]
    primary = devices.get_access_credentials(**target, access="ssh")
    logins = [devices.get_access_credentials(**credentials(devices, row))["login"] for row in state["accounts"]]
    return dict(address=cfg["address"], port=cfg["port"], phase=cfg["withdrawal"],
                local_only=not cfg.get("approved_key"),
                accounts=len(logins), keys=sum(len(a["keys"]) for a in state["accounts"]) + len(state["personal"]),
                needs_su=bool(state["su_path"] and primary["login"] != "root" and cfg["withdrawal"] != "verified"),
                version_token=version([target, state, primary["login"], logins]))


def without_keys(data, public_keys):
    exact = {key.encode("ascii") for key in public_keys}
    blobs = {line.split()[1] for line in exact}
    keep = []
    for line in data.splitlines(keepends=True):
        if line.rstrip(b"\r\n") in exact:
            continue
        if not line.lstrip().startswith(b"#") and blobs.intersection(line.split()):
            raise ValueError("Clé modifiée sur le serveur. Vérifiez authorized_keys avant de reprendre.")
        keep.append(line)
    return b"".join(keep)


async def check_pve(sftp):
    from scripts.itops_ssh_linux import check_members
    try:
        await sftp.lstat("/etc/pve/corosync.conf")
    except asyncssh.SFTPNoSuchFile:
        async with sftp.open("/etc/pve/.members", "rb") as members:
            data = await members.read(4096)
        try:
            check_members(json.loads(data))
        except (ValueError, TypeError) as exc:
            raise ValueError("Impossible de confirmer que Proxmox est autonome.") from exc
        return
    raise ValueError("Clé potentiellement partagée par un cluster. Retrait automatique suspendu.")


async def remove_public_keys(sftp, login, public_keys):
    kind = await key_destination(sftp, login)
    if kind in {"missing_directory", "missing_file"}:
        return
    shared = kind == "shared"
    if shared:
        await check_pve(sftp)
    elif kind != "local":
        raise ValueError("Destination SSH non vérifiable. Aucun fichier remplacé.")
    path, original = await authorized_keys(sftp, shared_path=shared)
    remaining = without_keys(original, public_keys)
    if remaining == original:
        return
    temp = path.rsplit("/", 1)[0] + "/itops-" + uuid4().hex
    created = False
    try:
        if remaining or shared:
            flags = asyncssh.FXF_WRITE | asyncssh.FXF_CREAT | asyncssh.FXF_EXCL
            async with sftp.open(temp, flags, attrs=asyncssh.SFTPAttrs(permissions=0o600), encoding=None) as out:
                created = True
                await out.write(remaining)
        if shared:
            await check_pve(sftp)
        if await authorized_keys(sftp, shared_path=shared) != (path, original):
            raise ValueError("Le fichier SSH a changé pendant le retrait.")
        if remaining or shared:
            await sftp.posix_rename(temp, path)
            created = False
            if await authorized_keys(sftp, shared_path=shared) != (path, remaining):
                raise ValueError("Retrait des clés non confirmé.")
        else:
            await sftp.remove(path)
            if await key_destination(sftp, login) != "missing_file":
                raise ValueError("Fichier SSH recréé pendant le retrait.")
    finally:
        if created:
            await sftp.remove(temp)


async def clean_account(account, pair, store):
    keys = [k for k in account["keys"] if k["state"] != "removed"]
    if not keys:
        return False
    login = pair["login"]
    if not login:
        raise ValueError("Identifiant du compte SSH manquant.")
    args = account["address"], account["port"], login, account["host_key"]
    active = next((k for k in keys if k["id"] == account["active_key"] and k["state"] == "active"), None)
    private = signer(store, dict(account, login=login), active) if active else None

    async def clean(**auth):
        async with ssh_connection(*args, **auth) as conn:
            async with conn.start_sftp_client() as sftp:
                await remove_public_keys(sftp, login, [k["public_key"] for k in keys])

    if private:
        try:
            await clean(signer=private)
        except asyncssh.PermissionDenied:
            if not pair["password"]:
                raise
            await clean(password=pair["password"])
        try:
            async with ssh_connection(*args, signer=private):
                raise ValueError("Le serveur accepte encore la clé. Vérifiez ses autres sources d’autorisation.")
        except asyncssh.PermissionDenied:
            return True
    await clean(password=pair["password"])
    return False


def credential_snapshot(state, devices, target):
    params = [credentials(devices, row) for row in state["accounts"] if row["slot"] != "access-ssh"]
    params.append(dict(**target, access="ssh"))
    return [(args, devices.get_access_credentials(**args)) for args in params]


async def clean_remote(state, devices, target, root_password):
    cfg = state["config"]
    if state["personal"]:
        if len({login for login, _, _ in state["personal"]}) != len(state["personal"]):
            raise ValueError("Plusieurs clés nominatives pour le même compte. Retrait suspendu.")
        pair = devices.get_access_credentials(**target, access="ssh")
        login = pair["login"]
        if not login or not pair["password"] or login == "itops-enroll":
            raise ValueError("Le compte de préparation est nécessaire pour nettoyer les accès nominatifs.")
        payload = json.dumps(dict(keys={name: key for name, _, key in state["personal"]},
                                  root_keys=state["root_keys"]))
        if len(payload) >= 1048576:
            raise ValueError("Trop de clés pour une seule opération de retrait.")
        async with ssh_connection(cfg["address"], cfg["port"], login, cfg["approved_key"],
                                  password=pair["password"]) as conn:
            if login == "root":
                result = await _root_install(conn, installer_source(), payload, False, withdraw=True)
            else:
                password = root_password if state["su_path"] else pair["password"]
                result = await _sudo_install(conn, installer_source(), payload, password, False,
                                             su_path=state["su_path"], withdraw=True)
            if result.exit_status != 0:
                raise ValueError("Nettoyage Linux incomplet. Vérifiez les fichiers modifiés et les répertoires non vides.")
    store = _secrets_store(legacy=False)
    rejected = 0
    for row in state["accounts"]:
        if await clean_account(row, devices.get_access_credentials(**credentials(devices, row)), store):
            rejected += 1
    return rejected


def clean_vault(state, devices, target, previous):
    if credential_snapshot(state, devices, target) != previous:
        raise ValueError("Identifiants modifiés pendant le retrait. Vérifiez le coffre avant de reprendre.")
    for login, ref, public in state["personal"]:
        remove_private_key(ref, target["device_id"], login, public)
    for row in state["accounts"]:
        params = credentials(devices, row)
        login = devices.get_access_credentials(**params)["login"]
        for key in row["keys"]:
            remove_private_key(key["id"], target["device_id"], login, key["public_key"], account=row["account_id"])
    for params, pair in previous:
        # The device's primary SSH credential belongs to the recovery account.
        if not params.get("ssh_account_id"):
            continue
        if devices.get_access_credentials(**params) != pair:
            raise ValueError("Identifiants modifiés pendant le retrait.")
        devices.set_access_credentials(**params, login="", password="")
        if any(devices.get_access_credentials(**params).values()):
            raise ValueError("Suppression des identifiants SSH non confirmée dans le coffre.")


async def withdraw(manager, devices, target, payload, version, assert_version, broker):
    device = (target["dtype"], target["device_id"])
    if device in broker.withdrawals:
        raise ValueError("Retrait déjà en cours.")
    broker.withdrawals.add(device)
    try:
        def load():
            return manager.ssh_withdrawal(target)

        def step(action, expected):
            def check(current):
                assert_version(expected=version(current), received=expected, resource_label="Retrait SSH")
            manager.ssh_withdrawal(target, action, check)

        state = await asyncio.to_thread(load)
        info = await asyncio.to_thread(preview, state, devices, target, version)
        assert_version(expected=info["version_token"], received=payload.version_token, resource_label="Retrait SSH")
        if payload.action == "reset":
            await asyncio.to_thread(step, "reset", version(state))
            return
        if info["needs_su"] and not payload.root_password:
            raise ValueError("Mot de passe Linux requis pour le nettoyage.")
        previous = await asyncio.to_thread(credential_snapshot, state, devices, target)
        if not info["phase"]:
            await asyncio.to_thread(step, "start", version(state))
            state = await asyncio.to_thread(load)
        broker.close_device(device)
        checked = sum(k["state"] != "removed" for row in state["accounts"] for k in row["keys"])
        report = dict(accounts=info["accounts"], keys=info["keys"], checked=checked,
                      personal=len(state["personal"]), resumed=info["phase"] == "verified", rejected=0)
        if state["config"]["withdrawal"] == "pending":
            async with asyncio.timeout(120):
                report["rejected"] = await clean_remote(state, devices, target, payload.root_password)
            await asyncio.to_thread(step, "verified", version(state))
            state = await asyncio.to_thread(load)
        if state["config"]["withdrawal"] != "verified":
            raise ValueError("Aucun retrait en attente.")
        await asyncio.to_thread(clean_vault, state, devices, target, previous)
        await asyncio.to_thread(step, "reinitialize" if payload.action == "reinitialize" else "finish", version(state))
        return report
    finally:
        broker.withdrawals.discard(device)
