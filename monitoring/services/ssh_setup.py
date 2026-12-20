"""First SSH connection from an inventory entry, with pinned host verification."""
import asyncio
from dataclasses import dataclass
from ipaddress import ip_address

import asyncssh

from monitoring.services.ssh_accounts import describe, manage_account
from monitoring.services.ssh_trust import needs_confirmation, trust_settings
from monitoring.services.ssh_terminal import canonical_host_key, ssh_connection, validate_terminal_config


@dataclass(frozen=True)
class SetupAction:
    account_id: str
    version_token: str
    action: str
    key_id: str = ""
    algorithm: str = "ssh-ed25519"
    roles: tuple = ()
    days: int = 365
    shared_path: bool = False


async def host_identity(address, port):
    async with asyncio.timeout(12):
        key = await asyncssh.get_server_host_key(address, port, config=None)
    if not key:
        raise ValueError("Clé d’hôte indisponible.")
    return canonical_host_key(key), key.get_fingerprint()


async def destination(address, port, pair, approved):
    from monitoring.services.ssh_accounts import key_destination

    async with asyncio.timeout(25):
        async with ssh_connection(address, port, pair["login"], approved, password=pair["password"]) as conn:
            try:
                async with conn.start_sftp_client() as sftp:
                    return await key_destination(sftp, pair["login"])
            except (asyncssh.SFTPError, asyncssh.ChannelOpenError):
                return "manual"


def prepare(manager, devices, subject, target, request, version, assert_version):
    config = manager.terminal_config(**target)
    initial = not config["account_id"]
    if not initial:
        # Never change disabled access, revoked keys, other accounts or prior role bindings.
        binding = manager.resolve_ssh_binding(subject=subject, **target)
        if binding.method != "password" or binding.slot != "access-ssh":
            return {"step": "ready"}
        roles = config["roles"]
    else:
        if config["approved_key"] or manager.ssh_inventory(**target):
            raise PermissionError
        grants = manager.subject_module_grants(subject=subject, module_code="network_equipment")
        roles = [role for role in config["eligible_roles"] if "ssh_connect" in grants.get(role, ())]
        if not roles:
            raise PermissionError
        if len(roles) > 1:
            if not request.role:
                return {"step": "role", "roles": roles}
            if request.role not in roles:
                raise PermissionError
            roles = [request.role]

    address, port = config["address"], config["port"]
    ip_address(address)
    saved = devices.get_access_credentials(**target, access="ssh")
    pair = dict(saved)
    if not saved["login"] or not saved["password"]:
        if not initial:
            raise ValueError("Compte SSH incomplet. Vérifiez la fiche équipement.")
        pair = {"login": saved["login"] or request.login.strip(), "password": request.password}
        if not pair["login"] or not pair["password"]:
            return {"step": "credentials", "login": saved["login"]}

    approved = config["approved_key"]
    if initial:
        approved, fingerprint = asyncio.run(host_identity(address, port))
    confirm = initial and needs_confirmation(config, fingerprint)
    if initial and config.get("trust_mode") == "tofu" and not config.get("reference"):
        # Persist the first identity before authentication, including failed attempts.
        def pin(current):
            assert_version(expected=version(current), received=version(config), resource_label="SSH")
            return trust_settings(current, "tofu", fingerprint)
        manager.terminal_config(**target, update=pin, trust_only=True)
        config = dict(config, reference=fingerprint)
    context = dict(target=target, address=address, port=port, key=approved, login=pair["login"],
                   roles=roles, subject=subject, config=config)
    confirmation = version(context)
    if confirm and request.trust != confirmation:
        if request.trust:
            raise ValueError("L’identité ou les autorisations ont changé. Recommencez.")
        offer_modes = (not config.get("trust_configured") and not config.get("reference")
                       and config.get("trust_mode", "trusted") == "trusted")
        return dict(step="trust", fingerprint=fingerprint, address=address, port=port,
                    login=pair["login"], roles=roles, token=confirmation,
                    mode_version=version(config) if offer_modes else None)

    values = validate_terminal_config(dict(enabled=True, port=port, roles=roles, approved_key=approved,
                                           policy=config["policy"]), pair)
    kind = asyncio.run(destination(address, port, pair, approved))
    if kind in ("shared", "manual"):
        token = version([confirmation, kind])
        if request.scope != token:
            return dict(step=kind, address=address, login=pair["login"], token=token)

    if initial:
        def update(current):
            assert_version(expected=version(current), received=version(config), resource_label="SSH")
            if devices.get_access_credentials(**target, access="ssh") != saved:
                raise ValueError("Identifiants modifiés pendant la configuration.")
            if pair != saved:
                devices.set_access_credentials(**target, access="ssh", **pair)
            return values
        manager.terminal_config(**target, update=update)
    if kind == "manual":
        return {"step": "ready", "method": "password"}

    def current_account():
        binding = manager.resolve_ssh_binding(subject=subject, **target)
        if (binding.address, binding.port, binding.host_key, binding.slot, binding.method) != (
                address, port, approved, "access-ssh", "password"):
            raise PermissionError
        rows = manager.ssh_inventory(**target)
        row = next((r for r in rows if r["account_id"] == binding.account_id), None)
        if row is None or devices.get_access_credentials(**target, access="ssh") != pair:
            raise PermissionError
        return describe([row], devices, version)[0]

    account = current_account()
    if not any(k["state"] == "pending" for k in account["keys"]):
        command = SetupAction(account["account_id"], account["version_token"], "generate")
        manage_account(manager, devices, target, command, version, assert_version)
        account = current_account()
    pending = [k for k in account["keys"] if k["state"] == "pending"]
    if len(pending) != 1:
        raise ValueError("Vérifiez les clés en attente dans le coffre.")
    command = SetupAction(account["account_id"], account["version_token"], "deploy",
                          pending[0]["id"], shared_path=kind == "shared")
    manage_account(manager, devices, target, command, version, assert_version)
    return {"step": "ready", "method": "key"}
