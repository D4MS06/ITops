import subprocess
import sys


def test_api_import_does_not_load_desktop_modules():
    script = (
        "import sys;"
        "import monitoring.api.app;"
        "mods=[m for m in sys.modules if m in {'tkinter','windnd'} or m.startswith('monitoring.ui')];"
        "print(','.join(mods));"
        "raise SystemExit(1 if mods else 0)"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, f"Desktop modules loaded in web runtime: {result.stdout}{result.stderr}"


def test_legacy_update_settings_round_trip_without_exposing_token(monkeypatch, tmp_path):
    from monitoring.api.app import _serialize_settings
    from monitoring.api.schemas import SettingsResponse
    from monitoring.config.settings import UPDATER_TOKEN_ACCOUNT, _secrets_store
    from monitoring.storage.mariadb_settings import MariaDBSettingsStore

    vault = _secrets_store(legacy=False, vault_directory=tmp_path)
    vault.set_or_delete_password(UPDATER_TOKEN_ACCOUNT, "fixture-only")
    monkeypatch.setattr("monitoring.storage.mariadb_settings._secrets_store", lambda: vault)
    original = {"github_owner": "fixture", "github_repo": "old", "update_target_tag": "v1"}
    store = MariaDBSettingsStore(None)
    document = original.copy()
    monkeypatch.setattr(store, "_load_payload", document.copy)
    monkeypatch.setattr(store, "_save_payload", document.update)
    settings = store.load()
    assert settings.github_token == "fixture-only"
    response = _serialize_settings(settings)
    assert "github_token" not in response
    assert SettingsResponse.model_validate(response).github_repo == "old"
    store.save(settings)
    assert original.items() <= document.items()
    assert "github_token" not in document
    assert vault.get_password(UPDATER_TOKEN_ACCOUNT) == "fixture-only"
