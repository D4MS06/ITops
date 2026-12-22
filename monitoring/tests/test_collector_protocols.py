"""Offline contract, switch and HTTPS adapter tests."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from monitoring.services.collector_models import Metric, Profile
from monitoring.services.collector_profiles import templates
from monitoring.services.collector_protocols import IDENTITY, recognize_switch, proxmox
from monitoring.services.collector_service import Access, Collector, Configuration
from monitoring.services.snmp_collector import collect


def template(code):
    return next(t for t in templates() if t.code == code)


@pytest.mark.parametrize(
    "description,model",
    [
        ("HP 1920-24G", "1920"),
        ("HP J9776A 2530-24G", "2530"),
        ("HP A5120-48G EI", "5120"),
        ("HPE 5130 48G", "5130"),
        ("HPE OfficeConnect 1820-24G", "1820"),
        ("Aruba 6000 48G", "6000"),
        ("Aruba Instant On 1930 24G", "1930"),
        ("Instant On 1960", "1960"),
        ("D-Link DGS-3120-24PC", "3120"),
        ("HPE 193", None),
        ("HP 2530 / 1920", None),
        ("Unknown 6000", None),
        ("HP 19200", None),
    ],
)
def test_families(description, model):
    assert recognize_switch(description, "") == model


def test_products():
    oid = "1.3.6.1.4.1.47196.4.1.1.1.270"
    assert recognize_switch("", oid) == "6000"
    assert recognize_switch("HP 1920", oid) is None
    assert recognize_switch("HP 1920", "1.3.6.1.4.1.9.4") is None
    assert recognize_switch("", ".1.3.6.1.4.1.171.10.117.1.2") == "3120"


def test_switch_extensions():
    base = template("switch_auto")
    extra = Metric(key="ports_extra", label="Extra", oid="1.3.6.1.2.1.2.2.1.7")
    child = Profile(
        code="cx",
        label="CX",
        parent_code=base.code,
        switch_family="6000",
        metrics=[extra],
    )
    cfg = Configuration(profiles=[base, child])
    compiled = cfg.resolved_profile(base.code)
    assert not extra._family
    assert len(cfg.resolved_profile(child.code).metrics) == len(base.metrics) + 1
    assert compiled.metrics[-1]._family == "6000"
    metrics = [m for m in compiled.metrics if m.key in IDENTITY or m.key == extra.key]
    for desc, expected in [
        ("HP 2530", False),
        ("Aruba 6000", True),
        ("unknown", False),
    ]:
        calls = []

        async def read(cursor, kind):
            oid = ".".join(map(str, cursor))
            calls.append(oid)
            return (
                "ok",
                cursor,
                {
                    IDENTITY["sys_descr"]: desc,
                    IDENTITY["sys_object_id"]: "1.3.6.1.4.1.11.3",
                }.get(oid, "value"),
            )

        rows = asyncio.run(collect(metrics, read))
        assert (extra.oid in calls) == expected
        assert bool(rows[-1].get("skipped")) != expected
        assert rows[0]["model"]
    with pytest.raises(ValueError):
        Configuration(profiles=[child])
    with pytest.raises(ValueError):
        Configuration(
            profiles=[base, child, child.model_copy(update={"code": "other"})]
        )


def test_parent_changes_and_cycles():
    root = template("linux")
    child = Profile(
        code="child",
        label="Child",
        parent_code=root.code,
        metrics=[Metric(key="name", label="Custom", oid="1.3.6.1.2.1.1.5.0")],
    )
    root.interval_s = 3600
    cfg = Configuration(profiles=[root, child])
    result = cfg.resolved_profile("child")
    assert result.interval_s == 3600 and result.metrics[0].label == "Custom"
    assert len(result.metrics) == len(root.metrics)
    root.parent_code = "child"
    with pytest.raises(ValueError):
        Configuration(profiles=[root, child])
    child.parent_code = "proxmox_api"
    with pytest.raises(ValueError):
        Configuration(profiles=[template("proxmox_api"), child])


@pytest.mark.parametrize(
    "status,expected",
    [
        (200, "ok"),
        (401, "auth_error"),
        (403, "auth_error"),
        (302, "unavailable"),
        (500, "unavailable"),
    ],
)
def test_proxmox_https(monkeypatch, status, expected):
    profile = template("proxmox_api")
    account = Access(
        code="api", version="proxmox", username="test@pve!read", auth="fixture-token"
    )
    with pytest.raises(ValueError):
        account.require_protocol(template("linux"))
    with pytest.raises(ValueError):
        Access(code="snmp", version="v2c", community="fixture").require_protocol(
            profile
        )
    profile.metrics = profile.metrics[:4]
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            status,
            headers={"Location": "https://example.invalid"},
            json={
                "data": [
                    dict(
                        type="node",
                        node="pve1",
                        status="online",
                        cpu=0.25,
                        mem=4,
                        maxmem=8,
                        disk=1,
                        maxdisk=4,
                        uptime=42,
                    ),
                    dict(type="node", node="pve2", status="offline"),
                ]
            },
        )

    client = httpx.AsyncClient

    def factory(**kwargs):
        assert (
            kwargs["verify"].check_hostname
            and not kwargs["trust_env"]
            and not kwargs["follow_redirects"]
        )
        return client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    engine = object.__new__(Collector)
    engine.drivers = {"proxmox": proxmox, "snmp": AsyncMock()}
    settings = dict(account.model_dump(), timeout_s=2)
    result = asyncio.run(
        engine._read_metrics("192.0.2.2", settings, profile.metrics, profile.protocol)
    )
    assert len(requests) == 1 and requests[0].method == "GET"
    assert (
        str(requests[0].url)
        == "https://192.0.2.2:8006/api2/json/cluster/resources?type=node"
    )
    assert (
        requests[0].headers["Authorization"]
        == "PVEAPIToken=test@pve!read=fixture-token"
    )
    assert result[0]["quality"] == expected and "fixture-token" not in repr(result)
    if status == 200:
        assert [r["value"] for r in result[:4]] == [25, 50, 25, 42]
        assert all(r["quality"] == "unavailable" for r in result[4:])
    with pytest.raises(ValueError):
        asyncio.run(
            engine._read_metrics("192.0.2.2", settings, profile.metrics, "snmp")
        )
    engine.driver.assert_not_awaited()


def test_proxmox_defaults():
    profile = template("proxmox_api")
    assert (
        profile.label,
        profile.manufacturer,
        profile.device_type,
        profile.description,
    ) == (
        "Proxmox VE",
        "Proxmox",
        "Hyperviseur",
        "Supervision des hyperviseurs Proxmox VE",
    )


@pytest.mark.parametrize(
    "code,quality",
    [
        (20, "tls_untrusted"),
        (64, "tls_identity"),
        (10, "tls_expired"),
        (23, "tls_invalid"),
    ],
)
def test_certificate_failure(monkeypatch, code, quality):
    import ssl

    async def fail(*args, **kwargs):
        error = ssl.SSLCertVerificationError()
        error.verify_code = code
        try:
            raise error
        except ssl.SSLCertVerificationError:
            raise httpx.ConnectError("private diagnostic") from None

    monkeypatch.setattr(httpx.AsyncClient, "send", fail)
    rows = asyncio.run(
        proxmox(
            "192.0.2.1",
            dict(username="test@pve!read", auth="fixture-token", timeout_s=2),
            template("proxmox_api").metrics[:1],
        )
    )
    assert rows == [dict(metric="cpu", quality=quality)]


def test_agent_actions_only_for_supported_assignments():
    from types import SimpleNamespace
    from monitoring.services.collector_service import OsRule

    profiles = templates()
    cfg = Configuration(
        profiles=profiles,
        credentials={"v3": "a", "v2c": "b"},
        technical_accounts={"v3": "1", "v2c": "2"},
    )
    engine = SimpleNamespace(
        _stored_access=lambda cfg, code: SimpleNamespace(version=code)
    )

    def rule(profile, os_name, credential="v3", **kwargs):
        return OsRule(
            module="server",
            os_name=os_name,
            profile_id=profile,
            credential_id=credential,
            **kwargs,
        )

    cfg.os_rules = [
        rule("linux", "Linux"),
        rule("proxmox_ve", "ProxmoxVE"),
        rule("proxmox_api", "ProxmoxVE"),
        rule("synology_dsm", "Synology DSM"),
        rule("linux", "Ubuntu", "v2c"),
        rule("linux", "Windows"),
        rule("linux", "Debian", port=1161),
        rule("linux", "Debian", enabled=False),
        rule("switch_auto", "Linux"),
        rule("linux", "", scope="device", record_id="x"),
        rule("linux", "", scope="type"),
    ]
    devices = [
        dict(module="server", id="x", type="Debian"),
        dict(module="server", id="y", type="Windows"),
    ]
    linux = dict(system="linux", credential_id="v3")
    assert Collector.agent_targets(engine, cfg, devices) == {
        "rule0": linux,
        "rule1": dict(system="proxmox", credential_id="v3"),
        "rule9": linux,
    }


def test_script_rechecks_assignment_instead_of_trusting_form():
    from monitoring.services.collector_service import Conflict, OsRule

    rule = OsRule(
        module="server", os_name="Linux", profile_id="linux", credential_id="account"
    )
    cfg = Configuration(
        profiles=[template("linux")],
        os_rules=[rule],
        credentials={"account": "ref"},
        technical_accounts={"account": "record"},
    )
    engine = object.__new__(Collector)
    engine.snapshot = lambda: (cfg, 1)
    engine.assignment_catalog = lambda actor: {"devices": []}
    engine.technical_record = lambda record: None
    engine._stored_access = lambda config, code: Access(
        code=code, username="assigned", auth="test-auth", privacy="test-privacy"
    )
    data = dict(
        assignment="rule0",
        revision=1,
        system="proxmox",
        credential_id="foreign",
        source_ip="192.0.2.3",
    )
    result = engine.agent_script(data, "sa")
    assert (
        "rouser assigned priv" in result["script"]
        and "if [[ linux =" in result["script"]
    )
    assert result["script"].count("view itops included .") == 7
    rule.enabled = False
    with pytest.raises(Conflict):
        engine.agent_script(data, "sa")


def test_pve_token_isolation():
    cfg = Configuration(
        credentials={"a": "ref1", "b": "ref2"},
        technical_accounts={"a": "one", "b": "two"},
        proxmox_targets={"a": "host1", "b": "host2"},
    )
    assert cfg.token_for("server", "host1") == "a"
    assert cfg.token_for("server", "host2") == "b"
    assert cfg.token_for("server", "host3") is None
    assert cfg.token_for("switch", "host1") is None
    with pytest.raises(ValueError):
        Configuration.model_validate(
            dict(cfg.model_dump(), proxmox_targets={"a": "host1", "b": "host1"})
        )


def test_invalid_guest_cpu_is_unavailable():
    from monitoring.services.collector_protocols import pve_rows

    rows = pve_rows(
        "VM et LXC", "qemu/101", {"cpu": 1.5}, template("proxmox_api").metrics
    )
    cpu = next(row for row in rows if row["metric"] == "guest_cpu")
    assert cpu["quality"] == "unavailable"
    assert cpu["value"] is None


def test_pve_resources_and_partial_permissions(monkeypatch):
    def handler(request):
        assert request.method == "GET"
        if request.url.path.endswith("/resources"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        dict(type="node", node="pve", status="online"),
                        dict(type="qemu", id="qemu/101", name="demo", cpu=0.25),
                    ]
                },
            )
        if request.url.path.endswith("/netstat"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"dev": "eth0", "vmid": 100, "in": "1048576", "out": "bad"}
                    ]
                },
            )
        if request.url.path.endswith("/tasks"):
            return httpx.Response(
                200, json={"data": [dict(starttime=123, status="private details")]}
            )
        return httpx.Response(403)

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
    )
    metrics = template("proxmox_api").metrics
    rows = asyncio.run(
        proxmox(
            "192.0.2.3",
            dict(username="test@pve!api", auth="test-token", timeout_s=2),
            metrics,
        )
    )
    result = {r["metric"]: r for r in rows}
    assert result["guest_cpu"]["value"] == 25
    assert "100" in result["rx"]["instance"]
    assert result["rx"]["value"] == 1
    assert result["tx"]["quality"] == "unavailable"
    assert result["drive_health"]["quality"] == "unavailable"
    assert result["pool_used"]["skipped"]
    assert result["backup_status"]["value"] == "À vérifier"
    assert "private details" not in repr(rows)


def test_pve_slow_optional_endpoint(monkeypatch):
    async def handler(request):
        if request.url.path.endswith("/resources"):
            return httpx.Response(
                200,
                json={
                    "data": [dict(type="node", node="pve", status="online", cpu=0.25)]
                },
            )
        await asyncio.Event().wait()

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
    )
    metrics = [
        m for m in template("proxmox_api").metrics if m.key in {"cpu", "drive_health"}
    ]
    rows = asyncio.run(
        proxmox(
            "192.0.2.3",
            dict(username="test@pve!api", auth="test-token", timeout_s=0.2),
            metrics,
        )
    )
    assert [(r["metric"], r["quality"]) for r in rows] == [
        ("cpu", "ok"),
        ("drive_health", "unavailable"),
    ]
