"""A disposable SNMP agent bound only to loopback, with synthetic credentials."""

import asyncio
import secrets
import socket

import pytest

from monitoring.services.snmp_collector import Metric, poll


@pytest.mark.parametrize("version,protocol", [("v3", "sha256"), ("v3", "sha1"), ("v2c", None)])
def test_isolated_agent(monkeypatch, version, protocol):
    from pysnmp.entity import config, engine
    from pysnmp.entity.rfc3413 import cmdrsp, context
    from pysnmp.carrier.asyncio.dgram import udp
    from pysnmp.hlapi.v3arch.asyncio import UdpTransportTarget

    async def scenario():
        agent = engine.SnmpEngine()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        endpoint = sock.getsockname()
        transport = udp.UdpTransport().open_server_mode(sock=sock)
        config.add_transport(agent, udp.DOMAIN_NAME, transport)
        try:
            secret = secrets.token_hex(16)
            if version == "v3":
                privacy = secrets.token_hex(16)
                config.add_v3_user(
                    agent,
                    "fixture",
                    config.USM_AUTH_HMAC96_SHA if protocol == "sha1" else config.USM_AUTH_HMAC192_SHA256,
                    secret,
                    config.USM_PRIV_CFB128_AES,
                    privacy,
                )
                config.add_vacm_user(agent, 3, "fixture", "authPriv", readSubTree=(1, 3, 6, 1, 2, 1, 1))
                access = dict(
                    version=version, username="fixture", auth_protocol=protocol, auth=secret, privacy=privacy
                )
            else:
                config.add_v1_system(agent, "fixture", secret)
                config.add_vacm_user(agent, 2, "fixture", "noAuthNoPriv", readSubTree=(1, 3, 6, 1, 2, 1, 1))
                access = dict(version=version, community=secret)
            ctx = context.SnmpContext(agent)
            cmdrsp.GetCommandResponder(agent, ctx)
            cmdrsp.NextCommandResponder(agent, ctx)
            create = UdpTransportTarget.create

            async def local(addr, **kwargs):
                assert addr == ("127.0.0.1", 161)
                return await create(endpoint, **kwargs)

            monkeypatch.setattr(UdpTransportTarget, "create", local)
            values = await poll(
                "127.0.0.1",
                access,
                [
                    Metric(key="uptime", label="Uptime", oid="1.3.6.1.2.1.1.3.0", type="integer"),
                    Metric(key="system", label="System", oid="1.3.6.1.2.1.1.1", kind="table"),
                ],
            )
            assert values[0]["quality"] == "ok" and values[0]["value"] >= 0
            assert values[1]["quality"] == "ok" and values[1]["instance"] == "0"
        finally:
            agent.close_dispatcher()
            sock.close()

    asyncio.run(scenario())
