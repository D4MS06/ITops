import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from monitoring.api.collectors import register_collectors
from monitoring.services.collector_service import (
    Access,
    Collector,
    Configuration,
    Conflict,
)
from monitoring.services.snmp_collector import (
    Metric,
    Profile,
    collect,
    destination,
    poll,
)
from monitoring.services.collector_profiles import templates
from monitoring.services.collector_service import Condition, inventory_patch
from monitoring.services.automation_engine import threshold_transition


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "192.0.2.255",
        "localhost",
        "169.254.1.1",
        "224.1.2.3",
        "::ffff:127.0.0.1",
        "192.0.3.1",
    ],
)
def test_scope(address):
    with pytest.raises(ValueError):
        destination(address, ["192.0.2.0/24"])


def test_types():
    metric = Metric(key="pages", label="Pages", oid="1.3.6.1", type="counter64")
    assert metric.convert(str(2**64 - 1)) == str(2**64 - 1)
    with pytest.raises(ValueError):
        metric.convert(-1)
    with pytest.raises(ValueError):
        Profile(code="a", label="A", metrics=[metric, metric])
    with pytest.raises(ValueError):
        Access(code="x", networks=["0.0.0.0/0"], version="v2c", community="fixture")


def test_table():
    metric = Metric(
        key="ink", label="Ink", oid="1.3.6.1", kind="table", type="integer", unit="%"
    )
    read = AsyncMock(
        side_effect=[("ok", (1, 3, 6, 1, 7), "42"), ("ok", (1, 3, 6, 1, 7), "51")]
    )
    result = asyncio.run(collect([metric], read))
    assert result[0]["instance"] == "7" and result[0]["value"] == 42
    assert result[1]["quality"] == "invalid"


def test_v3_no_network(monkeypatch):
    import pysnmp.hlapi.v3arch.asyncio as h
    from pysnmp.proto.rfc1902 import Integer

    command = AsyncMock(return_value=(None, 0, 0, [((1, 3, 6, 1), Integer(42))]))
    monkeypatch.setattr(h, "get_cmd", command)
    access = dict(
        username="fixture", auth="fixture123", privacy="fixture456", version="v3"
    )
    result = asyncio.run(
        poll(
            "192.0.2.1",
            access,
            [Metric(key="a", label="A", oid="1.3.6.1", type="integer")],
        )
    )
    assert result[0]["value"] == 42


def test_binding_and_concurrency():
    access = Access(
        code="c", networks=["192.0.2.0/24"], version="v2c", community="fixture"
    )
    cfg = Configuration.model_validate(
        dict(
            paused=False,
            credentials={"c": "ref"},
            profiles=[
                dict(
                    code="p",
                    label="P",
                    metrics=[dict(key="a", label="A", oid="1.3.6.1")],
                )
            ],
            bindings=[
                dict(
                    owner="sa",
                    code=source,
                    source=source,
                    module="t",
                    record_id="id",
                    credential_id="c",
                    profile_id="p",
                    enabled=True,
                    approved_ip="192.0.2.1",
                )
                for source in ("device", "custom")
            ],
        )
    )
    logs = SimpleNamespace(
        read_devices_map=lambda: {"t": [{"id": "id", "ip": "192.0.2.1"}]},
        is_system_custom_service_code=lambda code: False,
        get_custom_service=lambda **kw: {"tile_config": {"snmp_enabled": True}},
        list_custom_service_records=lambda **kw: [{"values": {"ip": "192.0.2.1"}}],
    )

    async def driver(*args):
        await asyncio.sleep(0.05)
        return [dict(metric="a", quality="ok", value="Test")]

    engine = Collector(
        logs,
        SimpleNamespace(get=lambda ref: access.model_dump_json()),
        AsyncMock(side_effect=driver),
    )
    engine.snapshot = lambda: (cfg, 3)
    engine.store = SimpleNamespace(
        samples=lambda key: [],
        publish=lambda *args: True,
        lease=lambda scope: 1,
        release=lambda *args: None,
    )

    async def run():
        results = await asyncio.gather(
            engine.refresh("device"), engine.refresh("custom"), engine.refresh("device")
        )
        assert not engine.jobs and not engine.inflight
        return results

    results = asyncio.run(run())
    assert engine.driver.await_count == 1
    assert all(r[0]["value"] == "Test" for r in results)
    # A scheduled read and multiple visits share fresh data without publishing a preview.
    import time

    fresh = dict(metric="a", quality="ok", attempt=time.time(), value="recent")
    engine.store.samples = lambda key: [dict(sequence=1, values=[fresh])]
    assert not engine.record("device", "t", "id", "sa")["device"]["refresh_due"]
    assert (
        asyncio.run(engine.refresh("device", preview=True, scheduled=True, actor="sa"))
        == []
    )
    assert engine.driver.await_count == 1
    fresh["attempt"] -= 301
    assert engine.record("device", "t", "id", "sa")["device"]["refresh_due"]
    engine.store.publish = lambda *args: pytest.fail("Preview must not publish")

    async def visit():
        return await engine.refresh("device", preview=True, scheduled=True, actor="sa")

    assert asyncio.run(visit())[0]["value"] == "Test"
    assert asyncio.run(visit())[0]["value"] == "Test"
    assert engine.driver.await_count == 2
    asyncio.run(engine.refresh("device", preview=True, actor="sa"))
    assert engine.driver.await_count == 3
    fresh["quality"] = "auth_error"
    assert not engine.record("device", "t", "id", "sa")["device"]["refresh_due"]
    assert asyncio.run(visit()) == []
    assert engine.driver.await_count == 3
    fresh["quality"] = "ok"
    cfg.defaults.smart_refresh = False
    assert not engine.record("device", "t", "id", "sa")["device"]["refresh_due"]
    assert asyncio.run(visit()) == []
    cfg.bindings[0].approved_ip = "192.0.2.2"
    with pytest.raises(Conflict):
        engine.resolve("device")


def test_rejected_before_body():
    app = FastAPI()

    def deny():
        raise HTTPException(403)

    register_collectors(app, deny)
    client = TestClient(app)
    assert client.get("/collectors/status").status_code == 403
    assert client.post("/collectors/refresh", json={}).status_code == 403


def test_secret_redaction():
    app = FastAPI()
    app.state.collector = SimpleNamespace(
        is_admin=lambda actor: True, change=lambda *args: Access.model_validate(args[1])
    )
    register_collectors(app, lambda: SimpleNamespace(subject="sa"))
    result = TestClient(app).post(
        "/collectors/credentials",
        json={"revision": 0, "value": {"privacy": "sentinel"}},
    )
    assert result.status_code == 422 and "sentinel" not in result.text


def test_profiles_and_ratio():
    profiles = {p.code: p for p in templates()}
    printer = profiles['generic_printer']
    for template in profiles.values():
        assert Profile.model_validate_json(template.model_dump_json()) == template

    async def read(cursor, kind):
        if len(cursor) > 11:
            return "unsupported", (), None
        return "ok", cursor + (7,), 60 if cursor[-1] == 8 else 30

    rows = asyncio.run(collect(printer.metrics[-2:], read))
    assert rows[-1]["value"] == 50 and rows[-1]["instance"] == "7"


def test_host_templates():
    hosts = [p for p in templates() if p.code in {"linux", "proxmox_ve"}]
    assert len(hosts) == 2

    async def read(cursor, kind):
        if len(cursor) > 11:
            return "unsupported", (), None
        return "ok", cursor + (4,), 200 if cursor[-1] == 5 else 50

    for host in hosts:
        metrics = {m.key: m for m in host.metrics}
        assert host.history and {"cpu", "memory", "cores", "link"} <= metrics.keys()
        rows = asyncio.run(collect([metrics["blocks"], metrics["occupation"]], read))
        assert rows[-1]["instance"] == "4" and rows[-1]["value"] == 25
        assert all(".6574." not in m.oid for m in host.metrics)
    assert hosts[0].metrics[0] is not hosts[1].metrics[0]


def test_operator_cannot_mutate_secrets():
    app = FastAPI()
    app.state.collector = SimpleNamespace(is_admin=lambda actor: False)
    register_collectors(app, lambda: None, lambda: SimpleNamespace(subject="operator"))
    client = TestClient(app)
    for operation in ("credentials", "bindings", "profiles", "paused"):
        assert client.post("/collectors/" + operation, json={}).status_code == 403


def test_socket_session_expired():
    app = FastAPI()
    app.state.services = SimpleNamespace(
        auth=SimpleNamespace(get_session=lambda token: None)
    )
    app.state.collector = object()
    register_collectors(app, lambda: None)
    with TestClient(app).websocket_connect("/collectors/ws") as socket:
        socket.send_json(
            dict(token="expired", source="device", module="switch", record_id="x")
        )
        assert socket.receive()["code"] == 1008


def test_mapping_preserves_zero_and_failed_samples():
    rows = [
        dict(mode="fill", field="a", value=45, quality="ok", attempt=1),
        dict(mode="sync", field="b", value=0, quality="timeout", attempt=1),
        dict(mode="sync", field="c", value=0, quality="ok", attempt=1),
    ]
    assert inventory_patch(rows, {"a": 0}, 1) == {"c": "0"}
    assert inventory_patch(rows, {"a": "  "}, 1) == {"a": "45", "c": "0"}
    assert inventory_patch(rows, {}, 2) == {}
    condition = Condition(field="brand", op="in", value=["Canon", "Ricoh"])
    assert condition.matches({"brand": "  CANON "})
    assert not condition.matches({})


def test_threshold_hysteresis():
    state = {}
    events = []
    for level in (25, 14, 12, 12, 18, 20):
        state = threshold_transition(state, level, below=15, recovery=20)
        if state["transition"]:
            events.append(state["transition"])
    assert events == ["alert", "recovery"]


def test_synology_defaults_and_overrides():
    cfg = Configuration.load(
        {
            "credentials": {"vault": "ref"},
            "defaults": {"credential_id": "vault", "interval_s": 300, "history": True},
        }
    )
    profile = cfg.profiles[0]
    assert profile.code == "synology_dsm" and len(profile.metrics) == 21
    import time

    from monitoring.services.collector_service import Binding

    b = Binding(
        code="nas",
        module="nas",
        source="device",
        record_id="a",
        profile_id=profile.code,
        approved_ip="192.0.2.1",
    )
    cfg.bindings.append(b)
    bound, resolved = cfg.effective(b)
    readings = [
        dict(metric=m.key, quality="ok", attempt=time.time() - 301)
        for m in resolved.metrics
    ]
    due = Collector.consultation_due(resolved, readings, cfg.defaults)
    assert {"cpu", "temperature", "power", "memory"} <= due
    assert due.isdisjoint({"model", "serial", "raid_free", "state"})
    assert bound.credential_id == "vault" and bound.port == 161 and bound.history
    assert (
        resolved.metrics[0].interval_s == 300
        and resolved.metrics[4].interval_s == 86400
    )
    profile.interval_s = 600
    profile.retries = 2
    assert cfg.effective(b)[1].metrics[0].interval_s == 600
    b.interval_s = 60
    b.retries = 0
    b.history = False
    profile.metrics[1].enabled = False
    bound, resolved = cfg.effective(b)
    assert bound.retries == 0 and not bound.history and len(resolved.metrics) == 20
    assert (
        resolved.metrics[0].interval_s == 60 and profile.metrics[0].interval_s is None
    )
    with pytest.raises(ValueError):
        Configuration.model_validate(dict(cfg.model_dump(), credentials={}))
    assert not Configuration.load({"synology_initialized": True}).profiles


def test_os_binding_requires_matching_device_and_address():
    cfg = Configuration.load(dict(paused=False, credentials={"c": "ref"}))
    data = cfg.model_dump()
    data["os_rules"] = [
        dict(
            module="server",
            os_name="Synology DSM",
            profile_id="synology_dsm",
            credential_id="c",
            interval_s=600,
        )
    ]
    data["bindings"] = [
        dict(
            code="nas",
            owner="sa",
            module="server",
            source="device",
            record_id="n",
            os_name="Synology DSM",
            profile_id="synology_dsm",
            enabled=True,
            approved_ip="192.0.2.1",
        )
    ]
    cfg = Configuration.model_validate(data)
    device = dict(id="n", type="DSM", ip="192.0.2.1")
    access = Access(code="c", version="v2c", community="fixture")
    engine = Collector(
        SimpleNamespace(),
        SimpleNamespace(get=lambda ref: access.model_dump_json()),
        device_reader=lambda *args: device,
    )
    engine.snapshot = lambda: (cfg, 1)
    assert engine.resolve("nas")[1].metrics[0].interval_s == 600
    cfg.bindings[0].interval_s = 120
    assert engine.resolve("nas")[1].metrics[0].interval_s == 120
    for os, ip in [("Windows", "192.0.2.1"), ("DSM", "192.0.2.2")]:
        device.update(type=os, ip=ip)
        with pytest.raises(Conflict):
            engine.resolve("nas")


def test_profile_access_moves_to_os_and_individual_bindings():
    data = Configuration.load({}).model_dump()
    data["credentials"] = {"old": "vault-ref", "own": "other-ref"}
    data["profiles"][0]["credential_id"] = "old"
    data["os_rules"] = [dict(module="server", os_name="DSM", profile_id="synology_dsm")]
    data["bindings"] = [
        dict(
            code=f"nas{i}",
            module="server",
            source="device",
            record_id=str(i),
            approved_ip=f"192.0.2.{i}",
            profile_id="synology_dsm",
            **extra,
        )
        for i, extra in enumerate([{"os_name": "DSM"}, {}, {"credential_id": "own"}], 1)
    ]
    cfg = Configuration.load(data)
    assert cfg.profiles[0].credential_id is None
    assert cfg.os_rules[0].credential_id == "old"
    assert cfg.bindings[0].credential_id is None
    assert [cfg.effective(b)[0].credential_id for b in cfg.bindings] == [
        "old",
        "old",
        "own",
    ]
    assert Configuration.load(cfg.model_dump()) == cfg


def test_optional_network_filter_only_narrows_approval():
    access = Access(code="c", version="v2c", community="fixture")
    assert access.approved_destination("192.0.2.1") == "192.0.2.1"
    assert access.approved_destination("2001:db8::1") == "2001:db8::1"
    with pytest.raises(ValueError):
        access.approved_destination("127.0.0.1")
    access.networks = ["192.0.2.0/24"]
    with pytest.raises(ValueError):
        access.approved_destination("198.51.100.1")


def test_device_exception_and_approved_os():
    from monitoring.services.collector_service import DeviceMode, OsRule

    cfg = Configuration.load(dict(paused=False, credentials={"cred": "vault"}))
    cfg.os_rules.append(
        OsRule(
            module="server",
            os_name="DSM",
            profile_id="synology_dsm",
            credential_id="cred",
        )
    )
    device = dict(id="x", type="DSM", ip="192.0.2.1")
    access = Access(code="cred", version="v2c", community="fixture")
    engine = Collector(
        SimpleNamespace(),
        SimpleNamespace(get=lambda _: access.model_dump_json()),
        device_reader=lambda *args: device,
    )
    engine.snapshot = lambda: (cfg, 1)
    mode = DeviceMode(
        module="server",
        record_id="x",
        disabled=False,
        os_name="DSM",
        approved_ip=device["ip"],
    )
    engine._device_mode(cfg, mode, "sa")
    (binding,) = cfg.bindings
    with pytest.raises(ValueError, match="Profil"):
        cfg.effective(
            binding.model_copy(update={"os_name": "", "profile_id": "missing"})
        )
    previous = engine.resolve(binding.code)
    assert previous[1].code == "synology_dsm"
    cfg.os_rules[0].enabled = False
    assert cfg.excluded(binding)
    with pytest.raises(Conflict):
        engine.resolve(binding.code, True)
    cfg.os_rules[0].enabled = True
    engine._device_mode(cfg, mode, "sa")
    assert engine.resolve(binding.code)[-2] == previous[-2]
    engine._device_mode(cfg, mode.model_copy(update={"disabled": True}), "sa")
    with pytest.raises(Conflict):
        engine.resolve(binding.code, True)
    assert engine.record("device", "server", "x", "sa") == {}
    engine._device_mode(cfg, mode, "sa")
    assert not cfg.excluded(binding)
    device["ip"] = "192.0.2.2"
    with pytest.raises(Conflict):
        engine._device_mode(cfg, mode, "sa")


def test_dsm_percentages_and_incomplete_memory():
    from monitoring.services.collector_profiles import synology
    from monitoring.services.snmp_collector import normalize

    metrics = {m.key: m for m in synology().metrics}
    assert metrics["cpu"].convert(97) == 3
    assert "raid_summary" not in metrics
    assert metrics["raid_status"].oid == "1.3.6.1.4.1.6574.3.1.1.3"
    rows = [
        dict(metric=k, instance="", value=metrics[k].convert(v), quality="ok")
        for k, v in dict(
            memory=120, ram_total=1000, ram_buffers=80, ram_cached=300
        ).items()
    ]
    assert normalize(metrics.values(), [r.copy() for r in rows])[0]["value"] == 50
    assert normalize(metrics.values(), rows[:-1])[0]["quality"] == "invalid"


def test_account_inventory_separates_v3_secrets_and_os():
    cfg = Configuration.load(
        dict(
            profiles=Configuration.load({}).profiles,
            credentials={"v": "test-ref"},
            os_rules=[
                dict(
                    module="server",
                    os_name="Synology DSM",
                    credential_id="v",
                    profile_id="synology_dsm",
                )
            ],
        )
    )
    access = Access(
        code="v",
        version="v3",
        username="fixture",
        auth_protocol="sha1",
        auth="fixture-auth",
        privacy="fixture-privacy",
    )
    engine = Collector.__new__(Collector)
    engine.snapshot = lambda: (cfg, 0)
    engine.secrets = SimpleNamespace(get_password=lambda ref: access.model_dump_json())
    rows = engine.account_inventory()
    assert rows[0]["systems"] == "Synology DSM" and rows[0]["username"] == "fixture"
    assert access.auth not in str(rows) and access.privacy not in str(rows)
    assert engine.account_secret("v", "auth") == access.auth
    assert engine.account_secret("v", "privacy") == access.privacy
    for field in ("community", "networks", "username", "__dict__"):
        with pytest.raises(KeyError):
            engine.account_secret("v", field)


@pytest.mark.parametrize(
    "enabled,system,expected",
    [
        (True, False, True),
        (False, False, False),
        (True, True, False),
        ("true", False, False),
        (None, False, False),
    ],
)
def test_custom_module_must_opt_in_to_snmp(enabled, system, expected):
    engine = Collector.__new__(Collector)
    engine.logs = SimpleNamespace(
        is_system_custom_service_code=lambda code: system,
        get_custom_service=lambda **kw: {
            "tile_config": {"snmp_enabled": enabled} if enabled is not None else {}
        },
    )
    binding = SimpleNamespace(source="custom", module="copieur")
    assert engine.can_read("sa", binding) is expected
    assert engine.can_read("sa", SimpleNamespace(source="device", module="server"))


def test_calendar_and_backoff():
    from datetime import datetime
    from monitoring.services.collector_service import Defaults

    def at(hour, day=10):
        return datetime(2026, 1, day, hour).timestamp()

    night = Defaults(window_start="22:00", window_end="06:00")
    assert night.next_open(at(2)) == at(2)
    assert night.next_open(at(6)) == at(22)
    assert night.next_open(at(22)) == at(22)
    day = Defaults(window_start="08:00", window_end="18:00")
    assert day.next_open(at(19)) == at(8, 11)
    assert day.next_open(at(8)) == at(8)
    assert Defaults().next_open(at(0)) == at(0)
    for invalid in [
        dict(window_start="12:00"),
        dict(window_start="24:00", window_end="00:00"),
        dict(window_start="12:00", window_end="12:00"),
        dict(concurrency=33),
    ]:
        with pytest.raises(ValueError):
            Defaults(**invalid)
    profile = SimpleNamespace(metrics=[SimpleNamespace(key="cpu", interval_s=300)])
    sample = dict(metric="cpu", quality="timeout", attempt=100, failures=2)
    assert Collector.metric_deadlines(profile, [sample])[1] == {"cpu": 1300}
    assert (
        Collector.metric_deadlines(profile, [dict(sample, quality="auth_error")])[1]
        == {}
    )


def test_read_limit():
    engine = Collector(SimpleNamespace(), SimpleNamespace())
    cfg = Configuration()
    cfg.defaults.concurrency = 2
    engine._cached_snapshot = (cfg, 1)
    peak = 0

    async def read():
        nonlocal peak
        async with engine.read_slot():
            peak = max(peak, engine.active_reads)
            await asyncio.sleep(0)

    async def scenario():
        await asyncio.gather(*(read() for _ in range(10)))

    asyncio.run(scenario())
    assert peak == 2 and engine.active_reads == 0


def test_agent_script_permissions_and_public_parameters():
    app = FastAPI()
    cfg = SimpleNamespace(technical_accounts={"account": "record"})
    access = Access(code="account", username="itops_snmp", auth="auth-fixture", privacy="priv-fixture")
    engine = SimpleNamespace(
        is_admin=lambda actor: False,
        snapshot=lambda: (cfg, 3),
        technical_record=lambda ident: None,
        _stored_access=lambda config, code: access,
    )
    engine.agent_script = lambda data, actor: Collector.agent_script(engine, data, actor)
    app.state.collector = engine
    register_collectors(app, lambda: None, lambda: SimpleNamespace(subject="user"))
    client = TestClient(app)
    path = "/collectors/agent_script"
    data = dict(revision=3, credential_id="account", source_ip="192.0.2.7", system="linux")
    assert client.post(path, json=data).status_code == 403
    engine.is_admin = lambda actor: True
    assert client.post(path, json=dict(data, revision=2)).status_code == 409
    assert client.post(path, json=dict(data, credential_id="legacy")).status_code == 422
    script = client.post(path, json=data).json()["script"]
    assert "auth-fixture" not in script and "priv-fixture" not in script
    assert "rouser itops_snmp priv" in script and "SHA-256" in script
    assert "ip saddr != 192.0.2.7 drop" in script
    access.auth_protocol = "sha1"
    assert "-a SHA -x AES" in client.post(path, json=dict(data, system="proxmox")).json()["script"]
    for ip in ("0.0.0.0", "127.0.0.1", "192.0.2.1/24", "192.0.2.1;exit"):
        assert "error" in client.post(path, json=dict(data, source_ip=ip)).json()
    access.username = "test;exit"
    assert "error" in client.post(path, json=data).json()
    access = Access(code="account", version="v2c", community="fixture")
    assert "error" in client.post(path, json=data).json()
