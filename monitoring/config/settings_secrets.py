from __future__ import annotations

import json
import threading

from monitoring.config.secrets_vault import ApplicationSecretsVault


class SettingsSecretsStore:
    def __init__(self, *, keyring_impl, service_name: str, vault_directory=None, vault=None) -> None:
        self._keyring = keyring_impl
        self._service_name = service_name
        self._timeout_seconds = 1.0
        self._vault = vault if vault is not None else ApplicationSecretsVault(vault_directory)

    def _run_with_timeout(self, func, *args, default=None):
        result = {"value": default}
        error = {"value": None}

        def worker() -> None:
            try:
                result["value"] = func(*args)
            except Exception as exc:  # pragma: no cover - defensive timeout wrapper
                error["value"] = exc

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join(self._timeout_seconds)
        if thread.is_alive() or error["value"] is not None:
            return default
        return result["value"]

    def get_password(self, account: str) -> str:
        stored = self._vault.get(account)
        if stored:
            return stored
        # One-shot lazy migration from the former OS keyring/plaintext fallback.
        # The legacy value is removed only after the encrypted write succeeds.
        if self._keyring is None:
            return ""
        try:
            legacy = self._run_with_timeout(self._keyring.get_password, self._service_name, account, default="") or ""
            if legacy:
                self._vault.set_or_delete(account, legacy)
                self._run_with_timeout(self._keyring.delete_password, self._service_name, account, default=None)
            return legacy
        except Exception:
            return ""

    def set_or_delete_password(self, account: str, value: str) -> None:
        self._vault.set_or_delete(account, value)
        if self._keyring is not None:
            try:
                # Remove a migrated legacy copy; new values are vault-only.
                self._run_with_timeout(self._keyring.delete_password, self._service_name, account, default=None)
            except Exception:
                pass

    def delete_password(self, account: str) -> None:
        self._vault.delete(account)
        if self._keyring is not None:
            try:
                self._run_with_timeout(self._keyring.delete_password, self._service_name, account, default=None)
            except Exception:
                pass

    def vault_status(self) -> dict[str, object]:
        return self._vault.status()

    def initialize_local_vault(self) -> dict[str, object]:
        return self._vault.initialize_local()

    def test_vault_access(self) -> None:
        self._vault.test_access()

def store_credential(store, account: str, value: str) -> None:
    """Verify persistence before the caller drops a previous credential."""
    if not value and not store.get_password(account):
        return
    store.set_or_delete_password(account, value)
    if store.get_password(account) != value:
        raise RuntimeError("Écriture de l’identifiant dans le coffre impossible.")


def read_credential_fields(store, account: str) -> dict:
    raw = store.get_password(account)
    if not raw:
        return {}
    try:
        fields = json.loads(raw)
        if isinstance(fields, dict):
            return fields
    except (ValueError, TypeError):
        pass
    raise ValueError("Format des identifiants invalide.")


def store_credential_fields(store, account: str, fields: dict) -> None:
    store_credential(store, account, json.dumps(fields, ensure_ascii=False, allow_nan=False) if fields else "")
