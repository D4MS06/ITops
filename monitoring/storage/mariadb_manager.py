from __future__ import annotations

from contextlib import contextmanager, nullcontext
from copy import copy

import datetime as dt
import hashlib
import json
import os
import re
import threading
from typing import Dict, List
import unicodedata
import uuid

from monitoring.repositories.mariadb_ssh_repository import queue_key_removals
from monitoring.repositories.mariadb_repositories import (
    ConfigVersionRepository,
    DeviceRepository,
    DeviceTypeRepository,
    LinkedFileRepository,
    StatusLogRepository,
    StorageTargetRepository,
)
from monitoring.services.shared_list_sources import ENTITIES_LIST_CODE, entity_items, entity_list, is_entity_field, require_editable_list
from monitoring.services.custom_service_history import build_field_history_events
from monitoring.services.custom_service_uniqueness import validate_unique_values
from monitoring.services.navigation_entities import decode_role_entities, combine_role_entities
from monitoring.services.custom_service_index import delete_record_index, upsert_record_index
from monitoring.services.module_permissions import (
    MODULE_ACCESS_PERMISSION_CODES,
    FOLLOWUP_NOTIFICATION_PERMISSION,
    custom_service_module_code,
    decode_module_permissions,
    effective_module_permissions,
    normalize_module_permissions,
)
from monitoring.services.mail_addresses import normalize_email_address, normalize_email_addresses
from monitoring.services.provider_requests import validate_provider_group_template
from monitoring.storage.mariadb_auth_sessions import AuthSessionRepository
from monitoring.storage.mariadb_bootstrap import MariaDBBootstrapper
from monitoring.storage.mariadb_provider_requests import ProviderRequestMixin
from monitoring.utils.logger import log_with_timestamp

try:
    import pymysql
except ModuleNotFoundError:  # pragma: no cover - depends on runtime environment
    pymysql = None


class _TransactionParticipant:
    """Repositories use cursors normally. Only the transaction owner commits or closes."""

    def __init__(self, connection):
        self.cursor = connection.cursor

    def commit(self):
        # Repository-local commits are deferred to the enclosing operation.
        pass


class CustomServiceAlreadyExistsError(ValueError):
    """A create-only service insert collided with an existing code."""


class MariaDBFileManager(ProviderRequestMixin):
    # Relation validation can read other links while an update is in progress.
    # A re-entrant lock prevents that legitimate nested read from deadlocking.
    _lock = threading.RLock()
    OS_FIELD_OPTIONS = "Windows,Linux,Firmware,Autre"
    OS_FIELD_DEFAULT = "Windows"
    ALL_OS_SCOPE = "windows,linux,firmware,autre"
    HIDDEN_AUTH_MODULE_CODES = frozenset({"interventions"})
    # Native reference modules have no custom_services row to carry this flag.
    TECHNICAL_SYSTEM_MODULE_CODES = frozenset({"directory_services","snmp"})
    RELATION_SYSTEM_ENTITY_ALIASES = {
        "utilisateur": "utilisateurs",
        "utilisateurs": "utilisateurs",
        "user": "utilisateurs",
        "users": "utilisateurs",
        "agent": "utilisateurs",
        "agents": "utilisateurs",
        "service": "services",
        "services": "services",
        "ou": "services",
        "ous": "services",
        "organisation": "services",
        "organisations": "services",
        "organization": "services",
        "organizations": "services",
    }
    RELATION_SYSTEM_ENTITY_CODES = frozenset({"utilisateurs", "services"})
    RESERVED_SYSTEM_ENTITY_CODES = frozenset(RELATION_SYSTEM_ENTITY_ALIASES.keys()) | RELATION_SYSTEM_ENTITY_CODES
    SYSTEM_CUSTOM_SERVICE_CODES = frozenset({"emails", "technical_accounts"})
    TECHNICAL_ACTIVE_DIRECTORY_OU_NAMES = frozenset(
        {
            "computer",
            "computers",
            "domain controller",
            "domain controllers",
            "controleur de domaine",
            "controleurs de domaine",
            "ordinateur",
            "ordinateurs",
            "profil",
            "profils",
            "profile",
            "profiles",
            "pret",
            "prets",
            "utilisateur",
            "utilisateurs",
            "user",
            "users",
        }
    )

    @classmethod
    def is_reserved_system_entity_code(cls, code: str) -> bool:
        normalized = str(code or "").strip().lower()
        return normalized in cls.RESERVED_SYSTEM_ENTITY_CODES or cls.normalize_relation_entity_code(normalized) in cls.RELATION_SYSTEM_ENTITY_CODES

    @classmethod
    def is_system_custom_service_code(cls, code: str) -> bool:
        return str(code or "").strip().lower() in cls.SYSTEM_CUSTOM_SERVICE_CODES

    @classmethod
    def normalize_relation_entity_code(cls, code: str) -> str:
        normalized = str(code or "").strip().lower()
        return cls.RELATION_SYSTEM_ENTITY_ALIASES.get(normalized, normalized)

    @classmethod
    def is_relation_system_entity_code(cls, code: str) -> bool:
        return cls.normalize_relation_entity_code(code) in cls.RELATION_SYSTEM_ENTITY_CODES

    @classmethod
    def relation_system_entity_target_kind(cls, code: str) -> str:
        normalized = cls.normalize_relation_entity_code(code)
        if normalized == "utilisateurs":
            return "users"
        if normalized == "services":
            return "organizational_units"
        return ""

    @staticmethod
    def normalize_directory_label(value: str) -> str:
        return (
            unicodedata.normalize("NFD", str(value or ""))
            .encode("ascii", "ignore")
            .decode("ascii")
            .strip()
            .lower()
        )

    @staticmethod
    def _normalize_os_key(value: str) -> str:
        raw = str(value or "").strip().lower()
        return raw if raw in {"windows", "linux", "firmware", "autre"} else "autre"

    @staticmethod
    def _format_os_scope(values: list[str]) -> str:
        ordered = []
        seen: set[str] = set()
        for value in values:
            key = MariaDBFileManager._normalize_os_key(value)
            if key in seen:
                continue
            seen.add(key)
            ordered.append(key)
        return ",".join(ordered)

    @staticmethod
    def _custom_service_module_code(service_code: str) -> str:
        return custom_service_module_code(service_code)

    @staticmethod
    def _custom_service_route_path(service_code: str) -> str:
        return f"/#service={str(service_code or '').strip().lower()}"

    def __init__(self, db_name: str = "network_monitoring") -> None:
        if pymysql is None:
            raise RuntimeError("Le backend MariaDB requiert la dependance 'PyMySQL'. Installez requirements.txt.")
        configured_name = str(os.environ.get("NMP_MARIADB_DATABASE") or "").strip()
        self.db_name = configured_name or (str(db_name or "").strip() or "network_monitoring")
        self.host = str(os.environ.get("NMP_MARIADB_HOST") or "127.0.0.1").strip()
        self.port = int(str(os.environ.get("NMP_MARIADB_PORT") or "3306").strip() or 3306)
        self.user = str(os.environ.get("NMP_MARIADB_USER") or "root").strip()
        self.password = str(os.environ.get("NMP_MARIADB_PASSWORD") or "")
        self.charset = str(os.environ.get("NMP_MARIADB_CHARSET") or "utf8mb4").strip() or "utf8mb4"
        self._transaction_connection = None
        self._bootstrap_lock = threading.Lock()
        self._bootstrap_completed = False
        self._repo_locks = {
            "devices": threading.Lock(),
            "device_types": threading.Lock(),
            "status_logs": threading.Lock(),
            "config_versions": threading.Lock(),
            "linked_files": threading.Lock(),
            "storage_targets": threading.Lock(),
            "auth_sessions": threading.Lock(),
        }
        self._init_repositories()

    def _connect_server(self):
        return pymysql.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            charset=self.charset,
            autocommit=False,
        )

    def _connect(self):
        if self._transaction_connection is not None:
            return nullcontext(self._transaction_connection)
        return self._open_connection()

    def _open_connection(self):
        return pymysql.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            database=self.db_name,
            charset=self.charset,
            autocommit=False,
        )

    @staticmethod
    def _lock_unique_service(cursor, service_code: str) -> None:
        # Generic saves and outer record transactions use the same lock order.
        # Serialize uniqueness checks even when the module has no records yet.
        cursor.execute(
            "SELECT code FROM custom_services WHERE code=%s AND EXISTS "
            "(SELECT 1 FROM custom_service_fields WHERE service_code=%s AND unique_value=1) FOR UPDATE",
            (service_code, service_code),
        )
        cursor.fetchone()

    @contextmanager
    def record_automation_transaction(self, *, service_code: str, record_id: str | None = None,
                                      allow_missing: bool = False, inventory_ids: list[str] | None = None):
        """Lock one record or verify and lock the complete active module inventory."""
        if (inventory_ids is None) == (record_id is None) or (inventory_ids is not None and allow_missing):
            raise ValueError("Précisez une fiche ou un inventaire complet.")
        self._ensure_database()
        with self._lock, self._connect() as connection:
            try:
                with connection.cursor() as cursor:
                    self._lock_unique_service(cursor, service_code)
                    if inventory_ids is not None:
                        cursor.execute(
                            "SELECT id FROM custom_service_records WHERE service_code=%s "
                            "AND COALESCE(sync_status, 'active') <> 'trashed' ORDER BY id FOR UPDATE",
                            (service_code,),
                        )
                        exists = sorted(inventory_ids) == sorted(str(row[0]) for row in cursor.fetchall())
                    else:
                        cursor.execute(
                            "SELECT id FROM custom_service_records WHERE service_code=%s AND id=%s "
                            "AND COALESCE(sync_status, 'active') <> 'trashed' FOR UPDATE",
                            (service_code, record_id),
                        )
                        exists = cursor.fetchone() is not None
                if exists or allow_missing:
                    # A request-local view also binds repositories created by _init_repositories.
                    store = copy(self)
                    store._transaction_connection = _TransactionParticipant(connection)
                    store._init_repositories()
                    yield store
                else:
                    yield None
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    document_link_transaction = record_automation_transaction

    def locked_linked_record(self, *, relation_id: int, record_id: str, target_code: str):
        """Read the current target under the source automation transaction."""
        if not getattr(self, "_transaction_connection", None):
            raise RuntimeError("Transaction de fiche requise.")
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute("""SELECT l.target_record_id,r.payload_json,r.sync_status,r.trashed_at
                FROM custom_service_relation_links l LEFT JOIN custom_service_records r
                ON r.id=l.target_record_id AND r.service_code=%s
                WHERE l.relation_id=%s AND l.source_record_id=%s LIMIT 2 FOR UPDATE""",
                           (target_code, relation_id, record_id))
            rows = cursor.fetchall()
        if not rows:
            return None
        if len(rows) != 1 or rows[0][1] is None or rows[0][2] == "trashed" or rows[0][3]:
            raise ValueError("La relation doit désigner une fiche active unique.")
        return {"id": rows[0][0], "values": self._decode_json_map(rows[0][1]), "sync_status": rows[0][2]}

    def _ensure_database_exists(self) -> None:
        with self._connect_server() as conn:
            with conn.cursor() as cursor:
                cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{self.db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
            conn.commit()

    def _init_repositories(self) -> None:
        self.devices = DeviceRepository(
            connect=self._connect,
            ensure_database=self._ensure_database,
            lock=self._repo_locks["devices"],
        )
        self.device_types = DeviceTypeRepository(
            connect=self._connect,
            ensure_database=self._ensure_database,
            lock=self._repo_locks["device_types"],
        )
        self.status_logs = StatusLogRepository(
            connect=self._connect,
            ensure_database=self._ensure_database,
            lock=self._repo_locks["status_logs"],
        )
        self.config_versions = ConfigVersionRepository(
            connect=self._connect,
            ensure_database=self._ensure_database,
            lock=self._repo_locks["config_versions"],
        )
        self.linked_files = LinkedFileRepository(
            connect=self._connect,
            ensure_database=self._ensure_database,
            lock=self._repo_locks["linked_files"],
        )
        self.storage_targets = StorageTargetRepository(
            connect=self._connect,
            ensure_database=self._ensure_database,
            lock=self._repo_locks["storage_targets"],
        )
        self.auth_sessions = AuthSessionRepository(
            connect=self._connect,
            ensure_database=self._ensure_database,
            lock=self._repo_locks["auth_sessions"],
        )

    def _ensure_repositories(self) -> None:
        if not all(
            hasattr(self, attr)
            for attr in ("devices", "device_types", "status_logs", "config_versions", "linked_files", "storage_targets", "auth_sessions")
        ):
            self._init_repositories()

    def _repo(self, attr: str):
        self._ensure_repositories()
        return getattr(self, attr)

    def _ensure_database(self) -> None:
        if self._bootstrap_completed:
            return
        with self._bootstrap_lock:
            if self._bootstrap_completed:
                return
            MariaDBBootstrapper.ensure_database(self)
            self._bootstrap_completed = True

    def _ensure_status_logs_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_status_logs_columns(conn, self.db_name)

    def _ensure_devices_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_devices_columns(conn, self.db_name)

    def _ensure_device_type_fields_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_device_type_fields_columns(conn, self.db_name)

    def _ensure_device_type_actions_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_device_type_actions_columns(conn, self.db_name)

    def _ensure_device_types_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_device_types_columns(conn, self.db_name)

    def _ensure_auth_users_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_auth_users_columns(conn, self.db_name)

    def _ensure_auth_role_modules_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_auth_role_modules_columns(conn, self.db_name)

    def _ensure_custom_service_field_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_custom_service_field_columns(conn, self.db_name)

    def _ensure_custom_service_columns(self, conn) -> None:
        MariaDBBootstrapper.ensure_custom_service_columns(conn, self.db_name)

    def _ensure_directory_schema(self, conn) -> None:
        MariaDBBootstrapper.ensure_directory_schema(conn, self.db_name)

    @staticmethod
    def _cleanup_reserved_custom_services(conn) -> None:
        MariaDBBootstrapper.cleanup_reserved_custom_services(conn, MariaDBFileManager)

    def _ensure_devices_indexes(self, conn) -> None:
        MariaDBBootstrapper.ensure_devices_indexes(conn, self.db_name)

    def _ensure_status_logs_indexes(self, conn) -> None:
        MariaDBBootstrapper.ensure_status_logs_indexes(conn, self.db_name)

    def _ensure_custom_service_record_indexes(self, conn) -> None:
        MariaDBBootstrapper.ensure_custom_service_record_indexes(conn, self.db_name)

    def _ensure_custom_service_history_schema(self, conn) -> None:
        MariaDBBootstrapper.ensure_custom_service_history_schema(conn, self.db_name)

    def _ensure_custom_service_reminder_tasks_schema(self, conn) -> None:
        MariaDBBootstrapper.ensure_custom_service_reminder_tasks_schema(conn, self.db_name)

    def _ensure_custom_service_relation_schema(self, conn) -> None:
        MariaDBBootstrapper.ensure_custom_service_relation_schema(conn, self.db_name)

    def _ensure_custom_service_relation_link_schema(self, conn) -> None:
        MariaDBBootstrapper.ensure_custom_service_relation_link_schema(conn, self.db_name)

    def _ensure_sync_source_profile_schema(self, conn) -> None:
        MariaDBBootstrapper.ensure_sync_source_profile_schema(conn, self.db_name)

    def _ensure_sync_source_cache_schema(self, conn) -> None:
        MariaDBBootstrapper.ensure_sync_source_cache_schema(conn, self.db_name)

    @staticmethod
    def _ensure_default_schema_rows(conn) -> None:
        MariaDBBootstrapper.ensure_default_schema_rows(conn, MariaDBFileManager)

    def _seed_from_json(self, conn) -> None:
        MariaDBBootstrapper.seed_from_json(conn)

    @staticmethod
    def _seed_default_device_types(conn) -> None:
        MariaDBBootstrapper.seed_default_device_types(conn, MariaDBFileManager)

    @staticmethod
    def _ensure_os_field_rows(conn) -> None:
        MariaDBBootstrapper.ensure_os_field_rows(conn, MariaDBFileManager)

    @staticmethod
    def _ensure_deployment_status_field_rows(conn) -> None:
        MariaDBBootstrapper.ensure_deployment_status_field_rows(conn, MariaDBFileManager)

    @staticmethod
    def _ensure_action_os_scope_rows(conn) -> None:
        MariaDBBootstrapper.ensure_action_os_scope_rows(conn, MariaDBFileManager)

    @staticmethod
    def _ensure_auth_rbac_rows(conn) -> None:
        MariaDBBootstrapper.ensure_auth_rbac_rows(conn)

    @staticmethod
    def _ensure_shared_list_rows(conn) -> None:
        MariaDBBootstrapper.ensure_shared_list_rows(conn)

    def _sync_custom_service_auth_modules(self, conn) -> None:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT code, label, is_active, sort_order
                FROM custom_services
                ORDER BY sort_order, label
                """
            )
            service_rows = cursor.fetchall()
        module_rows: list[tuple[str, str, str, int, int]] = []
        service_module_codes: set[str] = set()
        for service_code, label, is_active, sort_order in service_rows:
            normalized_service_code = str(service_code or "").strip().lower()
            if not normalized_service_code or self.is_reserved_system_entity_code(normalized_service_code):
                continue
            module_code = self._custom_service_module_code(normalized_service_code)
            service_module_codes.add(module_code)
            module_rows.append(
                (
                    module_code,
                    str(label or normalized_service_code).strip() or normalized_service_code,
                    self._custom_service_route_path(normalized_service_code),
                    1 if bool(is_active) else 0,
                    1000 + int(sort_order or 0),
                )
            )
        if module_rows:
            with conn.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT INTO auth_modules(code, label, route_path, is_active, sort_order)
                    VALUES (%s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        label=VALUES(label),
                        route_path=VALUES(route_path),
                        is_active=VALUES(is_active),
                        sort_order=VALUES(sort_order)
                    """,
                    module_rows,
                )
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT code, route_path
                FROM auth_modules
                WHERE code LIKE 'service_%' OR route_path LIKE '/#service=%'
                """
            )
            module_rows = [(str(code or ""), str(route_path or "")) for code, route_path in cursor.fetchall()]
        stale_service_codes = {
            code
            for code, _route_path in module_rows
            if code.startswith("service_") and code not in service_module_codes
        }
        # Legacy installations could have registered the same custom service
        # under an arbitrary auth-module code.  The route is the shared
        # contract: keep only its canonical service_<custom-code> module.
        canonical_modules_by_service = {
            str(service_code).removeprefix("service_"): str(service_code)
            for service_code in service_module_codes
        }
        expected_routes = {
            self._custom_service_route_path(service_code): module_code
            for service_code, module_code in canonical_modules_by_service.items()
        }
        stale_service_codes.update(
            code
            for code, route_path in module_rows
            if (route_path in expected_routes and code != expected_routes[route_path])
            or (code in canonical_modules_by_service and code != canonical_modules_by_service[code])
        )
        stale_service_codes = sorted(stale_service_codes)
        if stale_service_codes:
            placeholders = ",".join(["%s"] * len(stale_service_codes))
            with conn.cursor() as cursor:
                cursor.execute(
                    f"DELETE FROM auth_role_modules WHERE module_code IN ({placeholders})",
                    stale_service_codes,
                )
                cursor.execute(
                    f"DELETE FROM auth_modules WHERE code IN ({placeholders})",
                    stale_service_codes,
                )
        if service_module_codes:
            with conn.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT IGNORE INTO auth_role_modules(role_code, module_code)
                    VALUES ('admin', %s)
                    """,
                    [(code,) for code in sorted(service_module_codes)],
                )
                system_module_codes = [
                    self._custom_service_module_code(code)
                    for code in sorted(self.SYSTEM_CUSTOM_SERVICE_CODES)
                    if self._custom_service_module_code(code) in service_module_codes
                ]
                if system_module_codes:
                    cursor.executemany(
                        """
                        INSERT IGNORE INTO auth_role_modules(role_code, module_code)
                        VALUES ('technician', %s)
                        """,
                        [(code,) for code in system_module_codes],
                    )

    def read_devices_map(self) -> Dict[str, List[dict]]:
        return self._repo("devices").read_devices_map()

    def list_device_types(self) -> List[dict]:
        return self._repo("device_types").list_device_types()

    def list_type_fields(self, type_code: str) -> List[dict]:
        return self._repo("device_types").list_type_fields(type_code)

    def list_type_actions(self, type_code: str) -> List[dict]:
        return self._repo("device_types").list_type_actions(type_code)

    def save_device_type(
        self,
        *,
        code: str,
        label: str,
        template_code: str | None = None,
        monitoring_enabled: bool = True,
        config_backups_enabled: bool | None = None,
        rebuild_schema: bool = False,
    ) -> str:
        return self._repo("device_types").save_device_type(
            code=code,
            label=label,
            template_code=template_code,
            monitoring_enabled=monitoring_enabled,
            config_backups_enabled=config_backups_enabled,
            rebuild_schema=rebuild_schema,
        )

    def count_devices_by_type(self, code: str) -> int:
        return self._repo("device_types").count_devices_by_type(code)

    def delete_device_type(self, code: str, *, cascade_devices: bool = False) -> bool:
        return self._repo("device_types").delete_device_type(code, cascade_devices=cascade_devices)

    def replace_type_schema(
        self,
        *,
        type_code: str,
        fields: List[dict],
        actions: List[dict],
    ) -> None:
        self._repo("device_types").replace_type_schema(type_code=type_code, fields=fields, actions=actions)

    def record_status_log(
        self,
        *,
        dtype: str,
        device_id: str,
        device_name: str,
        old_status: str,
        new_status: str,
        event_kind: str = "status_change",
        details: str = "",
    ) -> None:
        self._repo("status_logs").record_status_log(
            dtype=dtype,
            device_id=device_id,
            device_name=device_name,
            old_status=old_status,
            new_status=new_status,
            event_kind=event_kind,
            details=details,
        )

    def list_status_logs(
        self,
        *,
        limit: int = 300,
        dtype: str | None = None,
        device_id: str | None = None,
    ) -> List[dict]:
        return self._repo("status_logs").list_status_logs(limit=limit, dtype=dtype, device_id=device_id)

    def delete_status_logs(
        self,
        *,
        dtype: str | None = None,
        device_id: str | None = None,
    ) -> int:
        return self._repo("status_logs").delete_status_logs(dtype=dtype, device_id=device_id)

    def count_status_logs(
        self,
        *,
        dtype: str | None = None,
        device_id: str | None = None,
    ) -> int:
        return self._repo("status_logs").count_status_logs(dtype=dtype, device_id=device_id)

    def upsert_config_file_version(
        self,
        *,
        file_path: str,
        device_type_label: str,
        device_name: str,
        filename: str,
        detail: str = "",
    ) -> None:
        self._repo("config_versions").upsert_config_file_version(
            file_path=file_path,
            device_type_label=device_type_label,
            device_name=device_name,
            filename=filename,
            detail=detail,
        )

    def list_config_file_versions(
        self,
        *,
        device_type_label: str,
        device_name: str,
    ) -> List[dict]:
        return self._repo("config_versions").list_config_file_versions(
            device_type_label=device_type_label,
            device_name=device_name,
        )

    def delete_config_file_version(self, *, file_path: str) -> int:
        return self._repo("config_versions").delete_config_file_version(file_path=file_path)

    def rename_config_file_version(self, *, old_file_path: str, new_file_path: str, new_filename: str) -> int:
        return self._repo("config_versions").rename_config_file_version(
            old_file_path=old_file_path,
            new_file_path=new_file_path,
            new_filename=new_filename,
        )

    def delete_config_file_versions_by_type_label(self, *, device_type_label: str) -> int:
        return self._repo("config_versions").delete_config_file_versions_by_type_label(
            device_type_label=device_type_label
        )

    def upsert_linked_file(
        self,
        *,
        file_id: str,
        owner_kind: str,
        owner_id: str,
        module_code: str,
        category: str,
        filename: str,
        stored_path: str,
        mime_type: str = "",
        size_bytes: int = 0,
        sha256: str = "",
        version_label: str = "",
        detail: str = "",
        metadata_json: str = "{}",
        sync_status: str = "local_only",
        sync_error: str = "",
        created_by: str = "",
        create_only: bool = False,
    ) -> dict:
        return self._repo("linked_files").upsert_linked_file(
            file_id=file_id,
            owner_kind=owner_kind,
            owner_id=owner_id,
            module_code=module_code,
            category=category,
            filename=filename,
            stored_path=stored_path,
            mime_type=mime_type,
            size_bytes=size_bytes,
            sha256=sha256,
            version_label=version_label,
            detail=detail,
            metadata_json=metadata_json,
            sync_status=sync_status,
            sync_error=sync_error,
            created_by=created_by,
            create_only=create_only,
        )

    def get_linked_file(self, *, file_id: str) -> dict | None:
        return self._repo("linked_files").get_linked_file(file_id=file_id)

    def get_linked_file_by_stored_path(self, *, stored_path: str) -> dict | None:
        return self._repo("linked_files").get_linked_file_by_stored_path(stored_path=stored_path)

    def list_linked_files_by_stored_path_prefix(
        self,
        *,
        stored_path: str,
        child_path_pattern: str,
        limit: int = 10000,
    ) -> List[dict]:
        return self._repo("linked_files").list_linked_files_by_stored_path_prefix(
            stored_path=stored_path,
            child_path_pattern=child_path_pattern,
            limit=limit,
        )

    def list_linked_files(
        self,
        *,
        owner_kind: str,
        owner_id: str,
        category: str = "",
        module_code: str = "",
        limit: int = 200,
    ) -> List[dict]:
        return self._repo("linked_files").list_linked_files(
            owner_kind=owner_kind,
            owner_id=owner_id,
            category=category,
            module_code=module_code,
            limit=limit,
        )

    def list_linked_files_for_owners(
        self,
        *,
        owner_kind: str,
        owner_ids: list[str],
        category: str = "",
        module_code: str = "",
        limit: int = 10000,
    ) -> List[dict]:
        return self._repo("linked_files").list_linked_files_for_owners(
            owner_kind=owner_kind,
            owner_ids=owner_ids,
            category=category,
            module_code=module_code,
            limit=limit,
        )

    def update_linked_file_sync_state(
        self,
        *,
        file_id: str,
        sync_status: str,
        sync_error: str = "",
    ) -> int:
        return self._repo("linked_files").update_linked_file_sync_state(
            file_id=file_id,
            sync_status=sync_status,
            sync_error=sync_error,
        )

    def list_linked_files_by_module_category(
        self,
        *,
        module_code: str,
        category: str,
        limit: int = 1000,
    ) -> List[dict]:
        return self._repo("linked_files").list_linked_files_by_module_category(
            module_code=module_code,
            category=category,
            limit=limit,
        )

    def delete_linked_file(self, *, file_id: str) -> int:
        return self._repo("linked_files").delete_linked_file(file_id=file_id)

    def upsert_storage_target(
        self,
        *,
        target_id: str,
        label: str,
        service_code: str,
        service_label: str,
        kind: str,
        remote_path: str,
        username: str = "",
        secret_ref: str = "",
        local_mount_path: str = "",
        auto_mount_enabled: bool = True,
        status: str = "configured",
        last_error: str = "",
    ) -> dict:
        return self._repo("storage_targets").upsert_storage_target(
            target_id=target_id,
            label=label,
            service_code=service_code,
            service_label=service_label,
            kind=kind,
            remote_path=remote_path,
            username=username,
            secret_ref=secret_ref,
            local_mount_path=local_mount_path,
            auto_mount_enabled=auto_mount_enabled,
            status=status,
            last_error=last_error,
        )

    def get_storage_target(self, *, target_id: str) -> dict | None:
        return self._repo("storage_targets").get_storage_target(target_id=target_id)

    def list_storage_targets(self, *, service_code: str = "", limit: int = 500) -> List[dict]:
        return self._repo("storage_targets").list_storage_targets(service_code=service_code, limit=limit)

    def update_storage_target_status(
        self,
        *,
        target_id: str,
        status: str,
        last_error: str = "",
    ) -> int:
        return self._repo("storage_targets").update_storage_target_status(
            target_id=target_id,
            status=status,
            last_error=last_error,
        )

    def delete_storage_target(self, *, target_id: str) -> int:
        return self._repo("storage_targets").delete_storage_target(target_id=target_id)

    @staticmethod
    def _normalize_sync_profile_source_kind(value: str) -> str:
        normalized = str(value or "").strip().lower()
        return normalized if normalized in {"active_directory"} else "active_directory"

    @staticmethod
    def _normalize_sync_profile_target_kind(value: str) -> str:
        normalized = str(value or "").strip().lower()
        aliases = {
            "user": "users",
            "utilisateur": "users",
            "utilisateurs": "users",
            "ou": "organizational_units",
            "ous": "organizational_units",
            "organizational_unit": "organizational_units",
            "organizational-units": "organizational_units",
        }
        normalized = aliases.get(normalized, normalized)
        return normalized if normalized in {"users", "organizational_units"} else "users"

    @classmethod
    def _normalize_sync_cache_target_kind(cls, value: str) -> str:
        """Keep every AD cache stream in its own persistent namespace.

        Sync profiles intentionally support only users and OUs.  Technical
        accounts are a system consumer, however, and must never fall back to
        the users cache: doing so overwrites the Agent inventory immediately
        after a successful principal-directory refresh.
        """
        normalized = str(value or "").strip().lower()
        return "technical_accounts" if normalized == "technical_accounts" else cls._normalize_sync_profile_target_kind(normalized)

    @staticmethod
    def _normalize_sync_profile_code(value: str, *, fallback_label: str = "") -> str:
        raw = str(value or fallback_label or "").strip().lower()
        normalized = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in raw)
        normalized = "_".join(part for part in normalized.split("_") if part)
        return normalized[:64] or f"sync_{uuid.uuid4().hex[:10]}"

    @staticmethod
    def _normalize_sync_profile_attributes(values: list | tuple | None, *, target_kind: str) -> list[str]:
        defaults = (
            ["ou", "distinguishedName", "name", "description", "managedBy"]
            if target_kind == "organizational_units"
            else ["sAMAccountName", "displayName", "mail", "proxyAddresses", "otherMailbox", "userPrincipalName", "department", "distinguishedName", "memberOf"]
        )
        ordered: list[str] = []
        seen: set[str] = set()
        for value in list(values or defaults):
            attribute = str(value or "").strip()
            if not attribute or attribute in seen:
                continue
            seen.add(attribute)
            ordered.append(attribute)
        return ordered or defaults

    @staticmethod
    def _sync_profile_from_row(row) -> dict:
        if not row:
            return {}
        try:
            selected_attributes = json.loads(row.get("selected_attributes_json") or "[]")
        except Exception:
            selected_attributes = []
        try:
            options = json.loads(row.get("options_json") or "{}")
        except Exception:
            options = {}
        target_kind = MariaDBFileManager._normalize_sync_profile_target_kind(row.get("target_kind") or "users")
        return {
            "id": str(row.get("id") or ""),
            "source_kind": MariaDBFileManager._normalize_sync_profile_source_kind(row.get("source_kind") or "active_directory"),
            "code": str(row.get("code") or ""),
            "label": str(row.get("label") or ""),
            "target_kind": target_kind,
            "search_base": str(row.get("search_base") or ""),
            "search_filter": str(row.get("search_filter") or ""),
            "selected_attributes": MariaDBFileManager._normalize_sync_profile_attributes(
                selected_attributes if isinstance(selected_attributes, list) else [],
                target_kind=target_kind,
            ),
            "options": options if isinstance(options, dict) else {},
            "is_active": bool(row.get("is_active")),
            "created_at": str(row.get("created_at") or ""),
            "updated_at": str(row.get("updated_at") or ""),
        }

    def list_sync_source_profiles(self, *, source_kind: str = "active_directory", target_kind: str = "") -> list[dict]:
        normalized_source = self._normalize_sync_profile_source_kind(source_kind)
        normalized_target = self._normalize_sync_profile_target_kind(target_kind) if target_kind else ""
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                if normalized_target:
                    cursor.execute(
                        """
                        SELECT *
                        FROM sync_source_profiles
                        WHERE source_kind = %s AND target_kind = %s
                        ORDER BY label, code
                        """,
                        (normalized_source, normalized_target),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT *
                        FROM sync_source_profiles
                        WHERE source_kind = %s
                        ORDER BY target_kind, label, code
                        """,
                        (normalized_source,),
                    )
                rows = cursor.fetchall() or []
        return [self._sync_profile_from_row(row) for row in rows]

    def get_sync_source_profile(self, *, profile_id: str = "", source_kind: str = "active_directory", code: str = "") -> dict | None:
        normalized_id = str(profile_id or "").strip()
        normalized_source = self._normalize_sync_profile_source_kind(source_kind)
        normalized_code = self._normalize_sync_profile_code(code) if code else ""
        if not normalized_id and not normalized_code:
            return None
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                if normalized_id:
                    cursor.execute("SELECT * FROM sync_source_profiles WHERE id = %s", (normalized_id,))
                else:
                    cursor.execute(
                        "SELECT * FROM sync_source_profiles WHERE source_kind = %s AND code = %s",
                        (normalized_source, normalized_code),
                    )
                row = cursor.fetchone()
        return self._sync_profile_from_row(row) if row else None

    def save_sync_source_profile(self, *, profile: dict) -> dict:
        target_kind = self._normalize_sync_profile_target_kind(str((profile or {}).get("target_kind") or "users"))
        source_kind = self._normalize_sync_profile_source_kind(str((profile or {}).get("source_kind") or "active_directory"))
        label = str((profile or {}).get("label") or "").strip() or ("Utilisateurs AD" if target_kind == "users" else "OU Active Directory")
        code = self._normalize_sync_profile_code(str((profile or {}).get("code") or ""), fallback_label=label)
        profile_id = str((profile or {}).get("id") or "").strip() or uuid.uuid4().hex
        search_base = str((profile or {}).get("search_base") or "").strip()
        search_filter = str((profile or {}).get("search_filter") or "").strip()
        if not search_filter:
            search_filter = "(objectClass=organizationalUnit)" if target_kind == "organizational_units" else "(&(objectCategory=person)(objectClass=user))"
        selected_attributes = self._normalize_sync_profile_attributes(
            (profile or {}).get("selected_attributes") if isinstance((profile or {}).get("selected_attributes"), list) else None,
            target_kind=target_kind,
        )
        options = (profile or {}).get("options")
        if not isinstance(options, dict):
            options = {}
        is_active = bool((profile or {}).get("is_active", True))
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO sync_source_profiles(
                        id, source_kind, code, label, target_kind, search_base, search_filter,
                        selected_attributes_json, options_json, is_active
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        code = VALUES(code),
                        label = VALUES(label),
                        target_kind = VALUES(target_kind),
                        search_base = VALUES(search_base),
                        search_filter = VALUES(search_filter),
                        selected_attributes_json = VALUES(selected_attributes_json),
                        options_json = VALUES(options_json),
                        is_active = VALUES(is_active),
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (
                        profile_id,
                        source_kind,
                        code,
                        label,
                        target_kind,
                        search_base,
                        search_filter,
                        json.dumps(selected_attributes, ensure_ascii=False),
                        json.dumps(options, ensure_ascii=False),
                        1 if is_active else 0,
                    ),
                )
                conn.commit()
        saved = self.get_sync_source_profile(profile_id=profile_id)
        return saved or {}

    def delete_sync_source_profile(self, *, profile_id: str) -> int:
        normalized_id = str(profile_id or "").strip()
        if not normalized_id:
            return 0
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("DELETE FROM sync_source_profiles WHERE id = %s", (normalized_id,))
                count = int(cursor.rowcount or 0)
                conn.commit()
        return count

    @staticmethod
    def _sync_cache_external_id(row: dict, *, target_kind: str) -> str:
        source_id = str((row or {}).get("__sync_source_id") or "").strip()
        for key in ("objectGUID", "objectGuid", "guid", "distinguishedName", "dn", "sAMAccountName", "ou", "name"):
            value = row.get(key) if isinstance(row, dict) else ""
            if isinstance(value, list):
                value = value[0] if value else ""
            value = str(value or "").strip()
            if value:
                # The historic directory used unprefixed identifiers before
                # multi-directory support.  Keep them stable: they are also
                # the identifiers used by the shared Agent relation graph.
                return f"{source_id}:{value}" if source_id and source_id != "primary" else value
        prefix = f"{source_id}:" if source_id and source_id != "primary" else ""
        return f"{prefix}{target_kind}:{uuid.uuid4().hex}"

    @staticmethod
    def _sync_cache_display_label(row: dict, *, target_kind: str) -> str:
        keys = (
            ("ou", "name", "description", "distinguishedName")
            if target_kind == "organizational_units"
            else ("displayName", "sAMAccountName", "userPrincipalName", "mail", "distinguishedName")
        )
        for key in keys:
            value = row.get(key) if isinstance(row, dict) else ""
            if isinstance(value, list):
                value = value[0] if value else ""
            value = str(value or "").strip()
            if value:
                return value
        return ""

    @staticmethod
    def _split_directory_dn(dn: str) -> list[str]:
        parts: list[str] = []
        current: list[str] = []
        escaped = False
        for char in str(dn or ""):
            if char == "\\" and not escaped:
                escaped = True
                current.append(char)
                continue
            if char == "," and not escaped:
                part = "".join(current).strip()
                if part:
                    parts.append(part)
                current = []
                escaped = False
                continue
            current.append(char)
            escaped = False
        part = "".join(current).strip()
        if part:
            parts.append(part)
        return parts

    @classmethod
    def _normalize_directory_dn(cls, dn: str) -> str:
        return ",".join(part.strip().lower() for part in cls._split_directory_dn(dn))

    @classmethod
    def _directory_ou_dns(cls, dn: str) -> list[str]:
        parts = cls._split_directory_dn(dn)
        output = []
        for index, part in enumerate(parts):
            if part.upper().startswith("OU="):
                value = ",".join(parts[index:])
                if value:
                    output.append(value)
        return output

    @classmethod
    def _directory_business_ou_dns(cls, dn: str) -> list[str]:
        parts = cls._split_directory_dn(dn)
        output = []
        for index, part in enumerate(parts):
            if not part.upper().startswith("OU="):
                continue
            ou_name = part.split("=", 1)[1].replace("\\,", ",").strip()
            if cls.normalize_directory_label(ou_name) in cls.TECHNICAL_ACTIVE_DIRECTORY_OU_NAMES:
                continue
            value = ",".join(parts[index:])
            if value:
                output.append(value)
        return output

    def replace_sync_source_cache_entries(
        self,
        *,
        source_kind: str = "active_directory",
        target_kind: str,
        entries: list[dict],
    ) -> int:
        normalized_source = self._normalize_sync_profile_source_kind(source_kind)
        normalized_target = self._normalize_sync_cache_target_kind(target_kind)
        rows = [entry for entry in list(entries or []) if isinstance(entry, dict)]
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM sync_source_cache_entries WHERE source_kind = %s AND target_kind = %s",
                    (normalized_source, normalized_target),
                )
                for row in rows:
                    external_id = self._sync_cache_external_id(row, target_kind=normalized_target)
                    display_label = self._sync_cache_display_label(row, target_kind=normalized_target)
                    cache_id = hashlib.sha1(f"{normalized_source}:{normalized_target}:{external_id}".encode("utf-8")).hexdigest()
                    cursor.execute(
                        """
                        INSERT INTO sync_source_cache_entries(
                            id, source_kind, target_kind, external_id, display_label, payload_json, synced_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                        """,
                        (
                            cache_id,
                            normalized_source,
                            normalized_target,
                            external_id,
                            display_label,
                            json.dumps(row, ensure_ascii=False, default=str),
                        ),
                    )
                conn.commit()
        return len(rows)

    def list_sync_source_cache_entries(
        self,
        *,
        source_kind: str = "active_directory",
        target_kind: str,
        limit: int | None = 200,
    ) -> list[dict]:
        normalized_source = self._normalize_sync_profile_source_kind(source_kind)
        normalized_target = self._normalize_sync_cache_target_kind(target_kind)
        normalized_limit = None if limit is None else max(1, min(5000, int(limit or 200)))
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                sql = """
                    SELECT *
                    FROM sync_source_cache_entries
                    WHERE source_kind = %s AND target_kind = %s
                    ORDER BY display_label, external_id
                    """
                params = (normalized_source, normalized_target)
                if normalized_limit is not None:
                    sql += " LIMIT %s"
                    params += (normalized_limit,)
                cursor.execute(sql, params)
                rows = cursor.fetchall() or []
        result: list[dict] = []
        for row in rows:
            try:
                payload = json.loads(row.get("payload_json") or "{}")
            except Exception:
                payload = {}
            result.append({
                "id": str(row.get("id") or ""),
                "source_kind": str(row.get("source_kind") or normalized_source),
                "target_kind": str(row.get("target_kind") or normalized_target),
                "external_id": str(row.get("external_id") or ""),
                "display_label": str(row.get("display_label") or ""),
                "payload": payload if isinstance(payload, dict) else {},
                "synced_at": str(row.get("synced_at") or ""),
            })
        return result

    def suppress_directory_service(self, *, record_id: str, reason: str = "") -> dict:
        """Persistently hide a synchronized OU and remove every ITOPS relation."""
        normalized_id = str(record_id or "").strip()
        if not normalized_id:
            raise ValueError("Service invalide.")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("""
                        CREATE TABLE IF NOT EXISTS directory_service_suppressions (
                            record_id VARCHAR(191) PRIMARY KEY,
                            reason TEXT NOT NULL,
                            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                    """)
                    cursor.execute("SELECT COUNT(*) FROM custom_service_relation_links WHERE source_record_id = %s OR target_record_id = %s", (normalized_id, normalized_id))
                    links = int((cursor.fetchone() or (0,))[0] or 0)
                    cursor.execute("DELETE FROM custom_service_relation_links WHERE source_record_id = %s OR target_record_id = %s", (normalized_id, normalized_id))
                    cursor.execute("INSERT INTO directory_service_suppressions(record_id, reason) VALUES (%s, %s) ON DUPLICATE KEY UPDATE reason=VALUES(reason)", (normalized_id, str(reason or "")))
                conn.commit()
        return {"removed_links": links}

    def is_directory_service_suppressed(self, *, record_id: str) -> bool:
        normalized_id = str(record_id or "").strip()
        if not normalized_id:
            return False
        try:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT 1 FROM directory_service_suppressions WHERE record_id = %s LIMIT 1", (normalized_id,))
                    return bool(cursor.fetchone())
        except Exception:
            return False

    def get_sync_source_cache_entry_by_external_id(
        self,
        *,
        source_kind: str = "active_directory",
        target_kind: str,
        external_id: str,
    ) -> dict | None:
        normalized_source = self._normalize_sync_profile_source_kind(source_kind)
        normalized_target = self._normalize_sync_cache_target_kind(target_kind)
        normalized_external_id = str(external_id or "").strip()
        if not normalized_external_id:
            return None
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT *
                    FROM sync_source_cache_entries
                    WHERE source_kind = %s AND target_kind = %s AND external_id = %s
                    LIMIT 1
                    """,
                    (normalized_source, normalized_target, normalized_external_id),
                )
                row = cursor.fetchone()
        if not row:
            return None
        try:
            payload = json.loads(row.get("payload_json") or "{}")
        except Exception:
            payload = {}
        return {
            "id": str(row.get("id") or ""),
            "source_kind": str(row.get("source_kind") or normalized_source),
            "target_kind": str(row.get("target_kind") or normalized_target),
            "external_id": str(row.get("external_id") or ""),
            "display_label": str(row.get("display_label") or ""),
            "payload": payload if isinstance(payload, dict) else {},
            "synced_at": str(row.get("synced_at") or ""),
        }

    def list_sync_source_cache_entries_by_external_ids(
        self,
        *,
        source_kind: str = "active_directory",
        target_kind: str,
        external_ids: list[str],
    ) -> list[dict]:
        normalized_source = self._normalize_sync_profile_source_kind(source_kind)
        normalized_target = self._normalize_sync_cache_target_kind(target_kind)
        ids = list(dict.fromkeys(str(item or "").strip() for item in list(external_ids or []) if str(item or "").strip()))
        if not ids:
            return []
        self._ensure_database()
        placeholders = ",".join(["%s"] * len(ids))
        with self._connect() as conn:
            with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                cursor.execute(
                    f"""
                    SELECT *
                    FROM sync_source_cache_entries
                    WHERE source_kind = %s AND target_kind = %s AND external_id IN ({placeholders})
                    """,
                    [normalized_source, normalized_target, *ids],
                )
                rows = cursor.fetchall() or []
        result: list[dict] = []
        for row in rows:
            try:
                payload = json.loads(row.get("payload_json") or "{}")
            except Exception:
                payload = {}
            result.append({
                "id": str(row.get("id") or ""),
                "source_kind": str(row.get("source_kind") or normalized_source),
                "target_kind": str(row.get("target_kind") or normalized_target),
                "external_id": str(row.get("external_id") or ""),
                "display_label": str(row.get("display_label") or ""),
                "payload": payload if isinstance(payload, dict) else {},
                "synced_at": str(row.get("synced_at") or ""),
            })
        return result

    @staticmethod
    def _ensure_agent_service_relation_id(cursor) -> int:
        cursor.execute(
            """
            SELECT id
            FROM custom_service_relations
            WHERE source_service_code = 'utilisateurs'
              AND target_service_code = 'services'
              AND direction = 'out'
            ORDER BY id
            LIMIT 1
            """
        )
        row = cursor.fetchone()
        if row and int(row[0] or 0) > 0:
            relation_id = int(row[0] or 0)
            cursor.execute(
                """
                UPDATE custom_service_relations
                SET verb = 'appartient a',
                    cardinality = 'many_to_many',
                    display_label = 'Agents / Services',
                    required = 0,
                    is_active = 1,
                    filter_candidates_by_shared_relation = 0,
                    show_indirect_relations = 0,
                    record_display_mode = 'standard',
                    assignment_resource_service_code = '',
                    unique_value_field_key = ''
                WHERE id = %s
                """,
                (relation_id,),
            )
            return relation_id
        cursor.execute(
            """
            INSERT INTO custom_service_relations(
                source_service_code, target_service_code, verb, cardinality, direction,
                display_label, required, is_active, source_x, source_y, target_x, target_y, sort_order
            )
            VALUES ('utilisateurs', 'services', 'appartient a', 'many_to_many', 'out',
                    'Agents / Services', 0, 1, 120, 180, 520, 180, 1)
            """
        )
        return int(cursor.lastrowid or 0)

    @staticmethod
    def _ensure_agent_email_relation_id(cursor) -> int:
        cursor.execute(
            """
            SELECT id
            FROM custom_service_relations
            WHERE source_service_code = 'utilisateurs'
              AND target_service_code = 'emails'
              AND direction = 'out'
            ORDER BY id
            LIMIT 1
            """
        )
        row = cursor.fetchone()
        if row and int(row[0] or 0) > 0:
            relation_id = int(row[0] or 0)
            cursor.execute(
                """
                UPDATE custom_service_relations
                SET verb = 'possede',
                    cardinality = 'many_to_many',
                    display_label = 'Agents / Emails',
                    required = 0,
                    is_active = 1,
                    show_indirect_relations = 1
                WHERE id = %s
                """,
                (relation_id,),
            )
            return relation_id
        cursor.execute(
            """
            INSERT INTO custom_service_relations(
                source_service_code, target_service_code, verb, cardinality, direction,
                display_label, required, is_active, show_indirect_relations,
                source_x, source_y, target_x, target_y, sort_order
            )
            VALUES ('utilisateurs', 'emails', 'possede', 'many_to_many', 'out',
                    'Agents / Emails', 0, 1, 1, 120, 360, 520, 360, 2)
            """
        )
        return int(cursor.lastrowid or 0)

    @staticmethod
    def _system_relation_id(cursor, *, source_service: str, target_service: str) -> int:
        cursor.execute(
            """
            SELECT id
            FROM custom_service_relations
            WHERE source_service_code = %s
              AND target_service_code = %s
              AND direction = 'out'
            ORDER BY id
            LIMIT 1
            """,
            (str(source_service or "").strip().lower(), str(target_service or "").strip().lower()),
        )
        row = cursor.fetchone()
        return int((row[0] if isinstance(row, tuple) else (row or {}).get("id")) or 0) if row else 0

    @staticmethod
    def _normalize_email_address(value: str) -> str:
        raw = str(value or "").strip().lower()
        match = re.search(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}", raw)
        return match.group(0) if match else ""

    @classmethod
    def _payload_email_addresses(cls, payload: dict) -> list[dict[str, str]]:
        output: list[dict[str, str]] = []
        seen: set[str] = set()

        def append_email(value: object, *, kind: str = "mail", primary: bool = False) -> None:
            address = cls._normalize_email_address(str(value or ""))
            if not address or address in seen:
                return
            seen.add(address)
            output.append({"address": address, "kind": kind, "primary": "1" if primary else ""})

        append_email(cls._payload_first_text(payload, "mail"), kind="mail", primary=True)
        proxy_values = payload.get("proxyAddresses") if isinstance(payload, dict) else []
        for item in proxy_values if isinstance(proxy_values, list) else [proxy_values]:
            raw = str(item or "").strip()
            prefix, _separator, value = raw.partition(":")
            append_email(value or raw, kind="proxy", primary=bool(value) and prefix == "SMTP")
        other_values = payload.get("otherMailbox") if isinstance(payload, dict) else []
        for item in other_values if isinstance(other_values, list) else [other_values]:
            append_email(item, kind="otherMailbox")
        return output

    @staticmethod
    def _email_record_id(address: str) -> str:
        return "email_" + hashlib.sha1(str(address or "").strip().lower().encode("utf-8")).hexdigest()

    @staticmethod
    def _normalize_email_identity_part(value: str) -> str:
        return (
            unicodedata.normalize("NFD", str(value or ""))
            .encode("ascii", "ignore")
            .decode("ascii")
            .strip()
            .lower()
        )

    @classmethod
    def _infer_email_account_type(cls, *, address: str, payload: dict, kind: str = "") -> str:
        local_part = str(address or "").split("@", 1)[0].strip().lower()
        normalized_local = cls._normalize_email_identity_part(local_part)
        compact_local = re.sub(r"[^a-z0-9]", "", normalized_local)
        technical_tokens = {
            "admin",
            "administrateur",
            "backup",
            "copieur",
            "scanner",
            "smtp",
            "support",
            "svc",
            "noreply",
            "no-reply",
        }
        generic_tokens = {
            "accueil",
            "contact",
            "courrier",
            "direction",
            "facturation",
            "info",
            "mairie",
            "rh",
            "secretariat",
            "urbanisme",
        }
        if any(token in normalized_local for token in technical_tokens):
            return "technique"
        if any(token in normalized_local for token in generic_tokens):
            return "generique"
        first = cls._normalize_email_identity_part(cls._payload_first_text(payload, "givenName"))
        last = cls._normalize_email_identity_part(cls._payload_first_text(payload, "sn"))
        if first and last:
            first_compact = re.sub(r"[^a-z0-9]", "", first)
            last_compact = re.sub(r"[^a-z0-9]", "", last)
            candidates = {
                f"{first}.{last}",
                f"{last}.{first}",
                f"{first[0]}.{last}",
                f"{last}.{first[0]}",
                f"{first_compact}{last_compact}",
                f"{last_compact}{first_compact}",
                f"{first_compact[:1]}{last_compact}",
                f"{last_compact}{first_compact[:1]}",
            }
            normalized_candidates = {
                cls._normalize_email_identity_part(candidate)
                for candidate in candidates
                if candidate
            }
            compact_candidates = {re.sub(r"[^a-z0-9]", "", candidate) for candidate in normalized_candidates}
            if normalized_local in normalized_candidates or compact_local in compact_candidates:
                return "nominatif"
        return "partage" if str(kind or "") in {"proxy", "otherMailbox"} else "generique"

    def sync_active_directory_email_accounts(self) -> dict:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                    cursor.execute(
                        """
                        SELECT external_id, display_label, payload_json
                        FROM sync_source_cache_entries
                        WHERE source_kind = 'active_directory'
                          AND target_kind = 'users'
                        """
                    )
                    user_rows = cursor.fetchall() or []
                    cursor.execute(
                        """
                        SELECT id, payload_json, sync_status
                        FROM custom_service_records
                        WHERE service_code = 'emails'
                        ORDER BY CASE WHEN COALESCE(sync_status, 'active') = 'trashed' THEN 1 ELSE 0 END,
                                 created_at, id
                        """
                    )
                    email_rows = cursor.fetchall() or []
                existing_by_address: dict[str, tuple[str, dict]] = {}
                for row in email_rows:
                    try:
                        values = json.loads(row.get("payload_json") or "{}")
                    except Exception:
                        values = {}
                    if not isinstance(values, dict):
                        values = {}
                    address = self._normalize_email_address(
                        self._payload_first_text(values, "address", "email", "mail", "device_login")
                    )
                    # A batched duplicate cleanup deliberately moves the extra
                    # AD rows to the trash.  They must never become the record
                    # selected by a later directory synchronization.
                    if address and str(row.get("sync_status") or "active") != "trashed" and address not in existing_by_address:
                        existing_by_address[address] = (str(row.get("id") or ""), values)
                records_by_agent: list[tuple[str, str, dict]] = []
                for row in user_rows:
                    agent_id = str(row.get("external_id") or "").strip()
                    if not agent_id:
                        continue
                    try:
                        payload = json.loads(row.get("payload_json") or "{}")
                    except Exception:
                        payload = {}
                    if not isinstance(payload, dict):
                        payload = {}
                    if str(payload.get("__sync_source_id") or "primary").strip() != "primary":
                        continue
                    for email_info in self._payload_email_addresses(payload):
                        address = str(email_info.get("address") or "").strip()
                        if not address:
                            continue
                        record_id, existing_values = existing_by_address.get(address, (self._email_record_id(address), {}))
                        values = dict(existing_values or {})
                        values.pop("account_login", None)
                        values["address"] = address
                        values.setdefault("alias", "")
                        if not str(values.get("type_compte") or "").strip():
                            values["type_compte"] = self._infer_email_account_type(
                                address=address,
                                payload=payload,
                                kind=str(email_info.get("kind") or ""),
                            )
                        values.setdefault("service_reference", "")
                        values.setdefault("status", "Actif")
                        values.setdefault("notes", "")
                        # Alias is an ITops-managed field.  A proxy address may
                        # identify the AD account type, but must not recreate a
                        # local alias cleared by a tabular import.
                        records_by_agent.append((agent_id, record_id, values))
                        existing_by_address[address] = (record_id, values)
                with conn.cursor() as cursor:
                    relation_id = self._ensure_agent_email_relation_id(cursor)
                    created = 0
                    updated = 0
                    links = 0
                    for agent_id, record_id, values in records_by_agent:
                        payload_json = json.dumps(values or {}, ensure_ascii=False)
                        cursor.execute(
                            """
                            SELECT COUNT(*)
                            FROM custom_service_records
                            WHERE id = %s AND service_code = 'emails'
                            """,
                            (record_id,),
                        )
                        exists = int((cursor.fetchone() or (0,))[0] or 0) > 0
                        if exists:
                            cursor.execute(
                                """
                                UPDATE custom_service_records
                                SET payload_json = %s,
                                    sync_source_kind = CASE WHEN sync_source_kind = '' THEN 'active_directory' ELSE sync_source_kind END,
                                    sync_target_kind = CASE WHEN sync_target_kind = '' THEN 'email_accounts' ELSE sync_target_kind END,
                                    sync_external_id = CASE WHEN sync_external_id = '' THEN %s ELSE sync_external_id END,
                                    sync_status = 'active',
                                    trashed_at = NULL,
                                    trash_reason = '',
                                    updated_at = CURRENT_TIMESTAMP
                                WHERE id = %s AND service_code = 'emails'
                                """,
                                (payload_json, str(values.get("address") or ""), record_id),
                            )
                            updated += 1
                        else:
                            cursor.execute(
                                """
                                INSERT INTO custom_service_records(
                                    id, service_code, payload_json,
                                    sync_source_kind, sync_target_kind, sync_external_id, sync_status, trashed_at, trash_reason,
                                    created_at, updated_at
                                )
                                VALUES (%s, 'emails', %s, 'active_directory', 'email_accounts', %s, 'active', NULL, '', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                                """,
                                (record_id, payload_json, str(values.get("address") or "")),
                            )
                            created += 1
                        cursor.execute(
                            """
                            INSERT INTO custom_service_relation_links(relation_id, source_record_id, target_record_id)
                            VALUES (%s, %s, %s)
                            ON DUPLICATE KEY UPDATE updated_at = CURRENT_TIMESTAMP
                            """,
                            (relation_id, agent_id, record_id),
                        )
                        links += 1
                conn.commit()
        return {
            "relation_id": relation_id,
            "agents": len({agent_id for agent_id, _record_id, _values in records_by_agent}),
            "emails": len({record_id for _agent_id, record_id, _values in records_by_agent}),
            "created": created,
            "updated": updated,
            "links": links,
        }

    def sync_active_directory_agent_service_links(self) -> dict:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                    cursor.execute(
                        """
                        SELECT external_id, payload_json
                        FROM sync_source_cache_entries
                        WHERE source_kind = 'active_directory'
                          AND target_kind = 'organizational_units'
                        """
                    )
                    service_rows = cursor.fetchall() or []
                    cursor.execute(
                        """
                        SELECT external_id, payload_json
                        FROM sync_source_cache_entries
                        WHERE source_kind = 'active_directory'
                          AND target_kind = 'users'
                        """
                    )
                    user_rows = cursor.fetchall() or []
                with conn.cursor() as cursor:
                    relation_id = self._ensure_agent_service_relation_id(cursor)
                    if not service_rows or not user_rows:
                        conn.commit()
                        return {
                            "relation_id": relation_id,
                            "agents": len(user_rows),
                            "links": 0,
                            "deleted": 0,
                            "inserted": 0,
                            "skipped": "missing_cache",
                        }
                    active_agent_ids, link_pairs = self._active_directory_agent_service_link_pairs(
                        service_rows,
                        user_rows,
                    )
                    deleted = 0
                    for agent_id, service_id in sorted(link_pairs):
                        cursor.execute(
                            """
                            DELETE FROM custom_service_relation_links
                            WHERE relation_id = %s
                              AND source_record_id = %s
                              AND target_record_id = %s
                            """,
                            (relation_id, agent_id, service_id),
                        )
                        deleted += int(cursor.rowcount or 0)
                    inserted = 0
                    for agent_id, service_id in sorted(link_pairs):
                        cursor.execute(
                            """
                            INSERT INTO custom_service_relation_links(relation_id, source_record_id, target_record_id)
                            VALUES (%s, %s, %s)
                            ON DUPLICATE KEY UPDATE updated_at = CURRENT_TIMESTAMP
                            """,
                            (relation_id, agent_id, service_id),
                        )
                        inserted += int(cursor.rowcount or 0)
                conn.commit()
        return {
            "relation_id": relation_id,
            "agents": len(active_agent_ids),
            "links": len(link_pairs),
            "deleted": deleted,
            "inserted": inserted,
        }

    @classmethod
    def _active_directory_agent_service_link_pairs(
        cls,
        service_rows: list[dict],
        user_rows: list[dict],
    ) -> tuple[list[str], set[tuple[str, str]]]:
        """Resolve Agent -> Service links within the directory that owns each DN.

        Active Directory DNs and object identifiers are not global.  Keeping
        the source identifier in this resolver is therefore an invariant: an
        Agent from one directory can never be linked to an OU of another one.
        """
        services_by_source_and_dn: dict[tuple[str, str], str] = {}
        for row in service_rows:
            try:
                payload = json.loads(row.get("payload_json") or "{}")
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                continue
            source_id = str(payload.get("__sync_source_id") or "primary").strip() or "primary"
            dn = cls._payload_first_text(payload, "distinguishedName", "dn")
            external_id = str(row.get("external_id") or "").strip()
            normalized_dn = cls._normalize_directory_dn(dn)
            if normalized_dn and external_id:
                services_by_source_and_dn[(source_id, normalized_dn)] = external_id

        link_pairs: set[tuple[str, str]] = set()
        active_agent_ids: list[str] = []
        for row in user_rows:
            agent_id = str(row.get("external_id") or "").strip()
            if not agent_id:
                continue
            active_agent_ids.append(agent_id)
            try:
                payload = json.loads(row.get("payload_json") or "{}")
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                continue
            source_id = str(payload.get("__sync_source_id") or "primary").strip() or "primary"
            agent_dn = cls._payload_first_text(payload, "distinguishedName", "dn")
            for service_dn in cls._directory_business_ou_dns(agent_dn):
                service_id = services_by_source_and_dn.get((source_id, cls._normalize_directory_dn(service_dn)))
                if service_id:
                    link_pairs.add((agent_id, service_id))
                    break
        return active_agent_ids, link_pairs

    def reset_active_directory_derived_data(
        self,
        *,
        delete_agent_service_links: bool = True,
        delete_agent_email_links: bool = True,
        delete_email_records: bool = True,
        delete_cache_entries: bool = True,
    ) -> dict:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                    cursor.execute(
                        """
                        SELECT external_id, payload_json
                        FROM sync_source_cache_entries
                        WHERE source_kind = 'active_directory'
                          AND target_kind = 'users'
                        """
                    )
                    user_rows = cursor.fetchall() or []
                    cursor.execute(
                        """
                        SELECT external_id, payload_json
                        FROM sync_source_cache_entries
                        WHERE source_kind = 'active_directory'
                          AND target_kind = 'organizational_units'
                        """
                    )
                    service_rows = cursor.fetchall() or []
                    cursor.execute(
                        """
                        SELECT id, payload_json, sync_source_kind, sync_target_kind
                        FROM custom_service_records
                        WHERE service_code = 'emails'
                        """
                    )
                    email_rows = cursor.fetchall() or []

                services_by_dn: dict[str, str] = {}
                for row in service_rows:
                    try:
                        payload = json.loads(row.get("payload_json") or "{}")
                    except Exception:
                        payload = {}
                    if not isinstance(payload, dict):
                        payload = {}
                    if str(payload.get("__sync_source_id") or "primary").strip() != "primary":
                        continue
                    dn = self._payload_first_text(payload, "distinguishedName", "dn")
                    service_id = str(row.get("external_id") or "").strip()
                    normalized_dn = self._normalize_directory_dn(dn)
                    if normalized_dn and service_id:
                        services_by_dn[normalized_dn] = service_id

                email_id_by_address: dict[str, str] = {}
                ad_email_record_ids: set[str] = set()
                for row in email_rows:
                    record_id = str(row.get("id") or "").strip()
                    if not record_id:
                        continue
                    try:
                        values = json.loads(row.get("payload_json") or "{}")
                    except Exception:
                        values = {}
                    if not isinstance(values, dict):
                        values = {}
                    address = self._normalize_email_address(
                        self._payload_first_text(values, "address", "email", "mail", "device_login", "alias")
                    )
                    if address:
                        email_id_by_address[address] = record_id
                    if (
                        str(row.get("sync_source_kind") or "").strip().lower() == "active_directory"
                        and str(row.get("sync_target_kind") or "").strip().lower() == "email_accounts"
                    ):
                        ad_email_record_ids.add(record_id)

                service_pairs: set[tuple[str, str]] = set()
                email_pairs: set[tuple[str, str]] = set()
                for row in user_rows:
                    agent_id = str(row.get("external_id") or "").strip()
                    if not agent_id:
                        continue
                    try:
                        payload = json.loads(row.get("payload_json") or "{}")
                    except Exception:
                        payload = {}
                    if not isinstance(payload, dict):
                        payload = {}
                    if str(payload.get("__sync_source_id") or "primary").strip() != "primary":
                        continue
                    for service_dn in self._directory_business_ou_dns(self._payload_first_text(payload, "distinguishedName", "dn")):
                        service_id = services_by_dn.get(self._normalize_directory_dn(service_dn))
                        if service_id:
                            service_pairs.add((agent_id, service_id))
                            break
                    for email_info in self._payload_email_addresses(payload):
                        address = self._normalize_email_address(str(email_info.get("address") or ""))
                        email_id = email_id_by_address.get(address)
                        if email_id:
                            email_pairs.add((agent_id, email_id))

                with conn.cursor() as cursor:
                    service_relation_id = self._system_relation_id(cursor, source_service="utilisateurs", target_service="services")
                    email_relation_id = self._system_relation_id(cursor, source_service="utilisateurs", target_service="emails")
                    deleted_service_links = 0
                    if delete_agent_service_links and service_relation_id:
                        for agent_id, service_id in sorted(service_pairs):
                            cursor.execute(
                                """
                                DELETE FROM custom_service_relation_links
                                WHERE relation_id = %s
                                  AND source_record_id = %s
                                  AND target_record_id = %s
                                """,
                                (service_relation_id, agent_id, service_id),
                            )
                            deleted_service_links += int(cursor.rowcount or 0)
                    deleted_email_links = 0
                    if delete_agent_email_links and email_relation_id:
                        for agent_id, email_id in sorted(email_pairs):
                            cursor.execute(
                                """
                                DELETE FROM custom_service_relation_links
                                WHERE relation_id = %s
                                  AND source_record_id = %s
                                  AND target_record_id = %s
                                """,
                                (email_relation_id, agent_id, email_id),
                            )
                            deleted_email_links += int(cursor.rowcount or 0)
                    deleted_email_records = 0
                    if delete_email_records and ad_email_record_ids:
                        for record_id in sorted(ad_email_record_ids):
                            cursor.execute(
                                """
                                DELETE FROM custom_service_relation_links
                                WHERE source_record_id = %s OR target_record_id = %s
                                """,
                                (record_id, record_id),
                            )
                            deleted_email_links += int(cursor.rowcount or 0)
                            cursor.execute(
                                """
                                DELETE FROM custom_service_records
                                WHERE service_code = 'emails'
                                  AND id = %s
                                  AND sync_source_kind = 'active_directory'
                                  AND sync_target_kind = 'email_accounts'
                                """,
                                (record_id,),
                            )
                            deleted_email_records += int(cursor.rowcount or 0)
                    deleted_cache_entries = 0
                    if delete_cache_entries:
                        cursor.execute(
                            """
                            DELETE FROM sync_source_cache_entries
                            WHERE source_kind = 'active_directory'
                              AND target_kind IN ('users', 'organizational_units')
                            """
                        )
                        deleted_cache_entries = int(cursor.rowcount or 0)
                conn.commit()
        return {
            "deleted_agent_service_links": deleted_service_links,
            "deleted_agent_email_links": deleted_email_links,
            "deleted_email_records": deleted_email_records,
            "deleted_cache_entries": deleted_cache_entries,
        }

    def latest_sync_source_cache_timestamp(self, *, source_kind: str = "active_directory", target_kind: str) -> str:
        normalized_source = self._normalize_sync_profile_source_kind(source_kind)
        normalized_target = self._normalize_sync_cache_target_kind(target_kind)
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT MAX(synced_at)
                    FROM sync_source_cache_entries
                    WHERE source_kind = %s AND target_kind = %s
                    """,
                    (normalized_source, normalized_target),
                )
                row = cursor.fetchone()
        return str((row or [""])[0] or "")

    def latest_custom_service_record_sync_timestamp(
        self,
        *,
        service_code: str,
        source_kind: str = "active_directory",
        target_kind: str = "",
    ) -> str:
        normalized_code = str(service_code or "").strip().lower()
        normalized_source = str(source_kind or "").strip().lower()
        normalized_target = str(target_kind or "").strip().lower()
        if not normalized_code:
            return ""
        clauses = ["service_code = %s", "sync_source_kind = %s"]
        params: list[object] = [normalized_code, normalized_source]
        if normalized_target:
            clauses.append("sync_target_kind = %s")
            params.append(normalized_target)
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    f"""
                    SELECT MAX(updated_at)
                    FROM custom_service_records
                    WHERE {' AND '.join(clauses)}
                    """,
                    params,
                )
                row = cursor.fetchone()
        return str((row or [""])[0] or "")

    def patch_device_custom_data(self, dtype, device_id, original, changes):
        return self._repo("devices").patch_custom_data(dtype, device_id, original, changes)

    def upsert_device(self, *, dtype: str, item: dict) -> None:
        self._repo("devices").upsert_device(dtype=dtype, item=item)

    def delete_device(self, *, device_id: str) -> int:
        return self._repo("devices").delete_device(device_id=device_id)

    def set_device_notify(self, *, device_id: str, notify: bool) -> int:
        return self._repo("devices").set_device_notify(device_id=device_id, notify=notify)

    def purge_device_credentials_by_type(self, *, dtype: str) -> int:
        return self._repo("devices").purge_device_credentials_by_type(dtype=dtype)

    def clear_device_password(self, *, device_id: str) -> int:
        return self._repo("devices").clear_device_password(device_id=device_id)

    def clear_switch_legacy_credentials(self, *, device_id: str) -> None:
        self._repo("devices").clear_switch_legacy_credentials(device_id=device_id)

    def write_devices_map(self, data: Dict[str, List[dict]]) -> None:
        self._repo("devices").write_devices_map(data)
        total = sum(len(items) for items in data.values())
        log_with_timestamp(f"Ecriture MariaDB reussie ({total} equipements).", level="DEBUG")

    def save_auth_session(self, *, token: str, subject: str, created_at: str, expires_at: str) -> None:
        self._repo("auth_sessions").save_auth_session(
            token=token,
            subject=subject,
            created_at=created_at,
            expires_at=expires_at,
        )

    def get_auth_session(self, *, token: str) -> dict | None:
        return self._repo("auth_sessions").get_auth_session(token=token)

    def delete_auth_session(self, *, token: str) -> int:
        return self._repo("auth_sessions").delete_auth_session(token=token)

    def delete_all_auth_sessions(self) -> int:
        return self._repo("auth_sessions").delete_all_auth_sessions()

    def delete_expired_auth_sessions(self, *, now_iso: str) -> int:
        return self._repo("auth_sessions").delete_expired_auth_sessions(now_iso=now_iso)

    def list_subject_modules(self, *, subject: str) -> List[dict]:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT
                            m.code,
                            m.label,
                            m.route_path,
                            m.is_active,
                            COALESCE(cs.is_technical, 0) AS is_technical,
                            COALESCE(cs.icon, '') AS icon,
                            COALESCE(cs.color, '') AS color,
                            COALESCE(cs.treeview_config, '') AS treeview_config,
                            COALESCE(cs.code, '') AS custom_service_code,
                            COALESCE(cs.owner_subject, '') AS owner_subject
                        FROM auth_modules m
                        LEFT JOIN custom_services cs
                          ON m.route_path = CONCAT('/#service=', cs.code)
                          OR m.code = CONCAT('service_', cs.code)
                        ORDER BY m.sort_order, m.label
                        """,
                    )
                    rows = cursor.fetchall()
                    cursor.execute(
                        """
                        SELECT rm.module_code, rm.permissions_json
                        FROM auth_users u
                        JOIN auth_user_roles ur ON ur.subject = u.subject
                        JOIN auth_role_modules rm ON rm.role_code = ur.role_code
                        WHERE u.subject = %s AND u.is_active = 1
                        """,
                        (str(subject or "").strip(),),
                    )
                    permission_rows = cursor.fetchall()
                    cursor.execute(
                        """
                        SELECT u.is_active, EXISTS (
                            SELECT 1 FROM auth_user_roles ur
                            WHERE ur.subject = u.subject AND ur.role_code = 'admin'
                        )
                        FROM auth_users u WHERE u.subject = %s
                        """,
                        (str(subject or "").strip(),),
                    )
                    user_state = cursor.fetchone() or (0, 0)
        permissions_by_module: dict[str, set[str]] = {}
        for module_code, raw_permissions in permission_rows:
            permissions_by_module.setdefault(str(module_code or "").strip().lower(), set()).update(
                decode_module_permissions(raw_permissions)
            )
        hidden_codes = self.HIDDEN_AUTH_MODULE_CODES
        user_active, is_admin = bool(user_state[0]), bool(user_state[1])
        normalized_subject = str(subject or "").strip().lower()
        output = []
        for code, label, route_path, is_active, is_technical, icon, color, treeview_config, service_code, owner_subject in rows:
            if str(code or "").strip().lower() in hidden_codes:
                continue
            is_owner = bool(
                service_code and not self.is_system_custom_service_code(str(service_code))
                and str(owner_subject or "").strip().lower() == normalized_subject
            )
            permissions = effective_module_permissions(
                permissions_by_module.get(str(code or "").strip().lower(), ()),
                is_owner=is_owner, is_admin=is_admin,
            ) if user_active and bool(is_active) else []
            output.append({
                "code": str(code),
                "label": str(label),
                "route_path": str(route_path),
                "is_active": bool(is_active),
                "is_technical": bool(is_technical) or str(code).strip().lower() in self.TECHNICAL_SYSTEM_MODULE_CODES,
                "icon": str(icon or ""),
                "color": str(color or ""),
                "treeview_config": str(treeview_config or ""),
                "granted": "read" in permissions,
                "is_owner": is_owner and user_active,
                "permissions": permissions,
            })
        return output

    def subject_has_module(self, *, subject: str, module_code: str) -> bool:
        return self.subject_has_module_permission(subject=subject, module_code=module_code, permission="read")

    def subject_has_module_permission(self, *, subject: str, module_code: str, permission: str) -> bool:
        return str(permission or "").strip().lower() in self.subject_effective_module_permissions(
            subject=subject, module_code=module_code,
        )

    def subject_effective_module_permissions(self, *, subject: str, module_code: str) -> list[str]:
        normalized_subject = str(subject or "").strip().lower()
        normalized_module = str(module_code or "").strip().lower()
        role_permissions = {
            permission
            for values in self.subject_module_grants(subject=normalized_subject, module_code=normalized_module).values()
            for permission in values
        }
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT cs.code, cs.owner_subject,
                               EXISTS (SELECT 1 FROM auth_user_roles ur
                                       WHERE ur.subject = u.subject AND ur.role_code = 'admin')
                        FROM auth_users u
                        JOIN auth_modules m ON m.code = %s AND m.is_active = 1
                        LEFT JOIN custom_services cs ON m.route_path = CONCAT('/#service=', cs.code)
                        WHERE u.subject = %s AND u.is_active = 1
                        """,
                        (normalized_module, normalized_subject),
                    )
                    row = cursor.fetchone()
        if row is None:
            return []
        service_code, owner_subject, is_admin = row
        is_owner = bool(
            service_code and not self.is_system_custom_service_code(str(service_code))
            and str(owner_subject or "").strip().lower() == normalized_subject
        )
        return effective_module_permissions(role_permissions, is_owner=is_owner, is_admin=bool(is_admin))

    def terminal_config(self, *, dtype, device_id, update=None, trust_only=False, personal=False):
        from monitoring.repositories.mariadb_ssh_repository import (
            read_terminal_config, write_terminal_config, write_host_trust, write_personal_roles,
        )

        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            target = dict(dtype=dtype, device_id=device_id)
            current = read_terminal_config(cursor, **target, lock=update is not None)
            if update is not None:
                try:
                    values = update(current)
                    writer = write_personal_roles if personal else write_host_trust if trust_only else write_terminal_config
                    writer(cursor, **target, current=current, values=values)
                    if personal:
                        queue_key_removals(cursor)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
            return current

    def ssh_enrollment_devices(self):
        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT device_id FROM ssh_personal_keys WHERE login='itops-enroll'")
            return {row[0] for row in cursor.fetchall()}

    def ssh_enrollment_status(self):
        from monitoring.repositories.mariadb_ssh_repository import policy_inventory

        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            return policy_inventory(cursor, enrollment_only=True)["devices"]

    def ssh_policies(self, update=None):
        from monitoring.repositories.mariadb_ssh_repository import policy_inventory

        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            try:
                state = policy_inventory(cursor, update)
                if update:
                    queue_key_removals(cursor)
                    conn.commit()
                return state
            except Exception:
                conn.rollback()
                raise

    def ssh_personal_subjects(self, **target):
        from monitoring.repositories.mariadb_ssh_repository import personal_subjects

        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            return personal_subjects(cursor, **target)

    def save_ssh_linux_profile(self, subject, target, binding, su_path, root_keys=False):
        from monitoring.repositories.mariadb_ssh_repository import resolve_binding

        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            device_id = target["device_id"]
            cursor.execute("SELECT enabled FROM ssh_hosts WHERE device_id=%s FOR UPDATE", (device_id,))
            if not (cursor.fetchone() or [False])[0] or resolve_binding(cursor, subject=subject, **target) != binding:
                raise PermissionError
            cursor.execute("DELETE FROM ssh_key_managers WHERE device_id=%s", (device_id,))
            if root_keys or not su_path:
                cursor.execute("INSERT INTO ssh_key_managers (device_id,key_id,host_key,root_keys) VALUES (%s,%s,%s,%s)",
                               (device_id, binding.key_id, binding.host_key, int(root_keys)))
            cursor.execute("DELETE FROM ssh_linux_profiles WHERE device_id=%s", (device_id,))
            if su_path:
                cursor.execute("INSERT INTO ssh_linux_profiles (device_id,key_id,su_path) VALUES (%s,%s,%s)",
                               (device_id, binding.key_id, su_path))
            conn.commit()

    def ssh_withdrawal(self, target, action=None, check=None):
        from monitoring.repositories.mariadb_ssh_repository import withdrawal_snapshot, withdrawal_step
        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            if not action:
                return withdrawal_snapshot(cursor, **target)
            withdrawal_step(cursor, target, action, check)
            conn.commit()

    def pending_ssh_key_removals(self):
        from monitoring.repositories.mariadb_ssh_repository import pending_key_removals
        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            queue_key_removals(cursor)
            jobs = pending_key_removals(cursor)
            conn.commit()
            return jobs

    def finish_ssh_key_removal(self, key_id, remote_done):
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            if remote_done:
                cursor.execute("DELETE FROM ssh_key_removals WHERE key_id=%s AND vault_done=1", (key_id,))
            else:
                cursor.execute("UPDATE ssh_key_removals SET vault_done=1 WHERE key_id=%s", (key_id,))
            conn.commit()

    def ssh_personal_key(self, device_id, login, create):
        from monitoring.repositories.mariadb_ssh_repository import personal_key

        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            cursor.execute("SELECT enabled FROM ssh_hosts WHERE device_id=%s FOR UPDATE", (device_id,))
            if not (cursor.fetchone() or [False])[0]:
                raise PermissionError
            record = personal_key(cursor, device_id, login, create)
            conn.commit()
            return record

    def ssh_inventory(self, *, dtype=None, device_id=None, change=None, check=None):
        from monitoring.repositories.mariadb_ssh_repository import (
            account_inventory, apply_account_change, read_terminal_config,
        )
        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            if change is None:
                return account_inventory(cursor, dtype, device_id)
            try:
                host = read_terminal_config(cursor, dtype=dtype, device_id=device_id, lock=True)
                rows = account_inventory(cursor, dtype, device_id, lock=True)
                account = check(rows)
                if change["action"] != "password":
                    apply_account_change(cursor, account, change, host["eligible_roles"])
                if "persist_credentials" in change:
                    change["persist_credentials"]()
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def resolve_ssh_binding(self, *, subject: str, dtype: str, device_id: str):
        from monitoring.repositories.mariadb_ssh_repository import resolve_binding

        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            return resolve_binding(cursor, subject=subject, dtype=dtype, device_id=device_id)

    def subject_module_grants(self, *, subject: str, module_code: str) -> dict[str, list[str]]:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT ur.role_code, rm.permissions_json
                        FROM auth_users u
                        JOIN auth_user_roles ur ON ur.subject = u.subject
                        JOIN auth_role_modules rm ON rm.role_code = ur.role_code
                        JOIN auth_modules m ON m.code = rm.module_code
                        WHERE u.subject = %s
                          AND u.is_active = 1
                          AND m.code = %s
                          AND m.is_active = 1
                        """,
                        (str(subject or "").strip(), str(module_code or "").strip()),
                    )
                    rows = cursor.fetchall()
        grants = {}
        for role_code, raw_permissions in rows:
            grants[str(role_code or "").strip().lower()] = decode_module_permissions(raw_permissions)
        return grants

    def list_module_followup_subjects(self, *, module_code: str) -> list[str]:
        """Explicit subscriptions only, from active users and an active module."""
        self._ensure_database()
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            cursor.execute(
                """SELECT u.subject, rm.permissions_json
                   FROM auth_users u
                   JOIN auth_user_roles ur ON ur.subject = u.subject
                   JOIN auth_role_modules rm ON rm.role_code = ur.role_code
                   JOIN auth_modules m ON m.code = rm.module_code
                   WHERE u.is_active = 1 AND m.is_active = 1 AND m.code = %s
                   ORDER BY u.subject""",
                (str(module_code or "").strip().lower(),),
            )
            subjects = {
                str(subject).strip().lower()
                for subject, raw in cursor.fetchall()
                if FOLLOWUP_NOTIFICATION_PERMISSION in decode_module_permissions(raw)
            }
        return sorted(subjects)

    def list_directory_notification_contacts(self) -> list[dict]:
        """Canonical active Agent contacts, shared by module notification routing."""
        contacts = []
        for entry in self.list_sync_source_cache_entries(source_kind="active_directory", target_kind="users", limit=None):
            record = self._system_relation_record_from_entry(service_code="utilisateurs", entry=entry)
            values = (record or {}).get("values") or {}
            if values.get("status") == "Actif":
                contacts.append({
                    "identifiers": [values.get("login"), self._payload_first_text(entry.get("payload") or {}, "userPrincipalName")],
                    "email": values.get("mail"),
                })
        contacts.extend({"identifiers": [user.get("login")], "email": user.get("email")}
                        for user in self.list_manual_directory_users() if user.get("status") == "Actif")
        return contacts

    def subject_has_auth_role(self, *, subject: str, role_code: str) -> bool:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """SELECT 1 FROM auth_users u
                           JOIN auth_user_roles ur ON ur.subject = u.subject
                           WHERE u.subject = %s AND u.is_active = 1 AND ur.role_code = %s LIMIT 1""",
                        (str(subject or "").strip().lower(), str(role_code or "").strip().lower()),
                    )
                    return cursor.fetchone() is not None

    def get_auth_user(self, *, subject: str) -> dict | None:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT subject, label, is_active, password_hash, must_change_password
                        FROM auth_users
                        WHERE subject = %s
                        """,
                        (str(subject or "").strip().lower(),),
                    )
                    row = cursor.fetchone()
        if row is None:
            return None
        return {
            "subject": str(row[0]),
            "label": str(row[1]),
            "is_active": bool(row[2]),
            "password_hash": str(row[3] or ""),
            "must_change_password": bool(row[4]),
        }

    def upsert_auth_user(
        self,
        *,
        subject: str,
        label: str,
        password_hash: str,
        must_change_password: bool,
        is_active: bool = True,
    ) -> None:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO auth_users(subject, label, is_active, password_hash, must_change_password)
                        VALUES (%s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            label=VALUES(label),
                            is_active=VALUES(is_active),
                            password_hash=VALUES(password_hash),
                            must_change_password=VALUES(must_change_password)
                        """,
                        (
                            str(subject or "").strip().lower(),
                            str(label or "").strip(),
                            1 if bool(is_active) else 0,
                            str(password_hash or "").strip(),
                            1 if bool(must_change_password) else 0,
                        ),
                    )
                    if not is_active:
                        queue_key_removals(cursor)
                conn.commit()

    def set_auth_user_password(self, *, subject: str, password_hash: str, must_change_password: bool) -> None:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        UPDATE auth_users
                        SET password_hash = %s, must_change_password = %s
                        WHERE subject = %s
                        """,
                        (
                            str(password_hash or "").strip(),
                            1 if bool(must_change_password) else 0,
                            str(subject or "").strip().lower(),
                        ),
                    )
                conn.commit()

    def list_auth_modules(self) -> List[dict]:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT code, label, route_path, is_active, sort_order
                        FROM auth_modules
                        ORDER BY sort_order, label
                        """
                    )
                    rows = cursor.fetchall()
        hidden_codes = self.HIDDEN_AUTH_MODULE_CODES
        return [
            {
                "code": str(code),
                "label": str(label),
                "route_path": str(route_path),
                "is_active": bool(is_active),
                "sort_order": int(sort_order or 0),
                "is_technical": str(code).strip().lower() in self.TECHNICAL_SYSTEM_MODULE_CODES,
            }
            for code, label, route_path, is_active, sort_order in rows
            if str(code or "").strip().lower() not in hidden_codes
        ]

    def set_auth_module_active(self, *, code: str, is_active: bool) -> dict | None:
        normalized_code = str(code or "").strip().lower()
        if not normalized_code or normalized_code in self.HIDDEN_AUTH_MODULE_CODES:
            return None
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        UPDATE auth_modules
                        SET is_active = %s
                        WHERE code = %s
                        """,
                        (1 if bool(is_active) else 0, normalized_code),
                    )
                    updated = int(cursor.rowcount or 0)
                conn.commit()
        if updated <= 0:
            return None
        return next((row for row in self.list_auth_modules() if str(row.get("code") or "").strip().lower() == normalized_code), None)

    def custom_service_dependency_group(self, *, code: str) -> list[str]:
        """Return optional custom services connected to ``code`` by a live relation."""
        root = str(code or "").strip().lower()
        if not root or self.is_system_custom_service_code(root) or self.is_custom_service_sync_managed(code=root):
            return []
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT code FROM custom_services")
                    services = {str(row[0] or "").strip().lower() for row in cursor.fetchall()}
                    if root not in services:
                        return []
                    cursor.execute("SELECT source_service_code, target_service_code FROM custom_service_relations WHERE is_active = 1")
                    protected = {item for item in services if self.is_custom_service_sync_managed(code=item)}
                    graph: dict[str, set[str]] = {
                        item: set()
                        for item in services - protected
                        if not self.is_system_custom_service_code(item)
                    }
                    for source, target in cursor.fetchall():
                        left, right = str(source or "").strip().lower(), str(target or "").strip().lower()
                        if left in graph and right in graph and not self.is_system_custom_service_code(left) and not self.is_system_custom_service_code(right):
                            graph[left].add(right)
                            graph[right].add(left)
                    group, pending = set(), [root]
                    while pending:
                        current = pending.pop()
                        if current in group:
                            continue
                        group.add(current)
                        pending.extend(graph.get(current, set()) - group)
        return sorted(group)

    def deactivate_custom_service_dependency_group(self, *, code: str) -> list[str]:
        """Disable the connected custom-service relation group atomically."""
        codes = self.custom_service_dependency_group(code=code)
        if not codes:
            return []
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    placeholders = ", ".join(["%s"] * len(codes))
                    cursor.execute(f"UPDATE custom_services SET is_active = 0 WHERE code IN ({placeholders})", codes)
                    self._sync_custom_service_auth_modules(conn)
                conn.commit()
        return codes

    def is_custom_service_sync_managed(self, *, code: str) -> bool:
        normalized = str(code or "").strip().lower()
        if not normalized:
            return False
        for profile in self.list_sync_source_profiles():
            options = dict(profile.get("options") or {})
            candidates = {
                str(options.get("module_code") or "").strip().lower(),
                str(options.get("source_module_code") or "").strip().lower(),
                str(options.get("relation_source_module") or "").strip().lower(),
                str(options.get("destination_module") or "").removeprefix("service:").strip().lower(),
            }
            if normalized in candidates and bool(profile.get("is_active", True)):
                return True
        return False

    def list_auth_roles(self) -> List[dict]:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT code, label, is_system, sort_order, navigation_entities_json
                        FROM auth_roles
                        ORDER BY sort_order, label
                        """
                    )
                    role_rows = cursor.fetchall()
                    cursor.execute(
                        """
                        SELECT role_code, module_code, permissions_json
                        FROM auth_role_modules
                        """
                    )
                    module_rows = cursor.fetchall()
        module_map: dict[str, list[str]] = {}
        permission_map: dict[str, dict[str, list[str]]] = {}
        for role_code, module_code, raw_permissions in module_rows:
            key = str(role_code)
            module_map.setdefault(key, []).append(str(module_code))
            permission_map.setdefault(key, {})[str(module_code)] = decode_module_permissions(raw_permissions)
        hidden_codes = self.HIDDEN_AUTH_MODULE_CODES
        return [
            {
                "code": str(role_code),
                "label": str(label),
                "is_system": bool(is_system),
                "sort_order": int(sort_order or 0),
                "navigation_entity_codes": decode_role_entities(navigation_entities_json),
                "module_codes": sorted(
                    module_code
                    for module_code in module_map.get(str(role_code), [])
                    if str(module_code or "").strip().lower() not in hidden_codes
                ),
                "module_permissions": {
                    module_code: permission_map.get(str(role_code), {}).get(module_code, list(MODULE_ACCESS_PERMISSION_CODES))
                    for module_code in sorted(module_map.get(str(role_code), []))
                    if str(module_code or "").strip().lower() not in hidden_codes
                },
            }
            for role_code, label, is_system, sort_order, navigation_entities_json in role_rows
        ]

    def save_auth_role(self, *, code: str, label: str, module_codes: List[str], module_permissions: dict | None = None, is_system: bool = False, sort_order: int = 0, navigation_entity_codes=...) -> None:
        normalized_code = str(code or "").strip().lower()
        hidden_codes = self.HIDDEN_AUTH_MODULE_CODES
        normalized_modules = sorted(
            {
                str(item or "").strip().lower()
                for item in (module_codes or [])
                if str(item or "").strip() and str(item or "").strip().lower() not in hidden_codes
            }
        )
        requested_permissions = module_permissions if isinstance(module_permissions, dict) else {}
        normalized_permissions = {
            module_code: normalize_module_permissions(requested_permissions.get(module_code), legacy_grant=module_code not in requested_permissions)
            for module_code in normalized_modules
        }
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO auth_roles(code, label, is_system, sort_order)
                        VALUES (%s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            label=VALUES(label),
                            is_system=VALUES(is_system),
                            sort_order=VALUES(sort_order)
                        """,
                        (normalized_code, str(label or "").strip(), 1 if bool(is_system) else 0, int(sort_order or 0)),
                    )
                    cursor.execute("DELETE FROM auth_role_modules WHERE role_code = %s", (normalized_code,))
                    if normalized_modules:
                        cursor.executemany(
                            """
                            INSERT INTO auth_role_modules(role_code, module_code, permissions_json)
                            VALUES (%s, %s, %s)
                            """,
                            [(normalized_code, module_code, json.dumps(normalized_permissions[module_code])) for module_code in normalized_modules],
                        )
                    if navigation_entity_codes is not ...:
                        cursor.execute("UPDATE auth_roles SET navigation_entities_json=%s WHERE code=%s",
                                       (None if navigation_entity_codes is None else json.dumps(navigation_entity_codes), normalized_code))
                    queue_key_removals(cursor)
                conn.commit()

    def subject_navigation_entity_codes(self, *, subject: str) -> list[str] | None:
        self._ensure_database()
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute("""SELECT r.navigation_entities_json FROM auth_users u
                JOIN auth_user_roles ur ON ur.subject=u.subject
                JOIN auth_roles r ON r.code=ur.role_code
                WHERE u.subject=%s AND u.is_active=1""", (str(subject or "").strip().lower(),))
            selections = [decode_role_entities(row[0]) for row in cursor.fetchall()]
        return combine_role_entities(selections)

    def list_auth_users(self) -> List[dict]:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT subject, label, is_active, must_change_password
                        FROM auth_users
                        ORDER BY subject
                        """
                    )
                    user_rows = cursor.fetchall()
                    cursor.execute(
                        """
                        SELECT subject, role_code
                        FROM auth_user_roles
                        """
                    )
                    role_rows = cursor.fetchall()
        role_map: dict[str, list[str]] = {}
        for subject, role_code in role_rows:
            key = str(subject)
            role_map.setdefault(key, []).append(str(role_code))
        return [
            {
                "subject": str(subject),
                "label": str(label),
                "is_active": bool(is_active),
                "must_change_password": bool(must_change_password),
                "role_codes": sorted(role_map.get(str(subject), [])),
            }
            for subject, label, is_active, must_change_password in user_rows
        ]

    def set_auth_user_roles(self, *, subject: str, role_codes: List[str]) -> None:
        normalized_subject = str(subject or "").strip().lower()
        raw_roles = [str(item or "").strip().lower() for item in (role_codes or []) if str(item or "").strip()]
        chosen_role = raw_roles[0] if raw_roles else ""
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    if chosen_role:
                        cursor.execute("SELECT 1 FROM auth_roles WHERE code = %s LIMIT 1", (chosen_role,))
                        if cursor.fetchone() is None:
                            raise ValueError(f"Role introuvable: {chosen_role}")
                    cursor.execute("DELETE FROM auth_user_roles WHERE subject = %s", (normalized_subject,))
                    if chosen_role:
                        cursor.execute(
                            """
                            INSERT IGNORE INTO auth_user_roles(subject, role_code)
                            VALUES (%s, %s)
                            """,
                            (normalized_subject, chosen_role),
                        )
                    queue_key_removals(cursor)
                conn.commit()

    def delete_auth_role(self, *, code: str) -> int:
        normalized_code = str(code or "").strip().lower()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("DELETE FROM auth_roles WHERE code = %s", (normalized_code,))
                    deleted = int(cursor.rowcount or 0)
                    queue_key_removals(cursor)
                conn.commit()
                return deleted

    def delete_auth_user(self, *, subject: str) -> int:
        normalized_subject = str(subject or "").strip().lower()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("DELETE FROM auth_users WHERE subject = %s", (normalized_subject,))
                    deleted = int(cursor.rowcount or 0)
                    queue_key_removals(cursor)
                conn.commit()
                return deleted

    @staticmethod
    def _decode_json_map(raw: object) -> dict[str, str]:
        try:
            parsed = json.loads(str(raw or "{}"))
        except json.JSONDecodeError:
            parsed = {}
        if not isinstance(parsed, dict):
            return {}
        return {str(key): str(value or "") for key, value in parsed.items()}

    def list_shared_lists(self) -> List[dict]:
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT code, label, is_system, sort_order
                        FROM shared_lists
                        ORDER BY sort_order, label
                        """
                    )
                    list_rows = cursor.fetchall()
                    cursor.execute(
                        """
                        SELECT list_code, COUNT(*)
                        FROM shared_list_items
                        GROUP BY list_code
                        """
                    )
                    count_rows = cursor.fetchall()
        count_map = {str(list_code or ""): int(count or 0) for list_code, count in count_rows}
        return [entity_list(self)] + [
            {
                "code": str(code or ""),
                "label": str(label or ""),
                "is_system": bool(is_system),
                "sort_order": int(sort_order or 0),
                "item_count": int(count_map.get(str(code or ""), 0)),
            }
            for code, label, is_system, sort_order in list_rows
        ]

    def get_shared_list(self, *, code: str) -> dict | None:
        normalized = str(code or "").strip().lower()
        if not normalized:
            return None
        if normalized == ENTITIES_LIST_CODE:
            return entity_list(self)
        rows = self.list_shared_lists()
        return next((row for row in rows if str(row.get("code") or "").strip().lower() == normalized), None)

    def save_shared_list(
        self,
        *,
        code: str,
        label: str,
        is_system: bool,
        sort_order: int,
    ) -> dict:
        require_editable_list(code)
        normalized_code = str(code or "").strip().lower()
        if not normalized_code:
            raise ValueError("Code referentiel invalide.")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO shared_lists(code, label, is_system, sort_order)
                        VALUES (%s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            label=VALUES(label),
                            is_system=VALUES(is_system),
                            sort_order=VALUES(sort_order)
                        """,
                        (
                            normalized_code,
                            str(label or "").strip(),
                            1 if bool(is_system) else 0,
                            int(sort_order or 0),
                        ),
                    )
                conn.commit()
        saved = self.get_shared_list(code=normalized_code)
        if saved is None:
            raise ValueError("Referentiel non persiste.")
        return saved

    def delete_shared_list(self, *, code: str) -> int:
        require_editable_list(code)
        normalized = str(code or "").strip().lower()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("DELETE FROM shared_lists WHERE code = %s", (normalized,))
                    deleted = int(cursor.rowcount or 0)
                conn.commit()
                return deleted

    def list_shared_list_items(self, *, list_code: str) -> List[dict]:
        if str(list_code or "").strip().lower() == ENTITIES_LIST_CODE:
            return entity_items(self)
        normalized = str(list_code or "").strip().lower()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT list_code, item_code, item_label, is_active, sort_order
                        FROM shared_list_items
                        WHERE list_code = %s
                        ORDER BY sort_order, item_label
                        """,
                        (normalized,),
                    )
                    rows = cursor.fetchall()
        return [
            {
                "list_code": str(list_code_value or ""),
                "code": str(item_code or ""),
                "label": str(item_label or ""),
                "is_active": bool(is_active),
                "sort_order": int(sort_order or 0),
            }
            for list_code_value, item_code, item_label, is_active, sort_order in rows
        ]

    def save_shared_list_item(
        self,
        *,
        list_code: str,
        code: str,
        label: str,
        is_active: bool,
        sort_order: int,
    ) -> dict:
        require_editable_list(list_code)
        normalized_list_code = str(list_code or "").strip().lower()
        normalized_code = str(code or "").strip().lower()
        if not normalized_list_code or not normalized_code:
            raise ValueError("Code referentiel ou code valeur invalide.")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO shared_list_items(list_code, item_code, item_label, is_active, sort_order)
                        VALUES (%s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            item_label=VALUES(item_label),
                            is_active=VALUES(is_active),
                            sort_order=VALUES(sort_order)
                        """,
                        (
                            normalized_list_code,
                            normalized_code,
                            str(label or "").strip(),
                            1 if bool(is_active) else 0,
                            int(sort_order or 0),
                        ),
                    )
                conn.commit()
        row = next((item for item in self.list_shared_list_items(list_code=normalized_list_code) if str(item.get("code") or "") == normalized_code), None)
        if row is None:
            raise ValueError("Valeur de referentiel non persistee.")
        return row

    def delete_shared_list_item(self, *, list_code: str, code: str) -> int:
        require_editable_list(list_code)
        normalized_list_code = str(list_code or "").strip().lower()
        normalized_code = str(code or "").strip().lower()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM shared_list_items WHERE list_code = %s AND item_code = %s",
                        (normalized_list_code, normalized_code),
                    )
                    deleted = int(cursor.rowcount or 0)
                conn.commit()
                return deleted

    def list_custom_services(self) -> List[dict]:
        return self._read_custom_services()

    def _read_custom_services(self, code: str | None = None) -> List[dict]:
        service_filter = "WHERE code = %s" if code is not None else ""
        field_filter = "WHERE service_code = %s" if code is not None else ""
        params = (code,) if code is not None else ()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT code, label, is_active, is_technical, credentials_enabled, child_enabled, child_label, sort_order,
                               icon, color, description, treeview_config, allow_export, allow_import, owner_role_code, owner_subject, created_at, updated_at
                        FROM custom_services {service_filter}
                        ORDER BY sort_order, label
                        """, params,
                    )
                    service_rows = cursor.fetchall()
                    cursor.execute(
                        f"""
                        SELECT service_code, field_key, label, field_kind, required, options, default_value, sort_order,
                               list_source_kind, shared_list_code, show_in_list, searchable, unique_value,
                               placeholder, help_text, min_value, max_value, track_history, inline_editable, batch_editable, quick_filter,
                               quick_filter_mode, quick_filter_default, quick_filter_default_value
                        FROM custom_service_fields {field_filter}
                        ORDER BY service_code, sort_order, id
                        """, params,
                    )
                    field_rows = cursor.fetchall()
        fields_by_service: dict[str, list[dict]] = {}
        for (
            service_code,
            field_key,
            label,
            field_kind,
            required,
            options,
            default_value,
            sort_order,
            list_source_kind,
            shared_list_code,
            show_in_list,
            searchable,
            unique_value,
            placeholder,
            help_text,
            min_value,
            max_value,
            track_history,
            inline_editable,
            batch_editable,
            quick_filter,
            quick_filter_mode,
            quick_filter_default,
            quick_filter_default_value,
        ) in field_rows:
            key = str(service_code or "")
            fields_by_service.setdefault(key, []).append(
                {
                    "field_key": str(field_key or ""),
                    "label": str(label or ""),
                    "field_kind": str(field_kind or "text"),
                    "required": bool(required),
                    "options": str(options or ""),
                    "default_value": str(default_value or ""),
                    "sort_order": int(sort_order or 0),
                    "list_source_kind": str(list_source_kind or "local"),
                    "shared_list_code": str(shared_list_code or ""),
                    "show_in_list": bool(show_in_list),
                    "searchable": bool(searchable),
                    "unique_value": bool(unique_value),
                    "placeholder": str(placeholder or ""),
                    "help_text": str(help_text or ""),
                    "min_value": None if min_value is None else float(min_value),
                    "max_value": None if max_value is None else float(max_value),
                    "track_history": bool(track_history),
                    "inline_editable": bool(inline_editable),
                    "batch_editable": bool(batch_editable),
                    "quick_filter": bool(quick_filter),
                    "quick_filter_mode": str(quick_filter_mode or "exact"),
                    "quick_filter_default": str(quick_filter_default or "field_default"),
                    "quick_filter_default_value": str(quick_filter_default_value or ""),
                }
            )
        return [
            {
                "code": str(code or ""),
                "label": str(label or ""),
                "is_active": bool(is_active),
                "is_technical": bool(is_technical),
                "is_system": self.is_system_custom_service_code(str(code or "")),
                "credentials_enabled": bool(credentials_enabled),
                "child_enabled": bool(child_enabled),
                "child_label": str(child_label or "Elements lies"),
                "sort_order": int(sort_order or 0),
                "icon": str(icon or ""),
                "color": str(color or ""),
                "description": str(description or ""),
                "treeview_config": str(treeview_config or ""),
                "allow_export": bool(allow_export),
                "allow_import": bool(allow_import),
                "owner_role_code": str(owner_role_code or ""),
                "owner_subject": str(owner_subject or ""),
                "created_at": str(created_at or ""),
                "updated_at": str(updated_at or ""),
                "fields": fields_by_service.get(str(code or ""), []),
            }
            for (
                code,
                label,
                is_active,
                is_technical,
                credentials_enabled,
                child_enabled,
                child_label,
                sort_order,
                icon,
                color,
                description,
                treeview_config,
                allow_export,
                allow_import,
                owner_role_code,
                owner_subject,
                created_at,
                updated_at,
            ) in service_rows
            if not self.is_reserved_system_entity_code(str(code or ""))
        ]

    def get_custom_service(self, *, code: str) -> dict | None:
        normalized = str(code or "").strip().lower()
        if not normalized:
            return None
        services = self._read_custom_services(normalized)
        return services[0] if services else None

    @staticmethod
    def _normalize_custom_service_relation_cardinality(value: str) -> str:
        raw = str(value or "").strip().lower().replace("-", "_")
        aliases = {
            "reference": "many_to_one",
            "one_one": "one_to_one",
            "one_to_one": "one_to_one",
            "1_1": "one_to_one",
            "one_many": "one_to_many",
            "one_to_many": "one_to_many",
            "1_n": "one_to_many",
            "many_one": "many_to_one",
            "many_to_one": "many_to_one",
            "n_1": "many_to_one",
            "many_many": "many_to_many",
            "many_to_many": "many_to_many",
            "n_n": "many_to_many",
        }
        return aliases.get(raw, "many_to_one")

    @staticmethod
    def _normalize_custom_service_relation_direction(value: str) -> str:
        raw = str(value or "").strip().lower()
        return raw if raw in {"out", "in"} else "out"

    @staticmethod
    def _custom_service_relation_cardinality_limits(cardinality: str) -> tuple[bool, bool]:
        normalized = MariaDBFileManager._normalize_custom_service_relation_cardinality(cardinality)
        if normalized == "many_to_many":
            return True, True
        if normalized == "one_to_many":
            return True, False
        if normalized == "one_to_one":
            return False, False
        return False, True

    def _custom_service_relation_entity_label(self, service_code: str) -> str:
        normalized = self.normalize_relation_entity_code(service_code)
        system_labels = {
            "utilisateurs": "Agent",
            "services": "Service",
        }
        if normalized in system_labels:
            return system_labels[normalized]
        service = self.get_custom_service(code=normalized) or {}
        label = str(service.get("label") or "").strip()
        if label:
            return label
        return normalized.replace("_", " ").replace("-", " ").strip().title() or "Élément"

    def _custom_service_relation_capacity_message(self, *, relation: dict, limited_side: str) -> str:
        source_label = self._custom_service_relation_entity_label(str(relation.get("source_service_code") or ""))
        target_label = self._custom_service_relation_entity_label(str(relation.get("target_service_code") or ""))
        if limited_side == "target":
            return (
                f"Impossible d'ajouter ce lien : chaque fiche « {target_label} » est actuellement limitee a une seule fiche « {source_label} ». "
                f"Pour autoriser plusieurs « {source_label} » pour une meme fiche « {target_label} », "
                f"reglez la relation « {source_label} → {target_label} » sur « Plusieurs vers un » ou « Plusieurs vers plusieurs »."
            )
        return (
            f"Impossible d'ajouter ce lien : chaque fiche « {source_label} » est actuellement limitee a une seule fiche « {target_label} ». "
            f"Pour autoriser plusieurs « {target_label} » pour une meme fiche « {source_label} », "
            f"reglez la relation « {source_label} → {target_label} » sur « Un vers plusieurs » ou « Plusieurs vers plusieurs »."
        )

    @staticmethod
    def _normalize_relation_coordinate(value) -> int | None:
        if value in ("", None):
            return None
        try:
            return int(round(float(value)))
        except (TypeError, ValueError):
            return None

    def _normalize_custom_service_relation_payload(
        self,
        *,
        source_service_code: str,
        relation: dict,
        sort_order: int = 0,
    ) -> dict:
        source = str(source_service_code or "").strip().lower()
        target = self.normalize_relation_entity_code(
            str((relation or {}).get("target_service_code") or (relation or {}).get("service_code") or "")
        )
        if not source:
            raise ValueError("Service source invalide.")
        if not target:
            raise ValueError("Service cible invalide.")
        if source == target:
            raise ValueError("Une relation ne peut pas pointer vers le meme service.")
        cardinality = self._normalize_custom_service_relation_cardinality(str((relation or {}).get("cardinality") or (relation or {}).get("relation_type") or "many_to_one"))
        direction = self._normalize_custom_service_relation_direction(str((relation or {}).get("direction") or "out"))
        verb = str((relation or {}).get("verb") or "").strip() or "est lie a"
        display_label = str((relation or {}).get("display_label") or (relation or {}).get("label") or "").strip()
        unique_value_field_key = str((relation or {}).get("unique_value_field_key") or "").strip().lower()
        record_display_mode = str((relation or {}).get("record_display_mode") or "standard").strip().lower()
        if record_display_mode not in {"standard", "collection", "hidden", "assignment"}:
            record_display_mode = "standard"
        relation_summary_mode = str((relation or {}).get("relation_summary_mode") or "chips").strip().lower()
        if relation_summary_mode not in {"chips", "count", "hidden"}:
            relation_summary_mode = "chips"
        relation_summary_show_empty = bool((relation or {}).get("relation_summary_show_empty", True))
        relation_indirect_summary_mode = str((relation or {}).get("relation_indirect_summary_mode") or "chips").strip().lower()
        if relation_indirect_summary_mode not in {"chips", "count", "hidden"}:
            relation_indirect_summary_mode = "chips"
        assignment_resource_service_code = self.normalize_relation_entity_code(
            str((relation or {}).get("assignment_resource_service_code") or "")
        )
        return {
            "id": int((relation or {}).get("id") or 0),
            "source_service_code": source,
            "target_service_code": target,
            "verb": verb[:191],
            "cardinality": cardinality,
            "direction": direction,
            "display_label": display_label[:191],
            "required": bool((relation or {}).get("required", False)),
            "is_active": bool((relation or {}).get("is_active", True)),
            "filter_candidates_by_shared_relation": bool((relation or {}).get("filter_candidates_by_shared_relation", False)),
            "show_indirect_relations": bool((relation or {}).get("show_indirect_relations", False)),
            "track_history": bool((relation or {}).get("track_history", False)),
            "record_display_mode": record_display_mode,
            "relation_summary_mode": relation_summary_mode,
            "relation_summary_show_empty": relation_summary_show_empty,
            "relation_indirect_summary_mode": relation_indirect_summary_mode,
            "assignment_resource_service_code": assignment_resource_service_code[:64],
            "unique_value_field_key": unique_value_field_key[:191],
            "source_x": self._normalize_relation_coordinate((relation or {}).get("source_x")),
            "source_y": self._normalize_relation_coordinate((relation or {}).get("source_y")),
            "target_x": self._normalize_relation_coordinate((relation or {}).get("target_x") if "target_x" in (relation or {}) else (relation or {}).get("x")),
            "target_y": self._normalize_relation_coordinate((relation or {}).get("target_y") if "target_y" in (relation or {}) else (relation or {}).get("y")),
            "sort_order": int((relation or {}).get("sort_order") or sort_order or 0),
        }

    @staticmethod
    def _custom_service_relation_from_row(row) -> dict:
        (
            relation_id,
            source_service_code,
            target_service_code,
            verb,
            cardinality,
            direction,
            display_label,
            required,
            is_active,
            filter_candidates_by_shared_relation,
            show_indirect_relations,
            track_history,
            record_display_mode,
            relation_summary_mode,
            relation_summary_show_empty,
            relation_indirect_summary_mode,
            assignment_resource_service_code,
            unique_value_field_key,
            source_x,
            source_y,
            target_x,
            target_y,
            sort_order,
            created_at,
            updated_at,
        ) = row
        return {
            "id": int(relation_id or 0),
            "source_service_code": str(source_service_code or ""),
            "target_service_code": str(target_service_code or ""),
            "service_code": str(target_service_code or ""),
            "verb": str(verb or ""),
            "cardinality": str(cardinality or "many_to_one"),
            "relation_type": str(cardinality or "many_to_one"),
            "direction": str(direction or "out"),
            "display_label": str(display_label or ""),
            "label": str(display_label or ""),
            "required": bool(required),
            "is_active": bool(is_active),
            "filter_candidates_by_shared_relation": bool(filter_candidates_by_shared_relation),
            "show_indirect_relations": bool(show_indirect_relations),
            "track_history": bool(track_history),
            "record_display_mode": str(record_display_mode or "standard"),
            "relation_summary_mode": str(relation_summary_mode or "chips"),
            "relation_summary_show_empty": bool(relation_summary_show_empty),
            "relation_indirect_summary_mode": str(relation_indirect_summary_mode or "chips"),
            "assignment_resource_service_code": str(assignment_resource_service_code or ""),
            "unique_value_field_key": str(unique_value_field_key or ""),
            "source_x": None if source_x is None else int(source_x),
            "source_y": None if source_y is None else int(source_y),
            "target_x": None if target_x is None else int(target_x),
            "target_y": None if target_y is None else int(target_y),
            "x": None if target_x is None else int(target_x),
            "y": None if target_y is None else int(target_y),
            "sort_order": int(sort_order or 0),
            "created_at": str(created_at or ""),
            "updated_at": str(updated_at or ""),
        }

    def list_custom_service_relations(self, *, service_code: str = "") -> list[dict]:
        normalized_code = self.normalize_relation_entity_code(service_code)
        clauses: list[str] = []
        params: list[object] = []
        if normalized_code:
            clauses.append("(source_service_code = %s OR target_service_code = %s)")
            params.extend([normalized_code, normalized_code])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT id, source_service_code, target_service_code, verb, cardinality, direction,
                               display_label, required, is_active, filter_candidates_by_shared_relation, show_indirect_relations, track_history, record_display_mode, relation_summary_mode, relation_summary_show_empty, relation_indirect_summary_mode, assignment_resource_service_code, unique_value_field_key, source_x, source_y, target_x, target_y,
                               sort_order, created_at, updated_at
                        FROM custom_service_relations
                        {where_sql}
                        ORDER BY sort_order, id
                        """,
                        params,
                    )
                    rows = cursor.fetchall()
        return [self._custom_service_relation_from_row(row) for row in rows]

    def get_custom_service_relation_impact(self, *, relation_id: int, service_code: str = "") -> dict:
        normalized_id = int(relation_id or 0)
        normalized_service_code = str(service_code or "").strip().lower()
        relation = self._get_custom_service_relation_by_id(relation_id=normalized_id)
        if relation is None:
            return {}
        source_service = str(relation.get("source_service_code") or "").strip().lower()
        target_service = str(relation.get("target_service_code") or "").strip().lower()
        if normalized_service_code and normalized_service_code not in {source_service, target_service}:
            return {}
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT COUNT(*), COUNT(DISTINCT source_record_id), COUNT(DISTINCT target_record_id)
                        FROM custom_service_relation_links
                        WHERE relation_id = %s
                        """,
                        (normalized_id,),
                    )
                    row = cursor.fetchone() or (0, 0, 0)
                    cursor.execute(
                        "SELECT COUNT(*) FROM custom_service_record_history WHERE field_key = %s",
                        (f"__relation_{normalized_id}",),
                    )
                    history_count = int((cursor.fetchone() or (0,))[0] or 0)
        link_count = int(row[0] or 0)
        warnings: list[str] = []
        if link_count > 0:
            warnings.append(f"{link_count} lien(s) entre fiches seront supprimes si cette relation est supprimee.")
        if history_count > 0:
            warnings.append(f"{history_count} entree(s) d'historique seront supprimees si cette relation est supprimee.")
        return {
            "relation_id": normalized_id,
            "source_service_code": source_service,
            "target_service_code": target_service,
            "link_count": link_count,
            "history_count": history_count,
            "source_record_count": int(row[1] or 0),
            "target_record_count": int(row[2] or 0),
            "can_delete_safely": link_count <= 0 and history_count <= 0,
            "warnings": warnings,
        }

    def list_custom_service_relation_link_graph(self) -> list[dict]:
        """Return every stored relation edge for the read-only diagnostic export."""
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT id, relation_id, source_record_id, target_record_id, created_at, updated_at
                        FROM custom_service_relation_links
                        ORDER BY relation_id, id
                        """
                    )
                    rows = cursor.fetchall() or []
        return [
            {
                "id": int(link_id or 0),
                "relation_id": int(relation_id or 0),
                "source_record_id": str(source_record_id or ""),
                "target_record_id": str(target_record_id or ""),
                "created_at": str(created_at or ""),
                "updated_at": str(updated_at or ""),
            }
            for link_id, relation_id, source_record_id, target_record_id, created_at, updated_at in rows
        ]

    def get_custom_service_delete_impact(self, *, service_code: str) -> dict:
        normalized_code = str(service_code or "").strip().lower()
        if not normalized_code:
            return {}
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT COUNT(*) FROM custom_service_records WHERE service_code = %s", (normalized_code,))
                    record_count = int((cursor.fetchone() or (0,))[0] or 0)
                    cursor.execute(
                        """
                        SELECT
                            SUM(CASE WHEN source_service_code = %s THEN 1 ELSE 0 END),
                            SUM(CASE WHEN target_service_code = %s THEN 1 ELSE 0 END),
                            COUNT(*)
                        FROM custom_service_relations
                        WHERE source_service_code = %s OR target_service_code = %s
                        """,
                        (normalized_code, normalized_code, normalized_code, normalized_code),
                    )
                    relation_row = cursor.fetchone() or (0, 0, 0)
                    cursor.execute(
                        """
                        SELECT COUNT(DISTINCT l.id)
                        FROM custom_service_relation_links l
                        JOIN custom_service_relations r ON r.id = l.relation_id
                        WHERE r.source_service_code = %s OR r.target_service_code = %s
                        """,
                        (normalized_code, normalized_code),
                    )
                    relation_link_count = int((cursor.fetchone() or (0,))[0] or 0)
                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM custom_service_record_history h
                        JOIN custom_service_relations r
                          ON h.field_key = CONCAT('__relation_', r.id)
                        WHERE r.source_service_code = %s OR r.target_service_code = %s
                        """,
                        (normalized_code, normalized_code),
                    )
                    relation_history_count = int((cursor.fetchone() or (0,))[0] or 0)
        outgoing = int(relation_row[0] or 0)
        incoming = int(relation_row[1] or 0)
        relation_count = int(relation_row[2] or 0)
        warnings: list[str] = []
        if record_count:
            warnings.append(f"{record_count} fiche(s) du service seront supprimees.")
        if relation_count:
            warnings.append(f"{relation_count} relation(s) entrante(s)/sortante(s) seront supprimees.")
        if relation_link_count:
            warnings.append(f"{relation_link_count} lien(s) entre fiches seront supprimes.")
        if relation_history_count:
            warnings.append(f"{relation_history_count} entree(s) d'historique relationnel seront supprimees.")
        return {
            "service_code": normalized_code,
            "record_count": record_count,
            "relation_count": relation_count,
            "incoming_relation_count": incoming,
            "outgoing_relation_count": outgoing,
            "relation_link_count": relation_link_count,
            "relation_history_count": relation_history_count,
            "can_delete_safely": record_count <= 0 and relation_count <= 0 and relation_link_count <= 0 and relation_history_count <= 0,
            "warnings": warnings,
        }

    def save_custom_service_relation(self, *, source_service_code: str, relation: dict) -> dict:
        normalized = self._normalize_custom_service_relation_payload(
            source_service_code=source_service_code,
            relation=relation or {},
            sort_order=10,
        )
        existing_source = self.get_custom_service(code=normalized["source_service_code"])
        existing_target = self.get_custom_service(code=normalized["target_service_code"])
        if existing_source is None:
            raise ValueError("Service source introuvable.")
        if existing_target is None and not self.is_relation_system_entity_code(normalized["target_service_code"]):
            raise ValueError("Service cible introuvable.")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO custom_service_relations(
                            source_service_code, target_service_code, verb, cardinality, direction,
                            display_label, required, is_active, filter_candidates_by_shared_relation, show_indirect_relations, track_history, record_display_mode, relation_summary_mode, relation_summary_show_empty, relation_indirect_summary_mode, assignment_resource_service_code, unique_value_field_key, source_x, source_y, target_x, target_y, sort_order
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            verb=VALUES(verb),
                            display_label=VALUES(display_label),
                            required=VALUES(required),
                            is_active=VALUES(is_active),
                            filter_candidates_by_shared_relation=VALUES(filter_candidates_by_shared_relation),
                            show_indirect_relations=VALUES(show_indirect_relations),
                            track_history=VALUES(track_history),
                            record_display_mode=VALUES(record_display_mode),
                            relation_summary_mode=VALUES(relation_summary_mode),
                            relation_summary_show_empty=VALUES(relation_summary_show_empty),
                            relation_indirect_summary_mode=VALUES(relation_indirect_summary_mode),
                            assignment_resource_service_code=VALUES(assignment_resource_service_code),
                            unique_value_field_key=VALUES(unique_value_field_key),
                            source_x=VALUES(source_x),
                            source_y=VALUES(source_y),
                            target_x=VALUES(target_x),
                            target_y=VALUES(target_y),
                            sort_order=VALUES(sort_order)
                        """,
                        (
                            normalized["source_service_code"],
                            normalized["target_service_code"],
                            normalized["verb"],
                            normalized["cardinality"],
                            normalized["direction"],
                            normalized["display_label"],
                            1 if normalized["required"] else 0,
                            1 if normalized["is_active"] else 0,
                            1 if normalized["filter_candidates_by_shared_relation"] else 0,
                            1 if normalized["show_indirect_relations"] else 0,
                            1 if normalized["track_history"] else 0,
                            normalized["record_display_mode"],
                            normalized["relation_summary_mode"],
                            1 if normalized["relation_summary_show_empty"] else 0,
                            normalized["relation_indirect_summary_mode"],
                            normalized["assignment_resource_service_code"],
                            normalized["unique_value_field_key"],
                            normalized["source_x"],
                            normalized["source_y"],
                            normalized["target_x"],
                            normalized["target_y"],
                            normalized["sort_order"],
                        ),
                    )
                conn.commit()
        return next(
            (
                item
                for item in self.list_custom_service_relations(service_code=normalized["source_service_code"])
                if item["source_service_code"] == normalized["source_service_code"]
                and item["target_service_code"] == normalized["target_service_code"]
                and item["cardinality"] == normalized["cardinality"]
                and item["direction"] == normalized["direction"]
            ),
            normalized,
        )

    def update_custom_service_relation(self, *, relation_id: int, source_service_code: str, relation: dict) -> dict:
        """Update one relation in place without changing its identity or linked records."""
        normalized_id = int(relation_id or 0)
        if normalized_id <= 0:
            raise ValueError("Relation invalide.")
        normalized = self._normalize_custom_service_relation_payload(
            source_service_code=source_service_code,
            relation=relation or {},
            sort_order=int((relation or {}).get("sort_order") or 10),
        )
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT target_service_code FROM custom_service_relations WHERE id = %s AND source_service_code = %s",
                        (normalized_id, normalized["source_service_code"]),
                    )
                    row = cursor.fetchone()
                    if row is None:
                        raise ValueError("Relation introuvable.")
                    if str(row[0] or "").strip().lower() != normalized["target_service_code"]:
                        raise ValueError("La cible d'une relation existante ne peut pas etre modifiee.")
                    cursor.execute(
                        """
                        UPDATE custom_service_relations
                        SET verb = %s, cardinality = %s, direction = %s, display_label = %s,
                            required = %s, is_active = %s, filter_candidates_by_shared_relation = %s,
                            show_indirect_relations = %s, track_history = %s, record_display_mode = %s,
                            relation_summary_mode = %s, relation_summary_show_empty = %s,
                            relation_indirect_summary_mode = %s, assignment_resource_service_code = %s,
                            unique_value_field_key = %s, source_x = %s, source_y = %s, target_x = %s,
                            target_y = %s, sort_order = %s, updated_at = CURRENT_TIMESTAMP
                        WHERE id = %s AND source_service_code = %s
                        """,
                        (
                            normalized["verb"], normalized["cardinality"], normalized["direction"], normalized["display_label"],
                            1 if normalized["required"] else 0, 1 if normalized["is_active"] else 0,
                            1 if normalized["filter_candidates_by_shared_relation"] else 0,
                            1 if normalized["show_indirect_relations"] else 0, 1 if normalized["track_history"] else 0,
                            normalized["record_display_mode"], normalized["relation_summary_mode"],
                            1 if normalized["relation_summary_show_empty"] else 0,
                            normalized["relation_indirect_summary_mode"], normalized["assignment_resource_service_code"],
                            normalized["unique_value_field_key"], normalized["source_x"], normalized["source_y"],
                            normalized["target_x"], normalized["target_y"], normalized["sort_order"],
                            normalized_id, normalized["source_service_code"],
                        ),
                    )
                conn.commit()
        return next(
            (item for item in self.list_custom_service_relations(service_code=normalized["source_service_code"]) if item["id"] == normalized_id),
            normalized,
        )

    def replace_custom_service_relations(
        self,
        *,
        service_code: str,
        relations: list[dict],
        allow_linked_relation_deletion: bool = False,
    ) -> list[dict]:
        normalized_code = str(service_code or "").strip().lower()
        if not normalized_code:
            raise ValueError("Service source invalide.")
        if self.is_reserved_system_entity_code(normalized_code) or self.is_system_custom_service_code(normalized_code):
            raise ValueError("Les relations d'un module systeme ne peuvent pas etre modifiees.")
        if self.get_custom_service(code=normalized_code) is None:
            raise ValueError("Service source introuvable.")
        normalized_relations = [
            self._normalize_custom_service_relation_payload(
                source_service_code=normalized_code,
                relation=relation,
                sort_order=(index + 1) * 10,
            )
            for index, relation in enumerate(list(relations or []))
        ]
        seen: set[tuple[str, str, str, str]] = set()
        for relation in normalized_relations:
            key = (
                relation["source_service_code"],
                relation["target_service_code"],
                relation["cardinality"],
                relation["direction"],
            )
            if key in seen:
                raise ValueError("Relation en doublon.")
            seen.add(key)
            if (
                self.get_custom_service(code=relation["target_service_code"]) is None
                and not self.is_relation_system_entity_code(relation["target_service_code"])
            ):
                raise ValueError(f"Service cible introuvable: {relation['target_service_code']}.")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT id, source_service_code, target_service_code, cardinality, direction
                        FROM custom_service_relations
                        WHERE source_service_code = %s
                        """,
                        (normalized_code,),
                    )
                    existing_rows = cursor.fetchall() or []
                    existing_by_key = {
                        (
                            str(source or "").strip().lower(),
                            str(target or "").strip().lower(),
                            self._normalize_custom_service_relation_cardinality(str(cardinality or "many_to_one")),
                            self._normalize_custom_service_relation_direction(str(direction or "out")),
                        ): int(relation_id or 0)
                        for relation_id, source, target, cardinality, direction in existing_rows
                    }
                    existing_by_semantic_key: dict[tuple[str, str, str], list[int]] = {}
                    for relation_id, source, target, _cardinality, direction in existing_rows:
                        semantic_key = (
                            str(source or "").strip().lower(),
                            str(target or "").strip().lower(),
                            self._normalize_custom_service_relation_direction(str(direction or "out")),
                        )
                        existing_by_semantic_key.setdefault(semantic_key, []).append(int(relation_id or 0))
                    keep_ids: set[int] = set()
                    for relation in normalized_relations:
                        key = (
                            relation["source_service_code"],
                            relation["target_service_code"],
                            relation["cardinality"],
                            relation["direction"],
                        )
                        existing_id = existing_by_key.get(key)
                        if not existing_id:
                            semantic_key = (
                                relation["source_service_code"],
                                relation["target_service_code"],
                                relation["direction"],
                            )
                            candidates = [relation_id for relation_id in existing_by_semantic_key.get(semantic_key, []) if relation_id > 0]
                            # Une relation conserve son identite et ses liens lorsque seul
                            # son mode de capacite evolue (par exemple un-vers-plusieurs
                            # vers plusieurs-vers-un). Plusieurs variantes existantes sont
                            # volontairement laissees intactes pour ne pas fusionner des
                            # historiques ambigus automatiquement.
                            if len(candidates) == 1:
                                existing_id = candidates[0]
                        if existing_id:
                            keep_ids.add(existing_id)
                            cursor.execute(
                                """
                                UPDATE custom_service_relations
                                SET cardinality = %s,
                                    direction = %s,
                                    verb = %s,
                                    display_label = %s,
                                    required = %s,
                                    is_active = %s,
                                    filter_candidates_by_shared_relation = %s,
                                    show_indirect_relations = %s,
                                    track_history = %s,
                                    record_display_mode = %s,
                                    relation_summary_mode = %s,
                                    relation_summary_show_empty = %s,
                                    relation_indirect_summary_mode = %s,
                                    assignment_resource_service_code = %s,
                                    unique_value_field_key = %s,
                                    source_x = %s,
                                    source_y = %s,
                                    target_x = %s,
                                    target_y = %s,
                                    sort_order = %s,
                                    updated_at = CURRENT_TIMESTAMP
                                WHERE id = %s AND source_service_code = %s
                                """,
                                (
                                    relation["cardinality"],
                                    relation["direction"],
                                    relation["verb"],
                                    relation["display_label"],
                                    1 if relation["required"] else 0,
                                    1 if relation["is_active"] else 0,
                                    1 if relation["filter_candidates_by_shared_relation"] else 0,
                                    1 if relation["show_indirect_relations"] else 0,
                                    1 if relation["track_history"] else 0,
                                    relation["record_display_mode"],
                                    relation["relation_summary_mode"],
                                    1 if relation["relation_summary_show_empty"] else 0,
                                    relation["relation_indirect_summary_mode"],
                                    relation["assignment_resource_service_code"],
                                    relation["unique_value_field_key"],
                                    relation["source_x"],
                                    relation["source_y"],
                                    relation["target_x"],
                                    relation["target_y"],
                                    relation["sort_order"],
                                    existing_id,
                                    normalized_code,
                                ),
                            )
                            continue
                        cursor.execute(
                            """
                            INSERT INTO custom_service_relations(
                                source_service_code, target_service_code, verb, cardinality, direction,
                                display_label, required, is_active, filter_candidates_by_shared_relation, show_indirect_relations, track_history, record_display_mode, relation_summary_mode, relation_summary_show_empty, relation_indirect_summary_mode, assignment_resource_service_code, unique_value_field_key, source_x, source_y, target_x, target_y, sort_order
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                relation["source_service_code"],
                                relation["target_service_code"],
                                relation["verb"],
                                relation["cardinality"],
                                relation["direction"],
                                relation["display_label"],
                                1 if relation["required"] else 0,
                                1 if relation["is_active"] else 0,
                                1 if relation["filter_candidates_by_shared_relation"] else 0,
                                1 if relation["show_indirect_relations"] else 0,
                                1 if relation["track_history"] else 0,
                                relation["record_display_mode"],
                                relation["relation_summary_mode"],
                                1 if relation["relation_summary_show_empty"] else 0,
                                relation["assignment_resource_service_code"],
                                relation["unique_value_field_key"],
                                relation["source_x"],
                                relation["source_y"],
                                relation["target_x"],
                                relation["target_y"],
                                relation["sort_order"],
                            ),
                        )
                        keep_ids.add(int(cursor.lastrowid or 0))
                    stale_ids = [
                        relation_id
                        for relation_id in existing_by_key.values()
                        if relation_id > 0 and relation_id not in keep_ids
                    ]
                    if stale_ids:
                        placeholders = ",".join(["%s"] * len(stale_ids))
                        cursor.execute(
                            f"""
                            SELECT relation_id, COUNT(*)
                            FROM custom_service_relation_links
                            WHERE relation_id IN ({placeholders})
                            GROUP BY relation_id
                            """,
                            stale_ids,
                        )
                        link_counts = {
                            int(relation_id or 0): int(count or 0)
                            for relation_id, count in (cursor.fetchall() or [])
                            if int(count or 0) > 0
                        }
                        history_keys = [f"__relation_{relation_id}" for relation_id in stale_ids]
                        history_placeholders = ",".join(["%s"] * len(history_keys))
                        cursor.execute(
                            f"""
                            SELECT field_key, COUNT(*)
                            FROM custom_service_record_history
                            WHERE field_key IN ({history_placeholders})
                            GROUP BY field_key
                            """,
                            history_keys,
                        )
                        history_counts = {
                            int(str(field_key).removeprefix("__relation_") or 0): int(count or 0)
                            for field_key, count in (cursor.fetchall() or [])
                            if int(count or 0) > 0
                        }
                        protected_ids = sorted(set(link_counts) | set(history_counts))
                        if protected_ids:
                            if not allow_linked_relation_deletion:
                                details = ", ".join(
                                    f"#{relation_id}: {link_counts.get(relation_id, 0)} lien(s), "
                                    f"{history_counts.get(relation_id, 0)} entree(s) d'historique"
                                    for relation_id in protected_ids[:5]
                                )
                                raise ValueError(
                                    "Suppression relation refusee: une ou plusieurs relations contiennent encore des liens ou un historique. "
                                    f"Impact: {details}. Confirmez la suppression de ces donnees ou conservez la relation."
                                )
                            if link_counts:
                                cursor.execute(
                                    f"DELETE FROM custom_service_relation_links WHERE relation_id IN ({placeholders})",
                                    stale_ids,
                                )
                            cursor.execute(
                                f"DELETE FROM custom_service_record_history WHERE field_key IN ({history_placeholders})",
                                history_keys,
                            )
                        placeholders = ",".join(["%s"] * len(stale_ids))
                        cursor.execute(
                            f"""
                            DELETE FROM custom_service_relations
                            WHERE source_service_code = %s AND id IN ({placeholders})
                            """,
                            [normalized_code, *stale_ids],
                        )
                conn.commit()
        return [
            relation
            for relation in self.list_custom_service_relations(service_code=normalized_code)
            if str(relation.get("source_service_code") or "").strip().lower() == normalized_code
        ]

    def delete_custom_service_relation(self, *, relation_id: int = 0, source_service_code: str = "", target_service_code: str = "") -> int:
        normalized_id = int(relation_id or 0)
        normalized_source = str(source_service_code or "").strip().lower()
        normalized_target = str(target_service_code or "").strip().lower()
        if normalized_id <= 0 and (not normalized_source or not normalized_target):
            return 0
        if normalized_source and (
            self.is_reserved_system_entity_code(normalized_source)
            or self.is_system_custom_service_code(normalized_source)
        ):
            raise ValueError("Les relations d'un module systeme ne peuvent pas etre supprimees.")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    if normalized_id > 0:
                        cursor.execute(
                            "SELECT source_service_code FROM custom_service_relations WHERE id = %s",
                            (normalized_id,),
                        )
                        relation_source_row = cursor.fetchone()
                        relation_source = str((relation_source_row or ("",))[0] or "").strip().lower()
                        if relation_source and (
                            self.is_reserved_system_entity_code(relation_source)
                            or self.is_system_custom_service_code(relation_source)
                        ):
                            raise ValueError("Les relations d'un module systeme ne peuvent pas etre supprimees.")
                        cursor.execute(
                            "SELECT COUNT(*) FROM custom_service_relation_links WHERE relation_id = %s",
                            (normalized_id,),
                        )
                        linked_count = int((cursor.fetchone() or (0,))[0] or 0)
                        if linked_count > 0:
                            raise ValueError(
                                f"Suppression relation refusee: cette relation contient {linked_count} lien(s) entre fiches."
                            )
                        cursor.execute(
                            "SELECT COUNT(*) FROM custom_service_record_history WHERE field_key = %s",
                            (f"__relation_{normalized_id}",),
                        )
                        history_count = int((cursor.fetchone() or (0,))[0] or 0)
                        if history_count > 0:
                            raise ValueError(
                                f"Suppression relation refusee: cette relation possede {history_count} entree(s) d'historique."
                            )
                        if normalized_source:
                            cursor.execute(
                                "DELETE FROM custom_service_relations WHERE id = %s AND source_service_code = %s",
                                (normalized_id, normalized_source),
                            )
                        else:
                            cursor.execute("DELETE FROM custom_service_relations WHERE id = %s", (normalized_id,))
                    else:
                        cursor.execute(
                            """
                            SELECT COUNT(*)
                            FROM custom_service_relation_links l
                            JOIN custom_service_relations r ON r.id = l.relation_id
                            WHERE r.source_service_code = %s AND r.target_service_code = %s
                            """,
                            (normalized_source, normalized_target),
                        )
                        linked_count = int((cursor.fetchone() or (0,))[0] or 0)
                        if linked_count > 0:
                            raise ValueError(
                                f"Suppression relation refusee: cette relation contient {linked_count} lien(s) entre fiches."
                            )
                        cursor.execute(
                            """
                            SELECT COUNT(*)
                            FROM custom_service_record_history h
                            JOIN custom_service_relations r ON h.field_key = CONCAT('__relation_', r.id)
                            WHERE r.source_service_code = %s AND r.target_service_code = %s
                            """,
                            (normalized_source, normalized_target),
                        )
                        history_count = int((cursor.fetchone() or (0,))[0] or 0)
                        if history_count > 0:
                            raise ValueError(
                                f"Suppression relation refusee: ces relations possedent {history_count} entree(s) d'historique."
                            )
                        cursor.execute(
                            """
                            DELETE FROM custom_service_relations
                            WHERE source_service_code = %s AND target_service_code = %s
                            """,
                            (normalized_source, normalized_target),
                        )
                    deleted = int(cursor.rowcount or 0)
                conn.commit()
                return deleted

    def _get_custom_service_relation_by_id(self, *, relation_id: int) -> dict | None:
        normalized_id = int(relation_id or 0)
        if normalized_id <= 0:
            return None
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT id, source_service_code, target_service_code, verb, cardinality, direction,
                               display_label, required, is_active, filter_candidates_by_shared_relation, show_indirect_relations, track_history, record_display_mode, relation_summary_mode, relation_summary_show_empty, relation_indirect_summary_mode, assignment_resource_service_code, unique_value_field_key, source_x, source_y, target_x, target_y,
                               sort_order, created_at, updated_at
                        FROM custom_service_relations
                        WHERE id = %s
                        """,
                        (normalized_id,),
                    )
                    row = cursor.fetchone()
        return self._custom_service_relation_from_row(row) if row else None

    def custom_service_record_exists(self, *, service_code: str, record_id: str, include_trashed: bool = False) -> bool:
        normalized_service_code = str(service_code or "").strip().lower()
        normalized_record_id = str(record_id or "").strip()
        if not normalized_service_code or not normalized_record_id:
            return False
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT 1
                    FROM custom_service_records
                    WHERE id = %s AND service_code = %s
                      AND (%s OR COALESCE(sync_status, 'active') <> 'trashed')
                    """,
                    (normalized_record_id, normalized_service_code, include_trashed),
                )
                return cursor.fetchone() is not None

    def _system_relation_record(self, *, service_code: str, record_id: str) -> dict | None:
        target_kind = self.relation_system_entity_target_kind(service_code)
        if not target_kind:
            return None
        entry = self.get_sync_source_cache_entry_by_external_id(
            source_kind="active_directory",
            target_kind=target_kind,
            external_id=record_id,
        )
        if entry:
            return self._system_relation_record_from_entry(service_code=service_code, entry=entry)
        # Services is a hybrid technical module: AD supplies synchronized OU
        # records and operators may create additional local service records.
        if self.normalize_relation_entity_code(service_code) == "services":
            return self._relation_manual_service_record(record_id=record_id)
        if self.normalize_relation_entity_code(service_code) == "utilisateurs":
            return self._relation_manual_user_record(record_id=record_id)
        return None

    def _system_relation_records_map(self, *, service_code: str, record_ids: list[str]) -> dict[str, dict]:
        target_kind = self.relation_system_entity_target_kind(service_code)
        if not target_kind:
            return {}
        entries = self.list_sync_source_cache_entries_by_external_ids(
            source_kind="active_directory",
            target_kind=target_kind,
            external_ids=record_ids,
        )
        output: dict[str, dict] = {}
        for entry in entries:
            record = self._system_relation_record_from_entry(service_code=service_code, entry=entry)
            if record:
                output[str(record.get("id") or "")] = record
        if self.normalize_relation_entity_code(service_code) == "services":
            for record_id in record_ids:
                normalized_id = str(record_id or "").strip()
                if normalized_id and normalized_id not in output:
                    record = self._relation_manual_service_record(record_id=normalized_id)
                    if record:
                        output[normalized_id] = record
        if self.normalize_relation_entity_code(service_code) == "utilisateurs":
            for record_id in record_ids:
                normalized_id = str(record_id or "").strip()
                if normalized_id and normalized_id not in output:
                    record = self._relation_manual_user_record(record_id=normalized_id)
                    if record:
                        output[normalized_id] = record
        return output

    def _relation_manual_user_record(self, *, record_id: str) -> dict | None:
        """Load a locally managed Agent for the shared relation engine."""
        # Lightweight relation lookups (including schema previews) can use a
        # manager shell without a database bootstrap. In that case there is no
        # local directory to consult, which is equivalent to no matching Agent.
        if not hasattr(self, "_bootstrap_completed"):
            return None
        manual_user = self.get_manual_directory_user(record_id=record_id)
        if not manual_user:
            return None
        return {
            "id": str(manual_user.get("id") or ""),
            "service_code": "utilisateurs",
            "values": {
                "display_name": str(manual_user.get("display_name") or ""),
                "login": str(manual_user.get("login") or ""),
                "mail": str(manual_user.get("email") or ""),
                "status": str(manual_user.get("status") or "Actif"),
            },
            "children": [],
            "created_at": str(manual_user.get("created_at") or ""),
            "updated_at": str(manual_user.get("updated_at") or ""),
        }

    def list_manual_directory_users(self, *, record_id: str = "", include_trashed: bool = False) -> list[dict]:
        normalized_record_id = str(record_id or "").strip()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT id, login, display_name, email, sync_status, trashed_at, trash_reason, created_at, updated_at
                        FROM directory_users
                        WHERE source_kind = 'manual'
                          AND (%s = 1 OR COALESCE(sync_status, 'active') <> 'trashed')
                          AND (%s = '' OR id = %s)
                        ORDER BY display_name ASC, login ASC, id ASC
                        """,
                        (1 if include_trashed else 0, normalized_record_id, normalized_record_id),
                    )
                    rows = cursor.fetchall() or []
        return [
            {
                "id": str(row[0] or ""),
                "login": str(row[1] or ""),
                "display_name": str(row[2] or ""),
                "email": str(row[3] or ""),
                "status": "Corbeille" if str(row[4] or "").lower() == "trashed" else ("Desactive" if str(row[4] or "").lower() == "disabled" else "Actif"),
                "sync_status": str(row[4] or "active"),
                "trashed_at": str(row[5] or ""),
                "trash_reason": str(row[6] or ""),
                "created_at": str(row[7] or ""),
                "updated_at": str(row[8] or ""),
            }
            for row in rows
        ]

    def get_manual_directory_user(self, *, record_id: str) -> dict | None:
        return next(iter(self.list_manual_directory_users(record_id=record_id)), None)

    def save_manual_directory_user(self, *, values: dict[str, str], record_id: str = "") -> dict:
        normalized_record_id = str(record_id or "").strip() or uuid.uuid4().hex
        display_name = str((values or {}).get("display_name") or (values or {}).get("identity") or "").strip()
        login = str((values or {}).get("login") or "").strip()
        email = str((values or {}).get("mail") or (values or {}).get("email") or "").strip()
        status = "disabled" if str((values or {}).get("status") or "Actif").strip().lower() == "desactive" else "active"
        if not display_name:
            raise ValueError("L'identite de l'Agent est obligatoire.")
        now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT COUNT(*) FROM directory_users WHERE id = %s AND source_kind = 'manual'", (normalized_record_id,))
                    exists = int((cursor.fetchone() or (0,))[0] or 0) > 0
                    if exists:
                        cursor.execute(
                            """UPDATE directory_users
                               SET login = %s, display_name = %s, email = %s, sync_status = %s, updated_at = %s
                               WHERE id = %s AND source_kind = 'manual'""",
                            (login, display_name, email, status, now_iso, normalized_record_id),
                        )
                    else:
                        cursor.execute(
                            """INSERT INTO directory_users(
                                   id, organization_unit_id, login, display_name, first_name, last_name, email,
                                   source_kind, external_id, distinguished_name, sync_status, trashed_at,
                                   trash_reason, synced_at, created_at, updated_at
                               ) VALUES (%s, NULL, %s, %s, '', '', %s, 'manual', %s, '', %s, NULL, '', NULL, %s, %s)""",
                            (normalized_record_id, login, display_name, email, normalized_record_id, status, now_iso, now_iso),
                        )
                conn.commit()
        return self.get_manual_directory_user(record_id=normalized_record_id) or {}

    @classmethod
    def _directory_path_label(cls, dn: str, fallback: str = "") -> str:
        values = [
            part.split("=", 1)[1].replace("\\,", ",").strip()
            for part in reversed(cls._split_directory_dn(dn))
            if part.upper().startswith("OU=")
        ]
        return " / ".join(value for value in values if value) or str(fallback or "").strip()

    def _relation_manual_service_record(self, *, record_id: str) -> dict | None:
        """Load a locally managed Service for the shared relation engine."""
        normalized_record_id = str(record_id or "").strip()
        if not normalized_record_id:
            return None
        manual_service = self.get_manual_organization_unit(record_id=normalized_record_id)
        if manual_service:
            return {
                "id": str(manual_service.get("id") or ""),
                "service_code": "services",
                "values": {
                    "name": str(manual_service.get("name") or ""),
                    "path_label": f"Manuel / {str(manual_service.get('name') or manual_service.get('code') or '')}",
                    "code": str(manual_service.get("code") or ""),
                    "description": str(manual_service.get("description") or ""),
                    "manager": str(manual_service.get("manager") or ""),
                },
                "children": [],
                "created_at": str(manual_service.get("created_at") or ""),
                "updated_at": str(manual_service.get("updated_at") or ""),
            }
        return None

    def list_manual_organization_units(self, *, record_id: str = "") -> list[dict]:
        normalized_record_id = str(record_id or "").strip()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT id, code, name, display_path, distinguished_name, created_at, updated_at
                        FROM organization_units
                        WHERE source_kind = 'manual'
                          AND COALESCE(sync_status, 'active') <> 'trashed'
                          AND (%s = '' OR id = %s)
                        ORDER BY name ASC, id ASC
                        """,
                        (normalized_record_id, normalized_record_id),
                    )
                    rows = cursor.fetchall() or []
        return [
            {
                "id": str(row[0] or ""),
                "code": str(row[1] or ""),
                "name": str(row[2] or ""),
                "description": str(row[3] or ""),
                "manager": "",
                "distinguished_name": str(row[4] or ""),
                "created_at": str(row[5] or ""),
                "updated_at": str(row[6] or ""),
            }
            for row in rows
        ]

    def get_manual_organization_unit(self, *, record_id: str) -> dict | None:
        return next(iter(self.list_manual_organization_units(record_id=record_id)), None)

    def save_manual_organization_unit(self, *, values: dict[str, str], record_id: str = "") -> dict:
        normalized_record_id = str(record_id or "").strip() or uuid.uuid4().hex
        name = str((values or {}).get("name") or "").strip()
        if not name:
            raise ValueError("Le nom du Service est obligatoire.")
        code = str((values or {}).get("code") or "").strip()
        description = str((values or {}).get("description") or "").strip()
        now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT COUNT(*) FROM organization_units WHERE id = %s AND source_kind = 'manual'", (normalized_record_id,))
                    exists = int((cursor.fetchone() or (0,))[0] or 0) > 0
                    if exists:
                        cursor.execute(
                            """
                            UPDATE organization_units
                            SET code = %s, name = %s, display_path = %s, updated_at = %s
                            WHERE id = %s AND source_kind = 'manual'
                            """,
                            (code, name, description, now_iso, normalized_record_id),
                        )
                    else:
                        cursor.execute(
                            """
                            INSERT INTO organization_units(
                                id, parent_id, code, name, display_path, source_kind,
                                external_id, distinguished_name, sync_status, trashed_at,
                                trash_reason, synced_at, created_at, updated_at
                            ) VALUES (%s, NULL, %s, %s, %s, 'manual', %s, '', 'active', NULL, '', NULL, %s, %s)
                            """,
                            (normalized_record_id, code, name, description, normalized_record_id, now_iso, now_iso),
                        )
                conn.commit()
        return self.get_manual_organization_unit(record_id=normalized_record_id) or {}

    def _system_relation_record_from_entry(self, *, service_code: str, entry: dict) -> dict | None:
        target_kind = self.relation_system_entity_target_kind(service_code)
        if not target_kind:
            return None
        if target_kind == "organizational_units" and self.is_directory_service_suppressed(record_id=str(entry.get("external_id") or entry.get("id") or "")):
            return None
        payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
        if target_kind == "organizational_units":
            distinguished_name = self._payload_first_text(payload, "distinguishedName", "dn")
            ou_names = [
                part.split("=", 1)[1].replace("\\,", ",").strip()
                for part in self._split_directory_dn(distinguished_name)
                if part.upper().startswith("OU=")
            ]
            if len(ou_names) <= 1 or any(self.normalize_directory_label(name) in self.TECHNICAL_ACTIVE_DIRECTORY_OU_NAMES for name in ou_names):
                return None
        if target_kind == "users":
            account_control = self._payload_first_text(payload, "userAccountControl")
            try:
                is_disabled = bool(int(account_control or "0") & 2)
            except ValueError:
                is_disabled = False
            external_id = str(entry.get("external_id") or entry.get("id") or "").strip()
            cached_label = str(entry.get("display_label") or "").strip()
            directory_label = self._payload_first_text(
                payload,
                "displayName",
                "cn",
                "name",
                "sAMAccountName",
                "userPrincipalName",
            )
            # Older AD cache rows occasionally used the immutable external id as
            # their display label. Prefer a real directory attribute in that case;
            # relation cards must never expose an opaque identifier when a name is
            # available.
            display_name = directory_label if directory_label and cached_label == external_id else (cached_label or directory_label)
            values = {
                "display_name": display_name,
                "login": self._payload_first_text(payload, "sAMAccountName", "userPrincipalName", "cn"),
                "mail": self._payload_first_text(payload, "mail", "userPrincipalName"),
                "distinguished_name": self._payload_first_text(payload, "distinguishedName", "dn"),
                "status": "Desactive" if is_disabled else "Actif",
            }
            mapped_values = payload.get("__sync_module_values", {}).get("directory_agents", {}) if isinstance(payload.get("__sync_module_values"), dict) else {}
        else:
            distinguished_name = self._payload_first_text(payload, "distinguishedName", "dn")
            name = str(entry.get("display_label") or "")
            values = {
                "name": name,
                "path_label": self._directory_path_label(distinguished_name, name),
                "code": self._payload_first_text(payload, "ou", "name", "cn"),
                "description": self._payload_first_text(payload, "description"),
                "manager": self._payload_first_text(payload, "managedBy"),
                "distinguished_name": distinguished_name,
            }
            mapped_values = payload.get("__sync_module_values", {}).get("directory_services", {}) if isinstance(payload.get("__sync_module_values"), dict) else {}
        if isinstance(mapped_values, dict):
            # A selected-but-empty AD mapping must not erase the canonical
            # directory value used by every relation view.  Otherwise a valid
            # Agent is rendered as its opaque object GUID although its cached
            # display label and login are available.
            for key, value in mapped_values.items():
                normalized_key = str(key or "")
                normalized_value = str(value or "")
                if not normalized_key or (not normalized_value and normalized_key in values):
                    continue
                values[normalized_key] = normalized_value
        return {
            "id": str(entry.get("external_id") or entry.get("id") or ""),
            "service_code": self.normalize_relation_entity_code(service_code),
            "values": values,
            "children": [],
            "created_at": str(entry.get("synced_at") or ""),
            "updated_at": str(entry.get("synced_at") or ""),
        }

    @staticmethod
    def _payload_first_text(payload: dict, *keys: str) -> str:
        for key in keys:
            value = payload.get(key) if isinstance(payload, dict) else ""
            if isinstance(value, list):
                value = value[0] if value else ""
            value = str(value or "").strip()
            if value:
                return value
        return ""

    def _relation_record_exists(self, *, service_code: str, record_id: str) -> bool:
        normalized_service_code = self.normalize_relation_entity_code(service_code)
        if self.is_relation_system_entity_code(normalized_service_code):
            return self._system_relation_record(service_code=normalized_service_code, record_id=record_id) is not None
        return self.custom_service_record_exists(service_code=normalized_service_code, record_id=record_id, include_trashed=True)

    def _relation_linked_record_payload(self, *, service_code: str, record_id: str, active_only: bool = False) -> dict | None:
        normalized_service_code = self.normalize_relation_entity_code(service_code)
        if self.is_relation_system_entity_code(normalized_service_code):
            return self._system_relation_record(service_code=normalized_service_code, record_id=record_id)
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, service_code, payload_json, created_at, updated_at
                    FROM custom_service_records
                    WHERE id = %s AND service_code = %s
                      AND (%s = 0 OR COALESCE(sync_status, 'active') <> 'trashed')
                    LIMIT 1
                    """,
                    (str(record_id or "").strip(), normalized_service_code, int(active_only)),
                )
                row = cursor.fetchone()
        if not row:
            return None
        record_id_value, linked_service, payload_json, created_at, updated_at = row
        return {
            "id": str(record_id_value or ""),
            "service_code": str(linked_service or normalized_service_code),
            "values": self._decode_json_map(payload_json),
            "children": [],
            "created_at": str(created_at or ""),
            "updated_at": str(updated_at or ""),
        }

    def _validate_relation_unique_value(
        self,
        *,
        relation: dict,
        source_record_id: str,
        target_record_id: str,
        source_values: dict | None = None,
    ) -> None:
        """Ensure a configured source-field value is unique for one linked target."""
        field_key = str((relation or {}).get("unique_value_field_key") or "").strip().lower()
        relation_id = int((relation or {}).get("id") or 0)
        if not field_key or relation_id <= 0:
            return
        source_record = (
            {"values": source_values}
            if isinstance(source_values, dict)
            else self._relation_linked_record_payload(
                service_code=str((relation or {}).get("source_service_code") or ""),
                record_id=source_record_id,
            )
        ) or {}
        value = str((source_record.get("values") or {}).get(field_key) or "").strip()
        if not value:
            return
        existing_links = self.list_custom_service_record_relation_links(
            service_code=str((relation or {}).get("target_service_code") or ""),
            record_id=target_record_id,
            relation_id=relation_id,
        )
        for link in existing_links:
            linked_record = link.get("linked_record") if isinstance(link, dict) else {}
            linked_id = str((linked_record or {}).get("id") or "").strip()
            linked_value = str(((linked_record or {}).get("values") or {}).get(field_key) or "").strip()
            if linked_id and linked_id != str(source_record_id or "").strip() and linked_value == value:
                source_label = self._custom_service_relation_entity_label(
                    str((relation or {}).get("source_service_code") or "")
                )
                target_label = self._custom_service_relation_entity_label(
                    str((relation or {}).get("target_service_code") or "")
                )
                raise ValueError(
                    f"La valeur « {value} » du champ « {field_key} » est deja attribuee a cette fiche « {target_label} ». "
                    f"Regle de la relation « {source_label} → {target_label} » : une meme valeur ne peut apparaitre "
                    f"qu'une fois pour chaque fiche « {target_label} », mais elle peut etre reutilisee sur une autre fiche « {target_label} »."
                )

    def _validate_relation_unique_value_update(self, *, service_code: str, record_id: str, values: dict) -> None:
        normalized_service = str(service_code or "").strip().lower()
        if not normalized_service or not str(record_id or "").strip():
            return
        for relation in self.list_custom_service_relations(service_code=normalized_service):
            if (
                str(relation.get("source_service_code") or "").strip().lower() != normalized_service
                or not bool(relation.get("is_active", True))
                or not str(relation.get("unique_value_field_key") or "").strip()
            ):
                continue
            for link in self.list_custom_service_record_relation_links(
                service_code=normalized_service,
                record_id=record_id,
                relation_id=int(relation.get("id") or 0),
            ):
                target_id = str((link or {}).get("target_record_id") or "").strip()
                if target_id:
                    self._validate_relation_unique_value(
                        relation=relation,
                        source_record_id=record_id,
                        target_record_id=target_id,
                        source_values=values,
                    )

    def _relationship_inheritance_relation_id(self, service_code: str) -> int:
        service = self.get_custom_service(code=service_code) or {}
        raw_config = str(service.get("treeview_config") or "").strip()
        try:
            config = json.loads(raw_config) if raw_config else {}
        except (TypeError, ValueError):
            return 0
        inheritance = config.get("relationship_inheritance") if isinstance(config, dict) else {}
        if not isinstance(inheritance, dict) or not bool(inheritance.get("enabled")):
            return 0
        try:
            return max(0, int(inheritance.get("relation_id") or 0))
        except (TypeError, ValueError):
            return 0

    def _inherited_service_record_ids(
        self,
        *,
        service_code: str,
        record_id: str,
        required_relation_id: int = 0,
        visited: set[tuple[str, str]] | None = None,
        depth: int = 0,
    ) -> set[str]:
        """Resolve Services reached by the configured inheritance path.

        The traversal intentionally mirrors the client-side display: the first
        relation is explicit in the module configuration, then active custom
        relations are followed until the system Services directory is reached.
        """
        code = self.normalize_relation_entity_code(service_code)
        normalized_record_id = str(record_id or "").strip()
        seen = visited if visited is not None else set()
        visit_key = (code, normalized_record_id)
        if not code or not normalized_record_id or depth > 8 or visit_key in seen:
            return set()
        seen.add(visit_key)
        relation_id = int(required_relation_id or 0)
        if depth == 0:
            if relation_id <= 0:
                relation_id = self._relationship_inheritance_relation_id(code)
            if relation_id <= 0:
                return set()
        services: set[str] = set()
        relations = [
            relation for relation in self.list_custom_service_relations(service_code=code)
            if bool(relation.get("is_active", True))
            and (depth > 0 or int(relation.get("id") or 0) == relation_id)
        ]
        for relation in relations:
            source = self.normalize_relation_entity_code(str(relation.get("source_service_code") or ""))
            target = self.normalize_relation_entity_code(str(relation.get("target_service_code") or ""))
            if code not in {source, target}:
                continue
            linked_code = target if code == source else source
            links = self.list_custom_service_record_relation_links(
                service_code=code,
                record_id=normalized_record_id,
                relation_id=int(relation.get("id") or 0),
            )
            for link in links:
                linked_record = link.get("linked_record") if isinstance(link, dict) else {}
                linked_id = str((linked_record or {}).get("id") or "").strip()
                if not linked_id:
                    continue
                if linked_code == "services":
                    services.add(linked_id)
                elif not self.is_relation_system_entity_code(linked_code):
                    services.update(self._inherited_service_record_ids(
                        service_code=linked_code,
                        record_id=linked_id,
                        visited=seen,
                        depth=depth + 1,
                    ))
        return services

    def _inherited_agent_ids_for_record(self, *, service_code: str, record_id: str) -> set[str]:
        service_ids = self._inherited_service_record_ids(service_code=service_code, record_id=record_id)
        agent_ids: set[str] = set()
        for service_id in service_ids:
            for relation in self.list_custom_service_relations(service_code="services"):
                if not bool(relation.get("is_active", True)):
                    continue
                source = self.normalize_relation_entity_code(str(relation.get("source_service_code") or ""))
                target = self.normalize_relation_entity_code(str(relation.get("target_service_code") or ""))
                if "services" not in {source, target}:
                    continue
                linked_code = target if source == "services" else source
                if linked_code != "utilisateurs":
                    continue
                for link in self.list_custom_service_record_relation_links(
                    service_code="services",
                    record_id=service_id,
                    relation_id=int(relation.get("id") or 0),
                ):
                    linked_record = link.get("linked_record") if isinstance(link, dict) else {}
                    values = (linked_record or {}).get("values") if isinstance(linked_record, dict) else {}
                    status = str((values or {}).get("status") or "").strip().lower()
                    if status in {"desactive", "désactivé", "desactivee", "désactivée", "inactive", "inactif", "disabled"}:
                        continue
                    agent_id = str((linked_record or {}).get("id") or "").strip()
                    if agent_id:
                        agent_ids.add(agent_id)
        return agent_ids

    def _direct_system_service_ids(self, *, service_code: str, record_id: str) -> set[str]:
        """Return Services directly related to a record through any active relation."""
        service_ids: set[str] = set()
        normalized_service_code = self.normalize_relation_entity_code(service_code)
        for relation in self.list_custom_service_relations(service_code=normalized_service_code):
            if not bool(relation.get("is_active", True)):
                continue
            source = self.normalize_relation_entity_code(str(relation.get("source_service_code") or ""))
            target = self.normalize_relation_entity_code(str(relation.get("target_service_code") or ""))
            if normalized_service_code not in {source, target}:
                continue
            linked_code = target if source == normalized_service_code else source
            if linked_code != "services":
                continue
            for link in self.list_custom_service_record_relation_links(
                service_code=normalized_service_code,
                record_id=record_id,
                relation_id=int(relation.get("id") or 0),
            ):
                linked_id = str((link.get("linked_record") or {}).get("id") or "").strip()
                if linked_id:
                    service_ids.add(linked_id)
        return service_ids

    def _validate_relation_shared_candidate(
        self,
        *,
        relation: dict,
        source_record_id: str,
        target_record_id: str,
    ) -> None:
        """Validate a filtered target against links already chosen on the source.

        A relation can opt into this rule when its candidates must share a
        previously selected related record.  It is deliberately independent of
        module names: ``Code -> Agent`` via a Copier and ``Licence -> Agent``
        via a Workstation follow the same algorithm.
        """
        if not bool(relation.get("filter_candidates_by_shared_relation", False)):
            return
        source_service = self.normalize_relation_entity_code(str(relation.get("source_service_code") or ""))
        target_service = self.normalize_relation_entity_code(str(relation.get("target_service_code") or ""))
        relation_id = int(relation.get("id") or 0)
        if not source_service or not target_service or relation_id <= 0:
            return
        source_relations = [
            item for item in self.list_custom_service_relations(service_code=source_service)
            if int(item.get("id") or 0) != relation_id
            and self.normalize_relation_entity_code(str(item.get("source_service_code") or "")) == source_service
            and bool(item.get("is_active", True))
        ]
        for source_relation in source_relations:
            intermediate_service = self.normalize_relation_entity_code(str(source_relation.get("target_service_code") or ""))
            if not intermediate_service or intermediate_service == target_service:
                continue
            source_related_ids = {
                str((link.get("linked_record") or {}).get("id") or "").strip()
                for link in self.list_custom_service_record_relation_links(
                    service_code=source_service,
                    record_id=source_record_id,
                    relation_id=int(source_relation.get("id") or 0),
                )
            }
            source_related_ids.discard("")
            if not source_related_ids:
                continue
            candidate_relations = [
                item for item in self.list_custom_service_relations(service_code=target_service)
                if bool(item.get("is_active", True))
                and {
                    self.normalize_relation_entity_code(str(item.get("source_service_code") or "")),
                    self.normalize_relation_entity_code(str(item.get("target_service_code") or "")),
                }
                == {target_service, intermediate_service}
            ]
            target_related_ids = {
                str((link.get("linked_record") or {}).get("id") or "").strip()
                for candidate_relation in candidate_relations
                for link in self.list_custom_service_record_relation_links(
                    service_code=target_service,
                    record_id=target_record_id,
                    relation_id=int(candidate_relation.get("id") or 0),
                )
            }
            target_related_ids.discard("")
            inherited_target_ids = set()
            if target_service == "utilisateurs":
                target_service_ids = self._direct_system_service_ids(
                    service_code=target_service,
                    record_id=target_record_id,
                )
                for source_related_id in source_related_ids:
                    inherited_service_ids = self._inherited_service_record_ids(
                        service_code=intermediate_service,
                        record_id=source_related_id,
                    )
                    direct_service_ids = self._direct_system_service_ids(
                        service_code=intermediate_service,
                        record_id=source_related_id,
                    )
                    if target_service_ids.intersection(inherited_service_ids | direct_service_ids):
                        return
                    inherited_target_ids.update(self._inherited_agent_ids_for_record(
                        service_code=intermediate_service,
                        record_id=source_related_id,
                    ))
            if not source_related_ids.intersection(target_related_ids) and str(target_record_id or "").strip() not in inherited_target_ids:
                source_label = self._custom_service_relation_entity_label(source_service)
                target_label = self._custom_service_relation_entity_label(target_service)
                intermediate_label = self._custom_service_relation_entity_label(intermediate_service)
                raise ValueError(
                    f"Relation incompatible : l'element « {target_label} » selectionne ne partage aucune fiche "
                    f"« {intermediate_label} » avec la fiche « {source_label} ». La relation « {source_label} → {target_label} » est configuree "
                    f"pour filtrer les choix par relation commune. Verifiez les liens « {source_label} → "
                    f"{intermediate_label} » et « {target_label} → {intermediate_label} »."
                )

    def related_custom_service_record_ids(self, *, service_code: str, record_ids: list[str], relation: dict) -> dict[str, list[str]]:
        """Resolve custom record endpoints in one query for an inventory page."""
        result = {record_id: [] for record_id in record_ids}
        if not record_ids or not relation.get("is_active") or service_code not in (
            relation["source_service_code"], relation["target_service_code"]
        ):
            return result
        self._ensure_database()
        current_is_source = relation["source_service_code"] == service_code
        owner_column, linked_column = (
            ("source_record_id", "target_record_id") if current_is_source
            else ("target_record_id", "source_record_id")
        )
        linked_code = relation["target_service_code"] if current_is_source else relation["source_service_code"]
        placeholders = ",".join(["%s"] * len(record_ids))
        with self._lock, self._connect() as conn, conn.cursor() as cursor:
            cursor.execute(
                f"""SELECT l.{owner_column}, l.{linked_column}
                    FROM custom_service_relation_links l
                    JOIN custom_service_records owner ON owner.id=l.{owner_column} AND owner.service_code=%s
                    JOIN custom_service_records linked ON linked.id=l.{linked_column} AND linked.service_code=%s
                    WHERE l.relation_id=%s AND l.{owner_column} IN ({placeholders})
                    AND COALESCE(owner.sync_status,'active') <> 'trashed' AND owner.trashed_at IS NULL
                    AND COALESCE(linked.sync_status,'active') <> 'trashed' AND linked.trashed_at IS NULL
                    ORDER BY l.id""",
                (service_code, linked_code, relation["id"], *record_ids),
            )
            for owner_id, linked_id in cursor.fetchall():
                result[str(owner_id)].append(str(linked_id))
        return result

    def list_custom_service_record_relation_links(self, *, service_code: str, record_id: str, relation_id: int, require_single: bool = False) -> list[dict]:
        normalized_service_code = self.normalize_relation_entity_code(service_code)
        normalized_record_id = str(record_id or "").strip()
        normalized_relation_id = int(relation_id or 0)
        relation = self._get_custom_service_relation_by_id(relation_id=normalized_relation_id)
        if relation is None:
            raise ValueError("Relation introuvable.")
        if not bool(relation.get("is_active", True)):
            raise ValueError("Relation inactive.")
        source_service = str(relation.get("source_service_code") or "").strip().lower()
        target_service = str(relation.get("target_service_code") or "").strip().lower()
        if normalized_service_code not in {source_service, target_service}:
            raise ValueError("Relation incompatible avec ce service.")
        current_is_source = normalized_service_code == source_service
        linked_service_code = target_service if current_is_source else source_service
        join_column = "target_record_id" if current_is_source else "source_record_id"
        where_column = "source_record_id" if current_is_source else "target_record_id"
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT l.id, l.relation_id, l.source_record_id, l.target_record_id,
                               l.created_at, l.updated_at
                        FROM custom_service_relation_links l
                        WHERE l.relation_id = %s
                          AND l.{where_column} = %s
                          AND l.{join_column} <> ''
                        ORDER BY l.updated_at DESC, l.id DESC
                        {"LIMIT 2" if require_single else ""}
                        """,
                        (normalized_relation_id, normalized_record_id),
                    )
                    rows = cursor.fetchall()
        if require_single and len(rows) != 1:
            raise ValueError("La relation doit désigner exactement une fiche.")
        linked_record_ids = [
            str((target_record_id if current_is_source else source_record_id) or "").strip()
            for _link_id, _rel_id, source_record_id, target_record_id, _created_at, _updated_at in rows
        ]
        linked_service_is_system = self.is_relation_system_entity_code(linked_service_code)
        system_linked_records = (
            self._system_relation_records_map(service_code=linked_service_code, record_ids=linked_record_ids)
            if linked_service_is_system
            else {}
        )
        output: list[dict] = []
        for (
            link_id,
            rel_id,
            source_record_id,
            target_record_id,
            link_created_at,
            link_updated_at,
        ) in rows:
            linked_record_id = target_record_id if current_is_source else source_record_id
            linked_record = (
                system_linked_records.get(str(linked_record_id or "").strip())
                if linked_service_is_system
                else self._relation_linked_record_payload(
                    service_code=linked_service_code,
                    record_id=linked_record_id,
                    active_only=require_single,
                )
            )
            if linked_record is None:
                continue
            output.append(
                {
                    "id": int(link_id or 0),
                    "relation_id": int(rel_id or 0),
                    "source_record_id": str(source_record_id or ""),
                    "target_record_id": str(target_record_id or ""),
                    "linked_service_code": str(linked_service_code),
                    "linked_record": linked_record,
                    "created_at": str(link_created_at or ""),
                    "updated_at": str(link_updated_at or ""),
                }
            )
        return output

    def list_custom_service_relation_links_for_record_ids(
        self,
        *,
        service_code: str,
        record_ids: list[str],
        relation_id: int,
    ) -> dict[str, list[dict]]:
        normalized_service_code = self.normalize_relation_entity_code(service_code)
        normalized_record_ids = list(dict.fromkeys(str(item or "").strip() for item in list(record_ids or []) if str(item or "").strip()))
        normalized_relation_id = int(relation_id or 0)
        if not normalized_record_ids or normalized_relation_id <= 0:
            return {}
        relation = self._get_custom_service_relation_by_id(relation_id=normalized_relation_id)
        if relation is None or not bool(relation.get("is_active", True)):
            return {}
        source_service = str(relation.get("source_service_code") or "").strip().lower()
        target_service = str(relation.get("target_service_code") or "").strip().lower()
        if normalized_service_code not in {source_service, target_service}:
            return {}
        current_is_source = normalized_service_code == source_service
        linked_service_code = target_service if current_is_source else source_service
        join_column = "target_record_id" if current_is_source else "source_record_id"
        where_column = "source_record_id" if current_is_source else "target_record_id"
        placeholders = ",".join(["%s"] * len(normalized_record_ids))
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT l.id, l.relation_id, l.source_record_id, l.target_record_id,
                               l.created_at, l.updated_at
                        FROM custom_service_relation_links l
                        WHERE l.relation_id = %s
                          AND l.{where_column} IN ({placeholders})
                          AND l.{join_column} <> ''
                        ORDER BY l.updated_at DESC, l.id DESC
                        """,
                        [normalized_relation_id, *normalized_record_ids],
                    )
                    rows = cursor.fetchall() or []
        linked_record_ids = [
            str((row[3] if current_is_source else row[2]) or "").strip()
            for row in rows
            if str((row[3] if current_is_source else row[2]) or "").strip()
        ]
        linked_is_system = self.is_relation_system_entity_code(linked_service_code)
        system_linked_records = (
            self._system_relation_records_map(service_code=linked_service_code, record_ids=linked_record_ids)
            if linked_is_system
            else {}
        )
        output: dict[str, list[dict]] = {record_id: [] for record_id in normalized_record_ids}
        for link_id, rel_id, source_record_id, target_record_id, link_created_at, link_updated_at in rows:
            current_record_id = str((source_record_id if current_is_source else target_record_id) or "").strip()
            linked_record_id = str((target_record_id if current_is_source else source_record_id) or "").strip()
            linked_record = (
                system_linked_records.get(linked_record_id)
                if linked_is_system
                else self._relation_linked_record_payload(service_code=linked_service_code, record_id=linked_record_id)
            )
            if not current_record_id or linked_record is None:
                continue
            output.setdefault(current_record_id, []).append({
                "id": int(link_id or 0),
                "relation_id": int(rel_id or 0),
                "source_record_id": str(source_record_id or ""),
                "target_record_id": str(target_record_id or ""),
                "linked_service_code": str(linked_service_code),
                "linked_record": linked_record,
                "created_at": str(link_created_at or ""),
                "updated_at": str(link_updated_at or ""),
            })
        return output

    def save_custom_service_record_relation_link(
        self,
        *,
        service_code: str,
        record_id: str,
        relation_id: int,
        linked_record_id: str,
        changed_by: str = "",
    ) -> dict:
        normalized_service_code = self.normalize_relation_entity_code(service_code)
        normalized_record_id = str(record_id or "").strip()
        normalized_linked_record_id = str(linked_record_id or "").strip()
        normalized_relation_id = int(relation_id or 0)
        relation = self._get_custom_service_relation_by_id(relation_id=normalized_relation_id)
        if relation is None:
            raise ValueError("Relation introuvable.")
        if not bool(relation.get("is_active", True)):
            raise ValueError("Relation inactive.")
        source_service = str(relation.get("source_service_code") or "").strip().lower()
        target_service = str(relation.get("target_service_code") or "").strip().lower()
        if normalized_service_code == source_service:
            source_record_id = normalized_record_id
            target_record_id = normalized_linked_record_id
        elif normalized_service_code == target_service:
            source_record_id = normalized_linked_record_id
            target_record_id = normalized_record_id
        else:
            raise ValueError("Relation incompatible avec ce service.")
        if not source_record_id or not target_record_id:
            raise ValueError("Fiche liee invalide.")
        source_allows_many, target_allows_many = self._custom_service_relation_cardinality_limits(
            str(relation.get("cardinality") or relation.get("relation_type") or "many_to_one")
        )
        with MariaDBFileManager._lock:
            self._ensure_database()
            if not self._relation_record_exists(service_code=source_service, record_id=source_record_id):
                raise ValueError("Fiche source introuvable.")
            if not self._relation_record_exists(service_code=target_service, record_id=target_record_id):
                raise ValueError("Fiche cible introuvable.")
            self._validate_relation_unique_value(
                relation=relation,
                source_record_id=source_record_id,
                target_record_id=target_record_id,
            )
            self._validate_relation_shared_candidate(
                relation=relation,
                source_record_id=source_record_id,
                target_record_id=target_record_id,
            )
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT id FROM custom_service_relation_links WHERE relation_id = %s AND source_record_id = %s AND target_record_id = %s LIMIT 1",
                        (normalized_relation_id, source_record_id, target_record_id),
                    )
                    link_exists = cursor.fetchone() is not None
                    if not source_allows_many:
                        cursor.execute(
                            """
                            SELECT COUNT(*)
                            FROM custom_service_relation_links
                            WHERE relation_id = %s
                              AND source_record_id = %s
                              AND target_record_id <> %s
                            """,
                            (normalized_relation_id, source_record_id, target_record_id),
                        )
                        if int((cursor.fetchone() or (0,))[0] or 0) > 0:
                            raise ValueError(self._custom_service_relation_capacity_message(
                                relation=relation,
                                limited_side="source",
                            ))
                    if not target_allows_many:
                        cursor.execute(
                            """
                            SELECT COUNT(*)
                            FROM custom_service_relation_links
                            WHERE relation_id = %s
                              AND target_record_id = %s
                              AND source_record_id <> %s
                            """,
                            (normalized_relation_id, target_record_id, source_record_id),
                        )
                        if int((cursor.fetchone() or (0,))[0] or 0) > 0:
                            raise ValueError(self._custom_service_relation_capacity_message(
                                relation=relation,
                                limited_side="target",
                            ))
                    cursor.execute(
                        """
                        INSERT INTO custom_service_relation_links(relation_id, source_record_id, target_record_id)
                        VALUES (%s, %s, %s)
                        ON DUPLICATE KEY UPDATE updated_at = CURRENT_TIMESTAMP
                        """,
                        (normalized_relation_id, source_record_id, target_record_id),
                    )
                    if bool(relation.get("track_history", False)) and not link_exists:
                        cursor.execute(
                            "INSERT INTO custom_service_record_history(service_code, record_id, field_key, old_value, new_value, changed_at, changed_by, change_source) VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP, %s, 'relation')",
                            (source_service, source_record_id, f"__relation_{normalized_relation_id}", "", target_record_id, str(changed_by or "")),
                        )
                conn.commit()
        links = self.list_custom_service_record_relation_links(
            service_code=normalized_service_code,
            record_id=normalized_record_id,
            relation_id=normalized_relation_id,
        )
        return next(
            (
                row
                for row in links
                if str(row.get("source_record_id") or "") == source_record_id
                and str(row.get("target_record_id") or "") == target_record_id
            ),
            {},
        )

    def _custom_service_relation_link_is_active_directory_agent_email(
        self,
        cursor,
        *,
        source_service: str,
        target_service: str,
        source_record_id: str,
        target_record_id: str,
    ) -> bool:
        if str(source_service or "").strip().lower() != "utilisateurs":
            return False
        if str(target_service or "").strip().lower() != "emails":
            return False
        cursor.execute(
            """
            SELECT payload_json
            FROM sync_source_cache_entries
            WHERE source_kind = 'active_directory'
              AND target_kind = 'users'
              AND external_id = %s
            LIMIT 1
            """,
            (str(source_record_id or "").strip(),),
        )
        agent_row = cursor.fetchone()
        if not agent_row:
            return False
        try:
            agent_payload = json.loads((agent_row[0] if isinstance(agent_row, tuple) else agent_row.get("payload_json")) or "{}")
        except Exception:
            agent_payload = {}
        ad_addresses = {
            str(item.get("address") or "").strip().lower()
            for item in self._payload_email_addresses(agent_payload if isinstance(agent_payload, dict) else {})
            if str(item.get("address") or "").strip()
        }
        if not ad_addresses:
            return False
        cursor.execute(
            """
            SELECT payload_json
            FROM custom_service_records
            WHERE service_code = 'emails'
              AND id = %s
            LIMIT 1
            """,
            (str(target_record_id or "").strip(),),
        )
        email_row = cursor.fetchone()
        if not email_row:
            return False
        try:
            email_values = json.loads((email_row[0] if isinstance(email_row, tuple) else email_row.get("payload_json")) or "{}")
        except Exception:
            email_values = {}
        email_address = self._normalize_email_address(
            self._payload_first_text(email_values if isinstance(email_values, dict) else {}, "address", "email", "mail", "device_login", "alias")
        )
        return bool(email_address and email_address in ad_addresses)

    def delete_custom_service_record_relation_link(
        self,
        *,
        service_code: str,
        record_id: str,
        relation_id: int,
        linked_record_id: str,
        changed_by: str = "",
    ) -> int:
        normalized_service_code = self.normalize_relation_entity_code(service_code)
        normalized_record_id = str(record_id or "").strip()
        normalized_linked_record_id = str(linked_record_id or "").strip()
        normalized_relation_id = int(relation_id or 0)
        relation = self._get_custom_service_relation_by_id(relation_id=normalized_relation_id)
        if relation is None:
            return 0
        source_service = str(relation.get("source_service_code") or "").strip().lower()
        target_service = str(relation.get("target_service_code") or "").strip().lower()
        if normalized_service_code == source_service:
            source_record_id = normalized_record_id
            target_record_id = normalized_linked_record_id
        elif normalized_service_code == target_service:
            source_record_id = normalized_linked_record_id
            target_record_id = normalized_record_id
        else:
            return 0
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    if self._custom_service_relation_link_is_active_directory_agent_email(
                        cursor,
                        source_service=source_service,
                        target_service=target_service,
                        source_record_id=source_record_id,
                        target_record_id=target_record_id,
                    ):
                        raise ValueError("Ce lien Agent / Email provient de la synchronisation AD et ne peut pas etre retire manuellement.")
                    if bool(relation.get("required", False)):
                        cursor.execute(
                            """
                            SELECT COUNT(*)
                            FROM custom_service_relation_links
                            WHERE relation_id = %s AND source_record_id = %s
                            """,
                            (normalized_relation_id, source_record_id),
                        )
                        if int((cursor.fetchone() or (0,))[0] or 0) <= 1:
                            raise ValueError("Ce lien est obligatoire : la fiche doit rester liee a au moins un element.")
                    cursor.execute(
                        """
                        DELETE FROM custom_service_relation_links
                        WHERE relation_id = %s AND source_record_id = %s AND target_record_id = %s
                        """,
                        (normalized_relation_id, source_record_id, target_record_id),
                    )
                    deleted = int(cursor.rowcount or 0)
                    if deleted > 0 and bool(relation.get("track_history", False)):
                        cursor.execute(
                            "INSERT INTO custom_service_record_history(service_code, record_id, field_key, old_value, new_value, changed_at, changed_by, change_source) VALUES (%s, %s, %s, %s, %s, CURRENT_TIMESTAMP, %s, 'relation')",
                            (source_service, source_record_id, f"__relation_{normalized_relation_id}", target_record_id, "", str(changed_by or "")),
                        )
                conn.commit()
                return deleted

    def save_custom_service(
        self,
        *,
        code: str,
        label: str,
        is_active: bool,
        credentials_enabled: bool,
        child_enabled: bool,
        child_label: str,
        sort_order: int,
        fields: List[dict],
        is_technical: bool = False,
        icon: str = "",
        color: str = "",
        treeview_config: str = "",
        owner_role_code: str = "",
        owner_subject: str = "",
        create_only: bool = False,
    ) -> dict:
        normalized_code = str(code or "").strip().lower()
        if not normalized_code:
            raise ValueError("Code service invalide.")
        is_active = bool(is_active) or bool(is_technical)
        if self.is_reserved_system_entity_code(normalized_code):
            raise ValueError("Ce nom est reserve a un module systeme et ne peut pas etre utilise comme service personnalise.")
        from monitoring.services.cartography import prepare_cartography_fields
        config = json.loads(treeview_config) if treeview_config else {}
        previous = {} if create_only else (self.get_custom_service(code=normalized_code) or {})
        fields = prepare_cartography_fields(list(fields or []), config.get("tile") or {}, list(previous.get("fields") or []))
        if "row_formatting" in (config.get("tile") or {}):
            from monitoring.services.conditional_formatting import normalize_row_formatting
            config["tile"]["row_formatting"] = normalize_row_formatting(config["tile"]["row_formatting"], fields)
        if "cartography" in (config.get("tile") or {}) or "row_formatting" in (config.get("tile") or {}):
            treeview_config = json.dumps(config, ensure_ascii=False)
        if "linked_views" in (config.get("tile") or {}):
            from monitoring.services.module_views import normalize_module_views
            config["tile"]["linked_views"] = normalize_module_views(config["tile"]["linked_views"], fields)
            treeview_config = json.dumps(config, ensure_ascii=False)
        normalized_fields = [
            dict(field or {})
            for field in list(fields or [])
            if str((field or {}).get("field_key") or "").strip().lower() not in {"device_login", "device_password"}
        ]
        normalized_fields = [
            {
                **field,
                "sort_order": int((index + 1) * 10),
            }
            for index, field in enumerate(normalized_fields)
        ]
        if self.is_system_custom_service_code(normalized_code):
            existing_system_service = self.get_custom_service(code=normalized_code)
            if existing_system_service is None:
                raise ValueError("Ce module systeme doit etre cree par le bootstrap.")

            def comparable_field_rows(raw_fields: list[dict]) -> list[tuple]:
                output = []
                for index, field in enumerate(list(raw_fields or [])):
                    output.append(
                        (
                            str(field.get("field_key") or "").strip().lower(),
                            str(field.get("label") or "").strip(),
                            str(field.get("field_kind") or "text").strip().lower(),
                            bool(field.get("required", False)),
                            str(field.get("options") or ""),
                            str(field.get("default_value") or ""),
                            int(field.get("sort_order") or ((index + 1) * 10)),
                            bool(field.get("show_in_list", True)),
                            bool(field.get("searchable", True)),
                            bool(field.get("unique_value", False)),
                            bool(field.get("track_history", False)),
                            bool(field.get("inline_editable", False)),
                            bool(field.get("batch_editable", False)),
                            bool(field.get("quick_filter", False)),
                            str(field.get("quick_filter_mode") or "exact"),
                            str(field.get("quick_filter_default") or "field_default"),
                            str(field.get("quick_filter_default_value") or ""),
                        )
                    )
                return output

            if any(
                (
                    str(label or "").strip() != str(existing_system_service.get("label") or "").strip(),
                    bool(is_technical) != bool(existing_system_service.get("is_technical", False)),
                    bool(credentials_enabled) != bool(existing_system_service.get("credentials_enabled", False)),
                    bool(child_enabled) != bool(existing_system_service.get("child_enabled", False)),
                    (str(child_label or "").strip() or "Elements lies")
                    != (str(existing_system_service.get("child_label") or "").strip() or "Elements lies"),
                    int(sort_order or 100) != int(existing_system_service.get("sort_order") or 100),
                    comparable_field_rows(normalized_fields) != comparable_field_rows(list(existing_system_service.get("fields") or [])),
                )
            ):
                raise ValueError("Ce module systeme ne peut etre modifie que pour afficher ou masquer sa tuile.")
            icon = str(existing_system_service.get("icon") or "").strip()
            color = str(existing_system_service.get("color") or "").strip()
            treeview_config = str(existing_system_service.get("treeview_config") or "").strip()
            is_technical = bool(existing_system_service.get("is_technical", False))
        now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    existing_row = None
                    if not create_only:
                        cursor.execute("SELECT is_technical FROM custom_services WHERE code = %s", (normalized_code,))
                        existing_row = cursor.fetchone()
                    was_technical = bool((existing_row or (False,))[0])
                    upsert_clause = "" if create_only else """
                        ON DUPLICATE KEY UPDATE
                            label=VALUES(label),
                            is_active=VALUES(is_active),
                            is_technical=VALUES(is_technical),
                            credentials_enabled=VALUES(credentials_enabled),
                            child_enabled=VALUES(child_enabled),
                            child_label=VALUES(child_label),
                            sort_order=VALUES(sort_order),
                            icon=VALUES(icon),
                            color=VALUES(color),
                            treeview_config=VALUES(treeview_config),
                            updated_at=VALUES(updated_at)
                    """
                    try:
                        cursor.execute(
                            f"""
                            INSERT INTO custom_services(
                                code, label, is_active, is_technical, credentials_enabled, child_enabled, child_label, sort_order,
                                icon, color, description, treeview_config, allow_export, allow_import, owner_role_code, owner_subject, created_at, updated_at
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            {upsert_clause}
                            """,
                            (
                                normalized_code,
                                str(label or "").strip(),
                                1 if bool(is_active) else 0,
                                1 if bool(is_technical) else 0,
                                1 if bool(credentials_enabled) else 0,
                                1 if bool(child_enabled) else 0,
                                str(child_label or "").strip() or "Elements lies",
                                int(sort_order or 0),
                                str(icon or "").strip(),
                                str(color or "").strip(),
                                "",
                                str(treeview_config or "").strip(),
                                1,
                                1,
                                str(owner_role_code or "").strip().lower(),
                                str(owner_subject or "").strip().lower(),
                                now_iso,
                                now_iso,
                            ),
                        )
                    except Exception as exc:
                        if create_only and pymysql is not None and isinstance(exc, pymysql.err.IntegrityError) and exc.args and exc.args[0] == 1062:
                            raise CustomServiceAlreadyExistsError("Un module utilise deja ce code.") from exc
                        raise
                    if bool(is_technical) and not was_technical:
                        cursor.execute(
                            """
                            INSERT INTO dashboard_preferences(dashboard_scope, card_id, sort_order, is_hidden, is_pinned)
                            VALUES (%s, %s, %s, %s, %s)
                            ON DUPLICATE KEY UPDATE
                                is_hidden = VALUES(is_hidden),
                                is_pinned = VALUES(is_pinned)
                            """,
                            ("portal", self._custom_service_module_code(normalized_code), 0, 1, 0),
                        )
                    from monitoring.storage.collector_store import CollectorStore
                    CollectorStore.check_schema(cursor,"custom",normalized_code,normalized_fields)
                    cursor.execute("DELETE FROM custom_service_fields WHERE service_code = %s", (normalized_code,))
                    if normalized_fields:
                        cursor.executemany(
                            """
                            INSERT INTO custom_service_fields(
                                service_code, field_key, label, field_kind, required, options, default_value, sort_order,
                                list_source_kind, shared_list_code, show_in_list, searchable, unique_value,
                                placeholder, help_text, min_value, max_value, track_history, inline_editable, batch_editable, quick_filter,
                                quick_filter_mode, quick_filter_default, quick_filter_default_value
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            [
                                (
                                    normalized_code,
                                    str(field.get("field_key") or "").strip().lower(),
                                    str(field.get("label") or "").strip(),
                                    str(field.get("field_kind") or "text").strip().lower(),
                                    1 if bool(field.get("required", False)) else 0,
                                    "" if is_entity_field(field) else str(field.get("options") or ""),
                                    str(field.get("default_value") or ""),
                                    int(field.get("sort_order") or 0),
                                    str(field.get("list_source_kind") or "local").strip().lower(),
                                    str(field.get("shared_list_code") or "").strip().lower(),
                                    1 if bool(field.get("show_in_list", True)) else 0,
                                    1 if bool(field.get("searchable", True)) else 0,
                                    1 if bool(field.get("unique_value", False)) else 0,
                                    str(field.get("placeholder") or ""),
                                    str(field.get("help_text") or ""),
                                    field.get("min_value") if field.get("min_value") not in ("", None) else None,
                                    field.get("max_value") if field.get("max_value") not in ("", None) else None,
                                    1 if bool(field.get("track_history", False)) else 0,
                                    1 if bool(field.get("inline_editable", False)) else 0,
                                    1 if bool(field.get("batch_editable", False)) else 0,
                                    1 if bool(field.get("quick_filter", False)) else 0,
                                    str(field.get("quick_filter_mode") or "exact").strip().lower(),
                                    str(field.get("quick_filter_default") or "field_default").strip().lower(),
                                    str(field.get("quick_filter_default_value") or "").strip(),
                                )
                                for field in normalized_fields
                            ],
                        )
                self._sync_custom_service_auth_modules(conn)
                conn.commit()
        saved = self.get_custom_service(code=normalized_code)
        if saved is None:
            raise ValueError("Service non persiste.")
        return saved

    def delete_custom_service(self, *, code: str) -> int:
        normalized = str(code or "").strip().lower()
        if not normalized:
            return 0
        if self.is_reserved_system_entity_code(normalized) or self.is_system_custom_service_code(normalized):
            raise ValueError("Ce module systeme ne peut pas etre supprime.")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    # The foreign keys installed on new databases already cascade these
                    # deletes.  Keeping the cleanup explicit also protects databases
                    # upgraded from an older schema where those constraints may be
                    # absent or have been disabled during a restore.
                    cursor.execute(
                        """
                        DELETE l
                        FROM custom_service_relation_links l
                        JOIN custom_service_relations r ON r.id = l.relation_id
                        WHERE r.source_service_code = %s OR r.target_service_code = %s
                        """,
                        (normalized, normalized),
                    )
                    cursor.execute(
                        """
                        DELETE h
                        FROM custom_service_record_history h
                        JOIN custom_service_relations r ON h.field_key = CONCAT('__relation_', r.id)
                        WHERE r.source_service_code = %s OR r.target_service_code = %s
                        """,
                        (normalized, normalized),
                    )
                    cursor.execute(
                        """
                        DELETE l
                        FROM custom_service_relation_links l
                        JOIN custom_service_records r ON r.id = l.source_record_id OR r.id = l.target_record_id
                        WHERE r.service_code = %s
                        """,
                        (normalized,),
                    )
                    cursor.execute(
                        """
                        DELETE FROM custom_service_relations
                        WHERE source_service_code = %s OR target_service_code = %s
                        """,
                        (normalized, normalized),
                    )
                    cursor.execute("DELETE FROM custom_service_records WHERE service_code = %s", (normalized,))
                    from monitoring.storage.collector_store import CollectorStore
                    CollectorStore.detach(cursor,"custom",normalized)
                    cursor.execute("DELETE FROM custom_services WHERE code = %s", (normalized,))
                    deleted = int(cursor.rowcount or 0)
                self._sync_custom_service_auth_modules(conn)
                conn.commit()
                return deleted

    def count_custom_service_records(self, *, service_code: str, include_trashed: bool = False) -> int:
        normalized_code = str(service_code or "").strip().lower()
        if not normalized_code:
            return 0
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM custom_service_records
                        WHERE service_code = %s
                          AND (%s = 1 OR COALESCE(sync_status, 'active') <> 'trashed')
                        """,
                        (normalized_code, 1 if include_trashed else 0),
                    )
                    row = cursor.fetchone()
        return int((row or (0,))[0] or 0)

    def count_sync_source_cache_entries(self, *, source_kind: str = "active_directory", target_kind: str = "") -> int:
        normalized_source = self._normalize_sync_profile_source_kind(source_kind)
        normalized_target = self._normalize_sync_cache_target_kind(target_kind) if target_kind else ""
        if not normalized_target:
            return 0
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM sync_source_cache_entries
                        WHERE source_kind = %s AND target_kind = %s
                        """,
                        (normalized_source, normalized_target),
                    )
                    row = cursor.fetchone()
        return int((row or (0,))[0] or 0)

    def list_custom_service_records(self, *, service_code: str, include_trashed: bool = False, record_id: str | None = None) -> List[dict]:
        normalized_code = str(service_code or "").strip().lower()
        record_filter = " AND id = %s" if record_id is not None else ""
        child_filter = " AND c.record_id = %s" if record_id is not None else ""
        ids = (record_id,) if record_id is not None else ()
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT id, service_code, payload_json, sync_source_kind, sync_target_kind, sync_external_id,
                               sync_status, trashed_at, trash_reason, created_at, updated_at
                        FROM custom_service_records
                        WHERE service_code = %s
                          AND (%s = 1 OR COALESCE(sync_status, 'active') <> 'trashed'){record_filter}
                        ORDER BY updated_at DESC, id DESC
                        """,
                        (normalized_code, 1 if include_trashed else 0, *ids),
                    )
                    record_rows = cursor.fetchall()
                    cursor.execute(
                        f"""
                        SELECT c.id, c.record_id, c.child_name, c.child_code, c.sort_order
                        FROM custom_service_children c
                        JOIN custom_service_records r ON r.id = c.record_id
                        WHERE r.service_code = %s{child_filter}
                        ORDER BY c.sort_order, c.id
                        """,
                        (normalized_code, *ids),
                    )
                    child_rows = cursor.fetchall()
                    history_summary_by_record = self._latest_custom_service_record_history_summary_with_cursor(
                        cursor=cursor,
                        service_code=normalized_code,
                        record_ids=[str(record_id or "") for record_id, *_rest in record_rows],
                    )
        children_by_record: dict[str, list[dict]] = {}
        for child_id, record_id, child_name, child_code, sort_order in child_rows:
            key = str(record_id or "")
            children_by_record.setdefault(key, []).append(
                {
                    "id": str(child_id or ""),
                    "name": str(child_name or ""),
                    "code": str(child_code or ""),
                    "sort_order": int(sort_order or 0),
                }
            )
        return [
            {
                "id": str(record_id or ""),
                "service_code": str(code or ""),
                "values": self._decode_json_map(payload_json),
                "sync_source_kind": str(sync_source_kind or ""),
                "sync_target_kind": str(sync_target_kind or ""),
                "sync_external_id": str(sync_external_id or ""),
                "sync_status": str(sync_status or "active"),
                "trashed_at": str(trashed_at or ""),
                "trash_reason": str(trash_reason or ""),
                "children": children_by_record.get(str(record_id or ""), []),
                "history_summary": history_summary_by_record.get(str(record_id or ""), {}),
                "created_at": str(created_at or ""),
                "updated_at": str(updated_at or ""),
            }
            for record_id, code, payload_json, sync_source_kind, sync_target_kind, sync_external_id,
                sync_status, trashed_at, trash_reason, created_at, updated_at in record_rows
        ]

    @staticmethod
    def _notification_task_from_row(row) -> dict:
        if isinstance(row, dict):
            return {
                "id": str(row.get("id") or ""),
                "source_service_code": str(row.get("source_service_code") or ""),
                "source_record_id": str(row.get("source_record_id") or ""),
                "trigger_field_key": str(row.get("trigger_field_key") or ""),
                "trigger_value": str(row.get("trigger_value") or ""),
                "title": str(row.get("title") or ""),
                "message": str(row.get("message") or ""),
                "due_at": str(row.get("due_at") or ""),
                "status": str(row.get("status") or "pending"),
                "sent_at": str(row.get("sent_at") or ""),
                "completed_at": str(row.get("completed_at") or ""),
                "created_at": str(row.get("created_at") or ""),
                "updated_at": str(row.get("updated_at") or ""),
            }
        (
            task_id,
            source_service_code,
            source_record_id,
            trigger_field_key,
            trigger_value,
            title,
            message,
            due_at,
            status_value,
            sent_at,
            completed_at,
            created_at,
            updated_at,
        ) = row
        return {
            "id": str(task_id or ""),
            "source_service_code": str(source_service_code or ""),
            "source_record_id": str(source_record_id or ""),
            "trigger_field_key": str(trigger_field_key or ""),
            "trigger_value": str(trigger_value or ""),
            "title": str(title or ""),
            "message": str(message or ""),
            "due_at": str(due_at or ""),
            "status": str(status_value or "pending"),
            "sent_at": str(sent_at or ""),
            "completed_at": str(completed_at or ""),
            "created_at": str(created_at or ""),
            "updated_at": str(updated_at or ""),
        }

    def list_notification_tasks(self, *, status_filter: str = "", limit: int = 500) -> list[dict]:
        normalized_status = str(status_filter or "").strip().lower()
        normalized_limit = max(1, min(1000, int(limit or 500)))
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                if normalized_status:
                    cursor.execute(
                        """
                        SELECT id, source_service_code, source_record_id, trigger_field_key, trigger_value,
                               title, message, due_at, status, sent_at, completed_at, created_at, updated_at
                        FROM notification_tasks
                        WHERE status = %s
                        ORDER BY due_at IS NULL, due_at ASC, updated_at DESC
                        LIMIT %s
                        """,
                        (normalized_status, normalized_limit),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT id, source_service_code, source_record_id, trigger_field_key, trigger_value,
                               title, message, due_at, status, sent_at, completed_at, created_at, updated_at
                        FROM notification_tasks
                        ORDER BY FIELD(status, 'pending', 'sent', 'done', 'cancelled'), due_at IS NULL, due_at ASC, updated_at DESC
                        LIMIT %s
                        """,
                        (normalized_limit,),
                    )
                rows = cursor.fetchall() or []
        return [self._notification_task_from_row(row) for row in rows]

    def upsert_notification_task(
        self,
        *,
        source_service_code: str,
        source_record_id: str,
        trigger_field_key: str,
        trigger_value: str,
        title: str,
        message: str,
        due_at: str,
    ) -> dict:
        normalized_service = str(source_service_code or "").strip().lower()
        normalized_record = str(source_record_id or "").strip()
        normalized_field = str(trigger_field_key or "").strip()
        normalized_value = str(trigger_value or "").strip()
        if not normalized_service or not normalized_record or not normalized_field or not normalized_value:
            raise ValueError("Source de tache notification invalide.")
        task_id = hashlib.sha1(
            f"{normalized_service}:{normalized_record}:{normalized_field}:{normalized_value}".encode("utf-8")
        ).hexdigest()
        normalized_due_at = str(due_at or "").strip() or None
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO notification_tasks(
                        id, source_service_code, source_record_id, trigger_field_key, trigger_value,
                        title, message, due_at, status, sent_at, completed_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending', NULL, NULL)
                    ON DUPLICATE KEY UPDATE
                        title = IF(status IN ('sent', 'done', 'blocked', 'sending', 'delivery_unknown'), title, VALUES(title)),
                        message = IF(status IN ('sent', 'done', 'blocked', 'sending', 'delivery_unknown'), message, VALUES(message)),
                        due_at = IF(status IN ('sent', 'done', 'blocked', 'sending', 'delivery_unknown'), due_at, VALUES(due_at)),
                        sent_at = IF(status IN ('sent', 'done', 'blocked', 'sending', 'delivery_unknown'), sent_at, NULL),
                        status = IF(status IN ('sent', 'done', 'blocked', 'sending', 'delivery_unknown'), status, 'pending'),
                        completed_at = IF(status IN ('sent', 'done', 'blocked', 'sending', 'delivery_unknown'), completed_at, NULL)
                    """,
                    (
                        task_id,
                        normalized_service,
                        normalized_record,
                        normalized_field,
                        normalized_value,
                        str(title or "").strip(),
                        str(message or "").strip(),
                        normalized_due_at,
                    ),
                )
                conn.commit()
        return next((row for row in self.list_notification_tasks(limit=1000) if row.get("id") == task_id), {})

    def claim_notification_task(self, *, task_id: str) -> bool:
        """Reserve one delivery before SMTP, across workers and manual execution."""
        self._ensure_database()
        with self._connect() as conn, conn.cursor() as cursor:
            cursor.execute("UPDATE notification_tasks SET status='sending' WHERE id=%s AND status='pending'", (task_id,))
            claimed = cursor.rowcount == 1
            conn.commit()
            return claimed

    def set_notification_task_status(self, *, task_id: str, status: str) -> dict | None:
        normalized_id = str(task_id or "").strip()
        normalized_status = str(status or "").strip().lower()
        if normalized_status not in {"pending", "sent", "done", "cancelled", "blocked", "sending", "delivery_unknown"}:
            raise ValueError("Statut de tache invalide.")
        if not normalized_id:
            return None
        completed_expr = "CURRENT_TIMESTAMP" if normalized_status in {"done", "cancelled"} else "NULL"
        sent_expr = "CURRENT_TIMESTAMP" if normalized_status == "sent" else "sent_at"
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    f"""
                    UPDATE notification_tasks
                    SET status = %s, completed_at = {completed_expr}, sent_at = {sent_expr}
                    WHERE id = %s
                    """,
                    (normalized_status, normalized_id),
                )
                changed = int(cursor.rowcount or 0)
                conn.commit()
        if not changed:
            return None
        return next((row for row in self.list_notification_tasks(limit=1000) if row.get("id") == normalized_id), None)

    def update_notification_task(self, *, task_id: str, title: str, message: str, due_at: str) -> dict | None:
        normalized_id = str(task_id or "").strip()
        normalized_title = str(title or "").strip()
        normalized_message = str(message or "").strip()
        normalized_due_at = str(due_at or "").strip()
        if not normalized_id or not normalized_title or not normalized_message or not normalized_due_at:
            raise ValueError("Titre, message et echeance sont requis.")
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE notification_tasks
                    SET title = %s, message = %s, due_at = %s
                    WHERE id = %s AND status = 'pending'
                    """,
                    (normalized_title, normalized_message, normalized_due_at, normalized_id),
                )
                changed = int(cursor.rowcount or 0)
                conn.commit()
        if not changed:
            return None
        return next((row for row in self.list_notification_tasks(limit=1000) if row.get("id") == normalized_id), None)

    def cancel_notification_tasks_for_source(
        self,
        *,
        source_service_code: str,
        source_record_id: str,
        trigger_field_key: str = "",
        trigger_value: str = "",
        trigger_value_prefix: str = "",
    ) -> int:
        self._ensure_database()
        with self._connect() as conn, conn.cursor() as cursor:
            changed = self._cancel_notification_tasks(cursor, source_service_code=source_service_code,
                source_record_id=source_record_id, trigger_field_key=trigger_field_key,
                trigger_value=trigger_value, trigger_value_prefix=trigger_value_prefix)
            conn.commit()
            return changed

    @staticmethod
    def _cancel_notification_tasks(cursor, *, source_service_code: str, source_record_id: str,
                                   trigger_field_key: str = "", trigger_value: str = "", trigger_value_prefix: str = "") -> int:
        """Apply the common cancellation inside the caller's transaction."""
        clauses = ["source_service_code = %s", "source_record_id = %s", "status IN ('pending','blocked')"]
        params: list[object] = [str(source_service_code or "").strip().lower(), str(source_record_id or "").strip()]
        if trigger_field_key:
            clauses.append("trigger_field_key = %s")
            params.append(str(trigger_field_key or "").strip())
        if trigger_value:
            clauses.append("trigger_value = %s")
            params.append(str(trigger_value or "").strip())
        if trigger_value_prefix:
            clauses.append("LEFT(trigger_value,CHAR_LENGTH(%s))=%s")
            params.extend([trigger_value_prefix, trigger_value_prefix])
        cursor.execute(f"UPDATE notification_tasks SET status='cancelled', completed_at=UTC_TIMESTAMP() WHERE {' AND '.join(clauses)}", params)
        return int(cursor.rowcount or 0)

    @staticmethod
    def _notification_template_from_row(row) -> dict:
        if isinstance(row, dict):
            return {
                "code": str(row.get("code") or ""),
                "label": str(row.get("label") or ""),
                "module_code": str(row.get("module_code") or ""),
                "task_type": str(row.get("task_type") or ""),
                "subject_template": str(row.get("subject_template") or ""),
                "body_template": str(row.get("body_template") or ""),
                "recipient": str(row.get("recipient") or ""),
                "sender_address": str(row.get("sender_address") or ""),
                "cc": str(row.get("cc") or ""),
                "is_active": bool(row.get("is_active", True)),
                "is_default": bool(row.get("is_default", False)),
                "created_at": str(row.get("created_at") or ""),
                "updated_at": str(row.get("updated_at") or ""),
            }
        code, label, module_code, task_type, subject_template, body_template, recipient, is_active, is_default, created_at, updated_at = row[:11]
        return {
            "code": str(code or ""),
            "label": str(label or ""),
            "module_code": str(module_code or ""),
            "task_type": str(task_type or ""),
            "subject_template": str(subject_template or ""),
            "body_template": str(body_template or ""),
            "recipient": str(recipient or ""),
            "sender_address": str(row[11] or "") if len(row) > 11 else "",
            "cc": str(row[12] or "") if len(row) > 12 else "",
            "is_active": bool(is_active),
            "is_default": bool(is_default),
            "created_at": str(created_at or ""),
            "updated_at": str(updated_at or ""),
        }

    def list_notification_templates(self, *, limit: int = 500, module_code: str | None = None, task_type: str | None = None) -> list[dict]:
        normalized_limit = max(1, min(1000, int(limit or 500)))
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT code, label, module_code, task_type, subject_template, body_template, recipient,
                           is_active, is_default, created_at, updated_at, sender_address, cc
                    FROM notification_templates
                    WHERE (%s IS NULL OR module_code = %s) AND (%s IS NULL OR (task_type = %s AND is_active = 1))
                    ORDER BY module_code, task_type, is_default DESC, label, code
                    LIMIT %s
                    """,
                    (module_code, module_code, task_type, task_type, normalized_limit),
                )
                rows = cursor.fetchall() or []
        return [self._notification_template_from_row(row) for row in rows]

    def get_notification_template(self, *, code: str) -> dict | None:
        normalized = str(code or "").strip().lower()
        if not normalized:
            return None
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """SELECT code, label, module_code, task_type, subject_template, body_template, recipient,
                              is_active, is_default, created_at, updated_at, sender_address, cc
                       FROM notification_templates WHERE code = %s""",
                    (normalized,),
                )
                row = cursor.fetchone()
        return self._notification_template_from_row(row) if row else None

    def find_notification_template(self, *, module_code: str, task_type: str) -> dict | None:
        normalized_module = str(module_code or "").strip().lower()
        normalized_task = str(task_type or "").strip().lower()
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT code, label, module_code, task_type, subject_template, body_template, recipient,
                           is_active, is_default, created_at, updated_at, sender_address, cc
                    FROM notification_templates
                    WHERE is_active = 1
                      AND (module_code = %s OR module_code = '')
                      AND (task_type = %s OR task_type = '')
                    ORDER BY
                      CASE WHEN module_code = %s THEN 0 ELSE 1 END,
                      CASE WHEN task_type = %s THEN 0 ELSE 1 END,
                      is_default DESC,
                      updated_at DESC
                    LIMIT 1
                    """,
                    (normalized_module, normalized_task, normalized_module, normalized_task),
                )
                row = cursor.fetchone()
        return self._notification_template_from_row(row) if row else None

    def find_notification_template_exact(self, *, module_code: str, task_type: str, include_inactive: bool = False) -> dict | None:
        normalized_module = str(module_code or "").strip().lower()
        normalized_task = str(task_type or "").strip().lower()
        if not normalized_module or not normalized_task:
            return None
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT code, label, module_code, task_type, subject_template, body_template, recipient,
                           is_active, is_default, created_at, updated_at, sender_address, cc
                    FROM notification_templates
                    WHERE module_code = %s AND task_type = %s AND (%s = 1 OR is_active = 1)
                    ORDER BY is_active DESC, is_default DESC, updated_at DESC, code
                    LIMIT 1
                    """,
                    (normalized_module, normalized_task, 1 if include_inactive else 0),
                )
                row = cursor.fetchone()
        return self._notification_template_from_row(row) if row else None

    def save_notification_template(
        self,
        *,
        code: str,
        label: str,
        module_code: str,
        task_type: str,
        subject_template: str,
        body_template: str,
        recipient: str = "",
        sender_address: str | None = None,
        cc: str | None = None,
        is_active: bool = True,
        is_default: bool = False,
    ) -> dict:
        normalized_code = str(code or "").strip().lower()
        normalized_module = str(module_code or "").strip().lower()
        normalized_task = str(task_type or "").strip().lower()
        if not normalized_code:
            raise ValueError("Code template invalide.")
        if not str(label or "").strip():
            raise ValueError("Libelle template obligatoire.")
        if not str(subject_template or "").strip():
            raise ValueError("Sujet template obligatoire.")
        if not str(body_template or "").strip():
            raise ValueError("Corps template obligatoire.")
        validate_provider_group_template(normalized_module, normalized_task, subject_template, body_template)
        normalized_recipient = normalize_email_address(recipient) if str(recipient or "").strip() else ""
        normalized_sender = normalize_email_address(sender_address) if str(sender_address or "").strip() else ""
        normalized_cc = ", ".join(normalize_email_addresses(cc or ""))
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                if bool(is_default):
                    cursor.execute(
                        """
                        UPDATE notification_templates
                        SET is_default = 0
                        WHERE module_code = %s AND task_type = %s AND code <> %s
                        """,
                        (normalized_module, normalized_task, normalized_code),
                    )
                cursor.execute(
                    """
                    INSERT INTO notification_templates(
                        code, label, module_code, task_type, subject_template, body_template, recipient, is_active, is_default, sender_address, cc
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        label = VALUES(label),
                        module_code = VALUES(module_code),
                        task_type = VALUES(task_type),
                        subject_template = VALUES(subject_template),
                        body_template = VALUES(body_template),
                        recipient = VALUES(recipient),
                        sender_address = IF(%s, VALUES(sender_address), sender_address),
                        cc = IF(%s, VALUES(cc), cc),
                        is_active = VALUES(is_active),
                        is_default = VALUES(is_default)
                    """,
                    (
                        normalized_code,
                        str(label or "").strip(),
                        normalized_module,
                        normalized_task,
                        str(subject_template or "").strip(),
                        str(body_template or "").strip(),
                        normalized_recipient,
                        1 if bool(is_active) else 0,
                        1 if bool(is_default) else 0,
                        normalized_sender,
                        normalized_cc,
                        sender_address is not None,
                        cc is not None,
                    ),
                )
                conn.commit()
        return self.get_notification_template(code=normalized_code) or {}

    def delete_notification_template(self, *, code: str) -> int:
        normalized = str(code or "").strip().lower()
        if not normalized:
            return 0
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("DELETE FROM notification_templates WHERE code = %s", (normalized,))
                deleted = int(cursor.rowcount or 0)
                conn.commit()
        return deleted

    def list_shared_feedback_notes(self, *, limit: int = 500) -> list[dict]:
        """Return the shared, user-facing feedback notebook."""
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT payload_json FROM app_settings WHERE setting_key = %s", ("shared_feedback_notes",))
                row = cursor.fetchone()
        try:
            notes = json.loads(str((row or ["[]"])[0] or "[]"))
        except (TypeError, ValueError):
            notes = []
        if not isinstance(notes, list):
            return []
        normalized_notes = []
        for note in notes:
            if not isinstance(note, dict):
                continue
            payload = dict(note)
            payload["status"] = str(payload.get("status") or "a_faire").strip().lower()
            normalized_notes.append(payload)
        return normalized_notes[:max(1, min(1000, int(limit or 500)))]

    def _save_shared_feedback_notes(self, notes: list[dict]) -> None:
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO app_settings(setting_key, payload_json)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE payload_json = VALUES(payload_json)
                    """,
                    ("shared_feedback_notes", json.dumps(notes[:1000], ensure_ascii=False)),
                )
            conn.commit()

    def save_automation_execution_log(
        self,
        *,
        service_code: str,
        record_id: str,
        rule_id: str,
        event_type: str,
        actions: list[dict] | None = None,
        status: str = "success",
        error: str = "",
    ) -> dict:
        """Persist the execution journal without a schema migration.

        App settings already provide a transactional JSON store and make this
        upgrade safe for installations that have not yet run a SQL migration.
        """
        entry = {
            "id": uuid.uuid4().hex,
            "service_code": str(service_code or "").strip().lower(),
            "record_id": str(record_id or "").strip(),
            "rule_id": str(rule_id or "").strip(),
            "event_type": str(event_type or "").strip(),
            "actions": list(actions or []),
            "status": str(status or "success").strip().lower(),
            "error": str(error or "").strip()[:2000],
            "created_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S"),
        }
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT payload_json FROM app_settings WHERE setting_key = %s FOR UPDATE", ("automation_execution_logs",))
                    row = cursor.fetchone()
                    try:
                        logs = json.loads(str((row or ["[]"])[0] or "[]"))
                    except (TypeError, ValueError):
                        logs = []
                    logs = [item for item in list(logs or []) if isinstance(item, dict)]
                    logs.insert(0, entry)
                    cursor.execute(
                        "INSERT INTO app_settings(setting_key, payload_json) VALUES (%s, %s) ON DUPLICATE KEY UPDATE payload_json = VALUES(payload_json)",
                        ("automation_execution_logs", json.dumps(logs[:2000], ensure_ascii=False)),
                    )
                conn.commit()
        return entry

    def list_automation_execution_logs(self, *, service_code: str = "", record_id: str = "", limit: int = 500) -> list[dict]:
        self._ensure_database()
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT payload_json FROM app_settings WHERE setting_key = %s", ("automation_execution_logs",))
                row = cursor.fetchone()
        try:
            logs = json.loads(str((row or ["[]"])[0] or "[]"))
        except (TypeError, ValueError):
            logs = []
        code, identifier = str(service_code or "").strip().lower(), str(record_id or "").strip()
        return [dict(item) for item in list(logs or []) if isinstance(item, dict) and (not code or str(item.get("service_code") or "") == code) and (not identifier or str(item.get("record_id") or "") == identifier)][:max(1, min(int(limit or 500), 2000))]

    def create_shared_feedback_note(
        self,
        *,
        author: str,
        category: str,
        content: str,
        context: str = "",
        ui_theme: str = "",
    ) -> dict:
        text = str(content or "").strip()
        if not text:
            raise ValueError("La note ne peut pas être vide.")
        normalized_theme = str(ui_theme or "").strip().lower()
        note = {
            "id": uuid.uuid4().hex,
            "author": str(author or "Utilisateur").strip()[:191] or "Utilisateur",
            "category": str(category or "amelioration").strip().lower()[:32] or "amelioration",
            "content": text[:4000],
            "context": str(context or "").strip()[:500],
            "ui_theme": normalized_theme if normalized_theme in {"light", "dark"} else "",
            "status": "a_faire",
            "created_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        with MariaDBFileManager._lock:
            current = self.list_shared_feedback_notes(limit=1000)
            self._save_shared_feedback_notes([note, *current])
        return note

    def update_shared_feedback_note(self, *, note_id: str, category: str | None = None, content: str | None = None, status: str | None = None) -> dict | None:
        normalized_id = str(note_id or "").strip()
        allowed_statuses = {"a_faire", "fait", "a_supprimer"}
        if not normalized_id:
            return None
        if status is not None and str(status).strip().lower() not in allowed_statuses:
            raise ValueError("Statut de note invalide.")
        if content is not None and not str(content).strip():
            raise ValueError("La note ne peut pas etre vide.")
        with MariaDBFileManager._lock:
            notes = self.list_shared_feedback_notes(limit=1000)
            for note in notes:
                if str(note.get("id") or "").strip() != normalized_id:
                    continue
                if category is not None:
                    note["category"] = str(category or "information").strip().lower()[:32] or "information"
                if content is not None:
                    note["content"] = str(content).strip()[:4000]
                if status is not None:
                    note["status"] = str(status).strip().lower()
                note["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self._save_shared_feedback_notes(notes)
                return dict(note)
        return None

    def delete_shared_feedback_notes(self, *, note_ids: list[str]) -> int:
        identifiers = {str(value or "").strip() for value in note_ids if str(value or "").strip()}
        if not identifiers:
            return 0
        with MariaDBFileManager._lock:
            notes = self.list_shared_feedback_notes(limit=1000)
            remaining = [note for note in notes if str(note.get("id") or "").strip() not in identifiers]
            deleted = len(notes) - len(remaining)
            if deleted:
                self._save_shared_feedback_notes(remaining)
            return deleted

    def purge_custom_service_record_credentials(self, *, service_code: str, credential_keys: list[str] | None = None) -> int:
        normalized_code = str(service_code or "").strip().lower()
        keys = [
            str(key or "").strip().lower()
            for key in list(credential_keys or ["device_login", "device_password"])
            if str(key or "").strip()
        ]
        if not normalized_code or not keys:
            return 0
        now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        updated_rows = 0
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT id, payload_json
                        FROM custom_service_records
                        WHERE service_code = %s
                        """,
                        (normalized_code,),
                    )
                    record_rows = cursor.fetchall()
                    for record_id, payload_json in record_rows:
                        values = self._decode_json_map(payload_json)
                        changed = False
                        for key in keys:
                            if key in values:
                                values.pop(key, None)
                                changed = True
                        if not changed:
                            continue
                        cursor.execute(
                            """
                            UPDATE custom_service_records
                            SET payload_json = %s, updated_at = %s
                            WHERE id = %s AND service_code = %s
                            """,
                            (json.dumps(values or {}, ensure_ascii=False), now_iso, str(record_id or ""), normalized_code),
                        )
                        updated_rows += 1
                conn.commit()
        return updated_rows

    def remove_custom_service_record_credential_password(self, *, service_code: str, record_id: str) -> int:
        """Remove a legacy plaintext password after it has been moved to the vault."""
        normalized_code = str(service_code or "").strip().lower()
        normalized_record_id = str(record_id or "").strip()
        if not normalized_code or not normalized_record_id:
            return 0
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT payload_json FROM custom_service_records WHERE service_code = %s AND id = %s",
                        (normalized_code, normalized_record_id),
                    )
                    row = cursor.fetchone()
                    values = self._decode_json_map(row[0]) if row else {}
                    if not any(key in values for key in ("device_password", "password")):
                        return 0
                    values.pop("device_password", None)
                    values.pop("password", None)
                    cursor.execute(
                        "UPDATE custom_service_records SET payload_json = %s, updated_at = CURRENT_TIMESTAMP WHERE service_code = %s AND id = %s",
                        (json.dumps(values, ensure_ascii=False), normalized_code, normalized_record_id),
                    )
                conn.commit()
        return 1

    def save_custom_service_record(
        self,
        *,
        service_code: str,
        values: dict[str, str],
        children: list[dict] | None,
        record_id: str = "",
        change_source: str = "manual",
        changed_by: str = "",
        record_history: bool = True,
        history_changed_at: str = "",
        history_changed_at_by_field: dict[str, str] | None = None,
        force_history_fields: list[str] | None = None,
        individual_controls: dict[str, str] | None = None,
        history_comment: str = "",
        audit_performed_by: str = "",
        history_request_id: str = "",
        sync_source_kind: str = "",
        sync_target_kind: str = "",
        sync_external_id: str = "",
        sync_status: str = "active",
    ) -> dict:
        normalized_code = str(service_code or "").strip().lower()
        normalized_record_id = str(record_id or "").strip() or uuid.uuid4().hex
        now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        history_changed_at_iso = self._normalize_custom_service_history_changed_at(history_changed_at) or now_iso
        normalized_children = list(children or [])
        created_at = now_iso
        service = self.get_custom_service(code=normalized_code)
        if force_history_fields:
            from monitoring.services.module_views import eligible_fields
            allowed = {f["field_key"] for f in eligible_fields((service or {}).get("fields", []), "audits")}
            if (not record_history or change_source != "audit" or len(force_history_fields) != 1
                    or any(key not in allowed for key in force_history_fields)
                    or not re.fullmatch(r"[0-9a-f]{32}", history_request_id) or len(history_comment) > 4000 or len(audit_performed_by) > 160):
                raise ValueError("Contrôle de champ invalide.")
        from monitoring.services.cartography import normalize_gps_record_values
        values = normalize_gps_record_values((service or {}).get("fields", []), values)
        payload_json = json.dumps(values, ensure_ascii=False)
        unique_fields = [field for field in (service or {}).get("fields", [])
                         if field.get("unique_value") and str((values or {}).get(field["field_key"]) or "").strip()]
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    if unique_fields:
                        self._lock_unique_service(cursor, normalized_code)
                        cursor.execute(
                            "SELECT id, payload_json FROM custom_service_records WHERE service_code=%s FOR UPDATE",
                            (normalized_code,),
                        )
                        validate_unique_values(
                            fields=unique_fields, values=values or {}, record_id=normalized_record_id,
                            records=({"id": key, "values": self._decode_json_map(payload)}
                                     for key, payload in cursor.fetchall()),
                        )
                    cursor.execute(
                        """
                        SELECT created_at, payload_json
                        FROM custom_service_records
                        WHERE id = %s AND service_code = %s FOR UPDATE
                        """,
                        (normalized_record_id, normalized_code),
                    )
                    existing = cursor.fetchone()
                    old_values = self._decode_json_map(existing[1]) if existing is not None else {}
                    if existing:
                        from monitoring.storage.collector_store import CollectorStore, managed_fields, protect_fields
                        if (normalized_code == "technical_accounts"
                                and old_values.get("account_name") != values.get("account_name")):
                            CollectorStore.rename_account(cursor, normalized_record_id, values.get("account_name"))
                        managed = managed_fields(cursor,"custom",normalized_code,normalized_record_id)
                        protect_fields("custom",normalized_code,normalized_record_id,
                                       [r[2] for r in managed],old_values,values)
                    if force_history_fields:
                        if existing is None:
                            raise ValueError("Une fiche existante est requise pour un contrôle.")
                        cursor.execute("SELECT id FROM custom_service_record_history WHERE service_code=%s AND audit_request_id=%s LIMIT 1",
                                       (normalized_code, history_request_id))
                        if cursor.fetchone():
                            raise ValueError("Ce contrôle a déjà été enregistré. Actualisez l’activité avant un nouveau passage.")
                    if existing:
                        self.require_no_sending_record_reminder(module_code=normalized_code, record_id=normalized_record_id, cursor=cursor)
                    if normalized_code == "demandes_de_devis" and existing:
                        if old_values.get("statut") == "Annulée" and values.get("statut") != "Annulée":
                            raise ValueError("Cette demande est déjà annulée.")
                        if values.get("statut") == "Annulée" and old_values.get("statut") != "Annulée":
                            self.close_quote_followup(cursor, normalized_code, normalized_record_id, old_values,
                                                     actor=changed_by, deleting=False)
                    if existing is not None:
                        self._validate_relation_unique_value_update(
                            service_code=normalized_code,
                            record_id=normalized_record_id,
                            values=values or {},
                        )
                    if existing is None:
                        cursor.execute(
                            """
                            INSERT INTO custom_service_records(
                                id, service_code, payload_json,
                                sync_source_kind, sync_target_kind, sync_external_id, sync_status, trashed_at, trash_reason,
                                created_at, updated_at
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, '', %s, %s)
                            """,
                            (
                                normalized_record_id,
                                normalized_code,
                                payload_json,
                                str(sync_source_kind or "").strip(),
                                str(sync_target_kind or "").strip(),
                                str(sync_external_id or "").strip(),
                                str(sync_status or "active").strip() or "active",
                                now_iso,
                                now_iso,
                            ),
                        )
                    else:
                        created_at = str(existing[0] or now_iso)
                        cursor.execute(
                            """
                            UPDATE custom_service_records
                            SET payload_json = %s,
                                sync_source_kind = CASE WHEN %s <> '' THEN %s ELSE sync_source_kind END,
                                sync_target_kind = CASE WHEN %s <> '' THEN %s ELSE sync_target_kind END,
                                sync_external_id = CASE WHEN %s <> '' THEN %s ELSE sync_external_id END,
                                sync_status = %s,
                                trashed_at = NULL,
                                trash_reason = '',
                                updated_at = %s
                            WHERE id = %s AND service_code = %s
                            """,
                            (
                                payload_json,
                                str(sync_source_kind or "").strip(),
                                str(sync_source_kind or "").strip(),
                                str(sync_target_kind or "").strip(),
                                str(sync_target_kind or "").strip(),
                                str(sync_external_id or "").strip(),
                                str(sync_external_id or "").strip(),
                                str(sync_status or "active").strip() or "active",
                                now_iso,
                                normalized_record_id,
                                normalized_code,
                            ),
                        )
                    if individual_controls:
                        from monitoring.services.module_views import individual_controls as resolve_controls
                        if (change_source != "manual" or force_history_fields or not existing
                                or individual_controls != resolve_controls(service, old_values, values or {})):
                            raise ValueError("Le suivi de la fiche a changé. Rechargez le module.")
                    history_events = build_field_history_events(
                        fields=list((service or {}).get("fields") or []),
                        old_values=old_values,
                        new_values=values or {},
                        force_fields=force_history_fields or list(individual_controls or {}),
                    )
                    history_dates_by_field = {
                        str(key or "").strip(): self._normalize_custom_service_history_changed_at(str(value or ""))
                        for key, value in dict(history_changed_at_by_field or {}).items()
                        if str(key or "").strip() and str(value or "").strip()
                    }
                    if (record_history or individual_controls) and history_events:
                        history_rows = []
                        for event in history_events:
                            # Only the controlled field owns the audit ID, even when the comment is tracked.
                            individual = event["field_key"] in (individual_controls or {})
                            is_control = individual or event["field_key"] in (force_history_fields or ())
                            if not record_history and not is_control:
                                continue
                            history_rows.append((
                                normalized_code,
                                normalized_record_id,
                                str(event.get("field_key") or ""),
                                str(event.get("old_value") or ""),
                                str(event.get("new_value") or ""),
                                history_dates_by_field.get(str(event.get("field_key") or ""), history_changed_at_iso),
                                str(changed_by or "").strip(),
                                "manual" if force_history_fields and not is_control else str(change_source or "").strip()[:64],
                                (individual_controls[event["field_key"]] if individual else history_comment) if is_control else None,
                                history_request_id if is_control and not individual else None,
                                self._audit_local_date(history_changed_at_iso) if is_control else None,
                                now_iso if is_control else None,
                                (audit_performed_by.strip() or None) if is_control else None,
                            ))
                        cursor.executemany(
                            """
                            INSERT INTO custom_service_record_history(
                                service_code, record_id, field_key, old_value, new_value, changed_at, changed_by, change_source,
                                audit_comment, audit_request_id, audit_local_date, audit_recorded_at, audit_performed_by
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            history_rows,
                        )
                    if children is not None:
                        cursor.execute("DELETE FROM custom_service_children WHERE record_id = %s", (normalized_record_id,))
                    if normalized_children:
                        cursor.executemany(
                            """
                            INSERT INTO custom_service_children(record_id, child_name, child_code, sort_order)
                            VALUES (%s, %s, %s, %s)
                            """,
                            [
                                (
                                    normalized_record_id,
                                    str(child.get("name") or "").strip(),
                                    str(child.get("code") or "").strip(),
                                    int(child.get("sort_order") or 0),
                                )
                                for child in normalized_children
                            ],
                        )
                    cursor.execute(
                        """
                        SELECT id, child_name, child_code, sort_order
                        FROM custom_service_children
                        WHERE record_id = %s
                        ORDER BY sort_order, id
                        """,
                        (normalized_record_id,),
                    )
                    child_rows = cursor.fetchall()
                conn.commit()
        row = {
            "id": normalized_record_id,
            "service_code": normalized_code,
            "values": {str(key): str(value or "") for key, value in (values or {}).items()},
            "children": [
                {
                    "id": str(child_id or ""),
                    "name": str(child_name or ""),
                    "code": str(child_code or ""),
                    "sort_order": int(sort_order or 0),
                }
                for child_id, child_name, child_code, sort_order in child_rows
            ],
            "created_at": created_at,
            "updated_at": now_iso,
        }
        if service is not None:
            upsert_record_index(manager=self, service=service, record=row)
        return row

    def merge_custom_service_records(
        self,
        *,
        service_code: str,
        keeper_record_id: str,
        duplicate_record_ids: list[str],
        changed_by: str = "",
        service: dict | None = None,
    ) -> dict:
        """Merge local duplicate records while retaining every linked application datum.

        The operation is deliberately performed in one database transaction: relation
        links, children, history and pending reminders always point to the surviving
        record before the duplicate rows disappear.
        """
        normalized_code = str(service_code or "").strip().lower()
        keeper_id = str(keeper_record_id or "").strip()
        duplicate_ids = list(dict.fromkeys(
            str(item or "").strip()
            for item in list(duplicate_record_ids or [])
            if str(item or "").strip() and str(item or "").strip() != keeper_id
        ))
        if not normalized_code or not keeper_id or not duplicate_ids:
            raise ValueError("Selection de fusion invalide.")
        record_ids = [keeper_id, *duplicate_ids]
        placeholders = ",".join(["%s"] * len(record_ids))
        duplicate_placeholders = ",".join(["%s"] * len(duplicate_ids))
        now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        # Batch callers already resolved the service definition. Reusing it avoids
        # one database round trip for every duplicate group.
        service = dict(service) if isinstance(service, dict) else self.get_custom_service(code=normalized_code)
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT id, payload_json, sync_source_kind
                        FROM custom_service_records
                        WHERE service_code = %s AND id IN ({placeholders})
                        FOR UPDATE
                        """,
                        [normalized_code, *record_ids],
                    )
                    found_rows = cursor.fetchall() or []
                    rows_by_id = {str(record_id or ""): (payload_json, str(sync_source_kind or "")) for record_id, payload_json, sync_source_kind in found_rows}
                    missing_ids = [record_id for record_id in record_ids if record_id not in rows_by_id]
                    if missing_ids:
                        raise ValueError("Une ou plusieurs fiches a fusionner sont introuvables.")
                    keeper_is_synced = bool(rows_by_id[keeper_id][1])
                    synced_duplicate_ids = [record_id for record_id in duplicate_ids if rows_by_id[record_id][1]]
                    if synced_duplicate_ids or (not keeper_is_synced and any(rows_by_id[record_id][1] for record_id in record_ids)):
                        raise ValueError("Une fiche synchronisee AD doit rester la fiche de reference. Seules des fiches locales peuvent y etre rattachees.")

                    merged_values = self._decode_json_map(rows_by_id[keeper_id][0])
                    for duplicate_id in duplicate_ids:
                        for key, value in self._decode_json_map(rows_by_id[duplicate_id][0]).items():
                            if not str(merged_values.get(key) or "").strip() and str(value or "").strip():
                                merged_values[key] = value
                    cursor.execute(
                        "UPDATE custom_service_records SET payload_json = %s, updated_at = %s WHERE id = %s AND service_code = %s",
                        (json.dumps(merged_values, ensure_ascii=False), now_iso, keeper_id, normalized_code),
                    )

                    cursor.execute(
                        f"""
                        SELECT relation_id, source_record_id, target_record_id
                        FROM custom_service_relation_links
                        WHERE source_record_id IN ({placeholders}) OR target_record_id IN ({placeholders})
                        FOR UPDATE
                        """,
                        [*record_ids, *record_ids],
                    )
                    relation_rows = cursor.fetchall() or []
                    transferred_relations = 0
                    for relation_id, source_id, target_id in relation_rows:
                        new_source = keeper_id if str(source_id or "") in duplicate_ids else str(source_id or "")
                        new_target = keeper_id if str(target_id or "") in duplicate_ids else str(target_id or "")
                        if not new_source or not new_target or new_source == new_target:
                            continue
                        cursor.execute(
                            """
                            INSERT INTO custom_service_relation_links(relation_id, source_record_id, target_record_id)
                            VALUES (%s, %s, %s)
                            ON DUPLICATE KEY UPDATE updated_at = CURRENT_TIMESTAMP
                            """,
                            (int(relation_id or 0), new_source, new_target),
                        )
                        transferred_relations += 1
                    cursor.execute(
                        f"DELETE FROM custom_service_relation_links WHERE source_record_id IN ({duplicate_placeholders}) OR target_record_id IN ({duplicate_placeholders})",
                        [*duplicate_ids, *duplicate_ids],
                    )

                    cursor.execute("SELECT child_name, child_code, sort_order FROM custom_service_children WHERE record_id = %s", (keeper_id,))
                    child_keys = {(str(name or "").strip(), str(code or "").strip()) for name, code, _sort in (cursor.fetchall() or [])}
                    cursor.execute(
                        f"SELECT child_name, child_code, sort_order FROM custom_service_children WHERE record_id IN ({duplicate_placeholders}) ORDER BY sort_order, id",
                        duplicate_ids,
                    )
                    for name, code, sort_order in cursor.fetchall() or []:
                        child_key = (str(name or "").strip(), str(code or "").strip())
                        if child_key in child_keys:
                            continue
                        cursor.execute(
                            "INSERT INTO custom_service_children(record_id, child_name, child_code, sort_order) VALUES (%s, %s, %s, %s)",
                            (keeper_id, child_key[0], child_key[1], int(sort_order or 0)),
                        )
                        child_keys.add(child_key)

                    cursor.execute(
                        f"UPDATE custom_service_record_history SET record_id = %s WHERE service_code = %s AND record_id IN ({duplicate_placeholders})",
                        [keeper_id, normalized_code, *duplicate_ids],
                    )
                    cursor.execute(
                        f"UPDATE custom_service_reminder_tasks SET source_record_id = %s, updated_at = %s WHERE source_service_code = %s AND source_record_id IN ({duplicate_placeholders})",
                        [keeper_id, now_iso, normalized_code, *duplicate_ids],
                    )
                    cursor.execute(f"DELETE FROM custom_service_children WHERE record_id IN ({duplicate_placeholders})", duplicate_ids)
                    cursor.execute(
                        f"DELETE FROM custom_service_records WHERE service_code = %s AND id IN ({duplicate_placeholders})",
                        [normalized_code, *duplicate_ids],
                    )
                conn.commit()
        for duplicate_id in duplicate_ids:
            delete_record_index(manager=self, record_id=duplicate_id)
        if service is not None:
            upsert_record_index(manager=self, service=service, record={
                "id": keeper_id,
                "service_code": normalized_code,
                "values": merged_values,
                "children": [],
            })
        return {
            "keeper_record_id": keeper_id,
            "merged_record_ids": duplicate_ids,
            "relations_transferred": transferred_relations,
            "values": merged_values,
        }

    @staticmethod
    def _normalize_custom_service_history_changed_at(value: str) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        normalized = raw.replace("T", " ")
        if len(normalized) == 16:
            normalized = f"{normalized}:00"
        for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return dt.datetime.strptime(normalized, pattern).strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
        try:
            parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(dt.timezone.utc)
            return parsed.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError as exc:
            raise ValueError("Date d'historique invalide.") from exc

    @staticmethod
    def _audit_local_date(changed_at: str) -> str:
        from zoneinfo import ZoneInfo
        return dt.datetime.fromisoformat(changed_at).replace(tzinfo=dt.timezone.utc).astimezone(ZoneInfo("Europe/Paris")).date().isoformat()

    def query_custom_service_record_history(self, *, service_code: str, field_key: str, audits_only: bool,
            result_filter: str = "",
            group_by: str = "week_author", search: str = "", author: str = "", date_from: str = "",
            date_to: str = "", limit: int = 50, offset: int = 0) -> dict:
        """Paginated common history projection; audits are explicit observations, including unchanged states."""
        safe_limit, safe_offset = max(1, min(int(limit), 500)), max(0, int(offset))
        local_date = "COALESCE(h.audit_local_date, DATE(h.changed_at))"
        week = f"DATE_SUB({local_date}, INTERVAL WEEKDAY({local_date}) DAY)"
        clauses = ["h.service_code=%s", "h.field_key=%s", "h.audit_local_date IS NOT NULL" if audits_only else "BINARY h.old_value<>BINARY h.new_value"]
        params = [service_code, field_key]
        if result_filter == "changed":
            clauses.append("BINARY h.old_value<>BINARY h.new_value")
        elif result_filter == "unchanged":
            clauses.append("BINARY h.old_value=BINARY h.new_value")
        if result_filter in {"all", "changed", "unchanged"}:
            if group_by == "week_author" and not author:
                clauses.append("COALESCE(h.changed_by,'')=''")
            group_by = "none"
        for value, clause in ((author, "h.changed_by=%s"), (date_from, f"{local_date}>=%s"), (date_to, f"{local_date}<=%s")):
            if value:
                clauses.append(clause)
                params.append(value)
        if search:
            clauses.append("(i.label_value LIKE %s OR h.record_id LIKE %s OR h.audit_comment LIKE %s OR h.audit_performed_by LIKE %s)")
            params.extend([f"%{search}%"] * 4)
        source = ("FROM custom_service_record_history h LEFT JOIN custom_service_record_index i "
                  "ON i.record_id=h.record_id AND i.service_code=h.service_code WHERE " + " AND ".join(clauses))
        with self._lock:
            self._ensure_database()
            with self._connect() as conn, conn.cursor() as cursor:
                rows, total = [], 0
                if result_filter != "summary":
                    cursor.execute("SELECT COUNT(*) " + source, params)
                    total = int(cursor.fetchone()[0])
                    cursor.execute(f"SELECT h.id,h.record_id,COALESCE(NULLIF(i.label_value,''),h.record_id),h.old_value,h.new_value,"
                        f"h.changed_at,h.changed_by,COALESCE(h.audit_comment,''),{week},h.audit_recorded_at,COALESCE(h.audit_performed_by,'') " + source +
                        " ORDER BY h.changed_at DESC,h.id DESC LIMIT %s OFFSET %s", [*params, safe_limit, safe_offset])
                    rows = cursor.fetchall()
                groups = []
                if group_by != "none":
                    by_author = "h.changed_by" if group_by == "week_author" else "''"
                    dates = f"GROUP_CONCAT(DISTINCT {local_date} ORDER BY {local_date})" if audits_only and result_filter == "summary" else "NULL"
                    cursor.execute(f"SELECT {week},{by_author},COUNT(*),SUM(BINARY h.old_value<>BINARY h.new_value),{dates} " + source +
                        f" GROUP BY {week}" + (",h.changed_by" if group_by == "week_author" else "") + " ORDER BY 1 DESC,2 LIMIT 5001", params)
                    groups = cursor.fetchall()
                    if result_filter == "summary":
                        total = sum(int(group[2]) for group in groups)
                    if len(groups) > 5000:
                        raise ValueError("Trop de semaines à afficher : réduisez la période.")
        return {"total": total, "limit": safe_limit, "offset": safe_offset,
            "items": [{"id": str(key), "record_id": str(record), "record_label": str(label),
                       "old_value": str(old), "new_value": str(new), "changed_at": str(when),
                       "changed_by": str(actor), "audit_comment": str(note), "week": str(start),
                       "recorded_at": str(recorded or ""), "audit_performed_by": str(performer)}
                      for key,record,label,old,new,when,actor,note,start,recorded,performer in rows],
            "groups": [{"id": f"{start}:{actor}", "week": str(start), "changed_by": str(actor),
                        "total": int(count), "changes": int(changes), "unchanged": int(count)-int(changes),
                        **({"audit_dates": dates.split(",")} if dates else {})}
                       for start,actor,count,changes,dates in groups]}

    def list_custom_service_record_history(
        self,
        *,
        service_code: str,
        record_id: str = "",
        field_key: str = "",
        limit: int = 200,
    ) -> list[dict]:
        normalized_code = str(service_code or "").strip().lower()
        normalized_record_id = str(record_id or "").strip()
        normalized_field_key = str(field_key or "").strip()
        safe_limit = max(1, min(int(limit or 200), 1000))
        clauses = ["service_code = %s"]
        params: list[object] = [normalized_code]
        if normalized_record_id:
            clauses.append("record_id = %s")
            params.append(normalized_record_id)
        if normalized_field_key:
            clauses.append("field_key = %s")
            params.append(normalized_field_key)
        params.append(safe_limit)
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT id, service_code, record_id, field_key, old_value, new_value, changed_at, changed_by, change_source
                        FROM custom_service_record_history
                        WHERE {' AND '.join(clauses)}
                        ORDER BY changed_at DESC, id DESC
                        LIMIT %s
                        """,
                        params,
                    )
                    rows = cursor.fetchall()
        return [
            {
                "id": int(row_id or 0),
                "service_code": str(code or ""),
                "record_id": str(record_id_value or ""),
                "field_key": str(field_key_value or ""),
                "old_value": str(old_value or ""),
                "new_value": str(new_value or ""),
                "changed_at": str(changed_at or ""),
                "changed_by": str(changed_by_value or ""),
                "change_source": str(change_source_value or ""),
            }
            for (
                row_id,
                code,
                record_id_value,
                field_key_value,
                old_value,
                new_value,
                changed_at,
                changed_by_value,
                change_source_value,
            ) in rows
        ]

    def _latest_custom_service_record_history_summary(self, *, service_code: str, record_ids: list[str]) -> dict[str, dict[str, dict[str, str]]]:
        normalized_code = str(service_code or "").strip().lower()
        ids = [str(record_id or "").strip() for record_id in list(record_ids or []) if str(record_id or "").strip()]
        if not normalized_code or not ids:
            return {}
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    return self._latest_custom_service_record_history_summary_with_cursor(
                        cursor=cursor,
                        service_code=normalized_code,
                        record_ids=ids,
                    )

    def _latest_custom_service_record_history_summary_with_cursor(
        self,
        *,
        cursor,
        service_code: str,
        record_ids: list[str],
    ) -> dict[str, dict[str, dict[str, str]]]:
        normalized_code = str(service_code or "").strip().lower()
        ids = [str(record_id or "").strip() for record_id in list(record_ids or []) if str(record_id or "").strip()]
        if not normalized_code or not ids:
            return {}
        placeholders = ",".join(["%s"] * len(ids))
        cursor.execute(
            f"""
            SELECT ranked.record_id, ranked.field_key, changed.old_value, changed.new_value,
                   changed.changed_at, changed.changed_by, changed.change_source,
                   audit.audit_local_date, COALESCE(NULLIF(audit.audit_performed_by, ''), audit.changed_by),
                   audit.audit_comment, changed.audit_local_date
            FROM (
                SELECT record_id, field_key, id, audit_local_date,
                       MAX(CASE WHEN BINARY old_value <> BINARY new_value THEN id END)
                           OVER (PARTITION BY record_id, field_key) AS change_id,
                       ROW_NUMBER() OVER (PARTITION BY record_id, field_key
                           ORDER BY audit_local_date DESC, changed_at DESC, id DESC) AS position_in_field
                FROM custom_service_record_history
                WHERE service_code = %s AND record_id IN ({placeholders})
            ) ranked
            LEFT JOIN custom_service_record_history changed ON changed.id = ranked.change_id
            LEFT JOIN custom_service_record_history audit ON audit.id = ranked.id AND ranked.audit_local_date IS NOT NULL
            WHERE ranked.position_in_field = 1
            """,
            [normalized_code, *ids],
        )
        summary: dict[str, dict[str, dict[str, str]]] = {}
        for record_id, field_key, old, new, when, actor, source, inspection, performer, note, change_day in cursor.fetchall():
            if not record_id or not field_key:
                continue
            entry = summary.setdefault(str(record_id), {}).setdefault(str(field_key), {})
            if when:
                entry.update(old_value=str(old or ""), new_value=str(new or ""), changed_at=str(when),
                             changed_by=str(actor or ""), change_source=str(source or ""))
                if change_day:
                    entry["change_local_date"] = str(change_day)
            if inspection:
                entry.update(last_audit_date=str(inspection), last_audit_performer=str(performer or ""),
                             last_audit_comment=str(note or ""))
        return summary

    def delete_custom_service_record(self, *, service_code: str, record_id: str, changed_by: str = "") -> int:
        normalized_code = str(service_code or "").strip().lower()
        normalized_record_id = str(record_id or "").strip()
        now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT payload_json FROM custom_service_records WHERE service_code=%s AND id=%s FOR UPDATE",
                                   (normalized_code, normalized_record_id))
                    current = cursor.fetchone()
                    if not current:
                        return 0
                    from monitoring.storage.collector_store import CollectorStore
                    CollectorStore.detach(cursor,"custom",normalized_code,normalized_record_id)
                    self.require_no_sending_record_reminder(module_code=normalized_code, record_id=normalized_record_id, cursor=cursor)
                    if normalized_code == "demandes_de_devis":
                        self.close_quote_followup(cursor, normalized_code, normalized_record_id, self._decode_json_map(current[0]),
                                                 actor=changed_by, deleting=True)
                    cursor.execute(
                        """
                        UPDATE custom_service_records
                        SET sync_status = 'trashed',
                            trashed_at = %s,
                            trash_reason = 'Suppression demandee dans ITops',
                            updated_at = %s
                        WHERE id = %s AND service_code = %s AND sync_source_kind <> ''
                        """,
                        (now_iso, now_iso, normalized_record_id, normalized_code),
                    )
                    deleted = int(cursor.rowcount or 0)
                    if deleted > 0:
                        conn.commit()
                        return deleted
                    # Preserve the relation history of other source records when a
                    # target record is removed. The history of the record being
                    # deleted is deliberately left to its foreign-key cascade.
                    cursor.execute(
                        """
                        SELECT l.relation_id, l.source_record_id, l.target_record_id, r.source_service_code
                        FROM custom_service_relation_links l
                        JOIN custom_service_relations r ON r.id = l.relation_id
                        WHERE r.track_history = 1
                          AND ((r.source_service_code = %s AND l.source_record_id = %s)
                            OR (r.target_service_code = %s AND l.target_record_id = %s))
                          AND NOT (r.source_service_code = %s AND l.source_record_id = %s)
                        """,
                        (
                            normalized_code,
                            normalized_record_id,
                            normalized_code,
                            normalized_record_id,
                            normalized_code,
                            normalized_record_id,
                        ),
                    )
                    relation_history_events = [
                        (
                            str(source_service or "").strip().lower(),
                            str(source_record_id or "").strip(),
                            f"__relation_{int(relation_id or 0)}",
                            str(target_record_id or "").strip(),
                            str(changed_by or ""),
                        )
                        for relation_id, source_record_id, target_record_id, source_service in (cursor.fetchall() or [])
                        if int(relation_id or 0) > 0 and str(source_record_id or "").strip()
                    ]
                    # Relation links intentionally do not have record foreign keys:
                    # Agents and Services are external directory records. Scope the
                    # cleanup by service and direction so an identical external id in
                    # another module can never lose its own links.
                    cursor.execute(
                        """
                        DELETE l
                        FROM custom_service_relation_links l
                        JOIN custom_service_relations r ON r.id = l.relation_id
                        WHERE (r.source_service_code = %s AND l.source_record_id = %s)
                           OR (r.target_service_code = %s AND l.target_record_id = %s)
                        """,
                        (normalized_code, normalized_record_id, normalized_code, normalized_record_id),
                    )
                    if relation_history_events:
                        cursor.executemany(
                            """
                            INSERT INTO custom_service_record_history(
                                service_code, record_id, field_key, old_value, new_value, changed_at, changed_by, change_source
                            ) VALUES (%s, %s, %s, %s, '', CURRENT_TIMESTAMP, %s, 'record_deletion')
                            """,
                            relation_history_events,
                        )
                    cursor.execute(
                        """
                        DELETE FROM custom_service_records
                        WHERE id = %s AND service_code = %s
                        """,
                        (normalized_record_id, normalized_code),
                    )
                    deleted = int(cursor.rowcount or 0)
                conn.commit()
        if deleted > 0:
            delete_record_index(manager=self, record_id=normalized_record_id)
        return deleted

    def trash_stale_synced_custom_service_records(
        self,
        *,
        service_code: str,
        source_kind: str,
        target_kind: str,
        active_external_ids: set[str],
        reason: str,
    ) -> int:
        normalized_code = str(service_code or "").strip().lower()
        normalized_source = str(source_kind or "").strip()
        normalized_target = str(target_kind or "").strip()
        active_ids = {str(item or "").strip() for item in set(active_external_ids or set()) if str(item or "").strip()}
        if not normalized_code or not normalized_source or not normalized_target:
            return 0
        now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT id, sync_external_id
                        FROM custom_service_records
                        WHERE service_code = %s
                          AND sync_source_kind = %s
                          AND sync_target_kind = %s
                          AND COALESCE(sync_status, 'active') <> 'trashed'
                        """,
                        (normalized_code, normalized_source, normalized_target),
                    )
                    stale_ids = [
                        str(record_id or "")
                        for record_id, external_id in (cursor.fetchall() or [])
                        if str(external_id or "").strip() not in active_ids
                    ]
                    if not stale_ids:
                        return 0
                    placeholders = ",".join(["%s"] * len(stale_ids))
                    cursor.execute(
                        f"""
                        UPDATE custom_service_records
                        SET sync_status = 'trashed',
                            trashed_at = %s,
                            trash_reason = %s,
                            updated_at = %s
                        WHERE service_code = %s AND id IN ({placeholders})
                        """,
                        [now_iso, str(reason or "Absent de la source synchronisee"), now_iso, normalized_code, *stale_ids],
                    )
                    updated = int(cursor.rowcount or 0)
                conn.commit()
        return updated

    def upsert_custom_service_record_index(
        self,
        *,
        record_id: str,
        service_code: str,
        label_value: str,
        search_blob: str,
    ) -> None:
        normalized_record_id = str(record_id or "").strip()
        normalized_service_code = str(service_code or "").strip().lower()
        if not normalized_record_id or not normalized_service_code:
            return
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO custom_service_record_index(record_id, service_code, label_value, search_blob, indexed_at)
                        VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)
                        ON DUPLICATE KEY UPDATE
                            service_code = VALUES(service_code),
                            label_value = VALUES(label_value),
                            search_blob = VALUES(search_blob),
                            indexed_at = CURRENT_TIMESTAMP
                        """,
                        (
                            normalized_record_id,
                            normalized_service_code,
                            str(label_value or "")[:500],
                            str(search_blob or ""),
                        ),
                    )
                conn.commit()

    def delete_custom_service_record_index(self, *, record_id: str) -> int:
        normalized_record_id = str(record_id or "").strip()
        if not normalized_record_id:
            return 0
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM custom_service_record_index WHERE record_id = %s",
                        (normalized_record_id,),
                    )
                    deleted = int(cursor.rowcount or 0)
                conn.commit()
                return deleted

    def list_custom_service_records_missing_index(self, *, limit: int = 100) -> list[dict]:
        safe_limit = max(1, min(int(limit or 100), 1000))
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT r.id, r.service_code, r.payload_json, r.created_at, r.updated_at
                        FROM custom_service_records r
                        LEFT JOIN custom_service_record_index i ON i.record_id = r.id
                        WHERE i.record_id IS NULL
                        ORDER BY r.updated_at ASC, r.id ASC
                        LIMIT %s
                        """,
                        (safe_limit,),
                    )
                    rows = cursor.fetchall()
                    record_ids = [str(record_id or "") for record_id, *_rest in rows if str(record_id or "")]
                    child_rows = []
                    if record_ids:
                        placeholders = ",".join(["%s"] * len(record_ids))
                        cursor.execute(
                            f"""
                            SELECT id, record_id, child_name, child_code, sort_order
                            FROM custom_service_children
                            WHERE record_id IN ({placeholders})
                            ORDER BY sort_order, id
                            """,
                            record_ids,
                        )
                        child_rows = cursor.fetchall()
        children_by_record: dict[str, list[dict]] = {}
        for child_id, record_id, child_name, child_code, sort_order in child_rows:
            key = str(record_id or "")
            children_by_record.setdefault(key, []).append(
                {
                    "id": str(child_id or ""),
                    "name": str(child_name or ""),
                    "code": str(child_code or ""),
                    "sort_order": int(sort_order or 0),
                }
            )
        return [
            {
                "id": str(record_id or ""),
                "service_code": str(service_code or ""),
                "values": self._decode_json_map(payload_json),
                "children": children_by_record.get(str(record_id or ""), []),
                "created_at": str(created_at or ""),
                "updated_at": str(updated_at or ""),
            }
            for record_id, service_code, payload_json, created_at, updated_at in rows
        ]

    def search_custom_service_record_index(
        self,
        *,
        service_code: str,
        search: str = "",
        limit: int = 50,
        offset: int = 0,
        sort: str = "label",
        direction: str = "asc",
    ) -> list[dict]:
        page = self.query_custom_service_record_index(
            service_code=service_code,
            search=search,
            limit=limit,
            offset=offset,
            sort=sort,
            direction=direction,
        )
        return list(page.get("items") or [])

    def query_custom_service_record_index(
        self,
        *,
        service_code: str,
        search: str = "",
        field_filters: dict[str, dict[str, str | bool]] | None = None,
        limit: int = 50,
        offset: int = 0,
        sort: str = "label",
        direction: str = "asc",
        count_only: bool = False,
    ) -> dict:
        normalized_code = str(service_code or "").strip().lower()
        safe_limit = max(1, min(int(limit or 50), 500))
        safe_offset = max(0, int(offset or 0))
        search_text = str(search or "").strip()
        sort_key = str(sort or "label").strip().lower()
        sort_sql = {
            "label": "i.label_value",
            "updated_at": "r.updated_at",
            "created_at": "r.created_at",
        }.get(sort_key, "i.label_value")
        direction_sql = "DESC" if str(direction or "").strip().lower() == "desc" else "ASC"
        field_match = re.fullmatch(r"field:([a-z][a-z0-9_]{0,190})", sort_key)
        if sort_key.startswith("field:") and not field_match:
            raise ValueError("Champ de tri invalide.")
        if field_match:
            json_path = f'$."{field_match.group(1)}"'
            value_sql = f"TRIM(COALESCE(JSON_UNQUOTE(JSON_EXTRACT(r.payload_json, '{json_path}')), ''))"
            number_test = f"{value_sql} REGEXP '^[+-]?[0-9]+([.,][0-9]+)?$'"
            order_sql = (
                f"CASE WHEN {value_sql} = '' THEN 1 ELSE 0 END ASC, "
                f"CASE WHEN {number_test} THEN 0 ELSE 1 END ASC, "
                f"CASE WHEN {number_test} THEN CAST(REPLACE({value_sql}, ',', '.') AS DECIMAL(65,20)) END {direction_sql}, "
                f"CASE WHEN NOT ({number_test}) THEN {value_sql} END {direction_sql}"
            )
        else:
            order_sql = f"{sort_sql} {direction_sql}"
        filters = ["i.service_code = %s", "COALESCE(r.sync_status, 'active') <> 'trashed'"]
        filter_params: list[object] = [normalized_code]
        if search_text:
            filters.append("i.search_blob LIKE %s")
            filter_params.append(f"%{search_text}%")
        for field_key, definition in dict(field_filters or {}).items():
            normalized_key = str(field_key or "").strip().lower()
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,190}", normalized_key):
                continue
            filter_value = str((definition or {}).get("value") or "").strip()
            if not filter_value:
                continue
            mode = str((definition or {}).get("mode") or "exact").strip().lower()
            include_empty = bool((definition or {}).get("include_empty", False))
            json_path = f'$."{normalized_key}"'
            value_sql = "COALESCE(JSON_UNQUOTE(JSON_EXTRACT(r.payload_json, %s)), '')"
            if mode == "date_year" and re.fullmatch(r"\d{4}", filter_value):
                if include_empty:
                    filters.append(f"(LEFT({value_sql}, 4) = %s OR {value_sql} = '')")
                    filter_params.extend([json_path, filter_value, json_path])
                else:
                    filters.append(f"LEFT({value_sql}, 4) = %s")
                    filter_params.extend([json_path, filter_value])
            elif mode == "exact":
                filters.append(f"LOWER(TRIM({value_sql})) = %s")
                filter_params.extend([json_path, filter_value.casefold()])
        where_clause = " AND ".join(filters)
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        f"""
                        SELECT COUNT(*)
                        FROM custom_service_record_index i
                        JOIN custom_service_records r ON r.id = i.record_id
                        WHERE {where_clause}
                        """,
                        filter_params,
                    )
                    total_row = cursor.fetchone()
                    total = int(total_row[0] or 0) if total_row else 0
                    if count_only:
                        return {"total": total, "items": [], "limit": safe_limit, "offset": safe_offset}
                    cursor.execute(
                        f"""
                        SELECT r.id, r.service_code, r.payload_json, r.created_at, r.updated_at, i.label_value
                        FROM custom_service_record_index i
                        JOIN custom_service_records r ON r.id = i.record_id
                        WHERE {where_clause}
                        ORDER BY {order_sql}, r.id ASC
                        LIMIT %s OFFSET %s
                        """,
                        [*filter_params, safe_limit, safe_offset],
                    )
                    rows = cursor.fetchall()
                    record_ids = [str(record_id or "") for record_id, *_rest in rows if str(record_id or "")]
                    child_rows = []
                    if record_ids:
                        placeholders = ",".join(["%s"] * len(record_ids))
                        cursor.execute(
                            f"""
                            SELECT id, record_id, child_name, child_code, sort_order
                            FROM custom_service_children
                            WHERE record_id IN ({placeholders})
                            ORDER BY sort_order, id
                            """,
                            record_ids,
                        )
                        child_rows = cursor.fetchall()
                    history_summary_by_record = self._latest_custom_service_record_history_summary_with_cursor(
                        cursor=cursor,
                        service_code=normalized_code,
                        record_ids=record_ids,
                    )
        children_by_record: dict[str, list[dict]] = {}
        for child_id, record_id, child_name, child_code, sort_order in child_rows:
            key = str(record_id or "")
            children_by_record.setdefault(key, []).append(
                {
                    "id": str(child_id or ""),
                    "name": str(child_name or ""),
                    "code": str(child_code or ""),
                    "sort_order": int(sort_order or 0),
                }
            )
        items = [
            {
                "id": str(record_id or ""),
                "service_code": str(code or ""),
                "values": self._decode_json_map(payload_json),
                "children": children_by_record.get(str(record_id or ""), []),
                "history_summary": history_summary_by_record.get(str(record_id or ""), {}),
                "created_at": str(created_at or ""),
                "updated_at": str(updated_at or ""),
                "label_value": str(label_value or ""),
            }
            for record_id, code, payload_json, created_at, updated_at, label_value in rows
        ]
        return {
            "items": items,
            "total": total,
            "limit": safe_limit,
            "offset": safe_offset,
        }

    def list_dashboard_preferences(self, *, scope: str) -> list[dict]:
        normalized_scope = str(scope or "").strip().lower()
        if not normalized_scope:
            return []
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT card_id, sort_order, is_hidden, is_pinned
                        FROM dashboard_preferences
                        WHERE dashboard_scope = %s
                        ORDER BY sort_order, card_id
                        """,
                        (normalized_scope,),
                    )
                    rows = cursor.fetchall()
        return [
            {
                "card_id": str(card_id or "").strip(),
                "sort_order": int(sort_order or 0),
                "is_hidden": bool(is_hidden),
                "is_pinned": bool(is_pinned),
            }
            for card_id, sort_order, is_hidden, is_pinned in rows
            if str(card_id or "").strip()
        ]

    def get_user_treeview_preferences(self, *, subject: str, view_key: str) -> dict:
        normalized_subject = str(subject or "").strip().lower()
        normalized_view_key = str(view_key or "").strip()
        if not normalized_subject or not normalized_view_key:
            return {}
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        "SELECT payload_json FROM user_treeview_preferences WHERE subject = %s AND view_key = %s",
                        (normalized_subject, normalized_view_key),
                    )
                    row = cursor.fetchone()
        if not row:
            return {}
        try:
            payload = json.loads(str(row[0] or "{}"))
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def get_user_dashboard_preferences(self, *, subject: str, scope: str) -> dict:
        normalized_subject = str(subject or "").strip().lower()
        normalized_scope = str(scope or "").strip().lower()
        if not normalized_subject or not normalized_scope:
            return {}
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT payload_json FROM user_dashboard_preferences WHERE subject = %s AND dashboard_scope = %s", (normalized_subject, normalized_scope))
                    row = cursor.fetchone()
        try:
            payload = json.loads(str(row[0] or "{}")) if row else {}
        except (TypeError, ValueError, json.JSONDecodeError):
            payload = {}
        return payload if isinstance(payload, dict) else {}

    def save_user_dashboard_preferences(self, *, subject: str, scope: str, cards_order: list[str], hidden_cards: list[str], pinned_cards: list[str], layout_mode: str = "grid", sidebar_display_mode: str = "cards", tiles_collapsed: bool = False) -> dict:
        normalized_subject = str(subject or "").strip().lower()
        normalized_scope = str(scope or "").strip().lower()
        if not normalized_subject or not normalized_scope:
            return {}
        normalize = lambda values: list(dict.fromkeys(str(value or "").strip() for value in list(values or []) if str(value or "").strip()))
        payload = {
            "cards_order": normalize(cards_order),
            "hidden_cards": normalize(hidden_cards),
            "pinned_cards": normalize(pinned_cards),
            "layout_mode": (
                "sidebar-right"
                if str(layout_mode or "").strip().lower() == "sidebar-right"
                else ("sidebar-left" if str(layout_mode or "").strip().lower() in {"sidebar", "sidebar-left"} else "grid")
            ),
            "sidebar_display_mode": "buttons" if str(sidebar_display_mode or "").strip().lower() == "buttons" else "cards",
            "tiles_collapsed": bool(tiles_collapsed),
        }
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("""
                        INSERT INTO user_dashboard_preferences(subject, dashboard_scope, payload_json) VALUES (%s, %s, %s)
                        ON DUPLICATE KEY UPDATE payload_json = VALUES(payload_json)
                    """, (normalized_subject, normalized_scope, json.dumps(payload, ensure_ascii=False)))
                conn.commit()
        return payload

    def get_user_interface_preference(self, *, subject: str, preference_key: str) -> dict:
        normalized_subject, normalized_key = str(subject or "").strip().lower(), str(preference_key or "").strip().lower()
        if not normalized_subject or not normalized_key:
            return {}
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT payload_json FROM user_interface_preferences WHERE subject = %s AND preference_key = %s", (normalized_subject, normalized_key))
                    row = cursor.fetchone()
        try:
            value = json.loads(str(row[0] or "{}")) if row else {}
        except (TypeError, ValueError, json.JSONDecodeError):
            value = {}
        return value if isinstance(value, dict) else {}

    def save_user_interface_preference(self, *, subject: str, preference_key: str, payload: dict) -> dict:
        normalized_subject, normalized_key = str(subject or "").strip().lower(), str(preference_key or "").strip().lower()
        if not normalized_subject or not normalized_key:
            return {}
        value = dict(payload or {})
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("""
                        INSERT INTO user_interface_preferences(subject, preference_key, payload_json) VALUES (%s, %s, %s)
                        ON DUPLICATE KEY UPDATE payload_json = VALUES(payload_json)
                    """, (normalized_subject, normalized_key, json.dumps(value, ensure_ascii=False)))
                conn.commit()
        return value

    def save_user_treeview_preferences(self, *, subject: str, view_key: str, column_order: list[str], hidden_columns: list[str]) -> dict:
        normalized_subject = str(subject or "").strip().lower()
        normalized_view_key = str(view_key or "").strip()
        if not normalized_subject or not normalized_view_key:
            return {}
        normalize = lambda values: list(dict.fromkeys(str(value or "").strip() for value in list(values or []) if str(value or "").strip()))
        payload = {"column_order": normalize(column_order), "hidden_columns": normalize(hidden_columns)}
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO user_treeview_preferences(subject, view_key, payload_json)
                        VALUES (%s, %s, %s)
                        ON DUPLICATE KEY UPDATE payload_json = VALUES(payload_json)
                        """,
                        (normalized_subject, normalized_view_key, json.dumps(payload, ensure_ascii=False)),
                    )
                conn.commit()
        return payload

    def save_dashboard_preferences(self, *, scope: str, cards_order: list[str], hidden_cards: list[str], pinned_cards: list[str] | None = None) -> list[dict]:
        normalized_scope = str(scope or "").strip().lower()
        if not normalized_scope:
            return []
        ordered: list[str] = []
        seen: set[str] = set()
        for raw_id in list(cards_order or []) + list(hidden_cards or []) + list(pinned_cards or []):
            card_id = str(raw_id or "").strip()
            if not card_id or card_id in seen:
                continue
            seen.add(card_id)
            ordered.append(card_id)
        hidden = {
            str(raw_id or "").strip()
            for raw_id in list(hidden_cards or [])
            if str(raw_id or "").strip()
        }
        pinned = {
            str(raw_id or "").strip()
            for raw_id in list(pinned_cards or [])
            if str(raw_id or "").strip()
        }
        with MariaDBFileManager._lock:
            self._ensure_database()
            with self._connect() as conn:
                with conn.cursor() as cursor:
                    if ordered:
                        placeholders = ", ".join(["%s"] * len(ordered))
                        cursor.execute(
                            f"""
                            DELETE FROM dashboard_preferences
                            WHERE dashboard_scope = %s AND card_id NOT IN ({placeholders})
                            """,
                            [normalized_scope, *ordered],
                        )
                    else:
                        cursor.execute(
                            "DELETE FROM dashboard_preferences WHERE dashboard_scope = %s",
                            (normalized_scope,),
                        )
                    if ordered:
                        cursor.executemany(
                            """
                            INSERT INTO dashboard_preferences(dashboard_scope, card_id, sort_order, is_hidden, is_pinned)
                            VALUES (%s, %s, %s, %s, %s)
                            ON DUPLICATE KEY UPDATE
                                sort_order = VALUES(sort_order),
                                is_hidden = VALUES(is_hidden),
                                is_pinned = VALUES(is_pinned)
                            """,
                            [
                                (normalized_scope, card_id, index, 1 if card_id in hidden else 0, 1 if card_id in pinned else 0)
                                for index, card_id in enumerate(ordered)
                            ],
                        )
                conn.commit()
        return self.list_dashboard_preferences(scope=normalized_scope)
