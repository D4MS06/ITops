"""First SSH connection from an inventory entry, with pinned host verification."""
import asyncio
from dataclasses import dataclass
from ipaddress import ip_address

import asyncssh

from monitoring.services.ssh_accounts import describe, manage_account
from monitoring.services.ssh_policies import is_linux_server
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
        raise ValueError("Clé d’hôte indisponible. Vérifiez l’adresse, le port et le service SSH de l’équipement.")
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


def prepare_enrollment(manager, devices, subject, target, request, config, version, assert_version):
    """Only a confirmed management request may use the vault for host provisioning."""
    from dataclasses import replace
    from monitoring.services.ssh_personal import NativeRequired, install_enrollment, login_for, new_key, verify_enrollment
    from monitoring.services.ssh_prerequisites import SudoRequired

    if getattr(request, "restricted_setup", False) and not config["approved_key"]:
        from monitoring.services.ssh_trust import verify_identity

        if (config["account_id"] or config["host_enabled"] or manager.ssh_inventory(**target)
                or not is_linux_server(target["dtype"], config["scope"]["os"])
                or request.native_accounts or request.root_keys or request.install_sudo
                or request.login or request.password):
            raise PermissionError
        address, port = config["address"], config["port"]
        ip_address(address)
        key, fingerprint = asyncio.run(host_identity(address, port))
        verify_identity(config, fingerprint)
        challenge = version(["restricted-host", target, subject, config, key])
        if request.enrollment == "preview":
            return dict(step="trust", fingerprint=fingerprint, address=address, port=port, token=challenge)
        assert_version(expected=challenge, received=request.scope, resource_label="Identité SSH")

        def pin(current):
            assert_version(expected=version(config), received=version(current), resource_label="SSH")
            return dict(approved_key=key, roles=[], enabled=True, policy=current["policy"],
                        port=port, personal_only=True)

        manager.terminal_config(**target, update=pin)
        return {"step": "pinned"}

    binding = manager.resolve_ssh_binding(subject=subject, **target)
    if (binding.method != "personal" or not config["host_enabled"] or
            not is_linux_server(target["dtype"], config["scope"]["os"]) or
            (binding.address, binding.port, binding.host_key, binding.public_key) !=
            (config["address"], config["port"], config["approved_key"], config["enrollment_key"])):
        raise PermissionError
    restricted = getattr(request, "restricted_setup", False)
    if restricted:
        import re
        if not binding.can_elevate or binding.root_keys or request.native_accounts or request.root_keys:
            raise PermissionError
        login = request.login.strip()
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", login) or login.startswith(("itops-", "ic-", "ia-", "it-")):
            raise ValueError("Compte de préparation Linux invalide.")
        if request.enrollment == "install" and not request.password:
            raise ValueError("Mot de passe temporaire requis.")
        pair = {"password": request.password}
    else:
        pair = devices.get_access_credentials(**target, access="ssh")
        login = pair.get("login", "").strip()
        if not login or not pair.get("password") or login == "itops-enroll":
            raise ValueError("Renseignez le compte SSH de préparation dans la fiche.")
    token = version([target, subject, config, binding.key_id, binding.can_elevate, login, binding.su_path, binding.root_keys, restricted])
    if request.enrollment == "preview":
        return dict(step="enrollment", address=binding.address, port=binding.port, token=token,
                    login=login, sudo=login != "root", allow_admin=binding.can_elevate,
                    root_keys=binding.root_keys)
    package_token = version([token, "install-sudo"])
    if request.install_sudo and (binding.root_keys or not binding.can_elevate or login != "root"):
        raise PermissionError

    def plan(path):
        users = manager.ssh_personal_subjects(**target)
        if subject not in users or not binding.can_elevate:
            raise PermissionError
        if len(users) > 256:
            raise ValueError("Plus de 256 comptes autorisés. Réduisez le périmètre avant la préparation.")
        return users, version([token, "native", path, users])

    device_id = target["device_id"]
    options = {"restricted": True} if restricted else {}
    if request.offline_bundle:
        if not restricted or not request.install_sudo:
            raise PermissionError
        options["bundle"] = request.offline_bundle
    path = ""
    expected = package_token if request.install_sudo else token
    if request.root_keys and (not request.native_accounts or login != "root" or not binding.can_elevate):
        raise PermissionError
    if request.native_accounts:
        if request.install_sudo or (login != "root" and not request.password):
            raise PermissionError
        path = request.su_path
        if not path:
            raise PermissionError
        users, expected = plan(path)
        if request.root_keys:
            expected = version([expected, "managed-root"])
    assert_version(expected=expected,
                   received=request.scope, resource_label="Inscription SSH")
    if binding.root_keys and not request.root_keys and (path or request.install_sudo):
        raise PermissionError
    if request.root_keys:
        if manager.resolve_ssh_binding(subject=subject, **target) != binding:
            raise PermissionError
        options.update(root_keys=True, native=(path, {}, ""))
    elif path:
        accounts = {}
        for user in users:
            name = login_for(user, device_id, False)
            record = manager.ssh_personal_key(device_id, name, lambda name=name: new_key(device_id, name))
            accounts[name] = record.public_key
        if plan(path)[1] != expected or manager.resolve_ssh_binding(subject=subject, **target) != binding:
            raise PermissionError
        options["native"] = (path, accounts, request.password)
    try:
        asyncio.run(install_enrollment(binding, target["device_id"], pair["password"],
                                       login=login, install_sudo=request.install_sudo, **options))
    except NativeRequired as exc:
        users, challenge = plan(exc.path)
        return dict(step="native", token=challenge, users=users, su_path=exc.path,
                    root_token=version([challenge, "managed-root"]) if login == "root" else None,
                    address=binding.address, port=binding.port)
    except SudoRequired as exc:
        from monitoring.services.ssh_offline import catalog
        info = exc.args[0] if exc.args else None
        return dict(step="sudo_required", token=package_token, address=binding.address, port=binding.port,
                    target=info, bundles=catalog(info) if info else [])
    except TimeoutError as exc:
        raise ValueError("Délai de préparation dépassé. Vérifiez l’état de la cible avant de recommencer.") from exc
    if manager.resolve_ssh_binding(subject=subject, **target) != binding:
        raise PermissionError
    if request.root_keys:
        path = ""
    selected = replace(binding, su_path=path, root_keys=request.root_keys)
    asyncio.run(verify_enrollment(manager, selected, device_id, subject))
    if restricted:
        from monitoring.services.ssh_personal import collection_login, personal_connection
        from monitoring.services.ssh_terminal import CollectionCommands

        async def probe():
            async def verify():
                if await asyncio.to_thread(manager.resolve_ssh_binding, subject=subject, **target) != binding:
                    raise PermissionError
            async with personal_connection(manager, selected, device_id, collection_login(subject, device_id)) as conn:
                if await CollectionCommands(conn, verify).operation("probe") != "ITops-collection-v1":
                    raise PermissionError

        asyncio.run(probe())
    manager.save_ssh_linux_profile(subject, target, binding, path, request.root_keys)
    return {"step": "ready", "method": "personal"}


def prepare(manager, devices, subject, target, request, version, assert_version):
    config = manager.terminal_config(**target)
    if config.get("withdrawal") == "withdrawn":
        raise ValueError("Accès SSH supprimé. Pour le réactiver, ouvrez Coffre de secrets → Politiques d’accès SSH. Recherchez l’équipement, cliquez sur le bouclier « Réautoriser la première connexion », puis relancez le terminal.")
    if config.get("withdrawal"):
        raise ValueError("Nettoyage SSH inachevé. Dans Coffre de secrets → Politiques d’accès SSH, recherchez l’équipement et choisissez « Reprendre le retrait SSH ». Une fois terminé, choisissez « Réautoriser la première connexion ».")
    if getattr(request, "restricted_setup", False) and not request.enrollment:
        raise PermissionError
    if request.enrollment:
        return prepare_enrollment(manager, devices, subject, target, request, config, version, assert_version)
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
        governed = set(config.get("inherited", {})) | set(config.get("denied_roles", ()))
        if not roles or governed.intersection(roles):
            raise PermissionError
        if len(roles) > 1:
            if not request.role:
                return {"step": "role", "roles": roles}
            if request.role not in roles:
                raise PermissionError
            roles = [request.role]

    address, port = config["address"], config["port"]
    ip_address(address)
    if request.preview_progress:
        return {"step": "preparing", "initial": initial}
    saved = devices.get_access_credentials(**target, access="ssh")
    pair = dict(saved)
    if not saved["login"] or not saved["password"]:
        if not initial:
            raise ValueError("Compte SSH incomplet. Dans la fiche de l’équipement, ouvrez Identifiants par accès → SSH et renseignez le compte de préparation.")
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
    if kind in {"missing_directory", "missing_file"} and not is_linux_server(
            target["dtype"], config["scope"]["os"]):
        kind = "manual"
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
    generated = not any(k["state"] == "pending" for k in account["keys"])
    if generated:
        command = SetupAction(account["account_id"], account["version_token"], "generate")
        manage_account(manager, devices, target, command, version, assert_version)
        account = current_account()
    pending = [k for k in account["keys"] if k["state"] == "pending"]
    if len(pending) != 1:
        raise ValueError("Déploiement impossible. Dans Coffre de secrets → Comptes et clés SSH, vérifiez les clés en attente pour ce compte.")
    command = SetupAction(account["account_id"], account["version_token"], "deploy",
                          pending[0]["id"], shared_path=kind == "shared")
    manage_account(manager, devices, target, command, version, assert_version)
    return {"step": "ready", "method": "key", "generated": generated}
