"""Proxmox VE standalone hosts. Fixed operations, no shell supplied by a client."""

import re
import secrets
import json
import time

from monitoring.services import collector_tls
from monitoring.services.collector_service import proxmox_server, validate_proxmox_token


class ProxmoxDeployment:
    label = "Proxmox VE · PVEAuditor en lecture seule sur /"
    supports = staticmethod(proxmox_server)
    prerequisite = "Accès nominatif avec sudo restreint. Hôtes autonomes uniquement."
    hints = (
        "Vérifiez l’accès SSH.",
        "Vérifiez le mode autonome et l’identifiant API au format utilisateur@pve!jeton.",
        "Vérifiez le certificat du nœud et l’empreinte HTTPS approuvée.",
        "Vérifiez le compte existant. Aucun compte externe ne sera modifié.",
    )
    inspection = (
        "Version et mode autonome",
        "Certificat HTTPS",
        "Compte et jetons existants",
    )
    provisioning = (
        "Compte de collecte",
        "Droits de lecture",
        "Jeton à privilèges séparés",
    )
    rotation = ("Nouveau jeton à privilèges séparés",)

    def __init__(self, connection, username, previous):
        validate_proxmox_token(username)
        user, token = username.split("!")
        if not re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,59}@pve", user
        ) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,59}", token):
            raise ValueError
        self.connection = connection
        self.user = user
        self.old = None
        self.marker = "ITops-" + secrets.token_hex(16)
        if previous:
            prior_user, self.old = previous["username"].split("!")
            if prior_user != user or not re.fullmatch(
                r"ITops-[a-f0-9]{32}", previous["marker"]
            ):
                raise ValueError
            self.marker = previous["marker"]
            token = "itops-" + secrets.token_hex(8)
        self.token = token
        self.metadata = dict(username=user + "!" + token, marker=self.marker)
        self.created = False
        self.trust = None

    async def operation(self, op, token=None):
        return await self.connection.operation(op, user=self.user, marker=self.marker, token=token)

    async def inspect(self, target, pem, actor, advance):
        version = await self.operation("version")
        if not re.match(r"pve-manager/\d+\.", version):
            raise ValueError
        advance()
        live = await collector_tls.inspect_certificate(target.ip, 8)
        collector_tls.describe(live)
        if not pem:
            # Authenticate the public leaf through the already pinned SSH channel.
            pem = await self.operation("certificate")
            self.trust = collector_tls.TrustedCertificate(
                module=target.module,
                record_id=target.id,
                ip=target.ip,
                pem=live,
                approved_by=actor,
                approved_at=time.time(),
            )
        if collector_tls.fingerprint(pem) != collector_tls.fingerprint(live):
            raise ValueError
        self.pem = live
        advance()
        await self.operation("check" if self.old else "available", self.old)
        advance()

    async def create(self, advance):
        if not self.old:
            await self.operation("create")
            advance()
            await self.operation("grant")
            advance()
        raw = await self.operation("issue", self.token)
        self.created = True
        payload = json.loads(raw)
        if payload["full-tokenid"] != self.metadata["username"]:
            raise ValueError
        validate_proxmox_token(payload["full-tokenid"], payload["value"])
        await self.operation("grant-token", self.token)
        advance()
        return payload["value"]

    async def revoke(self, name):
        await self.operation("remove", name)
