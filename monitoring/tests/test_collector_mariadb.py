"""Opt-in integration test. Always starts an independent loopback server."""

import asyncio
import os
from pathlib import Path
import socket
import subprocess
import time
from unittest.mock import AsyncMock
from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient
from monitoring.api.app import _register_admin_routes

import pytest

from monitoring.config.secrets_vault import ApplicationSecretsVault
from monitoring.services.collector_service import Collector, Conflict
from monitoring.storage.mariadb_manager import MariaDBFileManager


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    folder = os.getenv("ITOPS_TEST_MARIADB_BIN")
    if not folder:
        pytest.skip(
            "Set ITOPS_TEST_MARIADB_BIN to a disposable server binary directory"
        )
    folder = Path(folder)
    data = tmp_path / "database"
    args = ["--datadir=" + str(data)]
    subprocess.run(
        [folder / "mariadb-install-db.exe", *args], check=True, capture_output=True
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [
            folder / "mariadbd.exe",
            "--no-defaults",
            *args,
            "--bind-address=127.0.0.1",
            "--port=" + str(port),
            "--skip-log-bin",
        ],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        for key, value in dict(
            DATABASE="collector_fixture",
            HOST="127.0.0.1",
            USER="root",
            PORT=str(port),
            PASSWORD="",
        ).items():
            monkeypatch.setenv("NMP_MARIADB_" + key, value)
        manager = MariaDBFileManager()
        for _ in range(100):
            assert process.poll() is None
            try:
                with manager._connect_server() as conn, conn.cursor() as cur:
                    cur.execute("SELECT @@datadir")
                    assert Path(cur.fetchone()[0]).resolve() == data.resolve()
                break
            except OSError:
                time.sleep(0.1)
            except Exception as exc:
                if exc.args[0] != 2003:
                    raise
                time.sleep(0.1)
        else:
            pytest.fail("MariaDB startup timeout")
        manager._ensure_database()
        MariaDBFileManager()._ensure_database()
        yield manager
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_lifecycle(isolated_db, tmp_path, monkeypatch):
    driver = AsyncMock(return_value=[dict(metric="name", quality="ok", value="Test")])
    engine = Collector(isolated_db, ApplicationSecretsVault(tmp_path / "vault"), driver)
    assert engine.snapshot()[1] == 0
    token = engine.store.lease("target")
    assert token and engine.store.lease("target") is None
    engine.store.release("target", token)
    assert engine.store.lease("target") > token
    isolated_db.upsert_device(
        dtype="switch", item=dict(id="x", name="Test", ip="192.0.2.1")
    )
    original = {"ip": "192.0.2.1", "custom_data": {}}
    assert isolated_db.patch_device_custom_data("switch", "x", original, {"label": "A"})
    assert not isolated_db.patch_device_custom_data(
        "switch", "x", original, {"label": "B"}
    )
    device = next(
        row for row in isolated_db.read_devices_map()["switch"] if row["id"] == "x"
    )
    assert device["custom_data"]["label"] == "A"
    p = dict(
        code="p", label="P", metrics=[dict(key="name", label="Name", oid="1.3.6.1")]
    )
    assert engine.change("profiles", p, 0) == 1
    with pytest.raises(Conflict):
        engine.change("profiles", p, 0)
    engine.change(
        "credentials",
        dict(code="c", version="v2c", community="sentinel", networks=["192.0.2.0/24"]),
        1,
    )
    assert "sentinel" not in str(engine.snapshot())
    engine.change(
        "bindings",
        dict(
            code="b",
            source="device",
            record_id="x",
            module="switch",
            approved_ip="192.0.2.1",
            profile_id="p",
            credential_id="c",
            enabled=True,
        ),
        2,
        actor="sa",
    )
    with pytest.raises(ValueError):
        engine.change("profiles", "p", 3, True)
    engine.change("paused", False, 3)
    asyncio.run(engine.refresh("b"))
    assert asyncio.run(engine.refresh("b", scheduled=True)) == []
    assert (
        engine.record("device", "switch", "x", "sa")["b"]["values"][0]["value"]
        == "Test"
    )
    assert engine.record("device", "switch", "x", "unprivileged") == {}
    driver.return_value = [dict(metric="name", quality="timeout")]
    asyncio.run(engine.refresh("b"))
    rows = engine.store.samples(engine.resolve("b")[-2], 100)
    assert len(rows) == 1
    assert rows[0]["values"][0]["value"] == "Test"
    assert rows[0]["values"][0]["quality"] == "timeout"
    report = engine.store.reports(["b"])
    assert report["summary"]["success"]["count"] == 1
    assert report["summary"]["error"]["count"] == 1
    asyncio.run(engine.refresh("b"))
    asyncio.run(engine.refresh("b"))
    asyncio.run(engine.refresh("b"))
    key = engine.resolve("b")[-2]
    assert [event["transition"] for event in engine.store.events(key)] == ["alert"]
    driver.return_value = [dict(metric="name", quality="ok", value="Test")]
    asyncio.run(engine.refresh("b"))
    assert [event["transition"] for event in engine.store.events(key)] == [
        "recovery",
        "alert",
    ]
    engine.store.retain(0)
    app = FastAPI()
    app.state.services = SimpleNamespace(logs=isolated_db)
    _register_admin_routes(
        app, lambda: app.state.services, lambda: SimpleNamespace(subject="sa")
    )
    engine.write = app.state.collector_write
    app.state.collector = engine
    client = TestClient(app)
    app.state.services.auth = SimpleNamespace(
        verify_user_password=lambda user, pw: user == "sa" and pw == "fixture"
    )
    accounts = client.get("/collectors/accounts")
    assert accounts.status_code == 200 and "sentinel" not in accounts.text
    assert accounts.json()[0]["version"] == "v2c"
    endpoint = "/collectors/accounts/c/community/reveal"
    assert client.post(endpoint, json={"session_password": "wrong"}).status_code == 403
    result = client.post(endpoint, json={"session_password": "fixture"})
    assert result.json() == {"device_password": "sentinel"}
    assert result.headers["cache-control"] == "no-store"
    assert (
        client.post(
            "/collectors/accounts/c/auth/reveal", json={"session_password": "fixture"}
        ).status_code
        == 404
    )
    response = client.get("/collectors/status")
    assert response.status_code == 200 and "sentinel" not in response.text
    assert {item["code"] for item in response.json()["templates"]} == {
        "generic_snmp",
        "synology_dsm",
        "generic_printer",
        "linux",
        "proxmox_ve",
        "proxmox_api",
        "switch_auto",
    }
    assert client.get("/collectors/targets").json() == [["device", "switch", "x"]]
    targets = [dict(source="device", module="switch", record_id="x")]
    assert (
        client.post("/collectors/batch", json={"targets": targets}).json()[0]["code"]
        == "b"
    )
    assert client.post("/collectors/preview", json={"code": "b"}).status_code == 200
    assert (
        client.post(
            "/collectors/credentials", json={"revision": 0, "value": {}}
        ).status_code
        == 409
    )
    assert (
        client.post("/collectors/import", json={"content": '{"a":1,"a":2}'}).status_code
        == 422
    )
    isolated_db.save_custom_service(
        code="printers",
        label="Printers",
        treeview_config='{"tile":{"snmp_enabled":true}}',
        is_active=True,
        credentials_enabled=False,
        child_enabled=False,
        child_label="",
        sort_order=1,
        fields=[dict(field_key=k, label=k, field_kind="text") for k in ("ip", "model")],
    )
    record = isolated_db.save_custom_service_record(
        service_code="printers", values={"ip": "192.0.2.1", "model": ""}, children=[]
    )
    engine.change(
        "bindings",
        dict(
            code="printer",
            source="custom",
            record_id=record["id"],
            module="printers",
            approved_ip="192.0.2.1",
            profile_id="p",
            credential_id="c",
            enabled=True,
            mappings={"name": "model"},
            modes={"name": "fill"},
        ),
        4,
        actor="sa",
    )
    driver.return_value = [dict(metric="name", quality="ok", value="Test")]

    def interrupt(*args):
        raise RuntimeError("interrupted")

    engine.write = interrupt
    with pytest.raises(RuntimeError, match="interrupted"):
        asyncio.run(engine.refresh("printer"))
    key = engine.resolve("printer")[-2]
    assert "write_pending" in engine.store.samples(key)[0]["values"][0]
    calls = driver.await_count
    engine.write = app.state.collector_write
    assert asyncio.run(engine.refresh("printer", scheduled=True)) == []
    assert driver.await_count == calls
    assert "write_pending" not in engine.store.samples(key)[0]["values"][0]
    driver.return_value = [dict(metric="name", quality="ok", value="Other")]
    asyncio.run(engine.refresh("printer"))
    (updated,) = isolated_db.list_custom_service_records(service_code="printers")
    assert updated["values"]["model"] == "Test"

    def edit_model(value):
        isolated_db.save_custom_service_record(
            service_code="printers",
            record_id=record["id"],
            values={"ip": "192.0.2.1", "model": value},
            children=[],
        )

    edit_model("")
    engine.write = interrupt
    with pytest.raises(RuntimeError, match="interrupted"):
        asyncio.run(engine.refresh("printer"))
    edit_model("manual")
    engine.write = app.state.collector_write
    asyncio.run(engine.refresh("printer", scheduled=True))
    assert engine.store.samples(key)[0]["values"][0]["write_status"] == "superseded"
    (updated,) = isolated_db.list_custom_service_records(service_code="printers")
    assert updated["values"]["model"] == "manual"
    binding = engine.snapshot()[0].bindings[-1].model_dump()
    binding["modes"]["name"] = "managed"
    engine.change("bindings", binding, 5, actor="sa")
    asyncio.run(engine.refresh("printer"))
    (updated,) = isolated_db.list_custom_service_records(service_code="printers")
    assert updated["values"]["model"] == "Other"
    with pytest.raises(ValueError, match="lecture seule"):
        isolated_db.save_custom_service_record(
            service_code="printers",
            record_id=record["id"],
            values={"ip": "192.0.2.1", "model": "manual"},
            children=[],
        )
    binding["modes"]["name"] = "review"
    engine.change("bindings", binding, 6, actor="sa")
    driver.return_value = [dict(metric="name", quality="ok", value="Approved")]
    asyncio.run(engine.refresh("printer"))
    (latest,) = engine.store.samples(engine.resolve("printer")[-2])
    engine.decide("printer", latest["sequence"], "name", True, "sa")
    (updated,) = isolated_db.list_custom_service_records(service_code="printers")
    assert updated["values"]["model"] == "Approved"
    with pytest.raises(Conflict):
        engine.decide("printer", latest["sequence"], "name", True, "sa")
    with pytest.raises(ValueError, match="SNMP"):
        with engine.store.transaction() as cur:
            engine.store.check_schema(cur, "custom", "printers", [dict(field_key="ip")])
    isolated_db.delete_custom_service_record(
        service_code="printers", record_id=record["id"]
    )
    _, rev = engine.snapshot()
    rev = engine.change("paused", True, rev, actor="sa")
    assert client.get("/collectors/targets").json() == []
    assert client.get("/collectors/visible-targets").json() == {
        "paused": True,
        "targets": [["device", "switch", "x"]],
    }
    engine.change("paused", False, rev, actor="sa")
    mode = dict(module="switch", record_id="x", disabled=True)
    _, rev = engine.snapshot()
    engine.change("device_mode", mode, rev, actor="sa")
    assert client.get("/collectors/visible-targets").json()["targets"] == []
    assert engine.snapshot()[0].disabled_devices == {"switch": ["x"]}
    with pytest.raises(Conflict):
        engine.resolve("b", True)
    engine.change("device_mode", dict(mode, disabled=False), rev + 1, actor="sa")
    assert engine.resolve("b", True)[0].code == "b"
    engine.change("device_mode", mode, rev + 2, actor="sa")
    isolated_db.delete_device(device_id="x")
    assert not engine.snapshot()[0].disabled_devices
    cfg, _ = engine.snapshot()
    assert not cfg.bindings and {p.code for p in cfg.profiles} == {"p", "synology_dsm"}

    _, rev = engine.snapshot()
    engine.change(
        "settings",
        dict(
            paused=True,
            defaults=dict(credential_id="c", port=1161, interval_s=600, retries=0),
        ),
        rev,
    )
    cfg, rev = engine.snapshot()
    assert (
        cfg.paused
        and cfg.defaults.port == 1161
        and cfg.defaults.interval_s == 600
        and cfg.defaults.retries == 0
    )
    with pytest.raises(ValueError):
        engine.change("settings", dict(paused=False, defaults=dict(port=0)), rev)
    assert engine.snapshot()[1] == rev

    ref = cfg.credentials["c"]
    engine.change("credentials", dict(code="c", label="NAS de test"), rev)
    renamed, _ = engine.snapshot()
    assert renamed.credential_labels["c"] == "NAS de test"
    assert renamed.credentials["c"] == ref and renamed.defaults.credential_id == "c"

    from monitoring.services.collector_service import Access

    data = dict(code="c", version="v2c", community="replacement")
    engine.change("credentials", data, engine.snapshot()[1])

    def saved_networks():
        return Access.model_validate_json(
            engine.secrets.get_password(engine.snapshot()[0].credentials["c"])
        ).networks

    assert saved_networks() == ["192.0.2.0/24"]
    engine.change("credentials", dict(data, networks=[]), engine.snapshot()[1])
    assert saved_networks() == []

    account = isolated_db.save_custom_service_record(
        service_code="technical_accounts",
        values={
            "account_name": "Synology",
            "ad_object_guid": "test-synology",
            "upn": "ad@example.test",
            "status_ad": "Actif",
        },
        children=[],
    )
    technical_id = account["id"]
    from monitoring.config.settings import _secrets_store

    test_store = _secrets_store(legacy=False, vault_directory=tmp_path / "standard")
    monkeypatch.setattr("monitoring.api.app._secrets_store", lambda: test_store)
    record_url = f"/admin/custom-services/technical_accounts/records/{technical_id}"

    def edit_account(**updates):
        row = client.get(record_url).json()
        return client.put(
            record_url,
            json={
                "version_token": row["version_token"],
                "values": {"account_name": "Synology", "status_ad": "Actif", **updates},
            },
        )

    assert edit_account(upn="modified@example.test").status_code == 409
    assert edit_account(ad_object_guid="changed").status_code == 409
    assert edit_account(ad_object_guid="").status_code == 409
    assert (
        edit_account(
            device_login="standard", device_password="fixture-standard"
        ).status_code
        == 200
    )
    assert (
        client.post(
            record_url + "/credentials/reveal", json={"session_password": "fixture"}
        ).json()["device_password"]
        == "fixture-standard"
    )
    url = f"/collectors/accounts/{technical_id}/identity"
    assert client.get(url).json()["version"] == "standard"
    rev = engine.snapshot()[1]
    with pytest.raises(PermissionError):
        engine.set_technical_identity(technical_id, {}, rev, "sa", link="c")
    assert (
        client.put(url, json={"revision": rev, "value": {"version": "v3"}}).status_code
        == 403
    )
    # Simulate the legacy association before separating the two identities.
    rev = engine.change(
        "credentials",
        dict(code="c", label="Synology"),
        rev,
        actor="sa",
        account=technical_id,
    )
    target = isolated_db.save_custom_service_record(
        service_code="technical_accounts",
        values={"account_name": "itops_snmp"},
        children=[],
    )
    before = engine.snapshot()[0]
    rev = engine.migrate_directory_access(technical_id, target["id"], rev)
    assert engine.snapshot()[0].credentials == before.credentials
    assert client.get(url).json()["version"] == "standard"
    assert (
        client.post(
            record_url + "/credentials/reveal", json={"session_password": "fixture"}
        ).json()["device_password"]
        == "fixture-standard"
    )
    url = f"/collectors/accounts/{target['id']}/identity"
    assert client.get(url).json()["version"] == "v2c"
    assert "replacement" not in client.get(url).text
    assert (
        client.put(
            url, json={"revision": rev, "value": {"version": "standard"}}
        ).status_code
        == 422
    )
    with pytest.raises(PermissionError):
        engine.change("credentials", dict(code="c", label="No"), rev, actor="sa")
    with pytest.raises(Conflict):
        engine.set_technical_identity(target["id"], {}, rev - 1, "sa")
    value = dict(
        version="v3",
        username="test",
        auth_protocol="sha1",
        auth="test-auth",
        privacy="test-privacy",
    )
    assert client.put(url, json={"revision": rev, "value": value}).status_code == 200
    assert client.get(url).json()["auth_protocol"] == "sha1"
    assert engine.account_secret("c", "auth") == "test-auth"
    value.pop("privacy")
    value["auth"] = "test-changed"
    assert (
        client.put(url, json={"revision": rev + 1, "value": value}).status_code == 200
    )
    assert engine.account_secret("c", "privacy") == "test-privacy"
    assert engine.account_secret("c", "auth") == "test-changed"
    assert (
        client.put(
            url,
            json={
                "revision": rev + 2,
                "value": dict(version="v2c", community="replacement"),
            },
        ).status_code
        == 200
    )
    assert edit_account(description="updated").status_code == 200
    (saved,) = isolated_db.list_custom_service_records(
        service_code="technical_accounts", record_id=technical_id
    )
    assert saved["values"]["ad_object_guid"] == "test-synology"
    assert saved["values"]["description"] == "updated"
    assert engine.account_secret("c", "community") == "replacement"

    assert saved["values"]["upn"] == "ad@example.test"
    records = "/admin/custom-services/technical_accounts/records"

    def create_account(name, **values):
        return client.post(records, json={"values": {"account_name": name, **values}})

    assert create_account("Forged", ad_object_guid="fake").status_code == 422
    assert create_account("Synology").status_code == 422
    created = create_account(
        "Local",
        description="Test",
        device_login="login",
        device_password="fixture-local",
    )
    assert created.status_code in (200, 201), created.text
    local_id = created.json()["id"]
    assert create_account("local").status_code == 422
    local_url = records + "/" + local_id
    local = client.get(local_url).json()
    assert not local["values"].get("ad_object_guid") and not local["values"].get(
        "status_ad"
    )
    assert (
        client.put(
            local_url,
            json={
                "values": {"account_name": "Local", "description": "Modified"},
                "version_token": local["version_token"],
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            local_url + "/credentials/reveal", json={"session_password": "fixture"}
        ).json()["device_password"]
        == "fixture-local"
    )
    identity = f"/collectors/accounts/{local_id}/identity"
    revision = client.get(identity).json()["revision"]
    isolated_db.save_device_type(code="server",label="Serveur")
    isolated_db.upsert_device(dtype="server",item=dict(id="pve",name="Node",ip="192.0.2.3",type="ProxmoxVE"))
    token = {
        "device_id":"pve",
        "version": "proxmox",
        "username": "itops@pve!read",
        "auth": "fixture-proxmox",
    }
    assert (
        client.put(identity, json={"revision": revision, "value": token}).status_code
        == 200
    )
    info = client.get(identity)
    assert info.json()["version"] == "proxmox" and "fixture-proxmox" not in info.text
    assert "fixture-proxmox" not in client.get("/collectors/status").text
    assert engine.account_secret(info.json()["code"], "auth") == "fixture-proxmox"
    assert info.json()["device_id"]=="pve"
    with pytest.raises(Conflict):
        engine.set_technical_identity(local_id,{"version":"standard"},info.json()["revision"],"sa")
    revision = info.json()["revision"]
    assert (
        client.put(
            identity,
            json={
                "revision": revision,
                "value": {"version": "v2c", "community": "fixture","detach":True},
            },
        ).status_code
        == 200
    )
    linked = client.get(identity).json()
    assert linked["version"] == "v2c"
    before = engine.snapshot()[0]
    assert (
        client.put(
            local_url,
            json={
                "values": {"account_name": "Renamed"},
                "version_token": client.get(local_url).json()["version_token"],
            },
        ).status_code
        == 200
    )
    after = engine.snapshot()[0]
    assert after.credential_labels[linked["code"]] == "Renamed"
    assert after.credentials == before.credentials
    isolated_db.trash_stale_synced_custom_service_records(
        service_code="technical_accounts",
        source_kind="active_directory",
        target_kind="technical_accounts",
        active_external_ids=set(),
        reason="test",
    )
    assert client.get(local_url).status_code == 200


def test_central_assignments(isolated_db, tmp_path):
    driver = AsyncMock(return_value=[dict(metric="uptime", quality="ok", value=10)])
    engine = Collector(isolated_db, ApplicationSecretsVault(tmp_path / "vault"), driver)
    isolated_db.save_device_type(code="lab", label="Lab")

    def add(key, ip):
        isolated_db.upsert_device(dtype="lab", item=dict(id=key, name=key, ip=ip))

    add("x", "192.0.2.1")
    assert engine.assignment_catalog("sa")["devices"][0]["id"] == "x"
    with pytest.raises(PermissionError):
        engine.assignment_catalog("nobody")
    engine.change(
        "profiles",
        dict(
            code="p", label="P", metrics=[dict(key="name", label="Name", oid="1.3.6.1")]
        ),
        0,
    )
    engine.change(
        "credentials",
        dict(code="c", version="v2c", community="fixture", networks=["192.0.2.0/24"]),
        1,
    )
    rule = dict(
        scope="type",
        module="lab",
        credential_id="c",
        profile_id="p",
        include_future=True,
    )
    test = dict(rule, record_id="x", ip="192.0.2.1")
    assert asyncio.run(engine.probe_assignment(test, "sa")) == {"quality": "ok"}
    with pytest.raises(Conflict):
        asyncio.run(engine.probe_assignment(dict(test, ip="192.0.2.2"), "sa"))
    engine.change("assignments", rule, 2, actor="sa")
    add("y", "192.0.2.2")
    cfg, _ = engine.runtime_snapshot(refresh=True)
    assert len(cfg.bindings) == 2
    b = cfg.bindings[0]
    assert b.origin == "type"
    assert engine.store.latest_runs([b.code]) == {}
    engine.resolve(b.code, preview=True)
    specific = dict(rule, scope="device", record_id="x", enabled=False)
    engine.change("assignments", specific, 3, actor="sa")
    cfg, _ = engine.runtime_snapshot(refresh=True)
    assert [b.origin for b in cfg.bindings] == ["device", "type"]
    with pytest.raises(Conflict):
        engine.resolve(cfg.bindings[0].code, preview=True)
    engine.change("assignments", specific, 4, True, actor="sa")
    engine.change("assignments", dict(rule, include_future=False), 5, actor="sa")
    add("z", "192.0.2.3")
    assert len(engine.runtime_snapshot(refresh=True)[0].bindings) == 2
    toggle = dict(scope="type", module="lab", record_id="", os_name="", enabled=False)
    engine.change("assignments", toggle, 6, actor="sa")
    engine.change("assignments", dict(toggle, enabled=True), 7, actor="sa")
    assert len(engine.runtime_snapshot(refresh=True)[0].bindings) == 2
    driver.side_effect = TimeoutError
    assert asyncio.run(engine.probe_assignment(test, "sa")) == {"quality": "timeout"}

    with engine.store.transaction() as cur:
        cur.execute(
            "DELETE FROM device_type_fields WHERE type_code='lab' AND field_key='type'"
        )
        cur.execute(
            "INSERT INTO device_type_fields(type_code,field_key,label,field_kind,required,options,default_value,show_in_table,sort_order) VALUES ('lab','type','OS','select',0,'Linux,Synology DSM','',1,1)"
        )
    isolated_db.upsert_device(
        dtype="lab", item=dict(id="x", name="NAS", ip="192.0.2.1", type="Synology DSM")
    )
    app = FastAPI()
    app.state.services = SimpleNamespace(logs=isolated_db)
    _register_admin_routes(
        app, lambda: app.state.services, lambda: SimpleNamespace(subject="sa")
    )
    app.state.collector = engine
    client = TestClient(app)
    os_rule = dict(rule, scope="os", os_name="Synology DSM", profile_id="synology_dsm")
    result = client.post(
        "/collectors/assignments", json=dict(revision=8, value=os_rule)
    )
    assert result.status_code == 200, result.text
    status = client.get("/collectors/status").json()
    assert all("members" not in r for r in status["os_rules"])
    bindings = status["bindings"]
    assert {b["record_id"]: b["origin"] for b in bindings} == {"x": "os", "y": "type"}
    code = next(b["code"] for b in bindings if b["record_id"] == "x")
    assert engine.resolve(code, preview=True)[1].code == "synology_dsm"
    engine.store.log(code, time.time(), "success", "sa")
    rows = client.get("/collectors/supervision").json()["items"]
    assert next(row for row in rows if row["name"] == "NAS")["outcome"] == "success"
    engine.change("assignments", specific, 9, actor="sa")
    assert engine.runtime_snapshot(refresh=True)[0].bindings[0].origin == "device"

    key = ("history_test", "x", "a" * 64)
    rows = [
        dict(metric="cpu", value=10, attempt=100, archive=True),
        dict(metric="model", value="NAS", attempt=100, archive=False),
    ]
    assert engine.store.publish(key, 10, 100, rows, True)
    assert engine.store.publish(key, 10, 200, rows, True)
    current, archived = engine.store.samples(key, 2)
    assert current["values"] == rows and archived["values"] == rows[:1]

    assert client.post("/collectors/cycle", json={"revision": 10}).status_code == 409
    assert client.get("/collectors/schedule").json()["schedule"]["targets"] == 1
    driver.side_effect = None
    driver.return_value = [dict(metric="name", quality="ok", value="Test")]
    engine.change("paused", False, 10, actor="sa")
    assert client.post("/collectors/cycle", json={"revision": 10}).status_code == 409
    response = client.post("/collectors/cycle", json={"revision": 11})
    assert response.json() == dict(ok=1, error=0, skipped=0)
    schedule = client.get("/collectors/schedule").json()["schedule"]
    assert schedule["last_cycle"] <= time.time() < schedule["next_collection"]
    rows = client.get("/collectors/supervision").json()["items"]
    assert (
        next(row for row in rows if not row["disabled"])["next_collection"]
        == schedule["next_collection"]
    )
    from unittest.mock import patch

    with patch.object(engine, "snapshot", wraps=engine.snapshot) as snapshot:
        assert asyncio.run(engine.collect_cycle())["skipped"] == 1
        snapshot.assert_called_once()
    assert client.post("/collectors/cycle", json={"revision": 11}).json()["ok"] == 1


def test_proxmox_trust(isolated_db, tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    import ssl
    import httpx
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from monitoring.services import collector_tls
    from monitoring.services.collector_profiles import templates

    vault = ApplicationSecretsVault(tmp_path / "vault")
    engine = Collector(isolated_db, vault)
    isolated_db.save_device_type(code="server", label="Lab")
    isolated_db.upsert_device(
        dtype="server", item=dict(id="pve", name="Node", ip="192.0.2.3",type="ProxmoxVE")
    )
    monkeypatch.setattr(Collector,"technical_record",lambda self,rid: {})
    profile = next(t for t in templates() if t.code == "proxmox_api")
    engine.change("profiles", profile.model_dump(), 0)
    engine.change(
        "credentials",
        dict(code="t", version="proxmox", username="test@pve!read", auth="test-token"),
        1, account="test", target="pve",
    )
    target = dict(
        module="server",
        record_id="pve",
        credential_id="t",
        ip="192.0.2.3",
        profile_id=profile.code,
    )

    def server_context():
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "pve.test")])
        now = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .sign(key, hashes.SHA256())
        )
        path = tmp_path / "tls.pem"
        path.write_bytes(
            cert.public_bytes(serialization.Encoding.PEM)
            + key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(path)
        return ctx

    calls = []

    async def api(reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            calls.append(b"PVEAPIToken=test@pve!read=test-token" in request)
            body = b'{"data":[{"type":"node","node":"n1","status":"online","cpu":0.1}]}'
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + body)
            await writer.drain()
        except asyncio.IncompleteReadError:
            pass
        finally:
            writer.close()

    async def run():
        original = asyncio.open_connection
        stream = httpx.AsyncClient.stream

        async def route(host, port, **kwargs):
            assert host == "192.0.2.3" and port == 8006
            return await original("127.0.0.1", local_port, **kwargs)

        def local(client, method, url, **kwargs):
            return stream(
                client,
                method,
                url.replace("192.0.2.3:8006", f"127.0.0.1:{local_port}"),
                **kwargs,
            )

        monkeypatch.setattr(collector_tls.asyncio, "open_connection", route)
        monkeypatch.setattr(httpx.AsyncClient, "stream", local)
        first = server_context()
        async with await asyncio.start_server(api, "127.0.0.1", 0, ssl=first) as server:
            local_port = server.sockets[0].getsockname()[1]
            with pytest.raises(PermissionError):
                await engine.probe_assignment(target, "nobody")
            challenge = await engine.probe_assignment(target, "sa")
            assert challenge["quality"] == "tls_untrusted" and calls == []
            signed = dict(
                target,
                revision=challenge["revision"],
                approve_certificate=challenge["certificate"]["fingerprint"],
            )
            with pytest.raises(Conflict):
                await engine.probe_assignment(
                    dict(signed, approve_certificate="fake"), "sa"
                )
            assert not calls
            result = await engine.probe_assignment(signed, "sa")
            assert result == dict(revision=3, quality="ok") and calls == [True]
            saved = Collector(isolated_db, vault)
            assert (await saved.probe_assignment(target, "sa"))["quality"] == "ok"
            assert (
                saved.snapshot()[0].trusted_certificate("server", "other", target["ip"])
                is None
            )
            assert (
                saved.snapshot()[0].trusted_certificate("server", "pve", "192.0.2.4")
                is None
            )
        async with await asyncio.start_server(
            api, "127.0.0.1", 0, ssl=server_context()
        ) as server:
            local_port = server.sockets[0].getsockname()[1]
            changed = await saved.probe_assignment(target, "sa")
            assert (
                changed["quality"] == "tls_changed"
                and changed["previous"] == signed["approve_certificate"]
            )
            assert calls == [True, True]
            with pytest.raises(Conflict):
                await saved.probe_assignment(signed, "sa")
            assert (
                await saved.probe_assignment(
                    dict(
                        target,
                        revision=3,
                        approve_certificate=changed["certificate"]["fingerprint"],
                    ),
                    "sa",
                )
            )["quality"] == "ok"
            assert calls == [True, True, True]

    asyncio.run(run())


def test_first_token_before_assignment(isolated_db, tmp_path):
    engine = Collector(isolated_db, ApplicationSecretsVault(tmp_path / "vault"))
    isolated_db.save_device_type(code="server", label="Serveur")
    isolated_db.upsert_device(
        dtype="server",
        item=dict(id="p1", name="PVE", ip="192.0.2.1", type="ProxmoxVE",
                  web_url="https://user@192.0.2.1"),
    )
    account = isolated_db.save_custom_service_record(
        service_code="technical_accounts", values={"account_name": "API"}, children=[]
    )["id"]
    isolated_db.upsert_device(
        dtype="server",
        item=dict(id="vm", name="VM Proxmox", ip="192.0.2.2", type="Linux", web_url="https://192.0.2.2:8006?session=fixture#fragment"),
    )
    with pytest.raises(PermissionError):
        engine.token_catalog("nobody")
    catalog = engine.token_catalog("sa")
    assert all("web_url" not in d for d in engine.store.device_inventory())
    assert "web_url" not in next(d for d in catalog["devices"] if d["id"] == "p1")
    assert next(d for d in catalog["devices"] if d["id"] == "vm")["web_url"] == "https://192.0.2.2:8006"
    systems = {(d["module"], d["id"]): d["type"] for d in catalog["devices"]}
    assert systems["server", "vm"] == "Linux"
    assert systems["server", "p1"] == "ProxmoxVE"
    assert not catalog["owners"]
    payload = dict(version="api_token", username="test@pve!read", multi_token=True)
    with pytest.raises(ValueError):
        engine.set_technical_identity(account, dict(payload, tokens={"server:p2": "unknown-fixture"}), 0, "sa")
    engine.set_technical_identity(account, dict(payload, tokens={"server:p1": "first-fixture"}), 0, "sa")
    code = engine.technical_identity(account)["code"]
    assert engine.account_secret(code, "token-server:p1") == "first-fixture"
    other = isolated_db.save_custom_service_record(
        service_code="technical_accounts", values={"account_name": "Other"}, children=[]
    )["id"]
    update = dict(payload, tokens={"server:p1": "second-fixture"})
    revision = engine.snapshot()[1]
    with pytest.raises(ValueError):
        engine.set_technical_identity(other, update, revision, "sa")
    engine.set_technical_identity(account, update, revision, "sa")
    assert engine.account_secret(code, "token-server:p1") == "second-fixture"
    revision = engine.snapshot()[1]
    generic = dict(
        version="api_token", username="reader", multi_token=True,
        single=True, tokens={"server:vm": "fixture.with+symbols"},
        filter_type="server", filter_os="Linux",
    )
    engine.set_technical_identity(other, generic, revision, "sa")
    identity = engine.technical_identity(other)
    assert identity["single"] and identity["filter_os"] == "Linux"
    assert engine.account_secret(identity["code"], "auth") == "fixture.with+symbols"
    catalog = engine.token_catalog("sa")
    assert catalog["owners"]["server:vm"] == identity["code"]
    assert "fixture.with+symbols" not in repr(catalog)
    with pytest.raises(ValueError):
        engine.set_technical_identity(
            other, dict(generic, tokens={"server:vm": ""}), identity["revision"], "sa"
        )
    assert engine.account_secret(identity["code"], "auth") == "fixture.with+symbols"
    assert not engine.runtime_snapshot(refresh=True)[0].bindings


def test_device_tokens(isolated_db, tmp_path):
    from monitoring.services.collector_profiles import templates

    engine = Collector(isolated_db, ApplicationSecretsVault(tmp_path / "vault"))
    isolated_db.save_device_type(code="server", label="Serveur")
    for n in range(1, 4):
        isolated_db.upsert_device(
            dtype="server",
            item=dict(id=f"p{n}", name=f"PVE{n}", ip=f"192.0.2.{n}", type="ProxmoxVE"),
        )
    account = isolated_db.save_custom_service_record(
        service_code="technical_accounts", values={"account_name": "API"}, children=[]
    )["id"]
    common = dict(version="proxmox", username="test@pve!read")
    rev = engine.set_technical_identity(
        account, dict(common, device_id="p1", auth="first-fixture"), 0, "sa"
    )
    code = engine.technical_identity(account)["code"]
    original = engine.snapshot()[0].credentials[code]
    payload = dict(common, multi_token=True, tokens={"server:p2": "second-fixture"})
    rev = engine.set_technical_identity(account, dict(payload, tokens={}), rev, "sa")
    assert engine.snapshot()[0].token_sets[code].refs["server:p1"] == original
    assert engine.account_secret(code, "token-server:p1") == "first-fixture"
    profile = next(t for t in templates() if t.code == "proxmox_api")
    rev = engine.change("profiles", profile.model_dump(), rev)
    rev = engine.change(
        "assignments",
        dict(
            scope="type",
            module="server",
            profile_id=profile.code,
            credential_id=code,
            enabled=True,
            include_future=True,
        ),
        rev,
        actor="sa",
    )
    rev = engine.set_technical_identity(account, payload, rev, "sa")
    assert engine.account_secret(code, "token-server:p2") == "second-fixture"
    with pytest.raises(ValueError):
        engine.set_technical_identity(
            account, dict(payload, tokens={"server:p2": "bad.secret"}), rev, "sa"
        )
    assert engine.snapshot()[1] == rev
    assert engine.account_secret(code, "token-server:p2") == "second-fixture"
    assert "fixture" not in repr(engine.technical_identity(account))
    assert "fixture" not in engine.snapshot()[0].model_dump_json()
    for field in ("token-server:p3", "auth"):
        with pytest.raises(KeyError):
            engine.account_secret(code, field)
    bindings = engine.runtime_snapshot(refresh=True)[0].bindings
    assert {
        b.record_id: engine.resolve(b.code, True, "sa")[2].auth for b in bindings
    } == {"p1": "first-fixture", "p2": "second-fixture"}
    with pytest.raises(ValueError):
        engine.set_technical_identity(
            account, dict(payload, tokens={"unknown": "bad-token"}), rev, "sa"
        )
    with pytest.raises(Conflict):
        engine.set_technical_identity(account, payload, rev - 1, "sa")
    rev = engine.set_technical_identity(
        account, dict(payload, tokens={"server:p2": "new-fixture"}), rev, "sa"
    )
    assert engine.account_secret(code, "token-server:p2") == "new-fixture"
    rev = engine.set_technical_identity(
        account, dict(payload, tokens={}, remove_ids=["server:p2"]), rev, "sa"
    )
    assert engine.account_secret(code, "token-server:p1") == "first-fixture"
    with pytest.raises(KeyError):
        engine.account_secret(code, "token-server:p2")

    second = isolated_db.save_custom_service_record(
        service_code="technical_accounts", values={"account_name": "API2"}, children=[]
    )["id"]
    rev = engine.set_technical_identity(
        second, dict(payload, version="api_token", tokens={}), rev, "sa"
    )
    assert engine.technical_identity(second)["device_ids"] == []
    # An assignment without a token does not reserve the device for a vault account.
    rev = engine.set_technical_identity(second, payload, rev, "sa")
    assert engine.technical_identity(second)["device_ids"] == ["server:p2"]
    assert {b.record_id for b in engine.runtime_snapshot(refresh=True)[0].bindings} == {
        "p1"
    }
    with pytest.raises(ValueError):
        engine.set_technical_identity(
            second, dict(payload, tokens={"server:p1": "forbidden-token"}), rev, "sa"
        )
    with pytest.raises(ValueError):
        engine.set_technical_identity(
            account, dict(version="standard", detach=True), rev, "sa"
        )
    rev = engine.set_technical_identity(
        second, dict(version="standard", detach=True), rev, "sa"
    )
    assert engine.technical_identity(second)["version"] == "standard"
    assert engine.account_secret(code, "token-server:p1") == "first-fixture"

    isolated_db.save_device_type(code="other", label="Autre")
    isolated_db.upsert_device(
        dtype="other", item=dict(id="p4", name="Other", ip="192.0.2.10", type="Custom")
    )
    rev = engine.change(
        "assignments",
        dict(
            scope="type",
            module="other",
            profile_id=profile.code,
            credential_id=code,
            enabled=True,
            include_future=True,
        ),
        rev,
        actor="sa",
    )
    catalog = engine.assignment_catalog("sa", scripts=True)
    candidates = set(catalog["token_candidates"][code])
    assert {"other:p4", "server:p1", "server:p2", "server:p3"} <= candidates
    assert all(key.startswith(("other:", "server:")) for key in candidates)
    snapshot = engine.snapshot()[0].model_copy(deep=True)
    snapshot.disabled_devices["server"] = ["p1"]
    # Device IDs are global in MariaDB. Verify namespace isolation separately.
    duplicate = dict(module="other",id="p1",ip="192.0.2.10",type="Custom")
    assert engine.token_candidates(snapshot,[duplicate])[code]==["other:p1"]
    filtered = engine.token_candidates(snapshot, catalog["devices"])[code]
    assert "server:p1" not in filtered and "other:p4" in filtered
    for rule in snapshot.os_rules:
        if rule.module == "other":
            rule.enabled = False
    assert "other:p4" not in engine.token_candidates(snapshot, catalog["devices"])[code]
    rev = engine.set_technical_identity(
        account,
        dict(payload, version="api_token", tokens={"other:p4": "other-fixture"}),
        rev,
        "sa",
    )
    assert engine.account_secret(code, "token-other:p4") == "other-fixture"
    assert engine.account_secret(code, "token-server:p1") == "first-fixture"
    rev = engine.set_technical_identity(
        account,
        dict(
            payload,
            version="api_token",
            tokens={},
            remove_ids=["other:p4", "server:p1"],
        ),
        rev,
        "sa",
    )
    assert not engine.runtime_snapshot(refresh=True)[0].bindings
    assert engine.technical_identity(account)["device_ids"] == []
    rev = engine.set_technical_identity(
        account, dict(payload, version="api_token"), rev, "sa"
    )
    assert engine.account_secret(code, "token-server:p2") == "second-fixture"


def test_deployment(isolated_db, tmp_path, monkeypatch):
    import json
    from scripts import itops_ssh_linux as helper
    from contextlib import asynccontextmanager
    from monitoring.services import collector_tls
    from monitoring.services.collector_profiles import templates
    from monitoring.services.collector_deployment import DeploymentJobs, RequestTarget

    engine = Collector(isolated_db, ApplicationSecretsVault(tmp_path / "vault"))
    isolated_db.save_device_type(code="server", label="Serveur")
    for n in range(1, 4):
        isolated_db.upsert_device(
            dtype="server",
            item=dict(
                id=f"p{n}",
                name=f"PVE{n}",
                ip=f"192.0.2.{n}",
                type="Linux" if n == 3 else "ProxmoxVE",
            ),
        )
    account = isolated_db.save_custom_service_record(
        service_code="technical_accounts", values={"account_name": "API"}, children=[]
    )["id"]
    rev = engine.set_technical_identity(
        account,
        dict(
            version="api_token",
            username="test@pve!read",
            multi_token=True,
            tokens={"server:p1": "original-fixture"},
        ),
        0,
        "sa",
    )
    code = engine.technical_identity(account)["code"]
    profile = next(t for t in templates() if t.code == "proxmox_api")
    rev = engine.change("profiles", profile.model_dump(), rev)
    rev = engine.change(
        "assignments",
        dict(
            scope="type",
            module="server",
            profile_id=profile.code,
            credential_id=code,
            enabled=True,
            include_future=True,
        ),
        rev,
        actor="sa",
    )
    plan = engine.assignment_catalog("sa", scripts=True)["deployments"]["rule0"]
    assert [r["id"] for r in plan["targets"]] == ["p1", "p2"]
    users, tokens, commands = [], {}, []
    cert = "fixture"
    monkeypatch.setattr(
        collector_tls, "inspect_certificate", AsyncMock(return_value=cert)
    )
    monkeypatch.setattr(collector_tls, "describe", lambda _: {})
    monkeypatch.setattr(collector_tls, "fingerprint", lambda value: value)
    engine.drivers = {"proxmox": AsyncMock(return_value=[dict(quality="ok")])}

    def remote(args, **kw):
        commands.append(args)
        result = ""
        if args[0].endswith("pveversion"):
            result = "pve-manager/8.4.0/test"
        elif args[0].endswith("openssl"):
            result = cert
        elif args[0].endswith("pveum"):
            op = args[1:3]
            if op == ["user", "list"]:
                result = json.dumps(users)
            elif op == ["user", "add"]:
                users.append(dict(userid=args[3], comment=args[5]))
            elif op == ["acl", "modify"]:
                assert "PVEAuditor" in args
            elif op == ["user", "token"]:
                if args[3] == "add":
                    name = args[5]
                    tokens[name] = dict(tokenid=name, comment=args[9], privsep=1)
                    result = json.dumps(
                        {"full-tokenid": args[4] + "!" + name, "value": "new-fixture"}
                    )
                elif args[3] == "list":
                    result = json.dumps(list(tokens.values()))
                elif args[3] == "remove":
                    del tokens[args[5]]
                else:
                    raise AssertionError
            else:
                raise AssertionError
        return SimpleNamespace(stdout=result, exit_status=0)

    @asynccontextmanager
    async def automation(api, session, device, ip, *, confirmed):
        assert device == ("server", "p2") and ip == "192.0.2.2"
        async def operation(op, **fields):
            return helper.collection_operation(dict(op=op, **fields))

        yield SimpleNamespace(operation=operation), AsyncMock()

    monkeypatch.setattr(helper, "subprocess", SimpleNamespace(run=remote, DEVNULL=-3))

    state = SimpleNamespace(
        collector=engine,
        services=None,
        ssh_broker=SimpleNamespace(automation=automation),
    )
    jobs = DeploymentJobs()
    session = SimpleNamespace(token="session", subject="sa")

    async def run():
        def request(revision=rev, rid="p2", ip="192.0.2.2"):
            return RequestTarget("rule0", revision, rid, ip)

        async def submit(action, target):
            result = await jobs.start(state, session, target, action)
            with pytest.raises(KeyError):
                jobs.status(SimpleNamespace(token="other"), result["job"])
            await asyncio.gather(*jobs.tasks)
            status = jobs.status(session, result["job"])
            assert "fixture" not in repr(status)
            return status

        with pytest.raises(PermissionError):
            await submit("rotate", request(rid="p1", ip="192.0.2.1"))
        with pytest.raises(Conflict):
            await submit("deploy", request(ip="192.0.2.9"))
        check = await submit("inspect", request())
        assert not check["error"] and check["completed"] == len(check["steps"])
        assert not users and not tokens
        result = await submit("deploy", request())
        assert not result["error"] and result["completed"] == len(result["steps"])
        assert engine.account_secret(code, "token-server:p2") == "new-fixture"
        assert set(tokens) == {"read"}
        assert (
            engine.snapshot()[0].trusted_certificate("server", "p2", "192.0.2.2")
            == cert
        )
        with pytest.raises(Conflict):
            await submit("deploy", request())
        current = request(result["revision"])
        with pytest.raises(Conflict):
            await submit("deploy", current)
        engine.drivers["proxmox"].return_value = [dict(quality="auth_error")]
        failed = await submit("rotate", current)
        assert failed["error"] and set(tokens) == {"read"}
        assert engine.snapshot()[1] == result["revision"]
        engine.drivers["proxmox"].return_value = [dict(quality="ok")]
        rotated = await submit("rotate", current)
        assert not rotated["error"] and len(tokens) == 1 and "read" not in tokens
        assert engine.technical_identity(account)["username"] == "test@pve!read"
        cfg, _ = engine.snapshot()
        assert engine._stored_access(
            cfg, code, "server", "p2"
        ).username == "test@pve!" + next(iter(tokens))
        assert engine.account_secret(code, "token-server:p1") == "original-fixture"

    asyncio.run(run())
