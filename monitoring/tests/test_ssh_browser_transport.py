"""Loopback-only browser, ASGI and SSH integration, no deployed ITops services."""
import asyncio
import socket
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import asyncssh
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from monitoring.api.ssh_routes import register_ssh_routes
from monitoring.repositories.mariadb_ssh_repository import ConnectionBinding
from monitoring.services.device_service import DeviceService
from monitoring.tests.test_ssh_config_browser import browser_loop as browser_loop


class LocalServer(asyncssh.SSHServer):
    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return username == "test" and password == "local"


@pytest.fixture
def local_console(browser_loop, tmp_path, monkeypatch):
    from monitoring.config.settings_secrets import SettingsSecretsStore
    from monitoring.services import ssh_personal
    import json

    monkeypatch.delenv("NMP_SECRETS_MASTER_KEY", raising=False)
    store = SettingsSecretsStore(keyring_impl=None, service_name="test", vault_directory=tmp_path / "vault")
    monkeypatch.setattr(ssh_personal, "_secrets_store", lambda **kw: store)
    enrollment = ssh_personal.new_key("3", "itops-enroll")
    from monitoring.services.ssh_terminal import provision_key
    monkeypatch.setattr("monitoring.config.settings._secrets_store", lambda **kw: store)
    shared = provision_key(store, "4", "account", "test")
    allowed = {"itops-enroll": enrollment.public_key, "test": shared.public_key}
    keys = {}

    def personal_key(device, login, create):
        if login not in keys:
            keys[login] = create()
        return keys[login]

    class LabServer(LocalServer):
        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            if username == "itops-enroll" and getattr(api, "reject_enrollment", False):
                return False
            return allowed.get(username) == key.export_public_key().decode().strip()

    key = asyncssh.generate_private_key("ssh-ed25519")
    received = bytearray()
    started = threading.Event()
    identity = SimpleNamespace(token="local-token", subject="alice")

    async def echo(process):
        user = process.get_extra_info("username")
        if user == "test" and process.command:
            if process.command.startswith("test -x "):
                process.exit(int(process.command != "test -x /usr/bin/sudo"))
                return
            import re
            assert process.command.startswith("/usr/bin/sudo -H -u root ")
            marker = re.search(r"ITOPS-ROOT-[0-9a-f]{32}", process.command).group().encode()
            process.stdout.write(b"Linux authentication> ")
            response = b""
            while not response.endswith((b"\r", b"\n")):
                try:
                    data = await process.stdin.read(128)
                except asyncssh.TerminalSizeChanged:
                    continue
                if not data:
                    return
                response += data
            if response.strip() != b"ok":
                process.exit(1)
                return
            process.stdout.write(b"\r\n" + b"\x1e" + marker[:10])
            await asyncio.sleep(0)
            process.stdout.write(marker[10:] + b"\x1f" + b"root-shell> ")
        if user == "itops-enroll":
            assert process.command == "itops-enroll"
            login, public_key = json.loads(await process.stdin.readline())
            assert allowed.setdefault(login, public_key) == public_key
            process.stdout.write(b"OK\n")
            process.exit(0)
            return
        if user.startswith("ia-"):
            assert process.command == "itops-admin"
            process.stdout.write(b"ITOPS-ROOT-READY\n")
        process.stdout.write(b"ready> ")
        while True:
            try:
                data = await process.stdin.read(4096)
            except asyncssh.TerminalSizeChanged:
                continue
            if not data:
                return
            received.extend(data)
            process.stdout.write(data)

    @asynccontextmanager
    async def lifespan(app):
        async with asyncssh.listen("127.0.0.1", 0, server_factory=LabServer,
                                   process_factory=echo, server_host_keys=[key], encoding=None) as server:
            api.logs.ssh_personal_key = personal_key
            api.logs.resolve_ssh_binding = lambda **kw: ConnectionBinding(
                "itops-enroll", "personal", "127.0.0.1", server.get_port(),
                key.export_public_key().decode(), "confirm", "personal", enrollment.reference,
                enrollment.public_key, enrollment.fingerprint, can_elevate=True
            ) if kw["device_id"] == "3" else ConnectionBinding(
                "account", "access-ssh", "127.0.0.1", server.get_port(),
                key.export_public_key().decode(), "confirm", "key", shared.reference,
                shared.public_key, shared.fingerprint, can_elevate=True
            ) if kw["device_id"] == "4" else ConnectionBinding(
                "account", "access-ssh", "127.0.0.1", server.get_port(),
                key.export_public_key().decode(), "confirm", "password", None, None, None)
            started.set()
            yield
            app.state.ssh_broker.logout(identity.token)

    api = SimpleNamespace(
        auth=SimpleNamespace(verify_user_password=lambda user, password: user == "alice" and password == "confirm",
                             get_session=lambda token, refresh: identity if token == identity.token else None),
        logs=SimpleNamespace(),
        model=SimpleNamespace(
            get_device_row=lambda dtype, id: dict(device_type=dtype, id=id, ip="127.0.0.1", device_subtype="Linux"),
            _device_service=SimpleNamespace(_access_slot=DeviceService._access_slot,
                                            get_access_credentials=lambda **kw: dict(login="test", password="local"))),
        device_types=SimpleNamespace(load_schema=lambda _: (
            [dict(field_key="device_subtype")], [dict(action_key="ssh", target_kind="builtin", os_scope="Linux")]))
    )
    app = FastAPI(lifespan=lifespan)
    register_ssh_routes(app, lambda: api, lambda: identity)
    app.mount("/web", StaticFiles(directory=Path(__file__).resolve().parents[1] / "web"))

    @app.get("/")
    def page():
        return HTMLResponse("""<link rel="stylesheet" href="/web/app.css">
            <link rel="stylesheet" href="/web/vendor/xterm/xterm.css">
            <div class="nav-actions"></div><section id="cards-grid"></section>
            <section id="detail-panel">inventory</section>""" + "".join(
            f'<script src="/web/{name}.js"></script>' for name in [
                "shared_api", "shared_icons", "shared_ui", "shared_remote_actions", "shared_device_repository",
                "vendor/xterm/xterm", "vendor/xterm/addon-fit", "shared_terminal"]))

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", loop="asyncio"))
        thread = threading.Thread(target=lambda: asyncio.run(server.serve(sockets=[sock])), daemon=True)
        thread.start()
        try:
            assert started.wait(8)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}", received, api
        finally:
            server.should_exit = True
            thread.join(8)


@pytest.fixture(params=["direct", "caddy"])
def browser_endpoint(request, local_console, tmp_path):
    import base64
    import hashlib
    import os
    import shutil
    import subprocess
    import time
    from datetime import datetime, timedelta, timezone
    from ipaddress import ip_address
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    upstream, received, api = local_console
    if request.param == "direct":
        yield upstream, received, api, []
        return
    binary = shutil.which("caddy") or Path("tools/caddy-local/caddy.exe").resolve()
    if not Path(binary).exists():
        pytest.skip("Caddy unavailable")
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    (tmp_path / "cert.pem").write_bytes(cert.public_bytes(pem))
    (tmp_path / "key.pem").write_bytes(key.private_bytes(
        pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(der).digest()).decode()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"https://127.0.0.1:{port}"
    (tmp_path / "Caddyfile").write_text(
        "{\n admin off\n persist_config off\n auto_https off\n}\n" + url + " {\n bind 127.0.0.1\n"
        " tls cert.pem key.pem\n reverse_proxy " + upstream + "\n}\n", encoding="utf-8")
    env = dict(os.environ, XDG_DATA_HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path), APPDATA=str(tmp_path))
    with subprocess.Popen([binary, "run", "--config", "Caddyfile"], cwd=tmp_path, env=env,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proxy:
        try:
            for _ in range(100):
                assert proxy.poll() is None
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.2):
                        break
                except OSError:
                    time.sleep(.05)
            else:
                pytest.fail("Caddy unavailable")
            yield url, received, api, ["--ignore-certificate-errors-spki-list=" + pin]
        finally:
            proxy.terminate()


def test_terminal_in_browser(browser_endpoint):
    url, received, api, args = browser_endpoint
    with pytest.importorskip("playwright.sync_api").sync_playwright() as pw:
        browser = pw.chromium.launch(channel=None if sys.platform.startswith("linux") else "chrome",
                                     headless=True, args=args)
        page = browser.new_page()
        page.set_default_timeout(6000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=url)
        page.goto(url)
        assert page.evaluate("""() => {
            const ssh = [{target_kind:"builtin",target_value:"ssh"}];
            const grants = [{code:"network_equipment",granted:true,permissions:["ssh_connect"]}];
            const schema = {actions:[{...ssh[0],action_key:"ssh",os_scope:"linux,synology dsm"},
                {action_key:"web",target_value:"web",target_kind:"builtin"}]};
            const buttons = os => NMPSharedTerminal.actions(NMPRemoteActions.actionsForDevice(schema,
                {device_subtype:os,action_double_click:"web"}), grants);
            const [action] = buttons("Linux");
            return action?.icon === "ssh-terminal" && NMPSharedIcons.get(action.icon)?.label === "Terminal SSH"
                && buttons("Synology DSM").length === 1 && !buttons("Windows").length &&
                !NMPSharedTerminal.actions(ssh, []).length && !NMPSharedTerminal.actions([], grants).length;
        }""")
        client = """async (restore) => {
            const repo = NMPDeviceRepository.create({requestJson: async (url, opts) => {
                const response = await fetch(url, {...opts, headers:{"Content-Type":"application/json"}});
                const result = await response.json(); window.used = result.ticket; return result;
            }});
            const prepare = async (device, payload) => {
                if (device.id === "3" && window.installEnabled) {
                    if (payload.enrollment === "preview")
                        return {step:"enrollment",token:"lab",address:"127.0.0.1",port:22,allow_admin:true};
                    if (payload.enrollment === "install" && payload.scope==="lab" && payload.session_password==="confirm") {
                        window.installed = true;
                        return {step:"ready",method:"personal"};
                    }
                }
                if (device.id !== "1") return {step:"ready"};
                if (!payload.trust && !window.pinned) return {step:"trust", token:"host", mode_version:"version", roles:["lab"],address:"127.0.0.1",
                    port:22,login:"root",fingerprint:"SHA256:fixture"};
                if (!payload.scope) return {step:"shared",token:"scope",login:"root",address:"127.0.0.1"};
                return {step:payload.scope==="scope" && (payload.trust==="host" || window.pinned) ? "ready" : "invalid"};
            };
            window.openConsole = id => NMPSharedTerminal.openDevice({device_type:"switch",id,name:"Local"+id},
                {terminalTicket:repo.terminalTicket,elevateTerminal:repo.elevateTerminal,prepareTerminal:prepare,saveHostTrust:async(type,key,data)=>{
                    window.pinned = key==="1" && data.mode==="tofu" && data.reference==="SHA256:fixture"
                        && data.observed===data.reference && data.version_token==="version";
                    return {ok:true};
                }});
            if (restore) NMPSharedTerminal.restore(() => repo);
            else void openConsole("1");
        }"""
        page.evaluate(client, False)
        assert page.locator('[name=observed]').input_value() == "SHA256:fixture"
        assert page.locator('[name=mode] option').count() == 3
        assert page.locator('[name=mode]').input_value() == "tofu"
        assert page.locator('[name=reference]').is_disabled()
        page.get_by_role("button", name="Annuler").click()
        page.locator(".ssh-screen").wait_for(state="detached")
        assert not page.evaluate("Boolean(window.used)")
        page.evaluate("() => {void openConsole('1')}")
        if url.startswith("https:"):
            assert page.locator('[name=mode]').input_value() == "tofu"
            page.get_by_role("button", name="Continuer").click()
            page.get_by_role("button", name="Accepter la première empreinte", exact=True).click()
            page.locator('[name=session_password]').fill("temporary")
            page.locator(".credential-prompt-dialog button[type=submit]").click()
            page.wait_for_function("window.pinned === true")
        else:
            page.locator('[name=mode]').select_option("trusted")
            assert page.locator('[name=reference]').is_enabled()
            page.get_by_role("button", name="Continuer").click()
            page.get_by_text("SHA256:fixture", exact=True).wait_for()
            assert not page.evaluate("Boolean(window.used)")
            page.get_by_role("button", name="Empreinte", exact=False).click()
        assert not page.evaluate("Boolean(window.used)")
        page.get_by_role("button", name="Autoriser pour le cluster").click()
        page.get_by_role("button", name="Utiliser le mot de passe").click()
        page.get_by_role("button", name="Local1", exact=True).wait_for()
        page.wait_for_function("document.querySelector('.xterm-rows')?.textContent.includes('ready>')")
        # The last row must fit inside the content area, even after resizing.
        def check_terminal_bounds():
            page.wait_for_function("""() => {
                const terminal = document.querySelector('.ssh-screen:not([hidden]) .xterm');
                const screen = terminal?.querySelector('.xterm-screen');
                if (!screen || !screen.clientHeight) return false;
                const area = terminal.getBoundingClientRect();
                const grid = screen.getBoundingClientRect();
                return grid.bottom <= area.bottom + 0.5 && grid.right <= area.right + 0.5;
            }""", timeout=2500)

        check_terminal_bounds()
        replay = page.evaluate("""() => new Promise(resolve => {
            const socket = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/terminal/ws");
            socket.onopen = () => socket.send(window.used);
            socket.onclose = event => resolve(event.code);
        })""")
        assert replay == 4403
        page.get_by_role("button", name="Affichage").click()
        page.locator('[name=fontSize]').fill("18")
        page.locator('[name=palette]').select_option("green")
        page.locator("form").filter(has=page.locator("[name=fontSize]")).locator("button[type=submit]").click()
        page.wait_for_function("document.querySelector('.xterm-screen').parentElement.style.backgroundColor === 'rgb(6, 21, 15)' || document.querySelector('.xterm-rows').style.fontSize === '18px' || getComputedStyle(document.querySelector('.xterm-rows')).fontSize === '18px'")
        original_viewport = page.viewport_size
        for height in (631, 745, 910):
            page.set_viewport_size({"width": 960, "height": height})
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            check_terminal_bounds()
        page.set_viewport_size(original_viewport)
        check_terminal_bounds()
        page.locator(".xterm-screen").click()
        page.keyboard.press("ArrowUp")
        page.keyboard.type("abc")
        page.wait_for_function("document.querySelector('.xterm-rows').textContent.includes('abc')")
        assert b"\x1b[Aabc" in received
        page.evaluate("""() => {
            const clipboardData = new DataTransfer();
            clipboardData.setData('text/plain','never-run\\n');
            document.querySelector('.ssh-screen').dispatchEvent(new ClipboardEvent('paste',{clipboardData,bubbles:true}));
        }""")
        page.get_by_role("button", name="Annuler").click()
        page.evaluate("navigator.clipboard.writeText('rightclick')")
        page.locator(".ssh-screen").click(button="right")
        page.wait_for_function("document.querySelector('.xterm-rows').textContent.includes('rightclick')")
        assert b"rightclick" in received
        page.get_by_role("button", name="Retour").click()
        assert page.locator("#detail-panel").is_visible()
        page.evaluate("openConsole('1')")
        assert page.locator(".ssh-screen").count() == 1
        page.evaluate("() => {void openConsole('2')}")
        page.get_by_role("button", name="Utiliser le mot de passe").click()
        page.get_by_role("button", name="Local2", exact=True).wait_for()
        assert page.locator(".ssh-screen").count() == 2
        assert b"never-run" not in received
        page.reload()
        page.evaluate(client, True)
        page.get_by_role("button", name="switch 1", exact=True).wait_for()
        page.get_by_role("button", name="switch 2", exact=True).wait_for()
        page.keyboard.type("resumed")
        page.wait_for_function("document.querySelector('.ssh-screen:not([hidden]) .xterm-rows').textContent.includes('resumed')")
        assert b"resumed" in received
        elevation_request = """async password => (await fetch("/devices/switch/3/terminal-elevate", {
            method:"POST", headers:{"Content-Type":"application/json"},
            body:JSON.stringify({session_password:password})
        })).status"""
        assert page.evaluate(elevation_request, "confirm") == 403
        api.reject_enrollment = True
        page.evaluate("openConsole('3')")
        failure = page.get_by_text("Inscription Linux refusée.", exact=False)
        failure.wait_for()
        assert "Coffre de secrets → Politiques d’accès SSH" in failure.inner_text()
        assert "réparation" in failure.inner_text()
        page.evaluate("window.installEnabled = true; openConsole('3')")
        page.get_by_role("button", name="Installer et se connecter").wait_for()
        api.reject_enrollment = False
        page.locator("[name=session_password]").fill("confirm")
        page.get_by_role("button", name="Installer et se connecter").click()
        page.wait_for_function("window.installed === true")
        page.get_by_role("button", name="Local3", exact=True).wait_for()
        assert page.evaluate(elevation_request, "wrong") == 403
        page.get_by_role("button", name="Passer administrateur").click()
        page.locator("[name=session_password]").fill("confirm")
        page.locator(".credential-prompt-dialog button[type=submit]").click()
        page.get_by_role("button", name="ADMIN · Local3", exact=True).wait_for()
        assert page.locator(".ssh-workspace.ssh-admin").count() == 1
        check_terminal_bounds()
        page.get_by_role("button", name="Quitter le mode administrateur").click()
        assert page.get_by_role("button", name="Local3", exact=True).get_attribute("aria-pressed") == "true"
        assert not page.locator(".ssh-workspace.ssh-admin").count()
        check_terminal_bounds()
        page.evaluate("openConsole('4')")
        page.get_by_role("button", name="Passer administrateur").click()
        page.locator("[name=session_password]").fill("confirm")
        page.locator(".credential-prompt-dialog button[type=submit]").click()
        page.wait_for_function("document.querySelector('.ssh-screen:not([hidden]) .xterm-rows').textContent.includes('Linux authentication>')")
        assert "root via" not in page.locator(".ssh-workspace").inner_text()
        assert not page.locator(".ssh-admin-active, .ssh-workspace.ssh-admin").count()
        page.get_by_role("button", name="Annuler l’élévation").click()
        for value in ("denied", "ok"):
            page.get_by_role("button", name="Passer administrateur").click()
            page.locator("[name=session_password]").fill("confirm")
            page.locator(".credential-prompt-dialog button[type=submit]").click()
            page.wait_for_function("document.querySelector('.ssh-screen:not([hidden]) .xterm-rows').textContent.includes('Linux authentication>')")
            assert not page.locator(".ssh-admin-active").count()
            page.keyboard.type(value)
            page.keyboard.press("Enter")
            if value == "denied":
                page.get_by_role("button", name="Passer administrateur").wait_for()
                assert not page.locator(".ssh-admin-active").count()
        page.get_by_role("button", name="ADMIN · Local4", exact=True).wait_for()
        assert page.locator(".ssh-tabs .ssh-root-confirmed").inner_text().lower() == "root confirmé"
        assert "ITOPS-ROOT-" not in page.locator(".ssh-workspace").inner_text()
        page.get_by_role("button", name="Quitter le mode administrateur").click()
        assert page.get_by_role("button", name="Local4", exact=True).get_attribute("aria-pressed") == "true"
        api.auth.get_session = lambda *a, **kw: None
        page.wait_for_function("document.querySelectorAll('.ssh-screen').length === 0")
        assert not errors
        browser.close()


@pytest.mark.parametrize(("scheme", "origin", "accepted"), [
    ("wss", "https://itops.mvl", True),
    ("wss", "https://other.invalid", False),
    ("ws", "http://itops.mvl", False),
    ("wss", "", False),
])
def test_socket_origin(scheme, origin, accepted):
    from monitoring.api.ssh_routes import same_origin

    socket_info = SimpleNamespace(headers={"host": "itops.mvl", "origin": origin},
                                  url=SimpleNamespace(scheme=scheme, hostname="itops.mvl"))
    assert same_origin(socket_info) is accepted


def test_loopback_header_is_not_sufficient():
    from monitoring.api.ssh_routes import same_origin

    socket_info = SimpleNamespace(headers={"host": "localhost", "origin": "http://localhost"},
                                  url=SimpleNamespace(scheme="ws", hostname="localhost"),
                                  client=SimpleNamespace(host="192.0.2.1"))
    assert not same_origin(socket_info)
    socket_info.client.host = "127.0.0.1"
    assert same_origin(socket_info)
