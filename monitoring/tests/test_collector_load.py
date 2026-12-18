"""Accelerated scheduler exercise, without sockets, production DB or wall-clock sleeps."""

import asyncio
import os
from statistics import quantiles
from time import perf_counter
from types import SimpleNamespace
import pytest

from monitoring.services import collector_service as svc


@pytest.mark.skipif(not os.getenv("ITOPS_TEST_COLLECTOR_LOAD"), reason="Opt-in load scenario")
def test_500_targets(monkeypatch):
    virtual = SimpleNamespace(now=1000000)
    monkeypatch.setattr(svc, "time", SimpleNamespace(time=lambda: virtual.now))
    profile = svc.Profile.model_validate(
        dict(
            code="test",
            label="Test",
            metrics=[
                dict(key=f"m{i}", label=f"M{i}", oid=f"1.3.6.1.{i}.0", interval_s=60, type="integer")
                for i in range(20)
            ],
        )
    )
    devices = {str(i): dict(id=str(i), ip=f"192.0.{i // 250 + 2}.{i % 250 + 1}") for i in range(500)}
    access = svc.Access(code="c", version="v2c", community="fixture", networks=["192.0.2.0/23"])
    config = svc.Configuration.model_validate(
        dict(
            profiles=[profile],
            paused=False,
            credentials={"c": "ref"},
            bindings=[
                dict(
                    owner="sa",
                    code=i,
                    source="device",
                    module="switch",
                    record_id=i,
                    approved_ip=row["ip"],
                    profile_id="test",
                    credential_id="c",
                    enabled=True,
                )
                for i, row in devices.items()
            ],
        )
    )
    latest = {}
    seen = set()

    async def driver(ip, credentials, metrics):
        assert len(metrics) == 20
        failed = int(ip.split(".")[-1]) % 10 == 0 and virtual.now < 1000000 + 30 * 60
        return [
            dict(metric=m.key, quality="timeout" if failed else "ok", value=None if failed else 42)
            for m in metrics
        ]

    def publish(key, rev, now, rows, history):
        identity = key, now
        assert identity not in seen
        seen.add(identity)
        latest[key] = [dict(values=rows, observed_at=now)]
        return True

    engine = svc.Collector(
        None,
        SimpleNamespace(get=lambda _: access.model_dump_json()),
        driver,
        device_reader=lambda module, i: devices[i],
    )
    engine.snapshot = lambda: (config, 1)
    engine.store = SimpleNamespace(
        samples=lambda key: latest.get(key, []),
        publish=publish,
        lease=lambda scope: 1,
        release=lambda *args: None,
    )
    durations = []

    async def scenario():
        for cycle in range(31):
            started = perf_counter()
            for offset in range(0, 500, 32):
                await asyncio.gather(
                    *(
                        engine.refresh(str(i), scheduled=cycle < 30)
                        for i in range(offset, min(offset + 32, 500))
                    )
                )
            durations.append(perf_counter() - started)
            assert len(latest) == 500
            if cycle == 29:
                assert sum(rows[0]["values"][0]["quality"] == "timeout" for rows in latest.values()) == 50
            virtual.now += 60
        assert all(rows[0]["values"][0]["quality"] == "ok" for rows in latest.values())
        print(
            "cycles", len(durations), "publications", len(seen), "p95 seconds", quantiles(durations, n=20)[18]
        )

    asyncio.run(scenario())
