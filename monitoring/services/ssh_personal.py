"""Nominative Linux logins. Only the authenticated subject determines the account."""
import asyncio
import hashlib
import json
import re
import shlex
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_hex

import asyncssh

from monitoring.config.settings import _secrets_store
from monitoring.services.ssh_prerequisites import check_prerequisites
from monitoring.services.ssh_terminal import KeyRecord, interactive_root, load_signer, provision_key, ssh_connection


class NativeRequired(Exception):
    """Ask the administrator to confirm the exact set of standard accounts."""

    def __init__(self, path):
        self.path = path


class EnrollmentDenied(PermissionError):
    """The host refused the enrollment identity or its provisioning command."""


def login_for(subject, device_id, elevated):
    if not subject or not device_id:
        raise PermissionError
    label = re.sub("[^a-z0-9]+", "-", subject.lower()).strip("-")[:10] or "user"
    suffix = hashlib.sha256(json.dumps([subject, device_id]).encode()).hexdigest()[:16]
    return ("ia-" if elevated else "it-") + label + "-" + suffix


def collection_login(subject, device_id):
    return "ic-" + login_for(subject, device_id, False)[3:]


def new_key(device_id, login):
    return provision_key(_secrets_store(legacy=False), device_id, login, login)


def enrollment_signer(store, binding, device_id):
    enrollment = KeyRecord(binding.key_id, binding.public_key, binding.fingerprint)
    return load_signer(store, enrollment, device_id, "itops-enroll", "itops-enroll")


# Only the packaged file with the exact digest chosen by ITops may be staged.
# No user-writable path is executed as root, even briefly.
_SUDO_STAGE = """import hashlib, os, pathlib, subprocess, sys, tempfile
if os.geteuid() != 0:
    sys.exit(1)
print('ITOPS-INSTALL-READY', flush=True)
data = sys.stdin.buffer.read(int(sys.argv[2]))
if hashlib.sha256(data).hexdigest() != sys.argv[1]:
    sys.exit(1)
key = sys.stdin.buffer.readline(1048576)
with tempfile.TemporaryDirectory(dir='/root', prefix='.itops-') as folder:
    installer = pathlib.Path(folder) / 'install.py'
    installer.write_bytes(data)
    result = subprocess.run(['/usr/bin/python3', '-I', str(installer), *sys.argv[3:]], input=key)
    sys.exit(result.returncode)
"""


async def _sudo_install(conn, source, public_key, password, allow_admin, *, su_path="", withdraw=False, restricted=False):
    prompt = "Password: " if su_path else "ITOPS-SUDO-" + token_hex(16)
    ready = "ITOPS-INSTALL-READY\n"
    stage = ["/usr/bin/python3", "-I", "-c", _SUDO_STAGE, hashlib.sha256(source).hexdigest(),
             str(len(source)), "--standard-only" if su_path else "--install"]
    if withdraw:
        stage[-1] = "--withdraw"
    elif restricted:
        stage.append("--allow-collect")
    elif allow_admin and not su_path:
        stage.append("--allow-admin")
    command = (["/usr/bin/env", "LC_ALL=C", su_path, "-", "root", "-c", shlex.join(stage)]
               if su_path else ["/usr/bin/sudo", "-k", "-S", "-p", prompt, "--", *stage])
    error = "Sudo refusé. Vérifiez les droits du compte du coffre et la possibilité d’utiliser sudo sans terminal interactif."
    if su_path:
        error = "su refusé ou dialogue Linux incompatible. Vérifiez le compte de préparation et la politique PAM."
    try:
        async with asyncio.timeout(30):
            async with conn.create_process(shlex.join(command), stderr=asyncssh.STDOUT, encoding=None) as proc:
                markers = (prompt.encode(), ready.encode())
                reply = await proc.stdout.readuntil(markers)
                if reply.endswith(markers[0]):
                    if (su_path and reply != markers[0]) or not password or any(c in password for c in "\r\n\x00"):
                        raise ValueError("Authentification Linux incompatible.")
                    proc.stdin.write(password.encode() + b"\n")
                    reply = await proc.stdout.readuntil(markers)
                if not reply.endswith(markers[1]):
                    raise ValueError(error)
                proc.stdin.write(source + public_key.encode("ascii") + b"\n")
                proc.stdin.write_eof()
                return await proc.wait()
    except (asyncio.IncompleteReadError, TimeoutError) as exc:
        raise ValueError(error) from exc


async def _root_install(conn, source, public_key, allow_admin, *, standard=False, native_manager=False, withdraw=False, restricted=False):
    from monitoring.services.ssh_offline import staged_file

    async with staged_file(conn, source, ".py") as remote:
        return await _run_root_installer(conn, remote, public_key, allow_admin, standard, native_manager, withdraw, restricted)


async def _run_root_installer(conn, remote, public_key, allow_admin, standard, native_manager, withdraw, restricted):
    command = "/usr/bin/python3 -I " + remote + (" --standard-only" if standard else " --install")
    if withdraw:
        command = "/usr/bin/python3 -I " + remote + " --withdraw"
    elif native_manager:
        command = "/usr/bin/python3 -I " + remote + " --install-native"
    elif restricted:
        command += " --allow-collect"
    elif allow_admin:
        command += " --allow-admin"
    return await conn.run(command, input=public_key + "\n", timeout=20)


def installer_source():
    script = Path(__file__).resolve().parents[2] / "scripts" / "itops_ssh_linux.py"
    if not script.is_file():
        raise ValueError("Programme d’inscription Linux absent du serveur ITops.")
    return script.read_bytes().replace(b"\r\n", b"\n")


async def install_enrollment(binding, device_id, password, *, login="root", install_sudo=False, native=None, root_keys=False, restricted=False, bundle=""):
    """Deploy the packaged installer only, using the previously pinned SSH host."""
    signer = enrollment_signer(_secrets_store(legacy=False), binding, device_id)
    source = installer_source()
    args = binding.address, binding.port
    async with asyncio.timeout(390 if install_sudo else 60):
        try:
            async with ssh_connection(*args, login, binding.host_key, password=password) as conn:
                su = await check_prerequisites(conn, allow_package=login == "root" and binding.can_elevate,
                                               confirmed=install_sudo, detect_native=not restricted,
                                               restricted=restricted, bundle=bundle)
                if binding.root_keys and not su:
                    raise ValueError("Le mode root géré est déjà activé. Vérifiez le changement des outils Linux.")
                if su and native is None:
                    raise NativeRequired(su)
                if native is not None:
                    path, accounts, root_password = native
                    if not su or path != su:
                        raise ValueError("Les outils Linux ont changé. Recommencez.")
                    if root_keys:
                        if login != "root" or not binding.can_elevate:
                            raise PermissionError
                        result = await _root_install(conn, source, binding.public_key, False, native_manager=True)
                        if result.exit_status:
                            raise ValueError("Gestion par clé refusée. Vérifiez le mode autonome, le fichier root et les permissions.")
                        return
                    payload = json.dumps(accounts)
                    if login == "root":
                        result = await _root_install(conn, source, payload, False, standard=True)
                    else:
                        result = await _sudo_install(conn, source, payload, root_password, False, su_path=su)
                    if result.exit_status != 0:
                        raise ValueError("Préparation des comptes standard refusée. Vérifiez les comptes existants.")
                    return
                if login == "root":
                    result = await _root_install(conn, source, binding.public_key, binding.can_elevate, restricted=restricted)
                else:
                    result = await _sudo_install(conn, source, binding.public_key, password, binding.can_elevate, restricted=restricted)
                if result.exit_status != 0:
                    raise ValueError("Installation refusée. Vérifiez le compte itops-enroll et les fichiers existants.")
        except asyncssh.PermissionDenied as exc:
            raise ValueError("Le serveur refuse le compte SSH initial du coffre. Vérifiez ses identifiants.") from exc
        except asyncssh.SFTPError as exc:
            raise ValueError("Transfert SSH impossible. Vérifiez la disponibilité de SFTP sur la cible.") from exc
        except asyncssh.ChannelOpenError as exc:
            raise ValueError("Le serveur refuse le canal SSH nécessaire à l’installation.") from exc
        try:
            async with ssh_connection(*args, "itops-enroll", binding.host_key, signer=signer):
                pass
        except asyncssh.PermissionDenied as exc:
            raise ValueError("Installation terminée mais la clé d’inscription est refusée par le serveur.") from exc


def signers(manager, binding, device_id, login):
    store = _secrets_store(legacy=False)
    bootstrap = None if binding.su_path else enrollment_signer(store, binding, device_id)
    record = manager.ssh_personal_key(device_id, login, lambda: new_key(device_id, login))
    return bootstrap, record.public_key, load_signer(store, record, device_id, login, login)


async def enrollment_request(binding, bootstrap, payload):
    async with asyncio.timeout(15):
        async with ssh_connection(binding.address, binding.port, "root" if binding.root_keys else "itops-enroll",
                                  binding.host_key, signer=bootstrap) as connection:
            result = await connection.run("itops-enroll", input=json.dumps(payload) + "\n", timeout=10)
            if result.exit_status != 0 or result.stdout.strip() != "OK":
                raise EnrollmentDenied


def remove_private_key(key_id, device, login, public, *, account=None):
    from monitoring.config.settings_secrets import read_credential_fields, store_credential_fields
    store = _secrets_store(legacy=False)
    slot = "ssh-key:" + key_id
    fields = read_credential_fields(store, slot)
    if fields:
        if (fields.get("device"), fields.get("account"), fields.get("login")) != (device, account or login, login):
            raise PermissionError
        signer = asyncssh.import_private_key(fields["private"])
        if signer.export_public_key().decode().strip() != public:
            raise PermissionError
        store_credential_fields(store, slot, {})


async def clean_personal_keys(manager):
    jobs = await asyncio.to_thread(manager.pending_ssh_key_removals)
    unavailable = set()
    for key_id, device, login, public, done, binding in jobs:
        if not done:
            try:
                await asyncio.to_thread(remove_private_key, key_id, device, login, public)
                await asyncio.to_thread(manager.finish_ssh_key_removal, key_id, False)
                done = True
            except Exception:
                # A locked vault must not prevent a remote revocation.
                pass
        if not binding or device in unavailable:
            continue
        try:
            signer = await asyncio.to_thread(enrollment_signer, _secrets_store(legacy=False), binding, device)
            await enrollment_request(binding, signer, ["revoke", login, public])
            if done:
                await asyncio.to_thread(manager.finish_ssh_key_removal, key_id, True)
        except EnrollmentDenied:
            # One conflicting key must not block removal of the others.
            continue
        except (OSError, asyncssh.Error):
            unavailable.add(device)
        except Exception:
            # Keep conflicts pending. Do not expose host output or block other devices.
            continue


async def run_key_cleanup(manager):
    import logging
    if not callable(getattr(manager, "pending_ssh_key_removals", None)):
        return
    while True:
        try:
            await clean_personal_keys(manager)
        except Exception:
            logging.getLogger(__name__).warning("Vérification des retraits SSH indisponible.")
        await asyncio.sleep(30)


@asynccontextmanager
async def personal_connection(manager, binding, device_id, login):
    if binding.elevated and not binding.can_elevate:
        raise PermissionError
    if binding.root_keys and (binding.su_path or login.startswith("ia-") != binding.elevated):
        raise PermissionError
    bootstrap, public_key, signer = await asyncio.to_thread(signers, manager, binding, device_id, login)
    args = binding.address, binding.port
    if binding.su_path:
        try:
            async with ssh_connection(*args, login, binding.host_key, signer=signer) as connection:
                yield connection
        except asyncssh.PermissionDenied as exc:
            raise EnrollmentDenied from exc
        return
    try:
        await enrollment_request(binding, bootstrap, [login, public_key])
    except (asyncssh.PermissionDenied, asyncssh.ChannelOpenError) as exc:
        raise EnrollmentDenied from exc
    remote = "root" if binding.root_keys and binding.elevated else login
    async with ssh_connection(*args, remote, binding.host_key, signer=signer) as connection:
        yield connection


async def verify_enrollment(manager, binding, device_id, subject):
    """Check the forced enrollment command and actual standard login without opening a shell."""
    try:
        async with personal_connection(manager, binding, device_id, login_for(subject, device_id, False)):
            pass
    except EnrollmentDenied as exc:
        if binding.su_path:
            raise ValueError("La clé du compte standard est refusée. Relancez la préparation Linux.") from exc
        raise ValueError("Le programme d’inscription refuse la création du compte nominatif. Vérifiez sudo et les fichiers existants.") from exc
    except asyncssh.PermissionDenied as exc:
        raise ValueError("La clé du compte nominatif est refusée par le serveur.") from exc


@asynccontextmanager
async def personal_terminal(manager, binding, device_id, login):
    async with personal_connection(manager, binding, device_id, login) as connection:
        if binding.elevated and binding.su_path:
            async with interactive_root(connection, binding.su_path) as process:
                yield process
            return
        command = "itops-admin" if binding.elevated else None
        async with connection.create_process(command=command,
                                             term_type="xterm-256color", term_size=(80, 24),
                                             encoding=None) as process:
            if binding.elevated:
                # The forced command verifies uid 0 before sending the readiness marker.
                if (await asyncio.wait_for(process.stdout.readline(), 5)).strip() != b"ITOPS-ROOT-READY":
                    raise PermissionError
            yield process
