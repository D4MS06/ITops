import pytest


def test_storage_serializes_normalized_cartography_without_row_formatting(monkeypatch):
    import json
    from contextlib import nullcontext
    from types import SimpleNamespace
    from monitoring.storage.mariadb_manager import MariaDBFileManager

    class StopBeforeWrite(Exception):
        pass

    captured = {}

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, query, params):
            assert "INSERT INTO custom_services" in query
            captured.update(json.loads(params[11]))
            raise StopBeforeWrite

    manager = MariaDBFileManager()
    monkeypatch.setattr(manager, "_ensure_database", lambda: None)
    monkeypatch.setattr(manager, "_connect", lambda: nullcontext(SimpleNamespace(cursor=Cursor)))
    config = {"enabled": True, "preview_field_keys": ["state"], "ignored": True,
              "thematic": {"field_key": "state", "colors": {"Actif": "#ABCDEF"}}}
    with pytest.raises(StopBeforeWrite):
        manager.save_custom_service(code="test_map",label="Carte",is_active=True,create_only=True,
            credentials_enabled=False,child_enabled=False,child_label="Elements",sort_order=1,
            fields=[{"field_key":"state","field_kind":"list","options":"Actif"}],
            treeview_config=json.dumps({"tile":{"cartography":config}}))
    saved = captured["tile"]["cartography"]
    assert saved["thematic"]["colors"] == {"Actif": "#abcdef"}
    assert saved["preview_field_keys"] == ["state"]
    assert "ignored" not in saved


def test_configured_preview_and_inherited_list_colors_follow_shared_mapping():
    from monitoring.services.cartography import normalize_cartography_config, project_records
    fields = [{"field_key":"name","field_kind":"text"},
              {"field_key":"state","field_kind":"list","options":"active,inactive","option_labels":{"active":"Actif"}},
              {"field_key":"number","field_kind":"decimal"},
              {"field_key":"api_token","field_kind":"text"}]
    config = normalize_cartography_config({"enabled":True,"preview_field_keys":["number","state"],"color_field_key":"state"},fields)
    service = {"code":"pilot","fields":fields,"tile_config":{"cartography":config,
               "row_formatting":{"enabled":False,"field_key":"state","colors":{"active":"#22c55e"}}}}
    records = [{"id":"1","values":{"name":"Point","state":"active","number":0,"api_token":"NEVER","gps_coordinates":"43, 7"}},
               {"id":"2","values":{"state":"inactive","gps_coordinates":"43, 7"}}]
    result = project_records(service,records)
    assert result["items"][0]["summary"] == [{"label":"number","value":"0"},{"label":"state","value":"Actif"}]
    assert result["features"][0]["properties"]["color"] == "#22c55e"
    assert result["features"][1]["properties"]["color"] == "#64748b"
    assert result["legend"][0]["label"] == "Actif"
    service["tile_config"]["row_formatting"]["colors"]["active"] = "#123456"
    assert project_records(service,records)["features"][0]["properties"]["color"] == "#123456"
    config["preview_field_keys"] = []
    config["color_field_key"] = ""
    assert project_records(service,records)["items"][0]["summary"] == []
    assert project_records(service,records)["features"][0]["properties"]["color"] == "#64748b"


@pytest.mark.parametrize("extra", [
    {"preview_field_keys":"name"}, {"preview_field_keys":["missing"]},
    {"preview_field_keys":["api_token"]}, {"preview_field_keys":["hidden"]},
    {"preview_field_keys":["name","name"]}, {"preview_field_keys":["name"] * 5},
    {"color_field_key":"name"}, {"color_field_key":"api_token"}, {"color_field_key":False},
])
def test_cartography_rejects_invalid_preview_and_color_references(extra):
    from monitoring.services.cartography import normalize_cartography_config
    fields = [{"field_key":"name","field_kind":"text"},
              {"field_key":"hidden","field_kind":"text","show_in_list":False},
              {"field_key":"api_token","field_kind":"list","options":"a"}]
    with pytest.raises(ValueError):
        normalize_cartography_config({"enabled":True,**extra},fields)

from monitoring.services.cartography import prepare_cartography_fields, normalize_gps_record_values
from monitoring.services.custom_service_schema import normalize_service_fields, validate_record_values


def test_activation_is_idempotent_and_preserves_field_after_disable():
    tile = {"cartography": {"enabled": True}}
    fields = normalize_service_fields(prepare_cartography_fields([], tile, []))
    assert len(fields) == 1
    assert fields[0]["field_kind"] == "gps"
    assert not fields[0]["required"]
    assert prepare_cartography_fields(fields, tile, fields) == fields
    preserved = prepare_cartography_fields([], {"cartography": {"enabled": False}}, fields)
    assert len(preserved) == 1
    assert preserved[0]["field_key"] == "gps_coordinates"


def test_activation_rejects_existing_field_collision_and_invalid_flag():
    existing = [{"field_key": "gps_coordinates", "field_kind": "text"}]
    with pytest.raises(ValueError, match="déjà"):
        prepare_cartography_fields(existing, {"cartography": {"enabled": True}}, existing)
    with pytest.raises(ValueError, match="booléen"):
        prepare_cartography_fields([], {"cartography": {"enabled": "true"}}, [])


@pytest.mark.parametrize("value", ["91, 7", "43, 181", "NaN, 0", "0, Infinity", "adresse", "43,5,7,2", "43", "1,2,3"])
def test_invalid_gps_rejected_by_common_validation_and_storage_boundary(value):
    fields = [{"field_key": "gps_coordinates", "label": "GPS", "field_kind": "gps"}]
    with pytest.raises(ValueError, match="GPS"):
        validate_record_values(fields=fields, values={"gps_coordinates": value}, fill_defaults=False)
    with pytest.raises(ValueError, match="GPS"):
        normalize_gps_record_values(fields, {"gps_coordinates": value})


@pytest.mark.parametrize("value, expected", [(" 43.63 , 7.13 ", "43.63, 7.13"), ("0,0", "0, 0"), ("-90,180", "-90, 180"), ("", "")])
def test_gps_is_optional_and_accepts_valid_wgs84(value, expected):
    fields = [{"field_key": "gps_coordinates", "label": "GPS", "field_kind": "gps"}]
    assert validate_record_values(fields=fields, values={"gps_coordinates": value}, fill_defaults=False) == {"gps_coordinates": expected}


def test_production_map_bundle_is_complete_offline(tmp_path, monkeypatch):
    from scripts import prepare_local_maps as maps

    monkeypatch.setattr(maps, "ROOT", tmp_path / "empty")
    monkeypatch.setattr(maps, "fetch", lambda url: pytest.fail("Unexpected network access"))
    first = maps.ensure_maps()
    assert first["source"] == "archive" and first["tiles"] == 2314
    assert {layer["id"] for layer in maps.local_backgrounds(maps.ROOT)["backgrounds"]} == {"photo", "plan"}
    second = maps.ensure_maps()
    assert not second["downloaded"] and "source" not in second
    assert second["tiles"] == first["tiles"]


def test_corrupt_map_archive_does_not_replace_manifest(tmp_path, monkeypatch):
    from scripts import prepare_local_maps as maps

    monkeypatch.setattr(maps, "ROOT", tmp_path)
    archive = tmp_path / "broken.tar.gz"
    archive.write_bytes(b"truncated")
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(b"{}")
    with pytest.raises(ValueError, match="SHA-256"):
        maps.install_bundle(archive, {"sha256": "0" * 64})
    assert manifest.read_bytes() == b"{}"


def test_map_dependencies_install_once_repair_and_keep_manifest(tmp_path, monkeypatch):
    import json
    from scripts import prepare_local_maps as maps

    root = tmp_path / "custom maps" / "data"
    monkeypatch.setattr(maps, "ROOT", root)
    requests = []

    def fixture(url):
        requests.append(url)
        if url.startswith(maps.WMTS):
            return b"\x89PNG\r\n\x1a\ndataIEND\xae\x42\x60\x82" if "PLANIGN" in url else b"\xff\xd8data\xff\xd9"
        return json.dumps({"geometry": {"type": "Polygon", "coordinates": [
            [[7.05, 43.61], [7.14, 43.61], [7.14, 43.67], [7.05, 43.61]]
        ]}}).encode()

    monkeypatch.setattr(maps, "fetch", fixture)
    first = maps.ensure_maps(max_zoom=12)
    assert first["downloaded"] and first["tiles"] == len(requests) - 1
    requests.clear()
    assert not maps.ensure_maps(max_zoom=12)["downloaded"]
    assert not requests
    import subprocess
    import sys
    env_file = tmp_path / "service.env"
    env_file.write_text(f"NMP_CARTOGRAPHY_DIR='{root.as_posix()}'\n", encoding="utf-8")
    check = subprocess.run(
        [sys.executable, "-m", "scripts.prepare_local_maps", "--ensure", "--env-file", str(env_file)],
        check=True, capture_output=True, text=True, timeout=10,
    )
    result = json.loads(check.stdout)
    assert result["directory"] == str(root.resolve()) and not result["downloaded"]
    # An installation from an earlier day must reuse all intact images.
    manifest_path = root / "manifest.json"
    old_version = "ign-06161-20261201-z12-wide"
    version = json.loads(manifest_path.read_text(encoding="utf-8"))["version"]
    (root / version).rename(root / old_version)
    manifest_path.write_text(manifest_path.read_text(encoding="utf-8").replace(version, old_version), encoding="utf-8")
    tile = next(root.rglob("*.png"))
    tile.write_bytes(tile.read_bytes()[:-2])
    manifest = (root / "manifest.json").read_bytes()
    monkeypatch.setattr(maps, "fetch", lambda url: b"error" if url.startswith(maps.WMTS) else fixture(url))
    with pytest.raises(ValueError, match="IGN"):
        maps.ensure_maps(max_zoom=12)
    assert (root / "manifest.json").read_bytes() == manifest
    requests.clear()
    monkeypatch.setattr(maps, "fetch", fixture)
    assert maps.ensure_maps(max_zoom=12)["downloaded"]
    assert len(requests) == 2 and maps.valid_tile(tile)

    def simulate_404(url):
        if url.startswith(maps.WMTS) and "FORMAT=image/png" not in url:
            raise maps.HTTPError(url, 404, "Not Found", {}, None)
        return fixture(url)

    tile.unlink()
    monkeypatch.setattr(maps, "fetch", simulate_404)
    assert maps.ensure_maps(max_zoom=12)["downloaded"]
    assert maps.valid_tile(tile)
    tile.unlink()
    before = manifest_path.read_bytes()
    def unavailable(url):
        if url.startswith(maps.WMTS):
            raise maps.HTTPError(url, 404, "Not Found", {}, None)
        return fixture(url)

    monkeypatch.setattr(maps, "fetch", unavailable)
    with pytest.raises(RuntimeError, match=r"IGN plan [0-9]+/[0-9]+/[0-9]+ : HTTP Error 404") as error:
        maps.ensure_maps(max_zoom=12)
    assert "TILECOL=" in str(error.value)
    assert manifest_path.read_bytes() == before


def test_direct_storage_rejects_invalid_position_before_database_write(monkeypatch):
    from monitoring.storage.mariadb_manager import MariaDBFileManager
    manager = MariaDBFileManager()
    monkeypatch.setattr(manager, "get_custom_service", lambda **kw: {
        "fields": [{"field_key": "gps_coordinates", "field_kind": "gps"}]})
    def forbidden_connection():
        pytest.fail("Une position invalide ne doit pas déclencher d'écriture.")
    monkeypatch.setattr(manager, "_connect", forbidden_connection)
    with pytest.raises(ValueError, match="GPS"):
        manager.save_custom_service_record(service_code="pilot", values={"gps_coordinates": "91, 0"}, children=[])


def test_geojson_projection_has_stable_ids_lon_lat_and_no_raw_secrets():
    from monitoring.services.cartography import project_records
    service = {"code": "pilot", "label": "Pilote", "fields": [{"field_key": "name"}]}
    records = [{"id": "1", "values": {"name": "<Panneau>", "gps_coordinates": "43.63, 7.13", "device_password": "NEVER"}},
               {"id": "2", "values": {}}, {"id": "3", "values": {"gps_coordinates": "91, 0"}}]
    result = project_records(service, records)
    feature, = result["features"]
    assert feature["id"] == "pilot:1"
    assert feature["geometry"]["coordinates"] == [7.13, 43.63]
    assert set(feature["properties"]) == {"record_id", "module", "label", "category", "updated_at", "color"}
    assert "NEVER" not in str(result)
    assert result["metadata"]["missing"] == result["metadata"]["invalid"] == 1
    assert [item["location"] for item in result["items"]] == ["located", "missing", "invalid"]
    assert [item["record_id"] for item in result["items"]] == ["1", "2", "3"]


def test_summary_uses_visible_fields_with_a_four_field_limit_and_excludes_secrets():
    from monitoring.services.cartography import project_records
    fields = [{"field_key": "api_key"}, {"field_key": "name"}, {"field_key": "device_password"},
              {"field_key": "hidden", "show_in_list": False}, {"field_key": "ip", "field_kind": "ip"},
              *[{"field_key": str(i), "label": f"Champ {i}"} for i in range(5)]]
    result = project_records({"code": "pilot", "fields": fields}, [{"id": "1", "values": {
        "name": "Panel", "gps_coordinates": "0,0", "device_password": "NEVER", "api_key": "NEVER",
        "hidden": "NEVER", "ip": "NEVER", **{str(i): "Visible" for i in range(5)}}}])
    assert len(result["items"][0]["summary"]) == 4
    assert "NEVER" not in str(result)


def test_projection_reads_every_index_page_and_refuses_oversized_scope():
    from types import SimpleNamespace
    from monitoring.services.cartography import load_cartography
    records = [{"id": str(i), "values": {"gps_coordinates": "0,0"}} for i in range(501)]
    offsets = []
    def query(**kwargs):
        offsets.append(kwargs["offset"])
        return {"total": len(records), "items": records[kwargs["offset"]:kwargs["offset"]+kwargs["limit"]]}
    store = SimpleNamespace(list_custom_service_records_missing_index=lambda **kw: [], query_custom_service_record_index=query)
    result = load_cartography(store, {"code": "pilot", "fields": []}, "{}")
    assert len(result["features"]) == 501
    assert offsets == [0, 500]
    store.query_custom_service_record_index = lambda **kw: {"total": 10001, "items": records[:500]}
    with pytest.raises(OverflowError):
        load_cartography(store, {"code": "pilot", "fields": []}, "{}")


def test_list_colors_and_legend_are_declarative_and_unknown_values_stay_neutral():
    from monitoring.services.cartography import normalize_cartography_config, project_records
    fields = [{"field_key":"state","label":"État","field_kind":"list","options":"Actif,Arrêté"}]
    config = normalize_cartography_config({"enabled":True,"thematic":{"field_key":"state","colors":{"Actif":"#00AA00","Arrêté":"#cc0000"}}},fields)
    result = project_records({"code":"pilot","fields":fields,"tile_config":{"cartography":config}},[
        {"id":"a","values":{"state":"actif","gps_coordinates":"0,0"}},
        {"id":"b","values":{"state":"","gps_coordinates":"1,1"}}])
    assert [f["properties"]["color"] for f in result["features"]] == ["#00aa00","#64748b"]
    assert [(row["label"],row["count"]) for row in result["legend"]] == [("Actif",1),("Arrêté",0),("Sans correspondance",1)]
    for bad in [{"field_key":"missing","colors":{}},{"field_key":"state","colors":{"Actif":"red;background:url(x)"}},
                {"field_key":"state","colors":{"Inconnu":"#ffffff"}}]:
        with pytest.raises(ValueError):
            normalize_cartography_config({"enabled":True,"thematic":bad},fields)


def test_background_manifest_never_exposes_external_urls(tmp_path, monkeypatch):
    import json
    from monitoring.services.cartography_backgrounds import local_backgrounds
    monkeypatch.setenv("NMP_CARTOGRAPHY_DIR",str(tmp_path))
    assert local_backgrounds() == {"backgrounds":[]}
    layer={"id":"plan","label":"Plan","url":"test/plan/{z}/{x}/{y}.png","minimumLevel":12,"maximumLevel":16,"bounds":[7,43,8,44]}
    path=tmp_path/"manifest.json"
    path.write_text(json.dumps({"layers":[layer]}))
    assert local_backgrounds()["backgrounds"][0]["url"].startswith("cartography-data/")
    (tmp_path/"test").mkdir()
    (tmp_path/"test"/"commune.geojson").write_text('{}')
    assert local_backgrounds()["boundary"]["url"] == "cartography-data/test/commune.geojson"
    layer["url"]="https://example.test/{z}/{x}/{y}.png"
    path.write_text(json.dumps({"layers":[layer]}))
    assert local_backgrounds()["backgrounds"] == []
    assert "background_error" in local_backgrounds()


def test_offline_package_covers_a_landscape_view_without_changing_town_framing(tmp_path, monkeypatch):
    import json, math
    import scripts.prepare_local_maps as preparation
    geo={"type":"Feature","geometry":{"type":"Polygon","coordinates":[[[7.05,43.61],[7.14,43.61],[7.14,43.67],[7.05,43.67],[7.05,43.61]]]},"properties":{}}
    monkeypatch.setattr(preparation,"fetch",lambda url:json.dumps(geo).encode())
    monkeypatch.setattr(preparation,"ROOT",tmp_path/"maps")
    result=preparation.prepare()
    west,south,east,north=result["bounds"]
    ratio=(east-west)*math.cos(math.radians((south+north)/2))/(north-south)
    assert ratio >= 2.59
    assert len(preparation.tile_range(result["bounds"],10))<=4
    assert result["tiles"]<=2500
    assert result["apply"] is False


def test_direct_storage_rejects_invalid_position_before_database_write(monkeypatch):
    from monitoring.storage.mariadb_manager import MariaDBFileManager
    manager = MariaDBFileManager()
    monkeypatch.setattr(manager, "get_custom_service", lambda **kw: {
        "fields": [{"field_key": "gps_coordinates", "field_kind": "gps"}]})
    def forbidden_connection():
        pytest.fail("Une position invalide ne doit pas déclencher d'écriture.")
    monkeypatch.setattr(manager, "_connect", forbidden_connection)
    with pytest.raises(ValueError, match="GPS"):
        manager.save_custom_service_record(service_code="pilot", values={"gps_coordinates": "91, 0"}, children=[])
