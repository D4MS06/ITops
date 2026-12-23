import asyncio
import json
from fastapi import Depends, HTTPException, Request, WebSocket, WebSocketDisconnect

from monitoring.services.collector_service import Busy, Conflict
from monitoring.services.collector_profiles import templates
from monitoring.services.collector_protocols import SWITCH_MODELS
from monitoring.services.collector_models import Profile


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def register_collectors(app, admin, configure=None, authenticated=None):
    @app.get("/collectors/record")
    def record(
        request: Request,
        source: str,
        module: str,
        record_id: str,
        session=Depends(authenticated or admin),
    ):
        return request.app.state.collector.record(
            source, module, record_id, session.subject
        )

    @app.websocket("/collectors/ws")
    async def updates(socket: WebSocket):
        await socket.accept()
        try:
            raw = await asyncio.wait_for(socket.receive_text(), timeout=5)
            if len(raw) > 8192:
                raise ValueError
            data = json.loads(raw)
            if not isinstance(data["token"], str) or not data["token"]:
                raise ValueError
            engine = socket.app.state.collector
            api = socket.app.state.services
            subscription = (data["source"], data["module"], data["record_id"])
            if not all(isinstance(s, str) and 0 < len(s) <= 128 for s in subscription):
                raise ValueError
            while True:
                session = await asyncio.to_thread(api.auth.get_session, data["token"])
                if session is None:
                    await socket.close(code=1008)
                    return
                seq = await asyncio.to_thread(
                    engine.record, *subscription, session.subject, sequences=True
                )
                await socket.send_json(seq)
                if not seq:
                    await socket.close()
                    return
                await asyncio.wait_for(socket.receive_text(), timeout=45)
                await asyncio.sleep(2)
        except WebSocketDisconnect:
            return
        except (ValueError, KeyError, TypeError, TimeoutError):
            await socket.close(code=1008)

    def service(request: Request, session=Depends(configure or admin)):
        request.state.collector_actor = session.subject
        return request.app.state.collector

    @app.get("/collectors/runs")
    def runs(request: Request, engine=Depends(service)):
        cfg, _ = engine.runtime_snapshot(refresh=True)
        return engine.store.reports(
            [
                b.code
                for b in readable_bindings(engine, cfg, request.state.collector_actor)
            ]
        )

    @app.get("/collectors/targets")
    def targets(request: Request, engine=Depends(service)):
        cfg, _ = engine.runtime_snapshot(refresh=True)
        return (
            []
            if cfg.paused
            else visible_targets(engine, cfg, request.state.collector_actor)
        )

    @app.get("/collectors/visible-targets")
    def visible(request: Request, session=Depends(authenticated or admin)):
        engine = request.app.state.collector
        cfg, _ = engine.runtime_snapshot(refresh=True)
        result = dict(
            paused=cfg.paused, targets=visible_targets(engine, cfg, session.subject)
        )
        if cfg.os_rules and engine.permits_source(
            session.subject, "device", "", "read"
        ):
            result["os_rules"] = [
                dict(module=r.module, os_name=r.os_name)
                for r in cfg.os_rules
                if r.enabled and r.scope == "os" and not r.owner
            ]
            result["disabled_devices"] = cfg.disabled_devices
        return result

    def readable_bindings(engine, cfg, actor):
        # Permissions and custom module activation are scoped to a source/module.
        # Keep the decision only for the lifetime of this request.
        allowed = {}
        for binding in cfg.bindings:
            key = binding.source, binding.module
            if key not in allowed:
                allowed[key] = engine.can_read(actor, binding)
            if allowed[key]:
                yield binding

    def visible_targets(engine, cfg, actor):
        return [
            (b.source, b.module, b.record_id)
            for b in readable_bindings(engine, cfg, actor)
            if b.enabled and not cfg.excluded(b)
        ]

    @app.get("/collectors/tokens/catalog")
    def token_catalog(request: Request, engine=Depends(service)):
        try:
            return engine.token_catalog(request.state.collector_actor)
        except PermissionError:
            raise HTTPException(403, "Accès refusé.") from None

    @app.get("/collectors/catalog")
    def catalog(request: Request, engine=Depends(service)):
        try:
            return engine.assignment_catalog(request.state.collector_actor, scripts=True)
        except PermissionError:
            raise HTTPException(403, "Accès refusé.") from None

    @app.get("/collectors/schedule")
    def schedule(request: Request, engine=Depends(service)):
        actor = request.state.collector_actor
        if not engine.is_admin(actor):
            raise HTTPException(403, "Accès refusé.")
        cfg, revision = engine.runtime_snapshot()
        return dict(
            revision=revision,
            paused=cfg.paused,
            schedule=engine.schedule_status(
                cfg, revision, readable_bindings(engine, cfg, actor)
            ),
        )

    @app.get("/collectors/supervision")
    def supervision(request: Request, engine=Depends(service)):
        actor = request.state.collector_actor
        cfg, revision = engine.runtime_snapshot(refresh=True)
        allowed = list(readable_bindings(engine, cfg, actor))
        names = (
            {(r["module"], r["id"]): r["name"] for r in engine.store.device_inventory()}
            if any(b.source == "device" for b in allowed)
            else {}
        )
        runs = engine.store.latest_runs([b.code for b in allowed])
        return dict(
            revision=revision,
            items=[
                dict(
                    code=b.code,
                    name=names.get((b.module, b.record_id), "")
                    if b.source == "device"
                    else "",
                    disabled=not b.enabled or cfg.excluded(b),
                    next_collection=engine.next_collection(cfg, revision, b),
                    **runs.get(b.code, {}),
                )
                for b in allowed
            ],
        )

    @app.get("/collectors/status")
    def status(request: Request, engine=Depends(service)):
        cfg, revision = engine.runtime_snapshot(refresh=True)
        actor = request.state.collector_actor
        privileged = engine.is_admin(actor)
        bindings = list(readable_bindings(engine, cfg, actor))
        return dict(
            schedule=engine.schedule_status(cfg, revision, bindings)
            if privileged
            else None,
            revision=revision,
            paused=cfg.paused,
            profiles=cfg.profiles,
            templates=templates(),
            switch_models=SWITCH_MODELS,
            inherited={
                p.code: cfg.resolved_profile(p.parent_code, automatic=False).metrics
                for p in cfg.profiles
                if p.parent_code
            },
            disabled_devices=cfg.disabled_devices if privileged else {},
            os_rules=[r.model_dump(exclude={"members"}) for r in cfg.os_rules]
            if privileged
            else [],
            defaults=cfg.defaults if privileged else None,
            privileged=privileged,
            credential_labels=cfg.credential_labels if privileged else {},
            account_codes=list(cfg.technical_accounts) if privileged else [],
            credentials=list(cfg.credentials) if privileged else [],
            bindings=bindings,
        )

    @app.post("/collectors/{operation}")
    async def execute(operation: str, request: Request, engine=Depends(service)):
        try:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > 1048576:
                    raise HTTPException(413)
                body.extend(chunk)
            data = json.loads(body, object_pairs_hook=unique_fields)
            actor = request.state.collector_actor
            if not isinstance(data, dict):
                raise ValueError
            if operation == "cycle":
                return await engine.collect_cycle(actor, data["revision"])
            if operation == "agent_script":
                return await asyncio.to_thread(engine.agent_script, data, actor)
            if operation == "probe":
                return await engine.probe_assignment(data, actor)
            if operation == "device_mode":
                return {
                    "revision": await asyncio.to_thread(
                        engine.change,
                        operation,
                        data["value"],
                        data["revision"],
                        actor=actor,
                    )
                }
            if operation == "batch":
                return await engine.batch(data["targets"], actor)
            if operation == "due":
                return await engine.refresh(data["code"], actor=actor, scheduled=True)
            if operation == "import":
                if not await asyncio.to_thread(engine.is_admin, actor):
                    raise PermissionError
                return Profile.model_validate(
                    json.loads(data["content"], object_pairs_hook=unique_fields)
                )
            if operation in (
                "profiles",
                "credentials",
                "bindings",
                "paused",
                "settings",
                "os_rules",
                "assignments",
            ):
                if not await asyncio.to_thread(engine.is_admin, actor):
                    raise PermissionError
                revision = await asyncio.to_thread(
                    engine.change,
                    operation,
                    data["value"],
                    data["revision"],
                    data.get("remove", False),
                    actor,
                )
                return {"revision": revision}
            if operation in ("preview", "refresh"):
                return await engine.refresh(
                    data["code"],
                    operation == "preview",
                    actor,
                    scheduled=operation == "preview" and data.get("smart") is True,
                )
            if operation == "decision":
                return await asyncio.to_thread(
                    engine.decide,
                    data["code"],
                    data["sequence"],
                    data["metric"],
                    data["accept"],
                    actor,
                )
            if operation in ("history", "latest", "events"):
                *_, key, _ = await asyncio.to_thread(
                    engine.resolve, data["code"], True, actor
                )
                if operation == "events":
                    return await asyncio.to_thread(engine.store.events, key)
                return await asyncio.to_thread(
                    engine.store.samples, key, 100 if operation == "history" else 1
                )
            raise HTTPException(404)
        except Busy:
            raise HTTPException(429, "Limite de collecte atteinte.") from None
        except PermissionError:
            raise HTTPException(403, "Accès SNMP refusé.") from None
        except Conflict:
            raise HTTPException(
                409,
                "Configuration modifiée, adresse non approuvée ou collecte suspendue.",
            ) from None
        except (ValueError, KeyError, TypeError, RecursionError):
            raise HTTPException(
                422, "Configuration, référence ou destination SNMP invalide."
            ) from None
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(503, "Collecteur indisponible.") from None
