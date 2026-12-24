"""Deployment from effective assignments. Only connector-defined operations are allowed."""

import asyncio
import hashlib
import logging
import secrets
from dataclasses import dataclass
from time import monotonic
from types import SimpleNamespace

import asyncssh

from monitoring.config.settings_secrets import read_credential_fields
from monitoring.services.collector_models import destination
from monitoring.services.collector_service import Conflict, device_key
from monitoring.services.proxmox_deployment import ProxmoxDeployment
from monitoring.services.ssh_sessions import ConcurrentSession
from monitoring.services.ssh_terminal import (
    AutomationDenied, CollectionPolicyRequired, CollectionConfirmationRequired, CollectionSetupRequired, PersonalAutomationDenied,
)
from monitoring.services.ssh_personal import EnrollmentDenied

CONNECTORS = {"proxmox": ProxmoxDeployment}
log = logging.getLogger(__name__)


def deployments(engine, cfg, devices, candidates=None):
    """Reuse projection including missing tokens, exclusions and assignment priority."""
    if candidates is None:
        candidates = engine.token_candidates(cfg, devices)
    candidates = {k: set(v) for k, v in candidates.items()}
    rules = {id(r): "rule" + str(i) for i, r in enumerate(cfg.os_rules)}
    protocols = {p.code: p.protocol for p in cfg.profiles}
    result = {}
    for row in devices:
        module, rid = row["module"], row["id"]
        rule = engine.winning_rule(cfg, module, row)
        if not rule or not rule.enabled or not rule.owner:
            continue
        key = device_key(module, rid)
        code = rule.credential_id
        if key not in candidates.get(code, ()) or cfg.token_sets[code].single:
            continue
        connector = CONNECTORS.get(protocols[rule.profile_id])
        if not connector or not connector.supports(module, row):
            continue
        entry = result.setdefault(
            rules[id(rule)],
            dict(
                label=connector.label, prerequisite=connector.prerequisite, targets=[]
            ),
        )
        ref = cfg.token_sets[code].refs.get(key, "")
        entry["targets"].append(
            dict(
                id=rid,
                ip=row["ip"],
                name=row["name"],
                configured=bool(ref),
                managed=ref.startswith("collector-managed-"),
            )
        )
    return result


@dataclass(frozen=True)
class RequestTarget:
    assignment: str
    revision: int
    id: str
    ip: str


def prepare(engine, actor, request):
    cfg, revision = engine.snapshot()
    if revision != request.revision:
        raise Conflict
    devices = engine._inventory_catalog(actor, target=request.id)["devices"]
    plan = deployments(engine, cfg, devices).get(request.assignment)
    if not plan or not any(
        d["id"] == request.id and d["ip"] == request.ip for d in plan["targets"]
    ):
        raise Conflict
    rule = cfg.os_rules[int(request.assignment[4:])]
    module, code = rule.module, rule.credential_id
    if not engine.permits_source(actor, "device", module, "update"):
        raise PermissionError
    account = cfg.technical_accounts[code]
    if engine._directory_account(engine.technical_record(account)):
        raise PermissionError
    access = engine._stored_access(cfg, code)
    ip = destination(request.ip, access.networks or [request.ip])
    profile = cfg.resolved_profile(rule.profile_id)
    access.require_protocol(profile)
    key = device_key(module, request.id)
    ref = cfg.token_sets[code].refs.get(key)
    previous = (
        read_credential_fields(engine.secrets, ref).get("deployment") if ref else None
    )
    if ref and not previous:
        raise PermissionError
    return SimpleNamespace(
        module=module,
        id=request.id,
        ip=ip,
        key=key,
        account=account,
        profile=profile,
        username=access.username,
        previous=previous,
        connector=CONNECTORS[profile.protocol],
        revision=revision,
        pem=cfg.trusted_certificate(module, request.id, ip),
    )


def ssh_remedy(exc):
    if isinstance(exc, (EnrollmentDenied, CollectionSetupRequired, asyncssh.PermissionDenied)):
        return "restricted"
    if type(exc) is AutomationDenied:
        return "retry"
    if isinstance(exc, CollectionConfirmationRequired):
        return "elevate"
    if isinstance(exc, CollectionPolicyRequired):
        return "policy"
    if isinstance(exc, PersonalAutomationDenied):
        return "manual"
    if isinstance(exc, asyncssh.HostKeyNotVerifiable):
        return "settings"
    if isinstance(exc, PermissionError):
        return "settings"
    return "retry"


def ssh_failure(exc):
    if isinstance(exc, EnrollmentDenied):
        return "Accès de collecte non inscrit. Préparez le programme sudo restreint sur cet hôte."
    if isinstance(exc, AutomationDenied):
        return str(exc)
    if isinstance(exc, asyncssh.HostKeyNotVerifiable):
        return "Empreinte SSH non reconnue. Comparez la clé d’hôte avec la console du serveur avant de l’approuver."
    if isinstance(exc, asyncssh.PermissionDenied):
        return "Le serveur a refusé la clé SSH du compte sélectionné. Vérifiez la clé autorisée sur l’hôte."
    if isinstance(exc, ConcurrentSession):
        return (
            "Une autre session SSH est en cours. Attendez sa fermeture puis réanalysez."
        )
    if isinstance(exc, asyncio.CancelledError):
        return "Session SSH interrompue. Vérifiez vos droits et relancez l’analyse."
    if isinstance(exc, PermissionError):
        return "Accès SSH non autorisé pour cette session. Vérifiez le compte actif, les rôles et les politiques d’accès SSH."
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return "Connexion SSH impossible. Vérifiez l’adresse, le port, le service SSH et le pare-feu."
    return "Ouverture de la session SSH impossible. Vérifiez la clé active et les autorisations du compte."


class Deployment:
    def __init__(self, target, action):
        self.target = target
        self.action = action
        self.done = False
        self.error = ""
        self.remedy = ""
        self.index = 0
        self.revision = target.revision
        self.steps = ["Accès SSH et identité de l’hôte", *target.connector.inspection]
        if action != "inspect":
            self.steps.extend(
                target.connector.rotation
                if action == "rotate"
                else target.connector.provisioning
            )
            self.steps.extend(
                ["Test de collecte HTTPS", "Enregistrement dans le coffre"]
            )
            if action == "rotate":
                self.steps.append("Révocation de l’ancien jeton")

    def advance(self):
        self.index += 1

    def status(self):
        return dict(
            steps=self.steps,
            completed=self.index,
            done=self.done,
            error=self.error,
            remedy=self.remedy,
            revision=self.revision,
        )

    async def execute(self, engine, services, broker, session, request, elevated=False):
        t = self.target
        async with broker.automation(
            services, session, (t.module, t.id), t.ip, confirmed=elevated
        ) as (conn, verify):
            self.advance()
            adapter = t.connector(conn, t.username, t.previous)
            await adapter.inspect(t, t.pem, session.subject, self.advance)
            if self.action == "inspect":
                return
            await verify()
            await asyncio.to_thread(prepare, engine, session.subject, request)
            saving = False
            try:
                secret = await adapter.create(self.advance)
                settings = dict(
                    version="api_token",
                    username=adapter.metadata["username"],
                    auth=secret,
                    trusted_certificate=adapter.pem,
                    timeout_s=10,
                    retries=0,
                )
                async with engine.read_slot():
                    rows = await engine._read_metrics(
                        t.ip,
                        settings,
                        [m for m in t.profile.metrics if m.enabled],
                        t.profile.protocol,
                    )
                if not rows or not any(r.get("quality") == "ok" for r in rows):
                    raise ValueError
                self.advance()
                await verify()
                await asyncio.to_thread(prepare, engine, session.subject, request)
                saving = True
                self.revision = await asyncio.to_thread(
                    engine.set_technical_identity,
                    t.account,
                    dict(
                        version="api_token",
                        multi_token=True,
                        username=t.username,
                        tokens={t.key: secret},
                    ),
                    t.revision,
                    session.subject,
                    deployment=adapter,
                )
                self.advance()
            except Exception:
                if adapter.created:
                    # An interrupted commit may already have published the new reference.
                    if saving:
                        cfg, _ = await asyncio.to_thread(engine.snapshot)
                        if await asyncio.to_thread(
                            engine_token_is_current, engine, cfg, t, adapter.metadata
                        ):
                            raise
                    await adapter.revoke(adapter.token)
                raise
            if self.action == "rotate":
                await verify()
                await adapter.revoke(adapter.old)
                self.advance()


def engine_token_is_current(engine, cfg, target, metadata):
    code = next(
        (
            c
            for c, account in cfg.technical_accounts.items()
            if account == target.account
        ),
        None,
    )
    if code not in cfg.token_sets:
        return False
    ref = cfg.token_sets[code].refs.get(target.key)
    return bool(
        ref
        and read_credential_fields(engine.secrets, ref).get("deployment") == metadata
    )


class DeploymentJobs:
    """Short-lived status only. Jobs are owned by the initiating session."""

    def __init__(self):
        self.jobs = {}
        self.tasks = set()

    async def start(self, state, session, request, action, *, elevated=False):
        engine = state.collector
        target = await asyncio.to_thread(prepare, engine, session.subject, request)
        if action not in {"inspect", "deploy", "rotate"}:
            raise ValueError
        if action != "inspect" and (action == "rotate") != bool(target.previous):
            raise Conflict
        for _, job, _ in self.jobs.values():
            # Mutating jobs share the same revisioned collector configuration.
            if not job.done and (
                job.target.ip == target.ip
                or (action != "inspect" and job.action != "inspect")
            ):
                raise Conflict
        if len(self.tasks) >= 4 or len(self.jobs) >= 512:
            raise Conflict
        key = secrets.token_urlsafe(24)
        job = Deployment(target, action)
        self.jobs[key] = (
            hashlib.sha256(session.token.encode()).digest(),
            job,
            monotonic() + 600,
        )
        asyncio.get_running_loop().call_later(600, self.jobs.pop, key, None)

        async def run():
            try:
                async with asyncio.timeout(120):
                    await job.execute(
                        engine, state.services, state.ssh_broker, session, request, elevated
                    )
            except (Exception, asyncio.CancelledError) as exc:
                job.error = "Échec · " + job.steps[min(job.index, len(job.steps) - 1)]
                if job.index == 0:
                    job.error = ssh_failure(exc)
                    job.remedy = ssh_remedy(exc)
                elif job.index < 1 + len(target.connector.inspection):
                    job.error += " · " + target.connector.hints[job.index]
                elif job.revision != target.revision:
                    job.error += " · Nouveau jeton actif. Vérifiez la révocation dans l’interface."
                else:
                    job.error += " · Vérifiez le compte et les jetons sur l’hôte avant de reprendre."
            finally:
                job.done = True
                log.info(
                    "collect-deploy actor=%r target=%r action=%s completed=%d success=%s",
                    session.subject,
                    target.key,
                    action,
                    job.index,
                    not job.error,
                )

        log.info(
            "collect-deploy start actor=%r target=%r action=%s",
            session.subject,
            target.key,
            action,
        )
        task = asyncio.create_task(run())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return {"job": key, **job.status()}

    async def shutdown(self):
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
        self.jobs.clear()

    def status(self, session, key):
        owner, job, expires = self.jobs[key]
        if (
            owner != hashlib.sha256(session.token.encode()).digest()
            or expires < monotonic()
        ):
            raise KeyError
        return job.status()
