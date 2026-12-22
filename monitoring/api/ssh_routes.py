"""Authenticated SSH attachment and bounded binary PTY transport."""
import asyncio
import json
import os
from contextlib import suppress

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from monitoring.api.schemas import DeviceCredentialRevealRequest
from monitoring.services.ssh_broker import SshBroker
from monitoring.services.ssh_sessions import ConcurrentSession


class TerminalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: list[str] = Field(default_factory=list, max_length=128)
    resume: bool = False
    password_rescue: StrictBool = False


def secure_transport(connection):
    if connection.url.scheme in {"https", "wss"}:
        return True
    # A Host header alone cannot establish that the client is local.
    return (connection.url.hostname in {"localhost", "127.0.0.1", "::1"}
            and connection.client is not None and connection.client.host in {"127.0.0.1", "::1"})


class SSHRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request):
            if not secure_transport(request):
                raise HTTPException(403, "HTTPS est requis pour la console SSH.")
            try:
                response = await handler(request)
            except RequestValidationError:
                # The default validation response can include the submitted credentials.
                raise HTTPException(422, "Paramètres SSH invalides.") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return guarded


def ssh_router():
    return APIRouter(route_class=SSHRoute)


def same_origin(socket):
    host = socket.headers.get("host", "")
    scheme = "https://" if socket.url.scheme == "wss" else "http://"
    return bool(host and secure_transport(socket) and socket.headers.get("origin") == scheme + host)


async def relay(socket, broker, handle, console):
    await asyncio.wait_for(console.ready.wait(), 30)
    if console.ended.is_set():
        raise PermissionError
    process = console.process
    binding = console.admission.binding
    marker = process.get_extra_info("itops_root_marker") if binding.elevated else None
    forced = binding.elevated and binding.method == "personal" and not binding.su_path
    if binding.elevated and not forced and not marker:
        raise PermissionError
    status = dict(ready=True, can_elevate=binding.can_elevate and not binding.elevated,
                  interactive_linux=binding.method == "key" and binding.can_elevate,
                  su=bool(binding.su_path), elevated=binding.elevated, login=console.admission.login,
                  method=process.get_extra_info("itops_method"), root_confirmed=forced)
    await socket.send_json(status)

    async def output():
        pending = b""
        while data := await process.stdout.read(16384):
            if marker and not status["root_confirmed"]:
                data = pending + data
                before, found, after = data.partition(marker)
                if found:
                    if before:
                        await socket.send_bytes(before)
                    status["root_confirmed"] = True
                    await socket.send_json(status)
                    data = after
                else:
                    # Buffer only a possible split marker. Forward password prompts immediately.
                    pos = data.rfind(marker[:1])
                    if pos >= 0 and marker.startswith(data[pos:]):
                        pending, data = data[pos:], data[:pos]
                    else:
                        pending = b""
            if data:
                await socket.send_bytes(data)
        return "close"

    async def commands():
        while True:
            frame = await socket.receive()
            if frame["type"] == "websocket.disconnect":
                return "detach"
            data = frame.get("bytes")
            if data is not None:
                if not 0 < len(data) <= 65536:
                    raise ValueError
                broker.record_input(console.admission, handle)
                process.stdin.write(data)
                await process.stdin.drain()
                continue
            raw = frame.get("text", "")
            if len(raw) > 256:
                raise ValueError
            message = json.loads(raw)
            if message == {"close": True}:
                return "close"
            if not isinstance(message, dict):
                raise ValueError
            cols, rows = message.get("cols"), message.get("rows")
            if type(cols) is not int or type(rows) is not int or not (1 <= cols <= 1000 and 1 <= rows <= 500):
                raise ValueError
            process.change_terminal_size(cols, rows)

    tasks = [asyncio.create_task(fn()) for fn in (commands, output, console.ended.wait)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        return all(task.result() == "detach" for task in done)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def register_ssh_routes(app, get_services, require_session):
    resume_seconds = int(os.getenv("NMP_SSH_RESUME_SECONDS", "60"))
    admin_idle = int(os.getenv("NMP_SSH_ADMIN_IDLE_SECONDS", "300"))
    broker = app.state.ssh_broker = SshBroker(resume_seconds=resume_seconds, admin_idle_seconds=admin_idle)

    router = ssh_router()

    @router.post("/devices/{device_type}/{device_id}/terminal-ticket")
    async def issue(device_type: str, device_id: str, payload: TerminalRequest,
                    session=Depends(require_session)):
        try:
            ticket = await broker.issue(get_services(), session, (device_type, device_id),
                                        payload.confirmed, payload.resume, password_rescue=payload.password_rescue)
            if ticket is None:
                return {"password_rescue_required": True}
            return {"ticket": ticket}
        except ConcurrentSession as conflict:
            return {"confirm": sorted(conflict.users)}
        except (ValueError, PermissionError) as exc:
            raise HTTPException(403, "Terminal SSH non configuré ou accès refusé. Demandez à un administrateur de vérifier vos droits et l’état de l’équipement dans Coffre de secrets → Politiques d’accès SSH.") from exc

    @router.post("/devices/{device_type}/{device_id}/terminal-elevate")
    async def elevate(device_type: str, device_id: str, payload: DeviceCredentialRevealRequest,
                      session=Depends(require_session)):
        from monitoring.api.app import verify_credential_session

        api = get_services()
        await asyncio.to_thread(verify_credential_session, api, session, payload)
        try:
            ticket = await broker.issue(api, session, (device_type, device_id, "admin"), [], False)
        except (ValueError, PermissionError) as exc:
            raise HTTPException(403, "Élévation SSH refusée.") from exc
        return {"ticket": ticket}

    app.include_router(router)

    @app.websocket("/terminal/ws")
    async def attach(socket: WebSocket):
        if not same_origin(socket):
            await socket.close(code=4403)
            return
        await socket.accept()
        console = None
        detach = False
        code = 1000
        try:
            ticket = await asyncio.wait_for(socket.receive_text(), 5)
            if len(ticket) > 128:
                raise PermissionError
            handle, console = await broker.attach(get_services(), ticket)
            detach = await relay(socket, broker, handle, console)
        except (PermissionError, ValueError, ConcurrentSession, KeyError, TimeoutError):
            code = console.failure_code if console else 4403
        except (WebSocketDisconnect, OSError):
            detach = True
        except Exception:
            code = 1011
        finally:
            if console:
                admission = console.admission
                if detach and not admission.parent:
                    broker.close(admission.owner, (*admission.device, "admin"))
                    with suppress(PermissionError):
                        broker.sessions.detach(admission.owner, handle)
                elif broker.sessions.existing(admission.owner, admission.device) == handle:
                    broker.close(admission.owner, admission.device)
            with suppress(RuntimeError, OSError, WebSocketDisconnect):
                await socket.close(code=code)
