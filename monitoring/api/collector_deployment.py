"""Privileged deployment endpoints share the SSH transport and account guards."""

from typing import Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from monitoring.api.ssh_routes import ssh_router
from monitoring.services.collector_deployment import DeploymentJobs, RequestTarget
from monitoring.services.collector_service import Conflict


class DeploymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    assignment: str = Field(pattern=r"^rule[0-9]{1,6}$")
    revision: int = Field(ge=0)
    id: str = Field(min_length=1, max_length=191)
    ip: str = Field(min_length=1, max_length=64)
    action: Literal["inspect", "deploy", "rotate"]
    confirmed: StrictBool = False
    session_password: str | None = Field(default=None, min_length=1, repr=False, exclude=True)


def register_deployment(app, authorize):
    jobs = DeploymentJobs()
    app.state.collector_deployments = jobs
    router = ssh_router()

    @router.post("/collectors/deployments")
    async def start(
        request: Request, body: DeploymentRequest, session=Depends(authorize)
    ):
        if body.action != "inspect" and not body.confirmed:
            raise HTTPException(422, "Confirmation requise.")
        target = RequestTarget(body.assignment, body.revision, body.id, body.ip)
        try:
            if body.session_password is not None:
                import asyncio
                from monitoring.api.app import verify_credential_session

                await asyncio.to_thread(verify_credential_session, request.app.state.services, session, body)
                return await jobs.start(request.app.state, session, target, body.action, elevated=True)
            return await jobs.start(request.app.state, session, target, body.action)
        except Conflict:
            raise HTTPException(
                409,
                "Cible modifiée, occupée ou déjà configurée. Actualisez les affectations.",
            ) from None
        except PermissionError:
            raise HTTPException(403, "Accès refusé ou jeton externe protégé.") from None
        except (ValueError, KeyError):
            raise HTTPException(
                422, "Vérifiez le compte technique et la cible."
            ) from None

    @router.get("/collectors/deployments/{key}")
    async def status(key: str, session=Depends(authorize)):
        try:
            return jobs.status(session, key)
        except KeyError:
            raise HTTPException(
                404,
                "Suivi indisponible. Vérifiez la cible avant toute nouvelle opération.",
            ) from None

    app.include_router(router)
