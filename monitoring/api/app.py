from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import json
import zipfile
from io import BytesIO
import ipaddress
import os
import re
import shutil
import socket
import subprocess
import ssl
import tempfile
import urllib.parse
import uuid
import time
import html as html_lib
import unicodedata
from http.cookies import SimpleCookie
from datetime import datetime, timedelta, timezone
from queue import Empty, Queue
from contextlib import asynccontextmanager, nullcontext, suppress
from dataclasses import dataclass
from copy import copy
from pathlib import Path
from typing import Callable, Optional
import threading

import httpx
from monitoring.services.navigation_entities import SETTINGS_KEY as NAVIGATION_SETTINGS_KEY, module_filter_catalog, normalize_entities, visible_entities, validate_role_entities
from monitoring.services.dashboard_overview import build_dashboard_overview, normalize_dashboard_indicators, network_equipment_overview, directory_agents_overview
from monitoring.services.shared_list_sources import resolve_field_options, validate_entity_removal, validate_source_defaults, require_editable_list
from monitoring.services.custom_service_uniqueness import normalize_duplicate_value
from monitoring.storage.mariadb_settings import MariaDBSettingsStore
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from monitoring.config.settings_secrets import store_credential
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.background import BackgroundTask

from monitoring.versioning import resolve_display_version
from monitoring.services.custom_service_diagnostics import (
    build_custom_service_diagnostic,
    build_custom_service_import_diagnostic,
    build_custom_service_text_encoding_audit,
)
from monitoring.services.module_permissions import (
    MODULE_PERMISSION_LABELS,
    can_manage_owned_custom_service,
    custom_service_module_code,
    normalize_module_permissions,
    relation_entity_module_code,
)
from monitoring.services.module_notifications import (
    ModuleNotificationBlocked,
    automation_task_spec,
    module_followup_recipients,
    scheduled_notification_identity,
    scheduled_notification_is_current,
)
from monitoring.services.record_reminders import (
    REMINDER_ACTION,
    REMINDER_NOTIFICATION_FIELD,
    process_record_reminders,
    reminder_notification_cycle,
    reminder_block_reason,
    require_current_reminder,
    sync_record_reminders,
)
from monitoring.services.mail_templates import edited_record_mail, record_template_fields, render_mail_template_text, render_record_preview, record_mail_config, validate_record_mail_config, mail_template_settings, mail_template_cc
from monitoring.services.followup_requests import sync_followup_reminder
from monitoring.config.runtime_environment import environment_banner_label
from monitoring.services.mail_addresses import normalize_email_addresses
from monitoring.services.provider_requests import (
    mail_completion_action, provider_display_name,
    MAIL_ACTIONS, ProviderRequestError, list_provider_templates, mark_provider_followups_sent,
    normalize_email_address, prepare_mail_provider_request, save_provider_followups,
)
from monitoring.services.password_inventory import build_password_inventory
from monitoring.api.schemas import (
    NavigationEntitiesRequest,
    AuthStatusResponse,
    AdminModuleActivationRequest,
    AdminModuleResponse,
    ActiveDirectoryCertificateImportRequest,
    ActiveDirectoryCertificateResponse,
    ActiveDirectoryCachePreviewResponse,
    ActiveDirectoryCacheRefreshRequest,
    ActiveDirectoryCacheRefreshResponse,
    ActiveDirectorySource,
    ActiveDirectorySourceListResponse,
    ActiveDirectorySourceUpsertRequest,
    ActiveDirectorySyncNowRequest,
    ActiveDirectorySyncProfile,
    ActiveDirectorySyncProfileListResponse,
    ActiveDirectorySyncProfilePreviewResponse,
    ActiveDirectorySyncProfileUpsertRequest,
    CustomServiceImportRequest,
    CustomServiceImportResponse,
    CustomServicePackageExportRequest,
    CustomServicePackageImportRequest,
    CustomServiceRecordActiveDirectoryImportRequest,
    CustomServiceRecordDuplicateBatchRequest,
    CustomServiceRecordDuplicateMergeRequest,
    CustomServiceRecordImportApplyResponse,
    CustomServiceRecordImportPreviewResponse,
    CustomServiceRecordImportRequest,
    InternalRecordImportRequest,
    CustomServiceRecordHistoryResponse,
    CustomServiceRecordQueryResponse,
    CustomServiceRelationResponse,
    CustomServiceRelationLinkCreateRequest,
    CustomServiceRelationLinksBatchRequest,
    CustomServiceDocumentLinkRequest,
    CustomServiceRelationLinkResponse,
    CustomServiceRelationsReplaceRequest,
    CustomServiceRelationUpsertRequest,
    SharedListResponse,
    SharedListUpsertRequest,
    SharedListItemResponse,
    SharedListItemUpsertRequest,
    SharedListImportResponse,
    AdminRoleResponse,
    AdminRoleUpsertRequest,
    AdminUserCreateRequest,
    AdminUserResponse,
    AdminUserUpdateRequest,
    BootstrapPasswordRequest,
    CustomServiceRecordResponse,
    CustomServiceRecordUpsertRequest,
    ModuleAuditBatch,
    CustomServiceResponse,
    CustomServiceDeleteImpactResponse,
    CustomServiceRelationImpactResponse,
    CustomServiceUpsertRequest,
    ConfigFileResponse,
    ConfigFileImportRequest,
    DashboardPreferencesResponse,
    DashboardPreferencesUpdateRequest,
    TreeViewPreferencesResponse,
    TreeViewPreferencesUpdateRequest,
    DatabaseImportRequest,
    WatermarkApplyRequest,
    WatermarkStateResponse,
    ConfigStorageStateResponse,
    DeviceCreateRequest,
    DeviceCredentialRevealRequest,
    DeviceCredentialRevealResponse,
    DeviceAccessCredentialUpdate,
    TerminalConfigUpdate,
    SSHAccountChange,
    SSHSetupRequest,
    SSHTrustUpdate,
    SSHPersonalUpdate,
    SSHWithdrawal,
    SSHPolicyChange,
    PasswordUpdateRequest,
    DeviceImportApplyResponse,
    DeviceImportPreviewResponse,
    DeviceImportRequest,
    DeviceResponse,
    DeviceTypeCreateRequest,
    DeviceTypeResponse,
    DeviceTypeSchemaResponse,
    DeviceTypeSchemaUpdateRequest,
    DeviceTypeUpdateRequest,
    DeviceUpdateRequest,
    LoginRequest,
    MessageResponse,
    NotificationTemplateResponse,
    NotificationTemplateUpsertRequest,
    RecordTemplatePreviewRequest,
    RecordMailPrepare,
    RecordMailEdit,
    RecordReminderDecision,
    NotificationTaskResponse,
    NotificationTaskStatusUpdateRequest,
    NotificationTaskUpdateRequest,
    ProviderRequestCreateInput,
    ProviderRequestPreviewInput,
    ProviderRequestResolveInput,
    ProviderRequestResponse,
    SetupFinalizeRequest,
    SetupStatusResponse,
    ModuleAccessResponse,
    MonitoringCapabilitiesResponse,
    MonitoringSnapshotResponse,
    MonitoringSummaryResponse,
    MonitoringTypeStateResponse,
    NetworkToolDnsLookupRequest,
    NetworkToolHttpCheckRequest,
    NetworkToolPingRequest,
    NetworkToolPortCheckRequest,
    NetworkScanRequest,
    NetworkScanRowResponse,
    NetworkToolResponse,
    NetworkToolSnmpCheckRequest,
    NetworkToolTracerouteRequest,
    RemoteStorageMountResponse,
    SessionContextResponse,
    SessionInfoResponse,
    SessionProfileResponse,
    SettingsResponse,
    SettingsUpdateRequest,
    StatusLogResponse,
    StorageTargetResponse,
    StorageTargetUpsertRequest,
    StorageExplorerDeleteRequest,
    StorageDocumentContext,
    StorageExplorerFolderCreateRequest,
    StorageExplorerItemResponse,
    StorageExplorerListResponse,
    StorageExplorerRootResponse,
    StorageExplorerUploadRequest,
    TokenResponse,
    UiConfigResponse,
    DatabaseBackupRequest,
    MaintenanceAction,
    MaintenanceApply,
    SecretsVaultStatusResponse,
)
from monitoring.backend.app_backend import ApplicationBackend, build_application_backend
from monitoring.config.settings import NotificationSettings, _secrets_store, load_settings, save_settings
from monitoring.config.hebergement_web import HebergementWebConfig, default_hebergement_web_path, save_hebergement_web_config
from monitoring.config.setup_installation import (
    default_install_env_file,
    default_setup_state_path,
    load_setup_state,
    read_setup_token,
    remove_setup_token,
    save_setup_state,
    update_install_env,
    SetupInstallationState,
)
from monitoring.models.devices_model import DevicesModel
from monitoring.services.auth_service import AuthService
from monitoring.services.auth_service import PasswordChangeRequiredError
from monitoring.services.config_storage_service import ConfigStorageService
from monitoring.services.device_config_file_service import DeviceConfigFileService
from monitoring.services.device_config_storage_contract import is_device_config_storage_service_code
from monitoring.services.device_type_service import DeviceTypeService
from monitoring.services.linked_file_service import LinkedFileService
from monitoring.services.monitoring_runtime_service import MonitoringRuntimeService
from monitoring.services.monitoring_service import MonitoringService
from monitoring.services.device_deployment import is_deployed_device
from monitoring.services.settings_service import ActiveDirectorySyncEngine, SettingsService
from monitoring.services.storage_target_service import StorageTargetService
from monitoring.services.caddy_manager import CaddyManager
from monitoring.services.automation_engine import (
    execute_rules,
    normalize_rules,
    normalize_validation_rules,
    validate_conditional_rules,
)
from monitoring.services.linked_record_automation import create_record_with_relations, record_write_transaction, write_linked_record
from monitoring.services.custom_service_documents import (
    document_entries,
    document_category,
    list_record_documents,
    validate_document_sources,
    resolve_document_folder,
    journal_document_event,
    remove_record_document,
)
from monitoring.services.custom_service_schema import (
    CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY,
    CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY,
    CUSTOM_SERVICE_CREDENTIAL_PURGE_KEYS,
    normalize_child_rows,
    normalize_field_key,
    normalize_service_code,
    normalize_service_fields,
    retain_provided_record_values,
    validate_record_patch,
    retain_values_for_missing_record_fields,
    validate_record_values,
)
from monitoring.services.custom_service_history import build_field_history_events
from monitoring.services.custom_service_index import backfill_record_index, normalize_record_query_filters
from monitoring.services.service_fields_import import (
    infer_service_fields_from_rows,
    infer_shared_list_items_from_rows,
    resolve_service_field_import_mapping,
)
from monitoring.services.device_inventory_tabular import (
    infer_devices_from_rows,
    export_devices_to_csv,
    resolve_effective_column_mapping,
)
from monitoring.services.custom_service_records_tabular import (
    infer_custom_service_records_from_rows,
    missing_required_import_fields,
    export_custom_service_records_to_csv,
    resolve_effective_record_column_mapping,
)
from monitoring.services.import_credentials_policy import (
    normalize_credential_import_mode,
    resolve_credential_import_values,
)
from monitoring.services.tabular_io import (
    encode_csv_bytes,
    parse_tabular_file_with_metadata,
    resolve_tabular_sheet_selection,
)
from monitoring.services.device_action_policy import default_device_access, validate_action_double_click
from monitoring.controllers.network_tools_controller import NetworkToolsController
from monitoring.services.network_scan_service import NetworkScanService
from monitoring.storage.mariadb_manager import CustomServiceAlreadyExistsError, MariaDBFileManager
from monitoring.shared.theme_manager import list_editor_color_keys, resolve_theme
from monitoring.utils.config_files import open_path_with_default_app
from monitoring.utils.logger import log_with_timestamp
from monitoring.services.sent_mail_archive import ArchivePreflightError
from monitoring.utils.notifications import send_alert_email
from monitoring.utils.process_runner import windows_no_window_kwargs

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
FAVICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
APP_VERSION = resolve_display_version()


def _safe_int_env(key: str, default: int, *, minimum: int = 1) -> int:
    try:
        value = int(str(os.environ.get(key) or "").strip() or int(default))
    except Exception:
        value = int(default)
    return max(int(minimum), int(value))


_MAX_NETWORK_SCAN_HOSTS = _safe_int_env("NMP_NETWORK_SCAN_MAX_IPS", 4096, minimum=64)


class WebStaticFiles(StaticFiles):
    # Application code must be revalidated.  Static HTML references can stay
    # unchanged across deployments; a week-long cache would otherwise keep an
    # older portal implementation alive after a server restart.
    REVALIDATE_EXTENSIONS = (".js", ".css")
    CACHEABLE_EXTENSIONS = (
        ".js",
        ".css",
        ".png",
        ".jpg",
        ".jpeg",
        ".svg",
        ".ico",
        ".woff",
        ".woff2",
    )
    LEGACY_PROXY_PREFIX_COOKIE = "itops_switch_proxy_prefix"
    LEGACY_PROXY_PATH_ROOTS = {
        "web",
        "hpe",
        "device",
        "htdocs",
        "html",
        "cgi",
        "cgi-bin",
        "xsl",
        "wcn",
        "wnm",
        "en",
        "cn",
        "images",
        "nextgen",
        "customdir",
        "skin",
    }

    @classmethod
    def _cookie_value(cls, scope, key: str) -> str:
        raw_cookie_header = ""
        for header_key, header_value in list(scope.get("headers") or []):
            if bytes(header_key or b"").lower() == b"cookie":
                raw_cookie_header = bytes(header_value or b"").decode("latin-1", errors="ignore")
                break
        if not raw_cookie_header:
            return ""
        jar = SimpleCookie()
        try:
            jar.load(raw_cookie_header)
        except Exception:
            return ""
        morsel = jar.get(str(key or ""))
        return str(morsel.value or "").strip() if morsel else ""

    @classmethod
    def _build_legacy_switch_proxy_redirect(cls, *, path: str, scope) -> str | None:
        normalized = str(path or "").replace("\\", "/").lstrip("/")
        if not normalized:
            return None
        root = normalized.split("/", 1)[0].strip().lower()
        if root not in cls.LEGACY_PROXY_PATH_ROOTS:
            return None
        proxy_prefix = cls._cookie_value(scope, cls.LEGACY_PROXY_PREFIX_COOKIE)
        if not proxy_prefix.startswith("/devices/") or "/web-ui" not in proxy_prefix:
            return None
        query = bytes(scope.get("query_string") or b"").decode("latin-1", errors="ignore")
        target = f"{proxy_prefix}/web/{normalized}"
        return f"{target}?{query}" if query else target

    async def get_response(self, path: str, scope):
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if int(exc.status_code or 0) != status.HTTP_404_NOT_FOUND:
                raise
            redirect_url = self._build_legacy_switch_proxy_redirect(path=path, scope=scope)
            if redirect_url:
                return RedirectResponse(url=redirect_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
            raise
        if response.status_code == status.HTTP_404_NOT_FOUND:
            redirect_url = self._build_legacy_switch_proxy_redirect(path=path, scope=scope)
            if redirect_url:
                return RedirectResponse(url=redirect_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
        lowered = str(path or "").lower()
        if response.status_code == status.HTTP_200_OK and lowered.endswith(self.REVALIDATE_EXTENSIONS):
            response.headers["Cache-Control"] = "no-cache, max-age=0, must-revalidate"
        elif response.status_code == status.HTTP_200_OK and lowered.endswith(self.CACHEABLE_EXTENSIONS):
            response.headers.setdefault("Cache-Control", "public, max-age=604800, stale-while-revalidate=86400")
        return response


@dataclass
class ApiServices:
    model: DevicesModel
    auth: AuthService
    device_types: DeviceTypeService
    monitoring: MonitoringService
    monitoring_runtime: MonitoringRuntimeService
    config_storage: ConfigStorageService
    linked_files: LinkedFileService
    device_config_files: DeviceConfigFileService
    network_tools: NetworkToolsController
    logs: MariaDBFileManager
    storage_targets: StorageTargetService
    settings_service: SettingsService
    settings_loader: Callable[[], NotificationSettings]
    settings_saver: Callable[[NotificationSettings], None]


def create_app(
    *,
    backend: Optional[ApplicationBackend] = None,
    model: Optional[DevicesModel] = None,
    auth_service: Optional[AuthService] = None,
    device_type_service: Optional[DeviceTypeService] = None,
    monitoring_runtime_service: Optional[MonitoringRuntimeService] = None,
    config_storage_service: Optional[ConfigStorageService] = None,
    logs_manager: Optional[MariaDBFileManager] = None,
    settings_loader: Callable[[], NotificationSettings] = load_settings,
    settings_saver: Callable[[NotificationSettings], None] = save_settings,
    stop_runtime_on_shutdown: bool = True,
) -> FastAPI:
    services = _build_api_services(
        backend=backend,
        model=model,
        auth_service=auth_service,
        device_type_service=device_type_service,
        monitoring_runtime_service=monitoring_runtime_service,
        config_storage_service=config_storage_service,
        logs_manager=logs_manager,
        settings_loader=settings_loader,
        settings_saver=settings_saver,
    )

    app = FastAPI(
        title="Network Monitoring API",
        version=APP_VERSION,
        lifespan=_build_lifespan(services, stop_runtime_on_shutdown),
    )
    app.state.services = services
    from monitoring.services.cartography_backgrounds import map_data_root
    app.mount("/web/cartography-data", WebStaticFiles(directory=str(map_data_root()), check_dir=False), name="cartography-data")
    app.mount("/web", WebStaticFiles(directory=str(WEB_DIR)), name="web")

    def get_services() -> ApiServices:
        return app.state.services

    def get_bearer_token(authorization: Optional[str] = Header(default=None)) -> str:
        raw = str(authorization or "").strip()
        if not raw.lower().startswith("bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton Bearer manquant.")
        token = raw[7:].strip()
        if not token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton Bearer vide.")
        return token

    def require_session(
        token: str = Depends(get_bearer_token),
        api: ApiServices = Depends(get_services),
    ):
        session = api.auth.get_session(token)
        if session is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalide ou expiree.")
        return session

    def require_module_access(module_code: str):
        normalized = str(module_code or "").strip().lower()

        def _dependency(
            session=Depends(require_session),
            api: ApiServices = Depends(get_services),
        ):
            checker = getattr(api.logs, "subject_has_module", None)
            if callable(checker):
                allowed = bool(checker(subject=str(session.subject), module_code=normalized))
            else:
                allowed = str(session.subject).strip().lower() == "sa"
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Acces refuse pour le module '{normalized}'.",
                )
            return session

        return _dependency

    def require_module_permission(module_code: str, permission: str):
        """Require one explicit operation permission from the shared module contract."""
        normalized_module = str(module_code or "").strip().lower()
        normalized_permission = str(permission or "").strip().lower()

        def _dependency(
            session=Depends(require_session),
            api: ApiServices = Depends(get_services),
        ):
            subject = str(session.subject or "").strip().lower()
            checker = getattr(api.logs, "subject_has_module_permission", None)
            allowed = subject == "sa" or (
                bool(checker(subject=subject, module_code=normalized_module, permission=normalized_permission))
                if callable(checker)
                else False
            )
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Droit '{normalized_permission}' requis pour le module '{normalized_module}'.",
                )
            return session

        return _dependency

    def require_any_module_access(*module_codes: str):
        """Authorize a shared resource from one of its owning modules.

        The network inventory is the single source of truth used by both the
        inventory module and Monitoring.  Keeping this policy here prevents a
        second API, model, or table from being introduced just for Monitoring.
        """
        normalized_codes = tuple(
            dict.fromkeys(str(code or "").strip().lower() for code in module_codes if str(code or "").strip())
        )

        def _dependency(
            session=Depends(require_session),
            api: ApiServices = Depends(get_services),
        ):
            checker = getattr(api.logs, "subject_has_module", None)
            allowed = (
                any(bool(checker(subject=str(session.subject), module_code=code)) for code in normalized_codes)
                if callable(checker)
                else str(session.subject).strip().lower() == "sa"
            )
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Acces refuse a la ressource inventaire.",
                )
            return session

        return _dependency

    def require_any_module_permission(*module_codes: str, permission: str):
        """Require one capability from any module that owns a shared resource."""
        normalized_codes = tuple(
            dict.fromkeys(str(code or "").strip().lower() for code in module_codes if str(code or "").strip())
        )
        normalized_permission = str(permission or "").strip().lower()

        def _dependency(
            session=Depends(require_session),
            api: ApiServices = Depends(get_services),
        ):
            subject = str(getattr(session, "subject", "") or "").strip().lower()
            checker = getattr(api.logs, "subject_has_module_permission", None)
            allowed = subject == "sa" or (
                any(
                    bool(checker(subject=subject, module_code=module_code, permission=normalized_permission))
                    for module_code in normalized_codes
                )
                if callable(checker)
                else False
            )
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Droit '{normalized_permission}' requis pour l'inventaire.",
                )
            return session

        return _dependency

    def require_websocket_session(token: str, api: ApiServices):
        session = api.auth.get_session(token)
        if session is None:
            return None
        return session

    def require_inventory_permission(*, api: ApiServices, session, permission: str) -> None:
        """Apply the shared inventory capability contract to an authenticated session."""
        require_any_module_permission(
            "network_equipment", "monitoring", permission=permission,
        )(session=session, api=api)

    require_monitoring_module = require_module_access("monitoring")
    require_inventory_module = require_any_module_access("network_equipment", "monitoring")
    require_admin_module = require_module_access("admin")

    _register_base_routes(app)
    _register_setup_routes(app, get_services)
    _register_auth_routes(app, get_services, get_bearer_token, require_session)
    from monitoring.api.ssh_routes import register_ssh_routes
    register_ssh_routes(app, get_services, require_session)
    _register_devices_routes(app, get_services, require_session, require_websocket_session, require_inventory_permission)
    _register_logs_routes(app, get_services, require_session, require_inventory_permission)
    _register_network_tools_routes(app, get_services, require_session, require_monitoring_module)
    _register_monitoring_routes(app, get_services, require_session, require_websocket_session, require_monitoring_module)
    _register_ui_routes(app, get_services, require_session, require_websocket_session)
    _register_config_routes(app, get_services, require_session, require_inventory_module)
    _register_directory_routes(app, get_services, require_module_permission)
    _register_treeview_export_routes(app, get_services, require_session)
    _register_settings_routes(app, get_services, require_session, require_admin_module)
    _register_admin_routes(app, get_services, require_session)
    return app


def _build_api_services(
    *,
    backend: Optional[ApplicationBackend],
    model: Optional[DevicesModel],
    auth_service: Optional[AuthService],
    device_type_service: Optional[DeviceTypeService],
    monitoring_runtime_service: Optional[MonitoringRuntimeService],
    config_storage_service: Optional[ConfigStorageService],
    logs_manager: Optional[MariaDBFileManager],
    settings_loader: Callable[[], NotificationSettings],
    settings_saver: Callable[[NotificationSettings], None],
) -> ApiServices:
    resolved_manager = logs_manager
    if resolved_manager is None and model is not None:
        resolved_manager = getattr(model, "manager", None)

    backend = backend or build_application_backend(
        manager=resolved_manager,
        settings_loader=settings_loader,
        settings_saver=settings_saver,
    )

    model = model or backend.model
    shared_manager = logs_manager or getattr(model, "manager", None) or backend.manager
    runtime_service = monitoring_runtime_service
    monitoring_service = backend.monitoring_service if model is backend.model else MonitoringService(model, logs_store=shared_manager)
    if runtime_service is None:
        if model is backend.model:
            runtime_service = backend.monitoring_runtime_service
        else:
            runtime_service = MonitoringRuntimeService(
                model,
                monitoring_service,
            )

    return ApiServices(
        model=model,
        auth=auth_service or backend.auth_service,
        device_types=device_type_service or backend.device_type_service,
        monitoring=monitoring_service,
        monitoring_runtime=runtime_service,
        config_storage=config_storage_service or backend.config_storage_service,
        linked_files=backend.linked_file_service,
        device_config_files=backend.device_config_file_service,
        network_tools=NetworkToolsController(),
        logs=shared_manager,
        storage_targets=backend.storage_target_service,
        settings_service=backend.settings_service,
        settings_loader=settings_loader or backend.settings_loader,
        settings_saver=settings_saver or backend.settings_saver,
    )


def _build_lifespan(services: ApiServices, stop_runtime_on_shutdown: bool):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.services = services
        from monitoring.services.collector_service import Collector
        app.state.collector = Collector(services.logs, write=app.state.collector_write,
                                        device_reader=getattr(services.model, "get_device_row", None))
        from monitoring.services.ssh_personal import run_key_cleanup
        collector_runner = asyncio.create_task(app.state.collector.run())
        notification_task_runner = asyncio.create_task(_run_notification_task_processor(services))
        config_sync_runner = asyncio.create_task(_run_config_storage_auto_sync_processor(services))
        switch_proxy_client = httpx.AsyncClient(
            timeout=httpx.Timeout(45.0, connect=10.0),
            verify=False,
            follow_redirects=False,
            limits=_SWITCH_PROXY_CLIENT_LIMITS,
        )
        _set_switch_proxy_http_client(switch_proxy_client)
        ssh_cleanup = asyncio.create_task(run_key_cleanup(services.logs))
        try:
            yield
        finally:
            ssh_cleanup.cancel()
            with suppress(asyncio.CancelledError):
                await ssh_cleanup
            await app.state.collector_deployments.shutdown()
            await app.state.ssh_broker.shutdown()
            notification_task_runner.cancel()
            collector_runner.cancel()
            with suppress(asyncio.CancelledError):
                await collector_runner
            await app.state.collector.close()
            config_sync_runner.cancel()
            with suppress(asyncio.CancelledError):
                await notification_task_runner
            with suppress(asyncio.CancelledError):
                await config_sync_runner
            _set_switch_proxy_http_client(None)
            try:
                await switch_proxy_client.aclose()
            except Exception as exc:
                log_with_timestamp(f"Erreur fermeture client proxy switch: {exc}", level="WARNING")
            if stop_runtime_on_shutdown:
                try:
                    services.monitoring_runtime.stop_all()
                    services.monitoring.shutdown()
                except Exception as exc:
                    log_with_timestamp(f"Erreur arret runtime API: {exc}", level="WARNING")

    return lifespan


def _active_device_config_backup_root(services: ApiServices) -> Path | None:
    """Return the active shared storage target for network-device configurations."""
    mounts = services.storage_targets.describe_remote_mounts(include_legacy_monitoring=False)
    for mount in list(mounts or []):
        if not is_device_config_storage_service_code(mount.get("service_code")):
            continue
        if not any(bool(mount.get(key)) for key in ("automount_active", "mounted", "accessible")):
            continue
        path = str(mount.get("target_path") or mount.get("mount_path") or "").strip()
        if path:
            return Path(path)
    return None


def _run_config_storage_auto_sync(services: ApiServices) -> tuple[bool, str]:
    """Synchronize device configuration files when the shared backup is enabled."""
    settings = services.settings_service.get()
    if not bool(getattr(settings, "config_auto_sync_enabled", False)):
        return False, "Copie automatique desactivee."

    backup_root = _active_device_config_backup_root(services)
    if backup_root is None:
        if str(getattr(settings, "config_storage_mode", "local") or "local").strip().lower() != "smb3":
            return False, "Aucune cible distante d'equipements reseau active."
        connected, message = services.config_storage.ensure_backup_connection()
        if not connected:
            return False, str(message or "Sauvegarde distante indisponible.")
        backup_root = services.config_storage.backup_root_dir()

    stats = services.device_config_files.sync_local_versions_to_backup(backup_root=backup_root)
    return True, f"Versions locales analysees: {int(stats.scanned)} | Fichiers sauvegardes: {int(stats.copied)}"


async def _run_config_storage_auto_sync_processor(services: ApiServices) -> None:
    last_sync_at = 0.0
    while True:
        try:
            await asyncio.sleep(5)
            settings = services.settings_service.get()
            interval = max(5, int(getattr(settings, "config_auto_sync_interval_seconds", 3600) or 3600))
            now = time.monotonic()
            if now - last_sync_at < interval:
                continue
            completed, message = await asyncio.to_thread(_run_config_storage_auto_sync, services)
            last_sync_at = now
            if completed:
                log_with_timestamp(f"Sauvegarde automatique des configurations terminee. {message}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            last_sync_at = time.monotonic()
            log_with_timestamp(f"Erreur sauvegarde automatique des configurations: {exc}", level="WARNING")


def _notification_task_due_at(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("T", " "))
    except ValueError:
        return None


def _notification_task_template_type(task: dict) -> str:
    field = str((task or {}).get("trigger_field_key") or "").strip().lower()
    value = str((task or {}).get("trigger_value") or "").strip().lower()
    if field == "automation" and ":" in value:
        template, _, _ = automation_task_spec(task)
        if template:
            return template
        parts = value.split(":")
        return (parts[1] if len(parts) >= 3 else parts[-1]) or "generic:reminder"
    if field and value:
        return f"{field}:{value}"
    return field or "generic:reminder"


def _automation_task_recipient_spec(task: dict) -> tuple[str, str]:
    _, kind, value = automation_task_spec(task or {})
    return kind, value


def _automation_email_recipients(services: ApiServices, task: dict) -> list[str]:
    """Resolve an automation recipient when delivery occurs."""
    kind, value = _automation_task_recipient_spec(task)
    if kind == "module_followup" or task.get("trigger_field_key") == REMINDER_NOTIFICATION_FIELD:
        return module_followup_recipients(
            services.logs, service_code=str(task.get("source_service_code") or ""),
            record_id=str(task.get("source_record_id") or ""),
        )
    if not kind or not value:
        return []
    email_pattern = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    def addresses(raw: object) -> list[str]:
        return [item.strip() for item in re.split(r"[,;\s]+", str(raw or "")) if email_pattern.match(item.strip())]
    if kind == "address":
        return addresses(value)
    records_lister = getattr(services.logs, "list_custom_service_records", None)
    services_lister = getattr(services.logs, "list_custom_services", None)
    users_lister = getattr(services.logs, "list_auth_users", None)
    if not callable(records_lister) or not callable(services_lister):
        return []
    source_code, source_record = str(task.get("source_service_code") or "").strip().lower(), str(task.get("source_record_id") or "").strip()
    if kind == "field":
        record = next((row for row in records_lister(service_code=source_code) if str(row.get("id") or "") == source_record), {})
        return addresses((record.get("values") or {}).get(value))
    if kind == "service":
        service_code, _, field_key = value.partition(":")
        found: set[str] = set()
        for record in records_lister(service_code=service_code.strip().lower()) or []:
            for key, cell in dict(record.get("values") or {}).items():
                if field_key == key or (not field_key and ("mail" in str(key).lower() or "email" in str(key).lower())):
                    found.update(addresses(cell))
        return sorted(found)
    subjects = set()
    checker = getattr(services.logs, "subject_has_module_permission", None)
    if kind in {"user", "role"} and callable(users_lister) and callable(checker):
        for user in users_lister():
            subject = str(user.get("subject") or "").strip().lower()
            selected = subject == value.lower() if kind == "user" else value.lower() in {str(role).lower() for role in user.get("role_codes") or []}
            if selected and user.get("is_active", False) and checker(subject=subject, module_code=relation_entity_module_code(source_code), permission="read"):
                subjects.add(subject)
    found: set[str] = set()
    for service in services_lister() or []:
        for record in records_lister(service_code=str(service.get("code") or "")) or []:
            values = dict(record.get("values") or {})
            identifiers = {str(values.get(key) or "").lower() for key in ("subject", "login", "username", "identifiant", "user")}
            if identifiers & subjects:
                for key, cell in values.items():
                    if "mail" in str(key).lower() or "email" in str(key).lower():
                        found.update(addresses(cell))
    return sorted(found)


def _render_notification_task_content(services: ApiServices, task: dict) -> tuple[str, str, dict | None]:
    title = str(task.get("title") or "Rappel ITops").strip() or "Rappel ITops"
    message = str(task.get("message") or "").strip() or title
    finder = getattr(services.logs, "find_notification_template", None)
    if not callable(finder):
        return title, message, None
    module_code = str(task.get("source_service_code") or "").strip().lower()
    task_type = _notification_task_template_type(task)
    by_code = getattr(services.logs, "get_notification_template", None)
    template = by_code(code=task_type) if callable(by_code) else None
    if template and (not template.get("is_active") or str(template.get("module_code") or "").strip().lower() not in {"", module_code}):
        template = None
    template = template or finder(module_code=module_code, task_type=task_type)
    if not template:
        return title, message, None
    if template.get("task_type") == "record:preview":
        raise ValueError("Ce modèle est réservé à l’aperçu sur une fiche.")
    variables = {
        "task.id": str(task.get("id") or ""),
        "task.label": title,
        "task.message": message,
        "task.due_at": str(task.get("due_at") or ""),
        "task.status": str(task.get("status") or ""),
        "task.type": task_type,
        "module.code": module_code,
        "record.id": str(task.get("source_record_id") or ""),
        "trigger.field": str(task.get("trigger_field_key") or ""),
        "trigger.value": str(task.get("trigger_value") or ""),
        "app.name": "ITops",
    }
    subject = render_mail_template_text(str(template.get("subject_template") or ""), variables).strip() or title
    body = render_mail_template_text(str(template.get("body_template") or ""), variables).strip() or message
    return subject, body, template


def _render_notification_task_message(services: ApiServices, task: dict) -> tuple[str, str]:
    title, message, _ = _render_notification_task_content(services, task)
    return title, message


def _execute_notification_task(services: ApiServices, task: dict) -> dict:
    """Send one pending notification task through the same path as the scheduler."""
    task_id = str((task or {}).get("id") or "").strip()
    if not task_id:
        raise ValueError("Tache notification introuvable.")
    if str((task or {}).get("status") or "").strip().lower() != "pending":
        raise ValueError("Seule une tache a traiter peut etre executee.")
    updater = getattr(services.logs, "set_notification_task_status", None)
    if not callable(updater):
        raise RuntimeError("Mise a jour des taches notification indisponible.")
    guarded_date = task.get("trigger_field_key") == "automation" and str(task.get("trigger_value") or "").startswith("scheduled-")
    if task.get("trigger_field_key") == REMINDER_NOTIFICATION_FIELD or guarded_date:
        if not services.logs.claim_notification_task(task_id=task_id):
            raise ValueError("Cette notification a déjà été prise en charge. Actualisez la liste.")
    if str(task.get("trigger_field_key") or "") == "followup_request":
        getter = getattr(services.logs, "get_provider_request", None)
        followup = getter(request_id=str(task.get("trigger_value") or "")) if callable(getter) else None
        if not followup or str(followup.get("status") or "").lower() not in {"sent", "partial"}:
            return dict(updater(task_id=task_id, status="cancelled") or {})
    try:
        if guarded_date and not scheduled_notification_is_current(services.logs, task):
            return dict(updater(task_id=task_id, status="cancelled") or {})
        if task.get("trigger_field_key") == REMINDER_NOTIFICATION_FIELD:
            request_id, _, expected_revision = str(task.get("trigger_value") or "").partition(":")
            request = services.logs.get_provider_request(request_id=request_id)
            if (not request or request["status"] != "awaiting_approval"
                    or str(reminder_notification_cycle(request)) != expected_revision
                    or reminder_block_reason(services.logs, request)):
                return dict(updater(task_id=task_id, status="cancelled") or {})
        recipients = _automation_email_recipients(services, task)
        recipient_kind, _ = _automation_task_recipient_spec(task)
        if recipient_kind and not recipients:
            raise ModuleNotificationBlocked("Aucun destinataire valide et autorisé pour cette notification. Vérifiez son paramétrage.")
        title, message, template = _render_notification_task_content(services, task)
        settings = mail_template_settings(services.settings_service.get(), template)
        copies = mail_template_cc(settings, template)
    except ValueError:
        updater(task_id=task_id, status="blocked")
        raise
    try:
        send_alert_email(title, message, settings=settings, recipients=recipients or None, cc=copies)
    except Exception:
        if task.get("trigger_field_key") == REMINDER_NOTIFICATION_FIELD or guarded_date:
            updater(task_id=task_id, status="delivery_unknown")
        raise
    return dict(updater(task_id=task_id, status="sent") or {})


def _run_custom_service_automation_processor(services: ApiServices) -> None:
    """Scheduled entry point for the same generic rule contract as the API."""
    logs = services.logs
    lister = getattr(logs, "list_custom_services", None)
    records_lister = getattr(logs, "list_custom_service_records", None)
    saver = getattr(logs, "save_custom_service_record", None)
    if not all(callable(item) for item in (lister, records_lister, saver)):
        return
    for service in list(lister() or []):
        try:
            config = json.loads(str(service.get("treeview_config") or "{}"))
        except Exception:
            config = {}
        rules = list(config.get("automation_rules") or [])
        if not rules:
            continue
        code = str(service.get("code") or "").strip().lower()
        for record in list(records_lister(service_code=code) or []):
            record_id = str(record.get("id") or "")
            try:
                transaction = getattr(logs, "record_automation_transaction", None)
                with transaction(service_code=code, record_id=record_id) if callable(transaction) else nullcontext(logs) as store:
                    if store is None:
                        continue
                    current = store.list_custom_service_records(service_code=code, record_id=record_id)[0] if callable(transaction) else record
                    definition = store.get_custom_service(code=code) if callable(transaction) else service
                    _execute_custom_service_automation_event(store, service=definition, record=current, actor="automation",
                        event={"type": "scheduled", "source": "scheduler", "updated_at": str(current.get("updated_at") or "")})
            except Exception:
                # One malformed module must not stop the notification worker.
                continue


async def _run_notification_task_processor(services: ApiServices) -> None:
    while True:
        try:
            await asyncio.sleep(60)
            lister = getattr(services.logs, "list_notification_tasks", None)
            if not callable(lister):
                continue
            now = datetime.now()
            now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
            if callable(getattr(services.logs, "list_record_mail_reminders", None)):
                await asyncio.to_thread(process_record_reminders, services.logs)
            await asyncio.to_thread(_run_custom_service_automation_processor, services)
            pending_tasks = await asyncio.to_thread(lister, status_filter="pending", limit=100)
            due_tasks = [
                dict(task or {})
                for task in list(pending_tasks or [])
                if (due_at := _notification_task_due_at(str((task or {}).get("due_at") or ""))) is not None
                and due_at <= (now_utc if task.get("trigger_field_key") == REMINDER_NOTIFICATION_FIELD else now)
            ]
            if not due_tasks:
                continue
            for task in due_tasks:
                task_id = str(task.get("id") or "").strip()
                try:
                    await asyncio.to_thread(_execute_notification_task, services, task)
                except Exception as exc:
                    log_with_timestamp(f"Tache notification non envoyee {task_id}: {exc}", level="WARNING")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log_with_timestamp(f"Erreur processeur taches notification: {exc}", level="WARNING")


def _resolve_setup_server_hint_ip(request: Request | None) -> tuple[str, str]:
    access_host = ""
    if request is not None:
        try:
            access_host = str(request.url.hostname or "").strip()
        except Exception:
            access_host = ""
    hint_ip = ""
    if access_host:
        try:
            parsed = ipaddress.ip_address(access_host)
            if getattr(parsed, "version", 0) == 4:
                hint_ip = access_host
        except Exception:
            pass

    if not hint_ip:
        candidates: list[str] = []
        try:
            for item in socket.getaddrinfo(socket.gethostname(), None, family=socket.AF_INET):
                ip = str(item[4][0] or "").strip()
                if ip and ip != "127.0.0.1":
                    candidates.append(ip)
        except Exception:
            pass
        if candidates:
            hint_ip = candidates[0]
    return access_host, hint_ip


def _build_setup_status(api: ApiServices, request: Request | None = None) -> SetupStatusResponse:
    state = load_setup_state()
    has_admin_password = bool(api.auth.has_admin_password())
    # Once technical installation is marked completed, do not reopen setup wizard.
    # Admin password bootstrap is handled by the auth/portal flow.
    setup_required = not bool(state.completed)
    if str(os.environ.get("NMP_DEV_SKIP_SETUP_WIZARD") or "").strip().lower() in {"1", "true", "yes", "on"}:
        setup_required = False
    has_token = bool(read_setup_token())
    access_host, hint_ip = _resolve_setup_server_hint_ip(request)
    return SetupStatusResponse(
        setup_required=setup_required,
        setup_completed=bool(state.completed),
        has_setup_token=has_token,
        has_admin_password=has_admin_password,
        app_version=APP_VERSION,
        hebergement_config_path=str(default_hebergement_web_path()),
        install_env_path=str(default_install_env_file()),
        server_access_host=access_host,
        server_hint_ip=hint_ip,
    )


_SAFE_DB_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_]+$")
_SAFE_DB_HOST_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")


def _quote_sql_identifier(name: str) -> str:
    return f"`{str(name or '').replace('`', '``')}`"


def _quote_sql_literal(value: str) -> str:
    return "'" + str(value or "").replace("\\", "\\\\").replace("'", "''") + "'"


def _read_install_env_value(key: str) -> str:
    target = default_install_env_file()
    if not target.is_file():
        return ""
    wanted = str(key or "").strip()
    if not wanted:
        return ""
    try:
        for raw in target.read_text(encoding="utf-8").splitlines():
            line = str(raw or "").strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            current_key, value = line.split("=", 1)
            if str(current_key or "").strip() != wanted:
                continue
            parsed = str(value or "").strip()
            if len(parsed) >= 2 and parsed[0] == "'" and parsed[-1] == "'":
                parsed = parsed[1:-1].replace("'\"'\"'", "'")
            return parsed.strip()
    except Exception:
        return ""
    return ""


def _provision_local_mariadb_from_setup(payload: SetupFinalizeRequest) -> None:
    if str(os.environ.get("NMP_SETUP_SKIP_MARIADB_PROVISION") or "").strip() in {"1", "true", "yes", "on"}:
        return

    db_name = str(payload.db_name or "").strip()
    db_user = str(payload.db_user or "").strip()
    db_password = str(payload.db_password or "")
    db_host = str(payload.db_host or "127.0.0.1").strip() or "127.0.0.1"
    root_password = str(payload.mariadb_root_password or "").strip()

    if not _SAFE_DB_IDENTIFIER_RE.match(db_name):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nom de base MariaDB invalide (caracteres autorises: lettres, chiffres, underscore).",
        )
    if not _SAFE_DB_IDENTIFIER_RE.match(db_user):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nom d'utilisateur MariaDB invalide (caracteres autorises: lettres, chiffres, underscore).",
        )
    if not _SAFE_DB_HOST_RE.match(db_host):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Host MariaDB invalide.",
        )

    try:
        import pymysql  # type: ignore
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Client MariaDB Python indisponible: {exc}",
        ) from exc

    current_root_password = str(os.environ.get("NMP_MARIADB_ROOT_PASSWORD") or "").strip()
    persisted_root_password = _read_install_env_value("NMP_MARIADB_ROOT_PASSWORD")
    db_name_sql = _quote_sql_identifier(db_name)
    db_user_sql = _quote_sql_literal(db_user)
    db_password_sql = _quote_sql_literal(db_password)
    grant_hosts: list[str] = []
    for candidate in (db_host, "localhost", "127.0.0.1"):
        host = str(candidate or "").strip()
        if host and host not in grant_hosts:
            grant_hosts.append(host)

    statements = [f"CREATE DATABASE IF NOT EXISTS {db_name_sql} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"]
    for host in grant_hosts:
        host_sql = _quote_sql_literal(host)
        statements.extend(
            [
                f"CREATE USER IF NOT EXISTS {db_user_sql}@{host_sql} IDENTIFIED BY {db_password_sql}",
                f"ALTER USER {db_user_sql}@{host_sql} IDENTIFIED BY {db_password_sql}",
                f"GRANT ALL PRIVILEGES ON {db_name_sql}.* TO {db_user_sql}@{host_sql}",
            ]
        )
    root_password_sql = _quote_sql_literal(root_password)
    statements.extend(
        [
            f"ALTER USER IF EXISTS 'root'@'localhost' IDENTIFIED BY {root_password_sql}",
            f"ALTER USER IF EXISTS 'root'@'127.0.0.1' IDENTIFIED BY {root_password_sql}",
            "FLUSH PRIVILEGES",
        ]
    )

    connection = None
    last_error: Exception | None = None
    attempts: list[str] = []
    socket_candidates = ("/run/mysqld/mysqld.sock", "/var/run/mysqld/mysqld.sock")
    root_password_candidates: list[str] = []
    for candidate in (current_root_password, persisted_root_password, root_password, ""):
        if candidate not in root_password_candidates:
            root_password_candidates.append(candidate)

    for root_candidate in root_password_candidates:
        for socket_path in socket_candidates:
            if not Path(socket_path).exists():
                continue
            try:
                connection = pymysql.connect(
                    unix_socket=socket_path,
                    user="root",
                    password=root_candidate,
                    autocommit=True,
                    charset="utf8mb4",
                    cursorclass=pymysql.cursors.Cursor,
                )
                break
            except Exception as exc:
                last_error = exc
                attempts.append(f"socket:{socket_path} user=root password={'YES' if root_candidate else 'NO'} -> {exc}")
        if connection is not None:
            break

    if connection is None:
        for root_candidate in root_password_candidates:
            try:
                connection = pymysql.connect(
                    host="127.0.0.1",
                    port=int(payload.db_port),
                    user="root",
                    password=root_candidate,
                    autocommit=True,
                    charset="utf8mb4",
                    cursorclass=pymysql.cursors.Cursor,
                )
                break
            except Exception as exc:
                last_error = exc
                attempts.append(f"tcp:127.0.0.1:{int(payload.db_port)} user=root password={'YES' if root_candidate else 'NO'} -> {exc}")

    if connection is None:
        if _provision_local_mariadb_with_cli(
            payload=payload,
            sql_statements=statements,
            root_password_candidates=root_password_candidates,
        ):
            return
        detail = "Impossible d'appliquer automatiquement la configuration MariaDB locale (connexion root indisponible via socket/TCP local)."
        if attempts:
            detail = f"{detail} Tentatives: {' || '.join(attempts[-4:])}"
        elif last_error is not None:
            detail = f"{detail} Detail: {last_error}"
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)

    try:
        with connection.cursor() as cursor:
            for sql in statements:
                cursor.execute(sql)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Echec de provisionnement MariaDB automatique: {exc}",
        ) from exc
    finally:
        try:
            connection.close()
        except Exception:
            pass


def _provision_local_mariadb_with_cli(
    *,
    payload: SetupFinalizeRequest,
    sql_statements: list[str],
    root_password_candidates: list[str],
) -> bool:
    if not shutil.which("mysql"):
        return False
    sql_text = ";\n".join([str(stmt or "").strip().rstrip(";") for stmt in sql_statements if str(stmt or "").strip()]) + ";\n"
    try:
        candidates: list[list[str]] = []
        for root_candidate in root_password_candidates:
            base = ["mysql", "-u", "root"]
            if root_candidate:
                base.append(f"-p{root_candidate}")
            candidates.append(base + ["--socket=/run/mysqld/mysqld.sock"])
            candidates.append(base + ["--socket=/var/run/mysqld/mysqld.sock"])
            candidates.append(
                base
                + [
                    "-h",
                    "127.0.0.1",
                    "-P",
                    str(int(payload.db_port)),
                ]
            )
        for cmd in candidates:
            completed = subprocess.run(
                cmd,
                input=sql_text,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            return_code = int(completed.returncode) if completed.returncode is not None else 1
            if return_code == 0:
                return True
    except Exception:
        return False
    return False


def _verify_mariadb_application_login(payload: SetupFinalizeRequest, *, timeout_seconds: int = 20) -> None:
    if str(os.environ.get("NMP_SETUP_SKIP_MARIADB_PROVISION") or "").strip() in {"1", "true", "yes", "on"}:
        return

    try:
        import pymysql  # type: ignore
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Client MariaDB Python indisponible: {exc}",
        ) from exc

    host = str(payload.db_host or "127.0.0.1").strip() or "127.0.0.1"
    port = int(payload.db_port)
    user = str(payload.db_user or "").strip()
    password = str(payload.db_password or "")
    db_name = str(payload.db_name or "").strip()
    deadline = time.monotonic() + max(1, int(timeout_seconds))
    last_error: Exception | None = None

    while time.monotonic() < deadline:
        try:
            connection = pymysql.connect(
                host=host,
                port=port,
                user=user,
                password=password,
                database=db_name,
                charset="utf8mb4",
                autocommit=True,
                cursorclass=pymysql.cursors.Cursor,
                connect_timeout=3,
                read_timeout=3,
                write_timeout=3,
            )
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1")
            finally:
                try:
                    connection.close()
                except Exception:
                    pass
            return
        except Exception as exc:
            last_error = exc
            time.sleep(1)

    detail = "Validation des identifiants MariaDB applicatifs impossible."
    if last_error is not None:
        detail = f"{detail} Detail: {last_error}"
    raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)


def _extract_public_url_parts(public_url: str) -> tuple[str, str]:
    raw = str(public_url or "").strip()
    if not raw:
        return "", ""
    parsed = urllib.parse.urlparse(raw)
    if str(parsed.scheme or "").lower() != "https":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="URL publique invalide: le schema doit etre https://",
        )
    host = str(parsed.hostname or "").strip().lower()
    if not host:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="URL publique invalide: hostname manquant.",
        )
    if not _SAFE_DB_HOST_RE.match(host):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="URL publique invalide: hostname non supporte.",
        )
    return raw, host


def _run_subprocess_checked(args: list[str], *, timeout: int = 90, env: dict[str, str] | None = None) -> None:
    completed = subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=int(timeout),
        check=False,
        env=env,
    )
    return_code = int(completed.returncode) if completed.returncode is not None else 1
    if return_code == 0:
        return
    stderr = str(completed.stderr or "").strip()
    stdout = str(completed.stdout or "").strip()
    if stderr and stdout:
        detail = f"stdout: {stdout} | stderr: {stderr}"
    else:
        detail = stderr or stdout or f"exit code {return_code}"
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"Echec commande systeme ({' '.join(args)}): {detail}",
    )


def _assert_binary_available(binary_name: str, package_hint: str) -> None:
    if shutil.which(binary_name):
        return
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=(
            f"Binaire '{binary_name}' introuvable. Installez le paquet '{package_hint}' via le bootstrap "
            "avant de relancer la finalisation du wizard."
        ),
    )


def _normalize_reverse_proxy_type(value: object) -> str:
    normalized = str(value or "aucun").strip().lower()
    if normalized in {"nginx", "caddy"}:
        return normalized
    return "aucun"


def _should_skip_reverse_proxy_setup() -> bool:
    return str(os.environ.get("NMP_SETUP_SKIP_REVERSE_PROXY_SETUP") or "").strip().lower() in {"1", "true", "yes", "on"}


def _is_systemctl_available() -> bool:
    return os.name == "posix" and shutil.which("systemctl") is not None


def _systemd_service_exists(service_name: str) -> bool:
    if not _is_systemctl_available():
        return False
    completed = subprocess.run(
        ["systemctl", "list-unit-files", "--no-legend", "--no-pager", f"{service_name}.service"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return_code = int(completed.returncode) if completed.returncode is not None else 1
    if return_code != 0:
        return False
    target = f"{service_name}.service"
    return any(
        str(line or "").strip().startswith(target)
        for line in str(completed.stdout or "").splitlines()
    )


def _disable_reverse_proxy_service_if_present(service_name: str) -> None:
    if not _is_systemctl_available() or not _systemd_service_exists(service_name):
        return
    _run_subprocess_checked(["systemctl", "disable", "--now", service_name], timeout=90)


def _enable_reverse_proxy_service_if_needed(service_name: str) -> None:
    if not _is_systemctl_available() or not _systemd_service_exists(service_name):
        return
    completed = subprocess.run(
        ["systemctl", "enable", service_name],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    return_code = int(completed.returncode) if completed.returncode is not None else 1
    if return_code == 0:
        return
    probe = subprocess.run(
        ["systemctl", "is-enabled", service_name],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    state = str(probe.stdout or probe.stderr or "").strip().lower()
    if "enabled" in state:
        return
    stdout = str(completed.stdout or "").strip()
    stderr = str(completed.stderr or "").strip()
    if stderr and stdout:
        detail = f"stdout: {stdout} | stderr: {stderr}"
    else:
        detail = stderr or stdout or f"exit code {return_code}"
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=f"Echec commande systeme (systemctl enable {service_name}): {detail}",
    )


def _sync_reverse_proxy_runtime(*, reverse_proxy: str, public_url: str, upstream_port: int) -> str:
    normalized_proxy = _normalize_reverse_proxy_type(reverse_proxy)
    trimmed_public_url = str(public_url or "").strip()
    if normalized_proxy == "aucun":
        if not _should_skip_reverse_proxy_setup():
            _disable_reverse_proxy_service_if_present("nginx")
            _disable_reverse_proxy_service_if_present("caddy")
        return trimmed_public_url

    target_url, target_host = _extract_public_url_parts(trimmed_public_url)
    if _should_skip_reverse_proxy_setup():
        return target_url

    # Etat deterministe: on coupe les deux avant de relancer uniquement celui choisi.
    _disable_reverse_proxy_service_if_present("nginx")
    _disable_reverse_proxy_service_if_present("caddy")

    if normalized_proxy == "caddy":
        _configure_caddy_reverse_proxy(site_host=target_host, upstream_port=upstream_port)
        return target_url
    if normalized_proxy == "nginx":
        _configure_nginx_reverse_proxy(site_host=target_host, upstream_port=upstream_port)
        return target_url
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Type de reverse proxy non supporte.")


def _reverse_proxy_runtime_changed(
    *,
    current_settings: NotificationSettings,
    reverse_proxy: str,
    public_url: str,
    upstream_port: int,
) -> bool:
    return (
        _normalize_reverse_proxy_type(getattr(current_settings, "web_server_reverse_proxy_type", "aucun"))
        != _normalize_reverse_proxy_type(reverse_proxy)
        or str(getattr(current_settings, "web_server_public_url", "") or "").strip()
        != str(public_url or "").strip()
        or max(1, int(getattr(current_settings, "web_server_port", 8000) or 8000))
        != max(1, int(upstream_port or 8000))
    )


def _web_server_runtime_changed(
    *,
    current_settings: NotificationSettings,
    next_payload: dict,
    reverse_proxy: str,
    public_url: str,
) -> bool:
    return (
        str(getattr(current_settings, "web_server_host", "127.0.0.1") or "127.0.0.1").strip()
        != str(next_payload.get("web_server_host", "127.0.0.1") or "127.0.0.1").strip()
        or max(1, int(getattr(current_settings, "web_server_port", 8000) or 8000))
        != max(1, int(next_payload.get("web_server_port", 8000) or 8000))
        or bool(getattr(current_settings, "web_server_autostart", False))
        != bool(next_payload.get("web_server_autostart", False))
        or _normalize_reverse_proxy_type(getattr(current_settings, "web_server_reverse_proxy_type", "aucun"))
        != _normalize_reverse_proxy_type(reverse_proxy)
        or str(getattr(current_settings, "web_server_public_url", "") or "").strip()
        != str(public_url or "").strip()
    )


def _configure_caddy_reverse_proxy(*, site_host: str, upstream_port: int) -> None:
    _assert_binary_available("caddy", "caddy")
    caddyfile = Path(str(os.environ.get("NMP_CADDYFILE_PATH") or "/etc/caddy/Caddyfile").strip())
    caddyfile.parent.mkdir(parents=True, exist_ok=True)
    caddyfile.write_text(
        (
            f"{site_host} {{\n"
            f"    reverse_proxy 127.0.0.1:{int(upstream_port)}\n"
            f"    tls internal\n"
            f"}}\n"
        ),
        encoding="utf-8",
    )
    _enable_reverse_proxy_service_if_needed("caddy")
    _run_subprocess_checked(["systemctl", "restart", "caddy"], timeout=90)
    _run_subprocess_checked(["systemctl", "is-active", "--quiet", "caddy"], timeout=30)


def _ensure_self_signed_tls_for_nginx(*, site_host: str) -> tuple[Path, Path]:
    cert_dir = Path(str(os.environ.get("NMP_NGINX_TLS_DIR") or "/etc/itops/tls").strip())
    cert_dir.mkdir(parents=True, exist_ok=True)
    safe_host = re.sub(r"[^A-Za-z0-9_.-]", "_", site_host)
    cert_path = cert_dir / f"{safe_host}.crt"
    key_path = cert_dir / f"{safe_host}.key"
    if cert_path.is_file() and key_path.is_file():
        return cert_path, key_path
    _assert_binary_available("openssl", "openssl")
    _run_subprocess_checked(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-sha256",
            "-days",
            "825",
            "-subj",
            f"/CN={site_host}",
            "-addext",
            f"subjectAltName=DNS:{site_host}",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
        ],
        timeout=90,
    )
    try:
        key_path.chmod(0o600)
        cert_path.chmod(0o644)
    except Exception:
        pass
    return cert_path, key_path


def _configure_nginx_reverse_proxy(*, site_host: str, upstream_port: int) -> None:
    _assert_binary_available("nginx", "nginx")
    cert_path, key_path = _ensure_self_signed_tls_for_nginx(site_host=site_host)
    site_available = Path(str(os.environ.get("NMP_NGINX_SITE_PATH") or "/etc/nginx/sites-available/itops.conf").strip())
    site_enabled = Path(str(os.environ.get("NMP_NGINX_ENABLED_PATH") or "/etc/nginx/sites-enabled/itops.conf").strip())
    site_available.parent.mkdir(parents=True, exist_ok=True)
    site_enabled.parent.mkdir(parents=True, exist_ok=True)
    site_available.write_text(
        (
            "server {\n"
            "    listen 80;\n"
            f"    server_name {site_host};\n"
            "    return 301 https://$host$request_uri;\n"
            "}\n\n"
            "server {\n"
            "    listen 443 ssl;\n"
            f"    server_name {site_host};\n"
            f"    ssl_certificate {cert_path};\n"
            f"    ssl_certificate_key {key_path};\n"
            "    ssl_protocols TLSv1.2 TLSv1.3;\n"
            "    ssl_session_cache shared:SSL:10m;\n"
            "    ssl_session_timeout 1d;\n"
            "    location / {\n"
            f"        proxy_pass http://127.0.0.1:{int(upstream_port)};\n"
            "        proxy_set_header Host $host;\n"
            "        proxy_set_header X-Real-IP $remote_addr;\n"
            "        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
            "        proxy_set_header X-Forwarded-Proto https;\n"
            "    }\n"
            "}\n"
        ),
        encoding="utf-8",
    )
    if site_enabled.exists() or site_enabled.is_symlink():
        try:
            site_enabled.unlink()
        except Exception:
            pass
    site_enabled.symlink_to(site_available)
    default_site = Path("/etc/nginx/sites-enabled/default")
    if default_site.exists() or default_site.is_symlink():
        try:
            default_site.unlink()
        except Exception:
            pass
    _run_subprocess_checked(["nginx", "-t"], timeout=60)
    _enable_reverse_proxy_service_if_needed("nginx")
    _run_subprocess_checked(["systemctl", "restart", "nginx"], timeout=90)
    _run_subprocess_checked(["systemctl", "is-active", "--quiet", "nginx"], timeout=30)


def _configure_reverse_proxy_from_setup(*, reverse_proxy: str, public_url: str, upstream_port: int) -> str:
    return _sync_reverse_proxy_runtime(
        reverse_proxy=reverse_proxy,
        public_url=public_url,
        upstream_port=upstream_port,
    )


def _register_setup_routes(app: FastAPI, get_services) -> None:
    @app.get("/setup/status", response_model=SetupStatusResponse)
    def setup_status(request: Request, api: ApiServices = Depends(get_services)) -> SetupStatusResponse:
        return _build_setup_status(api, request=request)

    @app.post("/setup/finalize", response_model=MessageResponse)
    def setup_finalize(payload: SetupFinalizeRequest, api: ApiServices = Depends(get_services)) -> MessageResponse:
        status_payload = _build_setup_status(api)
        if not status_payload.setup_required:
            return MessageResponse(message="Installation deja finalisee.", redirect_url="/portal")

        expected_token = read_setup_token()
        provided_token = str(payload.setup_token or "").strip()
        if expected_token and provided_token != expected_token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token d'installation invalide.")

        admin_password = str(payload.admin_password or "").strip()
        if len(admin_password) < 8:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Mot de passe admin trop court (min 8).")
        root_password = str(payload.mariadb_root_password or "").strip()
        if len(root_password) < 8:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Mot de passe root MariaDB obligatoire (min 8).",
            )

        if not api.auth.has_admin_password():
            api.auth.set_admin_password(admin_password)

        _provision_local_mariadb_from_setup(payload)
        _verify_mariadb_application_login(payload, timeout_seconds=20)

        reverse_proxy = _normalize_reverse_proxy_type(payload.reverse_proxy_type)

        public_url = str(payload.url_publique or "").strip()
        if reverse_proxy != "aucun" and not public_url:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="URL publique obligatoire quand un reverse proxy est active.",
            )
        hebergement = HebergementWebConfig(
            hote_ecoute=str(payload.hote_ecoute or "0.0.0.0").strip() or "0.0.0.0",
            port_ecoute=int(payload.port_ecoute),
            demarrage_auto_service=True,
            utiliser_url_publique_reverse_proxy=bool(public_url),
            url_publique=public_url,
            reverse_proxy_actif=reverse_proxy != "aucun",
            reverse_proxy_type=reverse_proxy,
        )
        save_hebergement_web_config(hebergement)
        redirect_url = _configure_reverse_proxy_from_setup(
            reverse_proxy=reverse_proxy,
            public_url=public_url,
            upstream_port=int(payload.port_ecoute),
        )

        current_settings = api.settings_service.get()
        updated_settings = NotificationSettings(**current_settings.__dict__)
        updated_settings.web_server_host = hebergement.hote_ecoute
        updated_settings.web_server_port = hebergement.port_ecoute
        updated_settings.web_server_autostart = bool(hebergement.demarrage_auto_service)
        updated_settings.web_server_public_url = public_url
        updated_settings.web_server_use_public_url = reverse_proxy != "aucun"
        updated_settings.web_server_reverse_proxy_type = reverse_proxy
        api.settings_service.save(updated_settings)
        api.monitoring.apply_notification_settings(updated_settings)

        env_updates = {
            "NMP_MARIADB_HOST": str(payload.db_host or "127.0.0.1").strip() or "127.0.0.1",
            "NMP_MARIADB_PORT": str(int(payload.db_port)),
            "NMP_MARIADB_USER": str(payload.db_user or "itops").strip() or "itops",
            "NMP_MARIADB_PASSWORD": str(payload.db_password or "").strip(),
            "NMP_MARIADB_DATABASE": str(payload.db_name or "itops").strip() or "itops",
            "NMP_MARIADB_ROOT_PASSWORD": root_password,
            "NMP_HEBERGEMENT_CONFIG": str(default_hebergement_web_path()),
            "NMP_SETUP_CONFIG": str(default_setup_state_path()),
        }
        update_install_env(env_updates)

        now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        save_setup_state(
            SetupInstallationState(
                completed=True,
                completed_at=now_iso,
                completed_by="wizard-web",
                reverse_proxy_type=reverse_proxy,
                public_url=public_url,
            )
        )
        remove_setup_token()
        resolved_redirect = str(redirect_url or "").strip() or "/portal"
        return MessageResponse(
            message=(
                "Installation finalisee (config ITops + MariaDB + reverse proxy appliquee). "
                "Vous pouvez ouvrir ITops via l'URL publique configuree."
            ),
            redirect_url=resolved_redirect,
        )


def _register_base_routes(app: FastAPI) -> None:
    @app.get("/health")
    def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def web_portal_index(request: Request) -> Response:
        proxy_prefix = _resolve_switch_proxy_prefix_from_request(request)
        if proxy_prefix:
            switch_redirect_url = _resolve_switch_proxy_root_redirect_url(request=request, proxy_prefix=proxy_prefix)
            if switch_redirect_url:
                return RedirectResponse(
                    url=switch_redirect_url,
                    status_code=status.HTTP_307_TEMPORARY_REDIRECT,
                )
            return RedirectResponse(
                url="/portal",
                status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            )
        services = app.state.services
        if _build_setup_status(services).setup_required:
            return FileResponse(WEB_DIR / "setup.html")
        return FileResponse(WEB_DIR / "portal.html", headers={"Cache-Control": "no-store"})

    @app.get("/portal", include_in_schema=False)
    def web_portal_alias() -> FileResponse:
        services = app.state.services
        if _build_setup_status(services).setup_required:
            return RedirectResponse(url="/setup", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
        return FileResponse(WEB_DIR / "portal.html", headers={"Cache-Control": "no-store"})

    @app.get("/setup", include_in_schema=False)
    def web_setup_page() -> FileResponse:
        services = app.state.services
        if not _build_setup_status(services).setup_required:
            return RedirectResponse(url="/portal", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
        return FileResponse(WEB_DIR / "setup.html")

    @app.get("/monitoring", include_in_schema=False)
    def web_app_index() -> RedirectResponse:
        return RedirectResponse(url="/portal#module=monitoring", status_code=status.HTTP_307_TEMPORARY_REDIRECT)

    @app.get("/monitoring/", include_in_schema=False)
    def web_app_index_slash() -> RedirectResponse:
        return RedirectResponse(url="/portal#module=monitoring", status_code=status.HTTP_307_TEMPORARY_REDIRECT)

    @app.get("/network-equipment", include_in_schema=False)
    @app.get("/network-equipment/", include_in_schema=False)
    def web_network_equipment_index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(FAVICON_PATH)


def _register_auth_routes(app: FastAPI, get_services, get_bearer_token, require_session) -> None:
    @app.get("/auth/status", response_model=AuthStatusResponse)
    def auth_status(api: ApiServices = Depends(get_services)) -> AuthStatusResponse:
        return AuthStatusResponse(
            has_admin_password=api.auth.has_admin_password(),
            first_start_required=api.auth.first_start_required(),
        )

    @app.post("/auth/bootstrap", response_model=MessageResponse)
    def bootstrap_admin_password(
        payload: BootstrapPasswordRequest,
        api: ApiServices = Depends(get_services),
        authorization: Optional[str] = Header(default=None),
    ) -> MessageResponse:
        if api.auth.has_admin_password():
            token = get_bearer_token(authorization)
            session = api.auth.get_session(token)
            if session is None:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Initialisation deja effectuee.")
        api.auth.set_admin_password(payload.password)
        return MessageResponse(message="Mot de passe administrateur configure.")

    @app.post("/auth/login", response_model=TokenResponse)
    def login(payload: LoginRequest, api: ApiServices = Depends(get_services)) -> TokenResponse:
        try:
            session = api.auth.login(
                payload.password,
                username=payload.username,
                new_password=payload.new_password,
            )
        except PasswordChangeRequiredError as exc:
            raise HTTPException(status_code=status.HTTP_428_PRECONDITION_REQUIRED, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        if session is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Identifiants invalides.")
        return TokenResponse(access_token=session.token, expires_at=session.expires_at.isoformat())

    @app.post("/auth/logout", response_model=MessageResponse)
    async def logout(
        token: str = Depends(get_bearer_token),
        api: ApiServices = Depends(get_services),
    ) -> MessageResponse:
        if not await asyncio.to_thread(api.auth.logout, token):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalide ou expiree.")
        app.state.ssh_broker.logout(token)
        return MessageResponse(message="Deconnexion effectuee.")

    @app.get("/auth/me", response_model=SessionInfoResponse)
    def auth_me(session=Depends(require_session)) -> SessionInfoResponse:
        return SessionInfoResponse(subject=session.subject, expires_at=session.expires_at.isoformat())

    def _resolve_session_profile(*, api: ApiServices, subject: str) -> SessionProfileResponse:
        normalized_subject = str(subject or "").strip().lower()
        label = normalized_subject
        role_code = ""
        role_label = ""
        list_users = getattr(api.logs, "list_auth_users", None)
        list_roles = getattr(api.logs, "list_auth_roles", None)
        try:
            if callable(list_users):
                users = list_users()
                user = next((row for row in users if str(row.get("subject") or "").strip().lower() == normalized_subject), None)
                if isinstance(user, dict):
                    label = str(user.get("label") or label).strip() or label
                    role_code = str((user.get("role_codes") or [""])[0] or "").strip().lower()
            if callable(list_roles) and role_code:
                roles = list_roles()
                role = next((row for row in roles if str(row.get("code") or "").strip().lower() == role_code), None)
                if isinstance(role, dict):
                    role_label = str(role.get("label") or "").strip()
        except Exception:
            pass
        if not role_code:
            checker = getattr(api.logs, "subject_has_auth_role", None)
            if callable(checker):
                try:
                    if bool(checker(subject=normalized_subject, role_code="admin")):
                        role_code = "admin"
                except Exception:
                    pass
        if not role_code:
            role_code = "admin" if normalized_subject == "sa" else "user"
        if not role_label:
            role_label = role_code.capitalize()
        return SessionProfileResponse(
            subject=normalized_subject,
            label=label,
            role_code=role_code,
            role_label=role_label,
        )

    def _resolve_session_modules(*, api: ApiServices, subject: str) -> list[ModuleAccessResponse]:
        lister = getattr(api.logs, "list_subject_modules", None)
        if callable(lister):
            rows = lister(subject=str(subject))
        else:
            rows = [
                {
                    "code": "monitoring",
                    "label": "Monitoring",
                    "route_path": "/monitoring",
                    "is_active": True,
                    "granted": str(subject).strip().lower() == "sa",
                }
            ]
        latest_cache = getattr(api.logs, "latest_sync_source_cache_timestamp", None)
        latest_records = getattr(api.logs, "latest_custom_service_record_sync_timestamp", None)
        counter_cache = getattr(api.logs, "count_sync_source_cache_entries", None)
        counter_records = getattr(api.logs, "count_custom_service_records", None)
        services_lister = getattr(api.logs, "list_custom_services", None)
        records_lister = getattr(api.logs, "list_custom_service_records", None)
        cache_lister = getattr(api.logs, "list_sync_source_cache_entries", None)
        device_lister = getattr(api.model, "list_devices", None)
        if callable(latest_cache) or callable(latest_records) or callable(counter_cache) or callable(counter_records) or callable(device_lister):
            sync_targets = {
                "directory_agents": ("cache", "users"),
                "directory_services": ("cache", "organizational_units"),
                "service_emails": ("records", "emails"),
            }
            enriched_rows = []
            for row in list(rows or []):
                payload = dict(row or {})
                code = str(payload.get("code") or "").strip().lower()
                sync_kind, sync_target = sync_targets.get(code, ("", ""))
                service_code = ""
                route_path = str(payload.get("route_path") or "")
                if route_path.startswith("/#service="):
                    service_code = route_path.removeprefix("/#service=").strip().lower()
                elif code.startswith("service_") and code != "service_emails":
                    service_code = code.removeprefix("service_").strip().lower()
                try:
                    if sync_kind == "cache" and callable(latest_cache):
                        payload["last_sync_at"] = latest_cache(source_kind="active_directory", target_kind=sync_target)
                    elif sync_kind == "records" and callable(latest_records):
                        payload["last_sync_at"] = latest_records(
                            service_code=sync_target,
                            source_kind="active_directory",
                            target_kind="email_accounts",
                        )
                except Exception:
                    payload["last_sync_at"] = ""
                try:
                    if sync_kind == "cache" and callable(counter_cache):
                        payload["item_count"] = counter_cache(source_kind="active_directory", target_kind=sync_target)
                    elif sync_kind == "records" and callable(counter_records):
                        payload["item_count"] = counter_records(service_code=sync_target)
                    elif service_code and callable(counter_records):
                        payload["item_count"] = counter_records(service_code=service_code)
                    elif code == "network_equipment" and callable(device_lister):
                        payload["item_count"] = len(list(device_lister() or []))
                except Exception:
                    payload["item_count"] = 0
                try:
                    raw_tile_config = str(payload.pop("treeview_config", "") or "")
                    tile_config = json.loads(raw_tile_config) if raw_tile_config else {}
                    payload["tile_config"] = tile_config.get("tile") if isinstance(tile_config.get("tile"), dict) else {}
                except Exception:
                    payload["tile_config"] = {}
                enriched_rows.append(payload)
            rows = enriched_rows
        # The portal must remain complete after a hard reload.  These shared
        # fallbacks cover storage adapters that expose the generic service
        # readers but not the optimized count helpers.
        services_by_code: dict[str, dict] = {}
        if callable(services_lister):
            try:
                services_by_code = {
                    str(service.get("code") or "").strip().lower(): dict(service or {})
                    for service in list(services_lister() or [])
                    if str(service.get("code") or "").strip()
                }
            except Exception:
                services_by_code = {}
        can_manage_module_activation = _resolve_session_profile(api=api, subject=subject).role_code == "admin"
        sync_managed = getattr(api.logs, "is_custom_service_sync_managed", None)
        system_service = getattr(api.logs, "is_system_custom_service_code", None)
        protected_module_codes = {
            "monitoring",
            "directory_agents",
            "directory_services",
            "service_emails",
            "service_technical_accounts",
        }
        for row in list(rows or []):
            payload = row if isinstance(row, dict) else {}
            code = str(payload.get("code") or "").strip().lower()
            route_path = str(payload.get("route_path") or "")
            service_code = (
                route_path.removeprefix("/#service=").strip().lower()
                if route_path.startswith("/#service=")
                else code.removeprefix("service_").strip().lower()
                if code.startswith("service_")
                else ""
            )
            service = services_by_code.get(service_code)
            payload["can_deactivate"] = bool(
                can_manage_module_activation
                and code not in protected_module_codes
                and not bool(service and service.get("is_technical"))
                and not (service and callable(system_service) and bool(system_service(service_code)))
                and not (service and callable(sync_managed) and bool(sync_managed(code=service_code)))
            )
            if service is not None:
                payload["icon"] = str(service.get("icon") or payload.get("icon") or "")
                payload["color"] = str(service.get("color") or payload.get("color") or "")
                try:
                    config = json.loads(str(service.get("treeview_config") or "{}"))
                    payload["tile_config"] = config.get("tile") if isinstance(config.get("tile"), dict) else {}
                except Exception:
                    payload["tile_config"] = {}
                if callable(records_lister):
                    try:
                        payload["item_count"] = len(list(records_lister(service_code=service_code) or []))
                    except Exception:
                        pass
            elif code in {"directory_agents", "directory_services"} and callable(cache_lister):
                target_kind = "users" if code == "directory_agents" else "organizational_units"
                try:
                    payload["item_count"] = len(list(cache_lister(source_kind="active_directory", target_kind=target_kind, limit=5000) or []))
                except Exception:
                    pass
        return [ModuleAccessResponse(**row) for row in rows]

    @app.get("/auth/me/profile", response_model=SessionProfileResponse)
    def auth_me_profile(
        session=Depends(require_session),
        api: ApiServices = Depends(get_services),
    ) -> SessionProfileResponse:
        return _resolve_session_profile(api=api, subject=str(session.subject or ""))

    @app.get("/auth/me/modules", response_model=list[ModuleAccessResponse])
    def auth_me_modules(
        response: Response,
        session=Depends(require_session),
        api: ApiServices = Depends(get_services),
    ) -> list[ModuleAccessResponse]:
        # The portal cards contain mutable inventory counts and custom-service
        # presentation.  Do not let a browser/proxy replay an incomplete
        # response after a Ctrl+F5 instead of asking the current backend.
        response.headers["Cache-Control"] = "no-store"
        return _resolve_session_modules(api=api, subject=str(session.subject or ""))

    @app.get("/auth/me/context", response_model=SessionContextResponse)
    def auth_me_context(
        session=Depends(require_session),
        api: ApiServices = Depends(get_services),
    ) -> SessionContextResponse:
        profile = _resolve_session_profile(api=api, subject=str(session.subject or ""))
        modules = _resolve_session_modules(api=api, subject=str(session.subject or ""))
        return SessionContextResponse(
            subject=profile.subject,
            expires_at=session.expires_at.isoformat(),
            label=profile.label,
            role_code=profile.role_code,
            role_label=profile.role_label,
            modules=modules,
        )


def _stable_version_token(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]


def _assert_version_token(*, expected: str, received: str, resource_label: str) -> None:
    normalized_received = str(received or "").strip()
    if not normalized_received:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Conflit de modification: token de version manquant pour {resource_label}. Recharge la vue puis recommence.",
        )
    if normalized_received == str(expected or "").strip():
        return
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=f"Conflit de modification: {resource_label} a ete modifie par un autre utilisateur. Recharge la vue puis recommence.",
    )


def _device_version_source(row: dict) -> dict:
    payload = dict(row or {})
    return {
        "id": str(payload.get("id") or ""),
        "device_type": str(payload.get("device_type") or payload.get("type") or ""),
        "name": str(payload.get("name") or ""),
        "ip": str(payload.get("ip") or ""),
        "description": str(payload.get("description") or ""),
        "notify": bool(payload.get("notify", True)),
        "id_Teamviewer": str(payload.get("id_Teamviewer") or ""),
        "device_subtype": str(payload.get("device_subtype") or payload.get("type") or ""),
        "action_double_click": str(payload.get("action_double_click") or ""),
        "web_url": str(payload.get("web_url") or ""),
        "ssh_user": str(payload.get("ssh_user") or ""),
        "custom_data": {
            str(key): str(value or "")
            for key, value in dict(payload.get("custom_data") or {}).items()
        },
    }


def _device_version_token(row: dict) -> str:
    return _stable_version_token(_device_version_source(row))


def _with_device_version_token(row: dict) -> dict:
    payload = dict(row or {})
    payload["device_subtype"] = str(payload.get("device_subtype") or payload.get("type") or "")
    payload["version_token"] = _device_version_token(payload)
    return payload


def _type_version_source(row: dict) -> dict:
    payload = dict(row or {})
    return {
        "code": str(payload.get("code") or ""),
        "label": str(payload.get("label") or ""),
        "icon": str(payload.get("icon") or ""),
        "monitoring_enabled": bool(payload.get("monitoring_enabled", True)),
        "config_backups_enabled": payload.get("config_backups_enabled", None),
        "is_system": bool(payload.get("is_system", False)),
        "sort_order": int(payload.get("sort_order") or 0),
    }


def _type_version_token(row: dict) -> str:
    return _stable_version_token(_type_version_source(row))


def _with_type_version_token(row: dict) -> dict:
    payload = dict(row or {})
    payload["version_token"] = _type_version_token(payload)
    return payload


def _schema_version_token(*, fields: list[dict], actions: list[dict]) -> str:
    normalized = {
        "fields": [dict(item or {}) for item in list(fields or [])],
        "actions": [dict(item or {}) for item in list(actions or [])],
    }
    return _stable_version_token(normalized)


def _role_version_token(row: dict) -> str:
    payload = dict(row or {})
    return _stable_version_token(
        {
            "code": str(payload.get("code") or ""),
            "label": str(payload.get("label") or ""),
            "is_system": bool(payload.get("is_system", False)),
            "sort_order": int(payload.get("sort_order") or 0),
            "navigation_entity_codes": sorted(payload["navigation_entity_codes"]) if isinstance(payload.get("navigation_entity_codes"),list) else None,
            "module_codes": sorted(str(item or "") for item in list(payload.get("module_codes") or [])),
            "module_permissions": {
                str(code): sorted(str(permission or "") for permission in list(values or []))
                for code, values in sorted(dict(payload.get("module_permissions") or {}).items())
            },
        }
    )


def _with_role_version_token(row: dict) -> dict:
    payload = dict(row or {})
    payload["version_token"] = _role_version_token(payload)
    return payload


def _user_version_token(row: dict) -> str:
    payload = dict(row or {})
    return _stable_version_token(
        {
            "subject": str(payload.get("subject") or ""),
            "label": str(payload.get("label") or ""),
            "is_active": bool(payload.get("is_active", True)),
            "must_change_password": bool(payload.get("must_change_password", False)),
            "role_codes": sorted(str(item or "") for item in list(payload.get("role_codes") or [])),
        }
    )


def _with_user_version_token(row: dict) -> dict:
    payload = dict(row or {})
    payload["version_token"] = _user_version_token(payload)
    return payload


def _custom_service_version_token(row: dict) -> str:
    payload = dict(row or {})
    fields = [dict(item or {}) for item in list(payload.get("fields") or [])]
    return _stable_version_token(
        {
            "code": str(payload.get("code") or ""),
            "label": str(payload.get("label") or ""),
            "is_active": bool(payload.get("is_active", True)),
            "is_technical": bool(payload.get("is_technical", False)),
            "credentials_enabled": bool(payload.get("credentials_enabled", False)),
            "child_enabled": bool(payload.get("child_enabled", False)),
            "child_label": str(payload.get("child_label") or ""),
            "sort_order": int(payload.get("sort_order") or 0),
            "icon": str(payload.get("icon") or ""),
            "color": str(payload.get("color") or ""),
            "tile_config": dict(payload.get("tile_config") or {}),
            "directory_association": dict(payload.get("directory_association") or {}),
            "relationship_inheritance": dict(payload.get("relationship_inheritance") or {}),
            "fields": fields,
        }
    )


def _with_custom_service_version_token(row: dict) -> dict:
    payload = dict(row or {})
    payload["version_token"] = _custom_service_version_token(payload)
    return payload


def _custom_service_record_version_token(row: dict) -> str:
    payload = dict(row or {})
    values = {
        str(key): value
        for key, value in dict(payload.get("values") or {}).items()
        if str(key) not in {"agents_lies", "services_deduits"}
    }
    return _stable_version_token(
        {
            "id": str(payload.get("id") or ""),
            "service_code": str(payload.get("service_code") or ""),
            "values": values,
            "children": [dict(item or {}) for item in list(payload.get("children") or [])],
            "created_at": str(payload.get("created_at") or ""),
            "updated_at": str(payload.get("updated_at") or ""),
        }
    )


def _with_custom_service_record_version_token(row: dict) -> dict:
    payload = dict(row or {})
    payload["version_token"] = _custom_service_record_version_token(payload)
    return payload


def _extract_custom_service_credential_values(values: dict[str, object] | None, *, enabled: bool) -> dict[str, str]:
    if not enabled or not isinstance(values, dict):
        return {}
    output: dict[str, str] = {}
    if CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY in values or "login" in values:
        output[CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY] = str(values.get(CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY) or values.get("login") or "").strip()
    if CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY in values or "password" in values:
        raw_password = str(values.get(CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY) or values.get("password") or "")
        if raw_password:
            output[CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY] = raw_password
    return output


def verify_credential_session(api, session, payload):
    subject = str(getattr(session, "subject", "") or "").strip()
    if not subject or not api.auth.verify_user_password(subject, str(payload.session_password or "")):
        raise HTTPException(status_code=403, detail="Mot de passe de session invalide.")


def _custom_service_credential_secret_account(service_code: str, record_id: str) -> str:
    """Stable vault key; secrets never belong in the record payload."""
    return f"__custom_service_credential__{str(service_code or '').strip().lower()}__{str(record_id or '').strip()}"


def _custom_service_record_password(service_code: str, record_id: str) -> str:
    return _secrets_store().get_password(_custom_service_credential_secret_account(service_code, record_id))


def _store_custom_service_record_password(service_code: str, record_id: str, password: str) -> None:
    account = _custom_service_credential_secret_account(service_code, record_id)
    store_credential(_secrets_store(), account, str(password or ""))


def _strip_custom_service_credential_password(values: dict[str, object] | None) -> tuple[dict[str, object], str]:
    sanitized = dict(values or {})
    password = str(sanitized.pop(CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY, "") or sanitized.pop("password", "") or "")
    sanitized.pop("password", None)
    return sanitized, password


def _migrate_legacy_custom_service_record_password(api: ApiServices, row: dict, *, service_code: str) -> dict:
    """Move a pre-vault password out of MariaDB without changing record history."""
    payload = dict(row or {})
    values, legacy_password = _strip_custom_service_credential_password(dict(payload.get("values") or {}))
    if not legacy_password:
        return payload
    record_id = str(payload.get("id") or "").strip()
    if not record_id:
        return payload
    _store_custom_service_record_password(service_code, record_id, legacy_password)
    remover = getattr(api.logs, "remove_custom_service_record_credential_password", None)
    if callable(remover):
        remover(service_code=service_code, record_id=record_id)
    payload["values"] = values
    return payload


def _custom_service_record_response(
    api: ApiServices,
    row: dict,
    *,
    service_code: str,
    credentials_enabled: bool,
    include_credentials: bool = True,
) -> dict:
    stored_record = _migrate_legacy_custom_service_record_password(api, row, service_code=service_code) if credentials_enabled else dict(row or {})
    has_credential_password = credentials_enabled and bool(
        _custom_service_record_password(service_code, str(stored_record.get("id") or ""))
    )
    return _custom_service_record_response_payload(
        stored_record,
        credentials_enabled=credentials_enabled,
        has_credential_password=has_credential_password,
        version_source=stored_record,
        include_credentials=include_credentials,
    )


def _custom_service_record_response_payload(
    row: dict,
    *,
    credentials_enabled: bool,
    has_credential_password: bool | None = None,
    version_source: dict | None = None,
    include_credentials: bool = True,
) -> dict:
    # The version token is a concurrency contract with persistence.  It must
    # never be derived from a response decorated for the UI (credential masks,
    # resolved relations, history summaries, etc.).  Keeping the storage row
    # explicit prevents any presentation feature from creating false conflicts.
    payload = dict(row or {})
    payload["version_token"] = _custom_service_record_version_token(version_source if version_source is not None else payload)
    values = dict(payload.get("values") or {})
    has_password = False
    if credentials_enabled:
        has_password = (
            bool(has_credential_password)
            if has_credential_password is not None
            else bool(str(values.get(CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY) or values.get("password") or "").strip())
        )
    # Disabling the capability preserves stored credentials, never their visibility.
    values.pop(CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY, None)
    values.pop("password", None)
    if not credentials_enabled or not include_credentials:
        values.pop(CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY, None)
        values.pop("login", None)
        has_password = False
    payload["values"] = values
    payload["has_credential_password"] = has_password
    payload["credential_password_masked"] = "********" if has_password else ""
    return payload


def _restricted_device_secrets(api, session):
    from monitoring.services.ssh_policies import restricted_devices
    return restricted_devices(api.logs, session.subject)


def _require_access_secret(api, session, device_id, access):
    from monitoring.services.ssh_policies import protected_access
    if access.strip().lower() == "ssh" and protected_access(_restricted_device_secrets(api, session), device_id, access):
        raise HTTPException(403, "Identifiants d’inscription SSH réservés aux administrateurs autorisés.")


def _device_schema_supports_credentials(fields: list[dict]) -> bool:
    keys = {
        str(field.get("field_key") or "").strip().lower()
        for field in list(fields or [])
        if isinstance(field, dict)
    }
    return "device_login" in keys and "device_password" in keys


def _sanitize_device_import_preview_rows(rows: list[dict]) -> list[dict]:
    sanitized_rows: list[dict] = []
    for row in list(rows or []):
        payload = dict(row or {})
        if "device_password" in payload:
            payload["device_password"] = ""
        sanitized_rows.append(payload)
    return sanitized_rows


def _format_device_import_row_error(*, name: str, ip: str, exc: Exception) -> str:
    label = str(name or ip or "Ligne").strip()
    raw = str(exc or "").strip()
    lowered = raw.lower()
    if "adresse ip deja utilisee" in lowered or "duplicate" in lowered:
        reason = "adresse IP deja utilisee par un autre equipement"
    elif "incorrect string value" in lowered or "data too long" in lowered:
        reason = "une valeur est trop longue ou contient un caractere non accepte par la base"
    elif "cannot add or update" in lowered or "foreign key" in lowered:
        reason = "reference invalide dans la base"
    elif raw:
        reason = raw
    else:
        reason = "erreur d'enregistrement inconnue"
    return f"{label} ({ip}): import impossible - {reason}."


def _sync_imported_device_custom_fields_to_schema(
    *,
    api: ApiServices,
    device_type: str,
    custom_data: dict[str, object],
    schema_cache: dict[str, tuple[list[dict], list[dict]]],
) -> int:
    normalized_type = str(device_type or "").strip().lower()
    if not normalized_type or not isinstance(custom_data, dict) or not custom_data:
        return 0
    fields, actions = schema_cache.get(normalized_type) or api.device_types.load_schema(normalized_type)
    existing_keys = {
        str(field.get("field_key") or "").strip().lower()
        for field in list(fields or [])
        if isinstance(field, dict)
    }
    next_sort = max([int(field.get("sort_order") or 0) for field in list(fields or []) if isinstance(field, dict)] or [0])
    added = 0
    next_fields = [dict(field or {}) for field in list(fields or [])]
    for index, key in enumerate(dict(custom_data or {}).keys()):
        label = str(key or "").strip()
        if not label:
            continue
        field_key = normalize_field_key(field_key=key, label=label, index=index)
        if not field_key or field_key.lower() in existing_keys:
            continue
        next_sort += 10
        next_fields.append(
            {
                "field_key": field_key,
                "label": field_key.replace("_", " ").strip().capitalize() or field_key,
                "field_kind": "text",
                "required": False,
                "options": "",
                "default_value": "",
                "show_in_table": True,
                "sort_order": next_sort,
            }
        )
        existing_keys.add(field_key.lower())
        added += 1
    if added:
        api.device_types.replace_schema(type_code=normalized_type, fields=next_fields, actions=actions)
        schema_cache[normalized_type] = api.device_types.load_schema(normalized_type)
    else:
        schema_cache[normalized_type] = (fields, actions)
    return added


def _custom_service_import_contains_credentials(values: dict[str, object] | None) -> bool:
    source = values if isinstance(values, dict) else {}
    for key in (
        CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY,
        CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY,
        "login",
        "password",
    ):
        if str(source.get(key) or "").strip():
            return True
    return False


def _shared_list_version_token(row: dict) -> str:
    payload = dict(row or {})
    return _stable_version_token(
        {
            "code": str(payload.get("code") or ""),
            "label": str(payload.get("label") or ""),
            "is_system": bool(payload.get("is_system", False)),
            "sort_order": int(payload.get("sort_order") or 0),
            "item_count": int(payload.get("item_count") or 0),
        }
    )


def _with_shared_list_version_token(row: dict) -> dict:
    payload = dict(row or {})
    payload["version_token"] = _shared_list_version_token(payload)
    return payload


def _shared_list_item_version_token(row: dict) -> str:
    payload = dict(row or {})
    return _stable_version_token(
        {
            "list_code": str(payload.get("list_code") or ""),
            "code": str(payload.get("code") or ""),
            "label": str(payload.get("label") or ""),
            "is_active": bool(payload.get("is_active", True)),
            "sort_order": int(payload.get("sort_order") or 0),
        }
    )


def _with_shared_list_item_version_token(row: dict) -> dict:
    payload = dict(row or {})
    payload["version_token"] = _shared_list_item_version_token(payload)
    return payload


def _decode_base64_payload(*, content_base64: object) -> bytes:
    try:
        return base64.b64decode(str(content_base64 or ""), validate=True)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Contenu base64 invalide: {exc}") from exc


def _backup_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _safe_unlink(path: str | Path) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except Exception:
        pass


def _database_cli_env(manager) -> dict[str, str]:
    env = dict(os.environ)
    password = str(getattr(manager, "password", "") or "")
    if password:
        env["MYSQL_PWD"] = password
    return env


def _database_cli_base_args(manager) -> list[str]:
    db_name = str(getattr(manager, "db_name", "") or "").strip()
    if not db_name:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Nom de base MariaDB indisponible.")
    return [
        "--host",
        str(getattr(manager, "host", "127.0.0.1") or "127.0.0.1"),
        "--port",
        str(int(getattr(manager, "port", 3306) or 3306)),
        "--user",
        str(getattr(manager, "user", "root") or "root"),
        "--default-character-set=utf8mb4",
    ]


def _database_cli_candidates(binary_name: str) -> list[Path]:
    candidates: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        normalized = str(path).lower()
        if normalized in seen:
            return
        seen.add(normalized)
        candidates.append(path)

    aliases = {
        "mysqldump": ["mysqldump", "mariadb-dump"],
        "mysql": ["mysql", "mariadb"],
    }.get(binary_name, [binary_name])
    suffixes: list[str] = []
    for alias in aliases:
        if os.name == "nt" and not alias.lower().endswith(".exe"):
            suffixes.append(f"{alias}.exe")
        suffixes.append(alias)

    for env_key in ("NMP_MARIADB_BIN_DIR", "MARIADB_BIN_DIR", "MYSQL_BIN_DIR"):
        raw_dir = str(os.environ.get(env_key) or "").strip()
        if raw_dir:
            for suffix in suffixes:
                add(Path(raw_dir) / suffix)

    for env_key in ("MARIADB_HOME", "MYSQL_HOME"):
        raw_home = str(os.environ.get(env_key) or "").strip()
        if raw_home:
            for suffix in suffixes:
                add(Path(raw_home) / "bin" / suffix)

    if os.name == "nt":
        roots = [
            Path(os.environ.get("ProgramFiles") or r"C:\Program Files"),
            Path(os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"),
        ]
        for root in roots:
            for pattern in ("MariaDB *", "MySQL *", "MySQL Server *"):
                try:
                    dirs = sorted(root.glob(pattern), reverse=True)
                except Exception:
                    dirs = []
                for directory in dirs:
                    for suffix in suffixes:
                        add(directory / "bin" / suffix)

    return candidates


def _require_database_cli(binary_name: str) -> str:
    resolved = shutil.which(binary_name)
    if not resolved:
        for candidate in _database_cli_candidates(binary_name):
            if candidate.is_file():
                return str(candidate)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Client MariaDB '{binary_name}' introuvable. "
                "Installe le client MariaDB sur le serveur applicatif ou renseigne NMP_MARIADB_BIN_DIR."
            ),
        )
    return resolved


def _create_database_backup_file(manager) -> Path:
    ensure_database = getattr(manager, "_ensure_database", None)
    if not callable(ensure_database):
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Sauvegarde BDD disponible uniquement avec MariaDB.")
    ensure_database()
    try:
        mysqldump = _require_database_cli("mysqldump")
    except HTTPException as exc:
        if exc.status_code != status.HTTP_503_SERVICE_UNAVAILABLE:
            raise
        return _create_database_backup_file_with_pymysql(manager)
    db_name = str(getattr(manager, "db_name", "") or "").strip()
    fd, raw_path = tempfile.mkstemp(prefix="itops-db-", suffix=".sql")
    path = Path(raw_path)
    try:
        with os.fdopen(fd, "wb") as output:
            result = subprocess.run(
                [
                    mysqldump,
                    *_database_cli_base_args(manager),
                    "--single-transaction",
                    "--routines",
                    "--events",
                    "--triggers",
                    db_name,
                ],
                stdout=output,
                stderr=subprocess.PIPE,
                env=_database_cli_env(manager),
                timeout=1800,
                check=False,
                **windows_no_window_kwargs(),
            )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip() or "mysqldump a echoue."
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)
        return path
    except Exception:
        _safe_unlink(path)
        raise


def _sql_dump_value(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, bytes | bytearray):
        return "X'" + bytes(value).hex() + "'"
    if isinstance(value, datetime):
        return _quote_sql_literal(value.strftime("%Y-%m-%d %H:%M:%S"))
    return _quote_sql_literal(str(value))


def _create_database_backup_file_with_pymysql(manager) -> Path:
    connect = getattr(manager, "_connect", None)
    if not callable(connect):
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Connexion MariaDB indisponible pour la sauvegarde.")
    db_name = str(getattr(manager, "db_name", "") or "").strip()
    fd, raw_path = tempfile.mkstemp(prefix="itops-db-", suffix=".sql")
    path = Path(raw_path)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            output.write("-- ITops database backup\n")
            output.write(f"-- Database: {db_name}\n")
            output.write(f"-- Generated UTC: {_backup_timestamp()}\n\n")
            output.write("SET FOREIGN_KEY_CHECKS=0;\n")
            output.write("SET SQL_MODE='NO_AUTO_VALUE_ON_ZERO';\n")
            output.write("SET NAMES utf8mb4;\n\n")
            with connect() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SHOW FULL TABLES WHERE Table_type = 'BASE TABLE'")
                    tables = [str(row[0] or "") for row in cursor.fetchall() if str(row[0] or "")]
                    for table_name in tables:
                        table_sql = _quote_sql_identifier(table_name)
                        cursor.execute(f"SHOW CREATE TABLE {table_sql}")
                        create_row = cursor.fetchone()
                        create_sql = str(create_row[1] if create_row and len(create_row) > 1 else "")
                        if not create_sql:
                            continue
                        output.write(f"DROP TABLE IF EXISTS {table_sql};\n")
                        output.write(f"{create_sql};\n\n")
                        cursor.execute(f"SELECT * FROM {table_sql}")
                        columns = [_quote_sql_identifier(str(column[0] or "")) for column in cursor.description or []]
                        if not columns:
                            continue
                        while True:
                            rows = cursor.fetchmany(250)
                            if not rows:
                                break
                            values = [
                                "(" + ", ".join(_sql_dump_value(value) for value in row) + ")"
                                for row in rows
                            ]
                            output.write(f"INSERT INTO {table_sql} ({', '.join(columns)}) VALUES\n")
                            output.write(",\n".join(values))
                            output.write(";\n")
                        output.write("\n")
            output.write("SET FOREIGN_KEY_CHECKS=1;\n")
        return path
    except Exception:
        _safe_unlink(path)
        raise


_ITOPS_BACKUP_MAGIC = b"ITOPS-BACKUP-V1\n"
_ITOPS_BACKUP_ITERATIONS = 600_000


def _backup_fernet(password: str, salt: bytes):
    normalized = str(password or "")
    if len(normalized) < 12:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Le mot de passe de sauvegarde doit contenir au moins 12 caracteres.")
    key = base64.urlsafe_b64encode(hashlib.pbkdf2_hmac("sha256", normalized.encode("utf-8"), salt, _ITOPS_BACKUP_ITERATIONS, dklen=32))
    from cryptography.fernet import Fernet
    return Fernet(key)


def _create_complete_backup_bytes(manager, *, backup_password: str) -> bytes:
    sql_path = _create_database_backup_file(manager)
    try:
        vault_material = _secrets_store()._vault.export_recovery_material()
        archive_buffer = BytesIO()
        with zipfile.ZipFile(archive_buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("database.sql", sql_path.read_bytes())
            archive.writestr("secrets.vault", vault_material["vault"])
            archive.writestr("master.key", vault_material["master_key"])
            archive.writestr("manifest.json", json.dumps({
                "format": "itops-complete-backup-v1",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "contains": ["database", "encrypted_secrets", "master_key"],
            }, ensure_ascii=False))
        salt = os.urandom(16)
        encrypted = _backup_fernet(backup_password, salt).encrypt(archive_buffer.getvalue())
        return _ITOPS_BACKUP_MAGIC + salt + encrypted
    finally:
        _safe_unlink(sql_path)


def _read_complete_backup(raw_bytes: bytes, *, backup_password: str) -> tuple[bytes, bytes, bytes]:
    if not raw_bytes.startswith(_ITOPS_BACKUP_MAGIC) or len(raw_bytes) <= len(_ITOPS_BACKUP_MAGIC) + 16:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Ce fichier n'est pas une sauvegarde complete ITOPS chiffree.")
    offset = len(_ITOPS_BACKUP_MAGIC)
    try:
        archive_bytes = _backup_fernet(backup_password, raw_bytes[offset:offset + 16]).decrypt(raw_bytes[offset + 16:])
        with zipfile.ZipFile(BytesIO(archive_bytes)) as archive:
            expected = {"database.sql", "secrets.vault", "master.key", "manifest.json"}
            if not expected.issubset(set(archive.namelist())):
                raise ValueError("contenu incomplet")
            return archive.read("database.sql"), archive.read("secrets.vault"), archive.read("master.key")
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Mot de passe incorrect ou sauvegarde chiffree invalide.") from exc


def _restore_database_backup(manager, *, raw_bytes: bytes, filename: str) -> None:
    ensure_database = getattr(manager, "_ensure_database", None)
    if not callable(ensure_database):
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Import BDD disponible uniquement avec MariaDB.")
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Fichier de sauvegarde vide.")
    safe_filename = str(filename or "backup.sql").strip().lower()
    if safe_filename and not safe_filename.endswith((".sql", ".dump", ".txt")):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Format attendu: fichier SQL.")
    ensure_database()
    try:
        mysql = _require_database_cli("mysql")
    except HTTPException as exc:
        if exc.status_code != status.HTTP_503_SERVICE_UNAVAILABLE:
            raise
        _restore_database_backup_with_pymysql(manager, raw_bytes=raw_bytes)
        return
    db_name = str(getattr(manager, "db_name", "") or "").strip()
    fd, raw_path = tempfile.mkstemp(prefix="itops-db-import-", suffix=".sql")
    path = Path(raw_path)
    try:
        with os.fdopen(fd, "wb") as tmp:
            tmp.write(raw_bytes)
        with path.open("rb") as input_file:
            result = subprocess.run(
                [mysql, *_database_cli_base_args(manager), db_name],
                stdin=input_file,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=_database_cli_env(manager),
                timeout=1800,
                check=False,
                **windows_no_window_kwargs(),
            )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip() or "mysql a echoue pendant l'import."
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=detail)
    finally:
        _safe_unlink(path)


def _split_sql_script(script: str) -> list[str]:
    statements: list[str] = []
    current: list[str] = []
    quote = ""
    escape = False
    line_comment = False
    block_comment = False
    index = 0
    while index < len(script):
        char = script[index]
        next_char = script[index + 1] if index + 1 < len(script) else ""
        if line_comment:
            if char in "\r\n":
                line_comment = False
                current.append(char)
            index += 1
            continue
        if block_comment:
            if char == "*" and next_char == "/":
                block_comment = False
                index += 2
            else:
                index += 1
            continue
        if quote:
            current.append(char)
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == quote:
                quote = ""
            index += 1
            continue
        if char == "-" and next_char == "-":
            line_comment = True
            index += 2
            continue
        if char == "/" and next_char == "*":
            block_comment = True
            index += 2
            continue
        if char in {"'", '"', "`"}:
            quote = char
            current.append(char)
            index += 1
            continue
        if char == ";":
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    statement = "".join(current).strip()
    if statement:
        statements.append(statement)
    return statements


def _restore_database_backup_with_pymysql(manager, *, raw_bytes: bytes) -> None:
    connect = getattr(manager, "_connect", None)
    if not callable(connect):
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Connexion MariaDB indisponible pour l'import.")
    try:
        script = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        script = raw_bytes.decode("latin-1")
    statements = _split_sql_script(script)
    if not statements:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Sauvegarde SQL vide ou invalide.")
    try:
        with connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("SET FOREIGN_KEY_CHECKS=0")
                for statement in statements:
                    normalized = statement.strip()
                    if not normalized:
                        continue
                    if normalized.upper().startswith("DELIMITER "):
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="Import SQL avec DELIMITER non supporte sans client mysql.",
                        )
                    cursor.execute(normalized)
                cursor.execute("SET FOREIGN_KEY_CHECKS=1")
            conn.commit()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=f"Import SQL echoue: {exc}") from exc


def _csv_stream_response(*, csv_bytes: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _register_treeview_export_routes(app: FastAPI, get_services, require_session) -> None:
    @app.get("/exports/treeview/authorize")
    def authorize_treeview_export(
        response: Response,
        resource_code: str = Query(min_length=1, max_length=128),
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> dict[str, bool]:
        response.headers["Cache-Control"] = "no-store"
        code = resource_code.strip().lower()
        if not re.fullmatch(r"[a-z0-9_-]{1,128}", code):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Module d'export invalide.")
        if code == "devices":
            module_codes = ("network_equipment", "monitoring")
        elif code in {"utilisateurs", "services"}:
            module_codes = ("directory_agents" if code == "utilisateurs" else "directory_services",)
        else:
            getter = getattr(api.logs, "get_custom_service", None)
            if not callable(getter) or getter(code=code) is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module introuvable.")
            module_codes = (custom_service_module_code(code),)
        subject = str(getattr(session, "subject", "") or "").strip()
        checker = getattr(api.logs, "subject_has_module_permission", None)
        if subject.lower() != "sa" and not (callable(checker) and any(
            checker(subject=subject, module_code=module_code, permission="export")
            for module_code in module_codes
        )):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Droit d'export requis pour ce module.")
        return {"authorized": True}


def _sanitize_download_stem(value: object, fallback: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return str(fallback or "download")
    normalized = unicodedata.normalize("NFD", raw)
    without_marks = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", without_marks)
    safe = re.sub(r"_+", "_", safe).strip("_")
    return safe or str(fallback or "download")


def _resolve_device_web_url(*, device_ip: str, subtype: str, web_url: str) -> str:
    ip = str(device_ip or "").strip()
    normalized_subtype = str(subtype or "").strip().lower()
    raw = str(web_url or "").strip()
    if not raw:
        if not ip:
            return ""
        return f"http://{ip}:5000" if normalized_subtype == "dsm" else f"http://{ip}"
    numeric = re.fullmatch(r":?(\d{1,5})", raw)
    if numeric:
        port = int(numeric.group(1))
        return f"http://{ip}:{port}" if ip and 1 <= port <= 65535 else ""
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        return raw
    if re.match(r"^[^/\s:]+:\d{1,5}(?:[/?#]|$)", raw):
        return f"http://{raw}"
    if raw.startswith("/") and ip:
        return f"http://{ip}{raw}"
    return raw


def _build_rdp_shortcut_content(*, device_name: str, device_ip: str) -> bytes:
    label = str(device_name or device_ip or "Remote Desktop").strip()
    ip = str(device_ip or "").strip()
    content = "\r\n".join(
        [
            "screen mode id:i:2",
            "use multimon:i:0",
            "desktopwidth:i:1920",
            "desktopheight:i:1080",
            "session bpp:i:32",
            "compression:i:1",
            "keyboardhook:i:2",
            "audiocapturemode:i:0",
            "videoplaybackmode:i:1",
            "connection type:i:7",
            "networkautodetect:i:1",
            "bandwidthautodetect:i:1",
            "displayconnectionbar:i:1",
            "disable wallpaper:i:0",
            "allow font smoothing:i:1",
            "allow desktop composition:i:1",
            "prompt for credentials:i:1",
            f"full address:s:{ip}",
            f"alternate full address:s:{ip}",
            f"remoteapplicationname:s:{label}",
        ]
    )
    return content.encode("utf-8")


def _build_rdp_shortcut_filename(*, device_name: str, device_ip: str) -> str:
    name_part = _sanitize_download_stem(device_name, "remote")
    ip_part = _sanitize_download_stem(device_ip, "host")
    return f"{name_part}_{ip_part}.rdp"


_SWITCH_PROXY_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}
_SWITCH_PROXY_TOKEN_COOKIE = "itops_switch_proxy_token"
_SWITCH_PROXY_PREFIX_COOKIE = "itops_switch_proxy_prefix"
_SWITCH_PROXY_IMAGE_DOWNLOAD_STARTED_COOKIE = "itops_switch_proxy_image_download_started"
_SWITCH_PROXY_PREFIX_ROOTS = (
    "/web/",
    "/Web/",
    "/htdocs/",
    "/device/",
    "/html/",
    "/cgi/",
    "/cgi-bin/",
    "/xsl/",
    "/wcn/",
    "/wnm/",
    "/[lang]/",
    "/en/",
    "/cn/",
    "/images/",
    "/nextgen/",
    "/customdir/",
    "/skin/",
)
_SWITCH_PROXY_MAX_CONCURRENT_PER_DEVICE = max(1, int(os.getenv("NMP_SWITCH_PROXY_MAX_CONCURRENT_PER_DEVICE", "4")))
_SWITCH_PROXY_DEVICE_SEMAPHORES: dict[str, asyncio.Semaphore] = {}
_SWITCH_PROXY_DEVICE_SEMAPHORES_LOCK = threading.Lock()
_SWITCH_PROXY_CLIENT_LIMITS = httpx.Limits(max_connections=256, max_keepalive_connections=64)
_SWITCH_PROXY_HTTP_CLIENT: httpx.AsyncClient | None = None
_SWITCH_PROXY_HTTP_CLIENT_LOCK = threading.Lock()
_SWITCH_PROXY_RECENT_DOWNLOAD_TTL_SECONDS = 180.0
_SWITCH_PROXY_IMAGE_COMPLETE_DELAY_SECONDS = max(
    1.0,
    float(os.getenv("NMP_SWITCH_PROXY_IMAGE_COMPLETE_DELAY_SECONDS", "60")),
)
SYSTEM_CUSTOM_SERVICE_INTERNAL_FIELD_KEYS = {
    "technical_accounts": frozenset({"ad_object_guid"}),
}


_DIRECTORY_ACCOUNT_METADATA = frozenset({"display_name", "upn", "status_ad", "ou_ad_dn", "last_changed"})


def _local_account_fields(fields, submitted):
    directory_keys = _DIRECTORY_ACCOUNT_METADATA | {"ad_object_guid"}
    if directory_keys.intersection(submitted):
        raise HTTPException(422, "Les champs Active Directory sont réservés à la synchronisation.")
    return [field for field in fields if field["field_key"] not in directory_keys]


def _is_system_custom_service_internal_field(service_code: str, field_key: str) -> bool:
    return str(field_key or "").strip() in SYSTEM_CUSTOM_SERVICE_INTERNAL_FIELD_KEYS.get(
        str(service_code or "").strip().lower(),
        frozenset(),
    )
_SWITCH_PROXY_RECENT_DOWNLOADS: dict[str, float] = {}
_SWITCH_PROXY_RECENT_DOWNLOADS_LOCK = threading.Lock()


def _set_switch_proxy_http_client(client: httpx.AsyncClient | None) -> None:
    global _SWITCH_PROXY_HTTP_CLIENT
    with _SWITCH_PROXY_HTTP_CLIENT_LOCK:
        _SWITCH_PROXY_HTTP_CLIENT = client


def _get_switch_proxy_http_client() -> httpx.AsyncClient | None:
    with _SWITCH_PROXY_HTTP_CLIENT_LOCK:
        return _SWITCH_PROXY_HTTP_CLIENT


def _get_switch_proxy_device_semaphore(device_key: str) -> asyncio.Semaphore:
    key = str(device_key or "").strip().lower()
    if not key:
        key = "__default__"
    with _SWITCH_PROXY_DEVICE_SEMAPHORES_LOCK:
        existing = _SWITCH_PROXY_DEVICE_SEMAPHORES.get(key)
        if existing is not None:
            return existing
        created = asyncio.Semaphore(_SWITCH_PROXY_MAX_CONCURRENT_PER_DEVICE)
        _SWITCH_PROXY_DEVICE_SEMAPHORES[key] = created
        return created


def _mark_switch_proxy_download_completed(device_key: str) -> None:
    key = str(device_key or "").strip().lower()
    if not key:
        return
    now = time.monotonic()
    with _SWITCH_PROXY_RECENT_DOWNLOADS_LOCK:
        expired = [
            item_key
            for item_key, timestamp in _SWITCH_PROXY_RECENT_DOWNLOADS.items()
            if now - float(timestamp or 0.0) > _SWITCH_PROXY_RECENT_DOWNLOAD_TTL_SECONDS
        ]
        for item_key in expired:
            _SWITCH_PROXY_RECENT_DOWNLOADS.pop(item_key, None)
        _SWITCH_PROXY_RECENT_DOWNLOADS[key] = now


def _has_recent_switch_proxy_download(device_key: str) -> bool:
    key = str(device_key or "").strip().lower()
    if not key:
        return False
    now = time.monotonic()
    with _SWITCH_PROXY_RECENT_DOWNLOADS_LOCK:
        timestamp = _SWITCH_PROXY_RECENT_DOWNLOADS.get(key)
        if timestamp is None:
            return False
        if now - float(timestamp or 0.0) > _SWITCH_PROXY_RECENT_DOWNLOAD_TTL_SECONDS:
            _SWITCH_PROXY_RECENT_DOWNLOADS.pop(key, None)
            return False
        return True


def _resolve_switch_proxy_session(
    *,
    api: ApiServices,
    authorization: str | None,
    token: str | None,
    cookie_token: str | None = None,
):
    bearer = str(authorization or "").strip()
    resolved_token = ""
    if bearer:
        if not bearer.lower().startswith("bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton Bearer manquant.")
        resolved_token = bearer[7:].strip()
        if not resolved_token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton d'acces manquant.")
        token_candidates = [resolved_token]
    else:
        token_candidates = []
        for candidate in (str(cookie_token or "").strip(), str(token or "").strip()):
            if candidate and candidate not in token_candidates:
                token_candidates.append(candidate)
    if not token_candidates:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Jeton d'acces manquant.")
    session = None
    for candidate in token_candidates:
        session = api.auth.get_session(candidate)
        if session is not None:
            break
    if session is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalide ou expiree.")
    checker = getattr(api.logs, "subject_has_module", None)
    if callable(checker):
        allowed = any(
            bool(checker(subject=str(session.subject), module_code=module_code))
            for module_code in ("network_equipment", "monitoring")
        )
    else:
        allowed = str(session.subject).strip().lower() == "sa"
    if not allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acces refuse a la ressource inventaire.")
    return session


def _switch_proxy_session_cookie_value(session) -> str:
    return str(getattr(session, "token", "") or "").strip()


def _resolve_switch_base_url(device: dict) -> urllib.parse.SplitResult:
    ip = str(device.get("ip") or "").strip()
    subtype = str(device.get("device_subtype") or device.get("type") or "").strip().lower()
    configured_web_url = str(device.get("web_url") or "").strip()
    raw = _resolve_device_web_url(device_ip=ip, subtype=subtype, web_url=configured_web_url) if configured_web_url else ""
    if not raw:
        if not ip:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="IP de l'equipement manquante.")
        if subtype == "dsm":
            raw = f"http://{ip}:5000"
        else:
            raw = f"http://{ip}"
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = f"http://{raw}"
    parsed = urllib.parse.urlsplit(raw)
    scheme = str(parsed.scheme or "").strip().lower()
    if scheme not in {"http", "https"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="URL web invalide (http/https uniquement).")
    host = str(parsed.hostname or "").strip().lower()
    if not host:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="URL web invalide (hote manquant).")
    if host in {"localhost", "127.0.0.1", "::1"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="URL web invalide pour un acces distant.")
    path = str(parsed.path or "/")
    if not path.startswith("/"):
        path = f"/{path}"
    return urllib.parse.SplitResult(
        scheme=scheme,
        netloc=str(parsed.netloc or "").strip(),
        path=path or "/",
        query=str(parsed.query or ""),
        fragment="",
    )


def _build_switch_base_fallback_chain(base: urllib.parse.SplitResult) -> list[urllib.parse.SplitResult]:
    primary = urllib.parse.SplitResult(
        scheme=str(base.scheme or "").strip().lower(),
        netloc=str(base.netloc or "").strip(),
        path=str(base.path or "/"),
        query=str(base.query or ""),
        fragment="",
    )
    chain = [primary]
    if primary.scheme != "https":
        return chain
    host = str(primary.hostname or "").strip()
    if not host:
        return chain
    username = primary.username
    password = primary.password
    userinfo = ""
    if username is not None:
        userinfo = urllib.parse.quote(str(username), safe="")
        if password is not None:
            userinfo = f"{userinfo}:{urllib.parse.quote(str(password), safe='')}"
        userinfo = f"{userinfo}@"
    fallback_port = primary.port if primary.port not in {None, 443} else None
    fallback_netloc = f"{userinfo}{host}"
    if fallback_port is not None:
        fallback_netloc = f"{fallback_netloc}:{int(fallback_port)}"
    fallback = urllib.parse.SplitResult(
        scheme="http",
        netloc=fallback_netloc,
        path=primary.path or "/",
        query=primary.query,
        fragment="",
    )
    if fallback.netloc != primary.netloc or fallback.scheme != primary.scheme:
        chain.append(fallback)
    return chain


def _normalize_switch_proxy_device_locator(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    normalized = unicodedata.normalize("NFD", raw)
    without_marks = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    underscored = re.sub(r"\s+", "_", without_marks)
    sanitized = re.sub(r"[^A-Za-z0-9_-]+", "_", underscored)
    compacted = re.sub(r"_+", "_", sanitized).strip("_")
    return compacted


def _build_switch_proxy_device_locator(device: dict) -> str:
    preferred = _normalize_switch_proxy_device_locator(device.get("name"))
    if preferred:
        return preferred
    return _normalize_switch_proxy_device_locator(device.get("id"))


def _resolve_switch_proxy_device_row(*, devices: list[dict], device_locator: str) -> dict | None:
    locator = str(device_locator or "").strip()
    if not locator:
        return None

    for row in devices:
        if str(row.get("id") or "").strip() == locator:
            return row

    normalized_locator = _normalize_switch_proxy_device_locator(locator)
    if not normalized_locator:
        return None
    normalized_locator_lower = normalized_locator.lower()
    matches = [
        row
        for row in devices
        if _build_switch_proxy_device_locator(row).lower() == normalized_locator_lower
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _build_switch_target_url(*, base: urllib.parse.SplitResult, proxy_path: str, query_string: str) -> str:
    requested = str(proxy_path or "").lstrip("/")
    root_path = str(base.path or "/")
    if requested:
        join_base = root_path if root_path.endswith("/") else f"{root_path}/"
        target_path = urllib.parse.urljoin(join_base, requested)
    else:
        target_path = root_path
    return urllib.parse.urlunsplit((base.scheme, base.netloc, target_path, str(query_string or ""), ""))


def _build_switch_proxy_fallback_paths(proxy_path: str) -> list[str]:
    normalized = str(proxy_path or "").strip().lstrip("/")
    if not normalized:
        return []
    parts = [segment for segment in normalized.split("/") if str(segment or "").strip()]
    if not parts:
        return []

    fallback_files = {"dictionarylist.xml", "labeldb.xml"}
    candidates: list[str] = []

    def _append_unique(path_value: str) -> None:
        value = str(path_value or "").strip().lstrip("/")
        if value and value not in candidates:
            candidates.append(value)

    if len(parts) >= 2 and str(parts[0]).lower() == "device" and str(parts[1]).lower() in fallback_files:
        filename = str(parts[1]).lower()
        _append_unique(f"hpe/device/{filename}")

    if (
        len(parts) >= 3
        and str(parts[0]).lower().startswith("csced")
        and str(parts[1]).lower() == "device"
        and str(parts[2]).lower() in fallback_files
    ):
        session_prefix = str(parts[0])
        filename = str(parts[2]).lower()
        _append_unique(f"{session_prefix}/hpe/device/{filename}")
        _append_unique(f"hpe/device/{filename}")

    if len(parts) >= 2 and str(parts[0]).lower().startswith("csced") and str(parts[1]).lower() != "hpe":
        session_prefix = str(parts[0])
        tail = [str(segment) for segment in parts[1:]]
        _append_unique("/".join([session_prefix, "hpe", *tail]))
        _append_unique("/".join(["hpe", *tail]))

    return candidates


def _strip_proxy_token_from_query(query_string: str, *, auth_token: str = "") -> str:
    raw = str(query_string or "")
    if not raw:
        return ""
    normalized_auth_token = str(auth_token or "").strip()
    kept: list[str] = []
    for chunk in raw.split("&"):
        part = str(chunk or "")
        if not part:
            continue
        raw_key = part.split("=", 1)[0]
        try:
            key = urllib.parse.unquote_plus(raw_key)
        except Exception:
            key = raw_key
        if str(key or "").strip().lower() == "token":
            raw_value = part.split("=", 1)[1] if "=" in part else ""
            try:
                value = urllib.parse.unquote_plus(raw_value)
            except Exception:
                value = raw_value
            if not normalized_auth_token or str(value or "").strip() == normalized_auth_token:
                continue
        kept.append(part)
    return "&".join(kept)


def _build_switch_proxy_download_retry_queries(query_string: str) -> list[str]:
    raw = str(query_string or "")
    if not raw:
        return []
    chunks = raw.split("&")
    candidates: list[str] = []

    def _append_candidate(updated_chunks: list[str]) -> None:
        candidate = "&".join(updated_chunks)
        if candidate != raw and candidate not in candidates:
            candidates.append(candidate)

    ssd_index: int | None = None
    ssd_key = ""
    ssd_alternates: list[str] = []
    action_index: int | None = None
    action_key = ""
    action_value = ""
    filename_index: int | None = None
    filename_key = ""
    filename_value = ""
    for index, chunk in enumerate(chunks):
        key = str(chunk or "").split("=", 1)[0]
        try:
            decoded_key = urllib.parse.unquote_plus(key)
        except Exception:
            decoded_key = key
        normalized_key = str(decoded_key or "").strip().lower()
        if normalized_key == "ssd":
            ssd_index = index
            ssd_key = key
            value = str(chunk or "").split("=", 1)[1] if "=" in str(chunk or "") else ""
            ssd_alternates = ["2", "4"] if value == "4" else ["4", "2"] if value == "2" else ["2", "4"]
            continue
        if normalized_key == "action":
            action_index = index
            action_key = key
            action_value = str(chunk or "").split("=", 1)[1] if "=" in str(chunk or "") else ""
            continue
        if normalized_key == "filename":
            filename_index = index
            filename_key = key
            raw_value = str(chunk or "").split("=", 1)[1] if "=" in str(chunk or "") else ""
            try:
                filename_value = urllib.parse.unquote_plus(raw_value)
            except Exception:
                filename_value = raw_value

    if ssd_index is not None:
        for alternate in ssd_alternates:
            updated = list(chunks)
            updated[ssd_index] = f"{ssd_key}={alternate}"
            _append_candidate(updated)

    image_alternates = {
        "system/images/inactive-image": "system/images/active-image",
        "system/images/active-image": "system/images/inactive-image",
    }
    alternate_filename = image_alternates.get(str(filename_value or "").strip().lower())
    if filename_index is not None and alternate_filename:
        action_alternates: list[str] = []
        if action_index is not None:
            action_alternates = ["1", "8"] if action_value == "8" else ["8", "1"] if action_value == "1" else ["1", "8"]
        encoded_filename = urllib.parse.quote_plus(alternate_filename, safe="/")
        updated = list(chunks)
        updated[filename_index] = f"{filename_key}={encoded_filename}"
        _append_candidate(updated)
        if ssd_index is not None:
            for alternate in ssd_alternates:
                updated = list(chunks)
                updated[filename_index] = f"{filename_key}={encoded_filename}"
                updated[ssd_index] = f"{ssd_key}={alternate}"
                _append_candidate(updated)
        if action_index is not None:
            for action_alternate in action_alternates:
                updated = list(chunks)
                updated[action_index] = f"{action_key}={action_alternate}"
                _append_candidate(updated)
                if ssd_index is not None:
                    for ssd_alternate in ssd_alternates:
                        updated = list(chunks)
                        updated[action_index] = f"{action_key}={action_alternate}"
                        updated[ssd_index] = f"{ssd_key}={ssd_alternate}"
                        _append_candidate(updated)
                updated = list(chunks)
                updated[action_index] = f"{action_key}={action_alternate}"
                updated[filename_index] = f"{filename_key}={encoded_filename}"
                _append_candidate(updated)
                if ssd_index is not None:
                    for ssd_alternate in ssd_alternates:
                        updated = list(chunks)
                        updated[action_index] = f"{action_key}={action_alternate}"
                        updated[filename_index] = f"{filename_key}={encoded_filename}"
                        updated[ssd_index] = f"{ssd_key}={ssd_alternate}"
                        _append_candidate(updated)
    return candidates


def _is_switch_proxy_login_redirect(upstream: httpx.Response | None) -> bool:
    if upstream is None:
        return False
    if int(upstream.status_code) not in {
        status.HTTP_301_MOVED_PERMANENTLY,
        status.HTTP_302_FOUND,
        status.HTTP_303_SEE_OTHER,
        status.HTTP_307_TEMPORARY_REDIRECT,
        status.HTTP_308_PERMANENT_REDIRECT,
    }:
        return False
    location = str(upstream.headers.get("location") or "").strip().lower()
    return "login" in location


def _prefix_switch_root_paths(*, text: str, proxy_prefix: str) -> str:
    rewritten = str(text or "")
    for root in _SWITCH_PROXY_PREFIX_ROOTS:
        escaped = re.escape(root)
        rewritten = re.sub(rf'(?<![\w\]\)\+])(["\'`]){escaped}', rf"\1{proxy_prefix}{root}", rewritten)
        rewritten = re.sub(
            rf"(?P<prefix>\b(?:href|src|action)\s*=\s*){escaped}",
            rf"\g<prefix>{proxy_prefix}{root}",
            rewritten,
            flags=re.IGNORECASE,
        )
        rewritten = re.sub(
            rf"(?P<prefix>(?:^|[\s(:,])['\"`]?){escaped}",
            rf"\g<prefix>{proxy_prefix}{root}",
            rewritten,
            flags=re.IGNORECASE,
        )
        rewritten = re.sub(rf"(?P<prefix>\burl::){escaped}", rf"\g<prefix>{proxy_prefix}{root}", rewritten, flags=re.IGNORECASE)
    return rewritten


def _is_switch_proxy_html_response(*, content_type: str, proxy_path: str) -> bool:
    normalized_type = str(content_type or "").strip().lower()
    normalized_path = str(proxy_path or "").strip().lower()
    if normalized_path.endswith(".js") or normalized_path.endswith(".css"):
        return False
    if "text/html" in normalized_type:
        return True
    return normalized_path.endswith(".htm") or normalized_path.endswith(".html")


def _is_switch_proxy_attachment_response(headers) -> bool:
    disposition = ""
    try:
        disposition = str(headers.get("content-disposition") or "")
    except Exception:
        disposition = ""
    lowered = disposition.strip().lower()
    return lowered.startswith("attachment") or "filename=" in lowered


def _normalize_switch_proxy_response_content_type(*, content_type: str, proxy_path: str) -> str:
    current = str(content_type or "").strip()
    normalized_path = str(proxy_path or "").strip().lower()
    lowered_type = current.lower()
    if normalized_path.endswith(".js") and "javascript" not in lowered_type and "ecmascript" not in lowered_type:
        return "application/javascript"
    if normalized_path.endswith(".css") and "text/css" not in lowered_type:
        return "text/css"
    if (normalized_path.endswith(".htm") or normalized_path.endswith(".html")) and "text/html" not in lowered_type:
        return "text/html"
    if (normalized_path.endswith(".xml") or normalized_path.endswith("/web/login") or normalized_path.endswith("web/login")) and "xml" not in lowered_type:
        return "text/xml"
    return current


def _rewrite_switch_proxy_location(
    *,
    location: str,
    base: urllib.parse.SplitResult,
    proxy_prefix: str,
) -> str:
    raw = str(location or "").strip()
    if not raw:
        return raw
    parsed = urllib.parse.urlsplit(raw)
    if not parsed.scheme and not parsed.netloc:
        normalized = parsed.path.lstrip("/")
        prefixed = f"{proxy_prefix}/{normalized}" if normalized else proxy_prefix
        return urllib.parse.urlunsplit(("", "", prefixed, parsed.query, parsed.fragment))
    if str(parsed.scheme or "").strip().lower() not in {"http", "https"}:
        return raw
    parsed_host = str(parsed.hostname or "").strip().lower()
    base_host = str(base.hostname or "").strip().lower()
    if parsed_host != base_host:
        return raw
    normalized = str(parsed.path or "/").lstrip("/")
    prefixed = f"{proxy_prefix}/{normalized}" if normalized else proxy_prefix
    return urllib.parse.urlunsplit(("", "", prefixed, parsed.query, parsed.fragment))


_SWITCH_PROXY_REFRESH_URL_RE = re.compile(
    r"^(?P<delay>\s*\d+(?:\.\d+)?\s*(?:[;,]\s*)?)(?:(?P<prefix>url\s*=\s*)?(?P<url>.+))?$",
    re.IGNORECASE,
)


def _rewrite_switch_proxy_refresh(
    *,
    value: str,
    base: urllib.parse.SplitResult,
    proxy_prefix: str,
) -> str:
    raw = str(value or "").strip()
    if not raw:
        return raw
    match = _SWITCH_PROXY_REFRESH_URL_RE.match(raw)
    if not match:
        return raw
    delay = str(match.group("delay") or "").strip()
    delay = re.sub(r"[;,]\s*$", "", delay).strip()
    url_part = match.group("url")
    if not url_part:
        return delay or raw
    unwrapped = str(url_part).strip()
    quote = ""
    if len(unwrapped) >= 2 and unwrapped[0] == unwrapped[-1] and unwrapped[0] in {"'", '"'}:
        quote = unwrapped[0]
        unwrapped = unwrapped[1:-1]
    rewritten = _rewrite_switch_proxy_location(location=unwrapped, base=base, proxy_prefix=proxy_prefix)
    if quote:
        rewritten = f"{quote}{rewritten}{quote}"
    return f"{delay}; url={rewritten}"


def _rewrite_switch_proxy_set_cookie(*, value: str, proxy_prefix: str) -> str:
    parts = [item.strip() for item in str(value or "").split(";") if str(item or "").strip()]
    if not parts:
        return str(value or "")
    cookie_path = str(proxy_prefix or "/").rstrip("/") or "/"
    cookie_name = parts[0].split("=", 1)[0].strip().lower()
    if cookie_name == "token":
        return f"token=; Max-Age=0; Path={cookie_path}"
    rewritten: list[str] = []
    has_path = False
    for idx, item in enumerate(parts):
        lowered = item.lower()
        if idx > 0 and lowered.startswith("domain="):
            continue
        if idx > 0 and lowered.startswith("path="):
            has_path = True
            rewritten.append(f"Path={cookie_path}")
            continue
        rewritten.append(item)
    if not has_path:
        rewritten.append(f"Path={cookie_path}")
    return "; ".join(rewritten)


_SWITCH_PROXY_ABSOLUTE_ATTR_RE = re.compile(r'(?P<attr>\b(?:href|src|action)\s*=\s*[\'"])\s*/', re.IGNORECASE)
_SWITCH_PROXY_CSS_URL_RE = re.compile(r"url\(\s*/", re.IGNORECASE)
_SWITCH_PROXY_ABSOLUTE_URL_ATTR_RE = re.compile(
    r'(?P<attr>\b(?:href|src|action)\s*=\s*[\'"])(?P<url>https?://[^\'"]+)(?P<end>[\'"])',
    re.IGNORECASE,
)
_SWITCH_PROXY_ABSOLUTE_TEXT_URL_RE = re.compile(r"https?://[^\s\"'<>\\)]+", re.IGNORECASE)
_SWITCH_PROXY_HTTPS_NAVIGATION_RE = re.compile(
    r"(?:\blocation(?:\.href)?\s*=\s*|\blocation\.replace\(\s*|\burl\s*=\s*)"
    r"[\"']?(?P<url>https://[^\s\"'<>\\)]+)",
    re.IGNORECASE,
)
_SWITCH_PROXY_HTML_MARKUP_HINT_RE = re.compile(
    r"<\s*(?:!doctype|html|head|body|title|meta|link|script|form|iframe|div|span|table|input|button)\b",
    re.IGNORECASE,
)


def _looks_like_switch_proxy_html_markup(text: str) -> bool:
    raw = str(text or "")
    # Some firmwares emit UTF-8 BOM while responses are decoded as latin-1 in
    # the proxy pipeline; tolerate both canonical and mojibake BOM forms.
    if raw.startswith("\ufeff"):
        raw = raw[1:]
    elif raw.startswith("ï»¿"):
        raw = raw[3:]
    stripped = raw.lstrip()
    if not stripped or not stripped.startswith("<"):
        return False
    if stripped.lower().startswith("<?xml"):
        return False
    sample = stripped[:2048]
    return bool(_SWITCH_PROXY_HTML_MARKUP_HINT_RE.search(sample))


def _resolve_switch_proxy_https_upgrade_base(
    *,
    upstream: httpx.Response,
    base: urllib.parse.SplitResult,
) -> urllib.parse.SplitResult | None:
    if str(base.scheme or "").strip().lower() != "http":
        return None
    base_host = str(base.hostname or "").strip().lower()
    if not base_host:
        return None

    candidates = [str(upstream.headers.get("location") or "").strip()]
    refresh = str(upstream.headers.get("refresh") or "").strip()
    refresh_match = _SWITCH_PROXY_REFRESH_URL_RE.match(refresh)
    if refresh_match:
        candidates.append(str(refresh_match.group("url") or "").strip())

    content_type = str(upstream.headers.get("content-type") or "").strip().lower()
    if upstream.content and ("html" in content_type or "javascript" in content_type):
        text = upstream.content.decode("latin-1", errors="ignore")
        candidates.extend(match.group("url") for match in _SWITCH_PROXY_HTTPS_NAVIGATION_RE.finditer(text))

    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = urllib.parse.urlsplit(urllib.parse.urljoin(urllib.parse.urlunsplit(base), candidate))
        except ValueError:
            continue
        if str(parsed.scheme or "").lower() != "https":
            continue
        if str(parsed.hostname or "").strip().lower() != base_host:
            continue
        return urllib.parse.SplitResult(
            scheme="https",
            netloc=str(parsed.netloc or "").strip(),
            path=base.path or "/",
            query=base.query,
            fragment="",
        )
    return None


def _inject_switch_proxy_runtime_js(
    *,
    html_text: str,
    proxy_prefix: str,
    base: urllib.parse.SplitResult,
) -> str:
    marker = "data-itops-switch-proxy-runtime"
    if marker in html_text:
        return html_text
    base_host = str(base.hostname or "").strip().lower()
    base_port = base.port or (443 if str(base.scheme).lower() == "https" else 80)
    script = f"""
<script {marker}="1">
(function() {{
  var PROXY_PREFIX = {json.dumps(proxy_prefix)};
  var BASE_HOST = {json.dumps(base_host)};
  var BASE_PORT = {int(base_port)};
  function withPrefix(pathname, search, hash) {{
    var p = String(pathname || "");
    if (!p.startsWith("/")) p = "/" + p;
    if (p === PROXY_PREFIX || p.startsWith(PROXY_PREFIX + "/")) return p + String(search || "") + String(hash || "");
    return PROXY_PREFIX + p + String(search || "") + String(hash || "");
  }}
  function rewriteUrl(raw) {{
    if (raw == null) return raw;
    var value = String(raw);
    if (!value) return value;
    if (value.startsWith("#") || value.startsWith("javascript:") || value.startsWith("data:") || value.startsWith("mailto:")) return value;
    try {{
      var currentHref = window.location.href;
      var currentOrigin = window.location.origin;
      var parsed = new URL(value, currentHref);
      var proto = String(parsed.protocol || "").toLowerCase();
      var isHttp = proto === "http:" || proto === "https:";
      if (isHttp && String(parsed.hostname || "").toLowerCase() === BASE_HOST) {{
        return withPrefix(parsed.pathname, parsed.search, parsed.hash);
      }}
      if (parsed.origin === currentOrigin) {{
        var parsedPath = String(parsed.pathname || "");
        if (parsedPath === PROXY_PREFIX || parsedPath.startsWith(PROXY_PREFIX + "/")) {{
          return parsedPath + String(parsed.search || "") + String(parsed.hash || "");
        }}
        if (parsedPath.startsWith("/")) {{
          return withPrefix(parsedPath, parsed.search, parsed.hash);
        }}
      }}
      return value;
    }} catch (_err) {{
      if (value.startsWith("/")) return withPrefix(value, "", "");
      return value;
    }}
  }}
  function rewriteElementUrlAttribute(el, name) {{
    try {{
      if (!el || !name || typeof el.getAttribute !== "function" || typeof el.setAttribute !== "function") return;
      var raw = el.getAttribute(name);
      if (!raw) return;
      var rewritten = rewriteUrl(raw);
      if (rewritten && rewritten !== raw) {{
        el.setAttribute(name, rewritten);
      }}
    }} catch (_err) {{}}
  }}
  function rewriteElementUrlAttributes(el) {{
    rewriteElementUrlAttribute(el, "src");
    rewriteElementUrlAttribute(el, "href");
    rewriteElementUrlAttribute(el, "action");
  }}
  function patchUrlProperty(proto, prop) {{
    try {{
      var owner = proto;
      var descriptor = null;
      while (owner && !descriptor) {{
        descriptor = Object.getOwnPropertyDescriptor(owner, prop);
        owner = Object.getPrototypeOf(owner);
      }}
      if (!descriptor || typeof descriptor.set !== "function" || typeof descriptor.get !== "function") return;
      Object.defineProperty(proto, prop, {{
        configurable: true,
        enumerable: descriptor.enumerable,
        get: function() {{
          return descriptor.get.call(this);
        }},
        set: function(value) {{
          return descriptor.set.call(this, rewriteUrl(value));
        }}
      }});
    }} catch (_err) {{}}
  }}
  var nativeSetAttribute = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function(name, value) {{
    try {{
      var n = String(name || "").toLowerCase();
      if (n === "src" || n === "href" || n === "action") {{
        value = rewriteUrl(value);
      }}
    }} catch (_err) {{}}
    return nativeSetAttribute.call(this, name, value);
  }};
  if (window.HTMLImageElement) patchUrlProperty(window.HTMLImageElement.prototype, "src");
  if (window.HTMLScriptElement) patchUrlProperty(window.HTMLScriptElement.prototype, "src");
  if (window.HTMLIFrameElement) patchUrlProperty(window.HTMLIFrameElement.prototype, "src");
  if (window.HTMLLinkElement) patchUrlProperty(window.HTMLLinkElement.prototype, "href");
  if (window.HTMLAnchorElement) patchUrlProperty(window.HTMLAnchorElement.prototype, "href");
  if (window.HTMLFormElement) patchUrlProperty(window.HTMLFormElement.prototype, "action");
  try {{
    var scanUrlElements = function(root) {{
      try {{
        if (root && root.nodeType === 1) rewriteElementUrlAttributes(root);
        var nodes = root && typeof root.querySelectorAll === "function"
          ? root.querySelectorAll("[src], [href], [action]")
          : [];
        for (var i = 0; i < nodes.length; i++) rewriteElementUrlAttributes(nodes[i]);
      }} catch (_err) {{}}
    }};
    if (document.readyState === "loading") {{
      document.addEventListener("DOMContentLoaded", function() {{ scanUrlElements(document); }}, {{ once: true }});
    }} else {{
      scanUrlElements(document);
    }}
    if (window.MutationObserver) {{
      new MutationObserver(function(mutations) {{
        for (var i = 0; i < mutations.length; i++) {{
          var mutation = mutations[i];
          if (mutation.type === "attributes") {{
            rewriteElementUrlAttributes(mutation.target);
          }}
          for (var j = 0; j < mutation.addedNodes.length; j++) {{
            scanUrlElements(mutation.addedNodes[j]);
          }}
        }}
      }}).observe(document.documentElement || document, {{
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["src", "href", "action"]
      }});
    }}
  }} catch (_err) {{}}
  document.addEventListener("submit", function(event) {{
    try {{
      var form = event && event.target;
      if (form && typeof form.action === "string" && form.action) {{
        form.action = rewriteUrl(form.action);
      }}
    }} catch (_err) {{}}
  }}, true);
  if (window.HTMLFormElement && window.HTMLFormElement.prototype && typeof window.HTMLFormElement.prototype.submit === "function") {{
    var _nativeFormSubmit = window.HTMLFormElement.prototype.submit;
    window.HTMLFormElement.prototype.submit = function() {{
      try {{
        if (this && typeof this.action === "string" && this.action) {{
          this.action = rewriteUrl(this.action);
        }}
      }} catch (_err) {{}}
      return _nativeFormSubmit.apply(this, arguments);
    }};
  }}
  var open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function(method, url) {{
    try {{
      arguments[1] = rewriteUrl(url);
    }} catch (_err) {{}}
    return open.apply(this, arguments);
  }};
  if (window.fetch) {{
    var originalFetch = window.fetch.bind(window);
    window.fetch = function(input, init) {{
      try {{
        if (typeof input === "string") {{
          input = rewriteUrl(input);
        }} else if (input && typeof input.url === "string") {{
          // Keep Request instances untouched to avoid body/stream side effects on
          // legacy switch firmware POST flows (password validation).
          if (!(window.Request && input instanceof Request)) {{
            input = rewriteUrl(input.url);
          }}
        }}
      }} catch (_err) {{}}
      return originalFetch(input, init);
    }};
  }}
  var originalOpenWindow = window.open;
  window.open = function(url) {{
    try {{
      arguments[0] = rewriteUrl(url);
    }} catch (_err) {{}}
    return originalOpenWindow.apply(window, arguments);
  }};
}})();
</script>
"""
    lowered = html_text.lower()
    head_idx = lowered.find("</head>")
    if head_idx >= 0:
        return html_text[:head_idx] + script + html_text[head_idx:]
    body_idx = lowered.find("</body>")
    if body_idx >= 0:
        return html_text[:body_idx] + script + html_text[body_idx:]
    return html_text + script


def _rewrite_switch_proxy_absolute_text_urls(
    *,
    text: str,
    base: urllib.parse.SplitResult,
    proxy_prefix: str,
) -> str:
    base_host = str(base.hostname or "").strip().lower()
    if not base_host:
        return str(text or "")

    def _replace(match: re.Match) -> str:
        raw_url = str(match.group(0) or "")
        try:
            parsed = urllib.parse.urlsplit(raw_url)
        except Exception:
            return raw_url
        scheme = str(parsed.scheme or "").strip().lower()
        host = str(parsed.hostname or "").strip().lower()
        if scheme not in {"http", "https"} or host != base_host:
            return raw_url
        normalized = str(parsed.path or "/").lstrip("/")
        proxied_path = f"{proxy_prefix}/{normalized}" if normalized else proxy_prefix
        return urllib.parse.urlunsplit(("", "", proxied_path, parsed.query, parsed.fragment))

    return _SWITCH_PROXY_ABSOLUTE_TEXT_URL_RE.sub(_replace, str(text or ""))


def _rewrite_switch_proxy_html(
    *,
    body: bytes,
    proxy_prefix: str,
    base: urllib.parse.SplitResult,
    proxy_path: str = "",
) -> bytes:
    if not body:
        return body
    text = body.decode("latin-1", errors="ignore")
    looks_like_markup = _looks_like_switch_proxy_html_markup(text=text)
    if looks_like_markup:
        text = _SWITCH_PROXY_ABSOLUTE_ATTR_RE.sub(lambda m: f"{m.group('attr')}{html_lib.escape(proxy_prefix, quote=True)}/", text)
        text = _SWITCH_PROXY_CSS_URL_RE.sub(f"url({proxy_prefix}/", text)

    base_host = str(base.hostname or "").strip().lower()

    def _replace_absolute_url(match: re.Match) -> str:
        raw_url = str(match.group("url") or "")
        parsed = urllib.parse.urlsplit(raw_url)
        scheme = str(parsed.scheme or "").strip().lower()
        host = str(parsed.hostname or "").strip().lower()
        if scheme not in {"http", "https"} or host != base_host:
            return match.group(0)
        normalized = str(parsed.path or "/").lstrip("/")
        proxied_path = f"{proxy_prefix}/{normalized}" if normalized else proxy_prefix
        rewritten = urllib.parse.urlunsplit(("", "", proxied_path, parsed.query, parsed.fragment))
        return f"{match.group('attr')}{html_lib.escape(rewritten, quote=True)}{match.group('end')}"

    if looks_like_markup:
        text = _SWITCH_PROXY_ABSOLUTE_URL_ATTR_RE.sub(_replace_absolute_url, text)
    text = _rewrite_switch_proxy_absolute_text_urls(text=text, base=base, proxy_prefix=proxy_prefix)
    text = _prefix_switch_root_paths(text=text, proxy_prefix=proxy_prefix)

    normalized_proxy_path = str(proxy_path or "").strip().lower().lstrip("/")
    lowered_text = text.lower()
    has_unclosed_textarea = "<textarea" in lowered_text and "</textarea>" not in lowered_text
    should_inject_runtime = looks_like_markup and not normalized_proxy_path.startswith("wcn/") and not has_unclosed_textarea
    if should_inject_runtime:
        text = _inject_switch_proxy_runtime_js(html_text=text, proxy_prefix=proxy_prefix, base=base)
    return text.encode("latin-1", errors="ignore")


def _rewrite_switch_proxy_javascript(*, body: bytes, proxy_prefix: str, base: urllib.parse.SplitResult) -> bytes:
    if not body:
        return body
    text = body.decode("latin-1", errors="ignore")
    base_host = str(base.hostname or "").strip().lower()
    host_pattern = re.escape(base_host)
    abs_re = re.compile(
        rf"""(?P<q>["'`])https?://{host_pattern}(?::\d+)?(?P<path>/[^"'`]*)?(?P=q)""",
        re.IGNORECASE,
    )

    def _replace_abs(match: re.Match) -> str:
        quote = str(match.group("q") or '"')
        path = str(match.group("path") or "/")
        normalized = path if path.startswith("/") else f"/{path}"
        return f"{quote}{proxy_prefix}{normalized}{quote}"

    text = abs_re.sub(_replace_abs, text)

    # Legacy HPE WCN scripts detect dynamic URLs with a hardcoded "/wcn/" check.
    # After proxy prefixing, preserve compatibility by accepting both raw and proxied forms.
    legacy_dyn_url_check = re.compile(
        rf'(?P<lhs>[A-Za-z_$][\w$.]*)\.indexOf\(\s*(?P<q>["\']){re.escape(proxy_prefix)}/wcn/(?P=q)\s*\)\s*!=\s*-?1'
    )

    def _restore_legacy_dyn_url_check(match: re.Match) -> str:
        lhs = str(match.group("lhs") or "sActionValue")
        quote = str(match.group("q") or '"')
        return (
            f"({lhs}.indexOf({quote}/wcn/{quote})!=-1 || "
            f"{lhs}.indexOf({quote}{proxy_prefix}/wcn/{quote})!=-1)"
        )

    text = legacy_dyn_url_check.sub(_restore_legacy_dyn_url_check, text)
    return text.encode("latin-1", errors="ignore")


_SWITCH_PROXY_XML_STYLESHEET_HREF_RE = re.compile(r'(<\?xml-stylesheet[^>]*\bhref\s*=\s*["\'])/', re.IGNORECASE)
_SWITCH_PROXY_CONNECTED_USER_LIST_RE = re.compile(r"<ConnectedUserList\b[\s\S]*?</ConnectedUserList>", re.IGNORECASE)
_SWITCH_PROXY_SESSION_TYPE_RE = re.compile(r"<sessionType>\s*\d+\s*</sessionType>", re.IGNORECASE)


def _rewrite_switch_proxy_connected_user_session_type(*, xml_text: str, client_scheme: str) -> str:
    normalized_scheme = str(client_scheme or "").strip().lower()
    expected = "4" if normalized_scheme == "https" else "2"

    def _rewrite_block(match: re.Match) -> str:
        block = str(match.group(0) or "")
        return _SWITCH_PROXY_SESSION_TYPE_RE.sub(f"<sessionType>{expected}</sessionType>", block)

    return _SWITCH_PROXY_CONNECTED_USER_LIST_RE.sub(_rewrite_block, str(xml_text or ""))


def _rewrite_switch_proxy_xml(*, body: bytes, proxy_prefix: str, client_scheme: str = "") -> bytes:
    if not body:
        return body
    text = body.decode("latin-1", errors="ignore")
    text = _SWITCH_PROXY_XML_STYLESHEET_HREF_RE.sub(rf"\1{proxy_prefix}/", text)
    text = _prefix_switch_root_paths(text=text, proxy_prefix=proxy_prefix)
    text = _rewrite_switch_proxy_connected_user_session_type(xml_text=text, client_scheme=client_scheme)
    return text.encode("latin-1", errors="ignore")


_SWITCH_PROXY_ABORTED_LOAD_STATUS_RE = re.compile(
    r"<LoadStatus\b[^>]*>[\s\S]*?<copyStatusType>\s*3\s*</copyStatusType>[\s\S]*?"
    r"<errorMessage>\s*Copy:\s*Copy process aborted by application\s*</errorMessage>[\s\S]*?</LoadStatus>",
    re.IGNORECASE,
)
_SWITCH_PROXY_IMAGE_ABORTED_LOAD_STATUS_RE = re.compile(
    r"<LoadStatus\b[^>]*>[\s\S]*?"
    r"(?:(?:<sourceFileType>\s*8\s*</sourceFileType>)|(?:system/images/[^<\s]+))[\s\S]*?"
    r"<copyStatusType>\s*3\s*</copyStatusType>[\s\S]*?"
    r"<errorMessage>\s*Copy:\s*Copy process aborted by application\s*</errorMessage>[\s\S]*?</LoadStatus>",
    re.IGNORECASE,
)
_SWITCH_PROXY_ACTIVE_LOAD_STATUS_RE = re.compile(
    r"<LoadStatus\b[^>]*>[\s\S]*?<copyStatusType>\s*1\s*</copyStatusType>[\s\S]*?</LoadStatus>",
    re.IGNORECASE,
)
def _extract_switch_proxy_tag_value(*, xml_text: str, tag: str, default: str = "") -> str:
    pattern = re.compile(rf"<{re.escape(str(tag))}>\s*([\s\S]*?)\s*</{re.escape(str(tag))}>", re.IGNORECASE)
    match = pattern.search(str(xml_text or ""))
    return str(match.group(1) if match else default).strip()


def _switch_proxy_xml_tag(tag: str, value: str) -> str:
    return f"<{tag}>{html_lib.escape(str(value or ''), quote=False)}</{tag}>"


def _build_switch_proxy_image_load_status_block(load_status_block: str, *, completed: bool) -> str:
    block = str(load_status_block or "")
    source_name = _extract_switch_proxy_tag_value(xml_text=block, tag="sourceFileName", default="system/images/image1.bin")
    source_type = _extract_switch_proxy_tag_value(xml_text=block, tag="sourceFileType", default="8") or "8"
    destination_name = _extract_switch_proxy_tag_value(xml_text=block, tag="destinationFileName", default=source_name)
    destination_type = _extract_switch_proxy_tag_value(xml_text=block, tag="destinationFileType", default="1") or "1"
    uptime = _extract_switch_proxy_tag_value(xml_text=block, tag="upTime", default="0") or "0"
    transferred = _extract_switch_proxy_tag_value(xml_text=block, tag="bytesTransfered", default="0") or "0"
    total = _extract_switch_proxy_tag_value(xml_text=block, tag="totalSize", default="0") or "0"
    try:
        transferred_value = int(str(transferred).strip() or "0")
    except ValueError:
        transferred_value = 0
    try:
        total_value = int(str(total).strip() or "0")
    except ValueError:
        total_value = 0
    completed_bytes = str(max(transferred_value, total_value))
    active_total = str(total_value if total_value > 0 else 0)
    lines = [
        '<LoadStatus type="section">',
        _switch_proxy_xml_tag("sourceFileName", source_name),
        _switch_proxy_xml_tag("sourceFileType", source_type),
        _switch_proxy_xml_tag("destinationFileName", destination_name or source_name),
        _switch_proxy_xml_tag("destinationFileType", destination_type),
        _switch_proxy_xml_tag("upTime", uptime),
        "<copyStatusType>5</copyStatusType>" if completed else "<copyStatusType>1</copyStatusType>",
        _switch_proxy_xml_tag("bytesTransfered", completed_bytes if completed else str(transferred_value)),
        "<errorMessage></errorMessage>",
        "<totalSize>0</totalSize>" if completed else _switch_proxy_xml_tag("totalSize", active_total),
        "</LoadStatus>",
    ]
    return "\n".join(lines)


def _rewrite_switch_proxy_image_download_load_status(xml_text: str, *, completed: bool) -> str:
    return _SWITCH_PROXY_IMAGE_ABORTED_LOAD_STATUS_RE.sub(
        lambda match: _build_switch_proxy_image_load_status_block(str(match.group(0) or ""), completed=completed),
        str(xml_text or ""),
    )


def _rewrite_switch_proxy_recent_download_load_status(body: bytes, *, completed: bool = True) -> bytes:
    if not body:
        return body
    text = body.decode("latin-1", errors="ignore")
    has_false_abort = "Copy process aborted by application" in text
    has_active_status = bool(_SWITCH_PROXY_ACTIVE_LOAD_STATUS_RE.search(text))
    if not has_false_abort and not has_active_status:
        return body

    rewritten = text
    if _is_switch_proxy_image_download_false_abort(body):
        rewritten = _rewrite_switch_proxy_image_download_load_status(rewritten, completed=completed)
    elif has_false_abort:
        rewritten = _SWITCH_PROXY_ABORTED_LOAD_STATUS_RE.sub('<LoadStatus type="section">\n</LoadStatus>', rewritten)
    if has_active_status:
        rewritten = _SWITCH_PROXY_ACTIVE_LOAD_STATUS_RE.sub('<LoadStatus type="section">\n</LoadStatus>', rewritten)
    rewritten = re.sub(r"<statusCode>\s*</statusCode>", "<statusCode>0</statusCode>", rewritten, flags=re.IGNORECASE)
    if "<deviceStatusCode>" not in rewritten:
        rewritten = re.sub(
            r"(</ActionStatus>)",
            "<deviceStatusCode>0</deviceStatusCode>\n<statusString>OK</statusString>\n\\1",
            rewritten,
            count=1,
            flags=re.IGNORECASE,
        )
    return rewritten.encode("latin-1", errors="ignore") if rewritten != text else body


def _build_switch_proxy_successful_load_status_body(*, completed: bool = True) -> bytes:
    copy_status = b"5" if completed else b"1"
    return (
        b'<?xml version="1.0" encoding="UTF-8" ?>\n'
        b"<ResponseData>\n"
        b"<DeviceConfiguration>\n"
        b"<version>1.0</version>\n"
        b'<LoadStatus type="section">\n'
        b"<sourceFileName>system/images/image1.bin</sourceFileName>\n"
        b"<sourceFileType>8</sourceFileType>\n"
        b"<destinationFileName>system/images/image1.bin</destinationFileName>\n"
        b"<destinationFileType>1</destinationFileType>\n"
        b"<upTime>0</upTime>\n"
        b"<copyStatusType>" + copy_status + b"</copyStatusType>\n"
        b"<bytesTransfered>0</bytesTransfered>\n"
        b"<errorMessage></errorMessage>\n"
        b"<totalSize>0</totalSize>\n"
        b"</LoadStatus>\n"
        b"</DeviceConfiguration>\n"
        b"<ActionStatus>\n"
        b"<requestURL>LoadStatus</requestURL>\n"
        b"<statusCode></statusCode>\n"
        b"</ActionStatus>\n"
        b"</ResponseData>\n"
    )


def _is_switch_proxy_image_download_false_abort(body: bytes) -> bool:
    if not body:
        return False
    text = body.decode("latin-1", errors="ignore")
    return bool(_SWITCH_PROXY_IMAGE_ABORTED_LOAD_STATUS_RE.search(text))


def _resolve_switch_proxy_image_download_started_at(request: Request) -> float:
    raw = str(request.cookies.get(_SWITCH_PROXY_IMAGE_DOWNLOAD_STARTED_COOKIE) or "").strip()
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = 0.0
    return value if value > 0 else time.time()


def _is_switch_proxy_image_download_completion_due(started_at: float) -> bool:
    try:
        elapsed = time.time() - float(started_at or 0.0)
    except (TypeError, ValueError):
        elapsed = 0.0
    return elapsed >= _SWITCH_PROXY_IMAGE_COMPLETE_DELAY_SECONDS


def _set_switch_proxy_session_cookies(
    response: Response,
    *,
    proxy_prefix: str,
    session_token_cookie_value: str,
    secure: bool,
) -> None:
    token_cookie_path = str(proxy_prefix or "/").rstrip("/") or "/"
    if session_token_cookie_value:
        response.set_cookie(
            key=_SWITCH_PROXY_TOKEN_COOKIE,
            value=session_token_cookie_value,
            path=token_cookie_path,
            httponly=True,
            secure=secure,
            samesite="lax",
            max_age=3600,
        )
    response.set_cookie(
        key=_SWITCH_PROXY_PREFIX_COOKIE,
        value=proxy_prefix,
        path="/",
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=3600,
    )


def _set_switch_proxy_image_download_started_cookie(
    response: Response,
    *,
    proxy_prefix: str,
    secure: bool,
    started_at: float,
) -> None:
    response.set_cookie(
        key=_SWITCH_PROXY_IMAGE_DOWNLOAD_STARTED_COOKIE,
        value=str(float(started_at)),
        path=f"{proxy_prefix}/",
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=int(_SWITCH_PROXY_IMAGE_COMPLETE_DELAY_SECONDS * 2),
    )


def _sync_switch_proxy_image_download_started_cookie(
    response: Response,
    *,
    proxy_prefix: str,
    secure: bool,
    started_at: float,
    completed: bool,
) -> None:
    if completed:
        response.delete_cookie(
            key=_SWITCH_PROXY_IMAGE_DOWNLOAD_STARTED_COOKIE,
            path=f"{proxy_prefix}/",
        )
        return
    _set_switch_proxy_image_download_started_cookie(
        response,
        proxy_prefix=proxy_prefix,
        secure=secure,
        started_at=started_at,
    )


def _set_switch_proxy_load_status_headers(
    response: Response,
    *,
    upstream_state: str,
    rewritten: bool,
    recent_download: bool,
    started_at: float | None = None,
    completion_due: bool = False,
) -> None:
    response.headers["X-ITops-LoadStatus-Upstream"] = str(upstream_state or "")
    response.headers["X-ITops-LoadStatus-Rewritten"] = "1" if rewritten else "0"
    response.headers["X-ITops-Recent-Download"] = "1" if recent_download else "0"
    if started_at is not None:
        response.headers["X-ITops-Image-Download-Elapsed"] = str(max(0, int(time.time() - float(started_at))))
        response.headers["X-ITops-Image-Download-Completion-Due"] = "1" if completion_due else "0"


def _is_switch_proxy_load_status_query(query: str) -> bool:
    return "loadstatus" in str(query or "").strip().lower()


def _is_switch_proxy_load_status_delete_request(*, method: str, query: str, body: bytes) -> bool:
    if str(method or "").upper() != "POST" or not _is_switch_proxy_load_status_query(query):
        return False
    text = bytes(body or b"").decode("latin-1", errors="ignore").lower()
    return "<loadstatus" in text and "delete" in text


def _build_switch_proxy_successful_load_status_delete_body() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8" ?>\n'
        b"<ResponseData>\n"
        b"<ActionStatus>\n"
        b"<version>1.0</version>\n"
        b"<requestURL>LoadStatus</requestURL>\n"
        b"<requestAction>delete</requestAction>\n"
        b"<statusCode>0</statusCode>\n"
        b"<deviceStatusCode>0</deviceStatusCode>\n"
        b"<statusString>OK</statusString>\n"
        b"</ActionStatus>\n"
        b"</ResponseData>\n"
    )


def _classify_switch_proxy_load_status(body: bytes) -> str:
    text = bytes(body or b"").decode("latin-1", errors="ignore")
    load_status_match = re.search(r"<LoadStatus\b[^>]*>([\s\S]*?)</LoadStatus>", text, re.IGNORECASE)
    if not load_status_match:
        return "missing"
    load_status = str(load_status_match.group(1) or "").strip()
    if not load_status:
        return "empty"
    copy_status_match = re.search(r"<copyStatusType>\s*([^<]+?)\s*</copyStatusType>", load_status, re.IGNORECASE)
    if copy_status_match:
        return f"copyStatusType-{copy_status_match.group(1).strip()}"
    return "present"


def _switch_proxy_response_has_download_body(*, response_body: bytes, headers) -> bool:
    if len(response_body or b"") > 0:
        return True
    try:
        content_length = int(str(headers.get("content-length") or "0").strip() or "0")
    except (TypeError, ValueError):
        content_length = 0
    return content_length > 0


def _strip_switch_proxy_internal_cookies(cookie_header: str) -> str:
    raw = str(cookie_header or "").strip()
    if not raw:
        return raw
    blocked_names = {
        str(_SWITCH_PROXY_TOKEN_COOKIE).strip().lower(),
        str(_SWITCH_PROXY_PREFIX_COOKIE).strip().lower(),
        "token",
    }
    kept: list[tuple[str, str]] = []
    positions_by_name: dict[str, int] = {}
    for chunk in raw.split(";"):
        part = str(chunk or "").strip()
        if not part:
            continue
        raw_name, raw_value = part.split("=", 1) if "=" in part else (part, "")
        name = raw_name.strip()
        normalized_name = name.lower()
        value = raw_value.strip()
        if normalized_name in blocked_names:
            continue
        # Cookie names are case-sensitive. Some switch firmwares use both
        # sessionId and sessionID; merging them can replace the active session
        # with an unrelated legacy cookie.
        existing_position = positions_by_name.get(name)
        if existing_position is None:
            if value:
                positions_by_name[name] = len(kept)
                kept.append((name, value))
            continue
        existing_name, existing_value = kept[existing_position]
        if value:
            kept[existing_position] = (existing_name or name, value)
        elif not existing_value:
            kept[existing_position] = (existing_name or name, value)
    return "; ".join(f"{name}={value}" if value else str(name) for name, value in kept)


def _build_switch_proxy_request_headers(
    request: Request,
    base: urllib.parse.SplitResult,
    target_url: str,
    proxy_prefix: str = "",
) -> dict[str, str]:
    forwarded: dict[str, str] = {}
    upstream_origin = f"{base.scheme}://{base.netloc}"

    def _rewrite_referer(raw_value: str) -> str:
        raw = str(raw_value or "").strip()
        if not raw:
            return ""
        try:
            parsed = urllib.parse.urlsplit(raw)
        except Exception:
            return ""
        path = str(parsed.path or "/")
        normalized_prefix = str(proxy_prefix or "").rstrip("/")
        upstream_path = path
        matched_proxy_prefix = False
        if normalized_prefix:
            if path == normalized_prefix or path == f"{normalized_prefix}/":
                upstream_path = "/"
                matched_proxy_prefix = True
            elif path.startswith(f"{normalized_prefix}/"):
                upstream_path = f"/{path[len(normalized_prefix) + 1:]}"
                matched_proxy_prefix = True
        upstream_path = re.sub(r"/{2,}", "/", str(upstream_path or "/"))
        scheme = str(parsed.scheme or "").strip().lower()
        parsed_host = str(parsed.hostname or "").strip().lower()
        base_host = str(base.hostname or "").strip().lower()
        if (
            scheme in {"http", "https"}
            and parsed_host
            and parsed_host != base_host
            and not matched_proxy_prefix
        ):
            # Ignore cross-origin referers for upstream devices.
            return ""
        return urllib.parse.urlunsplit(
            (
                str(base.scheme or "http"),
                str(base.netloc or ""),
                upstream_path or "/",
                str(parsed.query or ""),
                "",
            )
        )

    for key, value in request.headers.items():
        lowered = str(key or "").strip().lower()
        if lowered in _SWITCH_PROXY_HOP_BY_HOP_HEADERS or lowered in {"host", "content-length", "origin", "referer"}:
            continue
        if lowered == "cookie":
            sanitized_cookie = _strip_switch_proxy_internal_cookies(str(value))
            if sanitized_cookie:
                forwarded[str(key)] = sanitized_cookie
            continue
        forwarded[str(key)] = str(value)
    forwarded["Host"] = str(base.netloc)
    if request.headers.get("origin"):
        forwarded["Origin"] = upstream_origin
    if request.headers.get("referer"):
        rewritten_referer = _rewrite_referer(str(request.headers.get("referer") or ""))
        if rewritten_referer:
            forwarded["Referer"] = rewritten_referer
    return forwarded


def _format_switch_proxy_request_error(exc: httpx.RequestError) -> str:
    message = str(exc or "").strip()
    if message:
        return message
    request = getattr(exc, "request", None)
    url = str(getattr(request, "url", "") or "").strip()
    kind = exc.__class__.__name__
    return f"{kind} ({url})" if url else kind


def _is_switch_proxy_multiple_transfer_encoding_error(exc: BaseException | None) -> bool:
    message = str(exc or "").strip().lower()
    return "multiple transfer-encoding headers" in message or "incomplete chunked read" in message


def _decode_switch_proxy_chunked_body(raw_body: bytes) -> bytes:
    body = bytes(raw_body or b"")
    decoded = bytearray()
    position = 0
    while position < len(body):
        line_end = body.find(b"\r\n", position)
        if line_end < 0:
            break
        size_line = body[position:line_end].split(b";", 1)[0].strip()
        try:
            chunk_size = int(size_line, 16)
        except ValueError:
            return body
        position = line_end + 2
        if chunk_size == 0:
            return bytes(decoded)
        chunk_end = position + chunk_size
        if chunk_end > len(body):
            return body
        decoded.extend(body[position:chunk_end])
        position = chunk_end + 2 if body[chunk_end:chunk_end + 2] == b"\r\n" else chunk_end
    return body


@dataclass
class _SwitchProxyLenientRawResponse:
    status_code: int
    headers: list[tuple[str, str]]
    transfer_encodings: list[str]
    initial_body: bytes
    raw_socket: socket.socket | ssl.SSLSocket | None

    def close(self) -> None:
        if self.raw_socket is None:
            return
        try:
            self.raw_socket.close()
        except Exception:
            pass
        self.raw_socket = None

    def iter_body(self):
        try:
            if any("chunked" in value for value in self.transfer_encodings):
                yield from _iter_switch_proxy_lenient_chunked_body(
                    raw_socket=self.raw_socket,
                    initial_body=self.initial_body,
                )
            else:
                if self.initial_body:
                    yield self.initial_body
                while self.raw_socket is not None:
                    try:
                        chunk = self.raw_socket.recv(65536)
                    except socket.timeout:
                        break
                    if not chunk:
                        break
                    yield chunk
        finally:
            self.close()

    def read_body(self) -> bytes:
        return b"".join(self.iter_body())


def _iter_switch_proxy_lenient_chunked_body(
    *,
    raw_socket: socket.socket | ssl.SSLSocket | None,
    initial_body: bytes,
):
    buffer = bytearray(initial_body or b"")
    while True:
        while b"\r\n" not in buffer:
            if raw_socket is None:
                break
            try:
                chunk = raw_socket.recv(65536)
            except socket.timeout:
                chunk = b""
            if not chunk:
                break
            buffer.extend(chunk)
        line_end = buffer.find(b"\r\n")
        if line_end < 0:
            if buffer:
                yield bytes(buffer)
            break
        size_line = bytes(buffer[:line_end]).split(b";", 1)[0].strip()
        del buffer[:line_end + 2]
        try:
            chunk_size = int(size_line, 16)
        except ValueError:
            yield size_line + b"\r\n" + bytes(buffer)
            break
        if chunk_size == 0:
            break
        while len(buffer) < chunk_size + 2:
            if raw_socket is None:
                break
            try:
                chunk = raw_socket.recv(65536)
            except socket.timeout:
                chunk = b""
            if not chunk:
                break
            buffer.extend(chunk)
        available = min(chunk_size, len(buffer))
        if available:
            yield bytes(buffer[:available])
        del buffer[:min(len(buffer), chunk_size + 2)]
        if available < chunk_size:
            break


def _open_switch_proxy_lenient_raw_response(
    *,
    method: str,
    target_url: str,
    headers: dict[str, str],
    content: bytes | None = None,
) -> _SwitchProxyLenientRawResponse:
    parsed = urllib.parse.urlsplit(str(target_url or ""))
    scheme = str(parsed.scheme or "").strip().lower()
    if scheme not in {"http", "https"}:
        raise httpx.RequestError(f"Unsupported upstream scheme: {scheme}")
    host = str(parsed.hostname or "").strip()
    if not host:
        raise httpx.RequestError("Missing upstream host")
    port = parsed.port or (443 if scheme == "https" else 80)
    path = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query or "", ""))
    forwarded_headers = {
        str(key): str(value)
        for key, value in dict(headers or {}).items()
        if str(key or "").strip().lower() not in {"connection", "content-length", "accept-encoding"}
    }
    forwarded_headers["Accept-Encoding"] = "gzip, deflate"
    forwarded_headers["Connection"] = "keep-alive"
    body = bytes(content or b"")
    if body:
        forwarded_headers["Content-Length"] = str(len(body))
    request_lines = [f"{str(method or 'GET').upper()} {path} HTTP/1.1", f"Host: {parsed.netloc}"]
    request_lines.extend(f"{key}: {value}" for key, value in forwarded_headers.items() if str(key).lower() != "host")
    request_bytes = ("\r\n".join(request_lines) + "\r\n\r\n").encode("latin-1", errors="ignore") + body
    raw_socket: socket.socket | ssl.SSLSocket | None = None
    try:
        raw_socket = socket.create_connection((host, int(port)), timeout=45)
        if scheme == "https":
            raw_socket = ssl._create_unverified_context().wrap_socket(raw_socket, server_hostname=host)
        raw_socket.settimeout(300)
        raw_socket.sendall(request_bytes)
        raw_response = bytearray()
        while b"\r\n\r\n" not in raw_response and b"\n\n" not in raw_response:
            try:
                chunk = raw_socket.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            raw_response.extend(chunk)
        header_end = raw_response.find(b"\r\n\r\n")
        separator_size = 4
        if header_end < 0:
            header_end = raw_response.find(b"\n\n")
            separator_size = 2
        if header_end < 0:
            raise httpx.RequestError("Invalid upstream response")
        raw_headers = raw_response[:header_end].decode("iso-8859-1", errors="replace").splitlines()
        status_line = raw_headers[0] if raw_headers else ""
        status_match = re.match(r"^HTTP/\d(?:\.\d)?\s+(\d{3})", status_line)
        if not status_match:
            raise httpx.RequestError(f"Invalid upstream status line: {status_line}")
        response_headers: list[tuple[str, str]] = []
        transfer_encodings: list[str] = []
        for line in raw_headers[1:]:
            if ":" not in line:
                continue
            name, value = line.split(":", 1)
            header_name = name.strip()
            header_value = value.strip()
            if header_name.lower() == "transfer-encoding":
                transfer_encodings.append(header_value.lower())
            response_headers.append((header_name, header_value))
        response_body = bytes(raw_response[header_end + separator_size:])
        opened_socket = raw_socket
        raw_socket = None
        return _SwitchProxyLenientRawResponse(
            status_code=int(status_match.group(1)),
            headers=response_headers,
            transfer_encodings=transfer_encodings,
            initial_body=response_body,
            raw_socket=opened_socket,
        )
    except httpx.RequestError:
        raise
    except Exception as exc:
        raise httpx.RequestError(str(exc) or exc.__class__.__name__) from exc
    finally:
        if raw_socket is not None:
            try:
                raw_socket.close()
            except Exception:
                pass


def _request_switch_proxy_lenient_sync(*, method: str, target_url: str, headers: dict[str, str], content: bytes | None = None) -> httpx.Response:
    raw_response = _open_switch_proxy_lenient_raw_response(
        method=method,
        target_url=target_url,
        headers=headers,
        content=content,
    )
    response_body = raw_response.read_body()
    return httpx.Response(
        status_code=int(raw_response.status_code),
        headers=raw_response.headers,
        content=response_body,
        request=httpx.Request(str(method or "GET").upper(), target_url),
    )


async def _request_switch_proxy_lenient(*, method: str, target_url: str, headers: dict[str, str], content: bytes | None = None) -> httpx.Response:
    return await asyncio.to_thread(
        _request_switch_proxy_lenient_sync,
        method=method,
        target_url=target_url,
        headers=headers,
        content=content,
    )


async def _open_switch_proxy_lenient_raw_response_async(
    *,
    method: str,
    target_url: str,
    headers: dict[str, str],
    content: bytes | None = None,
) -> _SwitchProxyLenientRawResponse:
    return await asyncio.to_thread(
        _open_switch_proxy_lenient_raw_response,
        method=method,
        target_url=target_url,
        headers=headers,
        content=content,
    )


async def _send_switch_proxy_request(
    *,
    client: httpx.AsyncClient | None,
    method: str,
    target_url: str,
    headers: dict[str, str],
    content: bytes | None = None,
) -> httpx.Response:
    request_kwargs: dict[str, object] = {
        "method": str(method or "GET").upper(),
        "url": target_url,
        "headers": dict(headers or {}),
    }
    if content is not None:
        request_kwargs["content"] = content
    request = httpx.Request(**request_kwargs)
    if client is not None:
        return await client.send(request)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(45.0, connect=10.0),
        verify=False,
        follow_redirects=False,
        limits=_SWITCH_PROXY_CLIENT_LIMITS,
    ) as transient_client:
        return await transient_client.send(request)


def _build_switch_proxy_legacy_redirect_url(*, request: Request, root: str, proxy_path: str) -> str | None:
    prefix = str(request.cookies.get(_SWITCH_PROXY_PREFIX_COOKIE) or "").strip()
    if not prefix.startswith("/devices/") or "/web-ui" not in prefix:
        return None
    normalized_root = str(root or "").strip("/")
    normalized_path = str(proxy_path or "").lstrip("/")
    target = f"{prefix}/{normalized_root}"
    if normalized_path:
        target = f"{target}/{normalized_path}"
    query = str(request.url.query or "")
    return f"{target}?{query}" if query else target


def _resolve_switch_proxy_prefix_from_request(request: Request) -> str:
    prefix = str(request.cookies.get(_SWITCH_PROXY_PREFIX_COOKIE) or "").strip()
    if not prefix.startswith("/devices/") or "/web-ui" not in prefix:
        return ""
    return prefix.rstrip("/")


def _resolve_switch_proxy_root_redirect_url(*, request: Request, proxy_prefix: str) -> str:
    normalized_prefix = str(proxy_prefix or "").rstrip("/")
    default_login_url = f"{normalized_prefix}/web/device/login?lang=0"
    referer = str(request.headers.get("referer") or "").strip()
    if not referer:
        return ""
    try:
        parsed = urllib.parse.urlsplit(referer)
    except Exception:
        return ""
    referer_path = str(parsed.path or "").strip()
    referer_query = _strip_proxy_token_from_query(str(parsed.query or ""))
    if not (referer_path == normalized_prefix or referer_path.startswith(f"{normalized_prefix}/")):
        return ""
    if referer_path.startswith(f"{normalized_prefix}/"):
        referer_relative_path = referer_path[len(normalized_prefix) :]
        if not referer_relative_path.startswith("/"):
            referer_relative_path = f"/{referer_relative_path}"
        lowered_relative_path = referer_relative_path.lower()
        if lowered_relative_path == "/web/login":
            # /Web/login is a login submit endpoint on Aruba/HPE firmware.
            # After an error, browser scripts may force top.location="/".
            # Redirecting back to /Web/login loops on "Input parameter error",
            # so always bounce to the canonical login form page instead.
            return default_login_url
        if (
            lowered_relative_path in {"/web/device/login", "/html/logincheck"}
            or lowered_relative_path.startswith("/htdocs/login/")
        ):
            if referer_query:
                return f"{normalized_prefix}{referer_relative_path}?{referer_query}"
            return f"{normalized_prefix}{referer_relative_path}"
    if referer_path.startswith(f"{normalized_prefix}/wcn/logout"):
        return default_login_url
    if referer_path == f"{normalized_prefix}/wcn/frame/tree":
        uid_values = urllib.parse.parse_qs(referer_query, keep_blank_values=True).get("uid", [])
        resolved_uid = next((str(item or "").strip() for item in uid_values if str(item or "").strip()), "")
        if not resolved_uid:
            return default_login_url
        encoded_uid = urllib.parse.quote(resolved_uid, safe="")
        return f"{normalized_prefix}/wcn/frame/.x?uid={encoded_uid}"
    if referer_path.startswith(f"{normalized_prefix}/wcn/frame/"):
        if referer_query:
            return f"{normalized_prefix}/wcn/frame/.x?{referer_query}"
        return f"{normalized_prefix}/wcn/frame/.x"
    return default_login_url


def _register_devices_routes(app: FastAPI, get_services, require_session, require_websocket_session, require_inventory_permission) -> None:

    def _device_with_saved_config(api: ApiServices, row: dict, has_saved_config: bool | None = None) -> dict:
        payload = dict(row or {})
        dtype = str(payload.get("device_type") or payload.get("type") or "").strip().lower()
        if not dtype:
            payload["has_saved_config"] = False
            return payload
        if not api.model.is_config_download_type(dtype):
            payload["has_saved_config"] = False
            return payload
        if has_saved_config is not None:
            payload["has_saved_config"] = bool(has_saved_config)
            return payload
        device_name = str(payload.get("name", "")).strip()
        device_id = str(payload.get("id", "")).strip()
        try:
            payload["has_saved_config"] = api.device_config_files.has_config_files(
                device_type=dtype,
                device_id=device_id,
                device_name=device_name,
                device_ip=str(payload.get("ip", "")).strip(),
            )
        except Exception:
            payload["has_saved_config"] = False
        return payload

    def _can_view_credentials(api, session):
        try:
            require_inventory_permission(api=api, session=session, permission="credentials_view")
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            return False
        from monitoring.services.ssh_policies import protected_access
        restricted = _restricted_device_secrets(api, session)
        return lambda device_id, access: not protected_access(restricted, device_id, access)

    def _inventory_credentials(api, row, can_view, schemas):
        dtype = row["device_type"]
        result = dict(row, device_login="", has_device_password=False, device_password_masked="")
        result.pop("device_password", None)
        if not can_view:
            return result
        if dtype not in schemas:
            schemas[dtype] = api.device_types.load_schema(dtype)
        fields, actions = schemas[dtype]
        if not _device_schema_supports_credentials(fields):
            return result
        access = default_device_access(fields=fields, actions=actions, row=row)
        if not can_view(row["id"], access or ""):
            return result
        if access == "teamviewer":
            result["device_login"] = row.get("id_Teamviewer") or ""
        elif access in ("web", "ssh", "remote_desktop"):
            pair = api.model._device_service.get_access_credentials(dtype=dtype, device_id=row["id"], access=access)
            result.update(device_login=pair["login"], has_device_password=bool(pair["password"]), device_password_masked="****" if pair["password"] else "")
        return result

    def _require_inventory_query_session(*, token: str, api: ApiServices):
        session = require_websocket_session(str(token or "").strip(), api)
        if session is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalide ou expiree.")
        checker = getattr(api.logs, "subject_has_module_permission", None)
        subject = str(getattr(session, "subject", "") or "").strip().lower()
        if callable(checker):
            allowed = any(
                bool(checker(subject=subject, module_code=module_code, permission="read"))
                for module_code in ("network_equipment", "monitoring")
            )
        else:
            allowed = subject == "sa"
        if not allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acces refuse a la ressource inventaire.")
        return session

    @app.get("/devices", response_model=list[DeviceResponse])
    def list_devices(
        device_type: Optional[str] = None,
        q: Optional[str] = None,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[DeviceResponse]:
        require_inventory_permission(api=api, session=session, permission="read")
        rows = api.model.search_devices(q, device_type=device_type) if q else api.model.list_devices(device_type=device_type)
        config_rows = [
            row for row in rows
            if api.model.is_config_download_type(str(row.get("device_type") or row.get("type") or "").strip().lower())
        ]
        configured = api.device_config_files.has_config_files_for_devices(config_rows)
        can_view = _can_view_credentials(api, session)
        schemas = {}
        return [
            DeviceResponse(**_with_device_version_token(_device_with_saved_config(
                api,
                _inventory_credentials(api, row, can_view, schemas),
                has_saved_config=(
                    str(row.get("device_type") or row.get("type") or "").strip().lower(),
                    str(row.get("id") or "").strip(),
                ) in configured,
            )))
            for row in rows
        ]

    @app.get("/devices/{device_type}/{device_id}", response_model=DeviceResponse)
    def get_device(
        device_type: str,
        device_id: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceResponse:
        """Read one inventory item without rebuilding the complete inventory."""
        require_inventory_permission(api=api, session=session, permission="read")
        row = api.model.get_device_row(device_type, device_id)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable.")
        return DeviceResponse(**_with_device_version_token(_device_with_saved_config(api, _inventory_credentials(api, row, _can_view_credentials(api, session), {}))))

    @app.post("/devices", response_model=DeviceResponse, status_code=status.HTTP_201_CREATED)
    def create_device(
        payload: DeviceCreateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceResponse:
        require_inventory_permission(api=api, session=session, permission="create")
        if payload.device_login or payload.device_password:
            raise HTTPException(status_code=422, detail="Renseignez les identifiants dans le coffre par accès.")
        try:
            device_id = api.model.add_device(
                payload.device_type,
                payload.name,
                payload.ip,
                payload.description,
                id_Teamviewer=payload.id_Teamviewer,
                device_subtype=payload.device_subtype,
                action_double_click=payload.action_double_click,
                web_url=payload.web_url,
                ssh_user=payload.ssh_user,
                custom_data=payload.custom_data,
                notify=payload.notify,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        if device_id is None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Adresse IP deja utilisee pour ce type.")
        row = api.model.get_device_row(payload.device_type, device_id)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable apres creation.")
        return DeviceResponse(**_with_device_version_token(_device_with_saved_config(api, _inventory_credentials(api, row, _can_view_credentials(api, session), {}))))

    @app.put("/devices/{device_type}/{device_id}", response_model=DeviceResponse)
    def update_device(
        device_type: str,
        device_id: str,
        payload: DeviceUpdateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceResponse:
        require_inventory_permission(api=api, session=session, permission="update")
        if payload.device_login or payload.device_password:
            raise HTTPException(status_code=422, detail="Renseignez les identifiants dans le coffre par accès.")
        existing_row = api.model.get_device_row(device_type, device_id)
        if existing_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable.")
        _assert_version_token(
            expected=_device_version_token(existing_row),
            received=str(payload.version_token or ""),
            resource_label=f"Equipement {device_id}",
        )
        try:
            ok = api.model.update_device(
                device_type,
                device_id,
                new_name=payload.name,
                new_ip=payload.ip,
                new_description=payload.description,
                id_Teamviewer=payload.id_Teamviewer,
                device_subtype=payload.device_subtype,
                action_double_click=payload.action_double_click,
                web_url=payload.web_url,
                ssh_user=payload.ssh_user,
                custom_data=payload.custom_data,
                notify=payload.notify,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        if not ok:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable.")
        row = api.model.get_device_row(device_type, device_id)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable apres mise a jour.")
        return DeviceResponse(**_with_device_version_token(_device_with_saved_config(api, _inventory_credentials(api, row, _can_view_credentials(api, session), {}))))

    @app.delete("/devices/{device_type}/{device_id}", response_model=MessageResponse)
    def delete_device(
        device_type: str,
        device_id: str,
        version_token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        require_inventory_permission(api=api, session=session, permission="delete")
        existing_row = api.model.get_device_row(device_type, device_id)
        if existing_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable.")
        _assert_version_token(
            expected=_device_version_token(existing_row),
            received=version_token,
            resource_label=f"Equipement {device_id}",
        )
        if not api.model.delete_device(device_type, device_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable.")
        return MessageResponse(message="Equipement supprime.")

    @app.put("/devices/{device_type}/{device_id}/credentials/password", response_model=MessageResponse)
    def update_device_legacy_password(device_type: str, device_id: str, payload: PasswordUpdateRequest, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> MessageResponse:
        require_inventory_permission(api=api, session=session, permission="credentials_manage")
        raise HTTPException(status_code=409, detail="Modifiez les identifiants dans le coffre par accès.")

    @app.post("/devices/{device_type}/{device_id}/credentials/reveal", response_model=DeviceCredentialRevealResponse)
    def reveal_device_credentials(
        device_type: str,
        device_id: str,
        payload: DeviceCredentialRevealRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceCredentialRevealResponse:
        require_inventory_permission(api=api, session=session, permission="credentials_view")
        normalized_type = str(device_type or "").strip().lower()
        target_id = str(device_id or "").strip()
        row = api.model.get_device_row(normalized_type, target_id)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable.")

        subject = str(getattr(session, "subject", "") or "").strip()
        permission_checker = getattr(api.logs, "subject_has_module_permission", None)
        if callable(permission_checker) and not any(
            bool(permission_checker(subject=subject, module_code=module_code, permission="credentials_view"))
            for module_code in ("network_equipment", "monitoring")
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Droit de consultation des identifiants requis.")
        verify_credential_session(api, session, payload)

        _, fields, actions, service = _access_credential_context(api, device_type, device_id)
        access = default_device_access(fields=fields, actions=actions, row=row)
        if access not in ("web", "ssh", "remote_desktop"):
            raise HTTPException(status_code=404, detail="Aucun mot de passe pour cet accès.")
        _require_access_secret(api, session, target_id, access)
        pair = service.get_access_credentials(dtype=normalized_type, device_id=target_id, access=access)
        device_password = pair["password"]
        if not device_password:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucun mot de passe stocke pour cet equipement.")

        return DeviceCredentialRevealResponse(
            device_login=pair["login"],
            device_password=device_password,
        )

    def _access_credential_context(api: ApiServices, device_type: str, device_id: str):
        row = api.model.get_device_row(device_type, device_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Équipement introuvable.")
        fields, actions = api.device_types.load_schema(device_type)
        if not _device_schema_supports_credentials(fields):
            raise HTTPException(status_code=403, detail="Gestion des identifiants désactivée pour ce type.")
        return row, fields, actions, api.model._device_service

    def _require_device_access_active(access: str, row: dict, fields: list[dict], actions: list[dict]) -> None:
        if access not in {"web", "ssh", "remote_desktop"}:
            raise HTTPException(status_code=422, detail="Cet accès ne nécessite pas d'identifiants dans le coffre.")
        from monitoring.services.device_action_policy import active_builtin_accesses
        active = active_builtin_accesses(fields=fields, actions=actions, row=row)
        if access not in active:
            raise HTTPException(status_code=422, detail="Accès distant indisponible pour cet équipement.")

    from monitoring.api.ssh_routes import ssh_router
    terminal_routes = ssh_router()

    def missing_terminal_permissions(api, session, *, setup=False, policies=False):
        required = {"ssh_manage_keys", "ssh_verify_hosts", "credentials_manage"}
        if setup:
            required.update(("ssh_deploy_keys", "ssh_connect"))
        if policies:
            required.add("ssh_manage_privileges")
        manager = getattr(api, "logs", None)
        subject = getattr(session, "subject", "")
        if not subject or not hasattr(manager, "subject_effective_module_permissions"):
            return required
        grants = manager.subject_effective_module_permissions(subject=subject, module_code="network_equipment")
        return required.difference(grants)

    def can_configure_terminal(api, session, *, setup=False):
        return not missing_terminal_permissions(api, session, setup=setup)

    def terminal_context(api, session, device_type, device_id, *, setup=False):
        if not can_configure_terminal(api, session, setup=setup):
            if setup:
                # A technician may still use the ticket endpoint for an existing account.
                return None
            raise HTTPException(status_code=403, detail="Configuration SSH interdite.")
        row, fields, actions, service = _access_credential_context(api, device_type, device_id)
        if (row.get("device_type"), row.get("id")) != (device_type, device_id):
            raise HTTPException(404, "Équipement introuvable.")
        _require_device_access_active("ssh", row, fields, actions)
        return service

    @terminal_routes.put("/devices/{device_type}/{device_id}/ssh-host-trust")
    def update_ssh_host_trust(device_type: str, device_id: str, payload: SSHTrustUpdate,
                              api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.ssh_trust import trust_settings

        terminal_context(api, session, device_type, device_id)
        verify_credential_session(api, session, payload)

        def update(current):
            _assert_version_token(expected=_stable_version_token(current), received=payload.version_token,
                                  resource_label="SSH")
            return trust_settings(current, payload.mode, payload.reference, observed=payload.observed)

        try:
            api.logs.terminal_config(dtype=device_type, device_id=device_id, update=update, trust_only=True)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True}

    def require_ssh_privileges(api, session, *, describe_missing=False):
        missing = missing_terminal_permissions(api, session, policies=True)
        if missing:
            if not describe_missing:
                raise HTTPException(403, "Configuration des accès nominatifs interdite.")
            raise HTTPException(403, detail=[
                {"loc": ["permissions", code], "msg": MODULE_PERMISSION_LABELS[code]}
                for code in sorted(missing)
            ])

    @terminal_routes.get("/ssh/policies")
    def ssh_policies(api: ApiServices = Depends(get_services), session=Depends(require_session)):
        require_ssh_privileges(api, session, describe_missing=True)
        state = api.logs.ssh_policies()
        return dict(state, version_token=_stable_version_token(state))

    @terminal_routes.post("/ssh/policies")
    def change_ssh_policy(payload: SSHPolicyChange, api: ApiServices = Depends(get_services),
                          session=Depends(require_session)):
        require_ssh_privileges(api, session)
        verify_credential_session(api, session, payload)

        def update(current):
            _assert_version_token(expected=_stable_version_token(current), received=payload.version_token,
                                  resource_label="Politiques SSH")
            return payload.model_dump(exclude={"session_password", "version_token"})

        try:
            api.logs.ssh_policies(update=update)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True}

    @terminal_routes.put("/devices/{device_type}/{device_id}/ssh-personal")
    def update_personal_ssh(device_type: str, device_id: str, payload: SSHPersonalUpdate,
                            api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.ssh_personal import new_key

        terminal_context(api, session, device_type, device_id)
        require_ssh_privileges(api, session)
        verify_credential_session(api, session, payload)

        def update(current):
            _assert_version_token(expected=_stable_version_token(current), received=payload.version_token,
                                  resource_label="SSH")
            return dict(roles=payload.roles, denied_roles=payload.denied_roles, prepare=payload.prepare,
                        transfer_primary=payload.transfer_primary,
                        create=lambda: new_key(device_id, "itops-enroll"))

        try:
            api.logs.terminal_config(dtype=device_type, device_id=device_id, update=update, personal=True)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True}

    def withdrawal_context(api, session, device_type, device_id):
        require_ssh_privileges(api, session)
        service = terminal_context(api, session, device_type, device_id, setup=True)
        required = {"ssh_manage_keys", "ssh_verify_hosts", "credentials_manage", "ssh_manage_privileges",
                    "ssh_connect", "ssh_elevate", "ssh_deploy_keys"}
        grants = api.logs.subject_module_grants(subject=session.subject, module_code="network_equipment")
        if service is None or not any(required.issubset(rights) for rights in grants.values()):
            raise HTTPException(403, "Administration SSH complète requise.")
        return service, dict(dtype=device_type, device_id=device_id)

    @terminal_routes.get("/devices/{device_type}/{device_id}/ssh-withdrawal")
    def preview_withdrawal(device_type: str, device_id: str, api: ApiServices = Depends(get_services),
                           session=Depends(require_session)):
        from monitoring.services.ssh_withdrawal import preview
        service, target = withdrawal_context(api, session, device_type, device_id)
        try:
            return preview(api.logs.ssh_withdrawal(target), service, target, _stable_version_token)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @terminal_routes.post("/devices/{device_type}/{device_id}/ssh-withdrawal")
    async def withdraw_ssh(device_type: str, device_id: str, payload: SSHWithdrawal,
                           api: ApiServices = Depends(get_services), session=Depends(require_session)):
        import asyncssh
        from monitoring.services.ssh_withdrawal import withdraw
        service, target = await asyncio.to_thread(withdrawal_context, api, session, device_type, device_id)
        await asyncio.to_thread(verify_credential_session, api, session, payload)
        try:
            report = await withdraw(api.logs, service, target, payload, _stable_version_token,
                                    _assert_version_token, app.state.ssh_broker)
        except asyncssh.HostKeyNotVerifiable as exc:
            raise HTTPException(409, "Empreinte SSH non reconnue. Retrait suspendu.") from exc
        except (asyncssh.Error, OSError, RuntimeError) as exc:
            raise HTTPException(409, "Retrait incomplet. Vérifiez le serveur, le coffre et les accès de préparation puis reprenez le retrait.") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True, "report": report}

    @terminal_routes.get("/ssh/prerequisites/sudo-builder")
    def ssh_sudo_builder(api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from scripts.linux import prepare_sudo_bundle

        require_ssh_privileges(api, session)
        return {"source": Path(prepare_sudo_bundle.__file__).read_text(encoding="utf-8")}

    @terminal_routes.post("/devices/{device_type}/{device_id}/ssh-prerequisites")
    async def upload_ssh_prerequisite(device_type: str, device_id: str, request: Request,
                                      api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.ssh_offline import MAX_UPLOAD, import_bundle

        def authorize():
            require_ssh_privileges(api, session)
            if terminal_context(api, session, device_type, device_id, setup=True) is None:
                raise HTTPException(403, "Import interdit.")
            binding = api.logs.resolve_ssh_binding(subject=session.subject, dtype=device_type, device_id=device_id)
            if binding.method != "personal" or not binding.can_elevate:
                raise PermissionError

        try:
            await asyncio.to_thread(authorize)
            if request.headers.get("content-type") != "application/zip":
                raise HTTPException(415, "Archive ZIP requise.")
            data = bytearray()
            async for chunk in request.stream():
                if len(data) + len(chunk) > MAX_UPLOAD:
                    raise HTTPException(413, "Lot limité à 32 Mio.")
                data.extend(chunk)
            return await asyncio.to_thread(import_bundle, data)
        except PermissionError:
            raise HTTPException(403, "Import interdit.") from None
        except (ValueError, KeyError, OSError):
            raise HTTPException(422, "Lot sudo invalide, expiré ou non enregistrable. Vérifiez le catalogue.") from None

    @terminal_routes.post("/devices/{device_type}/{device_id}/terminal-setup")
    def prepare_ssh_terminal(device_type: str, device_id: str, payload: SSHSetupRequest,
                             api: ApiServices = Depends(get_services), session=Depends(require_session)):
        import asyncssh
        from monitoring.services.ssh_setup import prepare

        service = terminal_context(api, session, device_type, device_id, setup=True)
        if service is None:
            if payload.enrollment == "install":
                raise HTTPException(403, "Installation SSH interdite.")
            return {"step": "ready"}
        if payload.enrollment:
            require_ssh_privileges(api, session)
            if payload.enrollment == "install":
                verify_credential_session(api, session, payload)
        try:
            return prepare(api.logs, service, session.subject, dict(dtype=device_type, device_id=device_id),
                           payload, _stable_version_token, _assert_version_token)
        except PermissionError as exc:
            raise HTTPException(403, "Accès SSH refusé ou désactivé. Demandez à un administrateur de vérifier le droit de connexion de votre rôle et les politiques d’accès SSH de cet équipement.") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except asyncssh.HostKeyNotVerifiable as exc:
            raise HTTPException(409, "Connexion bloquée. Faites vérifier l’empreinte sur la console du serveur avant toute modification dans le coffre.") from exc
        except (asyncssh.Error, OSError) as exc:
            raise HTTPException(422, "Connexion SSH impossible. Vérifiez l’adresse et le port dans la fiche de l’équipement, puis le compte et sa clé dans Coffre de secrets → Comptes et clés SSH.") from exc

    @terminal_routes.get("/ssh/accounts")
    def ssh_accounts(api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.ssh_accounts import describe
        if not can_configure_terminal(api, session):
            raise HTTPException(403, "Gestion SSH interdite.")
        return describe(api.logs.ssh_inventory(), api.model._device_service, _stable_version_token)

    @terminal_routes.post("/devices/{device_type}/{device_id}/ssh-accounts")
    def change_ssh_account(device_type: str, device_id: str, payload: SSHAccountChange,
                           api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.ssh_accounts import manage_account
        service = terminal_context(api, session, device_type, device_id)
        if api.logs.terminal_config(dtype=device_type, device_id=device_id).get("withdrawal"):
            raise HTTPException(409, "Retrait SSH en cours ou terminé.")
        if payload.action in ("activate", "deploy", "check_removed") and not api.logs.subject_has_module_permission(
            subject=session.subject, module_code="network_equipment", permission="ssh_deploy_keys"
        ):
            raise HTTPException(403, "Droit de deploiement SSH requis.")
        verify_credential_session(api, session, payload)
        try:
            manage_account(api.logs, service, dict(dtype=device_type, device_id=device_id),
                           payload, _stable_version_token, _assert_version_token)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"ok": True}

    @terminal_routes.get("/devices/{device_type}/{device_id}/terminal-config")
    def read_terminal_config(device_type: str, device_id: str,
                             api: ApiServices = Depends(get_services), session=Depends(require_session)):
        terminal_context(api, session, device_type, device_id)
        try:
            config = api.logs.terminal_config(dtype=device_type, device_id=device_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        import asyncssh
        pinned = asyncssh.import_public_key(config["approved_key"]).get_fingerprint() if config.get("approved_key") else ""
        return {**config, "pinned_fingerprint": pinned, "version_token": _stable_version_token(config)}

    @terminal_routes.put("/devices/{device_type}/{device_id}/terminal-config")
    def update_terminal_config(device_type: str, device_id: str, payload: TerminalConfigUpdate,
                               api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.ssh_terminal import validate_terminal_config

        service = terminal_context(api, session, device_type, device_id)
        target = dict(dtype=device_type, device_id=device_id)
        try:
            verify_credential_session(api, session, payload)
            values = validate_terminal_config(
                payload.model_dump(exclude={"session_password", "version_token"}),
                service.get_access_credentials(**target, access="ssh"),
            )

            def checked_update(current):
                _assert_version_token(expected=_stable_version_token(current), received=payload.version_token,
                                      resource_label="SSH")
                return values

            api.logs.terminal_config(**target, update=checked_update)
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    app.include_router(terminal_routes)

    @app.get("/devices/{device_type}/{device_id}/access-credentials")
    def list_device_access_credentials(device_type: str, device_id: str, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        require_inventory_permission(api=api, session=session, permission="credentials_view")
        _row, _fields, _actions, service = _access_credential_context(api, device_type, device_id)
        from monitoring.services.ssh_policies import protected_access
        restricted = _restricted_device_secrets(api, session)
        result = []
        for access in ("web", "ssh", "remote_desktop"):
            if protected_access(restricted, device_id, access):
                result.append(dict(access=access, login="", has_password=False, protected=True))
                continue
            values = service.get_access_credentials(dtype=device_type, device_id=device_id, access=access)
            result.append({"access": access, "login": values["login"], "has_password": bool(values["password"])})
        try:
            require_inventory_permission(api=api, session=session, permission="credentials_manage")
            can_manage = True
        except HTTPException:
            can_manage = False
        configure = can_manage and can_configure_terminal(api, session)
        additional = []
        if configure:
            from monitoring.services.ssh_accounts import describe
            accounts = api.logs.ssh_inventory(dtype=device_type, device_id=device_id)
            for account in describe(accounts, service, _stable_version_token):
                if account["slot"] != "access-ssh":
                    additional.append({key: account[key] for key in ("account_id", "login", "version_token", "method")})
        return {"items": result, "can_manage": can_manage, "can_configure_ssh": configure,
                "can_manage_privileges": configure and api.logs.subject_has_module_permission(
                    subject=session.subject, module_code="network_equipment", permission="ssh_manage_privileges"),
                "ssh_accounts": additional,
                "has_legacy_credentials": bool(_row.get("device_login") or _row.get("device_password"))}

    @app.put("/devices/{device_type}/{device_id}/access-credentials/{access}")
    def update_device_access_credentials(device_type: str, device_id: str, access: str, payload: DeviceAccessCredentialUpdate, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        require_inventory_permission(api=api, session=session, permission="credentials_manage")
        row, fields, actions, service = _access_credential_context(api, device_type, device_id)
        _require_device_access_active(access, row, fields, actions)
        _require_access_secret(api, session, device_id, access)
        try:
            service.set_access_credentials(dtype=device_type, device_id=device_id, access=access, login=payload.login, password=payload.password)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"ok": True}

    @app.post("/devices/{device_type}/{device_id}/access-credentials/{access}/reveal", response_model=DeviceCredentialRevealResponse)
    def reveal_device_access_credentials(device_type: str, device_id: str, access: str, payload: DeviceCredentialRevealRequest, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        require_inventory_permission(api=api, session=session, permission="credentials_view")
        _row, _fields, _actions, service = _access_credential_context(api, device_type, device_id)
        _require_access_secret(api, session, device_id, access)
        verify_credential_session(api, session, payload)
        try:
            values = service.get_access_credentials(dtype=device_type, device_id=device_id, access=access)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not values["password"]:
            raise HTTPException(status_code=404, detail="Aucun mot de passe enregistré.")
        return DeviceCredentialRevealResponse(device_login=values["login"], device_password=values["password"])

    @app.post("/devices/{device_type}/{device_id}/access-credentials/{access}/copy-legacy")
    def copy_legacy_device_credentials(device_type: str, device_id: str, access: str, payload: DeviceCredentialRevealRequest, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        require_inventory_permission(api=api, session=session, permission="credentials_manage")
        require_inventory_permission(api=api, session=session, permission="credentials_view")
        row, fields, actions, service = _access_credential_context(api, device_type, device_id)
        verify_credential_session(api, session, payload)
        _require_device_access_active(access, row, fields, actions)
        _require_access_secret(api, session, device_id, access)
        try:
            existing = service.get_access_credentials(dtype=device_type, device_id=device_id, access=access)
            if existing["login"] or existing["password"]:
                raise HTTPException(status_code=409, detail="Cet accès possède déjà des identifiants.")
            login, password = str(row.get("device_login") or ""), str(row.get("device_password") or "")
            if not login and not password:
                raise HTTPException(status_code=404, detail="Aucun identifiant existant à reprendre.")
            service.set_access_credentials(dtype=device_type, device_id=device_id, access=access, login=login, password=password)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"ok": True}

    @app.get("/devices/{device_type}/{device_id}/remote-desktop/shortcut", include_in_schema=False)
    def download_remote_desktop_shortcut(
        device_type: str,
        device_id: str,
        token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
    ) -> Response:
        _require_inventory_query_session(token=token, api=api)
        normalized_type = str(device_type or "").strip().lower()
        target_id = str(device_id or "").strip()
        device_row = api.model.get_device_row(normalized_type, target_id)
        if device_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable.")
        ip = str(device_row.get("ip") or "").strip()
        if not ip:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="IP manquante pour la connexion Remote Desktop.")
        name = str(device_row.get("name") or "").strip()
        payload = _build_rdp_shortcut_content(device_name=name, device_ip=ip)
        filename = _build_rdp_shortcut_filename(device_name=name, device_ip=ip)
        return Response(
            content=payload,
            media_type="application/x-rdp",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/devices/import/preview", response_model=DeviceImportPreviewResponse)
    def preview_devices_import(
        payload: DeviceImportRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceImportPreviewResponse:
        require_inventory_permission(api=api, session=session, permission="import")
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        allowed_types = {str(code or "").strip().lower() for code in dict(api.model.type_definitions or {}).keys()}
        selected_sheet_name = ""
        available_sheets: list[str] = []
        try:
            selected_sheet_name, available_sheets = resolve_tabular_sheet_selection(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=str(payload.sheet_name or ""),
            )
            parsed = parse_tabular_file_with_metadata(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=selected_sheet_name,
                header_mode=str(payload.header_mode or ""),
                header_row_number=int(payload.header_row_number or 1),
            )
            source_headers = parsed.headers
            source_rows = parsed.rows
            rows, detected_rows, detected_columns, issues = infer_devices_from_rows(
                headers=source_headers,
                raw_rows=source_rows,
                default_device_type=str(payload.default_device_type or ""),
                allowed_device_types=allowed_types,
                column_mappings=list(payload.column_mappings or []),
                fail_on_empty=False,
            )
            effective_mapping = resolve_effective_column_mapping(
                headers=source_headers,
                column_mappings=list(payload.column_mappings or []),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse du fichier impossible: {exc}") from exc
        return DeviceImportPreviewResponse(
            rows=_sanitize_device_import_preview_rows(rows),
            detected_rows=int(detected_rows),
            detected_columns=int(detected_columns),
            issues=[str(item or "") for item in list(issues or []) if str(item or "").strip()],
            source_headers=[str(item or "") for item in list(source_headers or [])],
            source_rows_preview=[
                [str(value or "") for value in list(row or [])]
                for row in list(parsed.source_rows or [])[:12]
            ],
            available_sheets=[str(item or "") for item in list(available_sheets or []) if str(item or "").strip()],
            selected_sheet_name=str(selected_sheet_name or ""),
            detected_header_row_number=int(parsed.detected_header_row_number or 1),
            effective_header_mode=str(parsed.effective_header_mode or "auto"),
            effective_mapping=effective_mapping,
        )

    @app.post("/devices/import/apply", response_model=DeviceImportApplyResponse)
    def apply_devices_import(
        payload: DeviceImportRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceImportApplyResponse:
        require_inventory_permission(api=api, session=session, permission="import")
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        allowed_types = {str(code or "").strip().lower() for code in dict(api.model.type_definitions or {}).keys()}
        selected_sheet_name = ""
        try:
            selected_sheet_name, _available_sheets = resolve_tabular_sheet_selection(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=str(payload.sheet_name or ""),
            )
            parsed = parse_tabular_file_with_metadata(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=selected_sheet_name,
                header_mode=str(payload.header_mode or ""),
                header_row_number=int(payload.header_row_number or 1),
            )
            rows, detected_rows, _detected_columns, parser_issues = infer_devices_from_rows(
                headers=parsed.headers,
                raw_rows=parsed.rows,
                default_device_type=str(payload.default_device_type or ""),
                allowed_device_types=allowed_types,
                column_mappings=list(payload.column_mappings or []),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse du fichier impossible: {exc}") from exc

        upsert_existing = bool(payload.upsert_existing)
        credential_mode = normalize_credential_import_mode(payload.credential_mode)
        if credential_mode != "ignore" and any(
            "device_login" in row or "device_password" in row for row in rows
        ):
            require_inventory_permission(api=api, session=session, permission="credentials_manage")
        created = 0
        updated = 0
        skipped = len(list(parser_issues or []))
        issues = [str(item or "") for item in list(parser_issues or []) if str(item or "").strip()]

        existing_by_type_ip: dict[tuple[str, str], dict] = {}
        for row in list(api.model.list_devices() or []):
            type_code = str(row.get("device_type") or row.get("type") or "").strip().lower()
            ip = str(row.get("ip") or "").strip()
            if type_code and ip:
                existing_by_type_ip[(type_code, ip)] = dict(row)

        schema_cache: dict[str, tuple[list[dict], list[dict]]] = {}
        for row in rows:
            device_type = str(row.get("device_type") or "").strip().lower()
            name = str(row.get("name") or "").strip()
            ip = str(row.get("ip") or "").strip()
            if not device_type or not ip:
                skipped += 1
                issues.append("Ligne ignoree: type ou IP manquant.")
                continue
            if device_type not in allowed_types:
                skipped += 1
                issues.append(f"Type inconnu ignore: {device_type}.")
                continue

            if device_type not in schema_cache:
                schema_cache[device_type] = api.device_types.load_schema(device_type)
            fields, actions = schema_cache[device_type]
            custom_data = dict(row.get("custom_data") or {})
            if custom_data:
                standard_keys = {
                    "name",
                    "ip",
                    "description",
                    "id_Teamviewer",
                    "type",
                    "device_subtype",
                    "action_double_click",
                    "web_url",
                    "ssh_user",
                    "device_login",
                    "device_password",
                    "config_saved",
                    "notify",
                }
                allowed_custom_keys = {
                    str(field.get("field_key") or "").strip().lower()
                    for field in list(fields or [])
                    if isinstance(field, dict)
                    and str(field.get("field_key") or "").strip()
                    and str(field.get("field_key") or "").strip().lower() not in standard_keys
                }
                filtered_custom_data = {
                    key: value
                    for key, value in custom_data.items()
                    if str(key or "").strip().lower() in allowed_custom_keys
                }
                ignored_custom_keys = sorted(
                    str(key or "").strip()
                    for key in custom_data.keys()
                    if str(key or "").strip().lower() not in allowed_custom_keys
                )
                if ignored_custom_keys:
                    issues.append(
                        f"{name or ip}: champ(s) ignore(s) car absents du type {device_type}: {', '.join(ignored_custom_keys)}."
                    )
                row["custom_data"] = filtered_custom_data
                custom_data = filtered_custom_data
            credentials_enabled = _device_schema_supports_credentials(fields)
            try:
                validate_action_double_click(
                    fields=fields,
                    actions=actions,
                    device_subtype=str(row.get("device_subtype") or ""),
                    action_double_click=str(row.get("action_double_click") or ""),
                )
            except ValueError as exc:
                skipped += 1
                issues.append(f"{name} ({ip}): {exc}")
                continue

            imported_login_present = "device_login" in row
            imported_password_present = "device_password" in row
            imported_login_value = str(row.get("device_login") or "") if imported_login_present else ""
            imported_password_value = str(row.get("device_password") or "") if imported_password_present else ""
            if not credentials_enabled and (imported_login_value.strip() or imported_password_value.strip()):
                issues.append(
                    f"{name} ({ip}): identifiants importes ignores (gestion des identifiants desactivee pour ce type)."
                )

            access = default_device_access(fields=fields, actions=actions, row=row)
            if not access and device_type == "switch":
                access = "web"
            if credentials_enabled and (imported_login_value or imported_password_value) and access not in ("web", "ssh", "remote_desktop"):
                skipped += 1
                issues.append(f"{name or ip}: aucun accès par défaut compatible avec les identifiants importés.")
                continue
            existing = existing_by_type_ip.get((device_type, ip))
            if existing is not None:
                if not name:
                    name = str(existing.get("name") or "").strip()
                if not upsert_existing:
                    skipped += 1
                    issues.append(f"{name} ({ip}): equipement deja present, ignore.")
                    continue
                resolved_credentials = resolve_credential_import_values(
                    mode=credential_mode,
                    operation="update",
                    login_present=imported_login_present and credentials_enabled,
                    login_value=imported_login_value,
                    password_present=imported_password_present and credentials_enabled,
                    password_value=imported_password_value,
                )
                try:
                    ok = api.model.update_device(
                        device_type=device_type,
                        device_id=str(existing.get("id") or ""),
                        new_name=name,
                        new_ip=ip,
                        new_description=str(row.get("description") or ""),
                        id_Teamviewer=str(row.get("id_Teamviewer") or ""),
                        device_subtype=str(row.get("device_subtype") or ""),
                        action_double_click=str(row.get("action_double_click") or ""),
                        web_url=str(row.get("web_url") or ""),
                        ssh_user=str(row.get("ssh_user") or ""),
                        device_login=None,
                        device_password=None,
                        custom_data=custom_data,
                        notify=bool(row.get("notify", True)),
                    )
                except Exception as exc:
                    log_with_timestamp(f"Import equipement: mise a jour impossible pour {device_type}/{ip}: {exc}", level="WARNING")
                    skipped += 1
                    issues.append(_format_device_import_row_error(name=name, ip=ip, exc=exc))
                    continue
                if ok and access in ("web", "ssh", "remote_desktop") and (resolved_credentials.login is not None or resolved_credentials.password is not None):
                    try:
                        api.model._device_service.set_access_credentials(dtype=device_type, device_id=str(existing.get("id") or ""), access=access, login=resolved_credentials.login, password=resolved_credentials.password)
                    except Exception:
                        skipped += 1
                        issues.append(f"{name or ip}: fiche mise à jour, mais enregistrement des identifiants impossible.")
                        continue
                if ok:
                    updated += 1
                else:
                    skipped += 1
                    issues.append(f"{name or ip} ({ip}): mise a jour impossible.")
                continue

            if not name:
                skipped += 1
                issues.append(f"{ip}: creation impossible, nom manquant.")
                continue

            resolved_credentials = resolve_credential_import_values(
                mode=credential_mode,
                operation="create",
                login_present=imported_login_present and credentials_enabled,
                login_value=imported_login_value,
                password_present=imported_password_present and credentials_enabled,
                password_value=imported_password_value,
            )
            try:
                created_id = api.model.add_device(
                    device_type=device_type,
                    name=name,
                    ip=ip,
                    description=str(row.get("description") or ""),
                    id_Teamviewer=str(row.get("id_Teamviewer") or ""),
                    device_subtype=str(row.get("device_subtype") or ""),
                    action_double_click=str(row.get("action_double_click") or ""),
                    web_url=str(row.get("web_url") or ""),
                    ssh_user=str(row.get("ssh_user") or ""),
                    device_login=None,
                    device_password=None,
                    custom_data=custom_data,
                    notify=bool(row.get("notify", True)),
                )
            except Exception as exc:
                log_with_timestamp(f"Import equipement: creation impossible pour {device_type}/{ip}: {exc}", level="WARNING")
                skipped += 1
                issues.append(_format_device_import_row_error(name=name, ip=ip, exc=exc))
                continue
            if created_id is None:
                skipped += 1
                issues.append(f"{name} ({ip}): creation ignoree (IP deja utilisee).")
                continue
            if access in ("web", "ssh", "remote_desktop") and (resolved_credentials.login is not None or resolved_credentials.password is not None):
                try:
                    api.model._device_service.set_access_credentials(dtype=device_type, device_id=str(created_id), access=access, login=resolved_credentials.login, password=resolved_credentials.password)
                except Exception:
                    skipped += 1
                    issues.append(f"{name or ip}: fiche créée, mais enregistrement des identifiants impossible.")
                    continue
            created += 1
            existing_by_type_ip[(device_type, ip)] = {
                "id": str(created_id),
                "device_type": device_type,
                "ip": ip,
            }

        return DeviceImportApplyResponse(
            processed=int(detected_rows),
            created=int(created),
            updated=int(updated),
            skipped=int(skipped),
            issues=issues,
        )

    @app.api_route(
        "/devices/{device_type}/{device_id}/web-ui",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
        include_in_schema=False,
    )
    @app.api_route(
        "/devices/{device_type}/{device_id}/web-ui/{proxy_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
        include_in_schema=False,
    )
    async def proxy_device_web_ui(
        request: Request,
        device_type: str,
        device_id: str,
        proxy_path: str = "",
        token: Optional[str] = Query(default=None),
        authorization: Optional[str] = Header(default=None),
        api: ApiServices = Depends(get_services),
    ) -> Response:
        cookie_token = request.cookies.get(_SWITCH_PROXY_TOKEN_COOKIE)
        session = _resolve_switch_proxy_session(
            api=api,
            authorization=authorization,
            token=token,
            cookie_token=cookie_token,
        )
        session_token_cookie_value = _switch_proxy_session_cookie_value(session)
        requested_device_locator = str(device_id or "").strip()
        known_devices = list(api.model.list_devices(device_type=device_type) or [])
        device = _resolve_switch_proxy_device_row(devices=known_devices, device_locator=requested_device_locator)
        if device is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipement introuvable.")

        if not requested_device_locator:
            requested_device_locator = str(device.get("id") or "").strip()
        base = _resolve_switch_base_url(device)
        base_candidates = _build_switch_base_fallback_chain(base)
        active_base = base_candidates[0]
        proxy_prefix = (
            f"/devices/{urllib.parse.quote(str(device_type), safe='')}/"
            f"{urllib.parse.quote(str(requested_device_locator), safe='')}/web-ui"
        )
        raw_query = bytes(request.scope.get("query_string") or b"").decode("latin-1", errors="ignore")
        upstream_query = _strip_proxy_token_from_query(
            raw_query,
            auth_token=str(getattr(session, "token", "") or ""),
        )
        target_url = _build_switch_target_url(
            base=active_base,
            proxy_path=proxy_path,
            query_string=upstream_query,
        )
        resolved_device_id = str(device.get("id") or "").strip()
        device_gate_key = (
            f"{str(device_type or '').strip().lower()}:"
            f"{resolved_device_id.lower()}:"
            f"{str(active_base.netloc or '').strip().lower()}"
        )
        device_semaphore = _get_switch_proxy_device_semaphore(device_gate_key)

        method = str(request.method or "GET").upper()
        body = await request.body()
        forward_body = body if method not in {"GET", "HEAD"} else None
        proxy_cookie_secure = str(request.url.scheme or "").lower() == "https"

        upstream: httpx.Response | None = None
        last_request_error: httpx.RequestError | None = None
        resolved_proxy_path = str(proxy_path or "").strip().lstrip("/")
        shared_proxy_client = _get_switch_proxy_http_client()
        download_retry_diagnostics: list[str] = []
        async with device_semaphore:
            for candidate_index, candidate_base in enumerate(base_candidates):
                active_base = candidate_base
                target_url = _build_switch_target_url(
                    base=active_base,
                    proxy_path=proxy_path,
                    query_string=upstream_query,
                )
                request_headers = _build_switch_proxy_request_headers(
                    request=request,
                    base=active_base,
                    target_url=target_url,
                    proxy_prefix=proxy_prefix,
                )
                is_last_candidate = candidate_index + 1 >= len(base_candidates)
                max_attempts = 3 if method in {"GET", "HEAD", "OPTIONS"} else 1
                if not is_last_candidate:
                    max_attempts = 1
                for attempt in range(max_attempts):
                    try:
                        upstream = await _send_switch_proxy_request(
                            client=shared_proxy_client,
                            method=method,
                            target_url=target_url,
                            headers=request_headers,
                            content=forward_body,
                        )
                        break
                    except httpx.RequestError as exc:
                        last_request_error = exc
                        if (
                            method == "GET"
                            and "http_download" in str(resolved_proxy_path or "").strip().lower()
                            and _is_switch_proxy_multiple_transfer_encoding_error(exc)
                        ):
                            raw_upstream = await _open_switch_proxy_lenient_raw_response_async(
                                method=method,
                                target_url=target_url,
                                headers=request_headers,
                                content=forward_body,
                            )
                            if (
                                int(raw_upstream.status_code) == status.HTTP_200_OK
                                and _is_switch_proxy_attachment_response(httpx.Headers(raw_upstream.headers))
                            ):
                                image_download_started_at = time.time()

                                def _iter_switch_proxy_download_body():
                                    completed = False
                                    try:
                                        for chunk in raw_upstream.iter_body():
                                            yield chunk
                                        completed = True
                                    finally:
                                        if completed:
                                            _mark_switch_proxy_download_completed(device_gate_key)

                                streaming_response = StreamingResponse(
                                    _iter_switch_proxy_download_body(),
                                    status_code=int(raw_upstream.status_code),
                                )
                                for header_name, header_value in raw_upstream.headers:
                                    lowered = str(header_name or "").strip().lower()
                                    if lowered in _SWITCH_PROXY_HOP_BY_HOP_HEADERS or lowered in {"content-length", "content-encoding"}:
                                        continue
                                    streaming_response.headers.append(str(header_name), str(header_value or ""))
                                normalized_content_type = _normalize_switch_proxy_response_content_type(
                                    content_type=str(streaming_response.headers.get("content-type") or ""),
                                    proxy_path=str(resolved_proxy_path or "").strip().lower(),
                                )
                                if normalized_content_type:
                                    streaming_response.headers["content-type"] = normalized_content_type
                                _set_switch_proxy_session_cookies(
                                    streaming_response,
                                    proxy_prefix=proxy_prefix,
                                    session_token_cookie_value=session_token_cookie_value,
                                    secure=proxy_cookie_secure,
                                )
                                _set_switch_proxy_image_download_started_cookie(
                                    streaming_response,
                                    proxy_prefix=proxy_prefix,
                                    secure=proxy_cookie_secure,
                                    started_at=image_download_started_at,
                                )
                                return streaming_response
                            upstream = httpx.Response(
                                status_code=int(raw_upstream.status_code),
                                headers=raw_upstream.headers,
                                content=raw_upstream.read_body(),
                                request=httpx.Request(method, target_url),
                            )
                            break
                        if attempt + 1 >= max_attempts:
                            break
                        await asyncio.sleep(0.2 * float(attempt + 1))
                if upstream is not None:
                    upgrade_base = _resolve_switch_proxy_https_upgrade_base(
                        upstream=upstream,
                        base=active_base,
                    )
                    if upgrade_base is not None:
                        upgrade_target_url = _build_switch_target_url(
                            base=upgrade_base,
                            proxy_path=proxy_path,
                            query_string=upstream_query,
                        )
                        upgrade_headers = _build_switch_proxy_request_headers(
                            request=request,
                            base=upgrade_base,
                            target_url=upgrade_target_url,
                            proxy_prefix=proxy_prefix,
                        )
                        try:
                            upgraded = await _send_switch_proxy_request(
                                client=shared_proxy_client,
                                method=method,
                                target_url=upgrade_target_url,
                                headers=upgrade_headers,
                                content=forward_body,
                            )
                        except httpx.RequestError:
                            pass
                        else:
                            upstream = upgraded
                            active_base = upgrade_base
                            target_url = upgrade_target_url
                    break
            if upstream is None:
                is_failed_load_status_request = method == "GET" and _is_switch_proxy_load_status_query(upstream_query)
                is_failed_load_status_delete_request = _is_switch_proxy_load_status_delete_request(
                    method=method,
                    query=upstream_query,
                    body=body,
                )
                has_image_started_cookie = bool(str(request.cookies.get(_SWITCH_PROXY_IMAGE_DOWNLOAD_STARTED_COOKIE) or "").strip())
                has_recent_download_or_marker = _has_recent_switch_proxy_download(device_gate_key) or has_image_started_cookie
                if (is_failed_load_status_request or is_failed_load_status_delete_request) and has_recent_download_or_marker:
                    image_download_started_at = _resolve_switch_proxy_image_download_started_at(request)
                    image_download_completion_due = (
                        _has_recent_switch_proxy_download(device_gate_key)
                        or _is_switch_proxy_image_download_completion_due(image_download_started_at)
                    )
                    response_body = (
                        _build_switch_proxy_successful_load_status_delete_body()
                        if is_failed_load_status_delete_request
                        else _build_switch_proxy_successful_load_status_body(completed=image_download_completion_due)
                    )
                    response = Response(content=response_body, status_code=status.HTTP_200_OK, media_type="text/xml")
                    _set_switch_proxy_load_status_headers(
                        response,
                        upstream_state="request-error-delete" if is_failed_load_status_delete_request else "request-error",
                        rewritten=True,
                        recent_download=True,
                        started_at=image_download_started_at,
                        completion_due=image_download_completion_due,
                    )
                    _set_switch_proxy_session_cookies(
                        response,
                        proxy_prefix=proxy_prefix,
                        session_token_cookie_value=session_token_cookie_value,
                        secure=proxy_cookie_secure,
                    )
                    _sync_switch_proxy_image_download_started_cookie(
                        response,
                        proxy_prefix=proxy_prefix,
                        secure=proxy_cookie_secure,
                        started_at=image_download_started_at,
                        completed=image_download_completion_due or is_failed_load_status_delete_request,
                    )
                    return response
                detail = _format_switch_proxy_request_error(last_request_error or httpx.RequestError("unknown error"))
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Switch inacessible via proxy: {detail}",
                ) from last_request_error

            if (
                method == "GET"
                and "http_download" in str(resolved_proxy_path or "").strip().lower()
                and _is_switch_proxy_login_redirect(upstream)
            ):
                retry_bases = [active_base] + [
                    candidate
                    for candidate in base_candidates
                    if urllib.parse.urlunsplit(candidate) != urllib.parse.urlunsplit(active_base)
                ]
                retry_queries = [upstream_query] + _build_switch_proxy_download_retry_queries(upstream_query)
                retry_done = False
                for retry_base in retry_bases:
                    for retry_query in retry_queries:
                        retry_diagnostic = f"base={retry_base.scheme}://{retry_base.netloc};query={retry_query}"
                        retry_target_url = _build_switch_target_url(
                            base=retry_base,
                            proxy_path=resolved_proxy_path,
                            query_string=retry_query,
                        )
                        retry_headers = _build_switch_proxy_request_headers(
                            request=request,
                            base=retry_base,
                            target_url=retry_target_url,
                            proxy_prefix=proxy_prefix,
                        )
                        try:
                            retry_upstream = await _send_switch_proxy_request(
                                client=shared_proxy_client,
                                method=method,
                                target_url=retry_target_url,
                                headers=retry_headers,
                            )
                            retry_diagnostic = (
                                f"{retry_diagnostic};status={int(retry_upstream.status_code)};"
                                f"location={str(retry_upstream.headers.get('location') or '').strip()}"
                            )
                            download_retry_diagnostics.append(retry_diagnostic)
                            if not _is_switch_proxy_login_redirect(retry_upstream):
                                upstream = retry_upstream
                                target_url = retry_target_url
                                upstream_query = retry_query
                                active_base = retry_base
                                retry_done = True
                                break
                        except httpx.RequestError as exc:
                            retry_diagnostic = f"{retry_diagnostic};error={exc.__class__.__name__}:{str(exc)}"
                            if _is_switch_proxy_multiple_transfer_encoding_error(exc):
                                try:
                                    retry_upstream = await _request_switch_proxy_lenient(
                                        method=method,
                                        target_url=retry_target_url,
                                        headers=retry_headers,
                                    )
                                    retry_diagnostic = (
                                        f"{retry_diagnostic};lenient_status={int(retry_upstream.status_code)};"
                                        f"lenient_location={str(retry_upstream.headers.get('location') or '').strip()}"
                                    )
                                    download_retry_diagnostics.append(retry_diagnostic)
                                    if not _is_switch_proxy_login_redirect(retry_upstream):
                                        upstream = retry_upstream
                                        target_url = retry_target_url
                                        upstream_query = retry_query
                                        active_base = retry_base
                                        retry_done = True
                                        break
                                except httpx.RequestError:
                                    download_retry_diagnostics.append(retry_diagnostic)
                                    pass
                            else:
                                download_retry_diagnostics.append(retry_diagnostic)
                            continue
                    if retry_done:
                        break

            if method == "GET" and int(upstream.status_code) == 404:
                for fallback_proxy_path in _build_switch_proxy_fallback_paths(resolved_proxy_path):
                    fallback_target_url = _build_switch_target_url(
                        base=active_base,
                        proxy_path=fallback_proxy_path,
                        query_string=upstream_query,
                    )
                    fallback_headers = _build_switch_proxy_request_headers(
                        request=request,
                        base=active_base,
                        target_url=fallback_target_url,
                        proxy_prefix=proxy_prefix,
                    )
                    try:
                        fallback_upstream = await _send_switch_proxy_request(
                            client=shared_proxy_client,
                            method=method,
                            target_url=fallback_target_url,
                            headers=fallback_headers,
                        )
                        if int(fallback_upstream.status_code) != 404:
                            upstream = fallback_upstream
                            target_url = fallback_target_url
                            resolved_proxy_path = fallback_proxy_path
                            break
                    except httpx.RequestError:
                        continue

        proxy_path_lower = str(resolved_proxy_path or "").strip().lower()
        if method == "GET" and (proxy_path_lower == "wcn/logout" or proxy_path_lower.endswith("/wcn/logout")):
            response = RedirectResponse(
                url=f"{proxy_prefix}/web/device/login?lang=0",
                status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            )
            response.headers.setdefault("Cache-Control", "no-store")
            _set_switch_proxy_session_cookies(
                response,
                proxy_prefix=proxy_prefix,
                session_token_cookie_value=session_token_cookie_value,
                secure=proxy_cookie_secure,
            )
            return response

        response_body = b"" if method == "HEAD" else bytes(upstream.content or b"")
        content_type = str(upstream.headers.get("content-type") or "").strip().lower()
        is_attachment = _is_switch_proxy_attachment_response(upstream.headers)
        is_load_status_request = method == "GET" and _is_switch_proxy_load_status_query(upstream_query)
        load_status_upstream_state = ""
        load_status_rewritten = False
        image_download_started_at: float | None = None
        image_download_completion_due = False
        image_download_cookie_needed = False
        if method != "HEAD" and not is_attachment and _is_switch_proxy_html_response(content_type=content_type, proxy_path=proxy_path_lower):
            response_body = _rewrite_switch_proxy_html(
                body=response_body,
                proxy_prefix=proxy_prefix,
                base=active_base,
                proxy_path=resolved_proxy_path,
            )
        elif method != "HEAD" and not is_attachment and ("javascript" in content_type or proxy_path_lower.endswith(".js")):
            response_body = _rewrite_switch_proxy_javascript(body=response_body, proxy_prefix=proxy_prefix, base=active_base)
        elif method != "HEAD" and not is_attachment and ("xml" in content_type or proxy_path_lower.endswith(".xml") or proxy_path_lower.endswith("/web/login")):
            response_body = _rewrite_switch_proxy_xml(
                body=response_body,
                proxy_prefix=proxy_prefix,
                client_scheme=str(request.url.scheme or ""),
            )
            if is_load_status_request:
                load_status_upstream_state = _classify_switch_proxy_load_status(response_body)
            if (
                is_load_status_request
                and (
                    _has_recent_switch_proxy_download(device_gate_key)
                    or _is_switch_proxy_image_download_false_abort(response_body)
                )
            ):
                image_false_abort = _is_switch_proxy_image_download_false_abort(response_body)
                if image_false_abort:
                    image_download_started_at = _resolve_switch_proxy_image_download_started_at(request)
                    image_download_completion_due = (
                        _has_recent_switch_proxy_download(device_gate_key)
                        or _is_switch_proxy_image_download_completion_due(image_download_started_at)
                    )
                    image_download_cookie_needed = True
                rewritten_body = _rewrite_switch_proxy_recent_download_load_status(
                    response_body,
                    completed=(not image_false_abort or image_download_completion_due),
                )
                load_status_rewritten = rewritten_body != response_body
                response_body = rewritten_body
        upstream_status = int(upstream.status_code)
        response_status = upstream_status
        upstream_location = str(upstream.headers.get("location") or "").strip()
        if upstream_location and upstream_status in {301, 308}:
            response_status = status.HTTP_307_TEMPORARY_REDIRECT
        response = Response(content=response_body, status_code=response_status)

        for header_name, header_value in upstream.headers.multi_items():
            lowered = str(header_name or "").strip().lower()
            if lowered in _SWITCH_PROXY_HOP_BY_HOP_HEADERS or lowered in {"content-length", "content-encoding"}:
                continue
            value = str(header_value or "")
            if lowered == "location":
                value = _rewrite_switch_proxy_location(location=value, base=active_base, proxy_prefix=proxy_prefix)
            elif lowered == "refresh":
                value = _rewrite_switch_proxy_refresh(value=value, base=active_base, proxy_prefix=proxy_prefix)
            elif lowered == "set-cookie":
                value = _rewrite_switch_proxy_set_cookie(value=value, proxy_prefix=proxy_prefix)
            response.headers.append(str(header_name), value)
        if response.status_code in {status.HTTP_301_MOVED_PERMANENTLY, status.HTTP_302_FOUND, status.HTTP_303_SEE_OTHER, status.HTTP_307_TEMPORARY_REDIRECT, status.HTTP_308_PERMANENT_REDIRECT}:
            response.headers.setdefault("Cache-Control", "no-store")
        if download_retry_diagnostics:
            response.headers["X-ITops-Switch-Download-Retry-Diagnostics"] = " | ".join(download_retry_diagnostics)[:3500]
        normalized_content_type = _normalize_switch_proxy_response_content_type(
            content_type=str(response.headers.get("content-type") or content_type),
            proxy_path=proxy_path_lower,
        )
        if normalized_content_type:
            response.headers["content-type"] = normalized_content_type
        if is_load_status_request:
            _set_switch_proxy_load_status_headers(
                response,
                upstream_state=load_status_upstream_state or _classify_switch_proxy_load_status(response_body),
                rewritten=load_status_rewritten,
                recent_download=_has_recent_switch_proxy_download(device_gate_key),
                started_at=image_download_started_at,
                completion_due=image_download_completion_due,
            )

        _set_switch_proxy_session_cookies(
            response,
            proxy_prefix=proxy_prefix,
            session_token_cookie_value=session_token_cookie_value,
            secure=proxy_cookie_secure,
        )
        if image_download_cookie_needed and image_download_started_at is not None and not image_download_completion_due:
            _set_switch_proxy_image_download_started_cookie(
                response,
                proxy_prefix=proxy_prefix,
                secure=proxy_cookie_secure,
                started_at=image_download_started_at,
            )
        elif image_download_cookie_needed and image_download_completion_due:
            _sync_switch_proxy_image_download_started_cookie(
                response,
                proxy_prefix=proxy_prefix,
                secure=proxy_cookie_secure,
                started_at=image_download_started_at or time.time(),
                completed=True,
            )
        if (
            method == "GET"
            and response.status_code == status.HTTP_200_OK
            and "http_download" in proxy_path_lower
            and _is_switch_proxy_attachment_response(response.headers)
            and _switch_proxy_response_has_download_body(response_body=response_body, headers=response.headers)
        ):
            _mark_switch_proxy_download_completed(device_gate_key)
        return response

    @app.api_route("/web/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/Web/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/hpe/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/device/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/htdocs/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/html/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/cgi/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/cgi-bin/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/xsl/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/wcn/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/wnm/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/en/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/cn/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/images/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/nextgen/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/customdir/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    @app.api_route("/skin/{proxy_path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], include_in_schema=False)
    async def proxy_device_web_ui_legacy_root(request: Request, proxy_path: str = "") -> Response:
        root = str(request.url.path or "/").split("/", 2)[1] if str(request.url.path or "").startswith("/") else ""
        redirect_url = _build_switch_proxy_legacy_redirect_url(request=request, root=root, proxy_path=proxy_path)
        if not redirect_url:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ressource introuvable.")
        return RedirectResponse(url=redirect_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)

    @app.get("/devices/export")
    @app.get("/devices/export/csv")
    def export_devices(
        device_type: Optional[str] = None,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> StreamingResponse:
        require_inventory_permission(api=api, session=session, permission="export")
        rows = list(api.model.list_devices(device_type=device_type) or [])
        can_view = _can_view_credentials(api, session)
        schemas = {}
        csv_bytes = export_devices_to_csv(rows=[_inventory_credentials(api, row, can_view, schemas) for row in rows])
        normalized_type = str(device_type or "").strip().lower()
        suffix = normalized_type if normalized_type else "all"
        filename = f"devices_{suffix}.csv"
        return _csv_stream_response(csv_bytes=csv_bytes, filename=filename)

    @app.get("/device-types", response_model=list[DeviceTypeResponse])
    def list_device_types(
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[DeviceTypeResponse]:
        require_inventory_permission(api=api, session=session, permission="read")
        return [DeviceTypeResponse(**_with_type_version_token(row)) for row in api.device_types.list_types()]

    @app.post("/device-types", response_model=DeviceTypeResponse, status_code=status.HTTP_201_CREATED)
    def create_device_type(
        payload: DeviceTypeCreateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceTypeResponse:
        require_inventory_permission(api=api, session=session, permission="configure")
        code = api.device_types.create_type(
            label=payload.label,
            monitoring_enabled=bool(payload.monitoring_enabled),
            config_backups_enabled=payload.config_backups_enabled,
        )
        api.model.refresh_type_definitions()
        api.model.notify_state_changed()
        row = api.device_types.get_type(code)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Type introuvable apres creation.")
        return DeviceTypeResponse(**_with_type_version_token(row))

    @app.put("/device-types/{type_code}", response_model=DeviceTypeResponse)
    def update_device_type(
        type_code: str,
        payload: DeviceTypeUpdateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceTypeResponse:
        require_inventory_permission(api=api, session=session, permission="configure")
        existing_row = api.device_types.get_type(type_code)
        if existing_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Type introuvable.")
        _assert_version_token(
            expected=_type_version_token(existing_row),
            received=str(payload.version_token or ""),
            resource_label=f"Type {type_code}",
        )
        code = api.device_types.save_type(
            code=type_code,
            label=payload.label,
            monitoring_enabled=bool(payload.monitoring_enabled),
            config_backups_enabled=payload.config_backups_enabled,
        )
        api.model.refresh_type_definitions()
        api.model.notify_state_changed()
        row = api.device_types.get_type(code)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Type introuvable apres mise a jour.")
        return DeviceTypeResponse(**_with_type_version_token(row))

    @app.post("/device-types/{type_code}/credentials/purge", response_model=MessageResponse)
    def purge_device_type_credentials(
        type_code: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        require_inventory_permission(api=api, session=session, permission="credentials_manage")
        existing_row = api.device_types.get_type(type_code)
        if existing_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Type introuvable.")
        normalized_code = str(existing_row.get("code") or type_code).strip().lower()
        purger = getattr(api.model, "purge_type_credentials", None)
        if not callable(purger):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Purge des identifiants indisponible.")
        try:
            updated_rows = int(purger(normalized_code) or 0)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Purge des identifiants impossible: {exc}") from exc
        return MessageResponse(message=f"Identifiants supprimes sur {updated_rows} equipement(s).")

    @app.delete("/device-types/{type_code}", response_model=MessageResponse)
    def delete_device_type(
        type_code: str,
        cascade_devices: bool = False,
        version_token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        require_inventory_permission(api=api, session=session, permission="configure")
        existing_row = api.device_types.get_type(type_code)
        if existing_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Type introuvable.")
        _assert_version_token(
            expected=_type_version_token(existing_row),
            received=version_token,
            resource_label=f"Type {type_code}",
        )
        try:
            deleted = api.device_types.delete_type(type_code, cascade_devices=bool(cascade_devices))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Type introuvable.")
        api.model.refresh_type_definitions()
        api.model.notify_state_changed()
        return MessageResponse(message="Type supprime.")

    @app.get("/device-types/{type_code}/schema", response_model=DeviceTypeSchemaResponse)
    def get_device_type_schema(
        type_code: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceTypeSchemaResponse:
        require_inventory_permission(api=api, session=session, permission="read")
        fields, actions = api.device_types.load_schema(type_code)
        return DeviceTypeSchemaResponse(fields=fields, actions=actions, version_token=_schema_version_token(fields=fields, actions=actions))

    @app.put("/device-types/{type_code}/schema", response_model=DeviceTypeSchemaResponse)
    def save_device_type_schema(
        type_code: str,
        payload: DeviceTypeSchemaUpdateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceTypeSchemaResponse:
        require_inventory_permission(api=api, session=session, permission="configure")
        existing_fields, existing_actions = api.device_types.load_schema(type_code)
        _assert_version_token(
            expected=_schema_version_token(fields=existing_fields, actions=existing_actions),
            received=str(payload.version_token or ""),
            resource_label=f"Schema type {type_code}",
        )
        try:
            api.device_types.replace_schema(
                type_code=type_code,
                fields=list(payload.fields or []),
                actions=list(payload.actions or []),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        api.model.refresh_type_definitions()
        api.model.notify_state_changed()
        fields, actions = api.device_types.load_schema(type_code)
        return DeviceTypeSchemaResponse(fields=fields, actions=actions, version_token=_schema_version_token(fields=fields, actions=actions))


def _register_logs_routes(app: FastAPI, get_services, require_session, require_inventory_permission) -> None:
    @app.get("/logs", response_model=list[StatusLogResponse])
    def list_logs(
        limit: int = 300,
        device_type: Optional[str] = None,
        device_id: Optional[str] = None,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[StatusLogResponse]:
        require_inventory_permission(api=api, session=session, permission="read")
        rows = api.logs.list_status_logs(limit=limit, dtype=device_type, device_id=device_id)
        return [StatusLogResponse(**row) for row in rows]


def _register_network_tools_routes(app: FastAPI, get_services, require_session, require_monitoring_module) -> None:
    def _resolve_scan_bounds(scanner: NetworkScanService, payload: NetworkScanRequest) -> tuple[str, str]:
        mode = str(payload.mode or "vlan").strip().lower()
        if mode == "vlan":
            return scanner.vlan_to_range(int(payload.vlan))
        start_ip = str(payload.start_ip or "").strip()
        end_ip = str(payload.end_ip or "").strip()
        scanner.normalize_range(start_ip, end_ip)
        return start_ip, end_ip

    def _scan_host_count(start_ip: str, end_ip: str) -> int:
        start = ipaddress.ip_address(str(start_ip).strip())
        end = ipaddress.ip_address(str(end_ip).strip())
        if not isinstance(start, ipaddress.IPv4Address) or not isinstance(end, ipaddress.IPv4Address):
            raise ValueError("Plage IPv4 uniquement.")
        if int(start) > int(end):
            raise ValueError("Plage invalide: debut > fin.")
        return int(end) - int(start) + 1

    def _assert_scan_span_within_limit(start_ip: str, end_ip: str) -> None:
        total_hosts = _scan_host_count(start_ip, end_ip)
        if total_hosts <= _MAX_NETWORK_SCAN_HOSTS:
            return
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Plage trop large ({total_hosts} IP). "
                f"Maximum autorise: {_MAX_NETWORK_SCAN_HOSTS} IP."
            ),
        )

    def _tool_stream_response(*, runner: Callable[[Callable[[str], None], threading.Event], bool]):
        async def stream_generator():
            queue: Queue[dict] = Queue()
            stop_event = threading.Event()

            def _emit(line: str) -> None:
                queue.put({"type": "line", "line": str(line or "")})

            def _worker() -> None:
                ok = False
                try:
                    ok = bool(runner(_emit, stop_event))
                except Exception as exc:
                    _emit(f"Erreur execution commande: {exc}")
                    ok = False
                finally:
                    queue.put({"type": "done", "ok": ok})

            thread = threading.Thread(target=_worker, daemon=True, name="NetworkToolStream")
            thread.start()
            try:
                while True:
                    try:
                        item = queue.get(timeout=0.25)
                    except Empty:
                        if not thread.is_alive():
                            break
                        await asyncio.sleep(0.05)
                        continue
                    yield f"{json.dumps(item, ensure_ascii=False)}\n"
                    if str(item.get("type", "")) == "done":
                        break
            finally:
                stop_event.set()

        return StreamingResponse(stream_generator(), media_type="application/x-ndjson")

    @app.post("/network-tools/ping", response_model=NetworkToolResponse)
    def run_ping_tool(
        payload: NetworkToolPingRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> NetworkToolResponse:
        ok, output = api.network_tools.ping(str(payload.ip or "").strip())
        return NetworkToolResponse(ok=bool(ok), output=str(output or ""))

    @app.post("/network-tools/ping/stream")
    def run_ping_tool_stream(
        payload: NetworkToolPingRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ):
        ip = str(payload.ip or "").strip()
        return _tool_stream_response(
            runner=lambda on_line, stop_event: api.network_tools.stream_ping(
                ip,
                on_line,
                continuous=True,
                stop_event=stop_event,
            )
        )

    @app.post("/network-tools/port-check", response_model=NetworkToolResponse)
    def run_port_check_tool(
        payload: NetworkToolPortCheckRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> NetworkToolResponse:
        ok, output = api.network_tools.port_check(
            str(payload.ip or "").strip(),
            int(payload.port),
            timeout=float(payload.timeout_seconds),
        )
        return NetworkToolResponse(ok=bool(ok), output=str(output or ""))

    @app.post("/network-tools/traceroute", response_model=NetworkToolResponse)
    def run_traceroute_tool(
        payload: NetworkToolTracerouteRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> NetworkToolResponse:
        ok, output = api.network_tools.traceroute(str(payload.ip or "").strip())
        return NetworkToolResponse(ok=bool(ok), output=str(output or ""))

    @app.post("/network-tools/traceroute/stream")
    def run_traceroute_tool_stream(
        payload: NetworkToolTracerouteRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ):
        ip = str(payload.ip or "").strip()
        return _tool_stream_response(
            runner=lambda on_line, _stop_event: api.network_tools.stream_traceroute(ip, on_line)
        )

    @app.post("/network-tools/dns-lookup", response_model=NetworkToolResponse)
    def run_dns_lookup_tool(
        payload: NetworkToolDnsLookupRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> NetworkToolResponse:
        ok, output = api.network_tools.dns_lookup(str(payload.target or "").strip())
        return NetworkToolResponse(ok=bool(ok), output=str(output or ""))

    @app.post("/network-tools/dns-lookup/stream")
    def run_dns_lookup_tool_stream(
        payload: NetworkToolDnsLookupRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ):
        target = str(payload.target or "").strip()
        return _tool_stream_response(
            runner=lambda on_line, _stop_event: api.network_tools.stream_dns_lookup(target, on_line)
        )

    @app.post("/network-tools/http-check", response_model=NetworkToolResponse)
    def run_http_check_tool(
        payload: NetworkToolHttpCheckRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> NetworkToolResponse:
        ok, output = api.network_tools.http_check(str(payload.url or "").strip())
        return NetworkToolResponse(ok=bool(ok), output=str(output or ""))

    @app.post("/network-tools/snmp-check", response_model=NetworkToolResponse)
    def run_snmp_check_tool(
        payload: NetworkToolSnmpCheckRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> NetworkToolResponse:
        ok, output = api.network_tools.snmp_check(
            str(payload.ip or "").strip(),
            str(payload.community or "").strip(),
            str(payload.oid or "").strip(),
        )
        return NetworkToolResponse(ok=bool(ok), output=str(output or ""))

    @app.post("/network-scan", response_model=list[NetworkScanRowResponse])
    def run_network_scan(
        payload: NetworkScanRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> list[NetworkScanRowResponse]:
        scanner = NetworkScanService()
        proxy_ips = scanner.itops_proxy_ips(api.settings_service.get())
        try:
            start_ip, end_ip = _resolve_scan_bounds(scanner, payload)
            _assert_scan_span_within_limit(start_ip, end_ip)
            rows = scanner.scan_range(
                start_ip=start_ip,
                end_ip=end_ip,
                allow_vendor_network=bool(payload.allow_vendor_online),
                timeout_ms=int(payload.timeout_ms),
                max_workers=int(payload.max_workers),
                max_hosts=_MAX_NETWORK_SCAN_HOSTS,
            )
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        rows_by_ip: dict[str, dict] = {}
        for row in rows:
            ip = str((row or {}).get("ip", "")).strip()
            if not ip:
                continue
            rows_by_ip[ip] = {
                "ip": ip,
                "hostname": str((row or {}).get("hostname", "") or ""),
                "vendor": str((row or {}).get("vendor", "") or ""),
                "mac": str((row or {}).get("mac", "") or ""),
                "status": str((row or {}).get("status", "") or ""),
            }
            rows_by_ip[ip] = scanner.identify_itops_proxy(rows_by_ip[ip], proxy_ips)
        return [NetworkScanRowResponse(**row) for row in rows_by_ip.values()]

    @app.post("/network-scan/stream")
    def run_network_scan_stream(
        payload: NetworkScanRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ):
        scanner = NetworkScanService()
        proxy_ips = scanner.itops_proxy_ips(api.settings_service.get())
        try:
            start_ip, end_ip = _resolve_scan_bounds(scanner, payload)
            _assert_scan_span_within_limit(start_ip, end_ip)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

        def _stream_response():
            queue: Queue[dict] = Queue()
            stop_event = threading.Event()

            def _emit(item: dict) -> None:
                queue.put(dict(item or {}))

            def _progress(done: int, total: int) -> None:
                _emit(
                    {
                        "type": "progress",
                        "done": max(0, int(done)),
                        "total": max(1, int(total)),
                    }
                )

            def _report(row: dict) -> None:
                ip = str((row or {}).get("ip", "")).strip()
                if not ip:
                    return
                identified = scanner.identify_itops_proxy(row, proxy_ips)
                _emit(
                    {
                        "type": "row",
                        "row": {
                            "ip": ip,
                            "hostname": str(identified.get("hostname", "") or ""),
                            "vendor": str((row or {}).get("vendor", "") or ""),
                            "mac": str((row or {}).get("mac", "") or ""),
                            "status": str((row or {}).get("status", "") or ""),
                            "role": str(identified.get("role", "") or ""),
                        },
                    }
                )

            def _worker() -> None:
                ok = True
                message = ""
                try:
                    scanner.scan_range(
                        start_ip=start_ip,
                        end_ip=end_ip,
                        allow_vendor_network=bool(payload.allow_vendor_online),
                        timeout_ms=int(payload.timeout_ms),
                        max_workers=int(payload.max_workers),
                        max_hosts=_MAX_NETWORK_SCAN_HOSTS,
                        stop_event=stop_event,
                        progress_cb=_progress,
                        report_cb=_report,
                    )
                except Exception as exc:
                    ok = False
                    message = str(exc)
                finally:
                    _emit({"type": "done", "ok": ok, "message": message})

            thread = threading.Thread(target=_worker, daemon=True, name="NetworkScanStream")
            thread.start()

            async def _iter():
                try:
                    while True:
                        try:
                            item = queue.get(timeout=0.25)
                        except Empty:
                            if not thread.is_alive():
                                break
                            await asyncio.sleep(0.05)
                            continue
                        yield f"{json.dumps(item, ensure_ascii=False)}\n"
                        if str(item.get("type", "")) == "done":
                            break
                finally:
                    stop_event.set()

            return StreamingResponse(_iter(), media_type="application/x-ndjson")

        return _stream_response()


def _register_monitoring_routes(app: FastAPI, get_services, require_session, require_websocket_session, require_monitoring_module) -> None:
    @app.get("/monitoring/summary", response_model=MonitoringSummaryResponse)
    def get_monitoring_summary(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MonitoringSummaryResponse:
        snapshot = _build_monitoring_snapshot(api.model, api.monitoring_runtime)
        return snapshot["summary"]

    @app.get("/monitoring/snapshot", response_model=MonitoringSnapshotResponse)
    def get_monitoring_snapshot(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MonitoringSnapshotResponse:
        snapshot = _build_monitoring_snapshot(api.model, api.monitoring_runtime)
        return MonitoringSnapshotResponse(**snapshot)

    @app.get("/monitoring/capabilities", response_model=MonitoringCapabilitiesResponse)
    def get_monitoring_capabilities(
        _api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MonitoringCapabilitiesResponse:
        websocket_supported = _websocket_backend_supported()
        return MonitoringCapabilitiesResponse(
            websocket_supported=websocket_supported,
            recommended_transport="websocket" if websocket_supported else "polling",
        )

    @app.websocket("/monitoring/ws")
    async def monitoring_websocket(
        websocket: WebSocket,
        token: str = Query(default=""),
        interval_ms: int = Query(default=1000, ge=250, le=10000),
    ) -> None:
        api = get_services()
        if require_websocket_session(token, api) is None:
            await websocket.close(code=4401, reason="Session invalide ou expiree.")
            return

        await websocket.accept()
        interval_seconds = max(0.25, float(interval_ms) / 1000.0)
        last_payload = ""
        version = api.monitoring_runtime.state_version()

        try:
            snapshot = _build_monitoring_snapshot(api.model, api.monitoring_runtime)
            payload = {
                "event": "monitoring.snapshot",
                "data": MonitoringSnapshotResponse(**snapshot).model_dump(),
            }
            await websocket.send_json(payload)
            last_payload = json.dumps(payload, sort_keys=True, ensure_ascii=True)
            while True:
                version = await asyncio.to_thread(
                    api.monitoring_runtime.wait_for_change,
                    version,
                    interval_seconds,
                )
                snapshot = _build_monitoring_snapshot(api.model, api.monitoring_runtime)
                payload = {
                    "event": "monitoring.snapshot",
                    "data": MonitoringSnapshotResponse(**snapshot).model_dump(),
                }
                encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True)
                if encoded != last_payload:
                    await websocket.send_json(payload)
                    last_payload = encoded
                await asyncio.sleep(interval_seconds)
        except WebSocketDisconnect:
            return

    @app.post("/monitoring/start/{type_code}", response_model=MessageResponse)
    def start_monitoring_type(
        type_code: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        if not api.monitoring_runtime.start_monitoring(type_code):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Type de monitoring introuvable.")
        return MessageResponse(message=f"Monitoring demarre pour {type_code}.")

    @app.post("/monitoring/stop/{type_code}", response_model=MessageResponse)
    def stop_monitoring_type(
        type_code: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        if not api.monitoring_runtime.stop_monitoring(type_code):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Type de monitoring introuvable.")
        return MessageResponse(message=f"Monitoring arrete pour {type_code}.")

    @app.post("/monitoring/start-all", response_model=MessageResponse)
    def start_monitoring_all(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        started = api.monitoring_runtime.start_all()
        return MessageResponse(message=f"Monitoring demarre pour : {', '.join(started)}")

    @app.post("/monitoring/stop-all", response_model=MessageResponse)
    def stop_monitoring_all(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        stopped = api.monitoring_runtime.stop_all()
        return MessageResponse(message=f"Monitoring arrete pour : {', '.join(stopped)}")


def _register_ui_routes(app: FastAPI, get_services, require_session, require_websocket_session) -> None:
    @app.get("/ui/config", response_model=UiConfigResponse)
    def get_ui_config(
        response: Response,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_session),
    ) -> UiConfigResponse:
        response.headers["Cache-Control"] = "no-store"
        return _build_ui_config_response(api.settings_service.get())

    @app.get("/ui/auth-config", response_model=UiConfigResponse)
    def get_auth_ui_config(response: Response, api: ApiServices = Depends(get_services)) -> UiConfigResponse:
        response.headers["Cache-Control"] = "no-store"
        settings = api.settings_service.get()
        ui_config = _build_ui_config_response(settings)
        if ui_config.watermark_enabled:
            ui_config = ui_config.model_copy(update={"watermark_url": "/ui/auth-watermark-image"})
        return ui_config

    @app.get("/ui/auth-watermark-image", include_in_schema=False)
    def get_auth_ui_watermark_image(api: ApiServices = Depends(get_services)) -> FileResponse:
        return _resolve_watermark_response(api.settings_service.get())

    @app.get("/ui/watermark-image", include_in_schema=False)
    def get_ui_watermark_image(
        token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
    ) -> FileResponse:
        if require_websocket_session(token, api) is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalide ou expiree.")
        return _resolve_watermark_response(api.settings_service.get())

    @app.get("/ui/https-root-certificate/download")
    def download_https_root_certificate(
        _session=Depends(require_session),
    ) -> FileResponse:
        target = Path(tempfile.gettempdir()) / f"nmp_https_root_{uuid.uuid4().hex}.crt"
        try:
            exported = Path(CaddyManager().export_root_certificate(target))
        except PermissionError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Export certificat impossible (droits insuffisants): {exc}",
            ) from exc
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Certificat racine introuvable: {exc}",
            ) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Export certificat impossible: {exc}",
            ) from exc
        return FileResponse(
            path=exported,
            filename="monitoring-mvl-root.crt",
            media_type="application/x-x509-ca-cert",
            background=BackgroundTask(lambda p=exported: p.unlink(missing_ok=True)),
        )


def require_custom_service_permission(*, api: ApiServices, session, service_code: str, permission: str, access_module_code: str = "") -> None:
    """Apply the shared module permission contract to no-code services."""
    subject = str(getattr(session, "subject", "") or "").strip()
    if subject.lower() == "sa":
        return
    checker = getattr(api.logs, "subject_has_module_permission", None)
    allowed = callable(checker) and checker(
        subject=subject, module_code=access_module_code or custom_service_module_code(service_code), permission=permission
    )
    if not allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Droit '{permission}' requis pour ce module.")


def _custom_service_config(service: dict) -> dict:
    try:
        config = json.loads(service.get("treeview_config") or "{}")
    except (TypeError, ValueError):
        return {}
    return config if isinstance(config, dict) else {}


def _execute_custom_service_automation_event(
    store: MariaDBFileManager,
    *,
    service: dict,
    record: dict,
    event: dict,
    old_values: dict | None = None,
    authorize=None,
    actor: str = "",
    validate_only: bool = False,
) -> dict:
    """Dispatch every automation through one event path (including dates)."""
    rules = service.get("automation_rules")
    if rules is None:
        rules = _custom_service_config(service).get("automation_rules")
    if not isinstance(rules, list) or not rules or str(event.get("source") or "").lower() == "automation":
        return record
    values = dict(record.get("values") or {})
    initial_values = dict(values)
    information = []
    service_code, record_id = str(service.get("code") or "").strip().lower(), str(record.get("id") or "").strip()
    task_upserter = getattr(store, "upsert_notification_task", None)
    relation_saver = getattr(store, "save_custom_service_record_relation_link", None)
    relation_deleter = getattr(store, "delete_custom_service_record_relation_link", None)

    def apply_action(action: dict) -> None:
        nonlocal record_id, record
        kind = str(action.get("type") or "").strip().lower()
        if validate_only and kind not in {"set_field", "set_field_from_event", "write_linked_record"}:
            return
        if kind == "ensure_request_record":
            if (service_code != "emails" or event.get("type") != "provider_creation_sent"
                    or event.get("source") != "provider_request" or not event.get("request_id")):
                raise ValueError("Événement de création prestataire invalide.")
            record = store.ensure_provider_creation_record(request_id=event["request_id"])
            record_id = record["id"]
        elif kind == "set_field":
            values[str(action.get("field_key") or "").strip()] = str(action.get("value") or "")
        elif kind == "set_field_from_event":
            field_key = str(action.get("field_key") or "").strip()
            event_value_key = str(action.get("event_value_key") or "linked_at").strip()
            event_value = str(event.get(event_value_key) or "").strip()
            if field_key and event_value and (not bool(action.get("only_if_empty", True)) or not str(values.get(field_key) or "").strip()):
                values[field_key] = event_value
        elif kind == "show_information" and event.get("source") == "manual":
            information.append(str(action["value"]))
        elif kind in {"notify", "email", "create_task"}:
            if not callable(task_upserter):
                raise RuntimeError("Moteur de notifications indisponible.")
            template = str(action.get("template_code") or action.get("template_type") or "").strip()
            title = str(action.get("title") or f"Automatisation - {service.get('label') or service_code}").strip()
            message = str(action.get("message") or f"Fiche {record_id} : action {kind}.").strip()
            identity = scheduled_notification_identity(current_rule, initial_values) if event.get("type") == "scheduled" and current_rule.get("trigger", {}).get("type") == "date" else event.get("type", "")
            task_upserter(
                source_service_code=service_code,
                source_record_id=record_id,
                trigger_field_key="automation",
                trigger_value=f"{identity}:{template}:{kind}:{str(action.get('recipient_kind') or '')}:{str(action.get('recipient_value') or '')}",
                title=title,
                message=message,
                due_at=str(action.get("due_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
        elif kind == "write_linked_record":
            if authorize is None:
                raise PermissionError("Autorisation de la fiche cible requise.")
            write_linked_record(store, source=service, record_id=record_id, values=values,
                                action=action, authorize=authorize, actor=actor, validate_only=validate_only)
        elif kind in {"add_relation", "remove_relation"}:
            relation_id = int(action.get("relation_id") or 0)
            linked_record_id = str(action.get("linked_record_id") or "").strip()
            if not relation_id or not linked_record_id:
                raise RuntimeError("Action relationnelle incomplete.")
            handler = relation_saver if kind == "add_relation" else relation_deleter
            if not callable(handler):
                raise RuntimeError("Gestion des relations indisponible.")
            handler(service_code=service_code, record_id=record_id, relation_id=relation_id, linked_record_id=linked_record_id)

    atomic = bool(getattr(store, "_transaction_connection", None)) or event.get("type") in {"document_linked", "mail_sent", "mail_prepared"}
    try:
        results = []
        for index, raw_rule in enumerate(rules):
            current_rule = {**raw_rule, "id": str(raw_rule.get("id") or index + 1)}
            results.extend(execute_rules([current_rule], event=event, values=values, old_values=old_values, apply_action=apply_action, atomic=atomic))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if values != initial_values or event.get("type") == "document_linked":
        validation_rules = service.get("validation_rules")
        if validation_rules is None:
            validation_rules = _custom_service_config(service).get("validation_rules", [])
        errors = validate_conditional_rules(validation_rules, values)
        if errors:
            raise HTTPException(422, " ".join(errors))
    if validate_only:
        return record
    if values != initial_values:
        saver = getattr(store, "save_custom_service_record", None)
        if not callable(saver) and event.get("type") == "document_linked":
            raise RuntimeError("Enregistrement de la fiche indisponible.")
        if callable(saver):
            record = saver(service_code=service_code, record_id=record_id, values=values, children=list(record.get("children") or []), change_source="automation", changed_by=actor)
    if record_id and event.get("type") != "provider_creation_sent" and any(rule.get("trigger", {}).get("type") == "mail_followup" for rule in rules):
        sync_record_reminders(store, service=service, record=record)
    log_saver = getattr(store, "save_automation_execution_log", None)
    if callable(log_saver):
        for result in results:
            if result.matched or result.error:
                log_saver(service_code=service_code, record_id=record_id, rule_id=result.rule_id, event_type=str(event.get("type") or ""), actions=result.actions, status="error" if result.error else "success", error=result.error)
    return {**record, "automation_information": information} if information else record


def _register_config_routes(app: FastAPI, get_services, require_session, require_monitoring_module) -> None:
    def _type_code_from_label(api: ApiServices, type_label: str) -> str:
        label = str(type_label or "").strip().lower()
        for code, meta in api.model.type_definitions.items():
            if str(meta.get("label", code) or code).strip().lower() == label:
                return str(code or "").strip().lower()
        return label

    def _config_storage_state(api: ApiServices) -> ConfigStorageStateResponse:
        settings = api.settings_service.get()
        mode = str(getattr(settings, "config_storage_mode", "local") or "local").strip().lower()
        has_password = bool(str(getattr(settings, "config_smb_password", "") or "").strip())
        local_storage_path = str(api.device_config_files.local_storage_root_dir())
        dynamic_mounts = api.storage_targets.describe_remote_mounts(include_legacy_monitoring=False)
        equipment_mounts = [
            mount for mount in dynamic_mounts
            if is_device_config_storage_service_code(mount.get("service_code"))
        ]
        active_equipment_mount = next(
            (
                mount for mount in equipment_mounts
                if (
                    bool(mount.get("automount_active"))
                    or bool(mount.get("mounted"))
                    or bool(mount.get("accessible"))
                )
            ),
            None,
        )
        if active_equipment_mount is not None:
            backup_path = str(
                active_equipment_mount.get("target_path")
                or active_equipment_mount.get("mount_path")
                or ""
            )
            return ConfigStorageStateResponse(
                mode="smb3",
                can_open_backup_folder=True,
                has_smb_password=True,
                local_storage_path=local_storage_path,
                backup_path=backup_path,
                message=str(active_equipment_mount.get("message") or "Cible de stockage des équipements active."),
            )
        failed_equipment_mount = next(
            (mount for mount in equipment_mounts if str(mount.get("last_error") or "").strip()),
            None,
        )
        if failed_equipment_mount is not None:
            return ConfigStorageStateResponse(
                mode="smb3",
                can_open_backup_folder=False,
                has_smb_password=True,
                local_storage_path=local_storage_path,
                backup_path=str(
                    failed_equipment_mount.get("target_path")
                    or failed_equipment_mount.get("mount_path")
                    or ""
                ),
                message=str(
                    failed_equipment_mount.get("last_error")
                    or failed_equipment_mount.get("message")
                    or "Cible de stockage des équipements indisponible."
                ),
            )
        if mode != "smb3":
            return ConfigStorageStateResponse(
                mode="local",
                can_open_backup_folder=False,
                has_smb_password=False,
                local_storage_path=local_storage_path,
                backup_path="",
                message="Mode local actif: fichiers conserves sur le serveur.",
            )
        backup_path = str(api.config_storage.backup_root_dir())
        unc = str(getattr(settings, "config_smb_unc_path", "") or "").strip()
        user = str(getattr(settings, "config_smb_username", "") or "").strip()
        credentials_required = os.name == "nt"
        if not unc or (credentials_required and not (user and has_password)):
            return ConfigStorageStateResponse(
                mode=mode,
                can_open_backup_folder=False,
                has_smb_password=has_password,
                local_storage_path=local_storage_path,
                backup_path=backup_path,
                message=(
                    "Configuration SMB3 incomplete: chemin, utilisateur et mot de passe requis."
                    if credentials_required
                    else "Chemin distant manquant."
                ),
            )
        ok, info = api.config_storage.ensure_backup_connection()
        return ConfigStorageStateResponse(
            mode=mode,
            can_open_backup_folder=bool(ok),
            has_smb_password=has_password,
            local_storage_path=local_storage_path,
            backup_path=backup_path,
            message=str(info or ""),
        )

    def _equipment_backup_root(api: ApiServices, storage_state: ConfigStorageStateResponse) -> Path:
        dynamic_path = str(getattr(storage_state, "backup_path", "") or "").strip()
        if dynamic_path and str(getattr(storage_state, "mode", "") or "").strip().lower() == "smb3":
            return Path(dynamic_path)
        return api.config_storage.backup_root_dir()

    @app.get("/config-storage/state", response_model=ConfigStorageStateResponse)
    def get_config_storage_state(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> ConfigStorageStateResponse:
        return _config_storage_state(api)

    @app.post("/config-storage/open-local-folder", response_model=MessageResponse)
    def open_local_config_folder(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        root = api.device_config_files.local_storage_root_dir()
        root.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            return MessageResponse(message=f"Dossier local serveur: {root}")
        try:
            open_path_with_default_app(root)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Ouverture dossier local impossible: {exc}") from exc
        return MessageResponse(message=f"Dossier de configuration ouvert: {root}")

    @app.post("/config-storage/open-backup-folder", response_model=MessageResponse)
    def open_backup_config_folder(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        storage_state = _config_storage_state(api)
        if not storage_state.can_open_backup_folder:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=storage_state.message or "Sauvegarde distante indisponible.")
        root = _equipment_backup_root(api, storage_state)
        if str(storage_state.mode).lower() != "smb3":
            root.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            return MessageResponse(message=f"Dossier de sauvegarde serveur: {root}")
        try:
            open_path_with_default_app(root)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Ouverture dossier de sauvegarde impossible: {exc}") from exc
        return MessageResponse(message=f"Dossier de sauvegarde ouvert: {root}")

    @app.post("/config-storage/sync-now", response_model=MessageResponse)
    def run_config_sync_now(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        storage_state = _config_storage_state(api)
        if not storage_state.can_open_backup_folder:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=storage_state.message or "Sauvegarde distante indisponible.")
        backup_root = Path(storage_state.backup_path) if storage_state.backup_path else None
        stats = api.device_config_files.sync_local_versions_to_backup(backup_root=backup_root)
        return MessageResponse(
            message=(
                "Sauvegarde terminee. "
                f"Versions locales analysees: {int(stats.scanned)} | "
                f"Fichiers sauvegardes: {int(stats.copied)}"
            )
        )

    @app.post("/config-storage/test-connection", response_model=ConfigStorageStateResponse)
    def test_config_storage_connection(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> ConfigStorageStateResponse:
        return _config_storage_state(api)

    def _config_file_library_response(api: ApiServices, *, limit: int) -> list[ConfigFileResponse]:
        return [
            ConfigFileResponse(
                id=item.id,
                name=item.name,
                path=item.path,
                modified_at=item.modified_at,
                detail=item.detail,
                size_bytes=item.size_bytes,
                sha256=item.sha256,
                sync_status=item.sync_status,
                sync_error=item.sync_error,
                device_type=item.device_type,
                device_type_label=item.device_type_label,
                device_name=item.device_name,
                device_ip=item.device_ip,
            )
            for item in api.device_config_files.list_all_config_files(limit=limit)
        ]

    @app.get("/config-storage/files", response_model=list[ConfigFileResponse])
    def list_config_storage_files(
        limit: int = Query(default=500, ge=1, le=2000),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> list[ConfigFileResponse]:
        return _config_file_library_response(api, limit=limit)

    @app.get("/storage/files", response_model=list[ConfigFileResponse])
    def list_storage_files(
        limit: int = Query(default=500, ge=1, le=2000),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_session),
    ) -> list[ConfigFileResponse]:
        return _config_file_library_response(api, limit=limit)

    @app.get("/config-files", response_model=list[ConfigFileResponse])
    def list_config_files(
        device_type_label: str,
        device_name: str,
        device_type: str = "",
        device_id: str = "",
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> list[ConfigFileResponse]:
        dtype = str(device_type or "").strip().lower() or _type_code_from_label(api, device_type_label)
        return [
            ConfigFileResponse(
                id=item.id,
                name=item.name,
                path=item.path,
                modified_at=item.modified_at,
                detail=item.detail,
                size_bytes=item.size_bytes,
                sha256=item.sha256,
                sync_status=item.sync_status,
                sync_error=item.sync_error,
                device_type=item.device_type,
                device_type_label=item.device_type_label,
                device_name=item.device_name,
                device_ip=item.device_ip,
            )
            for item in api.device_config_files.list_config_files(
                device_type=dtype,
                device_id=str(device_id or "").strip(),
                device_name=str(device_name or "").strip(),
            )
        ]

    @app.get("/config-files/library", response_model=list[ConfigFileResponse])
    def list_config_file_library(
        limit: int = Query(default=500, ge=1, le=2000),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> list[ConfigFileResponse]:
        return _config_file_library_response(api, limit=limit)

    def _download_config_file_response(api: ApiServices, file_id: str) -> FileResponse:
        item = api.device_config_files.get_config_file(str(file_id or "").strip())
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fichier introuvable.")
        source = Path(item.path)
        if not source.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fichier local introuvable.")
        return FileResponse(path=source, filename=source.name, media_type="application/octet-stream")

    @app.get("/config-files/{file_id}/download")
    def download_config_file_by_id(
        file_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> FileResponse:
        return _download_config_file_response(api, file_id)

    @app.get("/storage/files/{file_id}/download")
    def download_storage_file_by_id(
        file_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_session),
    ) -> FileResponse:
        return _download_config_file_response(api, file_id)

    @app.delete("/config-files/{file_id}", response_model=MessageResponse)
    def delete_config_file_by_id(
        file_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        deleted = api.device_config_files.delete_config_file(str(file_id or "").strip(), delete_physical_file=True)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fichier introuvable ou non supprimable.")
        return MessageResponse(message="Fichier de configuration supprime.")

    @app.delete("/storage/files/{file_id}", response_model=MessageResponse)
    def delete_storage_file_by_id(
        file_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_session),
    ) -> MessageResponse:
        deleted = api.device_config_files.delete_config_file(str(file_id or "").strip(), delete_physical_file=True)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fichier introuvable ou non supprimable.")
        return MessageResponse(message="Fichier de configuration supprime.")

    def _storage_target_response(target) -> StorageTargetResponse:
        return StorageTargetResponse(
            id=target.id,
            label=target.label,
            service_code=target.service_code,
            service_label=target.service_label,
            kind=target.kind,
            remote_path=target.remote_path,
            username=target.username,
            local_mount_path=target.local_mount_path,
            auto_mount_enabled=target.auto_mount_enabled,
            status=target.status,
            last_error=target.last_error,
            last_checked_at=target.last_checked_at,
            created_at=target.created_at,
            updated_at=target.updated_at,
        )

    @app.get("/storage/targets", response_model=list[StorageTargetResponse])
    def list_storage_targets(
        service_code: str = "",
        limit: int = Query(default=500, ge=1, le=2000),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_session),
    ) -> list[StorageTargetResponse]:
        return [
            _storage_target_response(target)
            for target in api.storage_targets.list_targets(service_code=service_code, limit=limit)
        ]

    def require_storage_admin(api: ApiServices = Depends(get_services), session=Depends(require_session)):
        if not _storage_admin(api, session):
            raise HTTPException(403, "Administration du stockage requise.")
        return session

    @app.post("/storage/targets", response_model=StorageTargetResponse)
    def upsert_storage_target(
        payload: StorageTargetUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_storage_admin),
    ) -> StorageTargetResponse:
        try:
            target = api.storage_targets.upsert_target(
                target_id=payload.id,
                label=payload.label,
                service_code=payload.service_code,
                service_label=payload.service_label,
                kind=payload.kind,
                remote_path=payload.remote_path,
                username=payload.username,
                password=payload.password,
                local_mount_path=payload.local_mount_path,
                auto_mount_enabled=payload.auto_mount_enabled,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        return _storage_target_response(target)

    @app.post("/storage/targets/{target_id}/test", response_model=RemoteStorageMountResponse)
    def test_storage_target(
        target_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_storage_admin),
    ) -> RemoteStorageMountResponse:
        try:
            return RemoteStorageMountResponse(**api.storage_targets.test_target(target_id))
        except KeyError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @app.delete("/storage/targets/{target_id}", response_model=MessageResponse)
    def delete_storage_target(
        target_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_storage_admin),
    ) -> MessageResponse:
        deleted = api.storage_targets.delete_target(target_id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cible de stockage introuvable.")
        return MessageResponse(message="Cible de stockage supprimee.")

    @app.get("/storage/remote-mounts", response_model=list[RemoteStorageMountResponse])
    def list_storage_remote_mounts(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_session),
    ) -> list[RemoteStorageMountResponse]:
        return [
            RemoteStorageMountResponse(**row)
            for row in api.storage_targets.describe_remote_mounts(include_legacy_monitoring=False)
        ]

    def _storage_target_explorer_path(target) -> Path:
        mount_path = Path(str(target.local_mount_path or "").strip())
        remote_path = str(target.remote_path or "").strip()
        if os.name == "nt":
            # Windows accesses SMB shares directly through their UNC path.
            # The local_mount_path is only a Linux mount-point convention and
            # must never become a silent local fallback for file operations.
            return Path(remote_path) if remote_path else mount_path
        normalized_remote = remote_path
        if normalized_remote.startswith("//"):
            parts = [part for part in normalized_remote.split("/") if part]
        else:
            parts = [part for part in normalized_remote.split("\\") if part]
        if len(parts) > 2:
            return mount_path.joinpath(*parts[2:])
        return mount_path

    def _storage_explorer_dir_accessible(path: Path) -> bool:
        try:
            return path.is_dir() and os.access(path, os.R_OK | os.X_OK)
        except OSError:
            return False

    def _storage_root_row(api, target=None):
        if target is None:
            path = str(api.device_config_files.local_storage_root_dir())
            return dict(id="local:linked_files", label="Stockage local ITops", kind="local",
                        service_code="platform.storage", service_label="Stockage ITops",
                        path=path, configured_path=path)
        path = str(_storage_target_explorer_path(target))
        return dict(id=f"target:{target.id}", label=target.label, kind=target.kind,
                    service_code=target.service_code, service_label=target.service_label,
                    path=path, configured_path=str(target.remote_path or path))

    def _storage_explorer_root(api: ApiServices, root_id: str) -> dict[str, object]:
        root_id = str(root_id or "").strip()
        if root_id == "local:linked_files":
            return _storage_root_row(api)
        if root_id.startswith("target:"):
            target = api.storage_targets.get_target(root_id.removeprefix("target:"))
            if target is not None:
                return _storage_root_row(api, target)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Racine de stockage introuvable.")

    def _safe_storage_explorer_path(api: ApiServices, *, root_id: str, relative_path: str = "") -> tuple[dict[str, object], Path, str]:
        root = _storage_explorer_root(api, root_id)
        root_path = Path(str(root.get("path") or "")).expanduser().resolve()
        raw_relative = str(relative_path or "").replace("\\", "/").strip()
        raw_parts = [part for part in raw_relative.split("/") if part]
        if any(part in {".", ".."} for part in raw_parts):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chemin relatif invalide.")
        requested = root_path.joinpath(*raw_parts).resolve()
        try:
            requested.relative_to(root_path)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Chemin hors racine interdit.") from exc
        normalized_relative = "/".join(requested.relative_to(root_path).parts)
        return root, requested, normalized_relative

    def _storage_admin(api, session):
        subject = str(session.subject)
        checker = getattr(getattr(api, "logs", None), "subject_has_auth_role", None)
        return subject.lower() == "sa" or bool(checker and checker(subject=subject, role_code="admin"))

    def _document_entries(service):
        return document_entries(service or {})

    def _configured_document(service, root_id, field):
        return any(entry.get("storage_root_id") == root_id
                   and (entry.get("field_key") or entry.get("folder_field_key")) == field
                   for entry in _document_entries(service))

    def _device_storage_permission(api, session, permission):
        checker = getattr(api.logs, "subject_has_module_permission", None)
        return bool(checker and any(checker(subject=session.subject, module_code=code, permission=permission)
                                    for code in ("monitoring", "network_equipment")))

    def _record_document_destination(api, session, service_code, record_id, field_key):
        service = api.logs.get_custom_service(code=service_code)
        if not service:
            raise HTTPException(404, "Module introuvable.")
        entry = next((row for row in _document_entries(service)
                      if (row.get("field_key") or row.get("folder_field_key")) == field_key), None)
        if not entry:
            raise HTTPException(422, "Rubrique documentaire indisponible.")
        records = api.logs.list_custom_service_records(service_code=service_code, record_id=record_id)
        if not records:
            raise HTTPException(404, "Fiche introuvable.")
        try:
            folder = resolve_document_folder(
                api.logs, service=service, record=records[0], entry=entry,
                authorize=lambda code: require_custom_service_permission(
                    api=api, session=session, service_code=code, permission="read",
                    access_module_code=relation_entity_module_code(code),
                ),
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"root_id": entry["storage_root_id"], "path": folder}

    def _parse_storage_document_context(raw):
        if not raw:
            return None
        try:
            return StorageDocumentContext.model_validate_json(raw)
        except ValueError as exc:
            raise HTTPException(422, "Contexte documentaire invalide.") from exc

    def _storage_permission(api, session, root, target, relative, permission, *, link_owner=None, document_context=None):
        """Check the resolved location. A shared root alone grants no module access."""
        owner = link_owner
        if document_context:
            owner = (document_context.service_code, document_context.record_id, document_context.field_key)
        if owner:
            code, record_id, field = owner
            require_custom_service_permission(api=api, session=session, service_code=code, permission=permission)
            lookup = getattr(api.logs, "get_linked_file_by_stored_path", None)
            existing = lookup(stored_path=str(target)) if lookup and target.is_file() else None
            owned_document = existing and (
                existing.get("owner_kind"), existing.get("module_code"), existing.get("owner_id"), existing.get("category")
            ) == ("custom_service_record", code, record_id, document_category(field))
            if link_owner and owned_document:
                return  # Existing documents retain access through their persisted owner.
            destination = _record_document_destination(api, session, code, record_id, field)
            if destination["root_id"] != root["id"]:
                raise HTTPException(403, "Stockage hors de cette rubrique documentaire.")
            _, expected, _ = _safe_storage_explorer_path(api, root_id=root["id"], relative_path=destination["path"])
            if target != expected and target.parent != expected:
                raise HTTPException(403, "Document hors du dossier configuré pour cette fiche.")
            if permission == "delete" and (target == expected or not owned_document):
                raise HTTPException(403, "La suppression documentaire doit cibler un fichier de cette fiche.")
            if existing and existing.get("module_code") != code:
                require_custom_service_permission(api=api, session=session, service_code=existing["module_code"], permission=permission)
            return
        parts = Path(relative).parts
        if permission == "update" and parts and parts[0] == "itops-records":
            if len(parts) >= 4:
                require_custom_service_permission(api=api, session=session, service_code=parts[1], permission=permission)
            raise HTTPException(409, "Utilisez le dossier lisible configuré dans la rubrique documentaire pour les nouveaux fichiers.")
        if _storage_admin(api, session):
            return
        if len(parts) in (4, 5) and parts[0] == "itops-records":
            _, code, record_id, field = parts[:4]
            if link_owner and link_owner != (code, record_id, field):
                raise HTTPException(403, "Document hors de cette fiche.")
            require_custom_service_permission(api=api, session=session, service_code=code, permission=permission)
            if link_owner:
                return  # The caller already checked the service, category and active record.
            service = api.logs.get_custom_service(code=code)
            if _configured_document(service, root["id"], field) and api.logs.custom_service_record_exists(
                service_code=code, record_id=record_id
            ):
                return
        elif is_device_config_storage_service_code(root.get("service_code")) and not link_owner:
            if _device_storage_permission(api, session, permission):
                return
        elif permission == "read" and not link_owner and target.is_file():
            lookup = getattr(api.logs, "get_linked_file_by_stored_path", None)
            row = lookup(stored_path=str(target)) if lookup else None
            if row and row.get("owner_kind") == "custom_service_record":
                require_custom_service_permission(api=api, session=session, service_code=row["module_code"], permission="read")
                return
        raise HTTPException(403, "Accès au stockage refusé.")

    def _storage_explorer_item_response(path: Path, root_path: Path) -> StorageExplorerItemResponse:
        try:
            stat = path.stat()
            is_dir = path.is_dir()
            relative = "/".join(path.relative_to(root_path).parts)
            return StorageExplorerItemResponse(
                name=path.name,
                path=relative,
                kind="folder" if is_dir else "file",
                size_bytes=0 if is_dir else int(stat.st_size),
                modified_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            )
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Acces refuse: {path}") from exc
        except OSError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture impossible: {exc}") from exc

    @app.get("/storage/explorer/roots", response_model=list[StorageExplorerRootResponse])
    def list_storage_explorer_roots(
        service_code: str = "",
        strict_service: bool = False,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_session),
    ) -> list[StorageExplorerRootResponse]:
        normalized_service = str(service_code or "").strip()
        roots = [_storage_root_row(api)]
        roots.extend(_storage_root_row(api, target) for target in api.storage_targets.list_targets(limit=2000))
        if normalized_service:
            roots = [
                row for row in roots
                if (
                    (
                        is_device_config_storage_service_code(normalized_service)
                        and is_device_config_storage_service_code(row.get("service_code"))
                    )
                    or str(row.get("service_code") or "").strip() in (
                        {normalized_service} if strict_service else {normalized_service, "platform.storage"}
                    )
                )
            ]
        if not _storage_admin(api, _session):
            checker = getattr(api.logs, "subject_has_module_permission", None)
            modules = api.logs.list_custom_services() if checker else []
            permitted_roots = {
                entry.get("storage_root_id") for service in modules
                if checker(subject=_session.subject, module_code=custom_service_module_code(service["code"]), permission="read")
                for entry in _document_entries(service)
            }
            roots = [row for row in roots if row["id"] in permitted_roots or (
                is_device_config_storage_service_code(row["service_code"]) and _device_storage_permission(api, _session, "read")
            )]
        return [
            StorageExplorerRootResponse(**row, accessible=_storage_explorer_dir_accessible(Path(row["path"])))
            for row in roots
        ]

    @app.get("/storage/explorer/list", response_model=StorageExplorerListResponse)
    def list_storage_explorer_items(
        root_id: str,
        path: str = "",
        create_if_missing: bool = False,
        document_context: str = "",
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> StorageExplorerListResponse:
        root, folder, relative = _safe_storage_explorer_path(api, root_id=root_id, relative_path=path)
        context = _parse_storage_document_context(document_context)
        _storage_permission(api, session, root, folder, relative, "update" if create_if_missing else "read", document_context=context)
        if (str(root.get("kind") or "").strip().lower() == "local" and not relative) or create_if_missing:
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except PermissionError as exc:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Droits insuffisants sur le stockage local: {folder}",
                ) from exc
            except OSError as exc:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Creation du dossier local impossible: {exc}") from exc
        try:
            if not folder.is_dir():
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dossier introuvable.")
            children = sorted(folder.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
        except HTTPException:
            raise
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Acces refuse au dossier: {folder}") from exc
        except OSError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture du dossier impossible: {exc}") from exc
        root_path = Path(str(root.get("path") or "")).expanduser().resolve()
        items = []
        for child in children:
            if child.name.startswith("."):
                continue
            if context:
                try:
                    _storage_permission(api, session, root, child, "/".join(child.relative_to(root_path).parts),
                                        "read", document_context=context)
                except HTTPException as exc:
                    if exc.status_code != 403:
                        raise
                    continue
            items.append(_storage_explorer_item_response(child, root_path))
        parent_path = ""
        if relative:
            parent_path = "/".join(Path(relative).parent.parts)
            if parent_path == ".":
                parent_path = ""
        return StorageExplorerListResponse(
            root_id=str(root.get("id") or ""),
            root_label=str(root.get("label") or ""),
            path=relative,
            parent_path=parent_path,
            items=items,
        )

    @app.post("/storage/explorer/folders", response_model=MessageResponse)
    def create_storage_explorer_folder(
        payload: StorageExplorerFolderCreateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        name = str(payload.name or "").strip()
        if not name or any(sep in name for sep in ("/", "\\")) or name in {".", ".."}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nom de dossier invalide.")
        _root, folder, _relative = _safe_storage_explorer_path(api, root_id=payload.root_id, relative_path=payload.path)
        _storage_permission(api, session, _root, folder, _relative, "update", document_context=payload.document_context)
        if not folder.is_dir():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dossier parent introuvable.")
        _root, target, _target_relative = _safe_storage_explorer_path(
            api,
            root_id=payload.root_id,
            relative_path="/".join(part for part in [payload.path, name] if str(part or "").strip()),
        )
        _storage_permission(api, session, _root, target, _target_relative, "update", document_context=payload.document_context)
        try:
            target.mkdir(parents=False, exist_ok=False)
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Droits insuffisants pour creer le dossier: {target}") from exc
        except FileExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Un dossier ou fichier existe deja avec ce nom.") from exc
        except OSError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Creation du dossier impossible: {exc}") from exc
        return MessageResponse(message="Dossier cree.")

    @app.post("/storage/explorer/upload", response_model=MessageResponse)
    def upload_storage_explorer_file(
        payload: StorageExplorerUploadRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        _root, folder, _relative = _safe_storage_explorer_path(api, root_id=payload.root_id, relative_path=payload.path)
        _storage_permission(api, session, _root, folder, _relative, "update", document_context=payload.document_context)
        if not folder.is_dir():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dossier cible introuvable.")
        filename = Path(str(payload.filename or "upload.bin")).name.strip() or "upload.bin"
        if filename in {".", ".."}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nom de fichier invalide.")
        _root, target, _target_relative = _safe_storage_explorer_path(
            api,
            root_id=payload.root_id,
            relative_path="/".join(part for part in [payload.path, filename] if str(part or "").strip()),
        )
        _storage_permission(api, session, _root, target, _target_relative, "update", document_context=payload.document_context)
        content = _decode_base64_payload(content_base64=payload.content_base64)
        try:
            with target.open("xb") as stream:
                stream.write(content)
        except FileExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Un fichier existe deja avec ce nom.") from exc
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Droits insuffisants pour ecrire le fichier: {target}") from exc
        except OSError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Ecriture du fichier impossible: {exc}") from exc
        return MessageResponse(message="Fichier envoye.")

    @app.get("/storage/explorer/download")
    def download_storage_explorer_file(
        root_id: str,
        path: str,
        document_context: str = "",
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> FileResponse:
        _root, target, _relative = _safe_storage_explorer_path(api, root_id=root_id, relative_path=path)
        _storage_permission(api, session, _root, target, _relative, "read",
                            document_context=_parse_storage_document_context(document_context))
        if not target.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fichier introuvable.")
        return FileResponse(path=target, filename=target.name, media_type="application/octet-stream")

    @app.delete("/storage/explorer/items", response_model=MessageResponse)
    def delete_storage_explorer_item(
        payload: StorageExplorerDeleteRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        _root, target, relative = _safe_storage_explorer_path(api, root_id=payload.root_id, relative_path=payload.path)
        _storage_permission(api, session, _root, target, relative, "delete", document_context=payload.document_context)
        if not relative:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Suppression de racine interdite.")
        if not target.exists():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Element introuvable.")
        linked_files = (
            api.linked_files.list_files_under_stored_path(target)
            if target.is_dir()
            else [item for item in [api.linked_files.get_file_by_stored_path(target)] if item is not None]
        )
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Droits insuffisants pour supprimer: {target}") from exc
        except OSError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Suppression impossible: {exc}") from exc
        if target.exists():
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Suppression incomplete: {target}")
        for linked_file in linked_files:
            api.linked_files.delete_file(linked_file.id, delete_physical_file=False)
        return MessageResponse(message="Element supprime.")

    def _custom_record_document_category(field_key: str) -> str:
        return document_category(field_key)

    def _read_record_documents(api, session, service, record_ids, field_key):
        def can_read(code):
            try:
                require_custom_service_permission(api=api, session=session, service_code=code, permission="read")
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                return False
            return True
        return list_record_documents(
            api.logs, service=service, record_ids=record_ids, field_key=field_key, can_read=can_read,
        )

    @app.get("/admin/custom-services/{service_code}/records/{record_id}/document-folder")
    def get_admin_custom_service_record_document_folder(
        service_code: str, record_id: str, document_field_key: str,
        api: ApiServices = Depends(get_services), session=Depends(require_session),
    ):
        require_custom_service_permission(api=api, session=session, service_code=service_code, permission="read")
        return _record_document_destination(api, session, service_code, record_id, document_field_key)

    @app.get("/admin/custom-services/{service_code}/records/document-links")
    def list_admin_custom_service_record_document_link_summaries(
        service_code: str,
        document_field_key: str,
        record_ids: str = "",
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> dict[str, list[dict[str, object]]]:
        """Return ITops document links for the records displayed in one inventory page."""
        require_custom_service_permission(api=api, session=session, service_code=service_code, permission="read")
        service = api.logs.get_custom_service(code=str(service_code or "").strip().lower())
        if service is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service introuvable.")
        requested_ids = {
            value.strip()
            for value in str(record_ids or "").split(",")
            if value.strip()
        }
        if not requested_ids:
            return {}
        if len(requested_ids) > 500:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Trop de fiches demandees.")
        return _read_record_documents(api, session, service, sorted(requested_ids), document_field_key)

    @app.get("/admin/custom-services/{service_code}/records/{record_id}/document-links")
    def list_admin_custom_service_record_document_links(
        service_code: str,
        record_id: str,
        document_field_key: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[dict[str, object]]:
        require_custom_service_permission(api=api, session=session, service_code=service_code, permission="read")
        service = api.logs.get_custom_service(code=str(service_code or "").strip().lower())
        if service is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service introuvable.")
        owner_id = str(record_id or "").strip()
        return _read_record_documents(api, session, service, [owner_id], document_field_key)[owner_id]

    @app.post("/admin/custom-services/{service_code}/records/{record_id}/document-links")
    def create_admin_custom_service_record_document_link(
        service_code: str,
        record_id: str,
        payload: CustomServiceDocumentLinkRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> dict[str, object]:
        require_custom_service_permission(api=api, session=session, service_code=service_code, permission="update")
        service = api.logs.get_custom_service(code=str(service_code or "").strip().lower())
        if service is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service introuvable.")
        if not _configured_document(service, payload.root_id, payload.document_field_key):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Rubrique ou racine documentaire non configuree pour ce module.")
        root, target, relative_path = _safe_storage_explorer_path(api, root_id=payload.root_id, relative_path=payload.path)
        _storage_permission(api, session, root, target, relative_path, "update", link_owner=(service_code, record_id, payload.document_field_key))
        if not target.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fichier a lier introuvable.")
        try:
            file_stat = target.stat()
        except OSError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture du fichier impossible: {exc}") from exc
        with api.logs.document_link_transaction(service_code=service_code, record_id=record_id) as store:
            if store is None:
                raise HTTPException(status_code=404, detail="Fiche introuvable.")
            guard = getattr(store, "require_no_sending_record_reminder", None)
            if callable(guard):
                try:
                    guard(module_code=service_code, record_id=record_id)
                except ValueError as exc:
                    raise HTTPException(409, str(exc)) from exc
            category = _custom_record_document_category(payload.document_field_key)
            link_id = uuid.uuid4().hex
            row = store.upsert_linked_file(
                create_only=True,
                file_id=link_id,
                owner_kind="custom_service_record",
                owner_id=str(record_id or "").strip(),
                module_code=str(service.get("code") or service_code),
                category=category,
                filename=target.name,
                stored_path=str(target),
                size_bytes=int(file_stat.st_size),
                detail=str(root.get("label") or ""),
                metadata_json=json.dumps({
                    "root_id": payload.root_id,
                    "path": relative_path,
                    "original_filename": str(payload.original_filename or target.name).strip() or target.name,
                }, ensure_ascii=False),
                sync_status="remote",
                created_by=str(session.subject or ""),
            )
            if row["id"] != link_id:
                if (row["owner_kind"], row["module_code"], row["owner_id"], row["category"]) != (
                    "custom_service_record", service["code"], record_id, category
                ):
                    raise HTTPException(status_code=409, detail="Ce fichier est déjà lié à une autre fiche ou rubrique.")
                return row
            record = store.list_custom_service_records(service_code=service_code, record_id=record_id)[0]
            updated = _execute_custom_service_automation_event(
                store, service=service, record=record,
                event={"type": "document_linked", "field_key": str(payload.document_field_key or "").strip(),
                       "linked_at": str(row.get("created_at") or row.get("updated_at") or "")[:10] or datetime.now().date().isoformat(),
                       "source": "manual"},
                authorize=lambda code, permission: require_custom_service_permission(api=api, session=session, service_code=code, permission=permission),
                actor=session.subject,
            )
            journal_document_event(store, service_code=service_code, record_id=record_id,
                                   row=row, event_type="document_linked", actor=session.subject)
            return {**row, "automation_information": updated["automation_information"]} if updated.get("automation_information") else dict(row)

    @app.delete("/admin/custom-services/{service_code}/records/{record_id}/document-links/{file_id}", response_model=MessageResponse)
    def delete_admin_custom_service_record_document_link(
        service_code: str,
        record_id: str,
        file_id: str,
        delete_physical_file: bool = Query(default=False),
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        require_custom_service_permission(api=api, session=session, service_code=service_code, permission="update")
        if delete_physical_file:
            require_custom_service_permission(api=api, session=session, service_code=service_code, permission="delete")
        service = api.logs.get_custom_service(code=str(service_code or "").strip().lower())
        if service is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service introuvable.")
        row = api.logs.get_linked_file(file_id=str(file_id or "").strip())
        if not row or (row["owner_kind"], row["module_code"], row["owner_id"]) != (
            "custom_service_record", service["code"], record_id
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lien documentaire introuvable.")
        def resolve_target(row):
            metadata = row.get("metadata") or {}
            if not metadata.get("root_id") or not metadata.get("path"):
                raise HTTPException(409, "Emplacement du document inconnu. La dissociation reste possible.")
            _, target, _ = _safe_storage_explorer_path(
                api, root_id=metadata["root_id"], relative_path=metadata["path"]
            )
            if target != Path(row["stored_path"]):
                raise HTTPException(409, "Le chemin de stockage du document a changé.")
            return target

        try:
            remove_record_document(api.logs, service=service, record_id=record_id, file_id=file_id,
                                   actor=session.subject, resolve_target=resolve_target if delete_physical_file else None)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, "Droits insuffisants pour supprimer le fichier.") from exc
        except OSError as exc:
            raise HTTPException(500, f"Suppression du fichier impossible : {exc}") from exc
        return MessageResponse(message="Fichier et lien supprimes." if delete_physical_file else "Fichier dissocie de la fiche.")

    @app.get("/config-files/latest-download")
    def download_latest_config_file(
        device_type: str,
        device_name: str,
        device_ip: str,
        device_id: str = "",
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> FileResponse:
        dtype = str(device_type or "").strip().lower()
        if not dtype:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Type de device manquant.")
        if not api.model.is_config_download_type(dtype):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce type ne gere pas les fichiers de configuration.")
        imported = api.device_config_files.latest_imported_config_file(
            device_type=dtype,
            device_id=str(device_id or "").strip(),
            device_name=str(device_name or "").strip(),
        )
        if imported and Path(imported.path).is_file():
            source = Path(imported.path)
            return FileResponse(path=source, filename=source.name, media_type="application/octet-stream")
        backup = api.device_config_files.find_latest_backup_file(
            device_name=str(device_name or "").strip(),
            device_ip=str(device_ip or "").strip(),
        )
        if backup and backup.is_file():
            return FileResponse(path=backup, filename=backup.name, media_type="application/octet-stream")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucun fichier de configuration assigne a ce device.")

    @app.post("/config-files/import", response_model=MessageResponse)
    def import_config_file(
        payload: ConfigFileImportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_monitoring_module),
    ) -> MessageResponse:
        dtype = str(payload.device_type or "").strip().lower()
        dname = str(payload.device_name or "").strip()
        if not dtype or not dname:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Type ou nom de device manquant.")
        if not api.model.is_config_download_type(dtype):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce type ne gere pas les fichiers de configuration.")
        type_label = str(api.model.type_definitions.get(dtype, {}).get("label", dtype))
        suffix = Path(str(payload.filename or "")).suffix or ".cfg"
        tmp_dir = Path(tempfile.gettempdir())
        tmp_path = tmp_dir / f"nmp_cfg_upload_{uuid.uuid4().hex}{suffix}"
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        try:
            tmp_path.write_bytes(raw_bytes)
            created_at = api.config_storage.file_created_at(tmp_path)
            imported = api.device_config_files.import_config_file(
                device_type=dtype,
                device_type_label=type_label,
                device_id=str(payload.device_id or "").strip(),
                device_name=dname,
                device_ip=str(payload.device_ip or "").strip(),
                source_file=tmp_path,
                detail=str(payload.detail or "").strip(),
                created_by=str(getattr(_session, "subject", "") or ""),
                stamp_dt=created_at,
            )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Import impossible: {exc}") from exc
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
        return MessageResponse(message=f"Version importee: {imported.path}")


def _register_admin_routes(app: FastAPI, get_services, require_session) -> None:
    @app.get("/password-inventory")
    def password_inventory(api: ApiServices = Depends(get_services), session=Depends(require_session)):
        subject = str(getattr(session, "subject", "") or "").strip()
        checker = getattr(api.logs, "subject_has_module_permission", None)
        def permitted(code: str, permission: str) -> bool:
            if subject.lower() == "sa":
                return True
            modules = (custom_service_module_code(code),)
            return callable(checker) and any(checker(subject=subject, module_code=module, permission=permission) for module in modules)
        def inventory_permission(permission: str) -> bool:
            return subject.lower() == "sa" or (callable(checker) and any(checker(subject=subject, module_code=module, permission=permission) for module in ("network_equipment", "monitoring")))
        def can_view(code: str) -> bool:
            return permitted(code, "credentials_view")
        def can_manage(code: str) -> bool:
            return permitted(code, "credentials_manage")
        services = list(api.logs.list_custom_services() or [])
        can_view_devices = inventory_permission("credentials_view")
        devices = list(api.model.list_devices() or []) if can_view_devices else []
        from monitoring.services.ssh_policies import protected_access
        restricted = _restricted_device_secrets(api, session) if devices else set()

        def visible_credentials(dtype, device_id, access):
            if protected_access(restricted, device_id, access):
                return {}
            return api.model._device_service.get_access_credentials(dtype=dtype, device_id=device_id, access=access)

        return build_password_inventory(
            devices=devices, custom_services=services, can_view_devices=can_view_devices, can_manage_devices=inventory_permission("credentials_manage"), can_view=can_view, can_manage=can_manage,
            device_credentials=visible_credentials,
            custom_records=lambda code: api.logs.list_custom_service_records(service_code=code),
            custom_password_exists=lambda code, record_id: bool(_custom_service_record_password(code, record_id)),
        )

    def require_module_activation_admin(*, api: ApiServices, session) -> None:
        if not _subject_has_role(
            api=api,
            subject=str(getattr(session, "subject", "") or ""),
            role_code="admin",
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Le role admin est requis pour activer ou desactiver un module.")

    def require_owned_custom_service_permission(*, api: ApiServices, session, service_code: str, permission: str, service: dict | None = None) -> None:
        subject = str(getattr(session, "subject", "") or "").strip().lower()
        owner = str((service or _get_custom_service_or_404(api, service_code)).get("owner_subject") or "").strip().lower()
        is_admin = subject == "sa" or _subject_has_role(api=api, subject=subject, role_code="admin")
        if not can_manage_owned_custom_service(
            subject=subject, owner_subject=owner,
            is_admin=is_admin,
            granted_permissions=(), permission=permission,
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Droit de gestion requis sur votre module.")

    def require_custom_service_definition_permission(*, api: ApiServices, session, service_code: str, service: dict | None = None) -> None:
        try:
            require_owned_custom_service_permission(
                api=api, session=session, service_code=service_code, permission="update", service=service,
            )
        except HTTPException as exc:
            if exc.status_code != status.HTTP_403_FORBIDDEN:
                raise
            require_custom_service_permission(api=api, session=session, service_code=service_code, permission="configure")

    def require_custom_service_import_permission(*, api: ApiServices, session, service_code: str, service: dict) -> None:
        require_custom_service_permission(api=api, session=session, service_code=service_code, permission="import")

    def can_view_custom_service_credentials(*, api: ApiServices, session, service_code: str) -> bool:
        checker = getattr(api.logs, "subject_has_module_permission", None)
        subject = str(getattr(session, "subject", "") or "").strip()
        return bool(checker(
            subject=subject,
            module_code=custom_service_module_code(service_code),
            permission="credentials_view",
        )) if callable(checker) else False

    def _relation_entity_module_code(*, api: ApiServices, service_code: str) -> str:
        """Return the access module that protects a relation endpoint entity."""
        entity_code = _normalize_relation_entity_code(api, service_code)
        return relation_entity_module_code(entity_code)

    def _has_relation_entity_permission(*, api: ApiServices, session, service_code: str, permission: str = "read") -> bool:
        checker = getattr(api.logs, "subject_has_module_permission", None)
        subject = str(getattr(session, "subject", "") or "").strip()
        if subject.lower() == "sa":
            return True
        return bool(checker(
            subject=subject,
            module_code=_relation_entity_module_code(api=api, service_code=service_code),
            permission=permission,
        )) if callable(checker) else False

    def require_relation_entity_permission(*, api: ApiServices, session, service_code: str, permission: str = "read") -> None:
        if not _has_relation_entity_permission(api=api, session=session, service_code=service_code, permission=permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Droit '{permission}' requis pour le module '{service_code}'.")

    def _get_relation_for_entity_or_404(*, api: ApiServices, service_code: str, relation_id: int) -> dict:
        entity_code = _normalize_relation_entity_code(api, service_code)
        relation = next((
            dict(item or {})
            for item in list(api.logs.list_custom_service_relations(service_code=entity_code) or [])
            if int(item.get("id") or 0) == int(relation_id or 0)
            and entity_code in {
                _normalize_relation_entity_code(api, item.get("source_service_code") or ""),
                _normalize_relation_entity_code(api, item.get("target_service_code") or ""),
            }
        ), None)
        if relation is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relation introuvable.")
        return relation

    def require_relation_read_access(*, api: ApiServices, session, service_code: str, relation_id: int) -> dict:
        """Require visibility of both ends before exposing relation links."""
        relation = _get_relation_for_entity_or_404(api=api, service_code=service_code, relation_id=relation_id)
        require_relation_entity_permission(api=api, session=session, service_code=relation["source_service_code"])
        require_relation_entity_permission(api=api, session=session, service_code=relation["target_service_code"])
        return relation

    def require_linked_module_read(api, session, current_code, relation):
        source = _normalize_relation_entity_code(api, relation["source_service_code"])
        target = _normalize_relation_entity_code(api, relation["target_service_code"])
        linked_code = target if current_code == source else source
        require_relation_entity_permission(api=api, session=session, service_code=linked_code)

    def require_relation_link_update(api, session, service_code, relation_id):
        current = _normalize_relation_entity_code(api, service_code)
        require_relation_entity_permission(api=api, session=session, service_code=current, permission="update")
        relation = _get_relation_for_entity_or_404(api=api, service_code=current, relation_id=relation_id)
        require_linked_module_read(api, session, current, relation)

    def readable_template_service(api, session, service_code):
        require_relation_entity_permission(api=api, session=session, service_code=service_code)
        service = api.logs.get_custom_service(code=service_code)
        if not service:
            raise HTTPException(404, "Module introuvable.")
        return service

    @app.get("/notifications/templates/context/{service_code}")
    def record_template_catalog(service_code: str, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        service_code = service_code.strip().lower()
        service = readable_template_service(api, session, service_code)
        definitions = {service_code: service}
        fields = record_template_fields(service, "record.fields", service["label"])
        for relation in api.logs.list_custom_service_relations(service_code=service_code):
            if not relation.get("is_active", True):
                continue
            source, target = relation["source_service_code"], relation["target_service_code"]
            other = target if source == service_code else source
            if other not in definitions:
                readable = _has_relation_entity_permission(api=api, session=session, service_code=other)
                definitions[other] = api.logs.get_custom_service(code=other) if readable else None
            definition = definitions[other]
            if definition:
                label = relation.get("display_label") or relation.get("verb") or other
                fields.extend(record_template_fields(definition, f"relation.{relation['id']}", f"{label} · {definition['label']}"))
        return fields

    def render_record_template(service_code, payload, api, session, *, for_draft=False):
        service_code = service_code.strip().lower()
        service = readable_template_service(api, session, service_code)
        records = api.logs.list_custom_service_records(service_code=service_code, record_id=payload.record_id)
        if not records:
            raise HTTPException(404, "Fiche introuvable.")

        origin = {}

        def linked(relation_id):
            relation = require_relation_read_access(api=api, session=session, service_code=service_code, relation_id=relation_id)
            if not relation.get("is_active", True):
                raise ValueError("Relation inactive.")
            rows = api.logs.list_custom_service_record_relation_links(
                service_code=service_code, record_id=payload.record_id, relation_id=relation_id, require_single=True,
            )
            if len(rows) != 1:
                raise ValueError("La relation doit désigner exactement une fiche.")
            definition = readable_template_service(api, session, rows[0]["linked_service_code"])
            origin["relation_id"] = str(relation_id)
            origin["linked_service_code"] = rows[0]["linked_service_code"]
            return definition, rows[0]["linked_record"]

        try:
            rendered = render_record_preview(payload, records[0], service, linked, allow_empty_recipient=for_draft)
            if for_draft:
                rendered["original_values"] = {**rendered, **origin}
            return rendered
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/notifications/templates/context/{service_code}/preview")
    def preview_record_template(service_code: str, payload: RecordTemplatePreviewRequest, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        return render_record_template(service_code, payload, api, session)

    mail_path = "/admin/custom-services/{service_code}/records/{record_id}/mail"

    def mail_access(api, session, service_code):
        require_custom_service_permission(api=api, session=session, service_code=service_code, permission="update")
        require_relation_entity_permission(api=api, session=session, service_code=service_code)

    def require_record_mail_enabled(api, service_code):
        service = api.logs.get_custom_service(code=service_code)
        if not service or not record_mail_config(service)["enabled"]:
            raise HTTPException(409, "Les courriers depuis les fiches sont désactivés dans les paramètres de ce module.")

    def mail_linked_module(request):
        if request and request.get("action_code") in {"record_mail", REMINDER_ACTION}:
            return (request.get("original_values") or {}).get("linked_service_code", "")
        return ""

    def require_mail_snapshot_access(api, session, request):
        linked = mail_linked_module(request)
        if linked:
            require_relation_entity_permission(api=api, session=session, service_code=linked)

    def current_record_mail(api, session, service_code, record_id, revision=None, reminder_id=""):
        draft = api.logs.get_provider_request(request_id=reminder_id or api.logs.record_mail_id(service_code, record_id))
        if reminder_id and (not draft or draft["action_code"] != REMINDER_ACTION or draft["module_code"] != service_code or draft["record_id"] != record_id):
            raise HTTPException(404, "Relance introuvable pour cette fiche.")
        require_mail_snapshot_access(api, session, draft)
        if revision is not None and revision != len(draft["events"] if draft else []):
            raise HTTPException(409, "Le courrier a changé. Rouvrez son aperçu.")
        return draft

    def change_mail(api, session, service_code, record_id, action, revision, content=None, reminder_id=""):
        kwargs = dict(module_code=service_code, record_id=record_id, actor=session.subject,
                      action=action, revision=revision, content=content)
        try:
            if reminder_id:
                return api.logs.change_record_mail(**kwargs, reminder_id=reminder_id)
            event_type = {"prepare": "mail_prepared", "delivered": "mail_sent", "verified": "mail_sent"}.get(action)
            service = api.logs.get_custom_service(code=service_code) if event_type else None
            rules = _custom_service_config(service or {}).get("automation_rules", [])
            if not any(r.get("enabled", True) and r.get("trigger", {}).get("type") == event_type for r in rules):
                return api.logs.change_record_mail(**kwargs)
            with api.logs.record_automation_transaction(service_code=service_code, record_id=record_id) as store:
                if store is None:
                    raise ValueError("Fiche source indisponible.")
                mail = store.change_record_mail(**kwargs)
                record, = store.list_custom_service_records(service_code=service_code, record_id=record_id)
                _execute_custom_service_automation_event(store, service=service, record=record,
                    event={"type": event_type, "source": "manual", "sent_at": mail["sent_at"][:10]},
                    authorize=lambda code, permission: require_custom_service_permission(api=api, session=session, service_code=code, permission=permission),
                    actor=session.subject)
                return mail
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get(mail_path)
    def record_mail_context(service_code: str, record_id: str, reminder_id: str = "", api: ApiServices = Depends(get_services), session=Depends(require_session)):
        mail_access(api, session, service_code)
        templates = api.logs.list_notification_templates(module_code=service_code, task_type="record:preview", limit=1000)
        draft = current_record_mail(api, session, service_code, record_id, reminder_id=reminder_id)
        return {"templates": [{"code": t["code"], "label": t["label"]} for t in templates], "draft": draft,
                "config": record_mail_config(api.logs.get_custom_service(code=service_code) or {})}

    def mail_template(api, service_code, code):
        template = api.logs.get_notification_template(code=code)
        if not template or not template["is_active"] or template["module_code"] != service_code or template["task_type"] != "record:preview":
            raise HTTPException(422, "Choisissez un modèle de courrier actif de ce module.")
        return template

    @app.post(mail_path + "/prepare")
    def prepare_record_mail(service_code: str, record_id: str, payload: RecordMailPrepare, reminder_id: str = "", api: ApiServices = Depends(get_services), session=Depends(require_session)):
        mail_access(api, session, service_code)
        require_record_mail_enabled(api, service_code)
        current_record_mail(api, session, service_code, record_id, payload.revision, reminder_id)
        template = mail_template(api, service_code, payload.template_code)
        preview = RecordTemplatePreviewRequest(record_id=record_id, recipient=payload.recipient,
            subject_template=template["subject_template"], body_template=template["body_template"])
        content = render_record_template(service_code, preview, api, session, for_draft=True)
        if len(content["subject"]) > 255 or len(content["body"].encode()) > 65535:
            raise HTTPException(422, "Le courrier dépasse la taille autorisée.")
        content["target_value"] = template["code"]
        return change_mail(api, session, service_code, record_id, "prepare", payload.revision, content, reminder_id)

    @app.post(mail_path + "/cancel")
    def cancel_record_mail(service_code: str, record_id: str, revision: int, reminder_id: str = "", api: ApiServices = Depends(get_services), session=Depends(require_session)):
        mail_access(api, session, service_code)
        current_record_mail(api, session, service_code, record_id, revision, reminder_id)
        return change_mail(api, session, service_code, record_id, "cancel", revision, reminder_id=reminder_id)

    @app.post(mail_path + "/retry")
    def retry_record_mail(service_code: str, record_id: str, revision: int, reminder_id: str = "",
                          api: ApiServices = Depends(get_services), session=Depends(require_session)):
        mail_access(api, session, service_code)
        current_record_mail(api, session, service_code, record_id, revision, reminder_id)
        return change_mail(api, session, service_code, record_id, "retry", revision, reminder_id=reminder_id)

    @app.post(mail_path + "/{decision}")
    def edit_record_mail(service_code: str, record_id: str, decision: str, payload: RecordMailEdit, reminder_id: str = "", api: ApiServices = Depends(get_services), session=Depends(require_session)):
        mail_access(api, session, service_code)
        if decision not in {"save", "approve"}:
            raise HTTPException(404, "Action inconnue.")
        if decision == "approve":
            require_record_mail_enabled(api, service_code)
        draft = current_record_mail(api, session, service_code, record_id, payload.revision, reminder_id)
        if not draft or draft["status"] != "awaiting_approval":
            raise HTTPException(409, "Ce courrier n’est plus en attente de validation.")
        template = mail_template(api, service_code, draft["target_value"])
        origin = draft["original_values"]
        if origin.get("relation_id"):
            require_relation_read_access(api=api, session=session, service_code=service_code, relation_id=int(origin["relation_id"]))
        try:
            content = edited_record_mail(draft, recipient=payload.recipient, subject=payload.subject,
                                         body=payload.body, approve=decision == "approve")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if decision == "approve":
            settings = mail_template_settings(api.settings_service.get(), template)
            try:
                copies = mail_template_cc(settings, template, sender_kind="provider")
            except ValueError as exc:
                raise HTTPException(422, "Vérifiez les adresses en copie du modèle ou des paramètres mail.") from exc
            if not str(settings.smtp_host or "").strip():
                raise HTTPException(409, "Configurez SMTP avant d’envoyer le courrier.")
            service = api.logs.get_custom_service(code=service_code)
            rules = _custom_service_config(service or {}).get("automation_rules", [])
            if not reminder_id and any(r.get("enabled", True) and r.get("trigger", {}).get("type") == "mail_sent" for r in rules):
                with api.logs.record_automation_transaction(service_code=service_code, record_id=record_id) as store:
                    if store is None:
                        raise HTTPException(404, "Fiche source indisponible.")
                    record, = store.list_custom_service_records(service_code=service_code, record_id=record_id)
                    _execute_custom_service_automation_event(store, service=service, record=record, validate_only=True,
                        event={"type": "mail_sent", "source": "manual", "sent_at": datetime.now(timezone.utc).date().isoformat()},
                        authorize=lambda code, permission: require_custom_service_permission(api=api, session=session, service_code=code, permission=permission))
        updated = change_mail(api, session, service_code, record_id, decision, payload.revision, content, reminder_id)
        if decision == "save":
            return updated
        revision = payload.revision + 1
        try:
            send_alert_email(updated["subject"], updated["body"], settings=settings, recipients=[updated["recipient"]], sender_kind="provider",
                             cc=copies)
            outcome = "delivered"
        except Exception as exc:
            log_with_timestamp(f"Remise du courrier {updated['id']} à vérifier ({type(exc).__name__}).", level="WARNING")
            outcome = "uncertain"
        try:
            result = change_mail(api, session, service_code, record_id, outcome, revision, reminder_id=reminder_id)
        except Exception as exc:
            log_with_timestamp(f"Confirmation du courrier {updated['id']} indisponible ({type(exc).__name__}).", level="WARNING")
            raise HTTPException(503, "Confirmation indisponible. Vérifiez la remise dans la messagerie avant toute autre action.") from exc
        if outcome == "uncertain":
            raise HTTPException(502, "Remise du courrier à vérifier dans le suivi des demandes.")
        return result

    @app.post("/followups/{request_id}/reminder-decision", response_model=ProviderRequestResponse)
    def decide_record_reminder(request_id: str, payload: RecordReminderDecision,
                               api: ApiServices = Depends(get_services), session=Depends(require_session)):
        request = api.logs.get_provider_request(request_id=request_id)
        if not request or request["action_code"] != REMINDER_ACTION:
            raise HTTPException(404, "Relance introuvable.")
        mail_access(api, session, request["module_code"])
        require_mail_snapshot_access(api, session, request)
        try:
            with api.logs.record_automation_transaction(service_code=request["module_code"], record_id=request["record_id"]) as store:
                if store is None:
                    raise ValueError("Fiche source indisponible.")
                current = store.get_provider_request(request_id=request_id)
                require_current_reminder(store, current, allow_deferred=True)
                return store.decide_record_mail_reminder(request_id=request_id, revision=payload.revision,
                    decision="deferred" if payload.decision == "defer" else "ignored", actor=session.subject,
                    due_at=payload.due_at, note=payload.note)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    def _expand_role_read_dependencies(*, api: ApiServices, module_codes: list[str], module_permissions: dict[str, list[str]]) -> tuple[list[str], dict[str, list[str]]]:
        """Grant read access to every relation endpoint needed to inspect a record.

        The assignment is derived from the live relation graph, never from a
        module-specific list.  It only adds `read`, so granting access to a
        module can never silently grant a write or administration permission.
        """
        module_rows = list(getattr(api.logs, "list_auth_modules", lambda: [])() or [])
        module_by_entity: dict[str, str] = {"utilisateurs": "directory_agents", "services": "directory_services"}
        for row in module_rows:
            route = str(row.get("route_path") or "").strip().lower()
            code = str(row.get("code") or "").strip().lower()
            if route.startswith("/#service="):
                module_by_entity[route.split("=", 1)[1].strip()] = code
        permissions = {
            str(code or "").strip().lower(): set(normalize_module_permissions(values))
            for code, values in dict(module_permissions or {}).items()
            if str(code or "").strip()
        }
        selected = {str(code or "").strip().lower() for code in list(module_codes or []) if str(code or "").strip()}
        selected.update(permissions)
        selected_readable_entities = {
            entity for entity, code in module_by_entity.items()
            if "read" in permissions.get(code, set())
        }
        relations = [row for row in list(getattr(api.logs, "list_custom_service_relations", lambda **_kwargs: [])() or []) if bool(row.get("is_active", True))]
        for relation in relations:
            source = _normalize_relation_entity_code(api, relation.get("source_service_code") or "")
            target = _normalize_relation_entity_code(api, relation.get("target_service_code") or "")
            if not source or not target or (source not in selected_readable_entities and target not in selected_readable_entities):
                continue
            for entity in (source, target):
                module_code = module_by_entity.get(entity)
                if not module_code:
                    continue
                selected.add(module_code)
                permissions.setdefault(module_code, set()).add("read")
        return sorted(selected), {code: sorted(values) for code, values in permissions.items() if code in selected}

    def _normalize_single_role(role_codes: list[str]) -> list[str]:
        for item in role_codes or []:
            normalized = str(item or "").strip().lower()
            if normalized:
                return [normalized]
        return []

    def _subject_has_role(*, api: ApiServices, subject: str, role_code: str) -> bool:
        checker = getattr(api.logs, "subject_has_auth_role", None)
        if callable(checker):
            return bool(checker(subject=subject, role_code=role_code))
        lister = getattr(api.logs, "list_auth_users", None)
        if not callable(lister):
            return False
        normalized_subject = str(subject or "").strip().lower()
        normalized_role = str(role_code or "").strip().lower()
        for row in lister():
            if str(row.get("subject") or "").strip().lower() != normalized_subject:
                continue
            roles = [str(code or "").strip().lower() for code in (row.get("role_codes") or [])]
            return normalized_role in roles
        return False

    def _subject_has_any_module(*, api: ApiServices, subject: str, module_codes: list[str]) -> bool:
        checker = getattr(api.logs, "subject_has_module", None)
        if not callable(checker):
            return False
        normalized_subject = str(subject or "").strip().lower()
        for code in module_codes:
            normalized_code = str(code or "").strip().lower()
            if not normalized_code:
                continue
            if bool(checker(subject=normalized_subject, module_code=normalized_code)):
                return True
        return False

    def require_role_manager_role(
        session=Depends(require_session),
        api: ApiServices = Depends(get_services),
    ):
        normalized_subject = str(getattr(session, "subject", "") or "").strip().lower()
        if normalized_subject == "sa":
            return session
        if not _subject_has_role(api=api, subject=normalized_subject, role_code="admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Seul le role admin peut gerer les roles.")
        return session

    from monitoring.api.collectors import register_collectors
    def require_snmp_config(session=Depends(require_session), api=Depends(get_services)):
        if api.logs.subject_has_module_permission(subject=session.subject, module_code="snmp", permission="configure"):
            return session
        return require_role_manager_role(session=session, api=api)

    def require_snmp_accounts(session=Depends(require_role_manager_role), api=Depends(get_services)):
        for permission in ("read", "credentials_view"):
            require_custom_service_permission(api=api, session=session, service_code="technical_accounts", permission=permission)
        return session

    @app.get("/collectors/accounts/{record_id}/identity")
    def technical_identity(record_id: str, request: Request, session=Depends(require_snmp_accounts)):
        try:
            result = request.app.state.collector.technical_identity(record_id)
        except KeyError:
            raise HTTPException(404, "Compte ou identifiant indisponible.") from None
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    def require_account_management(session=Depends(require_snmp_accounts), api=Depends(get_services)):
        for permission in ("update", "credentials_manage"):
            require_custom_service_permission(api=api, session=session, service_code="technical_accounts", permission=permission)
        return session

    @app.put("/collectors/accounts/{record_id}/identity")
    def save_technical_identity(record_id: str, payload: dict, request: Request,
                                session=Depends(require_account_management)):
        from monitoring.services.collector_service import Conflict
        try:
            revision = request.app.state.collector.set_technical_identity(
                record_id, payload.get("value"), payload.get("revision"), session.subject)
            return {"revision": revision}
        except Conflict:
            raise HTTPException(409, "Configuration modifiée. Rouvrez la fiche.") from None
        except PermissionError:
            raise HTTPException(403, "Accès refusé.") from None
        except (ValueError, KeyError, TypeError):
            raise HTTPException(422, "Vérifiez les identifiants et les équipements associés. Pour revenir en Standard, retirez les associations de collecte du compte.") from None

    @app.get("/collectors/accounts")
    def list_snmp_accounts(request: Request, session=Depends(require_snmp_accounts)):
        return JSONResponse(request.app.state.collector.account_inventory(), headers={"Cache-Control": "no-store"})

    @app.post("/collectors/accounts/{code}/{field}/reveal")
    def reveal_snmp_account(code: str, field: str, payload: DeviceCredentialRevealRequest, request: Request,
                            session=Depends(require_snmp_accounts), api=Depends(get_services)):
        verify_credential_session(api, session, payload)
        try:
            password = request.app.state.collector.account_secret(code, field)
        except KeyError:
            raise HTTPException(status_code=404, detail="Identifiant de collecte indisponible.") from None
        return JSONResponse({"device_password": password}, headers={"Cache-Control": "no-store"})

    from monitoring.api.collector_deployment import register_deployment

    # Specific POST routes must precede /collectors/{operation}.
    register_deployment(app, require_account_management)
    register_collectors(app, require_role_manager_role, require_snmp_config, require_session)

    def require_user_manager_access(
        session=Depends(require_session),
        api: ApiServices = Depends(get_services),
    ):
        subject = str(session.subject or "").strip().lower()
        if _subject_has_role(api=api, subject=subject, role_code="admin"):
            return session
        if _subject_has_any_module(api=api, subject=subject, module_codes=["users_admin"]):
            return session
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acces refuse a la gestion des utilisateurs.")

    def require_admin_role_for_privileged_user_change(*, api: ApiServices, session, role_codes) -> None:
        if "admin" not in {str(code or "").strip().lower() for code in role_codes}:
            return
        subject = str(getattr(session, "subject", "") or "").strip().lower()
        if subject != "sa" and not _subject_has_role(api=api, subject=subject, role_code="admin"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Le role admin est requis pour gerer un compte administrateur.")

    @app.get("/admin/security/vault", response_model=SecretsVaultStatusResponse)
    def get_secrets_vault_status(_session=Depends(require_role_manager_role)) -> SecretsVaultStatusResponse:
        return SecretsVaultStatusResponse(**_secrets_store().vault_status())

    @app.post("/admin/security/vault/initialize", response_model=SecretsVaultStatusResponse)
    def initialize_local_secrets_vault(_session=Depends(require_role_manager_role)) -> SecretsVaultStatusResponse:
        try:
            return SecretsVaultStatusResponse(**_secrets_store().initialize_local_vault())
        except RuntimeError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    @app.post("/admin/security/vault/test", response_model=MessageResponse)
    def test_secrets_vault(_session=Depends(require_role_manager_role)) -> MessageResponse:
        try:
            _secrets_store().test_vault_access()
        except RuntimeError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
        return MessageResponse(message="Coffre de secrets accessible et chiffre correctement.")

    @app.post("/admin/database/maintenance/audit")
    def audit_database(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ):
        from monitoring.services.database_maintenance import AuditBusy, run_audit

        try:
            return run_audit(api.logs)
        except AuditBusy as exc:
            raise HTTPException(409, "Un audit de la base est déjà en cours.") from exc

    from monitoring.services import maintenance_treatments as treatments

    def maintenance_call(operation, *args):
        try:
            return operation(*args)
        except treatments.MaintenanceConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, "Traitement refusé. Vérifiez les données puis relancez l’audit.") from exc

    def delete_record_data(store, code, record_id, subject):
        try:
            deleted = store.delete_custom_service_record(
                service_code=code, record_id=record_id, changed_by=str(subject or ""),
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(500, "Suppression de la fiche impossible.") from exc
        if not deleted:
            raise HTTPException(404, "Fiche introuvable.")
        cancel = getattr(store, "cancel_notification_tasks_for_source", None)
        if callable(cancel):
            cancel(source_service_code=code, source_record_id=record_id)

    def clear_deleted_credentials(service, record_id):
        if service.get("credentials_enabled"):
            _store_custom_service_record_password(service["code"], record_id, "")

    def maintenance_delete_service(api, session, action):
        if action.kind == "orphan_links":
            require_relation_entity_permission(api=api, session=session, service_code=action.module, permission="update")
            require_relation_entity_permission(api=api, session=session, service_code=action.target)
            return None
        if action.kind in {"legacy_gps", "empty_legacy"}:
            for permission in ("read", "update"):
                require_custom_service_permission(api=api, session=session, service_code=action.module, permission=permission)
            return None
        if action.kind not in {"delete_record", "legacy_duplicates"}:
            return None
        if MariaDBFileManager.is_relation_system_entity_code(action.module):
            raise HTTPException(403, "Utilisez la gestion de l’annuaire pour cette fiche.")
        service = _get_custom_service_or_404(api, action.module)
        for permission in ("read", "delete"):
            require_custom_service_permission(api=api, session=session, service_code=service["code"], permission=permission)
        return service

    @app.get("/admin/database/maintenance/records")
    def maintenance_records(module: str, kind: str, field: str, response: Response, target: str = "",
                            api: ApiServices = Depends(get_services), session=Depends(require_role_manager_role)):
        from monitoring.services.database_maintenance import affected_records

        response.headers["Cache-Control"] = "no-store"
        if kind == "orphan_links":
            for code in (module, target):
                require_relation_entity_permission(api=api, session=session, service_code=code)
            return maintenance_call(treatments.link_details, api.logs, module, target)
        service = _get_custom_service_or_404(api, module)
        require_custom_service_permission(api=api, session=session, service_code=service["code"], permission="read")
        return affected_records(api.logs, service, kind=kind, field=field, target=target)

    @app.post("/admin/database/maintenance/preview")
    def preview_maintenance(payload: MaintenanceAction, api: ApiServices = Depends(get_services),
                            _session=Depends(require_role_manager_role)):
        maintenance_delete_service(api, _session, payload)
        return maintenance_call(treatments.preview, api.logs, payload)

    @app.post("/admin/database/maintenance/apply")
    def apply_maintenance(payload: MaintenanceApply, api: ApiServices = Depends(get_services),
                          session=Depends(require_role_manager_role)):
        service = maintenance_delete_service(api, session, payload.action)
        if service is None:
            return maintenance_call(treatments.apply, api.logs, session, payload)

        def delete(store, code, record_id):
            delete_record_data(store, code, record_id, session.subject)

        result = maintenance_call(treatments.apply, api.logs, session, payload, delete)
        if payload.action.kind == "delete_record":
            clear_deleted_credentials(service, payload.action.record_id)
        return result

    @app.post("/admin/database/backup")
    def download_database_backup(
        payload: DatabaseBackupRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_role_manager_role),
    ) -> Response:
        def create_verified():
            content = _create_complete_backup_bytes(api.logs, backup_password=payload.backup_password)
            sql, vault, key = _read_complete_backup(content, backup_password=payload.backup_password)
            required_tables = (b"custom_service_records", b"custom_service_record_index", b"custom_services",
                               b"custom_service_fields", b"custom_service_record_history")
            if payload.maintenance and payload.maintenance.action.kind in {"orphan_links", "delete_record"}:
                required_tables += (b"custom_service_relations", b"custom_service_relation_links")
            if payload.maintenance and payload.maintenance.action.kind == "delete_record":
                required_tables += (b"custom_service_children",)
            if not all(b"CREATE TABLE `" + name + b"`" in sql for name in required_tables):
                raise HTTPException(422, "La sauvegarde SQL est incomplète.")
            _secrets_store()._vault.validate_recovery_material(vault_data=vault, master_key=key)
            return content

        if payload.maintenance:
            maintenance_delete_service(api, session, payload.maintenance.action)
            content = maintenance_call(treatments.prepare_backup, api.logs, session, payload.maintenance, create_verified)
        else:
            content = _create_complete_backup_bytes(api.logs, backup_password=payload.backup_password)
        filename = f"itops-complet-{_backup_timestamp()}.itops-backup"
        return Response(
            content=content,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
        )

    @app.get("/admin/database/recovery/agent-relations")
    def download_agent_relations_recovery_export(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> Response:
        """Export only the two historical Copier-to-Agent relation graphs."""
        relations_lister = getattr(api.logs, "list_custom_service_relations", None)
        links_lister = getattr(api.logs, "list_custom_service_relation_link_graph", None)
        if not callable(relations_lister) or not callable(links_lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Export de recuperation relationnelle indisponible.")
        source_codes = {"copieur", "code_copieur"}
        relations = [
            dict(row or {}) for row in list(relations_lister() or [])
            if str((row or {}).get("source_service_code") or "").strip().lower() in source_codes
            and _normalize_relation_entity_code(api, str((row or {}).get("target_service_code") or "")) == "utilisateurs"
        ]
        relation_ids = {int(row.get("id") or 0) for row in relations}
        links_by_relation = {relation_id: [] for relation_id in relation_ids}
        for link in list(links_lister() or []):
            relation_id = int((link or {}).get("relation_id") or 0)
            if relation_id in links_by_relation:
                links_by_relation[relation_id].append({
                    "source_record_id": str((link or {}).get("source_record_id") or ""),
                    "target_record_id": str((link or {}).get("target_record_id") or ""),
                })
        payload = {
            "format": "itops-agent-relations-recovery-v1",
            "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "purpose": "Restaurer les relations Copieur et Code Copieur vers les Agents, sans inclure d'autres donnees.",
            "relations": [
                {
                    "definition": {key: relation.get(key) for key in (
                        "source_service_code", "target_service_code", "verb", "cardinality", "direction",
                        "display_label", "required", "is_active", "filter_candidates_by_shared_relation",
                        "show_indirect_relations", "track_history", "record_display_mode",
                        "assignment_resource_service_code", "unique_value_field_key", "source_x", "source_y",
                        "target_x", "target_y", "sort_order",
                    )},
                    "links": links_by_relation.get(int(relation.get("id") or 0), []),
                }
                for relation in relations
            ],
        }
        filename = f"itops-recuperation-relations-agents-{_backup_timestamp()}.json"
        return Response(content=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.post("/admin/database/recovery/agent-relations", response_model=MessageResponse)
    def restore_agent_relations_recovery_export(
        payload: dict,
        api: ApiServices = Depends(get_services),
        session=Depends(require_role_manager_role),
    ) -> MessageResponse:
        """Apply a recovery package without replacing production data."""
        if not bool(payload.get("confirm_import")):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Confirmation obligatoire avant restauration des relations.")
        try:
            package = json.loads(_decode_base64_payload(content_base64=str(payload.get("content_base64") or "")).decode("utf-8"))
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Paquet de recuperation invalide.") from exc
        if not isinstance(package, dict) or package.get("format") != "itops-agent-relations-recovery-v1":
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Format de paquet de recuperation invalide.")
        relation_saver = getattr(api.logs, "save_custom_service_relation", None)
        link_saver = getattr(api.logs, "save_custom_service_record_relation_link", None)
        if not callable(relation_saver) or not callable(link_saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Restauration relationnelle indisponible.")
        restored, skipped = 0, []
        # Restore the Copier graph first. The Code Copieur -> Agent relation
        # validates that both endpoints already share that Copier.
        for item in sorted(
            list(package.get("relations") or []),
            key=lambda candidate: 0 if str(dict((candidate or {}).get("definition") or {}).get("source_service_code") or "").strip().lower() == "copieur" else 1,
        ):
            definition = dict((item or {}).get("definition") or {})
            source = str(definition.get("source_service_code") or "").strip().lower()
            target = _normalize_relation_entity_code(api, str(definition.get("target_service_code") or ""))
            if source not in {"copieur", "code_copieur"} or target != "utilisateurs":
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le paquet contient une relation non autorisee.")
            definition["target_service_code"] = target
            relation = relation_saver(source_service_code=source, relation=definition)
            relation_id = int(relation.get("id") or 0)
            for link in list((item or {}).get("links") or []):
                source_record_id = str((link or {}).get("source_record_id") or "").strip()
                target_record_id = str((link or {}).get("target_record_id") or "").strip()
                if not source_record_id or not target_record_id:
                    continue
                try:
                    link_saver(service_code=source, record_id=source_record_id, relation_id=relation_id, linked_record_id=target_record_id, changed_by=str(getattr(session, "subject", "") or "recovery"))
                    restored += 1
                except ValueError as exc:
                    skipped.append(f"{source_record_id}: {exc}")
        return MessageResponse(message=f"Restauration terminee : {restored} lien(s) traites, {len(skipped)} ignore(s). " + ("Details : " + " | ".join(skipped[:10]) if skipped else ""))

    @app.get("/admin/database/debug/technical-accounts-sync")
    def download_technical_accounts_sync_diagnostic_export(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> Response:
        try:
            payload = _build_technical_accounts_sync_diagnostic(api)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Diagnostic de synchronisation des comptes techniques impossible: {exc}",
            ) from exc
        filename = f"itops-diagnostic-comptes-techniques-ad-{_backup_timestamp()}.json"
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/admin/database/debug/commandes-import")
    def download_commandes_import_diagnostic_export(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> Response:
        """Export the effective purchase-import lists and already saved values."""
        services_lister = getattr(api.logs, "list_custom_services", None)
        records_lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(services_lister) or not callable(records_lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Diagnostic d'import des Commandes indisponible.")
        try:
            services = list(services_lister() or [])
            service = next(
                (
                    dict(item or {})
                    for item in services
                    if str((item or {}).get("code") or "").strip().lower()
                    in {"commandes_informatiques", "achats", "achat"}
                ),
                None,
            )
            if not service:
                available_codes = sorted(
                    str((item or {}).get("code") or "").strip()
                    for item in services
                    if str((item or {}).get("code") or "").strip()
                )
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Module Commandes introuvable. Modules disponibles : {', '.join(available_codes) or 'aucun'}.",
                )
            service_code = str(service.get("code") or "").strip().lower()
            try:
                records = list(records_lister(service_code=service_code, include_trashed=True) or [])
            except TypeError:
                records = list(records_lister(service_code=service_code) or [])
            payload = build_custom_service_import_diagnostic(service=service, records=records)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Diagnostic d'import des Commandes impossible: {exc}",
            ) from exc
        payload.update({
            "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "application_version": APP_VERSION,
        })
        filename = f"itops-diagnostic-import-commandes-{_backup_timestamp()}.json"
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/admin/database/debug/text-encoding")
    def download_text_encoding_audit_export(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> Response:
        """Export repair candidates for custom-module labels and imported values."""
        services_lister = getattr(api.logs, "list_custom_services", None)
        records_lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(services_lister) or not callable(records_lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Audit d'encodage indisponible.")
        try:
            services = list(services_lister() or [])
            records_by_service = {}
            for service in services:
                service_code = str((service or {}).get("code") or "").strip().lower()
                if not service_code:
                    continue
                try:
                    records_by_service[service_code] = list(records_lister(service_code=service_code, include_trashed=True) or [])
                except TypeError:
                    records_by_service[service_code] = list(records_lister(service_code=service_code) or [])
            payload = build_custom_service_text_encoding_audit(
                services=services,
                records_by_service=records_by_service,
            )
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Audit d'encodage impossible: {exc}") from exc
        payload.update({
            "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "application_version": APP_VERSION,
        })
        filename = f"itops-audit-encodage-textes-{_backup_timestamp()}.json"
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/admin/database/debug/custom-services")
    def download_custom_services_debug_export(
        api: ApiServices = Depends(get_services),
        session=Depends(require_role_manager_role),
    ) -> Response:
        """Export a complete, secret-free audit of custom-service configuration."""
        services_lister = getattr(api.logs, "list_custom_services", None)
        records_lister = getattr(api.logs, "list_custom_service_records", None)
        modules_lister = getattr(api.logs, "list_auth_modules", None)
        roles_lister = getattr(api.logs, "list_auth_roles", None)
        relations_lister = getattr(api.logs, "list_custom_service_relations", None)
        relation_impact = getattr(api.logs, "get_custom_service_relation_impact", None)
        relation_link_graph_lister = getattr(api.logs, "list_custom_service_relation_link_graph", None)
        history_lister = getattr(api.logs, "list_custom_service_record_history", None)
        feedback_lister = getattr(api.logs, "list_shared_feedback_notes", None)
        directory_cache_lister = getattr(api.logs, "list_sync_source_cache_entries", None)
        if not all(callable(item) for item in (services_lister, records_lister, modules_lister, roles_lister, relations_lister, relation_link_graph_lister)):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Diagnostic des modules personnalises indisponible.")
        try:
            services = list(services_lister() or [])
            records_by_service: dict[str, list[dict]] = {}
            record_histories: dict[tuple[str, str], list[dict]] = {}
            for service in services:
                code = str(service.get("code") or "").strip().lower()
                if not code:
                    continue
                try:
                    records = list(records_lister(service_code=code, include_trashed=True) or [])
                except TypeError:
                    records = list(records_lister(service_code=code) or [])
                records_by_service[code] = [_with_custom_service_record_version_token(record) for record in records]
                if callable(history_lister):
                    for record in records_by_service[code]:
                        record_id = str(record.get("id") or "")
                        if record_id:
                            record_histories[(code, record_id)] = list(history_lister(
                                service_code=code,
                                record_id=record_id,
                                limit=1000,
                            ) or [])
            relations = list(relations_lister() or [])
            relation_links = list(relation_link_graph_lister() or [])
            system_records_by_entity: dict[str, list[dict]] = {"utilisateurs": [], "services": []}
            if callable(directory_cache_lister):
                for entity_code, target_kind in (("utilisateurs", "users"), ("services", "organizational_units")):
                    for entry in list(directory_cache_lister(
                        source_kind="active_directory",
                        target_kind=target_kind,
                        limit=5000,
                    ) or []):
                        payload_entry = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
                        record_id = str(entry.get("external_id") or entry.get("id") or "").strip()
                        if not record_id:
                            continue
                        if entity_code == "utilisateurs":
                            label = (
                                _directory_dn_component_value(_directory_payload_value(payload_entry, "distinguishedName", "dn"), "CN")
                                or _directory_payload_value(payload_entry, "displayName", "cn", "name")
                                or str(entry.get("display_label") or "")
                            )
                            status_label = _directory_agent_status(payload_entry)
                        else:
                            path_parts = _directory_service_path_parts(
                                _directory_payload_value(payload_entry, "distinguishedName", "dn"),
                            )
                            label = _directory_service_path_label(path_parts, str(entry.get("display_label") or ""))
                            status_label = ""
                        system_records_by_entity[entity_code].append({
                            "id": record_id,
                            "label": label,
                            "status": status_label,
                            "source": "active_directory",
                            "synced_at": str(entry.get("synced_at") or ""),
                        })
            manual_agents_lister = getattr(api.logs, "list_manual_directory_users", None)
            if callable(manual_agents_lister):
                for agent in list(manual_agents_lister() or []):
                    record_id = str(agent.get("id") or "").strip()
                    if record_id:
                        system_records_by_entity["utilisateurs"].append({
                            "id": record_id,
                            "label": str(agent.get("display_name") or agent.get("login") or "Agent").strip(),
                            "status": str(agent.get("status") or "Actif").strip(),
                            "source": "manual",
                            "synced_at": str(agent.get("updated_at") or ""),
                        })
            impacts = {
                int(relation.get("id") or 0): dict(relation_impact(relation_id=int(relation.get("id") or 0)) or {})
                for relation in relations
                if callable(relation_impact) and int(relation.get("id") or 0) > 0
            }
            payload = build_custom_service_diagnostic(
                services=services,
                records_by_service=records_by_service,
                record_histories=record_histories,
                auth_modules=list(modules_lister() or []),
                auth_roles=list(roles_lister() or []),
                relations=relations,
                relation_impacts=impacts,
                relation_links=relation_links,
                system_records_by_entity=system_records_by_entity,
                feedback_notes=list(feedback_lister(limit=1000) or []) if callable(feedback_lister) else [],
            )
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Diagnostic des modules personnalises impossible: {exc}") from exc
        payload.update({
            "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "application_version": APP_VERSION,
        })
        content = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        filename = f"itops-diagnostic-modules-personnalises-{_backup_timestamp()}.json"
        return Response(content=content, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.get("/admin/database/debug/copieurs-personnel-scolaire")
    def download_copieurs_personnel_scolaire_diagnostic_export(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> Response:
        """Export the evidence required before removing the legacy Agents relation."""
        services_lister = getattr(api.logs, "list_custom_services", None)
        records_lister = getattr(api.logs, "list_custom_service_records", None)
        relations_lister = getattr(api.logs, "list_custom_service_relations", None)
        relation_impact = getattr(api.logs, "get_custom_service_relation_impact", None)
        relation_link_graph_lister = getattr(api.logs, "list_custom_service_relation_link_graph", None)
        profiles_lister = getattr(api.logs, "list_sync_source_profiles", None)
        if not all(callable(item) for item in (services_lister, records_lister, relations_lister, relation_link_graph_lister)):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Diagnostic Copieurs et Personnel scolaire indisponible.")
        service_codes = {"copieur", "code_copieur", "personnel_scolaire", "personnel_scolaire_ou"}
        sensitive_tokens = ("password", "passwd", "secret", "token", "api_key")

        def safe_record(row: dict) -> dict:
            values = {
                str(key): "[masque]" if any(token in str(key).lower() for token in sensitive_tokens) else str(value or "")
                for key, value in dict(row.get("values") or {}).items()
            }
            return {
                "id": str(row.get("id") or ""),
                "values": values,
                "sync_source_kind": str(row.get("sync_source_kind") or ""),
                "sync_target_kind": str(row.get("sync_target_kind") or ""),
                "sync_external_id": str(row.get("sync_external_id") or ""),
                "sync_status": str(row.get("sync_status") or ""),
                "created_at": str(row.get("created_at") or ""),
                "updated_at": str(row.get("updated_at") or ""),
            }
        try:
            services = [dict(row or {}) for row in services_lister() or [] if str((row or {}).get("code") or "").strip().lower() in service_codes]
            records_by_service = {}
            for service in services:
                code = str(service.get("code") or "").strip().lower()
                try:
                    records_by_service[code] = [safe_record(row) for row in records_lister(service_code=code, include_trashed=True) or []]
                except TypeError:
                    records_by_service[code] = [safe_record(row) for row in records_lister(service_code=code) or []]
            relations = [
                dict(row or {}) for row in relations_lister() or []
                if str((row or {}).get("source_service_code") or "").strip().lower() in service_codes
                or str((row or {}).get("target_service_code") or "").strip().lower() in service_codes
            ]
            relation_ids = {int(row.get("id") or 0) for row in relations if int(row.get("id") or 0) > 0}
            relation_links = [
                dict(row or {}) for row in relation_link_graph_lister() or []
                if int((row or {}).get("relation_id") or 0) in relation_ids
            ]
            impacts = {
                relation_id: dict(relation_impact(relation_id=relation_id) or {})
                for relation_id in relation_ids
                if callable(relation_impact)
            }
            profiles = [
                dict(row or {}) for row in profiles_lister() or []
                if str(dict((row or {}).get("options") or {}).get("destination_module") or "").removeprefix("service:").strip().lower() in service_codes
            ] if callable(profiles_lister) else []
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Diagnostic Copieurs et Personnel scolaire impossible: {exc}") from exc
        payload = {
            "format": "itops-copieurs-personnel-scolaire-diagnostic-v1",
            "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "application_version": APP_VERSION,
            "safety": "Aucun mot de passe, secret, token ou contenu du coffre n'est inclus.",
            "purpose": "Preparer la suppression controlee de la relation historique Copieur vers Agents, sans affecter l'AD principal.",
            "services": services,
            "records_by_service": records_by_service,
            "relations": relations,
            "relation_impacts": impacts,
            "relation_links": relation_links,
            "active_directory_profiles": profiles,
        }
        filename = f"itops-diagnostic-copieurs-personnel-scolaire-{_backup_timestamp()}.json"
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/admin/database/debug/duplicate-emails")
    def download_duplicate_emails_debug_export(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> Response:
        """Export the facts needed to diagnose email duplicate processing.

        This deliberately excludes every secret and master-key material.  Password
        presence is reported only as a boolean per record.
        """
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Export diagnostic indisponible.")
        try:
            rows = list(lister(service_code="emails", include_trashed=True) or [])
        except TypeError:
            rows = list(lister(service_code="emails") or [])
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Export diagnostic impossible: {exc}") from exc
        groups: dict[str, list[dict]] = {}
        records: list[dict] = []
        for row in rows:
            record_id = str(row.get("id") or "")
            values, _legacy_password = _strip_custom_service_credential_password(dict(row.get("values") or {}))
            address = str(values.get("address") or values.get("email") or values.get("mail") or "")
            normalized_address = _normalize_custom_service_duplicate_value("address", address)
            record = {
                "id": record_id,
                "address": address,
                "normalized_address": normalized_address,
                "sync_source_kind": str(row.get("sync_source_kind") or ""),
                "sync_target_kind": str(row.get("sync_target_kind") or ""),
                "sync_external_id": str(row.get("sync_external_id") or ""),
                "sync_status": str(row.get("sync_status") or "active"),
                "trashed_at": str(row.get("trashed_at") or ""),
                "trash_reason": str(row.get("trash_reason") or ""),
                "created_at": str(row.get("created_at") or ""),
                "updated_at": str(row.get("updated_at") or ""),
                "has_vault_password": bool(_custom_service_record_password("emails", record_id)),
                "values": values,
            }
            records.append(record)
            if normalized_address:
                groups.setdefault(normalized_address, []).append(record)
        duplicate_groups = [
            {"normalized_address": address, "records": items}
            for address, items in groups.items()
            if len(items) > 1
        ]
        settings = api.settings_service.get()
        payload = {
            "format": "itops-duplicate-emails-debug-v1",
            "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "application_version": APP_VERSION,
            "safety": "No password, vault content, master key or authentication token is included.",
            "email_sync_enabled": bool(getattr(settings, "active_directory_sync_email_accounts", False)),
            "record_count": len(records),
            "duplicate_group_count": len(duplicate_groups),
            "duplicate_groups": duplicate_groups,
            "all_email_records": records,
        }
        content = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        filename = f"itops-debug-doublons-mails-{_backup_timestamp()}.json"
        return Response(content=content, media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.post("/admin/database/import", response_model=MessageResponse)
    def import_database_backup(
        payload: DatabaseImportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> MessageResponse:
        if not bool(payload.confirm_replace):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Confirmation obligatoire avant import de la base.",
            )
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        filename = str(payload.filename or "backup.sql")
        if filename.lower().endswith(".itops-backup"):
            sql_bytes, vault_bytes, master_key = _read_complete_backup(raw_bytes, backup_password=payload.backup_password)
            # Validate all sensitive material before replacing any application data.
            _secrets_store()._vault.validate_recovery_material(vault_data=vault_bytes, master_key=master_key)
            _restore_database_backup(api.logs, raw_bytes=sql_bytes, filename="database.sql")
            _secrets_store()._vault.restore_recovery_material(vault_data=vault_bytes, master_key=master_key)
            return MessageResponse(message="Sauvegarde complete restauree, y compris les secrets chiffres. Recharge l'application.")
        _restore_database_backup(api.logs, raw_bytes=raw_bytes, filename=filename)
        return MessageResponse(message="Base de donnees importee. Recharge l'application pour relire les donnees restaurees.")

    def _list_custom_services_or_501(api: ApiServices) -> list[dict]:
        lister = getattr(api.logs, "list_custom_services", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Catalogue services indisponible.")
        try:
            rows = lister()
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture services impossible: {exc}") from exc
        return list(rows or [])

    def _list_shared_lists_or_501(api: ApiServices) -> list[dict]:
        lister = getattr(api.logs, "list_shared_lists", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Catalogue referentiels indisponible.")
        try:
            rows = lister()
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture referentiels impossible: {exc}") from exc
        return list(rows or [])

    def _require_shared_list_editable(list_code: str) -> None:
        try:
            require_editable_list(list_code)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    def _get_shared_list_or_404(api: ApiServices, list_code: str) -> dict:
        getter = getattr(api.logs, "get_shared_list", None)
        normalized = str(list_code or "").strip().lower()
        if callable(getter):
            row = getter(code=normalized)
            if row is not None:
                return row
        for row in _list_shared_lists_or_501(api):
            if str(row.get("code") or "").strip().lower() == normalized:
                return row
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referentiel introuvable.")

    def _resolve_service_field_options(api: ApiServices, fields: list[dict]) -> list[dict]:
        if not callable(getattr(api.logs, "list_shared_list_items", None)):
            return [dict(row) for row in fields or []]
        return resolve_field_options(api.logs, fields)

    def _with_resolved_custom_service(api: ApiServices, row: dict) -> dict:
        payload = dict(row or {})
        payload["fields"] = _resolve_service_field_options(api, list(payload.get("fields") or []))
        config = _custom_service_config(payload)
        for key in ("tile", "directory_association", "relationship_inheritance"):
            value = config.get(key)
            payload["tile_config" if key == "tile" else key] = value if isinstance(value, dict) else {}
        for key in ("notification_rules", "automation_rules", "validation_rules"):
            value = config.get(key)
            payload[key] = value if isinstance(value, list) else []
        # Modules created before directory associations existed remain usable.
        # Infer their association from their AD synchronisation profile without
        # mutating production data; the next normal module save persists it.
        if not _normalize_directory_association(payload.get("directory_association")):
            profile_lister = getattr(api.logs, "list_sync_source_profiles", None)
            service_code = str(payload.get("code") or "").strip().lower()
            if callable(profile_lister) and service_code:
                try:
                    for profile in list(profile_lister(source_kind="active_directory") or []):
                        options = profile.get("options") if isinstance(profile.get("options"), dict) else {}
                        if str(options.get("destination_module") or "").strip().lower() != f"service:{service_code}":
                            continue
                        source_ids = [str(item or "").strip() for item in list(options.get("source_ids") or []) if str(item or "").strip()]
                        role = "people" if str(profile.get("target_kind") or "").strip().lower() == "users" else "organization" if str(profile.get("target_kind") or "").strip().lower() == "organizational_units" else ""
                        if source_ids and role:
                            payload["directory_association"] = {
                                "id": f"active-directory:{source_ids[0]}",
                                "source_id": source_ids[0],
                                "role": role,
                                "label": str(profile.get("label") or source_ids[0]).strip(),
                            }
                        break
                except Exception:
                    pass
        return payload

    def _directory_association_catalog(api: ApiServices) -> dict[str, dict[str, dict]]:
        """Return the reusable people/organisation pairs declared by modules.

        The historic municipal directory remains a protected pair.  Every
        additional directory is represented by two ordinary custom modules
        carrying the same association id.  No business module is allowed to
        infer a pair from a label such as "Services".
        """
        catalog: dict[str, dict[str, dict]] = {
            "system-primary": {
                "people": {"code": "utilisateurs", "label": "Agents", "role": "people"},
                "organization": {"code": "services", "label": "Services", "role": "organization"},
            },
        }
        lister = getattr(api.logs, "list_custom_services", None)
        if not callable(lister):
            return catalog
        for raw_service in list(lister() or []):
            service = _with_resolved_custom_service(api, dict(raw_service or {}))
            association = service.get("directory_association") if isinstance(service.get("directory_association"), dict) else {}
            association_id = str(association.get("id") or "").strip()
            role = str(association.get("role") or "").strip().lower()
            code = str(service.get("code") or "").strip().lower()
            if not association_id or role not in {"people", "organization"} or not code:
                continue
            catalog.setdefault(association_id, {})[role] = {
                "code": code,
                "label": str(service.get("label") or code).strip() or code,
                "role": role,
                "source_id": str(association.get("source_id") or "").strip(),
                "association_label": str(association.get("label") or "").strip(),
            }
        return catalog

    def _normalize_directory_association(value: object) -> dict[str, str]:
        raw = dict(value or {}) if isinstance(value, dict) else {}
        association_id = str(raw.get("id") or "").strip()
        role = str(raw.get("role") or "").strip().lower()
        if not association_id or role not in {"people", "organization"}:
            return {}
        return {
            "id": association_id,
            "role": role,
            "source_id": str(raw.get("source_id") or "").strip(),
            "label": str(raw.get("label") or "").strip(),
        }

    def _normalize_relationship_inheritance_config(api: ApiServices, value: object) -> dict[str, object]:
        config = dict(value or {}) if isinstance(value, dict) else {}
        if not bool(config.get("enabled")):
            return {"enabled": False, "relation_id": ""}
        relation_id = str(config.get("relation_id") or "").strip()
        if not relation_id.isdigit():
            raise ValueError("Le chemin d'heritage doit designer une relation enregistree.")
        # Legacy modules only have a relation id.  Keep them working, but every
        # new configuration must name both ends of one directory association.
        association_id = str(config.get("association_id") or "").strip()
        people_code = str(config.get("people_service_code") or "").strip().lower()
        organization_code = str(config.get("organization_service_code") or "").strip().lower()
        if not any((association_id, people_code, organization_code)):
            return {key: value for key, value in config.items() if key in {"enabled", "relation_id", "operational_filter"}}
        association = _directory_association_catalog(api).get(association_id)
        if not association or not people_code or not organization_code:
            raise ValueError("Choisissez une association d'annuaire complete (personnes et conteneur organisationnel).")
        if str((association.get("people") or {}).get("code") or "").strip().lower() != people_code or str((association.get("organization") or {}).get("code") or "").strip().lower() != organization_code:
            raise ValueError("Les personnes et le conteneur organisationnel doivent appartenir a la meme association d'annuaire.")
        normalized = {
            "enabled": True,
            "relation_id": relation_id,
            "association_id": association_id,
            "people_service_code": people_code,
            "organization_service_code": organization_code,
        }
        if isinstance(config.get("operational_filter"), dict):
            normalized["operational_filter"] = dict(config["operational_filter"])
        return normalized

    def _is_reserved_system_entity_code(api: ApiServices, code: str) -> bool:
        checker = getattr(api.logs, "is_reserved_system_entity_code", None)
        if callable(checker):
            return bool(checker(code))
        return str(code or "").strip().lower() in {
            "utilisateur",
            "utilisateurs",
            "user",
            "users",
            "agent",
            "agents",
            "service",
            "services",
            "ou",
            "ous",
            "organisation",
            "organisations",
            "organization",
            "organizations",
        }

    def _is_system_custom_service_code(api: ApiServices, code: str) -> bool:
        checker = getattr(api.logs, "is_system_custom_service_code", None)
        if callable(checker):
            return bool(checker(code))
        return str(code or "").strip().lower() in {"emails"}

    def _normalize_relation_entity_code(api: ApiServices, code: str) -> str:
        normalizer = getattr(api.logs, "normalize_relation_entity_code", None)
        if callable(normalizer):
            return str(normalizer(code) or "").strip().lower()
        aliases = {
            "utilisateur": "utilisateurs",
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
        normalized = str(code or "").strip().lower()
        return aliases.get(normalized, normalized)

    def _get_relation_entity_or_404(api: ApiServices, service_code: str) -> dict:
        normalized = _normalize_relation_entity_code(api, service_code)
        if _is_reserved_system_entity_code(api, normalized):
            labels = {"utilisateurs": "Agents", "services": "Services"}
            return {
                "code": normalized,
                "label": labels.get(normalized, normalized),
                "fields": [],
                "relation_kind": "system",
                "is_active": True,
            }
        return _get_custom_service_or_404(api, normalized)

    def _get_custom_service_or_404(api: ApiServices, service_code: str) -> dict:
        getter = getattr(api.logs, "get_custom_service", None)
        normalized = str(service_code or "").strip().lower()
        if callable(getter):
            row = getter(code=normalized)
            if row is not None:
                return _with_resolved_custom_service(api, row)
        for row in _list_custom_services_or_501(api):
            if str(row.get("code") or "").strip().lower() == normalized:
                return _with_resolved_custom_service(api, row)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service introuvable.")

    def _normalize_notification_due_at(value: str) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            return f"{raw} 09:00:00"
        candidate = raw.replace("T", " ")
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Date de rappel notification invalide.",
            ) from exc
        return parsed.replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")

    def _normalize_custom_service_notification_rules(fields: list[dict], rows: list[dict] | None) -> list[dict]:
        date_fields = {
            str(field.get("field_key") or "").strip()
            for field in list(fields or [])
            if str(field.get("field_kind") or "").strip().lower() == "date"
        }
        normalized: list[dict] = []
        seen: set[str] = set()
        for row in list(rows or []):
            field_key = str((row or {}).get("field_key") or "").strip()
            if not field_key or field_key not in date_fields:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Une regle notification doit cibler un champ date du module.")
            raw_offsets = list((row or {}).get("offset_days") or [])
            offsets = sorted({int(value) for value in raw_offsets if str(value).strip()})
            if not offsets or any(offset < 0 or offset > 730 for offset in offsets):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Les delais de notification doivent etre compris entre 0 et 730 jours.")
            if field_key in seen:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Une seule regle notification est autorisee par champ date.")
            seen.add(field_key)
            normalized.append({"field_key": field_key, "offset_days": offsets})
        return normalized

    def _normalize_custom_service_automation_rules(fields: list[dict], rows: list[dict] | None) -> list[dict]:
        try:
            return normalize_rules(rows, fields)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    def _validate_custom_service_document_automation_rules(tile_config: dict | None, rules: list[dict]) -> None:
        """Ensure document-triggered rules only target configured document categories."""
        documents = dict((tile_config or {}).get("documents") or {})
        configured_fields = {
            str((entry or {}).get("field_key") or (entry or {}).get("folder_field_key") or "").strip()
            for entry in list(documents.get("entries") or [])
            if str((entry or {}).get("storage_root_id") or "").strip()
        } if documents.get("enabled") else set()
        for rule in rules:
            trigger = dict((rule or {}).get("trigger") or {})
            for action in rule.get("actions", []):
                if action.get("type") == "request_mail_reminder" and action.get("document_field_key") not in configured_fields:
                    raise HTTPException(422, "Choisissez une rubrique documentaire configurée pour arrêter les relances.")
            if str(trigger.get("type") or "").strip().lower() != "document_linked":
                continue
            if str(trigger.get("field_key") or "").strip() not in configured_fields:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Le déclencheur « Document lié » doit cibler un champ de document configuré.",
                )

    def _normalize_custom_service_validation_rules(fields: list[dict], rows: list[dict] | None) -> list[dict]:
        try:
            return normalize_validation_rules(rows, fields)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    def _validate_custom_service_conditional_rules(service: dict, values: dict) -> None:
        errors = validate_conditional_rules(list(service.get("validation_rules") or []), values)
        if errors:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=" ".join(errors))

    def _sync_custom_service_date_notification_tasks(api: ApiServices, *, service: dict, record: dict) -> None:
        rules = list(service.get("notification_rules") or [])
        if not rules:
            return
        updater = getattr(api.logs, "upsert_notification_task", None)
        canceller = getattr(api.logs, "cancel_notification_tasks_for_source", None)
        if not callable(updater) or not callable(canceller):
            return
        service_code = str(service.get("code") or "").strip().lower()
        record_id = str(record.get("id") or "").strip()
        values = dict(record.get("values") or {})
        if not service_code or not record_id:
            return
        if service_code == "demandes_de_devis" and values.get("statut") == "Annulée":
            return
        label = next((str(value or "").strip() for value in values.values() if str(value or "").strip()), record_id)
        allow_retroactive = bool(getattr(api.settings_service.get(), "notification_tasks_allow_retroactive_processing", False))
        now = datetime.now()
        for rule in rules:
            field_key = str((rule or {}).get("field_key") or "").strip()
            if not field_key:
                continue
            canceller(source_service_code=service_code, source_record_id=record_id, trigger_field_key=field_key)
            raw_date = str(values.get(field_key) or "").strip()
            if not raw_date:
                continue
            try:
                due_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
            except ValueError:
                continue
            for offset in list((rule or {}).get("offset_days") or []):
                days = int(offset)
                due_at = datetime.combine(due_date - timedelta(days=days), datetime.min.time()).replace(hour=9)
                if not allow_retroactive and due_at < now:
                    continue
                updater(
                    source_service_code=service_code,
                    source_record_id=record_id,
                    trigger_field_key=field_key,
                    trigger_value=f"before:{days}",
                    title=f"Echeance dans {days} jour(s) - {label}",
                    message=f"{service.get('label') or service_code} : {label}. Echeance le {due_date.isoformat()}.",
                    due_at=due_at.strftime("%Y-%m-%d %H:%M:%S"),
                )

    def _resync_custom_service_date_notification_tasks(api: ApiServices, *, service: dict) -> None:
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(lister):
            return
        for record in list(lister(service_code=str(service.get("code") or "")) or []):
            _sync_custom_service_date_notification_tasks(api, service=service, record=dict(record or {}))

    def _run_custom_service_automations(api: ApiServices) -> None:
        """Evaluate date and inactivity rules during the periodic notification cycle."""
        services_lister = getattr(api.logs, "list_custom_services", None)
        records_lister = getattr(api.logs, "list_custom_service_records", None)
        record_saver = getattr(api.logs, "save_custom_service_record", None)
        if not all(callable(item) for item in (services_lister, records_lister, record_saver)):
            return
        today = datetime.now().date()
        for raw_service in list(services_lister() or []):
            service = _with_resolved_custom_service(api, dict(raw_service or {}))
            rules = list(service.get("automation_rules") or [])
            if not rules:
                continue
            service_code = str(service.get("code") or "").strip().lower()
            for record in list(records_lister(service_code=service_code) or []):
                _execute_custom_service_automation_event(
                    api.logs, service=service, record=dict(record or {}),
                    event={"type": "scheduled", "source": "scheduler", "updated_at": str(record.get("updated_at") or "")},
                )

    def _email_record_label(values: dict) -> str:
        address = str((values or {}).get("address") or "").strip()
        alias = str((values or {}).get("alias") or "").strip()
        return address or alias or "compte Email"

    def _sync_email_status_notification_task(
        api: ApiServices,
        *,
        service_code: str,
        record_id: str,
        values: dict,
        reminder_due_at: str = "",
    ) -> None:
        normalized_service = str(service_code or "").strip().lower()
        if normalized_service != "emails":
            return
        updater = getattr(api.logs, "upsert_notification_task", None)
        canceller = getattr(api.logs, "cancel_notification_tasks_for_source", None)
        status_value = str((values or {}).get("status") or "").strip()
        is_delete_request = status_value.lower() == "a supprimer"
        if not is_delete_request:
            if callable(canceller) and str(record_id or "").strip():
                canceller(
                    source_service_code="emails",
                    source_record_id=str(record_id or "").strip(),
                    trigger_field_key="status",
                    trigger_value="A supprimer",
                )
            return
        due_at = _normalize_notification_due_at(reminder_due_at)
        if not due_at:
            if callable(canceller) and str(record_id or "").strip():
                canceller(
                    source_service_code="emails",
                    source_record_id=str(record_id or "").strip(),
                    trigger_field_key="status",
                    trigger_value="A supprimer",
                )
            return
        if not callable(updater):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Moteur de taches notification indisponible.")
        label = _email_record_label(values)
        updater(
            source_service_code="emails",
            source_record_id=str(record_id or "").strip(),
            trigger_field_key="status",
            trigger_value="A supprimer",
            title=f"Vérifier la suppression du compte Email {label}",
            message=f"Vérifier si le prestataire a supprimé le compte Email {label}, puis valider la demande dans le suivi.",
            due_at=due_at,
        )

    def _prepare_provider_request(api: ApiServices, session, payload: ProviderRequestPreviewInput) -> dict:
        module_code = str(payload.module_code or "").strip().lower()
        action = str(payload.action_code or "").strip().lower()
        if module_code != "emails" or action not in MAIL_ACTIONS:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Action prestataire indisponible pour ce module.")
        require_custom_service_permission(
            api=api, session=session, service_code=module_code,
            permission="create" if action == "create" else "update",
        )
        if action == "create" and (payload.record_id.strip() or payload.targets):
            require_custom_service_permission(api=api, session=session, service_code=module_code, permission="update")
        try:
            return prepare_mail_provider_request(
                store=api.logs, settings=api.settings_service.get(),
                action_code=action, record_id=payload.record_id, account_address=payload.account_address,
                targets=[item.model_dump() for item in payload.targets],
                target_value=payload.target_value, account_type=payload.account_type,
                note=payload.note, reminder_due_at=payload.reminder_due_at, template_code=payload.template_code,
                requester=str(getattr(session, "label", "") or getattr(session, "subject", "")),
            )
        except ProviderRequestError as exc:
            status_code = {"invalid": status.HTTP_422_UNPROCESSABLE_CONTENT,
                           "not_found": status.HTTP_404_NOT_FOUND,
                           "conflict": status.HTTP_409_CONFLICT,
                           "unavailable": status.HTTP_501_NOT_IMPLEMENTED}[exc.kind]
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @app.get("/provider-requests/templates", response_model=list[NotificationTemplateResponse])
    def list_provider_request_templates(
        record_id: str = "", existing_record: bool = False, grouped: bool = False, include_creation: bool = False,
        api: ApiServices = Depends(get_services), session=Depends(require_session),
    ):
        existing = existing_record or bool(record_id.strip())
        if existing or grouped:
            require_custom_service_permission(api=api, session=session, service_code="emails", permission="update")
        if not existing or include_creation:
            require_custom_service_permission(api=api, session=session, service_code="emails", permission="create")
        return list_provider_templates(api.logs, existing_record=existing, grouped=grouped, include_creation=include_creation)

    @app.post("/provider-requests/preview")
    def preview_provider_request(payload: ProviderRequestPreviewInput, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> dict:
        return _prepare_provider_request(api, session, payload)

    @app.get("/followups", response_model=list[ProviderRequestResponse])
    @app.get("/provider-requests", response_model=list[ProviderRequestResponse])
    def list_followups(module_code: str = Query(default=""), record_id: str = Query(default=""), api: ApiServices = Depends(get_services), session=Depends(require_session)) -> list[ProviderRequestResponse]:
        module = str(module_code or "").strip().lower()
        if module:
            require_custom_service_permission(api=api, session=session, service_code=module, permission="read")
        lister = getattr(api.logs, "list_provider_requests", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Suivi des demandes indisponible.")
        rows = list(lister(module_code=module, record_id=str(record_id or "").strip(), limit=1000) or [])
        if not module:
            permitted_modules = set()
            for code in {str(row.get("module_code") or "").strip().lower() for row in rows}:
                try:
                    require_custom_service_permission(api=api, session=session, service_code=code, permission="read")
                except HTTPException:
                    continue
                permitted_modules.add(code)
            rows = [row for row in rows if str(row.get("module_code") or "").strip().lower() in permitted_modules]
        linked_modules = {mail_linked_module(row) for row in rows}
        readable = {code for code in linked_modules if not code or _has_relation_entity_permission(api=api, session=session, service_code=code)}
        rows = [row for row in rows if mail_linked_module(row) in readable]
        return [ProviderRequestResponse(**row) for row in rows]

    @app.get("/followups/{request_id}", response_model=ProviderRequestResponse)
    def get_followup(request_id: str, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> ProviderRequestResponse:
        getter = getattr(api.logs, "get_provider_request", None)
        if not callable(getter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Suivi des demandes indisponible.")
        row = getter(request_id=str(request_id or "").strip())
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demande introuvable.")
        require_custom_service_permission(api=api, session=session, service_code=str(row.get("module_code") or ""), permission="read")
        require_mail_snapshot_access(api, session, row)
        return ProviderRequestResponse(**row)

    @app.post("/provider-requests", response_model=ProviderRequestResponse, status_code=status.HTTP_201_CREATED)
    def create_provider_request(payload: ProviderRequestCreateInput, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> ProviderRequestResponse:
        data = _prepare_provider_request(api, session, payload)
        creator = getattr(api.logs, "create_provider_request", None)
        marker = getattr(api.logs, "mark_provider_request_sent", None)
        if not callable(creator) or not callable(marker):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Suivi des demandes indisponible.")
        settings = api.settings_service.get()
        if not str(getattr(settings, "smtp_host", "") or "").strip():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Configurez SMTP avant d'envoyer une demande.")
        actor = str(session.subject or "")
        try:
            requests = save_provider_followups(api.logs, data, actor)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        request = requests[0]
        try:
            send_alert_email(data["subject"], data["body"], settings=mail_template_settings(settings, data), recipients=[data["recipient"]], sender_kind="provider",
                             cc=normalize_email_addresses(data["cc"]))
        except Exception as exc:
            log_with_timestamp(f"Envoi demande prestataire {request['id']} échoué: {type(exc).__name__}", level="WARNING")
            reason = str(exc) if isinstance(exc, ArchivePreflightError) else "Envoi échoué. Vérifiez le suivi avant tout nouvel envoi."
            retained = (f"La demande {request['id']} est conservée sans changement de fiche."
                        if len(requests) == 1 else f"Les {len(requests)} suivis restent en attente sans changement des fiches.")
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"{reason} {retained}") from exc
        try:
            sent = mark_provider_followups_sent(api.logs, requests, actor, execute=_execute_custom_service_automation_event)
        except Exception as exc:
            log_with_timestamp(f"Suivi prestataire {request['id']} après envoi : {type(exc).__name__}", level="WARNING")
            raise HTTPException(status_code=409, detail="Message envoyé. Vérifiez le suivi des comptes avant toute nouvelle demande.") from exc
        for row in sent:
            try:
                sync_followup_reminder(api.logs, row)
            except Exception as exc:
                log_with_timestamp(f"Rappel de la demande {row['id']} non synchronisé: {type(exc).__name__}", level="WARNING")
        name = ""
        try:
            if _has_relation_entity_permission(api=api, session=session, service_code="fournisseurs"):
                name = provider_display_name(api.logs, data["recipient"])
        except Exception as exc:
            # La recherche facultative intervient après l'envoi définitif.
            log_with_timestamp(f"Nom du prestataire indisponible ({type(exc).__name__})", level="WARNING")
        return ProviderRequestResponse(**sent[0], provider_name=name, followup_ids=[row["id"] for row in sent])

    def cancel_resolved_followup_reminder(api, resolved):
        try:
            sync_followup_reminder(api.logs, resolved)
        except Exception as exc:
            log_with_timestamp(f"Annulation du rappel de la demande {resolved['id']} impossible: {type(exc).__name__}", level="WARNING")

    @app.put("/provider-requests/{request_id}/resolve", response_model=ProviderRequestResponse)
    def resolve_provider_request(request_id: str, payload: ProviderRequestResolveInput, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> ProviderRequestResponse:
        getter = getattr(api.logs, "get_provider_request", None)
        resolver = getattr(api.logs, "resolve_provider_request", None)
        if not callable(getter) or not callable(resolver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Suivi des demandes indisponible.")
        request = getter(request_id=request_id)
        if not request:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demande introuvable.")
        require_custom_service_permission(api=api, session=session, service_code=request["module_code"], permission="update")
        try:
            require_mail_snapshot_access(api, session, request)
            resolved = resolver(request_id=request_id, resolution=str(payload.resolution or "").strip().lower(), resolved_by=str(session.subject or ""), note=payload.note, accept_current=payload.accept_current)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        if request["module_code"] == "emails" and request["action_code"] == "delete" and resolved["status"] in {"done", "rejected"}:
            final_status = "Supprime" if resolved["status"] == "done" else str(resolved.get("original_values", {}).get("status") or "Actif")
            if final_status.strip().lower() != "a supprimer":
                _sync_email_status_notification_task(api, service_code="emails", record_id=resolved["record_id"], values={"status": final_status})
        if resolved["status"] in {"done", "rejected"}:
            cancel_resolved_followup_reminder(api, resolved)
        return ProviderRequestResponse(**resolved)

    @app.post("/provider-requests/{request_id}/mark-sent", response_model=ProviderRequestResponse)
    def mark_provider_request_sent_after_verification(request_id: str, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> ProviderRequestResponse:
        getter = getattr(api.logs, "get_provider_request", None)
        marker = getattr(api.logs, "mark_provider_request_sent", None)
        if not callable(getter) or not callable(marker):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Suivi des demandes indisponible.")
        request = getter(request_id=request_id)
        if not request:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demande introuvable.")
        require_custom_service_permission(api=api, session=session, service_code=request["module_code"], permission="update")
        try:
            require_mail_snapshot_access(api, session, request)
            if request["module_code"] == "emails" and request["action_code"] == "create":
                require_custom_service_permission(api=api, session=session, service_code="emails", permission="create")
            if request.get("action_code") in {"record_mail", REMINDER_ACTION}:
                sent = change_mail(api, session, request["module_code"], request["record_id"], "verified", len(request["events"]),
                                   reminder_id=request["id"] if request["action_code"] == REMINDER_ACTION else "")
            else:
                sent, = mark_provider_followups_sent(api.logs, [request], str(session.subject or ""),
                                                    execute=_execute_custom_service_automation_event)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        try:
            sync_followup_reminder(api.logs, sent)
        except Exception as exc:
            log_with_timestamp(f"Rappel de la demande {request_id} non synchronisé: {type(exc).__name__}", level="WARNING")
        return ProviderRequestResponse(**sent)

    @app.post("/provider-requests/{request_id}/cancel", response_model=ProviderRequestResponse)
    def cancel_pending_provider_request(request_id: str, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> ProviderRequestResponse:
        getter = getattr(api.logs, "get_provider_request", None)
        canceller = getattr(api.logs, "cancel_pending_provider_request", None)
        if not callable(getter) or not callable(canceller):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Suivi des demandes indisponible.")
        request = getter(request_id=request_id)
        if not request:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demande introuvable.")
        require_custom_service_permission(api=api, session=session, service_code=request["module_code"], permission="update")
        try:
            require_mail_snapshot_access(api, session, request)
            cancelled = canceller(request_id=request_id, resolved_by=str(session.subject or ""))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        return ProviderRequestResponse(**cancelled)

    def _normalize_custom_service_upsert_payload(api: ApiServices, payload: CustomServiceUpsertRequest, *, code_override: str = "") -> tuple[str, list[dict]]:
        normalized_code = normalize_service_code(code=(code_override or payload.code), label=payload.label)
        if not normalized_code:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Code service invalide.")
        try:
            from monitoring.services.cartography import prepare_cartography_fields
            previous = api.logs.get_custom_service(code=normalized_code) or {}
            normalized_fields = normalize_service_fields(prepare_cartography_fields(
                list(payload.fields or []), payload.tile_config, list(previous.get("fields") or [])))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        normalized_fields = [
            field
            for field in normalized_fields
            if str(field.get("field_key") or "").strip().lower()
            not in {CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY, CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY}
        ]
        normalized_fields = [
            {
                **field,
                "sort_order": (index + 1) * 10,
            }
            for index, field in enumerate(normalized_fields)
        ]
        shared_codes = sorted(
            {
                str(field.get("shared_list_code") or "").strip().lower()
                for field in normalized_fields
                if str(field.get("field_kind") or "").strip().lower() == "list"
                and str(field.get("list_source_kind") or "local").strip().lower() == "shared"
                and str(field.get("shared_list_code") or "").strip()
            }
        )
        for shared_code in shared_codes:
            _get_shared_list_or_404(api, shared_code)
        try:
            resolved_fields = _resolve_service_field_options(api, normalized_fields)
            validate_source_defaults(resolved_fields)
            if "row_formatting" in payload.tile_config:
                from monitoring.services.conditional_formatting import normalize_row_formatting
                payload.tile_config["row_formatting"] = normalize_row_formatting(payload.tile_config["row_formatting"], resolved_fields)
            if "linked_views" in payload.tile_config:
                from monitoring.services.module_views import normalize_module_views
                payload.tile_config["linked_views"] = normalize_module_views(payload.tile_config["linked_views"], resolved_fields)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        payload.notification_rules = _normalize_custom_service_notification_rules(resolved_fields, payload.notification_rules)
        payload.automation_rules = _normalize_custom_service_automation_rules(resolved_fields, payload.automation_rules)
        if normalized_code != "emails" and any(rule["trigger"]["type"] == "provider_creation_sent" for rule in payload.automation_rules):
            raise HTTPException(422, "Le déclencheur de création prestataire est réservé au module Emails.")
        _validate_custom_service_document_automation_rules(payload.tile_config, payload.automation_rules)
        if "snmp_enabled" in payload.tile_config:
            enabled = payload.tile_config["snmp_enabled"]
            if type(enabled) is not bool or (enabled and _is_system_custom_service_code(api, normalized_code)):
                raise HTTPException(status_code=422, detail="Configuration SNMP du module invalide.")
        if "record_mail" in payload.tile_config:
            try:
                payload.tile_config["record_mail"] = validate_record_mail_config(api.logs, service_code=normalized_code, value=payload.tile_config["record_mail"])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        if "dashboard_indicators" in payload.tile_config:
            try:
                payload.tile_config['dashboard_indicators'] = normalize_dashboard_indicators(
                    {'code': normalized_code, 'fields': resolved_fields}, payload.tile_config['dashboard_indicators'])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        try:
            validate_document_sources(api.logs, service_code=normalized_code, tile_config=payload.tile_config)
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        payload.validation_rules = _normalize_custom_service_validation_rules(resolved_fields, payload.validation_rules)
        return normalized_code, normalized_fields

    def _custom_service_system_definition_changed(existing: dict, payload: CustomServiceUpsertRequest, normalized_fields: list[dict]) -> bool:
        existing_fields = normalize_service_fields(list(existing.get("fields") or []))
        existing_fields = [
            field
            for field in existing_fields
            if str(field.get("field_key") or "").strip().lower()
            not in {CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY, CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY}
        ]
        existing_fields = [
            {
                **field,
                "sort_order": (index + 1) * 10,
            }
            for index, field in enumerate(existing_fields)
        ]
        return any(
            (
                str(payload.label or "").strip() != str(existing.get("label") or "").strip(),
                bool(payload.credentials_enabled) != bool(existing.get("credentials_enabled", False)),
                bool(payload.child_enabled) != bool(existing.get("child_enabled", False)),
                (str(payload.child_label or "").strip() or "Elements lies")
                != (str(existing.get("child_label") or "").strip() or "Elements lies"),
                int(payload.sort_order or 100) != int(existing.get("sort_order") or 100),
                normalized_fields != existing_fields,
            )
        )

    def _normalize_record_import_column_mappings(rows: list[dict] | None) -> list[dict[str, str]]:
        output: list[dict[str, str]] = []
        for row in list(rows or []):
            source_column = str((row or {}).get("source_column") or "").strip()
            target_field = str((row or {}).get("target_field") or "").strip() or "__auto__"
            custom_key = str((row or {}).get("custom_key") or "").strip()
            if not source_column:
                continue
            output.append({"source_column": source_column, "target_field": target_field, "custom_key": custom_key})
        return output

    def _with_record_import_created_fields(
        *,
        service: dict,
        headers: list[str],
        rows: list[list[str]],
        column_mappings: list[dict] | None,
    ) -> tuple[list[dict], list[dict[str, str]], list[dict]]:
        base_fields = normalize_service_fields(list(service.get("fields") or []))
        mappings = _normalize_record_import_column_mappings(column_mappings)
        create_sources = {
            str(row.get("source_column") or "").strip()
            for row in mappings
            if str(row.get("target_field") or "").strip() == "__create_field__"
        }
        if not create_sources:
            return base_fields, mappings, []
        create_mappings: list[dict[str, str]] = []
        custom_label_by_source: dict[str, str] = {}
        for header in list(headers or []):
            source = str(header or "").strip()
            selected = next((row for row in mappings if str(row.get("source_column") or "").strip() == source), {})
            if source not in create_sources:
                create_mappings.append({"source_column": source, "target_field": "__ignore__", "custom_key": ""})
                continue
            custom_label = str(selected.get("custom_key") or "").strip()
            custom_label_by_source[source] = custom_label
            create_mappings.append({"source_column": source, "target_field": "__create_field__", "custom_key": custom_label})
        inferred_fields, _detected_rows, _detected_columns = infer_service_fields_from_rows(
            labels=list(headers or []),
            rows=list(rows or []),
            column_mappings=create_mappings,
        )
        existing_keys = {
            str(field.get("field_key") or "").strip().lower()
            for field in base_fields
            if str(field.get("field_key") or "").strip()
        }
        next_sort = max([int(field.get("sort_order") or 0) for field in base_fields if isinstance(field, dict)] or [0])
        created_by_label: dict[str, dict] = {}
        created_fields: list[dict] = []
        for field in inferred_fields:
            row = dict(field or {})
            label = str(row.get("label") or "").strip()
            base_key = normalize_field_key(field_key=row.get("field_key"), label=label, index=len(base_fields) + len(created_fields))
            field_key = base_key
            suffix = 2
            while field_key.lower() in existing_keys:
                field_key = f"{base_key}_{suffix}"
                suffix += 1
            existing_keys.add(field_key.lower())
            next_sort += 10
            row["field_key"] = field_key
            row["sort_order"] = next_sort
            created_by_label[label] = row
            created_fields.append(row)
        created_by_source: dict[str, dict] = {}
        for source in create_sources:
            lookup_label = custom_label_by_source.get(source) or source
            created = created_by_label.get(lookup_label)
            if created:
                created_by_source[source] = created
        resolved_mappings: list[dict[str, str]] = []
        for row in mappings:
            source = str(row.get("source_column") or "").strip()
            if str(row.get("target_field") or "").strip() == "__create_field__":
                created = created_by_source.get(source)
                if created:
                    resolved_mappings.append({**row, "target_field": str(created.get("field_key") or "")})
                continue
            resolved_mappings.append(row)
        return [*base_fields, *created_fields], resolved_mappings, created_fields

    @app.get("/navigation/entities")
    def get_navigation_entities(api: ApiServices = Depends(get_services), session=Depends(require_session)):
        document = MariaDBSettingsStore(api.logs).load_document(NAVIGATION_SETTINGS_KEY) or {"revision": 0, "entities": []}
        modules = api.logs.list_subject_modules(subject=session.subject)
        entity_codes = api.logs.subject_navigation_entity_codes(subject=session.subject)
        visible = visible_entities(document, modules, entity_codes)
        all_visible = visible_entities(document, modules)
        return {"revision": document.get("revision", 0), "entities": visible,
                "assigned_module_codes": sorted({view["module_code"] for entity in all_visible for view in entity["modules"]})}

    @app.get("/dashboard/overview")
    def get_dashboard_overview(response: Response, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        response.headers['Cache-Control'] = 'no-store'
        document = MariaDBSettingsStore(api.logs).load_document(NAVIGATION_SETTINGS_KEY) or {'entities': []}
        modules = api.logs.list_subject_modules(subject=session.subject)
        entities = visible_entities(document, modules, api.logs.subject_navigation_entity_codes(subject=session.subject))
        backfill_record_index(manager=api.logs, batch_size=500)
        native_data = {}
        def native_overview(code, opening):
            if code == 'network_equipment':
                if code not in native_data:
                    native_data[code] = (api.model.list_devices(), api.logs.list_device_types())
                return network_equipment_overview(*native_data[code], opening)
            if code not in native_data:
                native_data[code] = _directory_agents_page(api=api, view='all', export_all=True, count_only=True)
            return directory_agents_overview(native_data[code], opening)
        return build_dashboard_overview(api.logs, modules, entities, lambda code: require_custom_service_permission(
            api=api, session=session, service_code=code, permission='read'),
            resolve_service=lambda code: _get_custom_service_or_404(api, code), native_overview=native_overview)

    @app.get("/admin/navigation/entities")
    def get_navigation_entities_admin(api: ApiServices = Depends(get_services), session=Depends(require_session)):
        require_module_activation_admin(api=api, session=session)
        document = MariaDBSettingsStore(api.logs).load_document(NAVIGATION_SETTINGS_KEY) or {"revision": 0, "entities": []}
        return {**document, "catalog": module_filter_catalog(api.logs)}

    @app.put("/admin/navigation/entities")
    def save_navigation_entities(payload: NavigationEntitiesRequest, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        require_module_activation_admin(api=api, session=session)
        settings = MariaDBSettingsStore(api.logs)
        previous = settings.load_document(NAVIGATION_SETTINGS_KEY) or {"revision": 0, "entities": []}
        if previous.get("revision",0) != payload.revision:
            raise HTTPException(409, "La navigation a changé. Rechargez sa configuration avant de réessayer.")
        try:
            entities = normalize_entities(payload.entities, module_filter_catalog(api.logs), previous.get("entities",[]))
            validate_entity_removal(api.logs, previous.get("entities", []), entities)
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        try:
            return settings.save_versioned_document(NAVIGATION_SETTINGS_KEY, {"entities": entities}, expected_revision=payload.revision)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/admin/modules", response_model=list[AdminModuleResponse])
    def list_admin_modules(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_user_manager_access),
    ) -> list[AdminModuleResponse]:
        lister = getattr(api.logs, "list_auth_modules", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Catalogue modules indisponible.")
        return [AdminModuleResponse(**row) for row in lister()]

    @app.put("/admin/modules/{module_code}/activation", response_model=AdminModuleResponse)
    def update_admin_module_activation(
        module_code: str,
        payload: AdminModuleActivationRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> AdminModuleResponse:
        require_module_activation_admin(api=api, session=session)
        setter = getattr(api.logs, "set_auth_module_active", None)
        if not callable(setter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Catalogue modules indisponible.")
        normalized_code = str(module_code or "").strip().lower()
        if not normalized_code:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Code module invalide.")
        protected_codes = {
            "monitoring", "directory_agents", "directory_services",
            custom_service_module_code("emails"), custom_service_module_code("technical_accounts"),
        }
        if normalized_code in protected_codes and not bool(payload.is_active):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce module systeme est requis par le socle et ne peut pas etre desactive.")
        updated = setter(code=normalized_code, is_active=bool(payload.is_active))
        if updated is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module introuvable.")
        return AdminModuleResponse(**updated)

    def role_navigation_kwargs(api, payload):
        if "navigation_entity_codes" not in payload.model_fields_set:
            return {}
        document = MariaDBSettingsStore(api.logs).load_document(NAVIGATION_SETTINGS_KEY) or {"entities": []}
        try:
            return {"navigation_entity_codes": validate_role_entities(payload.navigation_entity_codes, document)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/admin/roles", response_model=list[AdminRoleResponse])
    def list_admin_roles(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_user_manager_access),
    ) -> list[AdminRoleResponse]:
        lister = getattr(api.logs, "list_auth_roles", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des roles indisponible.")
        return [AdminRoleResponse(**_with_role_version_token(row)) for row in lister()]

    @app.post("/admin/roles", response_model=AdminRoleResponse)
    def create_admin_role(
        payload: AdminRoleUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> AdminRoleResponse:
        saver = getattr(api.logs, "save_auth_role", None)
        lister = getattr(api.logs, "list_auth_roles", None)
        if not callable(saver) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des roles indisponible.")
        navigation_kwargs = role_navigation_kwargs(api,payload)
        module_codes, module_permissions = _expand_role_read_dependencies(
            api=api, module_codes=list(payload.module_codes or []), module_permissions=dict(payload.module_permissions or {}),
        )
        saver(
            code=payload.code,
            label=payload.label,
            module_codes=module_codes,
            module_permissions=module_permissions,
            is_system=bool(payload.is_system),
            sort_order=int(payload.sort_order or 0),
            **navigation_kwargs,
        )
        match = next((row for row in lister() if str(row.get("code")) == str(payload.code).strip().lower()), None)
        if not match:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Role non persiste.")
        return AdminRoleResponse(**_with_role_version_token(match))

    @app.put("/admin/roles/{role_code}", response_model=AdminRoleResponse)
    def update_admin_role(
        role_code: str,
        payload: AdminRoleUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> AdminRoleResponse:
        saver = getattr(api.logs, "save_auth_role", None)
        lister = getattr(api.logs, "list_auth_roles", None)
        if not callable(saver) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des roles indisponible.")
        existing = next((row for row in lister() if str(row.get("code")) == str(role_code).strip().lower()), None)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role introuvable.")
        _assert_version_token(
            expected=_role_version_token(existing),
            received=str(payload.version_token or ""),
            resource_label=f"Role {role_code}",
        )
        navigation_kwargs = role_navigation_kwargs(api,payload)
        module_codes, module_permissions = _expand_role_read_dependencies(
            api=api, module_codes=list(payload.module_codes or []), module_permissions=dict(payload.module_permissions or {}),
        )
        saver(
            code=role_code,
            label=payload.label,
            module_codes=module_codes,
            module_permissions=module_permissions,
            is_system=bool(existing.get("is_system", False)),
            sort_order=int(payload.sort_order or 0),
            **navigation_kwargs,
        )
        match = next((row for row in lister() if str(row.get("code")) == str(role_code).strip().lower()), None)
        if not match:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role introuvable.")
        return AdminRoleResponse(**_with_role_version_token(match))

    @app.delete("/admin/roles/{role_code}", response_model=MessageResponse)
    def delete_admin_role(
        role_code: str,
        version_token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> MessageResponse:
        normalized = str(role_code or "").strip().lower()
        lister = getattr(api.logs, "list_auth_roles", None)
        deleter = getattr(api.logs, "delete_auth_role", None)
        if not callable(lister) or not callable(deleter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des roles indisponible.")
        role = next((row for row in lister() if str(row.get("code")) == normalized), None)
        if role is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role introuvable.")
        _assert_version_token(
            expected=_role_version_token(role),
            received=version_token,
            resource_label=f"Role {role_code}",
        )
        if bool(role.get("is_system")):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Suppression d'un role systeme interdite.")
        deleted = int(deleter(code=normalized) or 0)
        if deleted <= 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role introuvable.")
        return MessageResponse(message="Role supprime.")

    @app.get("/admin/users", response_model=list[AdminUserResponse])
    def list_admin_users(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_user_manager_access),
    ) -> list[AdminUserResponse]:
        lister = getattr(api.logs, "list_auth_users", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des utilisateurs indisponible.")
        return [AdminUserResponse(**_with_user_version_token(row)) for row in lister()]

    @app.post("/admin/users", response_model=AdminUserResponse)
    def create_admin_user(
        payload: AdminUserCreateRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_user_manager_access),
    ) -> AdminUserResponse:
        upsert_user = getattr(api.logs, "upsert_auth_user", None)
        set_roles = getattr(api.logs, "set_auth_user_roles", None)
        lister = getattr(api.logs, "list_auth_users", None)
        if not callable(upsert_user) or not callable(set_roles) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des utilisateurs indisponible.")
        role_codes = _normalize_single_role(list(payload.role_codes or []))
        if not role_codes:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Un role est requis.")
        require_admin_role_for_privileged_user_change(api=api, session=_session, role_codes=role_codes)
        try:
            upsert_user(
                subject=payload.subject,
                label=payload.label or payload.subject,
                password_hash=AuthService.hash_password(payload.password),
                must_change_password=bool(payload.must_change_password),
                is_active=bool(payload.is_active),
            )
            set_roles(subject=payload.subject, role_codes=role_codes)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        match = next((row for row in lister() if str(row.get("subject")) == str(payload.subject).strip().lower()), None)
        if not match:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Utilisateur non persiste.")
        return AdminUserResponse(**_with_user_version_token(match))

    @app.put("/admin/users/{subject}", response_model=AdminUserResponse)
    def update_admin_user(
        subject: str,
        payload: AdminUserUpdateRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_user_manager_access),
    ) -> AdminUserResponse:
        getter = getattr(api.logs, "get_auth_user", None)
        upsert_user = getattr(api.logs, "upsert_auth_user", None)
        set_password = getattr(api.logs, "set_auth_user_password", None)
        set_roles = getattr(api.logs, "set_auth_user_roles", None)
        lister = getattr(api.logs, "list_auth_users", None)
        if not callable(getter) or not callable(upsert_user) or not callable(set_password) or not callable(set_roles) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des utilisateurs indisponible.")
        existing = getter(subject=subject)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable.")
        current_row = next((row for row in lister() if str(row.get("subject")) == str(subject).strip().lower()), None)
        if current_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable.")
        _assert_version_token(
            expected=_user_version_token(current_row),
            received=str(payload.version_token or ""),
            resource_label=f"Utilisateur {subject}",
        )
        role_codes = _normalize_single_role(list(payload.role_codes or []))
        if not role_codes:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Un role est requis.")
        require_admin_role_for_privileged_user_change(
            api=api, session=_session, role_codes=[*list(current_row.get("role_codes") or []), *role_codes],
        )
        normalized_subject = str(subject or "").strip().lower()
        if normalized_subject == "sa" and role_codes != ["admin"]:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Le compte sa doit conserver le role admin.")
        try:
            upsert_user(
                subject=normalized_subject,
                label=payload.label or existing.get("label") or normalized_subject,
                password_hash=str(existing.get("password_hash") or ""),
                must_change_password=bool(payload.must_change_password),
                is_active=bool(payload.is_active),
            )
            new_password = str(payload.password or "").strip()
            if new_password:
                set_password(
                    subject=normalized_subject,
                    password_hash=AuthService.hash_password(new_password),
                    must_change_password=bool(payload.must_change_password),
                )
            set_roles(subject=normalized_subject, role_codes=role_codes)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        match = next((row for row in lister() if str(row.get("subject")) == normalized_subject), None)
        if not match:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Utilisateur non persiste.")
        return AdminUserResponse(**_with_user_version_token(match))

    @app.delete("/admin/users/{subject}", response_model=MessageResponse)
    def delete_admin_user(
        subject: str,
        version_token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_user_manager_access),
    ) -> MessageResponse:
        normalized = str(subject or "").strip().lower()
        if normalized in {"sa"}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Suppression du compte sa interdite.")
        lister = getattr(api.logs, "list_auth_users", None)
        deleter = getattr(api.logs, "delete_auth_user", None)
        if not callable(deleter) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des utilisateurs indisponible.")
        current_row = next((row for row in lister() if str(row.get("subject") or "").strip().lower() == normalized), None)
        if current_row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable.")
        require_admin_role_for_privileged_user_change(
            api=api, session=_session, role_codes=list(current_row.get("role_codes") or []),
        )
        _assert_version_token(
            expected=_user_version_token(current_row),
            received=version_token,
            resource_label=f"Utilisateur {subject}",
        )
        deleted = int(deleter(subject=normalized) or 0)
        if deleted <= 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Utilisateur introuvable.")
        return MessageResponse(message="Utilisateur supprime.")

    @app.get("/admin/shared-lists", response_model=list[SharedListResponse])
    def list_admin_shared_lists(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> list[SharedListResponse]:
        return [SharedListResponse(**_with_shared_list_version_token(row)) for row in _list_shared_lists_or_501(api)]

    @app.post("/admin/shared-lists", response_model=SharedListResponse)
    def create_admin_shared_list(
        payload: SharedListUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> SharedListResponse:
        saver = getattr(api.logs, "save_shared_list", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion referentiels indisponible.")
        normalized_code = normalize_service_code(code=payload.code, label=payload.label)
        _require_shared_list_editable(normalized_code)
        try:
            row = saver(
                code=normalized_code,
                label=str(payload.label or "").strip(),
                is_system=bool(payload.is_system),
                sort_order=int(payload.sort_order or 100),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return SharedListResponse(**_with_shared_list_version_token(row))

    @app.put("/admin/shared-lists/{list_code}", response_model=SharedListResponse)
    def update_admin_shared_list(
        list_code: str,
        payload: SharedListUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> SharedListResponse:
        _require_shared_list_editable(list_code)
        saver = getattr(api.logs, "save_shared_list", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion referentiels indisponible.")
        existing = _get_shared_list_or_404(api, list_code)
        _assert_version_token(
            expected=_shared_list_version_token(existing),
            received=str(payload.version_token or ""),
            resource_label=f"Referentiel {list_code}",
        )
        try:
            row = saver(
                code=str(list_code or "").strip().lower(),
                label=str(payload.label or "").strip(),
                is_system=bool(payload.is_system),
                sort_order=int(payload.sort_order or 100),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return SharedListResponse(**_with_shared_list_version_token(row))

    @app.delete("/admin/shared-lists/{list_code}", response_model=MessageResponse)
    def delete_admin_shared_list(
        list_code: str,
        version_token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> MessageResponse:
        _require_shared_list_editable(list_code)
        deleter = getattr(api.logs, "delete_shared_list", None)
        if not callable(deleter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion referentiels indisponible.")
        existing = _get_shared_list_or_404(api, list_code)
        _assert_version_token(
            expected=_shared_list_version_token(existing),
            received=version_token,
            resource_label=f"Referentiel {list_code}",
        )
        if bool(existing.get("is_system")):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Suppression d'un referentiel systeme interdite.")
        deleted = int(deleter(code=str(list_code or "").strip().lower()) or 0)
        if deleted <= 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referentiel introuvable.")
        return MessageResponse(message="Referentiel supprime.")

    @app.get("/admin/shared-lists/{list_code}/items", response_model=list[SharedListItemResponse])
    def list_admin_shared_list_items(
        list_code: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> list[SharedListItemResponse]:
        lister = getattr(api.logs, "list_shared_list_items", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion referentiels indisponible.")
        shared_list = _get_shared_list_or_404(api, list_code)
        try:
            rows = lister(list_code=str(shared_list.get("code") or list_code))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture valeurs referentiel impossible: {exc}") from exc
        return [SharedListItemResponse(**_with_shared_list_item_version_token(row)) for row in list(rows or [])]

    @app.post("/admin/shared-lists/{list_code}/items", response_model=SharedListItemResponse)
    def create_admin_shared_list_item(
        list_code: str,
        payload: SharedListItemUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> SharedListItemResponse:
        _require_shared_list_editable(list_code)
        saver = getattr(api.logs, "save_shared_list_item", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion referentiels indisponible.")
        shared_list = _get_shared_list_or_404(api, list_code)
        normalized_item_code = normalize_service_code(code=payload.code, label=payload.label)
        try:
            row = saver(
                list_code=str(shared_list.get("code") or list_code),
                code=normalized_item_code,
                label=str(payload.label or "").strip(),
                is_active=bool(payload.is_active),
                sort_order=int(payload.sort_order or 100),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return SharedListItemResponse(**_with_shared_list_item_version_token(row))

    @app.put("/admin/shared-lists/{list_code}/items/{item_code}", response_model=SharedListItemResponse)
    def update_admin_shared_list_item(
        list_code: str,
        item_code: str,
        payload: SharedListItemUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> SharedListItemResponse:
        _require_shared_list_editable(list_code)
        saver = getattr(api.logs, "save_shared_list_item", None)
        lister = getattr(api.logs, "list_shared_list_items", None)
        if not callable(saver) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion referentiels indisponible.")
        shared_list = _get_shared_list_or_404(api, list_code)
        rows = list(lister(list_code=str(shared_list.get("code") or list_code)) or [])
        existing = next((row for row in rows if str(row.get("code") or "").strip().lower() == str(item_code or "").strip().lower()), None)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Valeur referentiel introuvable.")
        _assert_version_token(
            expected=_shared_list_item_version_token(existing),
            received=str(payload.version_token or ""),
            resource_label=f"Valeur {item_code}",
        )
        try:
            row = saver(
                list_code=str(shared_list.get("code") or list_code),
                code=str(item_code or "").strip().lower(),
                label=str(payload.label or "").strip(),
                is_active=bool(payload.is_active),
                sort_order=int(payload.sort_order or 100),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return SharedListItemResponse(**_with_shared_list_item_version_token(row))

    @app.delete("/admin/shared-lists/{list_code}/items/{item_code}", response_model=MessageResponse)
    def delete_admin_shared_list_item(
        list_code: str,
        item_code: str,
        version_token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> MessageResponse:
        _require_shared_list_editable(list_code)
        deleter = getattr(api.logs, "delete_shared_list_item", None)
        lister = getattr(api.logs, "list_shared_list_items", None)
        if not callable(deleter) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion referentiels indisponible.")
        shared_list = _get_shared_list_or_404(api, list_code)
        rows = list(lister(list_code=str(shared_list.get("code") or list_code)) or [])
        existing = next((row for row in rows if str(row.get("code") or "").strip().lower() == str(item_code or "").strip().lower()), None)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Valeur referentiel introuvable.")
        _assert_version_token(
            expected=_shared_list_item_version_token(existing),
            received=version_token,
            resource_label=f"Valeur {item_code}",
        )
        deleted = int(
            deleter(
                list_code=str(shared_list.get("code") or list_code),
                code=str(item_code or "").strip().lower(),
            ) or 0
        )
        if deleted <= 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Valeur referentiel introuvable.")
        return MessageResponse(message="Valeur referentiel supprimee.")

    @app.post("/admin/shared-lists/{list_code}/items/import", response_model=SharedListImportResponse)
    @app.post("/admin/shared-lists/{list_code}/import-items", response_model=SharedListImportResponse)
    def import_admin_shared_list_items(
        list_code: str,
        payload: CustomServiceImportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> SharedListImportResponse:
        _require_shared_list_editable(list_code)
        _get_shared_list_or_404(api, list_code)
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        selected_sheet_name = ""
        available_sheets: list[str] = []
        try:
            selected_sheet_name, available_sheets = resolve_tabular_sheet_selection(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=str(payload.sheet_name or ""),
            )
            parsed = parse_tabular_file_with_metadata(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=selected_sheet_name,
                header_mode=str(payload.header_mode or ""),
                header_row_number=int(payload.header_row_number or 1),
            )
            source_headers = parsed.headers
            source_rows = parsed.rows
            items, detected_rows, detected_columns = infer_shared_list_items_from_rows(
                labels=source_headers,
                rows=source_rows,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse du fichier impossible: {exc}") from exc
        return SharedListImportResponse(
            items=items,
            detected_rows=int(detected_rows),
            detected_columns=int(detected_columns),
            source_headers=[str(item or "") for item in list(source_headers or [])],
            source_rows_preview=[
                [str(value or "") for value in list(row or [])]
                for row in list(parsed.source_rows or [])[:12]
            ],
            available_sheets=[str(item or "") for item in list(available_sheets or []) if str(item or "").strip()],
            selected_sheet_name=str(selected_sheet_name or ""),
            detected_header_row_number=int(parsed.detected_header_row_number or 1),
            effective_header_mode=str(parsed.effective_header_mode or "auto"),
        )

    @app.get("/admin/shared-lists/{list_code}/items/export")
    @app.get("/admin/shared-lists/{list_code}/export-items")
    def export_admin_shared_list_items(
        list_code: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> StreamingResponse:
        lister = getattr(api.logs, "list_shared_list_items", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion referentiels indisponible.")
        shared_list = _get_shared_list_or_404(api, list_code)
        normalized_code = str(shared_list.get("code") or list_code).strip().lower()
        try:
            rows = list(lister(list_code=normalized_code) or [])
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Export referentiel impossible: {exc}") from exc
        export_rows = [
            {
                "code": str(row.get("code") or ""),
                "label": str(row.get("label") or ""),
                "is_active": "1" if bool(row.get("is_active", True)) else "0",
                "sort_order": int(row.get("sort_order") or 0),
            }
            for row in rows
        ]
        csv_bytes = encode_csv_bytes(
            headers=["code", "label", "is_active", "sort_order"],
            rows=export_rows,
        )
        filename = f"shared_list_{normalized_code}.csv"
        return _csv_stream_response(csv_bytes=csv_bytes, filename=filename)

    @app.get("/admin/custom-services", response_model=list[CustomServiceResponse])
    def list_admin_custom_services(
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[CustomServiceResponse]:
        subject = str(getattr(session, "subject", "") or "").strip().lower()
        is_admin = subject == "sa" or _subject_has_role(api=api, subject=subject, role_code="admin")
        return [
            CustomServiceResponse(**_with_custom_service_version_token(_with_resolved_custom_service(api, row)))
            for row in _list_custom_services_or_501(api)
            if _has_relation_entity_permission(
                api=api,
                session=session,
                service_code=str(row.get("code") or ""),
            )
            or is_admin
            or (subject and subject == str(row.get("owner_subject") or "").strip().lower())
        ]

    @app.get("/admin/custom-services/{service_code}/relations", response_model=list[CustomServiceRelationResponse])
    def list_admin_custom_service_relations(
        service_code: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[CustomServiceRelationResponse]:
        service = _get_relation_entity_or_404(api, service_code)
        require_relation_entity_permission(api=api, session=session, service_code=str(service.get("code") or service_code))
        lister = getattr(api.logs, "list_custom_service_relations", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des relations indisponible.")
        normalized_code = _normalize_relation_entity_code(api, service.get("code") or service_code)
        try:
            rows = list(lister(service_code=normalized_code) or [])
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture relations impossible: {exc}") from exc
        return [
            CustomServiceRelationResponse(**row)
            for row in rows
            if _has_relation_entity_permission(
                api=api,
                session=session,
                service_code=(
                    str(row.get("target_service_code") or "")
                    if _normalize_relation_entity_code(api, row.get("source_service_code") or "") == normalized_code
                    else str(row.get("source_service_code") or "")
                ),
            )
        ]

    @app.put("/admin/custom-services/{service_code}/relations", response_model=list[CustomServiceRelationResponse])
    def replace_admin_custom_service_relations(
        service_code: str,
        payload: CustomServiceRelationsReplaceRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[CustomServiceRelationResponse]:
        service = _get_relation_entity_or_404(api, service_code)
        replacer = getattr(api.logs, "replace_custom_service_relations", None)
        if not callable(replacer):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des relations indisponible.")
        normalized_code = _normalize_relation_entity_code(api, service.get("code") or service_code)
        if _is_reserved_system_entity_code(api, normalized_code) or _is_system_custom_service_code(api, normalized_code):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Les relations systeme se configurent depuis le socle annuaire.")
        require_owned_custom_service_permission(api=api, session=session, service_code=normalized_code, permission="update", service=service)
        relations_payload = [
            relation.model_dump() if hasattr(relation, "model_dump") else dict(relation)
            for relation in list(payload.relations or [])
        ]
        try:
            rows = list(replacer(
                service_code=normalized_code,
                relations=relations_payload,
                allow_linked_relation_deletion=bool(payload.allow_linked_relation_deletion),
            ) or [])
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Enregistrement relations impossible: {exc}") from exc
        return [CustomServiceRelationResponse(**row) for row in rows]

    @app.post("/admin/custom-services/{service_code}/relations", response_model=CustomServiceRelationResponse)
    def upsert_admin_custom_service_relation(
        service_code: str,
        payload: CustomServiceRelationUpsertRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceRelationResponse:
        service = _get_relation_entity_or_404(api, service_code)
        saver = getattr(api.logs, "save_custom_service_relation", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des relations indisponible.")
        normalized_code = _normalize_relation_entity_code(api, service.get("code") or service_code)
        if _is_reserved_system_entity_code(api, normalized_code) or _is_system_custom_service_code(api, normalized_code):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Les relations systeme se configurent depuis le socle annuaire.")
        require_owned_custom_service_permission(api=api, session=session, service_code=normalized_code, permission="update", service=service)
        relation_payload = payload.model_dump() if hasattr(payload, "model_dump") else dict(payload)
        if not str(relation_payload.get("target_service_code") or "").strip() and str(relation_payload.get("service_code") or "").strip():
            relation_payload["target_service_code"] = str(relation_payload.get("service_code") or "").strip()
        try:
            row = saver(source_service_code=normalized_code, relation=relation_payload)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Enregistrement relation impossible: {exc}") from exc
        return CustomServiceRelationResponse(**row)

    @app.delete("/admin/custom-services/{service_code}/relations/{relation_id}", response_model=MessageResponse)
    def delete_admin_custom_service_relation(
        service_code: str,
        relation_id: int,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        service = _get_relation_entity_or_404(api, service_code)
        normalized_code = _normalize_relation_entity_code(api, service.get("code") or service_code)
        if _is_reserved_system_entity_code(api, normalized_code) or _is_system_custom_service_code(api, normalized_code):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Une relation systeme ne peut pas etre supprimee depuis les services personnalises.")
        require_owned_custom_service_permission(api=api, session=session, service_code=normalized_code, permission="update", service=service)
        deleter = getattr(api.logs, "delete_custom_service_relation", None)
        if not callable(deleter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des relations indisponible.")
        try:
            deleted = int(
                deleter(
                    relation_id=relation_id,
                    source_service_code=normalized_code,
                ) or 0
            )
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Suppression relation impossible: {exc}") from exc
        if deleted <= 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relation introuvable.")
        return MessageResponse(message="Relation supprimee.")

    @app.get("/admin/custom-services/{service_code}/relations/{relation_id}/impact", response_model=CustomServiceRelationImpactResponse)
    def get_admin_custom_service_relation_impact(
        service_code: str,
        relation_id: int,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceRelationImpactResponse:
        service = _get_relation_entity_or_404(api, service_code)
        require_custom_service_definition_permission(api=api, session=session, service_code=service_code, service=service)
        impact_getter = getattr(api.logs, "get_custom_service_relation_impact", None)
        if not callable(impact_getter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Analyse d'impact relation indisponible.")
        try:
            impact = impact_getter(
                relation_id=int(relation_id or 0),
                service_code=_normalize_relation_entity_code(api, service.get("code") or service_code),
            )
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse impact relation impossible: {exc}") from exc
        if not impact:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relation introuvable.")
        return CustomServiceRelationImpactResponse(**impact)

    @app.post("/admin/custom-services/import/fields", response_model=CustomServiceImportResponse)
    @app.post("/admin/custom-services/import-fields", response_model=CustomServiceImportResponse)
    @app.post("/admin/custom-services/fields/import", response_model=CustomServiceImportResponse)
    @app.post("/admin/custom-services/import", response_model=CustomServiceImportResponse)
    def import_admin_custom_service_fields(
        payload: CustomServiceImportRequest,
        _api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> CustomServiceImportResponse:
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        selected_sheet_name = ""
        available_sheets: list[str] = []
        try:
            selected_sheet_name, available_sheets = resolve_tabular_sheet_selection(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=str(payload.sheet_name or ""),
            )
            parsed = parse_tabular_file_with_metadata(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=selected_sheet_name,
                header_mode=str(payload.header_mode or ""),
                header_row_number=int(payload.header_row_number or 1),
            )
            source_headers = parsed.headers
            source_rows = parsed.rows
            import_until_row = max(0, int(payload.import_until_row_number or 0))
            if import_until_row > 0:
                row_limit = max(0, import_until_row - int(parsed.detected_header_row_number or 1))
                source_rows = list(source_rows or [])[:row_limit]
            fields, detected_rows, detected_columns = infer_service_fields_from_rows(
                labels=source_headers,
                rows=source_rows,
                column_mappings=list(payload.column_mappings or []),
            )
            effective_mapping = resolve_service_field_import_mapping(
                source_headers,
                list(payload.column_mappings or []),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse du fichier impossible: {exc}") from exc
        return CustomServiceImportResponse(
            fields=fields,
            detected_rows=int(detected_rows),
            detected_columns=int(detected_columns),
            source_headers=[str(item or "") for item in list(source_headers or [])],
            source_rows_preview=[
                [str(value or "") for value in list(row or [])]
                for row in list(parsed.source_rows or [])[:12]
            ],
            available_sheets=[str(item or "") for item in list(available_sheets or []) if str(item or "").strip()],
            selected_sheet_name=str(selected_sheet_name or ""),
            detected_header_row_number=int(parsed.detected_header_row_number or 1),
            effective_header_mode=str(parsed.effective_header_mode or "auto"),
            effective_mapping=effective_mapping,
        )

    @app.get("/admin/custom-services/{service_code}/fields/export")
    @app.get("/admin/custom-services/{service_code}/export/fields")
    def export_admin_custom_service_fields(
        service_code: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> StreamingResponse:
        service = _get_custom_service_or_404(api, service_code)
        normalized_code = str(service.get("code") or service_code).strip().lower()
        fields = list(service.get("fields") or [])
        export_rows = [
            {
                "field_key": str(row.get("field_key") or ""),
                "label": str(row.get("label") or ""),
                "field_kind": str(row.get("field_kind") or ""),
                "required": "1" if bool(row.get("required", False)) else "0",
                "list_source_kind": str(row.get("list_source_kind") or "local"),
                "shared_list_code": str(row.get("shared_list_code") or ""),
                "options": str(row.get("options") or ""),
                "default_value": str(row.get("default_value") or ""),
                "sort_order": int(row.get("sort_order") or 0),
            }
            for row in fields
        ]
        csv_bytes = encode_csv_bytes(
            headers=[
                "field_key",
                "label",
                "field_kind",
                "required",
                "list_source_kind",
                "shared_list_code",
                "options",
                "default_value",
                "sort_order",
            ],
            rows=export_rows,
        )
        filename = f"service_fields_{normalized_code}.csv"
        return _csv_stream_response(csv_bytes=csv_bytes, filename=filename)

    @app.get("/admin/custom-services/{service_code}/package-dependencies")
    def get_admin_custom_service_package_dependencies(
        service_code: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> dict[str, object]:
        service = _get_custom_service_or_404(api, service_code)
        code = str(service.get("code") or service_code).strip().lower()
        relations = [
            dict(relation or {})
            for relation in api.logs.list_custom_service_relations()
            if code in {
                str((relation or {}).get("source_service_code") or "").strip().lower(),
                str((relation or {}).get("target_service_code") or "").strip().lower(),
            }
        ]
        services_by_code = {
            str(item.get("code") or "").strip().lower(): dict(item or {})
            for item in api.logs.list_custom_services()
        }
        related_codes = {
            related_code
            for relation in relations
            for related_code in (
                str(relation.get("source_service_code") or "").strip().lower(),
                str(relation.get("target_service_code") or "").strip().lower(),
            )
            if related_code and related_code != code and related_code in services_by_code
        }
        return {
            "service": {"code": code, "label": str(service.get("label") or code)},
            "relations": relations,
            "related_services": [
                {"code": related_code, "label": str(services_by_code[related_code].get("label") or related_code)}
                for related_code in sorted(related_codes)
            ],
        }

    @app.get("/admin/custom-services/{service_code}/deactivation-dependencies")
    def get_admin_custom_service_deactivation_dependencies(
        service_code: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> dict[str, object]:
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_definition_permission(api=api, session=session, service_code=service_code, service=service)
        code = str(service.get("code") or service_code).strip().lower()
        group_lister = getattr(api.logs, "custom_service_dependency_group", None)
        group_codes = list(group_lister(code=code) or []) if callable(group_lister) else [code]
        services_by_code = {
            str(item.get("code") or "").strip().lower(): dict(item or {})
            for item in api.logs.list_custom_services()
        }
        affected = [
            {"code": item_code, "label": str(services_by_code.get(item_code, {}).get("label") or item_code)}
            for item_code in group_codes
            if item_code != code and bool(services_by_code.get(item_code, {}).get("is_active"))
        ]
        return {
            "service": {"code": code, "label": str(service.get("label") or code)},
            "affected_services": affected,
        }

    @app.post("/admin/custom-services/package/export")
    def export_admin_custom_service_package(
        payload: CustomServicePackageExportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> StreamingResponse:
        package = _build_custom_service_package(api.logs, payload)
        filename = "itops-modules-" + "-".join(package["manifest"]["service_codes"][:3]) + ".json"
        return StreamingResponse(
            iter([json.dumps(package, ensure_ascii=False, indent=2).encode("utf-8")]),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/admin/database/audits/purchases-relations/export")
    @app.get("/admin/database/migrations/purchases-engagements/export", include_in_schema=False)
    def export_purchases_relations_audit(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> StreamingResponse:
        snapshot = _build_purchases_relations_audit(api.logs)
        filename = f"itops-audit-relations-achats-{_backup_timestamp()}.json"
        return StreamingResponse(
            iter([json.dumps(snapshot, ensure_ascii=False, indent=2).encode("utf-8")]),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/admin/custom-services/package/import/preview")
    def preview_admin_custom_service_package_import(
        payload: CustomServicePackageImportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> dict[str, object]:
        package = _decode_custom_service_package(payload.content_base64)
        return _preview_custom_service_package_import(api.logs, package, payload)

    @app.post("/admin/custom-services/package/import/apply")
    def apply_admin_custom_service_package_import(
        payload: CustomServicePackageImportRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_role_manager_role),
    ) -> dict[str, object]:
        package = _decode_custom_service_package(payload.content_base64)
        try:
            return _apply_custom_service_package_import(api.logs, package, payload, changed_by=str(session.subject or ""))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    @app.post("/admin/custom-services", response_model=CustomServiceResponse)
    def create_admin_custom_service(
        payload: CustomServiceUpsertRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceResponse:
        saver = getattr(api.logs, "save_custom_service", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des services indisponible.")
        normalized_code, normalized_fields = _normalize_custom_service_upsert_payload(api, payload)
        subject = str(session.subject or "").strip().lower()
        if subject != "sa":
            checker = getattr(api.logs, "subject_has_module_permission", None)
            if not callable(checker) or not checker(subject=subject, module_code="module_builder", permission="create"):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Droit de creation de module requis.")
        if _is_reserved_system_entity_code(api, normalized_code) or _is_system_custom_service_code(api, normalized_code):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Ce nom est reserve a un module systeme et ne peut pas etre utilise comme service personnalise.",
            )
        try:
            row = saver(
                code=normalized_code,
                label=str(payload.label or "").strip(),
                is_active=bool(payload.is_active) or bool(payload.is_technical),
                is_technical=bool(payload.is_technical),
                credentials_enabled=bool(payload.credentials_enabled),
                child_enabled=bool(payload.child_enabled),
                child_label=str(payload.child_label or "").strip() or "Elements lies",
                sort_order=int(payload.sort_order or 100),
                fields=normalized_fields,
                icon=str(payload.icon or "").strip(),
                color=str(payload.color or "").strip(),
                owner_role_code="",
                owner_subject=subject,
                create_only=True,
                treeview_config=json.dumps({"tile": dict(payload.tile_config or {}), "directory_association": _normalize_directory_association(payload.directory_association), "relationship_inheritance": _normalize_relationship_inheritance_config(api, payload.relationship_inheritance), "notification_rules": list(payload.notification_rules or []), "automation_rules": list(payload.automation_rules or []), "validation_rules": list(payload.validation_rules or [])}, ensure_ascii=False),
            )
        except CustomServiceAlreadyExistsError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Creation service impossible: {exc}") from exc
        return CustomServiceResponse(**_with_custom_service_version_token(_with_resolved_custom_service(api, row)))

    @app.put("/admin/custom-services/{service_code}", response_model=CustomServiceResponse)
    def update_admin_custom_service(
        service_code: str,
        payload: CustomServiceUpsertRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceResponse:
        saver = getattr(api.logs, "save_custom_service", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des services indisponible.")
        existing = _get_custom_service_or_404(api, service_code)
        require_custom_service_definition_permission(api=api, session=session, service_code=str(existing.get("code") or service_code), service=existing)
        _assert_version_token(
            expected=_custom_service_version_token(existing),
            received=str(payload.version_token or ""),
            resource_label=f"Service {service_code}",
        )
        normalized_code, normalized_fields = _normalize_custom_service_upsert_payload(api, payload, code_override=service_code)
        if _is_reserved_system_entity_code(api, normalized_code):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Ce nom est reserve a un module systeme et ne peut pas etre utilise comme service personnalise.",
            )
        if _is_system_custom_service_code(api, normalized_code) and _custom_service_system_definition_changed(existing, payload, normalized_fields):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Ce module systeme ne peut etre modifie que pour afficher ou masquer sa tuile.",
            )
        if _is_system_custom_service_code(api, normalized_code) and not bool(payload.is_active):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce module systeme est requis par le socle et ne peut pas etre desactive.")
        sync_managed = getattr(api.logs, "is_custom_service_sync_managed", None)
        if not bool(payload.is_active) and callable(sync_managed) and bool(sync_managed(code=normalized_code)):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce module est alimente par une synchronisation Active Directory active et ne peut pas etre desactive.")
        if _is_system_custom_service_code(api, normalized_code):
            normalized_fields = normalize_service_fields(list(existing.get("fields") or []))
            payload.label = str(existing.get("label") or "").strip()
            payload.is_technical = bool(existing.get("is_technical", False))
            payload.credentials_enabled = bool(existing.get("credentials_enabled", False))
            payload.child_enabled = bool(existing.get("child_enabled", False))
            payload.child_label = str(existing.get("child_label") or "Elements lies").strip() or "Elements lies"
            payload.sort_order = int(existing.get("sort_order") or 100)
            payload.icon = str(existing.get("icon") or "").strip()
            payload.color = str(existing.get("color") or "").strip()
            payload.tile_config = dict(existing.get("tile_config") or {})
            payload.directory_association = dict(existing.get("directory_association") or {})
            payload.relationship_inheritance = dict(existing.get("relationship_inheritance") or {})
            payload.validation_rules = list(existing.get("validation_rules") or [])
        # Several focused settings screens update only part of a module.  Keep
        # its visual identity when their older payload does not include it.
        if "color" not in payload.model_fields_set:
            payload.color = str(existing.get("color") or "").strip()
        if "icon" not in payload.model_fields_set:
            payload.icon = str(existing.get("icon") or "").strip()
        requested_active = bool(payload.is_active) or bool(payload.is_technical)
        if not requested_active:
            group_lister = getattr(api.logs, "custom_service_dependency_group", None)
            group_codes = list(group_lister(code=normalized_code) or []) if callable(group_lister) else [normalized_code]
            for linked_code in group_codes:
                if str(linked_code or "").strip().lower() == normalized_code:
                    continue
                try:
                    require_custom_service_definition_permission(api=api, session=session, service_code=linked_code)
                except HTTPException as exc:
                    if exc.status_code != status.HTTP_403_FORBIDDEN:
                        raise
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Droit de configuration requis sur tous les modules lies pour les desactiver.",
                    ) from exc
        try:
            row = saver(
                code=normalized_code,
                label=str(payload.label or "").strip(),
                is_active=requested_active,
                is_technical=bool(payload.is_technical),
                credentials_enabled=bool(payload.credentials_enabled),
                child_enabled=bool(payload.child_enabled),
                child_label=str(payload.child_label or "").strip() or "Elements lies",
                sort_order=int(payload.sort_order or 100),
                fields=normalized_fields,
                icon=str(payload.icon or "").strip(),
                color=str(payload.color or "").strip(),
                treeview_config=json.dumps({"tile": dict(payload.tile_config or {}), "directory_association": _normalize_directory_association(payload.directory_association), "relationship_inheritance": _normalize_relationship_inheritance_config(api, payload.relationship_inheritance), "notification_rules": list(payload.notification_rules or []), "automation_rules": list(payload.automation_rules or []), "validation_rules": list(payload.validation_rules or [])}, ensure_ascii=False),
            )
            if not requested_active:
                deactivator = getattr(api.logs, "deactivate_custom_service_dependency_group", None)
                if callable(deactivator):
                    deactivator(code=normalized_code)
                    row = _get_custom_service_or_404(api, normalized_code)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Mise a jour service impossible: {exc}") from exc
        resolved_row = _with_resolved_custom_service(api, row)
        _resync_custom_service_date_notification_tasks(api, service=resolved_row)
        return CustomServiceResponse(**_with_custom_service_version_token(resolved_row))

    @app.post("/admin/custom-services/{service_code}/credentials/purge", response_model=MessageResponse)
    def purge_admin_custom_service_credentials(
        service_code: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> MessageResponse:
        service = _get_custom_service_or_404(api, service_code)
        normalized_service_code = str(service.get("code") or service_code).strip().lower()
        lister = getattr(api.logs, "list_custom_service_records", None)
        credential_record_ids = []
        if callable(lister):
            credential_record_ids = [
                str(row.get("id") or "").strip()
                for row in list(lister(service_code=normalized_service_code) or [])
                if str(row.get("id") or "").strip()
            ]
        purger = getattr(api.logs, "purge_custom_service_record_credentials", None)
        if callable(purger):
            try:
                updated_rows = int(
                    purger(
                        service_code=normalized_service_code,
                        credential_keys=list(CUSTOM_SERVICE_CREDENTIAL_PURGE_KEYS),
                    ) or 0
                )
            except Exception as exc:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Purge des identifiants impossible: {exc}") from exc
            for record_id in credential_record_ids:
                _store_custom_service_record_password(normalized_service_code, record_id, "")
            return MessageResponse(message=f"Identifiants supprimes sur {max(updated_rows, len(credential_record_ids))} fiche(s).")

        saver = getattr(api.logs, "save_custom_service_record", None)
        if not callable(lister) or not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Purge des identifiants indisponible.")
        try:
            rows = list(lister(service_code=normalized_service_code) or [])
            updated_rows = 0
            for row in rows:
                values = dict(row.get("values") or {})
                changed = False
                for key in CUSTOM_SERVICE_CREDENTIAL_PURGE_KEYS:
                    if key in values:
                        values.pop(key, None)
                        changed = True
                if not changed:
                    continue
                saver(
                    service_code=normalized_service_code,
                    record_id=str(row.get("id") or ""),
                    values=values,
                    children=list(row.get("children") or []),
                )
                updated_rows += 1
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Purge des identifiants impossible: {exc}") from exc
        return MessageResponse(message=f"Identifiants supprimes sur {updated_rows} fiche(s).")

    @app.get("/admin/custom-services/{service_code}/delete-impact", response_model=CustomServiceDeleteImpactResponse)
    def get_admin_custom_service_delete_impact(
        service_code: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceDeleteImpactResponse:
        existing = _get_custom_service_or_404(api, service_code)
        require_owned_custom_service_permission(api=api, session=session, service_code=service_code, permission="delete")
        impact_getter = getattr(api.logs, "get_custom_service_delete_impact", None)
        if not callable(impact_getter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Analyse d'impact service indisponible.")
        normalized = str(existing.get("code") or service_code).strip().lower()
        try:
            impact = impact_getter(service_code=normalized)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse impact service impossible: {exc}") from exc
        return CustomServiceDeleteImpactResponse(**(impact or {"service_code": normalized}))

    @app.delete("/admin/custom-services/{service_code}", response_model=MessageResponse)
    def delete_admin_custom_service(
        service_code: str,
        version_token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        deleter = getattr(api.logs, "delete_custom_service", None)
        profile_lister = getattr(api.logs, "list_sync_source_profiles", None)
        profile_deleter = getattr(api.logs, "delete_sync_source_profile", None)
        if not callable(deleter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des services indisponible.")
        normalized = str(service_code or "").strip().lower()
        if _is_reserved_system_entity_code(api, normalized) or _is_system_custom_service_code(api, normalized):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Ce module systeme n'est pas un service personnalise.",
            )
        existing = _get_custom_service_or_404(api, service_code)
        require_owned_custom_service_permission(api=api, session=session, service_code=str(existing.get("code") or service_code), permission="delete", service=existing)
        _assert_version_token(
            expected=_custom_service_version_token(existing),
            received=version_token,
            resource_label=f"Service {service_code}",
        )
        try:
            deleted = int(deleter(code=normalized) or 0)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Suppression service impossible: {exc}") from exc
        if deleted <= 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service introuvable.")
        # A profile is only the AD feeder configuration for a custom module.
        # Keeping it after the module is deleted makes a source appear linked
        # to a module that no longer exists.
        deleted_profiles = 0
        if callable(profile_lister) and callable(profile_deleter):
            for profile in list(profile_lister(source_kind="active_directory") or []):
                options = dict(profile.get("options") or {})
                destination = str(options.get("destination_module") or "").strip().lower()
                service_target = str(options.get("service_code") or "").strip().lower()
                if destination == f"service:{normalized}" or service_target == normalized:
                    deleted_profiles += int(profile_deleter(profile_id=str(profile.get("id") or "")) or 0)
        suffix = f" et {deleted_profiles} profil(s) AD associe(s)" if deleted_profiles else ""
        return MessageResponse(message=f"Service supprime{suffix}.")

    def _save_import_record(store, service, *, actor="", authorize=None, **data):
        saved = store.save_custom_service_record(change_source="import", **data)
        return _execute_custom_service_automation_event(
            store, service=service, record=saved, actor=actor, authorize=authorize,
            event={"type": "import_completed", "source": "import", "updated_at": str(saved.get("updated_at") or "")},
        )

    def _internal_record_import(api, service, payload, session, *, apply=False):
        from monitoring.services.internal_record_import import plan_record_import
        code = service["code"]

        def authorize(module, permission):
            require_custom_service_permission(api=api, session=session, service_code=module, permission=permission)

        def version(schema, records, pairs, fill_only, updates):
            return _stable_version_token([
                _custom_service_version_token(schema), pairs, fill_only, updates,
                sorted(_custom_service_record_version_token(row) for row in records),
            ])

        authorize(code, "read")
        existing = api.logs.list_custom_service_records(service_code=code)
        transaction = api.logs.record_automation_transaction(
            service_code=code, inventory_ids=[row["id"] for row in existing],
        ) if apply else nullcontext(api.logs)
        try:
            with transaction as store:
                if store is None:
                    raise HTTPException(409, "Inventaire modifié. Relancez la prévisualisation.")
                if apply:
                    locked_api = copy(api)
                    locked_api.logs = store
                    service = _get_custom_service_or_404(locked_api, code)
                    existing = store.list_custom_service_records(service_code=code)
                else:
                    locked_api = api
                try:
                    require_custom_service_definition_permission(
                        api=locked_api, session=session, service_code=code, service=service,
                    )
                    allow_legacy = True
                except HTTPException as exc:
                    if exc.status_code != 403:
                        raise
                    allow_legacy = False
                profiles = getattr(store, "list_sync_source_profiles", None)
                sources = []
                if payload.column_mappings and callable(profiles) and any(
                    str(row.get("sync_source_kind") or "").strip().lower() == "active_directory" for row in existing
                ):
                    sources = list(profiles(source_kind="active_directory") or [])
                preview, updates = plan_record_import(
                    service, existing, payload,
                    lambda row: _active_directory_managed_record_field_keys(record=row, profiles=sources), version,
                    allow_legacy=allow_legacy,
                )
                if not apply:
                    return preview
                _assert_version_token(expected=preview["internal"].get("token", ""),
                                      received=payload.preview_token, resource_label="cet import")
                for row in existing:
                    if row["id"] in updates:
                        _save_import_record(
                            store, service, service_code=code, record_id=row["id"],
                            values={**row["values"], **updates[row["id"]]}, children=None,
                            sync_status=row.get("sync_status") or "active", changed_by=session.subject,
                            actor=session.subject, authorize=authorize,
                        )
                return {"processed": len(existing), "updated": len(updates), "skipped": len(existing)-len(updates)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/admin/custom-services/{service_code}/records/import/preview", response_model=CustomServiceRecordImportPreviewResponse)
    def preview_admin_custom_service_records_import(
        service_code: str,
        payload: InternalRecordImportRequest | CustomServiceRecordImportRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceRecordImportPreviewResponse:
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_import_permission(api=api, session=session, service_code=str(service.get("code") or service_code), service=service)
        if isinstance(payload, InternalRecordImportRequest):
            return _internal_record_import(api, service, payload, session)
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        selected_sheet_name = ""
        available_sheets: list[str] = []
        try:
            selected_sheet_name, available_sheets = resolve_tabular_sheet_selection(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=str(payload.sheet_name or ""),
            )
            parsed = parse_tabular_file_with_metadata(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=selected_sheet_name,
                header_mode=str(payload.header_mode or ""),
                header_row_number=int(payload.header_row_number or 1),
            )
            source_headers = parsed.headers
            source_rows = parsed.rows
            import_until_row = max(0, int(payload.import_until_row_number or 0))
            if import_until_row > 0:
                row_limit = max(0, import_until_row - int(parsed.detected_header_row_number or 1))
                source_rows = list(source_rows or [])[:row_limit]
            effective_fields, resolved_column_mappings, created_fields = _with_record_import_created_fields(
                service=service,
                headers=source_headers,
                rows=source_rows,
                column_mappings=list(payload.column_mappings or []),
            )
            rows, detected_rows, detected_columns, issues = infer_custom_service_records_from_rows(
                headers=source_headers,
                rows=source_rows,
                fields=effective_fields,
                column_mappings=resolved_column_mappings,
                child_enabled=bool(service.get("child_enabled", False)),
                credentials_enabled=bool(service.get("credentials_enabled", False)),
                include_source_values=True,
                allow_empty_preview=True,
            )
            duplicate_policy = str(payload.duplicate_policy or "skip").strip().lower()
            duplicate_field_key = str(payload.duplicate_field_key or "").strip()
            normalized_service_code = str(service.get("code") or service_code).strip().lower()
            lister = getattr(api.logs, "list_custom_service_records", None)
            existing_rows = list(lister(service_code=normalized_service_code) or []) if callable(lister) else []
            if duplicate_policy == "update" and duplicate_field_key and callable(lister):
                existing_by_duplicate_value: dict[str, str] = {}
                for existing in existing_rows:
                    normalized_value = _normalize_custom_service_duplicate_value(
                        duplicate_field_key,
                        dict(existing.get("values") or {}).get(duplicate_field_key),
                    )
                    record_id = str(existing.get("id") or "").strip()
                    if normalized_value and record_id and normalized_value not in existing_by_duplicate_value:
                        existing_by_duplicate_value[normalized_value] = record_id
                matched_existing = 0
                for row in rows:
                    if str(row.get("record_id") or "").strip():
                        continue
                    normalized_value = _normalize_custom_service_duplicate_value(
                        duplicate_field_key,
                        dict(row.get("values") or {}).get(duplicate_field_key),
                    )
                    record_id = existing_by_duplicate_value.get(normalized_value, "")
                    if record_id:
                        row["record_id"] = record_id
                        matched_existing += 1
                if matched_existing:
                    issues.append(
                        f"{matched_existing} fiche(s) existante(s) seront mises a jour selon « {duplicate_field_key} »."
                    )
            effective_mapping = resolve_effective_record_column_mapping(
                headers=source_headers,
                fields=effective_fields,
                column_mappings=resolved_column_mappings,
                credentials_enabled=bool(service.get("credentials_enabled", False)),
            )
            missing_required_fields = missing_required_import_fields(
                fields=effective_fields,
                rows=_required_import_probe_rows(rows, existing_rows, duplicate_policy, duplicate_field_key, bool(payload.upsert_existing)),
                existing_by_id={str(item.get("id") or ""): item for item in existing_rows},
            )
            if created_fields:
                issues.append(f"{len(created_fields)} nouveau(x) champ(s) seront crees a l'import.")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse du fichier impossible: {exc}") from exc
        return CustomServiceRecordImportPreviewResponse(
            rows=rows,
            fields=effective_fields,
            detected_rows=int(detected_rows),
            detected_columns=int(detected_columns),
            issues=[str(item or "") for item in list(issues or []) if str(item or "").strip()],
            missing_required_fields=missing_required_fields,
            source_headers=[str(item or "") for item in list(source_headers or [])],
            source_rows_preview=[
                [str(value or "") for value in list(row or [])]
                for row in list(parsed.source_rows or [])[:12]
            ],
            available_sheets=[str(item or "") for item in list(available_sheets or []) if str(item or "").strip()],
            selected_sheet_name=str(selected_sheet_name or ""),
            detected_header_row_number=int(parsed.detected_header_row_number or 1),
            effective_header_mode=str(parsed.effective_header_mode or "auto"),
            effective_mapping=effective_mapping,
        )

    @app.post("/admin/custom-services/{service_code}/records/import/apply", response_model=CustomServiceRecordImportApplyResponse)
    def apply_admin_custom_service_records_import(
        service_code: str,
        payload: InternalRecordImportRequest | CustomServiceRecordImportRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceRecordImportApplyResponse:
        service = _get_custom_service_or_404(api, service_code)
        normalized_service_code = str(service.get("code") or service_code).strip().lower()
        require_custom_service_import_permission(api=api, session=session, service_code=normalized_service_code, service=service)
        if isinstance(payload, InternalRecordImportRequest):
            return _internal_record_import(api, service, payload, session, apply=True)
        saver = getattr(api.logs, "save_custom_service_record", None)
        lister = getattr(api.logs, "list_custom_service_records", None)
        service_saver = getattr(api.logs, "save_custom_service", None)
        if not callable(saver) or not callable(lister) or not callable(service_saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des donnees service indisponible.")
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        selected_sheet_name = ""
        try:
            selected_sheet_name, _available_sheets = resolve_tabular_sheet_selection(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=str(payload.sheet_name or ""),
            )
            parsed = parse_tabular_file_with_metadata(
                filename=str(payload.filename or ""),
                content_bytes=raw_bytes,
                sheet_name=selected_sheet_name,
                header_mode=str(payload.header_mode or ""),
                header_row_number=int(payload.header_row_number or 1),
            )
            source_rows = parsed.rows
            import_until_row = max(0, int(payload.import_until_row_number or 0))
            if import_until_row > 0:
                row_limit = max(0, import_until_row - int(parsed.detected_header_row_number or 1))
                source_rows = list(source_rows or [])[:row_limit]
            effective_fields, resolved_column_mappings, created_fields = _with_record_import_created_fields(
                service=service,
                headers=parsed.headers,
                rows=source_rows,
                column_mappings=list(payload.column_mappings or []),
            )
            rows, detected_rows, _detected_columns, parser_issues = infer_custom_service_records_from_rows(
                headers=parsed.headers,
                rows=source_rows,
                fields=effective_fields,
                column_mappings=resolved_column_mappings,
                child_enabled=bool(service.get("child_enabled", False)),
                credentials_enabled=bool(service.get("credentials_enabled", False)),
            )
            if bool(service.get("credentials_enabled", False)) and any(
                _custom_service_import_contains_credentials(dict(row.get("values") or {})) for row in rows
            ):
                require_custom_service_permission(api=api, session=session, service_code=normalized_service_code, permission="credentials_manage")
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse du fichier impossible: {exc}") from exc

        normalized_service_code = str(service.get("code") or service_code).strip().lower()
        history_date_field_key = str(payload.history_date_field_key or "").strip()
        history_date_source_column = str(payload.history_date_source_column or "").strip()
        if bool(history_date_field_key) != bool(history_date_source_column):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="La date d'historique requiert un champ historise et une colonne du fichier.",
            )
        if history_date_field_key:
            history_field = next(
                (field for field in effective_fields if str(field.get("field_key") or "").strip() == history_date_field_key),
                None,
            )
            if not history_field or not bool(history_field.get("track_history")):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Le champ choisi pour la date doit etre configure avec l'historique.",
                )
            matched_history_column = next(
                (header for header in parsed.headers if str(header or "").strip().lower() == history_date_source_column.lower()),
                "",
            )
            if not matched_history_column:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="La colonne de date d'historique est introuvable dans le fichier.",
                )
            history_date_source_column = str(matched_history_column)
        existing_rows = list(lister(service_code=normalized_service_code) or [])
        existing_ids = {str(row.get("id") or "").strip() for row in existing_rows if str(row.get("id") or "").strip()}
        existing_by_id = {
            str(row.get("id") or "").strip(): dict(row or {})
            for row in existing_rows
            if str(row.get("id") or "").strip()
        }
        profile_lister = getattr(api.logs, "list_sync_source_profiles", None)
        active_directory_profiles = (
            list(profile_lister(source_kind="active_directory") or [])
            if callable(profile_lister)
            else []
        )
        upsert_existing = bool(payload.upsert_existing)
        relaxed_validation = bool(payload.relaxed_validation)
        credential_mode = normalize_credential_import_mode(payload.credential_mode)
        credentials_enabled = bool(service.get("credentials_enabled", False))
        if credentials_enabled:
            existing_rows = [
                _migrate_legacy_custom_service_record_password(api, row, service_code=normalized_service_code)
                for row in existing_rows
            ]
        duplicate_policy = str(payload.duplicate_policy or "skip").strip().lower()
        if duplicate_policy not in {"skip", "update", "create"}:
            duplicate_policy = "skip"
        duplicate_field_key = str(payload.duplicate_field_key or "").strip()

        existing_by_duplicate_value: dict[str, dict] = {}
        if duplicate_field_key:
            for existing in existing_rows:
                existing_values = dict(existing.get("values") or {}) if isinstance(existing, dict) else {}
                duplicate_value = _normalize_custom_service_duplicate_value(
                    duplicate_field_key,
                    existing_values.get(duplicate_field_key),
                )
                if duplicate_value and duplicate_value not in existing_by_duplicate_value:
                    existing_by_duplicate_value[duplicate_value] = dict(existing)

        required_probe_rows = _required_import_probe_rows(rows, existing_rows, duplicate_policy, duplicate_field_key, upsert_existing)
        missing_required_fields = missing_required_import_fields(
            fields=effective_fields, rows=required_probe_rows, existing_by_id=existing_by_id,
        )
        missing_keys = {str(field["field_key"]) for field in missing_required_fields}
        confirmed_keys = {str(key).strip() for key in payload.confirmed_optional_field_keys}
        if missing_required_fields and (not payload.make_missing_required_optional or not missing_keys.issubset(confirmed_keys)):
            names = ", ".join(str(field["label"]) for field in missing_required_fields)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Champs obligatoires sans valeur apres import : {names}. Completez le mappage ou choisissez de les passer en optionnel.",
            )
        optionalized_field_keys = missing_keys if payload.make_missing_required_optional else set()
        if optionalized_field_keys:
            if _is_system_custom_service_code(api, normalized_service_code):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Les champs obligatoires d'un module systeme ne peuvent pas etre rendus optionnels par import.")
            require_custom_service_permission(api=api, session=session, service_code=normalized_service_code, permission="configure")
            effective_fields = [
                {**field, "required": False} if str(field.get("field_key") or "") in optionalized_field_keys else field
                for field in effective_fields
            ]

        created = 0
        updated = 0
        skipped = 0
        issues = [str(item or "") for item in list(parser_issues or []) if str(item or "").strip()]
        fields = effective_fields
        child_enabled = bool(service.get("child_enabled", False))
        prepared_rows: list[dict] = []
        for row in rows:
            record_id = str(row.get("record_id") or "").strip()
            row_label = f"Ligne {int(row.get('_row_index') or 0)}" if int(row.get("_row_index") or 0) > 0 else f"Fiche {record_id or '(nouvelle)'}"
            values = dict(row.get("values") or {})
            children = list(row.get("children") or [])
            duplicate_value = _normalize_custom_service_duplicate_value(
                duplicate_field_key,
                values.get(duplicate_field_key),
            ) if duplicate_field_key else ""
            duplicate_row = existing_by_duplicate_value.get(duplicate_value) if duplicate_value else None
            if not record_id and isinstance(duplicate_row, dict):
                duplicate_id = str(duplicate_row.get("id") or "").strip()
                if duplicate_policy == "skip":
                    skipped += 1
                    issues.append(f"{row_label}: doublon detecte selon « {duplicate_field_key} », ligne ignoree.")
                    continue
                if duplicate_policy == "update" and duplicate_id:
                    record_id = duplicate_id
            if record_id and record_id in existing_ids and not upsert_existing:
                skipped += 1
                issues.append(f"{row_label}: fiche {record_id} deja existante, ignoree.")
                continue
            try:
                existing_row = existing_by_id.get(record_id) if record_id else None
                existing_values = dict(existing_row.get("values") or {}) if isinstance(existing_row, dict) else {}
                if isinstance(existing_row, dict):
                    values = {
                        key: value for key, value in values.items()
                        if key not in {str(field.get("field_key") or "") for field in fields if field.get("required")}
                        or str(value or "").strip()
                        or not str(existing_values.get(key) or "").strip()
                    }
                credential_password_should_store = False
                try:
                    validation_values = {**existing_values, **values} if isinstance(existing_row, dict) else values
                    imported_values = validate_record_values(fields=fields, values=validation_values, fill_defaults=not isinstance(existing_row, dict))
                    if isinstance(existing_row, dict):
                        imported_values = retain_provided_record_values(
                            values=values,
                            validated_values=imported_values,
                        )
                except ValueError as exc:
                    if not relaxed_validation:
                        raise
                    issues.append(f"{row_label}: {exc} Valeur importee quand meme.")
                    imported_values = {
                        str(field.get("field_key") or "").strip(): str(values.get(str(field.get("field_key") or "").strip()) or "").strip()
                        for field in list(fields or [])
                        if str(field.get("field_key") or "").strip() and str(field.get("field_key") or "").strip() in values
                    }
                if isinstance(existing_row, dict) and bool(payload.fill_missing_values_only):
                    imported_values = retain_values_for_missing_record_fields(
                        existing_values=existing_values,
                        imported_values=imported_values,
                    )
                validated_values = dict(existing_values) if isinstance(existing_row, dict) else {}
                if str((existing_row or {}).get("sync_source_kind") or "").strip():
                    managed_field_keys = _active_directory_managed_record_field_keys(
                        record=existing_row,
                        profiles=active_directory_profiles,
                    )
                    # Only fields actually written by the source stay authoritative.
                    # A tabular import retains control of local data such as an alias.
                    validated_values.update({
                        key: value
                        for key, value in imported_values.items()
                        if (
                            key not in managed_field_keys
                            or (
                                not str(existing_values.get(key) or "").strip()
                                and str(value or "").strip()
                            )
                        )
                    })
                else:
                    validated_values.update(imported_values)
                if credentials_enabled:
                    imported_credentials = _extract_custom_service_credential_values(values, enabled=True)
                    existing_credentials = _extract_custom_service_credential_values(existing_values, enabled=True)
                    resolved_credentials = resolve_credential_import_values(
                        mode=credential_mode,
                        operation="update" if isinstance(existing_row, dict) else "create",
                        login_present=(
                            CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY in values
                            or "login" in values
                        ),
                        login_value=imported_credentials.get(CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY, ""),
                        password_present=(
                            CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY in values
                            or "password" in values
                        ),
                        password_value=imported_credentials.get(CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY, ""),
                    )
                    effective_credentials: dict[str, str] = {}
                    if isinstance(existing_row, dict):
                        effective_credentials.update(existing_credentials)
                    if resolved_credentials.login is not None:
                        effective_credentials[CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY] = resolved_credentials.login
                    if resolved_credentials.password is not None:
                        effective_credentials[CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY] = resolved_credentials.password
                        credential_password_should_store = True
                    if effective_credentials:
                        validated_values.update(effective_credentials)
                elif _custom_service_import_contains_credentials(values):
                    issues.append(
                        f"{row_label}: identifiants importes ignores (gestion des identifiants desactivee)."
                    )
                validated_values, credential_password = _strip_custom_service_credential_password(validated_values)
                normalized_children = normalize_child_rows(children) if child_enabled else []
            except ValueError as exc:
                skipped += 1
                issues.append(f"{row_label}: {exc}")
                continue
            prepared_rows.append(
                {
                    "record_id": record_id,
                    "row_label": row_label,
                    "values": validated_values,
                    "credential_password": credential_password,
                    "credential_password_should_store": credential_password_should_store,
                    "children": normalized_children,
                    "history_changed_at_by_field": {
                        history_date_field_key: str((row.get("source_values") or {}).get(history_date_source_column) or "").strip(),
                    } if history_date_field_key and str((row.get("source_values") or {}).get(history_date_source_column) or "").strip() else {},
                }
            )
            if duplicate_value and not isinstance(duplicate_row, dict):
                existing_by_duplicate_value[duplicate_value] = {"id": record_id, "values": values}
        if skipped > 0 and not relaxed_validation:
            return CustomServiceRecordImportApplyResponse(
                processed=int(detected_rows),
                created=0,
                updated=0,
                skipped=int(skipped),
                issues=issues,
            )
        if created_fields or optionalized_field_keys:
            if _is_system_custom_service_code(api, normalized_service_code):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Ce module systeme n'autorise pas la creation de nouveaux champs par import. Mappez les colonnes vers les champs existants.",
                )
            require_custom_service_permission(api=api, session=session, service_code=normalized_service_code, permission="configure")
            try:
                service = service_saver(
                    code=normalized_service_code,
                    label=str(service.get("label") or normalized_service_code),
                    is_active=bool(service.get("is_active", True)),
                    credentials_enabled=bool(service.get("credentials_enabled", False)),
                    child_enabled=child_enabled,
                    child_label=str(service.get("child_label") or "Elements lies"),
                    sort_order=int(service.get("sort_order") or 100),
                    fields=fields,
                )
                if created_fields:
                    issues.append(f"{len(created_fields)} nouveau(x) champ(s) cree(s) dans le service.")
                if optionalized_field_keys:
                    issues.append(f"{len(optionalized_field_keys)} champ(s) obligatoire(s) passes en optionnel dans le service.")
            except Exception as exc:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Creation colonne service impossible: {exc}") from exc
        imported_email_records: list[dict] = []
        for prepared in prepared_rows:
            record_id = str(prepared.get("record_id") or "").strip()
            row_label = str(prepared.get("row_label") or f"Fiche {record_id or '(nouvelle)'}")
            try:
                saved = _save_import_record(
                    api.logs, service, service_code=normalized_service_code, record_id=record_id,
                    values=dict(prepared.get("values") or {}),
                    children=list(prepared.get("children") or []),
                    history_changed_at_by_field=dict(prepared.get("history_changed_at_by_field") or {}),
                )
                credential_password = str(prepared.get("credential_password") or "")
                if credentials_enabled and bool(prepared.get("credential_password_should_store", False)):
                    _store_custom_service_record_password(normalized_service_code, str(saved.get("id") or record_id), credential_password)
            except ValueError as exc:
                skipped += 1
                issues.append(f"{row_label}: {exc}")
                continue
            except Exception as exc:
                skipped += 1
                issues.append(f"{row_label}: sauvegarde impossible ({exc})")
                continue
            saved_id = str(saved.get("id") or "").strip()
            if record_id and record_id in existing_ids:
                updated += 1
            else:
                created += 1
            if saved_id:
                existing_ids.add(saved_id)
            if normalized_service_code == "emails" and saved_id:
                imported_email_records.append(saved)
        if imported_email_records:
            threading.Thread(
                target=_link_imported_email_records_to_agents,
                kwargs={"api": api, "email_records": imported_email_records},
                daemon=True,
                name="EmailAgentImportLinks",
            ).start()

        return CustomServiceRecordImportApplyResponse(
            processed=int(detected_rows),
            created=int(created),
            updated=int(updated),
            skipped=int(skipped),
            issues=issues,
        )

    @app.post("/admin/custom-services/{service_code}/records/import/active-directory", response_model=CustomServiceRecordImportApplyResponse)
    def apply_admin_custom_service_records_active_directory_import(
        service_code: str,
        payload: CustomServiceRecordActiveDirectoryImportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> CustomServiceRecordImportApplyResponse:
        service = _get_custom_service_or_404(api, service_code)
        saver = getattr(api.logs, "save_custom_service_record", None)
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(saver) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des donnees service indisponible.")

        target_kind = _normalize_active_directory_sync_target_kind(str(payload.target_kind or "organizational_units"))
        normalized_service_code = str(service.get("code") or service_code).strip().lower()
        service_fields = list(service.get("fields") or [])
        valid_field_keys = {
            str(field.get("field_key") or "").strip()
            for field in service_fields
            if str(field.get("field_key") or "").strip()
        }
        mappings: list[dict[str, str]] = []
        for mapping in list(payload.field_mappings or []):
            if not isinstance(mapping, dict):
                continue
            attribute = str(mapping.get("attribute") or "").strip()
            target = str(mapping.get("target") or "existing").strip().lower()
            field_key = str(mapping.get("field_key") or "").strip()
            if not attribute or target == "ignore" or not field_key or field_key not in valid_field_keys:
                continue
            mappings.append({"attribute": attribute, "field_key": field_key})
        if not mappings:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Aucun mapping AD exploitable pour importer les donnees.")

        entries = api.logs.list_sync_source_cache_entries(
            source_kind="active_directory",
            target_kind=target_kind,
            limit=max(1, min(5000, int(payload.limit or 5000))),
        )
        if not entries:
            try:
                _refresh_active_directory_cache_for_target(api, target_kind)
            except (ValueError, RuntimeError) as exc:
                return CustomServiceRecordImportApplyResponse(
                    processed=0,
                    created=0,
                    updated=0,
                    skipped=0,
                    issues=[f"Cache Active Directory vide et refresh impossible: {exc}"],
                )
            except Exception as exc:
                return CustomServiceRecordImportApplyResponse(
                    processed=0,
                    created=0,
                    updated=0,
                    skipped=0,
                    issues=[f"Cache Active Directory vide et refresh impossible: {exc}"],
                )
            entries = api.logs.list_sync_source_cache_entries(
                source_kind="active_directory",
                target_kind=target_kind,
                limit=max(1, min(5000, int(payload.limit or 5000))),
            )
            if not entries:
                return CustomServiceRecordImportApplyResponse(
                    processed=0,
                    created=0,
                    updated=0,
                    skipped=0,
                    issues=["Cache Active Directory vide apres refresh. Verifiez le type AD choisi et le filtre LDAP."],
                )

        try:
            existing_rows = list(lister(service_code=normalized_service_code, include_trashed=True) or [])
        except TypeError:
            # Compatibility with lightweight adapters predating include_trashed.
            existing_rows = list(lister(service_code=normalized_service_code) or [])
        existing_by_id = {
            str(row.get("id") or "").strip(): dict(row or {})
            for row in existing_rows
            if str(row.get("id") or "").strip()
        }
        existing_ids = set(existing_by_id.keys())
        email_canonical_records: dict[str, dict] = {}
        if normalized_service_code == "emails":
            for row in sorted(existing_rows, key=lambda item: str(item.get("id") or "")):
                if str(row.get("sync_status") or "active") == "trashed":
                    continue
                address = _normalize_custom_service_duplicate_value("address", dict(row.get("values") or {}).get("address"))
                if address and address not in email_canonical_records:
                    email_canonical_records[address] = dict(row)
        active_external_ids = {
            str(entry.get("external_id") or "").strip()
            for entry in entries
            if str(entry.get("external_id") or "").strip()
        }
        created = 0
        updated = 0
        skipped = 0
        issues: list[str] = []
        upsert_existing = bool(payload.upsert_existing)
        relaxed_validation = bool(payload.relaxed_validation)

        for index, entry in enumerate(entries, start=1):
            external_id = str(entry.get("external_id") or "").strip()
            raw_payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
            if not external_id:
                skipped += 1
                issues.append(f"Ligne AD {index}: identifiant externe absent, ignoree.")
                continue
            record_id = "ad_" + hashlib.sha1(f"{target_kind}:{external_id}".encode("utf-8")).hexdigest()
            values: dict[str, str] = {}
            for mapping in mappings:
                value = _ldap_entry_attribute_value(raw_payload, mapping["attribute"])
                values[mapping["field_key"]] = _active_directory_import_value_to_text(value)
            if normalized_service_code == "emails":
                address = _normalize_custom_service_duplicate_value("address", values.get("address"))
                canonical = email_canonical_records.get(address) if address else None
                if canonical and str(canonical.get("id") or "") != record_id:
                    canonical_external_id = str(canonical.get("sync_external_id") or "").strip()
                    if not canonical_external_id:
                        record_id = str(canonical.get("id") or "").strip()
                    else:
                        canonical_id = str(canonical.get("id") or "").strip()
                        if bool(service.get("credentials_enabled", False)) and canonical_id:
                            canonical_password = _custom_service_record_password(normalized_service_code, canonical_id)
                            duplicate_password = _custom_service_record_password(normalized_service_code, record_id)
                            if duplicate_password and not canonical_password:
                                _store_custom_service_record_password(normalized_service_code, canonical_id, duplicate_password)
                        active_external_ids.discard(external_id)
                        skipped += 1
                        issues.append(f"Ligne AD {index}: adresse dupliquee ({values.get('address') or ''}); fiche AD de reference conservee.")
                        continue
                elif address:
                    email_canonical_records[address] = {"id": record_id, "sync_external_id": external_id}
            if record_id in existing_ids and not upsert_existing:
                skipped += 1
                issues.append(f"Ligne AD {index}: fiche deja existante, ignoree.")
                continue
            existing_row = existing_by_id.get(record_id)
            existing_values = dict(existing_row.get("values") or {}) if isinstance(existing_row, dict) else {}
            try:
                imported_values = validate_record_values(
                    fields=service_fields,
                    values=values,
                    fill_defaults=not isinstance(existing_row, dict),
                )
            except ValueError as exc:
                if not relaxed_validation:
                    skipped += 1
                    issues.append(f"Ligne AD {index}: {exc}")
                    continue
                issues.append(f"Ligne AD {index}: {exc} Valeur importee quand meme.")
                imported_values = {
                    key: str(value or "").strip()
                    for key, value in values.items()
                    if key in valid_field_keys
                }
            merged_values = dict(existing_values)
            merged_values.update(imported_values)
            try:
                saved = saver(
                    service_code=normalized_service_code,
                    record_id=record_id,
                    values=merged_values,
                    children=[],
                    change_source="active_directory",
                    sync_source_kind="active_directory",
                    sync_target_kind=target_kind,
                    sync_external_id=external_id,
                    sync_status="active",
                )
                _execute_custom_service_automation_event(
                    api.logs, service=service, record=saved,
                    event={"type": "synchronization_completed", "source": "synchronization", "updated_at": str(saved.get("updated_at") or "")},
                )
            except ValueError as exc:
                skipped += 1
                issues.append(f"Ligne AD {index}: {exc}")
                continue
            except Exception as exc:
                skipped += 1
                issues.append(f"Ligne AD {index}: sauvegarde impossible ({exc})")
                continue
            if record_id in existing_ids:
                updated += 1
            else:
                created += 1
                existing_ids.add(record_id)
        trasher = getattr(api.logs, "trash_stale_synced_custom_service_records", None)
        if callable(trasher):
            trashed = int(
                trasher(
                    service_code=normalized_service_code,
                    source_kind="active_directory",
                    target_kind=target_kind,
                    active_external_ids=active_external_ids,
                    reason="Absent de la synchronisation Active Directory active",
                )
                or 0
            )
            if trashed:
                issues.append(f"{trashed} fiche(s) AD absente(s) ou inactive(s) deplacee(s) en corbeille.")

        return CustomServiceRecordImportApplyResponse(
            processed=len(entries),
            created=int(created),
            updated=int(updated),
            skipped=int(skipped),
            issues=issues,
        )

    @app.get("/admin/custom-services/{service_code}/records/export")
    @app.get("/admin/custom-services/{service_code}/export/records")
    def export_admin_custom_service_records(
        service_code: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> StreamingResponse:
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des donnees service indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_permission(api=api, session=session, service_code=str(service.get("code") or service_code), permission="export")
        normalized_service_code = str(service.get("code") or service_code).strip().lower()
        try:
            rows = list(lister(service_code=normalized_service_code) or [])
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Export des fiches impossible: {exc}") from exc
        csv_bytes = export_custom_service_records_to_csv(service=service, rows=rows)
        filename = f"service_records_{normalized_service_code}.csv"
        return _csv_stream_response(csv_bytes=csv_bytes, filename=filename)

    @app.get("/admin/custom-services/{service_code}/views/{view_id}")
    def get_custom_service_view(service_code: str, view_id: str, response: Response,
            result_filter: str = "", search: str = "", author: str = "", date_from: str = "", date_to: str = "",
            limit: int = 50, offset: int = 0,
            api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.module_views import load_view
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_permission(api=api, session=session, service_code=service["code"], permission="read")
        response.headers["Cache-Control"] = "no-store"
        try:
            return load_view(api.logs, service, view_id, result_filter=result_filter, search=search[:200], author=author[:191],
                             date_from=date_from, date_to=date_to, limit=limit, offset=offset)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/admin/custom-services/{service_code}/cartography")
    def get_custom_service_cartography(service_code: str, response: Response, filters: str = "{}",
                                       api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.cartography import load_cartography
        response.headers["Cache-Control"] = "no-store"
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_permission(api=api, session=session, service_code=service["code"], permission="read")
        if service.get("tile_config", {}).get("cartography", {}).get("enabled") is not True:
            raise HTTPException(409, "La cartographie est désactivée pour ce module.")
        try:
            return load_cartography(api.logs, service, filters)
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, "Filtres cartographiques invalides.") from exc
        except OverflowError as exc:
            raise HTTPException(413, str(exc)) from exc

    @app.get("/admin/custom-services/{service_code}/records/query", response_model=CustomServiceRecordQueryResponse)
    def query_admin_custom_service_records(
        service_code: str,
        response: Response,
        search: str = Query(default=""),
        filters: str = Query(default=""),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        sort: str = Query(default="label"),
        direction: str = Query(default="asc"),
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceRecordQueryResponse:
        # A record version token protects concurrent edits. Serving an old
        # indexed page from the browser cache would create a false conflict
        # even when the person has just opened the current inventory.
        response.headers["Cache-Control"] = "no-store"
        querier = getattr(api.logs, "query_custom_service_record_index", None)
        if not callable(querier):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Recherche des fiches indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_permission(api=api, session=session, service_code=str(service.get("code") or service_code), permission="read")
        normalized_service_code = str(service.get("code") or service_code).strip().lower()
        include_credentials = can_view_custom_service_credentials(api=api, session=session, service_code=normalized_service_code)
        normalized_sort = str(sort or "label").strip().lower()
        if normalized_sort not in {"label", "updated_at", "created_at"}:
            match = re.fullmatch(r"field:([a-z][a-z0-9_]{0,190})", normalized_sort)
            sortable = {
                str(field.get("field_key") or "").strip().lower()
                for field in list(service.get("fields") or [])
                if isinstance(field, dict) and field.get("show_in_list", True)
                and str(field.get("field_kind") or "text").strip().lower() in {"text", "decimal"}
                and str(field.get("field_key") or "").strip().lower() not in {"device_login", "device_password", "password"}
            }
            if not match or match.group(1) not in sortable:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Tri invalide.")
        normalized_direction = str(direction or "asc").strip().lower()
        if normalized_direction not in {"asc", "desc"}:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Direction de tri invalide.")
        try:
            requested_filters = json.loads(filters) if str(filters or "").strip() else {}
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Filtres rapides invalides.") from exc
        if not isinstance(requested_filters, dict):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Filtres rapides invalides.")
        try:
            query_filters = normalize_record_query_filters(service, requested_filters)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            backfill_record_index(manager=api.logs, batch_size=500)
            page = querier(
                service_code=normalized_service_code,
                search=str(search or ""),
                field_filters=query_filters,
                limit=int(limit),
                offset=int(offset),
                sort=normalized_sort,
                direction=normalized_direction,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Recherche des fiches impossible: {exc}") from exc
        page_items = list((page or {}).get("items") or [])
        if normalized_service_code == "emails":
            page_items = _enrich_email_records_with_agent_services(api, page_items)
        items = [
            CustomServiceRecordResponse(
                **_custom_service_record_response(
                    api,
                    row,
                    service_code=normalized_service_code,
                    credentials_enabled=bool(service.get("credentials_enabled", False)),
                    include_credentials=include_credentials,
                )
            )
            for row in page_items
        ]
        return CustomServiceRecordQueryResponse(
            items=items,
            total=int((page or {}).get("total") or 0),
            limit=int((page or {}).get("limit") or limit),
            offset=int((page or {}).get("offset") or offset),
        )

    @app.get("/admin/custom-services/{service_code}/records", response_model=list[CustomServiceRecordResponse])
    def list_admin_custom_service_records(
        service_code: str,
        response: Response,
        record_id: str = "",
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[CustomServiceRecordResponse]:
        response.headers["Cache-Control"] = "no-store"
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des donnees service indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_permission(api=api, session=session, service_code=str(service.get("code") or service_code), permission="read")
        include_credentials = can_view_custom_service_credentials(api=api, session=session, service_code=str(service.get("code") or service_code))
        try:
            rows = lister(service_code=str(service.get("code") or service_code), **({"record_id": record_id} if record_id else {}))
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture des donnees impossible: {exc}") from exc
        if str(service.get("code") or service_code).strip().lower() == "emails":
            rows = _enrich_email_records_with_agent_services(api, list(rows or []))
        return [
            CustomServiceRecordResponse(
                **_custom_service_record_response(
                    api,
                    row,
                    service_code=str(service.get("code") or service_code),
                    credentials_enabled=bool(service.get("credentials_enabled", False)),
                    include_credentials=include_credentials,
                )
            )
            for row in (rows or [])
        ]

    @app.get("/admin/custom-services/{service_code}/records/duplicates")
    def analyze_admin_custom_service_record_duplicates(
        service_code: str,
        field_key: str = Query(min_length=1),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> dict:
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Analyse des doublons indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        normalized_field = str(field_key or "").strip()
        known_fields = {str(item.get("field_key") or "").strip() for item in list(service.get("fields") or [])}
        if normalized_field not in known_fields:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Champ de comparaison inconnu.")
        duplicate_groups = _group_custom_service_record_duplicates(
            list(lister(service_code=str(service.get("code") or service_code)) or []),
            field_key=normalized_field,
        )
        duplicates = []
        for _normalized_value, rows in duplicate_groups:
            items = []
            for row in rows:
                values = dict(row.get("values") or {})
                items.append({
                    "id": str(row.get("id") or ""),
                    "value": str(values.get(normalized_field) or ""),
                    "values": values,
                    "sync_source_kind": str(row.get("sync_source_kind") or ""),
                })
            duplicates.append({"value": items[0]["value"], "records": items})
        return {"field_key": normalized_field, "groups": duplicates, "group_count": len(duplicates), "record_count": sum(len(item["records"]) for item in duplicates)}

    @app.post("/admin/custom-services/{service_code}/records/duplicates/merge")
    def merge_admin_custom_service_record_duplicates(
        service_code: str,
        payload: CustomServiceRecordDuplicateMergeRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_role_manager_role),
    ) -> dict:
        merger = getattr(api.logs, "merge_custom_service_records", None)
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(merger) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Fusion des doublons indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        normalized_code = str(service.get("code") or service_code).strip().lower()
        normalized_field = str(payload.field_key or "").strip()
        known_fields = {str(item.get("field_key") or "").strip() for item in list(service.get("fields") or [])}
        if normalized_field not in known_fields:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Champ de comparaison inconnu.")
        keeper_id = str(payload.keeper_record_id or "").strip()
        duplicate_ids = list(dict.fromkeys(
            str(item or "").strip()
            for item in payload.duplicate_record_ids
            if str(item or "").strip() and str(item or "").strip() != keeper_id
        ))
        if not keeper_id or not duplicate_ids:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Selection de fusion invalide.")
        records_by_id = {str(row.get("id") or ""): row for row in list(lister(service_code=normalized_code) or [])}
        selected_ids = [keeper_id, *duplicate_ids]
        if any(record_id not in records_by_id for record_id in selected_ids):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Une fiche selectionnee est introuvable.")
        normalized_values = {
            _normalize_custom_service_duplicate_value(normalized_field, dict(records_by_id[record_id].get("values") or {}).get(normalized_field))
            for record_id in selected_ids
        }
        if len(normalized_values) != 1 or not next(iter(normalized_values), ""):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Les fiches selectionnees ne forment plus un groupe de doublons identique.")
        keeper_password = _custom_service_record_password(normalized_code, keeper_id) if bool(service.get("credentials_enabled", False)) else ""
        duplicate_password = ""
        if bool(service.get("credentials_enabled", False)) and not keeper_password:
            for record_id in duplicate_ids:
                duplicate_password = _custom_service_record_password(normalized_code, record_id)
                if duplicate_password:
                    break
        try:
            # Persist the secret on the surviving record before its source row is
            # removed; a vault failure can then never orphan the only password.
            if duplicate_password:
                _store_custom_service_record_password(normalized_code, keeper_id, duplicate_password)
            outcome = merger(
                service_code=normalized_code,
                keeper_record_id=keeper_id,
                duplicate_record_ids=duplicate_ids,
                changed_by=str(session.subject or ""),
                service=service,
            )
            if bool(service.get("credentials_enabled", False)):
                for record_id in duplicate_ids:
                    _store_custom_service_record_password(normalized_code, record_id, "")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Fusion des doublons impossible: {exc}") from exc
        return {
            **dict(outcome or {}),
            "message": f"{len(duplicate_ids)} fiche(s) fusionnee(s) dans la fiche conservee.",
        }

    @app.post("/admin/custom-services/{service_code}/records/duplicates/batch")
    def batch_merge_admin_custom_service_record_duplicates(
        service_code: str,
        payload: CustomServiceRecordDuplicateBatchRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_role_manager_role),
    ) -> dict:
        merger = getattr(api.logs, "merge_custom_service_records", None)
        lister = getattr(api.logs, "list_custom_service_records", None)
        deleter = getattr(api.logs, "delete_custom_service_record", None)
        if not callable(merger) or not callable(lister) or not callable(deleter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Traitement par lot des doublons indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        normalized_code = str(service.get("code") or service_code).strip().lower()
        field_key = str(payload.field_key or "").strip()
        known_fields = {str(item.get("field_key") or "").strip() for item in list(service.get("fields") or [])}
        if field_key not in known_fields:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Champ de comparaison inconnu.")
        duplicate_groups = _group_custom_service_record_duplicates(
            list(lister(service_code=normalized_code) or []),
            field_key=field_key,
        )

        processed = merged = ad_cleaned = skipped = 0
        issues: list[str] = []
        credentials_enabled = bool(service.get("credentials_enabled", False))
        for _normalized_value, records in duplicate_groups:
            synced = [row for row in records if str(row.get("sync_source_kind") or "").strip()]
            local = [row for row in records if not str(row.get("sync_source_kind") or "").strip()]
            if len(synced) == 1 and local:
                keeper = synced[0]
                duplicates = local
            elif not synced:
                keeper = records[0]
                duplicates = [row for row in records if str(row.get("id") or "") != str(keeper.get("id") or "")]
            elif len(synced) == len(records):
                keeper = synced[0]
                duplicate_records = [row for row in synced if str(row.get("id") or "") != str(keeper.get("id") or "")]
                keeper_id = str(keeper.get("id") or "")
                try:
                    if credentials_enabled and not _custom_service_record_password(normalized_code, keeper_id):
                        password = ""
                        for row in duplicate_records:
                            password = _custom_service_record_password(normalized_code, str(row.get("id") or ""))
                            if password:
                                break
                        if password:
                            _store_custom_service_record_password(normalized_code, keeper_id, password)
                    for row in duplicate_records:
                        duplicate_id = str(row.get("id") or "")
                        if int(deleter(service_code=normalized_code, record_id=duplicate_id) or 0) != 1:
                            raise RuntimeError(f"La fiche AD {duplicate_id} n'a pas ete deplacee en corbeille.")
                        if credentials_enabled:
                            _store_custom_service_record_password(normalized_code, duplicate_id, "")
                    processed += 1
                    ad_cleaned += len(duplicate_records)
                except Exception as exc:
                    skipped += 1
                    issues.append(f"{dict(keeper.get('values') or {}).get(field_key) or keeper_id}: {exc}")
                continue
            else:
                skipped += 1
                issues.append(f"{dict(records[0].get('values') or {}).get(field_key) or 'Groupe'}: plusieurs fiches AD, traitement manuel requis.")
                continue
            keeper_id = str(keeper.get("id") or "")
            duplicate_ids = [str(row.get("id") or "") for row in duplicates if str(row.get("id") or "")]
            try:
                if credentials_enabled and not _custom_service_record_password(normalized_code, keeper_id):
                    password = ""
                    for record_id in duplicate_ids:
                        password = _custom_service_record_password(normalized_code, record_id)
                        if password:
                            break
                    if password:
                        _store_custom_service_record_password(normalized_code, keeper_id, password)
                merger(
                    service_code=normalized_code,
                    keeper_record_id=keeper_id,
                    duplicate_record_ids=duplicate_ids,
                    changed_by=str(session.subject or ""),
                    service=service,
                )
                if credentials_enabled:
                    for duplicate_id in duplicate_ids:
                        _store_custom_service_record_password(normalized_code, duplicate_id, "")
                processed += 1
                merged += len(duplicate_ids)
            except Exception as exc:
                skipped += 1
                issues.append(f"{dict(keeper.get('values') or {}).get(field_key) or keeper_id}: {exc}")
        remaining_count = len(_group_custom_service_record_duplicates(
            list(lister(service_code=normalized_code) or []),
            field_key=field_key,
        ))
        return {
            "attempted_groups": len(duplicate_groups),
            "processed_groups": processed,
            "merged_records": merged,
            "ad_cleaned_records": ad_cleaned,
            "skipped_groups": skipped,
            "remaining_groups": remaining_count,
            "issues": issues,
            "message": (
                f"{processed} groupe(s) traite(s), {merged + ad_cleaned} fiche(s) retiree(s). "
                f"Doublons restants : {remaining_count}."
            ),
        }

    @app.get(
        "/admin/custom-services/{service_code}/records/{record_id}/relations/{relation_id}/links",
        response_model=list[CustomServiceRelationLinkResponse],
    )
    def list_admin_custom_service_record_relation_links(
        service_code: str,
        record_id: str,
        relation_id: int,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[CustomServiceRelationLinkResponse]:
        _get_relation_entity_or_404(api, service_code)
        require_relation_read_access(api=api, session=session, service_code=service_code, relation_id=relation_id)
        lister = getattr(api.logs, "list_custom_service_record_relation_links", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des relations de fiches indisponible.")
        try:
            rows = list(lister(service_code=_normalize_relation_entity_code(api, service_code), record_id=record_id, relation_id=relation_id) or [])
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture relations fiche impossible: {exc}") from exc
        return [CustomServiceRelationLinkResponse(**row) for row in rows]

    @app.get("/admin/custom-services/{service_code}/records/{record_id}/relations/{relation_id}/history")
    def list_admin_custom_service_record_relation_history(
        service_code: str,
        record_id: str,
        relation_id: int,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> list[dict]:
        relation_entity = _get_relation_entity_or_404(api, service_code)
        relation = require_relation_read_access(api=api, session=session, service_code=service_code, relation_id=relation_id)
        if not bool(relation.get("track_history", False)):
            return []
        source_code = str(relation.get("source_service_code") or relation_entity.get("code") or service_code).strip().lower()
        source_record_id = str(record_id or "").strip()
        if _normalize_relation_entity_code(api, service_code) != source_code:
            return []
        return list(api.logs.list_custom_service_record_history(
            service_code=source_code,
            record_id=source_record_id,
            field_key=f"__relation_{int(relation_id or 0)}",
            limit=500,
        ) or [])

    @app.post(
        "/admin/custom-services/{service_code}/records/relations/{relation_id}/links/batch",
        response_model=dict[str, list[CustomServiceRelationLinkResponse]],
    )
    def list_admin_custom_service_record_relation_links_batch(
        service_code: str,
        relation_id: int,
        payload: CustomServiceRelationLinksBatchRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> dict[str, list[CustomServiceRelationLinkResponse]]:
        _get_relation_entity_or_404(api, service_code)
        require_relation_read_access(api=api, session=session, service_code=service_code, relation_id=relation_id)
        lister = getattr(api.logs, "list_custom_service_relation_links_for_record_ids", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des relations de fiches indisponible.")
        record_ids = list(dict.fromkeys(str(item or "").strip() for item in list(payload.record_ids or []) if str(item or "").strip()))
        if not record_ids:
            return {}
        try:
            rows_by_record = lister(
                service_code=_normalize_relation_entity_code(api, service_code),
                record_ids=record_ids,
                relation_id=int(relation_id or 0),
            ) or {}
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lecture relations fiche impossible: {exc}") from exc
        return {
            str(record_id): [CustomServiceRelationLinkResponse(**row) for row in list(links or [])]
            for record_id, links in dict(rows_by_record).items()
        }

    @app.post(
        "/admin/custom-services/{service_code}/records/{record_id}/relations/{relation_id}/links",
        response_model=CustomServiceRelationLinkResponse,
    )
    def create_admin_custom_service_record_relation_link(
        service_code: str,
        record_id: str,
        relation_id: int,
        payload: CustomServiceRelationLinkCreateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceRelationLinkResponse:
        relation_entity = _get_relation_entity_or_404(api, service_code)
        require_relation_link_update(api, session, service_code, relation_id)
        saver = getattr(api.logs, "save_custom_service_record_relation_link", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des relations de fiches indisponible.")
        try:
            row = saver(
                service_code=_normalize_relation_entity_code(api, service_code),
                record_id=record_id,
                relation_id=relation_id,
                linked_record_id=payload.linked_record_id,
                changed_by=str(session.subject or ""),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Creation lien fiche impossible: {exc}") from exc
        if str(relation_entity.get("code") or "").strip().lower() not in {"utilisateurs", "services"}:
            record_lister = getattr(api.logs, "list_custom_service_records", None)
            if callable(record_lister):
                record = next((item for item in record_lister(service_code=str(relation_entity.get("code") or service_code)) if str(item.get("id") or "") == str(record_id or "")), None)
                if record:
                    _execute_custom_service_automation_event(api.logs, service=relation_entity, record=record, event={"type": "relation_created", "relation_id": relation_id, "source": "manual"})
        return CustomServiceRelationLinkResponse(**row)

    @app.delete(
        "/admin/custom-services/{service_code}/records/{record_id}/relations/{relation_id}/links/{linked_record_id}",
        response_model=MessageResponse,
    )
    def delete_admin_custom_service_record_relation_link(
        service_code: str,
        record_id: str,
        relation_id: int,
        linked_record_id: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        relation_entity = _get_relation_entity_or_404(api, service_code)
        require_relation_link_update(api, session, service_code, relation_id)
        deleter = getattr(api.logs, "delete_custom_service_record_relation_link", None)
        if not callable(deleter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des relations de fiches indisponible.")
        try:
            deleted = int(
                deleter(
                    service_code=_normalize_relation_entity_code(api, service_code),
                    record_id=record_id,
                    relation_id=relation_id,
                    linked_record_id=linked_record_id,
                    changed_by=str(session.subject or ""),
                ) or 0
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Suppression lien fiche impossible: {exc}") from exc
        if deleted <= 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lien introuvable.")
        if str(relation_entity.get("code") or "").strip().lower() not in {"utilisateurs", "services"}:
            record_lister = getattr(api.logs, "list_custom_service_records", None)
            if callable(record_lister):
                record = next((item for item in record_lister(service_code=str(relation_entity.get("code") or service_code)) if str(item.get("id") or "") == str(record_id or "")), None)
                if record:
                    _execute_custom_service_automation_event(api.logs, service=relation_entity, record=record, event={"type": "relation_deleted", "relation_id": relation_id, "source": "manual"})
        return MessageResponse(message="Lien supprime.")

    @app.post("/admin/custom-services/{service_code}/records", response_model=CustomServiceRecordResponse)
    def create_admin_custom_service_record(
        service_code: str,
        payload: CustomServiceRecordUpsertRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceRecordResponse:
        saver = getattr(api.logs, "save_custom_service_record", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des donnees service indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_permission(api=api, session=session, service_code=str(service.get("code") or service_code), permission="create")
        service_fields = list(service.get("fields") or [])
        credentials_enabled = bool(service.get("credentials_enabled", False))
        normalized_service_code = str(service.get("code") or service_code).strip().lower()
        include_credentials = can_view_custom_service_credentials(api=api, session=session, service_code=normalized_service_code)
        if normalized_service_code == TECHNICAL_ACCOUNTS_SERVICE_CODE:
            service_fields = _local_account_fields(service_fields, payload.values)
        relation_links = {
            str(relation_id or "").strip(): [str(record_id or "").strip() for record_id in list(record_ids or []) if str(record_id or "").strip()]
            for relation_id, record_ids in dict(payload.relation_links or {}).items()
            if str(relation_id or "").strip()
        }
        relation_lister = getattr(api.logs, "list_custom_service_relations", None)
        relations_by_id = {}
        if callable(relation_lister):
            relations_by_id = {str(r["id"]): r for r in relation_lister(service_code=normalized_service_code) or []}
            required_relations = [
                relation
                for relation in relations_by_id.values()
                if str(relation.get("source_service_code") or "").strip().lower() == normalized_service_code
                and bool(relation.get("is_active", True))
                and bool(relation.get("required", False))
            ]
            for relation in required_relations:
                if not relation_links.get(str(relation.get("id") or "")):
                    label = str(relation.get("display_label") or relation.get("target_service_code") or "element lie").strip()
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail=f"La relation obligatoire « {label} » doit etre renseignee avant la creation.",
                    )
        for relation_id, linked_ids in relation_links.items():
            if linked_ids:
                relation = relations_by_id.get(relation_id)
                if relation is None:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Relation introuvable.")
                require_linked_module_read(api, session, normalized_service_code, relation)
        try:
            normalized_values = validate_record_values(fields=service_fields, values=dict(payload.values or {}), fill_defaults=True)
            normalized_values.update(
                _extract_custom_service_credential_values(
                    dict(payload.values or {}),
                    enabled=credentials_enabled,
                )
            )
            normalized_values, credential_password = _strip_custom_service_credential_password(normalized_values)
            normalized_children = normalize_child_rows([row.model_dump() for row in list(payload.children or [])])
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        submitted_credential_keys = {CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY, CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY, "login", "password"}
        if credentials_enabled and submitted_credential_keys.intersection(dict(payload.values or {})):
            require_custom_service_permission(api=api, session=session, service_code=normalized_service_code, permission="credentials_manage")
        _validate_custom_service_conditional_rules(service, normalized_values)
        if not bool(service.get("child_enabled")) and normalized_children:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce service n'autorise pas les elements lies.")
        if str(service.get("code") or service_code).strip().lower() == "emails" and str(normalized_values.get("status") or "").strip().lower() == "a supprimer":
            if not _normalize_notification_due_at(str(payload.reminder_due_at or "")):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Date de rappel requise pour passer un Email a supprimer.",
                )
        try:
            row = create_record_with_relations(api.logs, service=service, values=normalized_values,
                children=normalized_children, relation_links=relation_links, relations_by_id=relations_by_id,
                actor=session.subject, execute=lambda store, record: _execute_custom_service_automation_event(
                    store, service=service, record=record, actor=session.subject,
                    authorize=lambda code, permission: require_custom_service_permission(api=api, session=session, service_code=code, permission=permission),
                    event={"type": "record_created", "source": "manual", "created_at": str(record.get("created_at") or "")}))
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Creation de la fiche impossible: {exc}") from exc
        if credentials_enabled and credential_password:
            _store_custom_service_record_password(normalized_service_code, str(row.get("id") or ""), credential_password)
        _sync_email_status_notification_task(
            api,
            service_code=normalized_service_code,
            record_id=str(row.get("id") or ""),
            values=dict(row.get("values") or normalized_values),
            reminder_due_at=str(payload.reminder_due_at or ""),
        )
        _sync_custom_service_date_notification_tasks(api, service=service, record=row)
        return CustomServiceRecordResponse(
            **_custom_service_record_response(
                api,
                row,
                service_code=normalized_service_code,
                credentials_enabled=credentials_enabled,
                include_credentials=include_credentials,
            )
        )

    @app.get("/admin/custom-services/{service_code}/records/{record_id}", response_model=CustomServiceRecordResponse)
    def get_admin_custom_service_record(service_code: str, record_id: str, response: Response,
            api: ApiServices = Depends(get_services), session=Depends(require_session)):
        service = _get_custom_service_or_404(api, service_code)
        code = str(service["code"])
        require_custom_service_permission(api=api, session=session, service_code=code, permission="read")
        response.headers["Cache-Control"] = "no-store"
        rows = api.logs.list_custom_service_records(service_code=code, record_id=record_id)
        if not rows:
            raise HTTPException(404, "Fiche introuvable.")
        return CustomServiceRecordResponse(**_custom_service_record_response(api, rows[0],service_code=code,
            credentials_enabled=bool(service.get("credentials_enabled")),include_credentials=False))

    @app.post("/admin/custom-services/{service_code}/views/{view_id}/audits")
    def save_module_audits(service_code: str, view_id: str, payload: ModuleAuditBatch,
                           api: ApiServices = Depends(get_services), session=Depends(require_session)):
        from monitoring.services.module_views import AuditInventoryConflict, save_audit_batch
        service = _get_custom_service_or_404(api, service_code)
        for permission in ("read", "update"):
            require_custom_service_permission(api=api, session=session, service_code=service["code"], permission=permission)

        batch_api = copy(api)
        locked_service = None

        def save_item(store, field_key, item):
            nonlocal locked_service
            if locked_service is None:
                # The inventory transaction holds the module lock for the entire batch.
                batch_api.logs = store
                locked_service = _get_custom_service_or_404(batch_api, service_code)
            values = {field_key: item.value}
            if payload.comment_field_key:
                values[payload.comment_field_key] = item.comment.strip()
            request = CustomServiceRecordUpsertRequest(
                values=values, version_token=item.version_token, audit_view_id=view_id,
                audit_comment=item.comment.strip(), audit_request_id=item.request_id, audit_performed_by=payload.performed_by,
                history_changed_at=payload.history_changed_at, confirm_history_changes=True,
            )
            row = _update_service_record(
                service_code, item.record_id, request, batch_api, session, locked_service=locked_service,
            )
            return {"id": item.record_id, "version_token": _custom_service_record_version_token(row),
                    "value": row["values"].get(field_key, ""),
                    "comment": row["values"].get(payload.comment_field_key, "") if payload.comment_field_key else ""}

        try:
            return {"items": save_audit_batch(
                api.logs, service, view_id, payload.items, save_item, comment_key=payload.comment_field_key,
            )}
        except AuditInventoryConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/admin/custom-services/{service_code}/records/{record_id}", response_model=CustomServiceRecordResponse)
    def update_admin_custom_service_record(
        service_code: str,
        record_id: str,
        payload: CustomServiceRecordUpsertRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> CustomServiceRecordResponse:
        return _update_service_record(service_code, record_id, payload, api, session)

    def apply_collector_patch(binding, original, changes):
        api = app.state.services
        require_role_manager_role(session=binding, api=api)
        if binding.source == "device":
            if binding.owner.lower() != "sa" and not any(
                api.logs.subject_has_module_permission(subject=binding.owner, module_code=code, permission="update")
                for code in ("network_equipment","monitoring")
            ):
                raise PermissionError
            allowed = {f["field_key"] for f in api.logs.list_type_fields(binding.module)
                       if f.get("field_kind") in {"text","textarea"}}
            if set(changes) - allowed:
                raise PermissionError
            if not api.model.patch_device_custom_data(binding.module, binding.record_id, original, changes):
                raise HTTPException(409, "Équipement modifié.")
            return
        if binding.source != "custom" or _is_system_custom_service_code(api, binding.module):
            raise PermissionError
        payload = CustomServiceRecordUpsertRequest(
            values=changes, confirm_history_changes=True,
            version_token=_custom_service_record_version_token(original))
        return _update_service_record(binding.module, binding.record_id, payload, api, binding, collector=True)

    app.state.collector_write = apply_collector_patch

    def _update_service_record(service_code, record_id, payload, api, session, *, locked_service=None, collector=False):
        saver = getattr(api.logs, "save_custom_service_record", None)
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(saver) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des donnees service indisponible.")
        service = locked_service if locked_service is not None else _get_custom_service_or_404(api, service_code)
        normalized_service_code = str(service.get("code") or service_code)
        require_custom_service_permission(api=api, session=session, service_code=normalized_service_code, permission="update")
        audit = {}
        if payload.audit_view_id:
            from monitoring.services.module_views import audit_options
            try:
                audit = audit_options(service, payload, complete_batch=locked_service is not None)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        credentials_enabled = bool(service.get("credentials_enabled", False))
        include_credentials = can_view_custom_service_credentials(api=api, session=session, service_code=normalized_service_code)
        rows = lister(service_code=normalized_service_code, record_id=record_id)
        existing = next((row for row in rows if str(row.get("id") or "") == str(record_id or "")), None)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fiche introuvable.")
        _assert_version_token(
            expected=_custom_service_record_version_token(existing),
            received=str(payload.version_token or ""),
            resource_label=f"Fiche {record_id}",
        )
        service_fields = list(service.get("fields") or [])
        if (normalized_service_code == TECHNICAL_ACCOUNTS_SERVICE_CODE
                and not existing["values"].get("ad_object_guid")
                and existing.get("sync_source_kind") != "active_directory"):
            service_fields = _local_account_fields(service_fields, payload.values)
        elif normalized_service_code == TECHNICAL_ACCOUNTS_SERVICE_CODE:
            for key in _DIRECTORY_ACCOUNT_METADATA.intersection(payload.values):
                if str(payload.values[key] or "") != str(existing["values"].get(key) or ""):
                    raise HTTPException(409, "Les attributs synchronisés sont en lecture seule.")
        editable_fields = []
        for field in service_fields:
            key = field["field_key"]
            if not _is_system_custom_service_internal_field(normalized_service_code, key):
                editable_fields.append(field)
                continue
            if key in payload.values and str(payload.values[key] or "").strip() != str(existing["values"].get(key) or "").strip():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="L'identifiant Active Directory est gere par la synchronisation et ne peut pas etre modifie.",
                )
        try:
            if audit or collector or normalized_service_code == TECHNICAL_ACCOUNTS_SERVICE_CODE:
                normalized_values = validate_record_patch(fields=editable_fields, existing=existing.get("values") or {},
                                                          changes=payload.values)
            else:
                normalized_values = validate_record_values(fields=editable_fields, values=dict(payload.values or {}), fill_defaults=False)
            normalized_values.update(
                _extract_custom_service_credential_values(
                    dict(payload.values or {}),
                    enabled=credentials_enabled,
                )
            )
            existing_values, legacy_password = _strip_custom_service_credential_password(dict(existing.get("values") or {}))
            merged_values = existing_values
            merged_values.update(normalized_values)
            merged_values, credential_password = _strip_custom_service_credential_password(merged_values)
            credential_password = credential_password or legacy_password
            normalized_children = normalize_child_rows([row.model_dump() for row in list(payload.children or [])])
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        submitted_credential_keys = {CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY, CUSTOM_SERVICE_CREDENTIAL_PASSWORD_KEY, "login", "password"}
        if credentials_enabled and submitted_credential_keys.intersection(dict(payload.values or {})):
            require_custom_service_permission(api=api, session=session, service_code=normalized_service_code, permission="credentials_manage")
        _validate_custom_service_conditional_rules(service, merged_values)
        from monitoring.services.module_views import individual_controls, validate_observation_time
        observations = {} if audit else individual_controls(service, existing.get("values") or {}, merged_values)
        history_options = audit
        if observations:
            if payload.history_changed_at:
                try:
                    validate_observation_time(payload.history_changed_at)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
            history_options = {"individual_controls": observations,
                               "audit_performed_by": payload.audit_performed_by.strip()}
        history_events = build_field_history_events(
            fields=service_fields,
            old_values=dict(existing.get("values") or {}),
            new_values=merged_values,
            force_fields=audit.get("force_history_fields"),
        )
        skip_history_changes = bool(payload.skip_history_changes)
        if history_events and not bool(payload.confirm_history_changes) and not skip_history_changes:
            labels_by_key = {
                str(field.get("field_key") or ""): str(field.get("label") or field.get("field_key") or "")
                for field in service_fields
            }
            changed_labels = [
                labels_by_key.get(str(event.get("field_key") or ""), str(event.get("field_key") or ""))
                for event in history_events
            ]
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Confirmation requise pour historiser: {', '.join(changed_labels)}",
            )
        if not bool(service.get("child_enabled")) and normalized_children:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce service n'autorise pas les elements lies.")
        old_status = str((existing.get("values") or {}).get("status") or "").strip().lower()
        new_status = str((merged_values or {}).get("status") or "").strip().lower()
        if normalized_service_code.strip().lower() == "emails" and new_status == "a supprimer" and old_status != "a supprimer":
            if not _normalize_notification_due_at(str(payload.reminder_due_at or "")):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Date de rappel requise pour passer un Email a supprimer.",
                )
        completion = ""
        resolved = None
        if normalized_service_code == "emails" and not audit:
            completion = mail_completion_action(old_status, new_status)
        transaction = nullcontext(api.logs) if locked_service is not None else record_write_transaction(
            api.logs, service=service, record_id=record_id, force=bool(audit or observations or completion or collector))
        with transaction as store:
            if store is None:
                raise HTTPException(404, "Fiche introuvable.")
            if collector:
                current_service = store.get_custom_service(code=normalized_service_code)
                writable = {f["field_key"] for f in current_service["fields"]
                            if f.get("field_kind") in {"text", "decimal"} and not f.get("unique_value")}
                if (set(payload.values) - writable or current_service.get("credentials_enabled")
                        or current_service.get("fields") != service_fields):
                    raise PermissionError
            if store is not api.logs or collector:
                current, = store.list_custom_service_records(service_code=normalized_service_code, record_id=record_id)
                _assert_version_token(expected=_custom_service_record_version_token(current),
                                      received=str(payload.version_token or ""), resource_label=f"Fiche {record_id}")
                if audit:
                    try:
                        current_service = store.get_custom_service(code=normalized_service_code)
                        history_options = audit_options(current_service, payload)
                        validate_record_values(fields=current_service.get("fields", []), values=merged_values, fill_defaults=False)
                    except ValueError as exc:
                        raise HTTPException(422, str(exc)) from exc
            try:
                row = store.save_custom_service_record(
                    service_code=normalized_service_code,
                    values=merged_values,
                    children=existing.get("children", []) if audit or collector else normalized_children,
                    record_id=str(record_id or ""),
                    change_source="snmp" if collector else ("audit" if audit else "manual"),
                    record_history=not skip_history_changes,
                    changed_by=session.subject,
                    history_changed_at=str(payload.history_changed_at or ""),
                    **history_options,
                )
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
            changed_key = next((str(event.get("field_key") or "") for event in history_events if str(event.get("old_value") or "") != str(event.get("new_value") or "")), "")
            if not changed_key and observations:
                changed_key = next((key for key in observations if existing["values"].get(key) != merged_values.get(key)), "")
            row = _execute_custom_service_automation_event(
                store, service=service, record=row,
                event={"type": "synchronization_completed" if collector else ("field_changed" if changed_key else "record_updated"),
                       "field_key": changed_key, "source": "snmp" if collector else ("audit" if audit else "manual"),
                       "updated_at": str(row.get("updated_at") or "")},
                old_values=dict(existing.get("values") or {}), actor=session.subject,
                authorize=lambda code, permission: require_custom_service_permission(api=api, session=session, service_code=code, permission=permission),
            )
            if observations:
                current, = store.list_custom_service_records(service_code=normalized_service_code, record_id=record_id)
                row = {**row, "history_summary": current.get("history_summary", {})}
            if completion:
                resolved = store.complete_provider_request_from_record(
                    record_id=record_id, action=completion, previous=existing["values"],
                    current=row["values"], actor=session.subject,
                )
        if resolved:
            cancel_resolved_followup_reminder(api, resolved)
        if credentials_enabled and credential_password:
            _store_custom_service_record_password(normalized_service_code, str(row.get("id") or record_id), credential_password)
        if normalized_service_code.strip().lower() == "emails":
            if new_status == "a supprimer" and (old_status != "a supprimer" or str(payload.reminder_due_at or "").strip()):
                _sync_email_status_notification_task(
                    api,
                    service_code=normalized_service_code,
                    record_id=str(row.get("id") or record_id),
                    values=dict(row.get("values") or merged_values),
                    reminder_due_at=str(payload.reminder_due_at or ""),
                )
            elif old_status == "a supprimer" and new_status != "a supprimer":
                _sync_email_status_notification_task(
                    api,
                    service_code=normalized_service_code,
                    record_id=str(row.get("id") or record_id),
                    values=dict(row.get("values") or merged_values),
                    reminder_due_at="",
                )
        _sync_custom_service_date_notification_tasks(api, service=service, record=row)
        if locked_service is not None:
            return row
        return CustomServiceRecordResponse(
            **_custom_service_record_response(
                api,
                row,
                service_code=normalized_service_code,
                credentials_enabled=credentials_enabled,
                include_credentials=include_credentials,
            )
        )

    @app.put("/admin/custom-services/{service_code}/records/{record_id}/credentials/password", response_model=MessageResponse)
    def update_custom_service_record_password(service_code: str, record_id: str, payload: PasswordUpdateRequest, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> MessageResponse:
        service = _get_custom_service_or_404(api, service_code)
        code = str(service.get("code") or service_code)
        require_custom_service_permission(api=api, session=session, service_code=code, permission="credentials_manage")
        if not bool(service.get("credentials_enabled", False)):
            raise HTTPException(status_code=409, detail="Ce service ne gere pas les mots de passe.")
        row = next((item for item in api.logs.list_custom_service_records(service_code=code) if str(item.get("id") or "") == str(record_id)), None)
        if row is None:
            raise HTTPException(status_code=404, detail="Fiche introuvable.")
        _values, legacy_password = _strip_custom_service_credential_password(dict(row.get("values") or {}))
        if legacy_password and not callable(getattr(api.logs, "remove_custom_service_record_credential_password", None)):
            raise HTTPException(status_code=503, detail="Migration de l'ancien mot de passe indisponible.")
        _migrate_legacy_custom_service_record_password(api, row, service_code=code)
        _store_custom_service_record_password(code, str(record_id), payload.password)
        return MessageResponse(message="Mot de passe mis à jour.")

    @app.post("/admin/custom-services/{service_code}/records/{record_id}/credentials/reveal", response_model=DeviceCredentialRevealResponse)
    def reveal_admin_custom_service_record_credentials(
        service_code: str,
        record_id: str,
        payload: DeviceCredentialRevealRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DeviceCredentialRevealResponse:
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des donnees service indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_permission(api=api, session=session, service_code=str(service.get("code") or service_code), permission="credentials_view")
        if not bool(service.get("credentials_enabled", False)):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ce service ne gere pas les mots de passe.")
        verify_credential_session(api, session, payload)
        rows = lister(service_code=str(service.get("code") or service_code))
        row = next((item for item in list(rows or []) if str(item.get("id") or "") == str(record_id or "")), None)
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fiche introuvable.")
        values = dict(row.get("values") or {})
        password = _custom_service_record_password(str(service.get("code") or service_code), str(row.get("id") or record_id))
        if not password:
            _sanitized_values, legacy_password = _strip_custom_service_credential_password(values)
            password = legacy_password
        if not password:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucun mot de passe stocke pour cette fiche.")
        return DeviceCredentialRevealResponse(
            device_login=str(values.get(CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY) or values.get("login") or ""),
            device_password=password,
        )

    @app.get("/admin/custom-services/{service_code}/records/{record_id}/history", response_model=list[CustomServiceRecordHistoryResponse])
    def list_admin_custom_service_record_history(
        service_code: str,
        record_id: str,
        field_key: str = Query(default=""),
        limit: int = Query(default=200, ge=1, le=1000),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_role_manager_role),
    ) -> list[CustomServiceRecordHistoryResponse]:
        lister = getattr(api.logs, "list_custom_service_record_history", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Historique des fiches indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        rows = lister(
            service_code=str(service.get("code") or service_code),
            record_id=str(record_id or ""),
            field_key=str(field_key or ""),
            limit=int(limit),
        )
        return [CustomServiceRecordHistoryResponse(**row) for row in list(rows or [])]

    @app.delete("/admin/custom-services/{service_code}/records/{record_id}", response_model=MessageResponse)
    def delete_admin_custom_service_record(
        service_code: str,
        record_id: str,
        version_token: str = Query(default=""),
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> MessageResponse:
        deleter = getattr(api.logs, "delete_custom_service_record", None)
        lister = getattr(api.logs, "list_custom_service_records", None)
        if not callable(deleter) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des donnees service indisponible.")
        service = _get_custom_service_or_404(api, service_code)
        require_custom_service_permission(api=api, session=session, service_code=str(service.get("code") or service_code), permission="delete")
        rows = lister(service_code=str(service.get("code") or service_code))
        existing = next((row for row in rows if str(row.get("id") or "") == str(record_id or "")), None)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fiche introuvable.")
        _assert_version_token(
            expected=_custom_service_record_version_token(existing),
            received=version_token,
            resource_label=f"Fiche {record_id}",
        )
        code = str(service.get("code") or service_code)
        delete_record_data(api.logs, code, record_id, session.subject)
        clear_deleted_credentials(service, record_id)
        return MessageResponse(message="Fiche supprimee.")

    @app.post("/admin/custom-services/demandes_de_devis/records/{record_id}/cancel", response_model=MessageResponse)
    def cancel_quote(record_id: str, version_token: str, api: ApiServices = Depends(get_services), session=Depends(require_session)):
        code = "demandes_de_devis"
        require_custom_service_permission(api=api, session=session, service_code=code, permission="update")
        with api.logs.record_automation_transaction(service_code=code, record_id=record_id) as store:
            if store is None:
                raise HTTPException(404, "Demande introuvable.")
            row, = store.list_custom_service_records(service_code=code, record_id=record_id)
            _assert_version_token(expected=_custom_service_record_version_token(row), received=version_token, resource_label="Demande de devis")
            try:
                store.save_custom_service_record(service_code=code, record_id=record_id, children=row.get("children"),
                    values={**row["values"], "statut": "Annulée"}, changed_by=session.subject, change_source="manual")
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
        return MessageResponse(message="Demande annulée.")


def _directory_payload_value(payload: dict, *keys: str) -> str:
    for key in keys:
        value = payload.get(key) if isinstance(payload, dict) else ""
        if isinstance(value, list):
            value = value[0] if value else ""
        value = str(value or "").strip()
        if value:
            return value
    return ""


def _directory_agent_status(payload: dict) -> str:
    raw_value = _directory_payload_value(payload, "userAccountControl")
    try:
        account_control = int(str(raw_value or "0").strip())
    except ValueError:
        account_control = 0
    return "Desactive" if account_control & 2 else "Actif"


def _directory_dn_parts(dn: str) -> list[str]:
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


def _directory_dn_component_value(dn: str, prefix: str) -> str:
    wanted = str(prefix or "").strip().upper()
    for part in _directory_dn_parts(dn):
        if part.upper().startswith(f"{wanted}="):
            return part.split("=", 1)[1].replace("\\,", ",").strip()
    return ""


def _directory_dn_ou_values(dn: str) -> list[str]:
    values = []
    for part in _directory_dn_parts(dn):
        if part.upper().startswith("OU="):
            value = part.split("=", 1)[1].replace("\\,", ",").strip()
            if value:
                values.append(value)
    return values


def _directory_service_path_parts(dn: str) -> list[str]:
    return list(reversed(_directory_dn_ou_values(dn)))


def _directory_service_path_label(parts: list[str], fallback: str = "") -> str:
    return " / ".join(str(part or "").strip() for part in parts if str(part or "").strip()) or str(fallback or "").strip()


def _directory_shared_path_prefix_length(paths: list[list[str]]) -> int:
    non_empty_paths = [path for path in paths if path]
    if not non_empty_paths:
        return 0
    prefix_length = 0
    for values in zip(*non_empty_paths):
        if len({str(value).casefold() for value in values}) != 1:
            break
        prefix_length += 1
    return prefix_length


def _directory_normalized_dn(dn: str) -> str:
    return ",".join(part.strip().lower() for part in _directory_dn_parts(dn))


def _directory_agent_service_dns(dn: str) -> list[str]:
    parts = _directory_dn_parts(dn)
    output = []
    for index, part in enumerate(parts):
        if part.upper().startswith("OU="):
            service_dn = ",".join(parts[index:])
            if service_dn:
                output.append(service_dn)
    return output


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


def _directory_normalized_label(value: str) -> str:
    return (
        unicodedata.normalize("NFD", str(value or ""))
        .encode("ascii", "ignore")
        .decode("ascii")
        .strip()
        .lower()
    )


def _is_business_active_directory_ou_entry(entry: dict) -> bool:
    """Exclude technical OU branches from the shared Services directory."""
    payload = entry if isinstance(entry, dict) else {}
    dn = _active_directory_entry_dn(payload)
    ou_names = _directory_dn_ou_values(dn)
    if ou_names:
        # The outermost OU is the directory root/container, not a service.
        if len(ou_names) <= 1:
            return False
        return not any(_directory_normalized_label(name) in TECHNICAL_ACTIVE_DIRECTORY_OU_NAMES for name in ou_names)
    return _directory_normalized_label(_active_directory_entry_ou_name(payload)) not in TECHNICAL_ACTIVE_DIRECTORY_OU_NAMES


def _directory_business_agent_service_dns(dn: str) -> list[str]:
    parts = _directory_dn_parts(dn)
    output = []
    for index, part in enumerate(parts):
        if not part.upper().startswith("OU="):
            continue
        ou_name = part.split("=", 1)[1].replace("\\,", ",").strip()
        if _directory_normalized_label(ou_name) in TECHNICAL_ACTIVE_DIRECTORY_OU_NAMES:
            continue
        service_dn = ",".join(parts[index:])
        if service_dn:
            output.append(service_dn)
    return output


def _directory_record_primary_label(record: dict) -> str:
    values = record.get("values") if isinstance(record.get("values"), dict) else {}
    service_code = str(record.get("service_code") or "").strip().lower()
    if service_code in {"utilisateurs", "users", "agents"}:
        keys = ("display_name", "label", "name", "login", "mail", "email", "address")
    elif service_code in {"emails", "mails"}:
        keys = ("address", "email", "mail", "name", "label", "code")
    elif service_code in {"services", "service", "ou", "ous"}:
        keys = ("path_label", "name", "label", "code")
    else:
        keys = ("name", "label", "code", "display_name", "login", "address", "email", "mail")
    for key in keys:
        value = str(values.get(key) if key in values else record.get(key, "")).strip()
        if value:
            return value
    return str(record.get("id") or "").strip()


def _directory_custom_record_label(service: dict, record: dict) -> str:
    values = record.get("values") if isinstance(record.get("values"), dict) else {}
    fields = sorted(
        [item for item in list(service.get("fields") or []) if str(item.get("field_key") or "").strip()],
        key=lambda item: (int(item.get("sort_order") or 0), str(item.get("field_key") or "")),
    )
    for field in fields:
        value = str(values.get(str(field.get("field_key") or "").strip()) or "").strip()
        if value:
            return value
    return _directory_record_primary_label(record)


def _relationship_inheritance_operational_filter(inheritance: object) -> tuple[str, set[str]]:
    """Return the optional availability rule attached to an inherited relation.

    This is deliberately opt-in.  A module with no rule (or a legacy schema)
    keeps exactly the same relation projection as before.  Missing values are
    also kept visible: an incomplete record must not silently disappear.
    """
    if not isinstance(inheritance, dict):
        return "", set()
    raw_filter = inheritance.get("operational_filter")
    if not isinstance(raw_filter, dict):
        return "", set()
    field_key = str(raw_filter.get("field_key") or "").strip()
    raw_values = raw_filter.get("visible_values")
    if not field_key or not isinstance(raw_values, list):
        return "", set()
    visible_values = {
        str(value or "").strip().casefold()
        for value in raw_values
        if str(value or "").strip()
    }
    return (field_key, visible_values) if visible_values else ("", set())


def _is_relationship_inheritance_record_operational(record: dict, *, field_key: str, visible_values: set[str]) -> bool:
    if not field_key or not visible_values:
        return True
    values = dict(record.get("values") or {})
    value = str(values.get(field_key) or "").strip()
    # A missing lifecycle value means "unknown", not "out of service".  It
    # remains visible so a configuration mistake cannot hide an existing link.
    return not value or value.casefold() in visible_values


def _directory_agent_inherited_module_sections(api: ApiServices, rows: list[dict]) -> None:
    """Attach materialized direct and Service-inherited no-code links to Agents."""
    service_lister = getattr(api.logs, "list_custom_services", None)
    record_lister = getattr(api.logs, "list_custom_service_records", None)
    relation_lister = getattr(api.logs, "list_custom_service_relations", None)
    batch_link_lister = getattr(api.logs, "list_custom_service_relation_links_for_record_ids", None)
    if not rows or not all(callable(item) for item in (service_lister, record_lister, relation_lister, batch_link_lister)):
        return
    agent_by_id = {str(row.get("id") or "").strip(): row for row in rows if str(row.get("id") or "").strip()}
    agent_ids_by_service: dict[str, set[str]] = {}
    for row in rows:
        row["inherited_module_sections"] = []
        agent_id = str(row.get("id") or "").strip()
        if not agent_id:
            continue
        for service_id in {
            str(value or "").strip()
            for value in list(row.get("linked_service_ids") or [])
            if str(value or "").strip()
        }:
            agent_ids_by_service.setdefault(service_id, set()).add(agent_id)

    # The directory endpoint normally supplies ``linked_service_ids`` for an
    # Agent.  The inheritance contract must not, however, depend on that UI
    # projection: callers such as a single-record refresh or a future module
    # may provide bare Agent rows.  Complete the missing Service links from
    # the relation store itself before calculating every custom module.
    missing_service_agent_ids = [
        agent_id for agent_id, row in agent_by_id.items()
        if not any(str(value or "").strip() for value in list(row.get("linked_service_ids") or []))
    ]
    if missing_service_agent_ids:
        try:
            agent_service_relations = [
                dict(item or {})
                for item in list(relation_lister(service_code="utilisateurs") or [])
                if bool((item or {}).get("is_active", True))
                and {
                    str((item or {}).get("source_service_code") or "").strip().lower(),
                    str((item or {}).get("target_service_code") or "").strip().lower(),
                } == {"utilisateurs", "services"}
            ]
            for relation in agent_service_relations:
                links_by_agent = batch_link_lister(
                    service_code="utilisateurs",
                    record_ids=missing_service_agent_ids,
                    relation_id=int(relation.get("id") or 0),
                ) or {}
                for agent_id in missing_service_agent_ids:
                    service_ids = {
                        str((link.get("linked_record") or {}).get("id") or "").strip()
                        for link in list(links_by_agent.get(agent_id, []) or [])
                        if isinstance(link, dict)
                    }
                    service_ids.discard("")
                    if not service_ids:
                        continue
                    row = agent_by_id[agent_id]
                    known_ids = {
                        str(value or "").strip()
                        for value in list(row.get("linked_service_ids") or [])
                        if str(value or "").strip()
                    }
                    row["linked_service_ids"] = sorted(known_ids | service_ids)
                    for service_id in service_ids:
                        agent_ids_by_service.setdefault(service_id, set()).add(agent_id)
        except Exception:
            # The normal projection remains usable if an older storage adapter
            # does not expose the batched relation lookup yet.
            pass
    for raw_service in list(service_lister() or []):
        service = dict(raw_service or {})
        module_code = str(service.get("code") or "").strip().lower()
        if not module_code or module_code in {"utilisateurs", "services"} or not bool(service.get("is_active", True)):
            continue
        try:
            config = json.loads(str(service.get("treeview_config") or "") or "{}")
        except (TypeError, ValueError):
            config = {}
        inheritance = config.get("relationship_inheritance") if isinstance(config, dict) else {}
        try:
            inheritance_relation_id = int((inheritance or {}).get("relation_id") or 0)
        except (TypeError, ValueError):
            inheritance_relation_id = 0
        if not isinstance(inheritance, dict) or not bool(inheritance.get("enabled")) or inheritance_relation_id <= 0:
            continue
        operational_field_key, operational_values = _relationship_inheritance_operational_filter(inheritance)
        relations = [dict(item or {}) for item in list(relation_lister(service_code=module_code) or [])]
        service_relation = next((item for item in relations if (
            int(item.get("id") or 0) == inheritance_relation_id
            and bool(item.get("is_active", True))
            and {str(item.get("source_service_code") or "").strip().lower(), str(item.get("target_service_code") or "").strip().lower()}
            == {module_code, "services"}
        )), None)
        if service_relation is None:
            continue
        records = [dict(item or {}) for item in list(record_lister(service_code=module_code) or [])]
        record_ids = [str(item.get("id") or "").strip() for item in records if str(item.get("id") or "").strip()]
        if not record_ids:
            continue
        service_links = batch_link_lister(
            service_code=module_code,
            record_ids=record_ids,
            relation_id=inheritance_relation_id,
        ) or {}
        direct_agent_relations = [item for item in relations if (
            bool(item.get("is_active", True))
            and {str(item.get("source_service_code") or "").strip().lower(), str(item.get("target_service_code") or "").strip().lower()}
            == {module_code, "utilisateurs"}
        )]
        direct_links_by_relation = [
            batch_link_lister(
                service_code=module_code,
                record_ids=record_ids,
                relation_id=int(relation.get("id") or 0),
            ) or {}
            for relation in direct_agent_relations
        ]
        records_by_agent: dict[str, dict[str, dict]] = {agent_id: {} for agent_id in agent_by_id}
        hidden_records_by_agent: dict[str, set[str]] = {agent_id: set() for agent_id in agent_by_id}
        for record in records:
            record_id = str(record.get("id") or "").strip()
            if not record_id:
                continue
            linked_service_ids = {
                str((link.get("linked_record") or {}).get("id") or "").strip()
                for link in list(service_links.get(record_id, []) or [])
                if isinstance(link, dict)
            }
            linked_service_ids.discard("")
            direct_agent_ids = {
                str((link.get("linked_record") or {}).get("id") or "").strip()
                for links_by_record in direct_links_by_relation
                for link in list(links_by_record.get(record_id, []) or [])
                if isinstance(link, dict)
            }
            direct_agent_ids.discard("")
            linked_agent_ids = set(direct_agent_ids)
            for service_id in linked_service_ids:
                linked_agent_ids.update(agent_ids_by_service.get(service_id, set()))
            record_summary = {
                "id": record_id,
                "label": _directory_custom_record_label(service, record),
            }
            for agent_id in linked_agent_ids:
                if agent_id in records_by_agent:
                    if _is_relationship_inheritance_record_operational(
                        record,
                        field_key=operational_field_key,
                        visible_values=operational_values,
                    ):
                        records_by_agent[agent_id][record_id] = record_summary
                    else:
                        hidden_records_by_agent[agent_id].add(record_id)
        module_label = str(service.get("label") or module_code).strip() or module_code
        for agent_id, linked_records in records_by_agent.items():
            if linked_records:
                agent_by_id[agent_id]["inherited_module_sections"].append({
                    "service_code": module_code,
                    "label": module_label,
                    "records": list(linked_records.values()),
                    **({"hidden_records_count": len(hidden_records_by_agent[agent_id])}
                       if hidden_records_by_agent[agent_id] else {}),
                })


def _directory_normalized_email(value: str) -> str:
    raw = str(value or "").strip().lower()
    match = re.search(r"[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}", raw)
    return match.group(0) if match else raw


def _directory_payload_email_addresses(payload: dict) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()

    def append_email(value: object) -> None:
        email = _directory_normalized_email(str(value or ""))
        if not email or "@" not in email or email in seen:
            return
        seen.add(email)
        output.append(email)

    append_email(_directory_payload_value(payload, "mail"))
    proxy_values = payload.get("proxyAddresses") if isinstance(payload, dict) else []
    for item in proxy_values if isinstance(proxy_values, list) else [proxy_values]:
        raw = str(item or "").strip()
        _prefix, _separator, value = raw.partition(":")
        append_email(value or raw)
    other_values = payload.get("otherMailbox") if isinstance(payload, dict) else []
    for item in other_values if isinstance(other_values, list) else [other_values]:
        append_email(item)
    return output


def _directory_email_record_address(values: dict) -> str:
    for key in ("address", "email", "mail", "device_login", "alias"):
        value = _directory_normalized_email(str((values or {}).get(key) or ""))
        if "@" in value:
            return value
    return ""


def _directory_agent_mail_index(api: ApiServices, *, limit: int = 5000) -> dict[str, str]:
    entries = api.logs.list_sync_source_cache_entries(
        source_kind="active_directory",
        target_kind="users",
        limit=max(1, min(int(limit or 5000), 5000)),
    )
    output: dict[str, str] = {}
    for entry in list(entries or []):
        payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
        agent_id = str(entry.get("external_id") or entry.get("id") or "").strip()
        email = _directory_normalized_email(_directory_payload_value(payload, "mail", "userPrincipalName"))
        if agent_id and email and "@" in email:
            output[email] = agent_id
    return output


def _directory_email_agent_relation_id(api: ApiServices) -> int:
    lister = getattr(api.logs, "list_custom_service_relations", None)
    if not callable(lister):
        return 0
    for relation in list(lister(service_code="utilisateurs") or []):
        if (
            str(relation.get("source_service_code") or "").strip().lower() == "utilisateurs"
            and str(relation.get("target_service_code") or "").strip().lower() == "emails"
            and str(relation.get("cardinality") or "").strip().lower() == "many_to_many"
            and bool(relation.get("is_active", True))
        ):
            return int(relation.get("id") or 0)
    return 0


def _link_email_record_to_matching_agent(api: ApiServices, *, email_record: dict, agent_by_mail: dict[str, str] | None = None, relation_id: int = 0) -> str:
    values = email_record.get("values") if isinstance(email_record.get("values"), dict) else {}
    email = _directory_email_record_address(values)
    if not email:
        return ""
    agent_index = agent_by_mail if agent_by_mail is not None else _directory_agent_mail_index(api)
    agent_id = str((agent_index or {}).get(email) or "").strip()
    if not agent_id:
        return ""
    resolved_relation_id = int(relation_id or 0) or _directory_email_agent_relation_id(api)
    if resolved_relation_id <= 0:
        return ""
    saver = getattr(api.logs, "save_custom_service_record_relation_link", None)
    if not callable(saver):
        return ""
    try:
        saver(
            service_code="utilisateurs",
            record_id=agent_id,
            relation_id=resolved_relation_id,
            linked_record_id=str(email_record.get("id") or "").strip(),
        )
    except Exception:
        return ""
    return agent_id


def _link_imported_email_records_to_agents(api: ApiServices, *, email_records: list[dict]) -> None:
    """Create optional Agent/Email links after the import response was sent."""
    try:
        agent_by_mail = _directory_agent_mail_index(api)
        relation_id = _directory_email_agent_relation_id(api)
        for email_record in email_records:
            _link_email_record_to_matching_agent(
                api,
                email_record=dict(email_record or {}),
                agent_by_mail=agent_by_mail,
                relation_id=relation_id,
            )
    except Exception as exc:
        log_with_timestamp(f"Import Emails: creation des liens Agent/Email differee impossible: {exc}", level="WARNING")


def _enrich_email_records_with_agent_services(api: ApiServices, rows: list[dict]) -> list[dict]:
    if not rows:
        return rows
    relation_id = _directory_email_agent_relation_id(api)
    link_lister = getattr(api.logs, "list_custom_service_record_relation_links", None)
    if relation_id <= 0 or not callable(link_lister):
        return rows
    for row in rows:
        values = dict(row.get("values") or {})
        service_labels: list[str] = []
        agent_labels: list[str] = []
        try:
            links = list(
                link_lister(
                    service_code="emails",
                    record_id=str(row.get("id") or ""),
                    relation_id=relation_id,
                )
                or []
            )
        except Exception:
            links = []
        for link in links:
            linked_record = link.get("linked_record") if isinstance(link, dict) else {}
            linked_values = linked_record.get("values") if isinstance(linked_record, dict) and isinstance(linked_record.get("values"), dict) else {}
            agent_label = _directory_record_primary_label(linked_record if isinstance(linked_record, dict) else {})
            service_label = str(linked_values.get("service") or "").strip()
            if not service_label:
                agent_dn = str(linked_values.get("distinguished_name") or "").strip()
                business_dns = _directory_business_agent_service_dns(agent_dn)
                service_label = _directory_dn_component_value(business_dns[0], "OU") if business_dns else ""
            if agent_label and agent_label not in agent_labels:
                agent_labels.append(agent_label)
            if service_label and service_label not in service_labels:
                service_labels.append(service_label)
        values["agents_lies"] = ", ".join(agent_labels)
        values["services_deduits"] = ", ".join(service_labels) or str(values.get("service_reference") or "").strip() or "Non affecte"
        row["values"] = values
    return rows


def _directory_agents_page(
    api: ApiServices,
    *,
    limit: int = 500,
    offset: int = 0,
    view: str = "active",
    record_id: str = "",
    export_all: bool = False,
    count_only: bool = False,
) -> dict:
    normalized_record_id = str(record_id or "").strip()
    if normalized_record_id:
        entries = api.logs.list_sync_source_cache_entries_by_external_ids(
            source_kind="active_directory",
            target_kind="users",
            external_ids=[normalized_record_id],
        )
    else:
        # Pagination belongs to the directory projection, after its
        # source rows from every AD are merged, filtered and sorted.  A
        # SQL LIMIT here used to return only the first alphabetical source
        # (Écoles in production), even though the principal cache had
        # already received all Mairie users.
        entries = api.logs.list_sync_source_cache_entries(
            source_kind="active_directory",
            target_kind="users",
            limit=None if export_all else 5000,
        )
    requested_view = str(view or "active").strip().lower()
    requested_view = requested_view if requested_view in {"active", "disabled", "all", "trash"} else "active"
    settings = api.settings_service.get()
    rows = []
    for entry in entries:
        payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
        # The shared AD cache also serves explicitly mapped secondary
        # directories.  The system Agents inventory is reserved for the
        # historic principal directory.
        if str(payload.get("__sync_source_id") or "primary").strip() != "primary":
            continue
        if _is_active_directory_technical_account_entry(settings, payload):
            continue
        distinguished_name = _directory_payload_value(payload, "distinguishedName", "dn")
        cn = _directory_dn_component_value(distinguished_name, "CN")
        identity = (
            _directory_payload_value(payload, "displayName")
            or cn
            or _directory_payload_value(payload, "cn", "name")
            or str(entry.get("display_label") or "")
        )
        rows.append(
            {
                "id": str(entry.get("external_id") or entry.get("id") or ""),
                "label": identity,
                "identity": identity,
                "cn": cn,
                "login": _directory_payload_value(payload, "sAMAccountName", "userPrincipalName", "cn"),
                "status": _directory_agent_status(payload),
                "mail": _directory_payload_value(payload, "mail", "userPrincipalName"),
                "ad_emails": _directory_payload_email_addresses(payload),
                "linked_services": "",
                "linked_services_source": "",
                "linked_service_ids": [],
                "linked_emails": "",
                "linked_email_ids": [],
                "ad_email_ids": [],
                "distinguished_name": distinguished_name,
                "synced_at": str(entry.get("synced_at") or ""),
                "source_label": "Active Directory",
                "is_manual": False,
                "is_trashed": False,
            }
        )
    manual_lister = getattr(api.logs, "list_manual_directory_users", None)
    if callable(manual_lister):
        try:
            try:
                manual_rows = list(manual_lister(record_id=normalized_record_id, include_trashed=True) or [])
            except TypeError:
                manual_rows = list(manual_lister(record_id=normalized_record_id) or [])
            for manual in manual_rows:
                identity = str(manual.get("display_name") or manual.get("login") or "Agent").strip()
                rows.append(
                    {
                        "id": str(manual.get("id") or ""),
                        "label": identity,
                        "identity": identity,
                        "cn": "",
                        "login": str(manual.get("login") or ""),
                        "status": str(manual.get("status") or "Actif"),
                        "mail": str(manual.get("email") or ""),
                        "ad_emails": [],
                        "linked_services": "",
                        "linked_services_source": "",
                        "linked_service_ids": [],
                        "linked_emails": "",
                        "linked_email_ids": [],
                        "ad_email_ids": [],
                        "distinguished_name": "",
                        "synced_at": str(manual.get("updated_at") or ""),
                        "source": "manual",
                        "source_label": "Manuel",
                        "is_manual": True,
                        "is_trashed": str(manual.get("sync_status") or "").strip().lower() == "trashed",
                        "trashed_at": str(manual.get("trashed_at") or ""),
                        "trash_reason": str(manual.get("trash_reason") or ""),
                    }
                )
        except Exception:
            pass
    if requested_view == "trash":
        rows = [row for row in rows if bool(row.get("is_manual")) and bool(row.get("is_trashed"))]
    else:
        rows = [row for row in rows if not bool(row.get("is_trashed"))]
        if requested_view == "active":
            rows = [row for row in rows if str(row.get("status") or "Actif").strip().lower() == "actif"]
        elif requested_view == "disabled":
            rows = [row for row in rows if str(row.get("status") or "").strip().lower() == "desactive"]
    rows.sort(key=lambda row: (str(row.get("identity") or row.get("label") or "").casefold(), str(row.get("id") or "")))
    total = len(rows)
    if count_only:
        return {'total': total, 'active': sum(str(row.get('status') or 'Actif').strip().lower() == 'actif' for row in rows),
                'disabled': sum(str(row.get('status') or '').strip().lower() == 'desactive' for row in rows)}
    page_offset = max(0, int(offset or 0))
    page_limit = len(rows) if export_all else max(1, min(int(limit or 500), 500))
    rows = rows[page_offset:page_offset + page_limit]
    relation_lister = getattr(api.logs, "list_custom_service_relations", None)
    batch_link_lister = getattr(api.logs, "list_custom_service_relation_links_for_record_ids", None)
    if not export_all and callable(relation_lister) and callable(batch_link_lister) and rows:
        try:
            relation_by_target = {}
            for item in list(relation_lister(service_code="utilisateurs") or []):
                if (
                    str(item.get("source_service_code") or "").strip().lower() == "utilisateurs"
                    and str(item.get("cardinality") or "").strip().lower() == "many_to_many"
                    and bool(item.get("is_active", True))
                ):
                    relation_by_target[str(item.get("target_service_code") or "").strip().lower()] = item
            for target_code, label_key, id_key, source_key in (
                ("services", "linked_services", "linked_service_ids", "linked_services_source"),
                ("emails", "linked_emails", "linked_email_ids", ""),
            ):
                relation = relation_by_target.get(target_code)
                if not relation:
                    continue
                links_by_agent = batch_link_lister(
                    service_code="utilisateurs",
                    record_ids=[str(row.get("id") or "") for row in rows],
                    relation_id=int(relation.get("id") or 0),
                )
                for row in rows:
                    links = list(links_by_agent.get(str(row.get("id") or ""), []) or [])
                    labels = [
                        _directory_record_primary_label(link.get("linked_record") if isinstance(link, dict) else {})
                        for link in links
                    ]
                    ids = [
                        str((link.get("linked_record") or {}).get("id") or "").strip()
                        for link in links
                        if isinstance(link, dict)
                    ]
                    explicit_labels = [label for label in labels if label]
                    explicit_ids = [item for item in ids if item]
                    if explicit_labels:
                        if target_code == "services":
                            row[label_key] = ", ".join(explicit_labels[:3])
                            row[id_key] = explicit_ids[:3]
                            row[source_key] = "relation"
                        else:
                            protected_emails = {
                                _directory_normalized_email(item)
                                for item in list(row.get("ad_emails") or [])
                                if _directory_normalized_email(item)
                            }
                            primary_email = _directory_normalized_email(str(row.get("mail") or ""))
                            protected_ids: list[str] = []
                            secondary_labels: list[str] = []
                            secondary_ids: list[str] = []
                            for link in links:
                                linked_record = link.get("linked_record") if isinstance(link, dict) else {}
                                linked_values = linked_record.get("values") if isinstance(linked_record, dict) and isinstance(linked_record.get("values"), dict) else {}
                                linked_id = str(linked_record.get("id") if isinstance(linked_record, dict) else "").strip()
                                linked_email = _directory_email_record_address(linked_values)
                                if linked_id and linked_email in protected_emails and linked_id not in protected_ids:
                                    protected_ids.append(linked_id)
                                if linked_email and primary_email and linked_email == primary_email:
                                    continue
                                label = _directory_record_primary_label(linked_record if isinstance(linked_record, dict) else {})
                                if label and label not in secondary_labels:
                                    secondary_labels.append(label)
                                    if linked_id:
                                        secondary_ids.append(linked_id)
                            row[label_key] = ", ".join(secondary_labels)
                            row[id_key] = secondary_ids
                            row["ad_email_ids"] = protected_ids
                        if source_key:
                            row[source_key] = "relation"
        except Exception:
            pass
    if not export_all:
        try:
            _directory_agent_inherited_module_sections(api, rows)
        except Exception:
            for row in rows:
                row.setdefault("inherited_module_sections", [])
    return {"items": rows, "total": total, "limit": page_limit, "offset": page_offset, "view": requested_view}


def _register_directory_routes(
    app: FastAPI,
    get_services,
    require_module_permission,
) -> None:
    def _directory_csv_response(rows: list[dict], *, columns: tuple[tuple[str, str, str], ...], filename: str) -> StreamingResponse:
        service = {"fields": [{"field_key": key, "label": label} for key, label, _source in columns]}
        records = [
            {"id": row.get("id"), "values": {key: row.get(source) for key, _label, source in columns}}
            for row in rows
        ]
        return _csv_stream_response(
            csv_bytes=export_custom_service_records_to_csv(service=service, rows=records),
            filename=filename,
        )

    @app.get("/directory/agents")
    def list_directory_agents(
        limit: int = 500,
        offset: int = 0,
        view: str = "active",
        record_id: str = "",
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_agents", "read")),
    ) -> dict:
        return _directory_agents_page(limit=limit, offset=offset, view=view, record_id=record_id, api=api, export_all=limit == 0)

    @app.get("/directory/agents/export")
    def export_directory_agents(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_agents", "export")),
    ) -> StreamingResponse:
        rows = _directory_agents_page(view="all", api=api, export_all=True)["items"]
        return _directory_csv_response(
            rows,
            columns=(
                ("display_name", "Nom complet", "identity"),
                ("login", "Identifiant", "login"),
                ("mail", "Mail", "mail"),
                ("status", "Statut", "status"),
                ("source_label", "Source", "source_label"),
            ),
            filename="directory_agents.csv",
        )

    @app.get("/directory/agents/{record_id}/inherited-modules")
    def list_directory_agent_inherited_modules(
        record_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_agents", "read")),
    ) -> dict:
        """Return the relation-derived modules for one Agent.

        This is intentionally independent of the paged directory projection:
        an unrelated row must never prevent a valid Agent from receiving its
        inherited module sections.
        """
        normalized_record_id = str(record_id or "").strip()
        if not normalized_record_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Agent invalide.")
        rows = [{"id": normalized_record_id, "linked_service_ids": []}]
        _directory_agent_inherited_module_sections(api, rows)
        return {"items": list(rows[0].get("inherited_module_sections") or [])}

    @app.post("/directory/agents/manual")
    def create_manual_directory_agent(
        payload: CustomServiceRecordUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_agents", "create")),
    ) -> dict:
        saver = getattr(api.logs, "save_manual_directory_user", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des Agents indisponible.")
        try:
            return saver(values={str(key or "").strip(): str(value or "").strip() for key, value in dict(payload.values or {}).items()})
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    @app.put("/directory/agents/manual/{record_id}")
    def update_manual_directory_agent(
        record_id: str,
        payload: CustomServiceRecordUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_agents", "update")),
    ) -> dict:
        existing = getattr(api.logs, "get_manual_directory_user", lambda **_kwargs: None)(record_id=str(record_id or ""))
        saver = getattr(api.logs, "save_manual_directory_user", None)
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent manuel introuvable.")
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des Agents indisponible.")
        values = {
            "display_name": str(existing.get("display_name") or ""),
            "login": str(existing.get("login") or ""),
            "mail": str(existing.get("email") or ""),
            "status": str(existing.get("status") or "Actif"),
            **{str(key or "").strip(): str(value or "").strip() for key, value in dict(payload.values or {}).items()},
        }
        try:
            return saver(values=values, record_id=str(record_id or ""))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    def _manual_directory_agent_import_service() -> dict:
        """Virtual schema used by the common tabular import and mapping engine."""
        return {
            "code": "directory_agents_manual",
            "label": "Agents manuels",
            "child_enabled": False,
            "credentials_enabled": False,
            "fields": [
                {"field_key": "display_name", "label": "Identite", "field_kind": "text", "required": True, "sort_order": 10},
                {"field_key": "login", "label": "Identifiant", "field_kind": "text", "sort_order": 20},
                {"field_key": "mail", "label": "Mail", "field_kind": "text", "sort_order": 30},
                {"field_key": "status", "label": "Statut", "field_kind": "list", "options": ["Actif", "Desactive"], "sort_order": 40},
            ],
        }

    def _prepare_manual_directory_agent_import(payload: CustomServiceRecordImportRequest) -> tuple[dict, object, list[str], list, list[dict], int, int, list[str], list[dict]]:
        service = _manual_directory_agent_import_service()
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        selected_sheet_name, available_sheets = resolve_tabular_sheet_selection(
            filename=str(payload.filename or ""),
            content_bytes=raw_bytes,
            sheet_name=str(payload.sheet_name or ""),
        )
        parsed = parse_tabular_file_with_metadata(
            filename=str(payload.filename or ""),
            content_bytes=raw_bytes,
            sheet_name=selected_sheet_name,
            header_mode=str(payload.header_mode or "auto"),
            header_row_number=int(payload.header_row_number or 1),
        )
        source_rows = list(parsed.rows or [])
        import_until_row = max(0, int(payload.import_until_row_number or 0))
        if import_until_row > 0:
            row_limit = max(0, import_until_row - int(parsed.detected_header_row_number or 1))
            source_rows = source_rows[:row_limit]
        fields = list(service["fields"])
        rows, detected_rows, detected_columns, issues = infer_custom_service_records_from_rows(
            headers=list(parsed.headers or []),
            rows=source_rows,
            fields=fields,
            column_mappings=list(payload.column_mappings or []),
            child_enabled=False,
            credentials_enabled=False,
            include_source_values=True,
        )
        effective_mapping = resolve_effective_record_column_mapping(
            headers=list(parsed.headers or []),
            fields=fields,
            column_mappings=list(payload.column_mappings or []),
            credentials_enabled=False,
        )
        return service, parsed, available_sheets, fields, rows, detected_rows, detected_columns, issues, effective_mapping

    @app.post("/directory/agents/import/preview", response_model=CustomServiceRecordImportPreviewResponse)
    def preview_manual_directory_agents_import(
        payload: CustomServiceRecordImportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_agents", "import")),
    ) -> CustomServiceRecordImportPreviewResponse:
        try:
            _service, parsed, available_sheets, fields, rows, detected_rows, detected_columns, issues, effective_mapping = _prepare_manual_directory_agent_import(payload)
            duplicate_policy = str(payload.duplicate_policy or "skip").strip().lower()
            duplicate_field_key = str(payload.duplicate_field_key or "").strip()
            if duplicate_policy == "update" and duplicate_field_key:
                lister = getattr(api.logs, "list_manual_directory_users", None)
                manual_agents = list(lister() or []) if callable(lister) else []
                existing_by_value = {
                    _normalize_custom_service_duplicate_value(duplicate_field_key, {"display_name": item.get("display_name"), "login": item.get("login"), "mail": item.get("email"), "status": item.get("status")}.get(duplicate_field_key)): str(item.get("id") or "")
                    for item in manual_agents
                }
                for row in rows:
                    value = _normalize_custom_service_duplicate_value(duplicate_field_key, dict(row.get("values") or {}).get(duplicate_field_key))
                    if value and existing_by_value.get(value):
                        row["record_id"] = existing_by_value[value]
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse du fichier impossible: {exc}") from exc
        return CustomServiceRecordImportPreviewResponse(
            rows=rows, fields=fields, detected_rows=int(detected_rows), detected_columns=int(detected_columns),
            issues=[str(item or "") for item in issues if str(item or "").strip()],
            source_headers=[str(item or "") for item in list(parsed.headers or [])],
            source_rows_preview=[[str(value or "") for value in list(row or [])] for row in list(parsed.source_rows or [])[:12]],
            available_sheets=[str(item or "") for item in available_sheets if str(item or "").strip()],
            selected_sheet_name=str(getattr(parsed, "sheet_name", "") or payload.sheet_name or ""), detected_header_row_number=int(parsed.detected_header_row_number or 1),
            effective_header_mode=str(parsed.effective_header_mode or "auto"), effective_mapping=effective_mapping,
        )

    @app.post("/directory/agents/import", response_model=CustomServiceRecordImportApplyResponse, include_in_schema=False)
    @app.post("/directory/agents/import/apply", response_model=CustomServiceRecordImportApplyResponse)
    def apply_manual_directory_agents_import(
        payload: CustomServiceRecordImportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_agents", "import")),
    ) -> CustomServiceRecordImportApplyResponse:
        saver = getattr(api.logs, "save_manual_directory_user", None)
        lister = getattr(api.logs, "list_manual_directory_users", None)
        if not callable(saver) or not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Import des Agents indisponible.")
        try:
            _service, _parsed, _available_sheets, _fields, rows, detected_rows, _detected_columns, issues, _effective_mapping = _prepare_manual_directory_agent_import(payload)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Analyse du fichier impossible: {exc}") from exc
        duplicate_policy = str(payload.duplicate_policy or "skip").strip().lower()
        duplicate_policy = duplicate_policy if duplicate_policy in {"skip", "update", "create"} else "skip"
        duplicate_field_key = str(payload.duplicate_field_key or "display_name").strip() or "display_name"
        existing_by_value: dict[str, dict] = {}
        for item in list(lister() or []):
            values = {"display_name": item.get("display_name"), "login": item.get("login"), "mail": item.get("email"), "status": item.get("status")}
            key = _normalize_custom_service_duplicate_value(duplicate_field_key, values.get(duplicate_field_key))
            if key and key not in existing_by_value:
                existing_by_value[key] = item
        created = updated = skipped = 0
        for row in rows:
            values = {str(key): str(value or "").strip() for key, value in dict(row.get("values") or {}).items()}
            row_label = f"Ligne {int(row.get('_row_index') or 0)}"
            if not values.get("display_name"):
                skipped += 1
                issues.append(f"{row_label}: l'identite de l'Agent est obligatoire.")
                continue
            duplicate_value = _normalize_custom_service_duplicate_value(duplicate_field_key, values.get(duplicate_field_key))
            existing = existing_by_value.get(duplicate_value) if duplicate_value else None
            if existing and duplicate_policy == "skip":
                skipped += 1
                issues.append(f"{row_label}: doublon detecte selon « {duplicate_field_key} », ligne ignoree.")
                continue
            try:
                saver(values=values, record_id=str(existing.get("id") or "") if existing and duplicate_policy == "update" else "")
                if existing and duplicate_policy == "update":
                    updated += 1
                else:
                    created += 1
            except ValueError as exc:
                skipped += 1
                issues.append(f"{row_label}: {exc}")
        return CustomServiceRecordImportApplyResponse(processed=int(detected_rows), created=created, updated=updated, skipped=skipped, issues=issues)

    def _directory_services_page(
        api: ApiServices,
        *,
        limit: int = 500,
        record_id: str = "",
        export_all: bool = False,
    ) -> dict:
        normalized_record_id = str(record_id or "").strip()
        if normalized_record_id:
            entries = api.logs.list_sync_source_cache_entries_by_external_ids(
                source_kind="active_directory",
                target_kind="organizational_units",
                external_ids=[normalized_record_id],
            )
        else:
            entries = api.logs.list_sync_source_cache_entries(
                source_kind="active_directory",
                target_kind="organizational_units",
                limit=None if export_all else max(1, min(int(limit or 500), 5000)),
            )
        rows = []
        for entry in entries:
            payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
            # Services is the system projection of the principal directory;
            # secondary ADs stay isolated in their configured custom modules.
            if str(payload.get("__sync_source_id") or "primary").strip() != "primary":
                continue
            if not _is_business_active_directory_ou_entry(payload):
                continue
            if bool(getattr(api.logs, "is_directory_service_suppressed", lambda **_kwargs: False)(record_id=str(entry.get("external_id") or entry.get("id") or ""))):
                continue
            label = str(entry.get("display_label") or "")
            path_parts = _directory_service_path_parts(
                _directory_payload_value(payload, "distinguishedName", "dn"),
            )
            rows.append(
                {
                    "id": str(entry.get("external_id") or entry.get("id") or ""),
                    "label": label,
                    "path_parts": path_parts,
                    "path_label": _directory_service_path_label(path_parts, label),
                    "code": _directory_payload_value(payload, "ou", "name", "cn"),
                    "description": _directory_payload_value(payload, "description"),
                    "manager": _directory_payload_value(payload, "managedBy"),
                    "distinguished_name": _directory_payload_value(payload, "distinguishedName", "dn"),
                    "synced_at": str(entry.get("synced_at") or ""),
                    "source": "active_directory",
                    "is_manual": False,
                }
            )
        manual_lister = getattr(api.logs, "list_manual_organization_units", None)
        if callable(manual_lister):
            try:
                for manual in list(manual_lister() or []):
                    rows.append(
                        {
                            "id": str(manual.get("id") or ""),
                            "label": str(manual.get("name") or manual.get("code") or "Service"),
                            "path_parts": [],
                            "path_label": f"Manuel / {str(manual.get('name') or manual.get('code') or 'Service')}",
                            "code": str(manual.get("code") or ""),
                            "description": str(manual.get("description") or ""),
                            "manager": str(manual.get("manager") or ""),
                            "distinguished_name": str(manual.get("distinguished_name") or ""),
                            "synced_at": str(manual.get("updated_at") or ""),
                            "source": "manual",
                            "is_manual": True,
                        }
                    )
            except Exception:
                pass
        shared_path_prefix_length = _directory_shared_path_prefix_length([
            list(row.get("path_parts") or [])
            for row in rows
            if not bool(row.get("is_manual"))
        ])
        for row in rows:
            path_parts = list(row.pop("path_parts", []) or [])
            if path_parts and not bool(row.get("is_manual")):
                visible_parts = path_parts[shared_path_prefix_length:] or path_parts[-1:]
                row["path_label"] = _directory_service_path_label(visible_parts, str(row.get("label") or ""))
        relation_lister = getattr(api.logs, "list_custom_service_relations", None)
        batch_link_lister = getattr(api.logs, "list_custom_service_relation_links_for_record_ids", None)
        if not export_all and callable(relation_lister) and callable(batch_link_lister) and rows:
            try:
                agent_relation = next(
                    (
                        relation
                        for relation in list(relation_lister(service_code="services") or [])
                        if bool(relation.get("is_active", True))
                        and {
                            str(relation.get("source_service_code") or "").strip().lower(),
                            str(relation.get("target_service_code") or "").strip().lower(),
                        } == {"services", "utilisateurs"}
                    ),
                    None,
                )
                if agent_relation:
                    links_by_service = batch_link_lister(
                        service_code="services",
                        record_ids=[str(row.get("id") or "") for row in rows],
                        relation_id=int(agent_relation.get("id") or 0),
                    )
                    for row in rows:
                        links = list(links_by_service.get(str(row.get("id") or ""), []) or [])
                        row["linked_agents"] = ", ".join(
                            label for label in (
                                _directory_record_primary_label(link.get("linked_record") if isinstance(link, dict) else {})
                                for link in links
                            ) if label
                        )
                        row["linked_agent_ids"] = [
                            str((link.get("linked_record") or {}).get("id") or "").strip()
                            for link in links
                            if isinstance(link, dict) and str((link.get("linked_record") or {}).get("id") or "").strip()
                        ]
            except Exception:
                pass
        return {"items": rows, "total": len(rows)}

    @app.get("/directory/services")
    def list_directory_services(
        limit: int = 500,
        record_id: str = "",
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_services", "read")),
    ) -> dict:
        return _directory_services_page(limit=limit, record_id=record_id, api=api, export_all=limit == 0)

    @app.get("/directory/services/export")
    def export_directory_services(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_services", "export")),
    ) -> StreamingResponse:
        rows = _directory_services_page(api=api, export_all=True)["items"]
        return _directory_csv_response(
            rows,
            columns=(
                ("name", "Nom", "label"),
                ("path_label", "Chemin", "path_label"),
                ("source", "Source", "source"),
            ),
            filename="directory_services.csv",
        )

    @app.delete("/directory/services/{record_id}", response_model=MessageResponse)
    def suppress_directory_service(record_id: str, force: bool = False, api: ApiServices = Depends(get_services), _session=Depends(require_module_permission("directory_services", "delete"))) -> MessageResponse:
        if not force:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cette action retire les relations ITOPS. Confirmez la suppression forcee.")
        suppressor = getattr(api.logs, "suppress_directory_service", None)
        if not callable(suppressor):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Suppression locale des Services indisponible.")
        try:
            outcome = suppressor(record_id=str(record_id or ""), reason="Suppression forcee depuis ITOPS")
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return MessageResponse(message=f"Service retire localement ; {int((outcome or {}).get('removed_links') or 0)} relation(s) supprimee(s).")

    @app.post("/directory/services/manual")
    def create_manual_directory_service(
        payload: CustomServiceRecordUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_services", "create")),
    ) -> dict:
        saver = getattr(api.logs, "save_manual_organization_unit", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des Services indisponible.")
        values = {str(key or "").strip(): str(value or "").strip() for key, value in dict(payload.values or {}).items()}
        if not values.get("name"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le nom du Service est obligatoire.")
        try:
            return saver(values=values)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Creation du Service impossible: {exc}") from exc

    @app.put("/directory/services/manual/{record_id}")
    def update_manual_directory_service(
        record_id: str,
        payload: CustomServiceRecordUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_module_permission("directory_services", "update")),
    ) -> dict:
        lister = getattr(api.logs, "get_manual_organization_unit", None)
        saver = getattr(api.logs, "save_manual_organization_unit", None)
        if not callable(lister) or not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Gestion des Services indisponible.")
        existing = lister(record_id=str(record_id or ""))
        if existing is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service manuel introuvable.")
        values = {
            "name": str(existing.get("name") or ""),
            "code": str(existing.get("code") or ""),
            "description": str(existing.get("description") or ""),
            "manager": str(existing.get("manager") or ""),
            **{str(key or "").strip(): str(value or "").strip() for key, value in dict(payload.values or {}).items()},
        }
        if not values.get("name"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le nom du Service est obligatoire.")
        try:
            return saver(values=values, record_id=str(record_id or ""))
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Mise a jour du Service impossible: {exc}") from exc


def _register_settings_routes(app: FastAPI, get_services, require_session, require_admin_module) -> None:
    @app.get("/user-preferences/interface/{preference_key}")
    def get_user_interface_preference(preference_key: str, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> dict:
        getter = getattr(api.logs, "get_user_interface_preference", None)
        if not callable(getter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Preferences interface indisponibles.")
        return getter(subject=str(session.subject or ""), preference_key=preference_key)

    @app.put("/user-preferences/interface/{preference_key}")
    def update_user_interface_preference(preference_key: str, payload: dict, api: ApiServices = Depends(get_services), session=Depends(require_session)) -> dict:
        saver = getattr(api.logs, "save_user_interface_preference", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Preferences interface indisponibles.")
        return saver(subject=str(session.subject or ""), preference_key=preference_key, payload=payload)

    @app.get("/user-preferences/treeviews/{view_key}", response_model=TreeViewPreferencesResponse)
    def get_user_treeview_preferences(
        view_key: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> TreeViewPreferencesResponse:
        normalized_key = str(view_key or "").strip()
        if not normalized_key or len(normalized_key) > 255:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Vue treeview invalide.")
        getter = getattr(api.logs, "get_user_treeview_preferences", None)
        if not callable(getter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Preferences treeview indisponibles.")
        payload = getter(subject=str(session.subject or ""), view_key=normalized_key)
        return TreeViewPreferencesResponse(
            view_key=normalized_key,
            column_order=list(payload.get("column_order") or []),
            hidden_columns=list(payload.get("hidden_columns") or []),
            has_preference=bool(payload),
        )

    @app.put("/user-preferences/treeviews/{view_key}", response_model=TreeViewPreferencesResponse)
    def update_user_treeview_preferences(
        view_key: str,
        payload: TreeViewPreferencesUpdateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> TreeViewPreferencesResponse:
        normalized_key = str(view_key or "").strip()
        if not normalized_key or len(normalized_key) > 255:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Vue treeview invalide.")
        saver = getattr(api.logs, "save_user_treeview_preferences", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Preferences treeview indisponibles.")
        saved = saver(
            subject=str(session.subject or ""),
            view_key=normalized_key,
            column_order=list(payload.column_order or []),
            hidden_columns=list(payload.hidden_columns or []),
        )
        return TreeViewPreferencesResponse(
            view_key=normalized_key,
            column_order=list(saved.get("column_order") or []),
            hidden_columns=list(saved.get("hidden_columns") or []),
            has_preference=True,
        )

    @app.get("/dashboard-preferences/{scope}", response_model=DashboardPreferencesResponse)
    def get_dashboard_preferences(
        scope: str,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DashboardPreferencesResponse:
        lister = getattr(api.logs, "get_user_dashboard_preferences", None)
        if not callable(lister):
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail="Preferences dashboard indisponibles sans stockage relationnel.",
            )
        normalized_scope = _normalize_dashboard_scope(scope)
        payload = lister(subject=str(session.subject or ""), scope=normalized_scope)
        return DashboardPreferencesResponse(scope=normalized_scope, **payload)

    @app.put("/dashboard-preferences/{scope}", response_model=DashboardPreferencesResponse)
    def update_dashboard_preferences(
        scope: str,
        payload: DashboardPreferencesUpdateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> DashboardPreferencesResponse:
        saver = getattr(api.logs, "save_user_dashboard_preferences", None)
        if not callable(saver):
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail="Preferences dashboard indisponibles sans stockage relationnel.",
            )
        normalized_scope = _normalize_dashboard_scope(scope)
        saved = saver(
            subject=str(session.subject or ""),
            scope=normalized_scope,
            cards_order=_normalize_dashboard_card_ids(payload.cards_order),
            hidden_cards=_normalize_dashboard_card_ids(payload.hidden_cards),
            pinned_cards=_normalize_dashboard_card_ids(payload.pinned_cards),
            layout_mode=str(payload.layout_mode or "grid"),
            sidebar_display_mode=str(payload.sidebar_display_mode or "cards"),
            tiles_collapsed=bool(payload.tiles_collapsed),
        )
        return DashboardPreferencesResponse(scope=normalized_scope, **saved)

    @app.get("/settings", response_model=SettingsResponse)
    def get_settings(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> SettingsResponse:
        payload = _serialize_settings(api.settings_service.get())
        payload["version_token"] = _settings_version_token(payload)
        return SettingsResponse(**payload)

    @app.put("/settings", response_model=SettingsResponse)
    def update_settings(
        payload: SettingsUpdateRequest,
        api: ApiServices = Depends(get_services),
        session=Depends(require_admin_module),
    ) -> SettingsResponse:
        current_settings = api.settings_service.get()
        current_payload = _serialize_settings(current_settings)
        _assert_version_token(
            expected=_settings_version_token(current_payload),
            received=str(payload.version_token or ""),
            resource_label="Parametres",
        )
        payload_data = payload.model_dump()
        payload_data.pop("version_token", None)
        for field in ("provider_cc", "sent_copy_enabled", "sent_copy_imap_host", "sent_copy_imap_port", "sent_copy_folder"):
            if field not in payload.model_fields_set:
                payload_data[field] = getattr(current_settings, field)
        if payload_data["sent_copy_enabled"]:
            for field in ("sent_copy_imap_host", "sent_copy_folder"):
                value = str(payload_data[field] or "").strip()
                if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
                    raise HTTPException(status_code=422, detail="Serveur IMAP et dossier des éléments envoyés valides obligatoires.")
                payload_data[field] = value
            if not str(payload_data.get("user") or "").strip() or not (str(payload_data.get("smtp_password") or "").strip() or current_settings.password):
                raise HTTPException(status_code=422, detail="La copie IMAP utilise l'identifiant et le mot de passe du compte SMTP.")
        payload_data["provider_recipient"] = str(payload_data.get("provider_recipient") or "").strip()
        if payload_data["provider_recipient"]:
            try:
                payload_data["provider_recipient"] = normalize_email_address(str(payload_data["provider_recipient"]))
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Adresse du prestataire invalide.") from exc
        for field in ("internal_sender_address", "provider_sender_address"):
            value = str(payload_data.get(field) or "").strip()
            if value:
                try:
                    value = normalize_email_address(value)
                except ValueError as exc:
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Adresse d'expedition invalide.") from exc
            payload_data[field] = value
        for field in ("internal_sender_name", "provider_sender_name"):
            value = str(payload_data.get(field) or "").strip()
            if len(value) > 120 or any(char in value for char in "\r\n"):
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Nom d'expediteur invalide.")
            payload_data[field] = value
        smtp_password = str(payload_data.pop("smtp_password", "") or "")
        config_smb_password = str(payload_data.pop("config_smb_password", "") or "")
        active_directory_bind_password = str(payload_data.pop("active_directory_bind_password", "") or "")
        reverse_proxy = _normalize_reverse_proxy_type(payload_data.get("web_server_reverse_proxy_type"))
        public_url = str(payload_data.get("web_server_public_url", "") or "").strip()
        if reverse_proxy != "aucun" and not public_url:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="URL publique obligatoire quand un reverse proxy est active.",
            )
        payload_data["web_server_reverse_proxy_type"] = reverse_proxy
        payload_data["web_server_use_public_url"] = reverse_proxy != "aucun"
        payload_data["web_server_public_url"] = public_url
        payload_data["web_server_port"] = max(1, int(payload_data.get("web_server_port", 8000) or 8000))
        web_runtime_changed = _web_server_runtime_changed(
            current_settings=current_settings,
            next_payload=payload_data,
            reverse_proxy=reverse_proxy,
            public_url=public_url,
        )
        payload_data["web_session_ttl_seconds"] = max(300, int(payload_data.get("web_session_ttl_seconds", 900) or 900))
        if web_runtime_changed and str(getattr(session, "subject", "") or "").strip().lower() != "sa":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Seul le compte sa peut modifier les parametres du serveur web.")
        if web_runtime_changed and _reverse_proxy_runtime_changed(
            current_settings=current_settings,
            reverse_proxy=reverse_proxy,
            public_url=public_url,
            upstream_port=int(payload_data["web_server_port"]),
        ):
            resolved_public_url = _sync_reverse_proxy_runtime(
                reverse_proxy=reverse_proxy,
                public_url=public_url,
                upstream_port=int(payload_data["web_server_port"]),
            )
        else:
            resolved_public_url = public_url
        payload_data["web_server_public_url"] = str(resolved_public_url or "").strip() or public_url
        if not str(payload_data.get("active_directory_ca_certificate_file_id") or "").strip():
            payload_data["active_directory_ca_certificate_file_id"] = current_settings.active_directory_ca_certificate_file_id
        if not str(payload_data.get("active_directory_ca_certificate_path") or "").strip():
            payload_data["active_directory_ca_certificate_path"] = current_settings.active_directory_ca_certificate_path
        settings = NotificationSettings(**payload_data)
        settings.password = smtp_password if smtp_password.strip() else current_settings.password
        settings.github_token = current_settings.github_token
        settings.config_smb_password = config_smb_password if config_smb_password.strip() else current_settings.config_smb_password
        settings.active_directory_bind_password = active_directory_bind_password if active_directory_bind_password else current_settings.active_directory_bind_password
        api.settings_service.save(settings)
        api.monitoring.apply_notification_settings(settings)
        api.auth.set_session_ttl_seconds(settings.web_session_ttl_seconds)
        if web_runtime_changed:
            save_hebergement_web_config(
                HebergementWebConfig(
                    hote_ecoute=str(settings.web_server_host or "0.0.0.0").strip() or "0.0.0.0",
                    port_ecoute=max(1, int(settings.web_server_port or 8000)),
                    demarrage_auto_service=bool(settings.web_server_autostart),
                    utiliser_url_publique_reverse_proxy=bool(settings.web_server_use_public_url),
                    url_publique=str(settings.web_server_public_url or "").strip(),
                    reverse_proxy_actif=reverse_proxy != "aucun",
                    reverse_proxy_type=reverse_proxy,
                )
            )
        updated_payload = _serialize_settings(api.settings_service.get())
        updated_payload["version_token"] = _settings_version_token(updated_payload)
        return SettingsResponse(**updated_payload)

    @app.post("/settings/active-directory/test", response_model=MessageResponse)
    def test_active_directory_settings(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> MessageResponse:
        try:
            message = ActiveDirectorySyncEngine().test_connection(api.settings_service.get())
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Test Active Directory echoue: {exc}") from exc
        return MessageResponse(message=message)

    @app.get("/settings/active-directory/sources", response_model=ActiveDirectorySourceListResponse)
    def list_active_directory_sources(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectorySourceListResponse:
        sources = []
        secrets = _secrets_store()
        for source in _active_directory_sources(api.settings_service.get()):
            sources.append(ActiveDirectorySource(**{
                **source,
                "has_password": bool(secrets.get_password(_active_directory_source_secret_account(source["id"]))),
                "last_sync_at": str(source.get("last_sync_at") or ""),
            }))
        primary_last_sync_at = str(getattr(api.settings_service.get(), "active_directory_primary_last_sync_at", "") or "")
        return ActiveDirectorySourceListResponse(sources=sources, primary_last_sync_at=primary_last_sync_at)

    @app.post("/settings/active-directory/sources", response_model=ActiveDirectorySource)
    def save_active_directory_source(
        payload: ActiveDirectorySourceUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectorySource:
        source_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(payload.id or ""))[:64] or uuid.uuid4().hex
        if not str(payload.label or "").strip():
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le nom de l'annuaire est requis.")
        source = {
            "id": source_id, "label": str(payload.label).strip(), "host": str(payload.host or "").strip(),
            "dns_servers": [str(value).strip() for value in list(payload.dns_servers or []) if str(value).strip()],
            "port": max(1, min(65535, int(payload.port or 636))), "use_ssl": bool(payload.use_ssl),
            "validate_certificates": bool(payload.validate_certificates), "ca_certificate_path": str(payload.ca_certificate_path or "").strip(),
            "bind_username": str(payload.bind_username or "").strip(), "base_dn": str(payload.base_dn or "").strip(),
            "user_filter": str(payload.user_filter or ActiveDirectorySyncEngine.DEFAULT_USER_FILTER).strip(),
            "sync_interval_seconds": max(60, int(payload.sync_interval_seconds or 3600)),
            "sync_email_accounts": bool(payload.sync_email_accounts), "is_active": bool(payload.is_active),
        }
        current = api.settings_service.get()
        sources = _active_directory_sources(current)
        replaced = False
        for index, existing in enumerate(sources):
            if existing["id"] == source_id:
                source["last_sync_at"] = str(existing.get("last_sync_at") or "")
                sources[index] = source
                replaced = True
                break
        if not replaced:
            sources.append(source)
        api.settings_service.save(NotificationSettings(**{
            **current.__dict__, "active_directory_sources_json": json.dumps(sources, ensure_ascii=False),
        }))
        if str(payload.password or ""):
            _secrets_store().set_or_delete_password(_active_directory_source_secret_account(source_id), str(payload.password))
        return ActiveDirectorySource(**{**source, "has_password": bool(_secrets_store().get_password(_active_directory_source_secret_account(source_id)))})

    @app.post("/settings/active-directory/sources/{source_id}/test", response_model=MessageResponse)
    def test_active_directory_source(
        source_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> MessageResponse:
        source = next((item for item in _active_directory_sources(api.settings_service.get()) if item["id"] == source_id), None)
        if not source:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annuaire introuvable.")
        try:
            return MessageResponse(message=ActiveDirectorySyncEngine().test_connection(_active_directory_source_settings(api.settings_service.get(), source)))
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Test de l'annuaire « {source['label']} » echoue: {exc}") from exc

    @app.post("/settings/active-directory/sources/{source_id}/initialize-modules", response_model=MessageResponse)
    def initialize_active_directory_source_modules(source_id: str, payload: dict | None = None, api: ApiServices = Depends(get_services), _session=Depends(require_admin_module)) -> MessageResponse:
        source = next((item for item in _active_directory_sources(api.settings_service.get()) if item["id"] == source_id), None)
        if not source:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annuaire introuvable.")
        payload = dict(payload or {})
        # Generic OU hierarchy settings supplied by the creation wizard.
        ou_hierarchy_options = {
            key: payload[key]
            for key in ("ou_root_dn", "ou_max_depth", "excluded_ou_names", "excluded_ou_dns", "dn_ou_field_mappings", "relation_source_module", "relation_user_dn_field")
            if key in payload
        }
        label = str(source.get("label") or source_id).strip()
        ou_module_label = str(payload.get("ou_module_label") or f"OU AD — {label}").strip()
        slug = re.sub(r"[^a-z0-9]+", "_", unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode("ascii").lower()).strip("_") or source_id[:12]
        users_code, ous_code = f"ad_{slug}_utilisateurs", f"ad_{slug}_ou"
        saver, profile_saver, relation_saver = (getattr(api.logs, name, None) for name in ("save_custom_service", "save_sync_source_profile", "save_custom_service_relation"))
        if not all(callable(item) for item in (saver, profile_saver, relation_saver)):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Initialisation AD indisponible.")
        association_id = f"active-directory:{source_id}"
        saver(code=users_code, label=f"Utilisateurs AD — {label}", is_active=True, credentials_enabled=False, child_enabled=False, child_label="Elements lies", sort_order=100, treeview_config=json.dumps({"directory_association":{"id":association_id,"source_id":source_id,"role":"people","label":label}}, ensure_ascii=False), fields=[{"field_key":"nom_complet","label":"Nom complet","field_kind":"text","show_in_list":True,"searchable":True},{"field_key":"compte","label":"Compte","field_kind":"text","show_in_list":True,"searchable":True},{"field_key":"email","label":"Email","field_kind":"email","show_in_list":True,"searchable":True},{"field_key":"ou_chemin_ad_dn","label":"OU / chemin AD (DN)","field_kind":"text","show_in_list":False,"searchable":True}])
        saver(code=ous_code, label=ou_module_label, is_active=True, credentials_enabled=False, child_enabled=False, child_label="Elements lies", sort_order=101, treeview_config=json.dumps({"directory_association":{"id":association_id,"source_id":source_id,"role":"organization","label":label}}, ensure_ascii=False), fields=[{"field_key":"nom","label":"Nom de l'OU","field_kind":"text","show_in_list":True,"searchable":True},{"field_key":"ou_ad_dn","label":"OU / chemin AD (DN)","field_kind":"text","show_in_list":False,"searchable":True,"unique_value":True}])
        profile_saver(profile={"source_kind":"active_directory","code":f"{users_code}_sync","label":f"Configuration AD — Utilisateurs {label}","target_kind":"users","selected_attributes":["displayName","sAMAccountName","mail","distinguishedName"],"options":{"destination_module":f"service:{users_code}","source_ids":[source_id],"field_mappings":[{"attribute":"displayName","field_key":"nom_complet"},{"attribute":"sAMAccountName","field_key":"compte"},{"attribute":"mail","field_key":"email"},{"attribute":"distinguishedName","field_key":"ou_chemin_ad_dn"}]},"is_active":True})
        profile_saver(profile={"source_kind":"active_directory","code":f"{ous_code}_sync","label":f"Configuration AD — OU {label}","target_kind":"organizational_units","selected_attributes":["name","distinguishedName"],"options":{"destination_module":f"service:{ous_code}","source_ids":[source_id],"field_mappings":[{"attribute":"name","field_key":"nom"},{"attribute":"distinguishedName","field_key":"ou_ad_dn"}]},"is_active":True})
        relation_saver(source_service_code=users_code, relation={"target_service_code":ous_code,"verb":"appartient a","cardinality":"many_to_one","direction":"out","display_label":"OU Active Directory","is_active":True})
        return MessageResponse(message=f"Modules Active Directory crees : Utilisateurs AD — {label} et {ou_module_label}.")

    @app.post("/settings/active-directory/sources/{source_id}/create-ou-module", response_model=MessageResponse)
    def create_active_directory_ou_module(source_id: str, payload: dict, api: ApiServices = Depends(get_services), _session=Depends(require_admin_module)) -> MessageResponse:
        """Create a business OU module from a configurable AD hierarchy."""
        source_label = next((str(item.get("label") or source_id) for item in _active_directory_sources(api.settings_service.get()) if item["id"] == source_id), "")
        if not source_label:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Les modules personnalises AD doivent etre rattaches a un annuaire supplementaire.")
        source_module = str(payload.get("source_module_code") or "").strip().lower()
        module_code = str(payload.get("module_code") or "").strip().lower()
        module_label = str(payload.get("module_label") or "").strip()
        fields = [dict(row) for row in list(payload.get("fields") or []) if isinstance(row, dict)]
        if not source_module or not module_code or not module_label or not fields:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Nom, code, module utilisateurs et champs OU sont obligatoires.")
        saver, profile_saver, relation_saver = (getattr(api.logs, name, None) for name in ("save_custom_service", "save_sync_source_profile", "save_custom_service_relation"))
        if not all(callable(item) for item in (saver, profile_saver, relation_saver)) or not getattr(api.logs, "get_custom_service")(code=source_module):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Module utilisateurs introuvable ou creation indisponible.")
        dn_mappings = []
        schema = []
        for index, field in enumerate(fields):
            key = re.sub(r"[^a-z0-9_]+", "_", str(field.get("field_key") or "").lower()).strip("_") or f"ou_{index + 1}"
            level = max(0, min(50, int(field.get("dn_ou_level") or 0)))
            schema.append({**field, "field_key": key, "sort_order": (index + 1) * 10})
            dn_mappings.append({"field_key": key, "dn_ou_level": level})
        schema.append({"field_key":"ou_ad_dn", "label":"OU / chemin AD (DN)", "field_kind":"text", "show_in_list":False, "searchable":True, "unique_value":True, "sort_order":(len(schema) + 1) * 10})
        source_association = {"id": f"active-directory:{source_id}", "source_id": source_id, "role": "organization", "label": source_label}
        saver(code=module_code, label=module_label, is_active=True, credentials_enabled=False, child_enabled=False, child_label="Elements lies", sort_order=101, fields=schema, treeview_config=json.dumps({"directory_association": source_association}, ensure_ascii=False))
        options = _normalize_active_directory_profile_options(payload, "organizational_units")
        options.update({"destination_module": f"service:{module_code}", "source_ids": [source_id], "field_mappings": [{"attribute":"distinguishedName", "field_key":"ou_ad_dn"}], "dn_ou_field_mappings": dn_mappings, "relation_source_module": source_module, "relation_user_dn_field": str(payload.get("relation_user_dn_field") or "ou_chemin_ad_dn")})
        profile_saver(profile={"source_kind":"active_directory", "code":f"{module_code}_sync", "label":f"Configuration AD — {module_label}", "target_kind":"organizational_units", "selected_attributes":["name", "ou", "distinguishedName"], "options":options, "is_active":True})
        relation_saver(source_service_code=source_module, relation={"target_service_code":module_code, "verb":"appartient a", "cardinality":"many_to_one", "direction":"out", "display_label":module_label, "is_active":True})
        return MessageResponse(message=f"Module {module_label} et son mappage AD crees.")

    @app.delete("/settings/active-directory/sources/{source_id}", response_model=MessageResponse)
    def delete_active_directory_source(
        source_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> MessageResponse:
        current = api.settings_service.get()
        sources = _active_directory_sources(current)
        remaining = [source for source in sources if source["id"] != source_id]
        if len(remaining) == len(sources):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annuaire introuvable.")
        api.settings_service.save(NotificationSettings(**{
            **current.__dict__, "active_directory_sources_json": json.dumps(remaining, ensure_ascii=False),
        }))
        _secrets_store().delete_password(_active_directory_source_secret_account(source_id))
        return MessageResponse(message="Annuaire Active Directory retire. Les donnees deja synchronisees sont conservees jusqu'a la prochaine reinitialisation AD.")

    @app.post("/settings/active-directory/sync-now", response_model=MessageResponse)
    def run_active_directory_sync_now(
        payload: ActiveDirectorySyncNowRequest | None = None,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> MessageResponse:
        sync_mode = _normalize_active_directory_sync_now_mode((payload or ActiveDirectorySyncNowRequest()).mode)
        source_id = str((payload or ActiveDirectorySyncNowRequest()).source_id or "primary").strip() or "primary"
        is_secondary_source_sync = bool(source_id and source_id != "primary")
        source_label = "Annuaire principal" if source_id == "primary" else next(
            (str(source.get("label") or source_id) for source in _active_directory_sources(api.settings_service.get()) if source["id"] == source_id),
            source_id,
        )
        try:
            reset_summary = {}
            resetter = getattr(api.logs, "reset_active_directory_derived_data", None)
            # A button on a secondary directory must never reset data derived
            # from the primary directory.  Email links are ITops relations:
            # they must survive an AD outage or an empty LDAP response.  The
            # email synchronizer upserts confirmed links when it is enabled.
            if callable(resetter) and not is_secondary_source_sync:
                reset_summary = resetter(
                    delete_agent_service_links=True,
                    delete_agent_email_links=False,
                    delete_email_records=sync_mode == "reset_ad",
                    delete_cache_entries=sync_mode in {"force_rebuild", "reset_ad"},
                ) or {}
            user_count = _refresh_active_directory_cache_for_target(api, "users", source_id=source_id)
            ou_count = _refresh_active_directory_cache_for_target(api, "organizational_units", source_id=source_id)
            technical_account_count = 0
            technical_account_summary = {}
            if not is_secondary_source_sync and bool(getattr(api.settings_service.get(), "active_directory_sync_technical_accounts", True)):
                technical_account_count = _refresh_active_directory_cache_for_target(api, "technical_accounts", source_id="primary")
                technical_account_summary = _sync_active_directory_technical_accounts(api, source_id="primary")
            email_summary = {}
            if not is_secondary_source_sync and bool(getattr(api.settings_service.get(), "active_directory_sync_email_accounts", False)):
                email_syncer = getattr(api.logs, "sync_active_directory_email_accounts", None)
                if callable(email_syncer):
                    email_summary = email_syncer() or {}
            module_summary = _sync_active_directory_profile_consumers(api, source_id=source_id)
            _mark_active_directory_sources_synced(api.settings_service, source_id=source_id)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Synchronisation Active Directory echouee: {exc}",
            ) from exc
        return MessageResponse(
            message=(
                (f"Synchronisation « {source_label} » forcee: " if source_id else "Cache Active Directory mis a jour: ")
                + f"{user_count} utilisateur(s), {ou_count} OU/service(s), {technical_account_count} compte(s) technique(s). "
                + (
                    "Reconstruction forcee appliquee. "
                    if sync_mode == "force_rebuild"
                    else (
                        f"Donnees AD reinitialisees: {int(reset_summary.get('deleted_cache_entries') or 0)} entree(s) cache, "
                        f"{int(reset_summary.get('deleted_email_records') or 0)} compte(s) Email AD, "
                        f"{int(reset_summary.get('deleted_agent_service_links') or 0) + int(reset_summary.get('deleted_agent_email_links') or 0)} lien(s) AD. "
                        if sync_mode == "reset_ad"
                        else ""
                    )
                )
                + (
                    f"{int(email_summary.get('emails') or 0)} compte(s) Email synchronise(s), "
                    f"{int(email_summary.get('links') or 0)} lien(s) Agent/Email. "
                    if email_summary
                    else ""
                )
                + (
                    f"{int(technical_account_summary.get('created') or 0) + int(technical_account_summary.get('updated') or 0)} compte(s) technique(s) mis a jour. "
                    if technical_account_summary
                    else ""
                )
                + (
                    f"{int(module_summary.get('created') or 0) + int(module_summary.get('updated') or 0)} fiche(s) mise(s) a jour dans les modules mappes. "
                    if int(module_summary.get("profiles") or 0)
                    else ""
                )
                +
                "Les modules peuvent maintenant utiliser ce tampon local."
            )
        )

    @app.get("/settings/active-directory/certificate", response_model=ActiveDirectoryCertificateResponse)
    def get_active_directory_certificate(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectoryCertificateResponse:
        settings = api.settings_service.get()
        linked_file = api.linked_files.get_file(str(settings.active_directory_ca_certificate_file_id or ""))
        return ActiveDirectoryCertificateResponse(
            filename=str(linked_file.filename if linked_file else ""),
            imported=bool(linked_file and Path(linked_file.stored_path).is_file()),
        )

    @app.post("/settings/active-directory/certificate", response_model=ActiveDirectoryCertificateResponse)
    def import_active_directory_certificate(
        payload: ActiveDirectoryCertificateImportRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectoryCertificateResponse:
        raw_bytes = _decode_base64_payload(content_base64=payload.content_base64)
        try:
            pem = (
                raw_bytes.decode("ascii")
                if b"-----BEGIN CERTIFICATE-----" in raw_bytes
                else ssl.DER_cert_to_PEM_cert(raw_bytes)
            )
            ssl.create_default_context().load_verify_locations(cadata=pem)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Certificat CA invalide: {exc}") from exc
        previous = api.settings_service.get()
        stored = api.linked_files.store_bytes(
            owner_kind="sync_source",
            owner_id="active_directory",
            module_code="platform",
            category="active_directory_ca",
            filename=Path(str(payload.filename or "active-directory-ca.pem")).with_suffix(".pem").name,
            content=pem.encode("ascii"),
            detail="Certificat d'autorite pour la synchronisation Active Directory",
        )
        previous_id = str(previous.active_directory_ca_certificate_file_id or "")
        previous.active_directory_ca_certificate_file_id = stored.id
        previous.active_directory_ca_certificate_path = stored.stored_path
        api.settings_service.save(previous)
        if previous_id and previous_id != stored.id:
            api.linked_files.delete_file(previous_id, delete_physical_file=True)
        return ActiveDirectoryCertificateResponse(filename=stored.filename, imported=True)

    @app.get("/sync/active-directory/profiles", response_model=ActiveDirectorySyncProfileListResponse)
    def list_active_directory_sync_profiles(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectorySyncProfileListResponse:
        additional_source_ids = {str(source["id"]) for source in _active_directory_sources(api.settings_service.get())}
        profiles = [
            _active_directory_sync_profile_response(profile)
            for profile in api.logs.list_sync_source_profiles(source_kind="active_directory")
            if _is_additional_active_directory_profile(profile, additional_source_ids)
        ]
        custom_service_lister = getattr(api.logs, "list_custom_services", None)
        custom_services = list(custom_service_lister() or []) if callable(custom_service_lister) else []
        # Custom modules can consume users as well as organisational units.
        # Listing both choices prevents an OU mapping from being forced to
        # the historic Users AD target in the common profile editor.
        custom_service_targets = [
            {
                "code": f"service:{str(service.get('code') or '').strip().lower()}",
                "label": (
                    f"Module personnalise — {str(service.get('label') or service.get('code') or '')} "
                    f"({'Utilisateurs AD' if target_kind == 'users' else 'OU / services AD'})"
                ),
                "target_kind": target_kind,
                "fields": [
                    {
                        "field_key": str(field.get("field_key") or ""),
                        "label": str(field.get("label") or field.get("field_key") or ""),
                        "field_kind": str(field.get("field_kind") or "text"),
                        "options": str(field.get("options") or ""),
                    }
                    for field in list(service.get("fields") or []) if str(field.get("field_key") or "")
                ],
            }
            for service in custom_services
            for target_kind in ("users", "organizational_units")
        ]
        return ActiveDirectorySyncProfileListResponse(
            profiles=profiles,
            available_attributes=ACTIVE_DIRECTORY_SYNC_AVAILABLE_ATTRIBUTES,
            available_sources=[
                *[
                    {"id": str(source["id"]), "label": str(source["label"])}
                    for source in _active_directory_sources(api.settings_service.get())
                    if bool(source.get("is_active", True))
                ],
            ],
            available_targets=[
                *custom_service_targets,
            ],
        )

    @app.post("/sync/active-directory/profiles", response_model=ActiveDirectorySyncProfile)
    def save_active_directory_sync_profile(
        payload: ActiveDirectorySyncProfileUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectorySyncProfile:
        target_kind = _normalize_active_directory_sync_target_kind(payload.target_kind)
        normalized_options = _normalize_active_directory_profile_options(payload.options, target_kind)
        additional_source_ids = {str(source["id"]) for source in _active_directory_sources(api.settings_service.get())}
        selected_source_ids = _active_directory_profile_source_ids({"options": normalized_options})
        destination = str(normalized_options.get("destination_module") or "").strip().lower()
        if len(selected_source_ids) != 1 or not selected_source_ids.issubset(additional_source_ids):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Un profil de mappage doit etre rattache a un seul annuaire supplementaire configure.")
        if not destination.startswith("service:"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Un profil de mappage AD ne peut alimenter qu'un module personnalise.")
        existing = api.logs.get_sync_source_profile(profile_id=str(payload.id or "")) if str(payload.id or "").strip() else None
        if existing and not _is_additional_active_directory_profile(existing, additional_source_ids):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le profil de l'annuaire principal est gere par les modules systeme Agents et Services.")
        if existing:
            previous_options = dict(existing.get("options") or {})
            watched_options = ("destination_module", "source_ids", "field_mappings")
            previous_destination = str(previous_options.get("destination_module") or "").strip().lower()
            next_destination = str(normalized_options.get("destination_module") or "").strip().lower()
            mapping_changed = (
                _normalize_active_directory_sync_target_kind(str(existing.get("target_kind") or "users")) != target_kind
                or any(
                    json.dumps(previous_options.get(key, [] if key != "destination_module" else ""), sort_keys=True, ensure_ascii=False)
                    != json.dumps(normalized_options.get(key, [] if key != "destination_module" else ""), sort_keys=True, ensure_ascii=False)
                    for key in watched_options
                )
            )
            if mapping_changed and not bool(payload.confirm_impact):
                destination = str(previous_options.get("destination_module") or "").strip().lower()
                affected = 0
                if destination.startswith("service:"):
                    service_code = destination.removeprefix("service:")
                    affected = sum(
                        1 for row in api.logs.list_custom_service_records(service_code=service_code, include_trashed=True)
                        if str(row.get("sync_target_kind") or "") == f"profile:{str(existing.get('id') or '')}"
                    )
                elif destination in {"directory_agents", "directory_services"}:
                    cache_target = "users" if destination == "directory_agents" else "organizational_units"
                    affected = api.logs.count_sync_source_cache_entries(source_kind="active_directory", target_kind=cache_target)
                if affected:
                    destination_changed = previous_destination != next_destination
                    target_changed = _normalize_active_directory_sync_target_kind(str(existing.get("target_kind") or "users")) != target_kind
                    if destination_changed or target_changed:
                        raise HTTPException(
                            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=(f"Modification bloquee : {affected} fiche(s) ou entree(s) dependent deja de ce mappage. "
                                    "Changer le module cible ou le type d'objet AD est critique. Creez un nouveau mappage et migrez les donnees avant de desactiver celui-ci."),
                        )
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(f"Impact detecte : {affected} fiche(s) ou entree(s) sont deja alimentees par ce mappage. "
                                "Confirmez la modification pour l'appliquer lors de la prochaine synchronisation."),
                    )
        selected_attributes = [
            str(attribute or "").strip()
            for attribute in list(payload.selected_attributes or [])
            if str(attribute or "").strip()
        ]
        if not selected_attributes:
            selected_attributes = list(ACTIVE_DIRECTORY_SYNC_AVAILABLE_ATTRIBUTES[target_kind][:6])
        saved = api.logs.save_sync_source_profile(
            profile={
                "id": payload.id,
                "source_kind": "active_directory",
                "code": payload.code,
                "label": payload.label,
                "target_kind": target_kind,
                "search_base": payload.search_base,
                "search_filter": payload.search_filter or ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[target_kind],
                "selected_attributes": selected_attributes,
                "options": normalized_options,
                "is_active": payload.is_active,
            }
        )
        return _active_directory_sync_profile_response(saved)

    @app.delete("/sync/active-directory/profiles/{profile_id}", response_model=MessageResponse)
    def delete_active_directory_sync_profile(
        profile_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> MessageResponse:
        existing = api.logs.get_sync_source_profile(profile_id=profile_id)
        additional_source_ids = {str(source["id"]) for source in _active_directory_sources(api.settings_service.get())}
        if existing and not _is_additional_active_directory_profile(existing, additional_source_ids):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Le profil de l'annuaire principal est gere par les modules systeme Agents et Services.")
        if existing:
            options = dict(existing.get("options") or {})
            destination = str(options.get("destination_module") or "").strip().lower()
            affected = 0
            if destination.startswith("service:"):
                affected = sum(
                    1 for row in api.logs.list_custom_service_records(
                        service_code=destination.removeprefix("service:"), include_trashed=True,
                    )
                    if str(row.get("sync_target_kind") or "") == f"profile:{str(existing.get('id') or '')}"
                )
            elif destination in {"directory_agents", "directory_services"}:
                cache_target = "users" if destination == "directory_agents" else "organizational_units"
                affected = api.logs.count_sync_source_cache_entries(source_kind="active_directory", target_kind=cache_target)
            if affected:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(f"Suppression bloquee : {affected} fiche(s) ou entree(s) dependent de ce mappage. "
                            "Desactivez-le ou migrez les donnees vers un nouveau mappage avant de le supprimer."),
                )
        deleted = api.logs.delete_sync_source_profile(profile_id=profile_id)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profil de synchronisation introuvable.")
        return MessageResponse(message="Profil de synchronisation supprime.")

    @app.post("/sync/active-directory/profiles/{profile_id}/preview", response_model=ActiveDirectorySyncProfilePreviewResponse)
    def preview_active_directory_sync_profile(
        profile_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectorySyncProfilePreviewResponse:
        raw_profile = api.logs.get_sync_source_profile(profile_id=profile_id)
        if raw_profile is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profil de synchronisation introuvable.")
        additional_sources = _active_directory_sources(api.settings_service.get())
        additional_source_ids = {str(source["id"]) for source in additional_sources}
        if not _is_additional_active_directory_profile(raw_profile, additional_source_ids):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="La previsualisation de l'annuaire principal est reservee aux modules systeme.")
        profile = _active_directory_sync_profile_response(raw_profile)
        source_id = next(iter(_active_directory_profile_source_ids(profile)))
        source = next(item for item in additional_sources if str(item["id"]) == source_id)
        settings = _active_directory_source_settings(api.settings_service.get(), source)
        attributes = list(profile.selected_attributes or ACTIVE_DIRECTORY_SYNC_AVAILABLE_ATTRIBUTES[profile.target_kind][:6])
        fetch_attributes = _active_directory_fetch_attributes_for_profile(attributes, profile.target_kind)
        try:
            entries = ActiveDirectorySyncEngine().fetch_entries(
                settings,
                search_base=_active_directory_profile_search_base(profile, settings.active_directory_base_dn),
                search_filter=profile.search_filter or ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[profile.target_kind],
                attributes=fetch_attributes,
                limit=500,
            )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Preview Active Directory echoue: {exc}") from exc
        entries = _filter_active_directory_entries_for_profile(entries, profile, profile.target_kind)
        rows = [
            {attribute: _json_safe_ldap_value(_ldap_entry_attribute_value(row, attribute)) for attribute in attributes}
            for row in entries[:50]
        ]
        return ActiveDirectorySyncProfilePreviewResponse(
            profile=profile,
            attributes=attributes,
            rows=rows,
            total_preview_rows=len(rows),
        )

    @app.post("/sync/active-directory/preview", response_model=ActiveDirectorySyncProfilePreviewResponse)
    def preview_active_directory_sync_profile_draft(
        payload: ActiveDirectorySyncProfileUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectorySyncProfilePreviewResponse:
        target_kind = _normalize_active_directory_sync_target_kind(payload.target_kind)
        attributes = [
            str(attribute or "").strip()
            for attribute in list(payload.selected_attributes or [])
            if str(attribute or "").strip()
        ] or list(ACTIVE_DIRECTORY_SYNC_AVAILABLE_ATTRIBUTES[target_kind][:6])
        profile = ActiveDirectorySyncProfile(
            id="",
            source_kind="active_directory",
            code=str(payload.code or ""),
            label=str(payload.label or ""),
            target_kind=target_kind,
            search_base=str(payload.search_base or ""),
            search_filter=str(payload.search_filter or ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[target_kind]),
            selected_attributes=attributes,
            options=_normalize_active_directory_profile_options(payload.options, target_kind),
            is_active=payload.is_active,
        )
        additional_sources = _active_directory_sources(api.settings_service.get())
        additional_source_ids = {str(source["id"]) for source in additional_sources}
        if not _is_additional_active_directory_profile(profile, additional_source_ids):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choisissez un annuaire supplementaire pour previsualiser un mappage.")
        source_id = next(iter(_active_directory_profile_source_ids(profile)))
        source = next(item for item in additional_sources if str(item["id"]) == source_id)
        settings = _active_directory_source_settings(api.settings_service.get(), source)
        fetch_attributes = _active_directory_fetch_attributes_for_profile(attributes, target_kind)
        try:
            # A saved mapping already has a synchronised source.  Use that
            # local snapshot for examples: it is faster, avoids querying the
            # primary AD by mistake, and shows exactly what this module uses.
            selected_sources = {
                str(value).strip()
                for value in _active_directory_list_option(profile.options.get("source_ids", []))
                if str(value).strip()
            }
            cached_rows = api.logs.list_sync_source_cache_entries(
                source_kind="active_directory", target_kind=target_kind, limit=5000,
            )
            entries = [
                dict(row.get("payload") or {})
                for row in cached_rows
                if not selected_sources
                or str((row.get("payload") or {}).get("__sync_source_id") or "primary").strip() in selected_sources
            ]
            if not entries:
                entries = ActiveDirectorySyncEngine().fetch_entries(
                    settings,
                    search_base=_active_directory_profile_search_base(profile, settings.active_directory_base_dn),
                    search_filter=profile.search_filter or ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[target_kind],
                    attributes=fetch_attributes,
                    limit=500,
                )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Preview Active Directory echoue: {exc}") from exc
        entries = _filter_active_directory_entries_for_profile(entries, profile, target_kind)
        rows = [
            {attribute: _json_safe_ldap_value(_ldap_entry_attribute_value(row, attribute)) for attribute in attributes}
            for row in entries[:50]
        ]
        return ActiveDirectorySyncProfilePreviewResponse(
            profile=profile,
            attributes=attributes,
            rows=rows,
            total_preview_rows=len(rows),
        )

    @app.post("/sync/active-directory/cache/refresh", response_model=ActiveDirectoryCacheRefreshResponse)
    def refresh_active_directory_cache(
        payload: ActiveDirectoryCacheRefreshRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectoryCacheRefreshResponse:
        target_kind = _normalize_active_directory_sync_target_kind(payload.target_kind)
        try:
            count = _refresh_active_directory_cache_for_target(api, target_kind)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Refresh cache Active Directory echoue: {exc}") from exc
        return ActiveDirectoryCacheRefreshResponse(
            target_kind=target_kind,
            refreshed=count,
            message=f"Cache Active Directory mis a jour: {count} objet(s).",
        )

    @app.get("/sync/active-directory/cache/preview", response_model=ActiveDirectoryCachePreviewResponse)
    def preview_active_directory_cache(
        target_kind: str = Query("organizational_units"),
        limit: int = Query(200, ge=1, le=1000),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> ActiveDirectoryCachePreviewResponse:
        normalized_target = _normalize_active_directory_sync_target_kind(target_kind)
        entries = api.logs.list_sync_source_cache_entries(
            source_kind="active_directory",
            target_kind=normalized_target,
            limit=limit,
        )
        attributes = ACTIVE_DIRECTORY_CACHE_ATTRIBUTES[normalized_target]
        rows = [entry.get("payload") or {} for entry in entries]
        return ActiveDirectoryCachePreviewResponse(
            target_kind=normalized_target,
            attributes=attributes,
            rows=rows,
            total_rows=len(rows),
            synced_at=api.logs.latest_sync_source_cache_timestamp(
                source_kind="active_directory",
                target_kind=normalized_target,
            ),
        )

    @app.post("/settings/notifications/test", response_model=MessageResponse)
    def test_notification_settings(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> MessageResponse:
        settings = api.settings_service.get()
        recipients = [value.strip() for value in str(getattr(settings, "recipients", "") or "").split(",") if value.strip()]
        if not recipients and str(getattr(settings, "provider_recipient", "") or "").strip():
            try:
                recipients = [normalize_email_address(settings.provider_recipient)]
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Adresse du prestataire invalide.") from exc
        if not str(getattr(settings, "smtp_host", "") or "").strip() or not recipients:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Configurez SMTP et au moins un destinataire avant le test.")
        try:
            send_alert_email(
                subject="ITops - Test notification SMTP",
                body="Test SMTP valide depuis la configuration portail.",
                settings=settings,
                recipients=recipients,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Test SMTP echoue: {exc}",
            ) from exc
        return MessageResponse(message="Test SMTP envoye.")

    @app.get("/notifications/tasks", response_model=list[NotificationTaskResponse])
    def list_notification_tasks(
        status_filter: str = Query(default=""),
        limit: int = Query(default=500, ge=1, le=1000),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> list[NotificationTaskResponse]:
        lister = getattr(api.logs, "list_notification_tasks", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Taches notification indisponibles.")
        rows = lister(status_filter=str(status_filter or ""), limit=int(limit))
        return [NotificationTaskResponse(**dict(row or {})) for row in list(rows or [])]

    @app.get("/automations/executions", response_model=list[dict])
    def list_automation_executions(
        service_code: str = Query(default=""),
        record_id: str = Query(default=""),
        limit: int = Query(default=500, ge=1, le=2000),
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> list[dict]:
        lister = getattr(api.logs, "list_automation_execution_logs", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Journal des automatisations indisponible.")
        return list(lister(service_code=service_code, record_id=record_id, limit=limit) or [])

    @app.put("/notifications/tasks/{task_id}/status", response_model=NotificationTaskResponse)
    def update_notification_task_status(
        task_id: str,
        payload: NotificationTaskStatusUpdateRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> NotificationTaskResponse:
        updater = getattr(api.logs, "set_notification_task_status", None)
        if not callable(updater):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Taches notification indisponibles.")
        try:
            row = updater(task_id=str(task_id or ""), status=str(payload.status or ""))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tache notification introuvable.")
        return NotificationTaskResponse(**dict(row or {}))

    @app.post("/notifications/tasks/{task_id}/execute", response_model=NotificationTaskResponse)
    def execute_notification_task_now(
        task_id: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> NotificationTaskResponse:
        lister = getattr(api.logs, "list_notification_tasks", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Taches notification indisponibles.")
        task = next((dict(row or {}) for row in lister(limit=1000) if str((row or {}).get("id") or "") == str(task_id or "")), None)
        if not task:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tache notification introuvable.")
        try:
            row = _execute_notification_task(api, task)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except Exception as exc:
            log_with_timestamp(f"Execution manuelle tache notification {task_id}: {exc}", level="WARNING")
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Execution de la tache impossible: {exc}") from exc
        if not row:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="La tache a ete envoyee mais son statut n'a pas pu etre mis a jour.")
        return NotificationTaskResponse(**row)

    @app.put("/notifications/tasks/{task_id}", response_model=NotificationTaskResponse)
    def update_notification_task(
        task_id: str,
        payload: NotificationTaskUpdateRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> NotificationTaskResponse:
        updater = getattr(api.logs, "update_notification_task", None)
        if not callable(updater):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Modification des taches notification indisponible.")
        try:
            due_at = datetime.fromisoformat(str(payload.due_at or "").strip().replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M:%S")
            row = updater(task_id=str(task_id or ""), title=payload.title, message=payload.message, due_at=due_at)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        if not row:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Seule une tache a traiter peut etre modifiee.")
        return NotificationTaskResponse(**dict(row or {}))

    @app.get("/notifications/templates", response_model=list[NotificationTemplateResponse])
    def list_notification_templates(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> list[NotificationTemplateResponse]:
        lister = getattr(api.logs, "list_notification_templates", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Templates notification indisponibles.")
        return [NotificationTemplateResponse(**dict(row or {})) for row in list(lister(limit=1000) or [])]

    @app.get("/admin/database/feedback-notes/export")
    def download_feedback_notes_export(
        api: ApiServices = Depends(get_services),
        session=Depends(require_admin_module),
    ) -> Response:
        subject = str(getattr(session, "subject", "") or "").strip().lower()
        checker = getattr(api.logs, "subject_has_auth_role", None)
        if subject != "sa" and not (callable(checker) and checker(subject=subject, role_code="admin")):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Le role admin est requis pour cet export.")
        lister = getattr(api.logs, "list_shared_feedback_notes", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Carnet de retours indisponible.")
        payload = {
            "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "notes": list(lister(limit=1000) or []),
        }
        filename = f"itops-notes-utilisateur-{_backup_timestamp()}.json"
        return Response(
            content=json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/feedback-notes")
    def list_shared_feedback_notes(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_session),
    ) -> list[dict]:
        lister = getattr(api.logs, "list_shared_feedback_notes", None)
        if not callable(lister):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Carnet de retours indisponible.")
        return list(lister(limit=500) or [])

    @app.post("/feedback-notes", status_code=status.HTTP_201_CREATED)
    def create_shared_feedback_note(
        payload: dict,
        api: ApiServices = Depends(get_services),
        session=Depends(require_session),
    ) -> dict:
        saver = getattr(api.logs, "create_shared_feedback_note", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Carnet de retours indisponible.")
        try:
            return dict(saver(
                author=str(getattr(session, "label", "") or getattr(session, "subject", "Utilisateur")),
                category=str(payload.get("category") or "amelioration"),
                content=str(payload.get("content") or ""),
                context=str(payload.get("context") or ""),
                ui_theme=str(payload.get("ui_theme") or ""),
            ) or {})
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    @app.put("/feedback-notes/{note_id}")
    def update_shared_feedback_note(note_id: str, payload: dict, api: ApiServices = Depends(get_services), _session=Depends(require_session)) -> dict:
        updater = getattr(api.logs, "update_shared_feedback_note", None)
        if not callable(updater):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Carnet de retours indisponible.")
        try:
            row = updater(note_id=note_id, category=payload.get("category"), content=payload.get("content"), status=payload.get("status"))
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note introuvable.")
        return dict(row)

    @app.post("/feedback-notes/batch-delete")
    def delete_shared_feedback_notes(payload: dict, api: ApiServices = Depends(get_services), _session=Depends(require_session)) -> dict:
        deleter = getattr(api.logs, "delete_shared_feedback_notes", None)
        if not callable(deleter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Carnet de retours indisponible.")
        return {"deleted": int(deleter(note_ids=list(payload.get("note_ids") or [])))}

    @app.post("/notifications/templates", response_model=NotificationTemplateResponse)
    def create_notification_template(
        payload: NotificationTemplateUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> NotificationTemplateResponse:
        saver = getattr(api.logs, "save_notification_template", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Templates notification indisponibles.")
        try:
            row = saver(**payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return NotificationTemplateResponse(**dict(row or {}))

    @app.put("/notifications/templates/{template_code}", response_model=NotificationTemplateResponse)
    def update_notification_template(
        template_code: str,
        payload: NotificationTemplateUpsertRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> NotificationTemplateResponse:
        saver = getattr(api.logs, "save_notification_template", None)
        if not callable(saver):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Templates notification indisponibles.")
        data = payload.model_dump()
        for field in ("sender_address", "cc"):
            if field not in payload.model_fields_set:
                data.pop(field, None)
        data["code"] = str(template_code or data.get("code") or "").strip().lower()
        try:
            row = saver(**data)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        return NotificationTemplateResponse(**dict(row or {}))

    @app.delete("/notifications/templates/{template_code}", response_model=MessageResponse)
    def delete_notification_template(
        template_code: str,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> MessageResponse:
        deleter = getattr(api.logs, "delete_notification_template", None)
        if not callable(deleter):
            raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail="Templates notification indisponibles.")
        deleted = deleter(code=template_code)
        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template notification introuvable.")
        return MessageResponse(message="Template notification supprime.")

    @app.get("/settings/watermark/state", response_model=WatermarkStateResponse)
    def get_watermark_state(
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> WatermarkStateResponse:
        return _build_watermark_state_response(api.settings_service.get())

    @app.post("/settings/watermark/apply", response_model=WatermarkStateResponse)
    def apply_watermark(
        payload: WatermarkApplyRequest,
        api: ApiServices = Depends(get_services),
        _session=Depends(require_admin_module),
    ) -> WatermarkStateResponse:
        current_settings = api.settings_service.get()
        _apply_watermark_settings(current_settings, payload)
        api.settings_service.save(current_settings)
        return _build_watermark_state_response(api.settings_service.get())


def _serialize_settings(settings: NotificationSettings) -> dict:
    data = settings.__dict__.copy()
    data.pop("password", None)
    data.pop("github_token", None)
    data.pop("config_smb_password", None)
    data.pop("active_directory_bind_password", None)
    data.pop("active_directory_ca_certificate_path", None)
    return data


ACTIVE_DIRECTORY_SYNC_AVAILABLE_ATTRIBUTES: dict[str, list[str]] = {
    "users": [
        "objectGUID",
        "sAMAccountName",
        "userPrincipalName",
        "displayName",
        "givenName",
        "sn",
        "mail",
        "proxyAddresses",
        "otherMailbox",
        "telephoneNumber",
        "mobile",
        "title",
        "department",
        "company",
        "manager",
        "memberOf",
        "distinguishedName",
        "whenChanged",
        "userAccountControl",
    ],
    "organizational_units": [
        "ou",
        "name",
        "description",
        "distinguishedName",
        "managedBy",
        "whenChanged",
    ],
    "technical_accounts": [
        "objectGUID",
        "sAMAccountName",
        "userPrincipalName",
        "displayName",
        "description",
        "distinguishedName",
        "whenChanged",
        "userAccountControl",
    ],
}


ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS: dict[str, str] = {
    "users": "(&(objectCategory=person)(objectClass=user))",
    "organizational_units": "(objectClass=organizationalUnit)",
    "technical_accounts": "(&(objectCategory=person)(objectClass=user))",
}

TECHNICAL_ACCOUNTS_SERVICE_CODE = "technical_accounts"
TECHNICAL_ACCOUNTS_AD_OU_RDNS = ("OU=Comptes de service", "OU=Informatique")

LEGACY_ACTIVE_DIRECTORY_ACTIVE_USERS_FILTER = "(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))"


ACTIVE_DIRECTORY_CACHE_ATTRIBUTES: dict[str, list[str]] = {
    key: list(values)
    for key, values in ACTIVE_DIRECTORY_SYNC_AVAILABLE_ATTRIBUTES.items()
}


def _active_directory_source_secret_account(source_id: str) -> str:
    """Identifiant stable du secret Windows, sans jamais serialiser le mot de passe."""
    return f"__active_directory_source_{str(source_id or '').strip()}__"


def _active_directory_sources(settings: NotificationSettings) -> list[dict]:
    """Retourne les annuaires secondaires; l'annuaire historique reste la source principale."""
    try:
        raw_sources = json.loads(str(getattr(settings, "active_directory_sources_json", "[]") or "[]"))
    except (TypeError, ValueError):
        raw_sources = []
    sources: list[dict] = []
    for raw in raw_sources if isinstance(raw_sources, list) else []:
        if not isinstance(raw, dict):
            continue
        source_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(raw.get("id") or ""))[:64]
        if not source_id:
            continue
        sources.append({
            "id": source_id,
            "label": str(raw.get("label") or source_id).strip() or source_id,
            "host": str(raw.get("host") or "").strip(),
            "dns_servers": [
                str(value).strip() for value in (
                    raw.get("dns_servers") if isinstance(raw.get("dns_servers"), list)
                    else re.split(r"[;,\n]+", str(raw.get("dns_servers") or ""))
                ) if str(value).strip()
            ],
            "port": max(1, min(65535, int(raw.get("port") or 636))),
            "use_ssl": bool(raw.get("use_ssl", True)),
            "validate_certificates": bool(raw.get("validate_certificates", True)),
            "ca_certificate_path": str(raw.get("ca_certificate_path") or "").strip(),
            "bind_username": str(raw.get("bind_username") or "").strip(),
            "base_dn": str(raw.get("base_dn") or "").strip(),
            "user_filter": str(raw.get("user_filter") or ActiveDirectorySyncEngine.DEFAULT_USER_FILTER).strip(),
            "sync_interval_seconds": max(60, int(raw.get("sync_interval_seconds") or 3600)),
            "sync_email_accounts": bool(raw.get("sync_email_accounts", False)),
            "is_active": bool(raw.get("is_active", True)),
            "last_sync_at": str(raw.get("last_sync_at") or ""),
        })
    return sources


def _active_directory_source_settings(settings: NotificationSettings, source: dict) -> NotificationSettings:
    """Adapte une connexion additionnelle au connecteur LDAP historique."""
    source_id = str(source.get("id") or "").strip()
    return NotificationSettings(**{
        **settings.__dict__,
        "active_directory_host": source.get("host", ""),
        "active_directory_dns_servers": source.get("dns_servers", []),
        "active_directory_port": source.get("port", 636),
        "active_directory_use_ssl": source.get("use_ssl", True),
        "active_directory_validate_certificates": source.get("validate_certificates", True),
        "active_directory_ca_certificate_path": source.get("ca_certificate_path", ""),
        "active_directory_bind_username": source.get("bind_username", ""),
        "active_directory_bind_password": _secrets_store().get_password(_active_directory_source_secret_account(source_id)),
        "active_directory_base_dn": source.get("base_dn", ""),
        "active_directory_user_filter": source.get("user_filter", ActiveDirectorySyncEngine.DEFAULT_USER_FILTER),
    })


def _mark_active_directory_sources_synced(settings_service: SettingsService, *, source_id: str) -> None:
    current = settings_service.get()
    sources = _active_directory_sources(current)
    now = datetime.now(timezone.utc).isoformat()
    requested_source_id = str(source_id or "").strip()
    primary_updated = not requested_source_id or requested_source_id == "primary"
    changed = False
    for source in sources:
        if (source.get("is_active", True) or requested_source_id) and (not requested_source_id or source["id"] == requested_source_id):
            source["last_sync_at"] = now
            changed = True
    if changed or primary_updated:
        settings_service.save(NotificationSettings(**{
            **current.__dict__,
            "active_directory_primary_last_sync_at": now if primary_updated else str(getattr(current, "active_directory_primary_last_sync_at", "") or ""),
            "active_directory_sources_json": json.dumps(sources, ensure_ascii=False),
        }))


def _active_directory_profile_uses_source(profile: object, source_id: str) -> bool:
    """Return whether a profile belongs to an explicitly selected AD source.

    Historic profiles without ``source_ids`` belong to the principal directory.
    This prevents a manually requested principal sync from running an
    additional-directory profile through the principal LDAP connection.
    """
    source_ids = _active_directory_profile_source_ids(profile)
    normalized_source_id = str(source_id or "").strip()
    return not source_ids or normalized_source_id in source_ids


def _active_directory_profile_source_ids(profile: object) -> set[str]:
    """Return the explicit source ids of an AD mapping profile."""
    if isinstance(profile, dict):
        raw_options = profile.get("options") or {}
    else:
        # API profiles are schemas; storage and migration paths use mappings.
        raw_options = getattr(profile, "options", {}) or {}
    options = dict(raw_options) if isinstance(raw_options, dict) else {}
    return {
        str(value).strip()
        for value in _active_directory_list_option(options.get("source_ids", []))
        if str(value).strip()
    }


def _is_additional_active_directory_profile(profile: object, additional_source_ids: set[str]) -> bool:
    """Only explicitly selected additional directories may own custom profiles."""
    source_ids = _active_directory_profile_source_ids(profile)
    return len(source_ids) == 1 and source_ids.issubset(additional_source_ids)


def _active_directory_search_base_for_target(settings: NotificationSettings, target_kind: str) -> str:
    base_dn = str(getattr(settings, "active_directory_base_dn", "") or "").strip()
    if target_kind != "technical_accounts" or not base_dn:
        return base_dn
    configured_ou_dn = str(
        getattr(settings, "active_directory_technical_accounts_ou_dn", "") or ""
    ).strip().strip(",")
    relative_ou_dn = configured_ou_dn or ",".join(TECHNICAL_ACCOUNTS_AD_OU_RDNS)
    if relative_ou_dn.casefold().endswith(base_dn.casefold()) or re.search(r"(^|,)DC=", relative_ou_dn, flags=re.IGNORECASE):
        return relative_ou_dn
    return f"{relative_ou_dn},{base_dn}"


def _active_directory_search_filter_for_target(settings: NotificationSettings, target_kind: str) -> str:
    if target_kind == "users":
        return str(
            getattr(settings, "active_directory_user_filter", "") or ""
        ).strip() or ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[target_kind]
    if target_kind != "technical_accounts":
        return ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[target_kind]
    return str(
        getattr(settings, "active_directory_technical_accounts_filter", "") or ""
    ).strip() or ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[target_kind]


def _active_directory_entry_is_within_search_base(payload: dict, search_base: str) -> bool:
    """Defend a system import against entries left by an older or broader cache."""
    entry_dn = _active_directory_import_value_to_text(
        _ldap_entry_attribute_value(payload, "distinguishedName")
    ).strip().strip("[]'").strip().strip(",")
    normalized_base = str(search_base or "").strip().strip(",")
    if not entry_dn or not normalized_base:
        return False
    normalized_entry = re.sub(r"\s+", "", entry_dn).casefold()
    normalized_base = re.sub(r"\s+", "", normalized_base).casefold()
    return normalized_entry == normalized_base or normalized_entry.endswith("," + normalized_base)


def _is_active_directory_technical_account_entry(settings: NotificationSettings, payload: dict) -> bool:
    return bool(getattr(settings, "active_directory_sync_technical_accounts", True)) and _active_directory_entry_is_within_search_base(
        payload,
        _active_directory_search_base_for_target(settings, "technical_accounts"),
    )


def _redact_technical_accounts_diagnostic_value(value, *, key: str = ""):
    """Keep diagnostic exports useful without ever serializing a secret."""
    normalized_key = str(key or "").strip().lower()
    if any(token in normalized_key for token in ("password", "passwd", "secret", "token", "master_key")):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {
            str(item_key): _redact_technical_accounts_diagnostic_value(item_value, key=str(item_key))
            for item_key, item_value in value.items()
        }
    if isinstance(value, list):
        return [_redact_technical_accounts_diagnostic_value(item, key=key) for item in value]
    return value


def _build_technical_accounts_sync_diagnostic(api: ApiServices) -> dict:
    """Build the evidence needed to compare an AD technical-account sync between environments."""
    settings = api.settings_service.get()
    search_base = _active_directory_search_base_for_target(settings, "technical_accounts")
    search_filter = _active_directory_search_filter_for_target(settings, "technical_accounts")
    service = getattr(api.logs, "get_custom_service", lambda **_kwargs: None)(code=TECHNICAL_ACCOUNTS_SERVICE_CODE) or {}
    fields = list(service.get("fields") or []) if isinstance(service, dict) else []
    required_keys = {"ad_object_guid", "account_name", "display_name", "upn", "description", "status_ad", "ou_ad_dn", "last_changed"}
    available_keys = {str(field.get("field_key") or "").strip() for field in fields if isinstance(field, dict)}
    cache_lister = getattr(api.logs, "list_sync_source_cache_entries", None)
    cached_entries = list(cache_lister(
        source_kind="active_directory", target_kind="technical_accounts", limit=5000,
    ) or []) if callable(cache_lister) else []
    user_cache_entries = list(cache_lister(
        source_kind="active_directory", target_kind="users", limit=5000,
    ) or []) if callable(cache_lister) else []
    records_lister = getattr(api.logs, "list_custom_service_records", None)
    try:
        records = list(records_lister(
            service_code=TECHNICAL_ACCOUNTS_SERVICE_CODE, include_trashed=True,
        ) or []) if callable(records_lister) else []
    except TypeError:
        records = list(records_lister(service_code=TECHNICAL_ACCOUNTS_SERVICE_CODE) or []) if callable(records_lister) else []

    entry_diagnostics = []
    for entry in cached_entries:
        payload = dict(entry.get("payload") or {}) if isinstance(entry, dict) else {}
        external_id = str(entry.get("external_id") or "").strip()
        source_id = str(payload.get("__sync_source_id") or "primary").strip() or "primary"
        account_name = _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, "sAMAccountName"))
        in_scope = _active_directory_entry_is_within_search_base(payload, search_base)
        reasons = []
        if source_id != "primary":
            reasons.append("source_ad_secondaire")
        if not external_id:
            reasons.append("identifiant_ad_absent")
        if not in_scope:
            reasons.append("hors_ou_technique_configuree")
        if not account_name:
            reasons.append("login_ad_absent")
        entry_diagnostics.append({
            "external_id": external_id,
            "display_label": str(entry.get("display_label") or ""),
            "synced_at": str(entry.get("synced_at") or ""),
            "source_id": source_id,
            "account_name": account_name,
            "distinguished_name": _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, "distinguishedName")),
            "is_within_configured_ou": in_scope,
            "eligible_for_import": not reasons,
            "exclusion_reasons": reasons,
            "attributes": _redact_technical_accounts_diagnostic_value(payload),
        })
    sanitized_records = []
    for record in records:
        payload = dict(record or {})
        values, _legacy_password = _strip_custom_service_credential_password(dict(payload.get("values") or {}))
        payload["values"] = _redact_technical_accounts_diagnostic_value(values)
        sanitized_records.append(payload)

    # This same diagnostic is used when a production cache appears to contain
    # only one AD source.  Keep it aggregate-only: it proves the cache routing
    # and relation state without exporting every employee identity.
    users_by_source: dict[str, dict[str, object]] = {}
    for entry in user_cache_entries:
        payload = dict(entry.get("payload") or {}) if isinstance(entry, dict) else {}
        source_id = str(payload.get("__sync_source_id") or "primary").strip() or "primary"
        source_summary = users_by_source.setdefault(source_id, {
            "entry_count": 0,
            "active_count": 0,
            "disabled_count": 0,
            "excluded_as_technical_count": 0,
            "domain_suffixes": set(),
            "sample_distinguished_names": [],
        })
        source_summary["entry_count"] = int(source_summary["entry_count"]) + 1
        if _directory_agent_status(payload) == "Actif":
            source_summary["active_count"] = int(source_summary["active_count"]) + 1
        else:
            source_summary["disabled_count"] = int(source_summary["disabled_count"]) + 1
        if _is_active_directory_technical_account_entry(settings, payload):
            source_summary["excluded_as_technical_count"] = int(source_summary["excluded_as_technical_count"]) + 1
        distinguished_name = _active_directory_entry_dn(payload)
        domain_suffix = ",".join(part for part in _directory_dn_parts(distinguished_name) if part.upper().startswith("DC="))
        if domain_suffix:
            source_summary["domain_suffixes"].add(domain_suffix)
        samples = source_summary["sample_distinguished_names"]
        if distinguished_name and len(samples) < 5:
            samples.append(distinguished_name)
    agent_sources = {
        source_id: {
            **summary,
            "domain_suffixes": sorted(summary["domain_suffixes"]),
        }
        for source_id, summary in sorted(users_by_source.items())
    }
    relation_lister = getattr(api.logs, "list_custom_service_relations", None)
    link_lister = getattr(api.logs, "list_custom_service_relation_link_graph", None)
    agent_relation_counts: dict[str, int] = {}
    if callable(relation_lister) and callable(link_lister):
        relations = {
            int(item.get("id") or 0): item
            for item in list(relation_lister(service_code="utilisateurs") or [])
            if str(item.get("source_service_code") or "").strip().lower() == "utilisateurs"
        }
        for link in list(link_lister() or []):
            relation = relations.get(int(link.get("relation_id") or 0))
            if relation:
                target = str(relation.get("target_service_code") or "").strip().lower() or "inconnu"
                agent_relation_counts[target] = agent_relation_counts.get(target, 0) + 1

    return {
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "application_version": APP_VERSION,
        "purpose": "Diagnostic de la synchronisation Active Directory des comptes techniques. Aucun mot de passe ou secret n'est exporte.",
        "active_directory_configuration": {
            "enabled": bool(getattr(settings, "active_directory_enabled", False)),
            "host": str(getattr(settings, "active_directory_host", "") or ""),
            "port": int(getattr(settings, "active_directory_port", 0) or 0),
            "use_ssl": bool(getattr(settings, "active_directory_use_ssl", False)),
            "validate_certificates": bool(getattr(settings, "active_directory_validate_certificates", False)),
            "bind_username": str(getattr(settings, "active_directory_bind_username", "") or ""),
            "bind_password_configured": bool(getattr(settings, "active_directory_bind_password", "")),
            "base_dn": str(getattr(settings, "active_directory_base_dn", "") or ""),
            "technical_accounts_enabled": bool(getattr(settings, "active_directory_sync_technical_accounts", True)),
            "technical_accounts_ou_dn": str(getattr(settings, "active_directory_technical_accounts_ou_dn", "") or ""),
            "technical_accounts_filter": str(getattr(settings, "active_directory_technical_accounts_filter", "") or ""),
            "resolved_search_base": search_base,
            "resolved_search_filter": search_filter,
            "last_primary_sync_at": str(getattr(settings, "active_directory_primary_last_sync_at", "") or ""),
        },
        "technical_accounts_module": {
            "exists": bool(service),
            "service": _redact_technical_accounts_diagnostic_value(service),
            "required_fields_present": required_keys.issubset(available_keys),
            "missing_required_fields": sorted(required_keys - available_keys),
            "records": sanitized_records,
            "record_count": len(records),
        },
        "technical_accounts_cache": {
            "entry_count": len(cached_entries),
            "eligible_entry_count": sum(1 for entry in entry_diagnostics if entry["eligible_for_import"]),
            "entries": entry_diagnostics,
        },
        "agents_cache": {
            "entry_count": len(user_cache_entries),
            "sources": agent_sources,
            "agent_relation_link_counts": agent_relation_counts,
        },
    }


def _refresh_active_directory_cache_for_target(api: ApiServices, target_kind: str, *, source_id: str = "") -> int:
    normalized_target = _normalize_active_directory_sync_target_kind(target_kind)
    settings = api.settings_service.get()
    # The historic directory is always the default.  Additional directories
    # are refreshed only when they are explicitly selected.
    requested_source_id = str(source_id or "primary").strip() or "primary"
    secondary_sources = _active_directory_sources(settings)
    selected_secondary = [source for source in secondary_sources if source["id"] == requested_source_id]
    if requested_source_id and requested_source_id != "primary" and not selected_secondary:
        raise ValueError("Synchronisation Active Directory introuvable.")
    retained_entries: list[dict] = []
    if selected_secondary or requested_source_id == "primary":
        retained_entries = [
            dict(entry.get("payload") or {})
            for entry in api.logs.list_sync_source_cache_entries(source_kind="active_directory", target_kind=normalized_target, limit=5000)
            if str((entry.get("payload") or {}).get("__sync_source_id") or "primary") != requested_source_id
        ]
    raw_profiles = api.logs.list_sync_source_profiles(source_kind="active_directory")
    if not selected_secondary:
        entries = ActiveDirectorySyncEngine().fetch_entries(
            settings,
            search_base=_active_directory_search_base_for_target(settings, normalized_target),
            search_filter=_active_directory_search_filter_for_target(settings, normalized_target),
            attributes=ACTIVE_DIRECTORY_CACHE_ATTRIBUTES[normalized_target],
            limit=5000,
        )
        # Give the principal source the same explicit provenance as secondary
        # sources.  Storage deliberately keeps its historical unprefixed IDs,
        # so existing Agent relations remain attached to the very same rows.
        for entry in entries:
            entry["__sync_source_id"] = "primary"
            entry["__sync_source_label"] = "Annuaire principal"
        if normalized_target == "users":
            entries = [
                entry for entry in entries
                if not _is_active_directory_technical_account_entry(settings, entry)
            ]
        selected_source_entry_count = len(entries)
        entries.extend(retained_entries)
    # Chaque annuaire secondaire alimente le meme tampon fonctionnel, mais son
    # identifiant est prefigure afin qu'un GUID/DN identique ne puisse jamais
    # ecraser un objet d'un autre domaine.
    if selected_secondary:
        entries = retained_entries
    engine = ActiveDirectorySyncEngine()
    if selected_secondary:
        selected_source_entry_count = 0
    for source in selected_secondary:
        # A selected manual synchronization may run even when its scheduled
        # synchronization is suspended.
        source_settings = _active_directory_source_settings(settings, source)
        source_entries = engine.fetch_entries(
            source_settings,
            search_base=_active_directory_search_base_for_target(source_settings, normalized_target),
            search_filter=_active_directory_search_filter_for_target(source_settings, normalized_target),
            attributes=ACTIVE_DIRECTORY_CACHE_ATTRIBUTES[normalized_target],
            limit=5000,
        )
        if selected_secondary:
            selected_source_entry_count += len(source_entries)
        for entry in source_entries:
            entry["__sync_source_id"] = source["id"]
            entry["__sync_source_label"] = source["label"]
        entries.extend(source_entries)
    _apply_active_directory_technical_mappings(entries, raw_profiles, normalized_target)
    if normalized_target == "organizational_units":
        # The system Services module consumes this common cache directly. Do
        # not let profile, user, or computer branches become business services.
        entries = [entry for entry in entries if _is_business_active_directory_ou_entry(entry)]
    resetter = getattr(api.logs, "reset_active_directory_derived_data", None)
    if callable(resetter) and normalized_target in {"users", "organizational_units"} and not selected_secondary:
        resetter(
            delete_agent_service_links=True,
            delete_agent_email_links=False,
            delete_email_records=False,
            delete_cache_entries=False,
        )
    api.logs.replace_sync_source_cache_entries(
        source_kind="active_directory",
        target_kind=normalized_target,
        entries=entries,
    )
    relation_syncer = getattr(api.logs, "sync_active_directory_agent_service_links", None)
    if callable(relation_syncer) and normalized_target in {"users", "organizational_units"} and not selected_secondary:
        relation_syncer()
    # The shared cache also retains the other directories.  For a manual run
    # on one secondary source, report only what was actually read from it.
    return selected_source_entry_count


def _sync_active_directory_technical_accounts(api: ApiServices, *, source_id: str = "") -> dict[str, int]:
    """Synchronize AD service accounts into the protected shared module.

    The AD cache supplies identity data only. Passwords are deliberately not
    read from LDAP and remain in the existing ITops credential vault.
    """
    summary = {"created": 0, "updated": 0, "skipped": 0}
    if str(source_id or "primary").strip() not in {"", "primary"}:
        return summary
    service = getattr(api.logs, "get_custom_service", lambda **_kwargs: None)(code=TECHNICAL_ACCOUNTS_SERVICE_CODE)
    saver = getattr(api.logs, "save_custom_service_record", None)
    trasher = getattr(api.logs, "trash_stale_synced_custom_service_records", None)
    if not isinstance(service, dict) or not callable(saver):
        return summary
    fields = list(service.get("fields") or [])
    valid_keys = {str(field.get("field_key") or "").strip() for field in fields}
    required_keys = {"ad_object_guid", "account_name", "display_name", "upn", "description", "status_ad", "ou_ad_dn", "last_changed"}
    if not required_keys.issubset(valid_keys):
        return summary
    existing = {
        str(row.get("id") or ""): row
        for row in getattr(api.logs, "list_custom_service_records", lambda **_kwargs: [])(service_code=TECHNICAL_ACCOUNTS_SERVICE_CODE)
    }
    entries = getattr(api.logs, "list_sync_source_cache_entries", lambda **_kwargs: [])(
        source_kind="active_directory", target_kind="technical_accounts", limit=5000,
    )
    search_base = _active_directory_search_base_for_target(
        api.settings_service.get(), "technical_accounts"
    )
    active_external_ids: set[str] = set()
    for entry in entries:
        payload = dict(entry.get("payload") or {})
        if str(payload.get("__sync_source_id") or "primary").strip() != "primary":
            continue
        external_id = str(entry.get("external_id") or "").strip()
        if not external_id:
            summary["skipped"] += 1
            continue
        if not _active_directory_entry_is_within_search_base(payload, search_base):
            summary["skipped"] += 1
            continue
        active_external_ids.add(external_id)
        record_id = "ad_" + hashlib.sha1(f"technical_accounts:{external_id}".encode("utf-8")).hexdigest()
        values = {
            "ad_object_guid": external_id,
            "account_name": _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, "sAMAccountName")),
            "display_name": _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, "displayName")),
            "upn": _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, "userPrincipalName")),
            "description": _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, "description")),
            "status_ad": _directory_agent_status(payload),
            "ou_ad_dn": _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, "distinguishedName")),
            "last_changed": _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, "whenChanged")),
        }
        previous = existing.get(record_id)
        try:
            normalized = validate_record_values(fields=fields, values=values, fill_defaults=previous is None)
        except ValueError:
            summary["skipped"] += 1
            continue
        merged = dict(previous.get("values") or {}) if previous else {}
        merged.update(normalized)
        # The login follows the AD account. The password key is never written
        # here, so the vault secret survives every synchronization.
        merged[CUSTOM_SERVICE_CREDENTIAL_LOGIN_KEY] = values["account_name"]
        try:
            saver(
                service_code=TECHNICAL_ACCOUNTS_SERVICE_CODE,
                record_id=record_id,
                values=merged,
                children=[],
                change_source="active_directory",
                sync_source_kind="active_directory",
                sync_target_kind="technical_accounts",
                sync_external_id=external_id,
                sync_status="active",
            )
        except (ValueError, RuntimeError):
            summary["skipped"] += 1
            continue
        summary["updated" if previous else "created"] += 1
    if callable(trasher):
        trasher(
            service_code=TECHNICAL_ACCOUNTS_SERVICE_CODE,
            source_kind="active_directory",
            target_kind="technical_accounts",
            active_external_ids=active_external_ids,
            reason="Absent de l'OU Active Directory Comptes de service",
        )
    return summary


def _apply_active_directory_technical_mappings(entries: list[dict], profiles: list[dict], target_kind: str) -> None:
    """Project configured AD attributes into the two technical directory modules."""
    for profile in profiles:
        options = dict((profile or {}).get("options") or {})
        destination = str(options.get("destination_module") or "").strip().lower()
        expected_kind = "users" if destination == "directory_agents" else "organizational_units" if destination == "directory_services" else ""
        if expected_kind != target_kind or not bool(profile.get("is_active", True)):
            continue
        allowed_sources = _active_directory_profile_source_ids(profile) or {"primary"}
        if allowed_sources != {"primary"}:
            continue
        mappings = [
            (str(row.get("attribute") or "").strip(), str(row.get("field_key") or "").strip())
            for row in list(options.get("field_mappings") or []) if isinstance(row, dict)
        ]
        mappings = [(attribute, field_key) for attribute, field_key in mappings if attribute and field_key]
        if not mappings:
            continue
        for entry in entries:
            entry_source = str(entry.get("__sync_source_id") or "primary").strip() or "primary"
            if allowed_sources and entry_source not in allowed_sources:
                continue
            mapped = entry.setdefault("__sync_module_values", {})
            mapped[destination] = {
                field_key: _active_directory_import_value_to_text(_ldap_entry_attribute_value(entry, attribute))
                for attribute, field_key in mappings
            }


def _sync_active_directory_profile_consumers(api: ApiServices, *, source_id: str = "") -> dict[str, int]:
    """Apply AD profiles bound to no-code modules from the common AD cache.

    The cache remains the single LDAP read layer.  Only explicitly selected
    additional directories can feed no-code modules; the primary directory is
    reserved for the historic Agents/Services synchronization.
    """
    summary = {"profiles": 0, "created": 0, "updated": 0, "skipped": 0}
    requested_source_id = str(source_id or "primary").strip() or "primary"
    profiles = api.logs.list_sync_source_profiles(source_kind="active_directory")
    additional_source_ids = {str(source["id"]) for source in _active_directory_sources(api.settings_service.get())}
    if requested_source_id == "primary":
        return summary
    service_lister = getattr(api.logs, "get_custom_service", None)
    saver = getattr(api.logs, "save_custom_service_record", None)
    if not callable(service_lister) or not callable(saver):
        return summary
    for raw_profile in profiles:
        if not _is_additional_active_directory_profile(raw_profile, additional_source_ids):
            continue
        options = dict((raw_profile or {}).get("options") or {})
        destination = str(options.get("destination_module") or "").strip().lower()
        service_code = (
            destination.removeprefix("service:")
            if destination.startswith("service:")
            else str(options.get("service_code") or "").strip().lower()
        )
        if not service_code or (destination and not destination.startswith("service:")):
            continue
        if not service_code:
            continue
        service = service_lister(code=service_code)
        if not isinstance(service, dict):
            continue
        target_kind = _normalize_active_directory_sync_target_kind(str(raw_profile.get("target_kind") or "users"))
        allowed_sources = {str(value).strip() for value in _active_directory_list_option(options.get("source_ids", [])) if str(value).strip()}
        mappings = []
        valid_keys = {str(field.get("field_key") or "").strip() for field in list(service.get("fields") or [])}
        for mapping in list(options.get("field_mappings") or []):
            if not isinstance(mapping, dict) or str(mapping.get("target") or "existing").lower() == "ignore":
                continue
            attribute = str(mapping.get("attribute") or "").strip()
            field_key = str(mapping.get("field_key") or "").strip()
            if attribute and field_key and field_key in valid_keys:
                mappings.append((attribute, field_key))
        # Modules created by the AD wizard have two technical mappings which
        # must survive an edit of the business/OU configuration.  They are
        # needed for the default "Actif" filter and the automatic OU link.
        # Older profiles created before this safeguard are repaired on their
        # next sync as well.
        if target_kind == "users":
            mapped_keys = {field_key for _attribute, field_key in mappings}
            if "statut_ad" in valid_keys and "statut_ad" not in mapped_keys:
                mappings.append(("__ad_account_status__", "statut_ad"))
            if "ou_chemin_ad_dn" in valid_keys and "ou_chemin_ad_dn" not in mapped_keys:
                mappings.append(("distinguishedName", "ou_chemin_ad_dn"))
        if not mappings:
            continue
        entries = api.logs.list_sync_source_cache_entries(source_kind="active_directory", target_kind=target_kind, limit=5000)
        # The cache is shared by all AD profiles.  Reapply this profile's OU
        # scope here so an object cached for another consumer cannot bypass
        # its root/exclusion rules when records are written to this module.
        profile_for_filter = _active_directory_sync_profile_response(raw_profile)
        if target_kind == "organizational_units":
            entries = [
                entry for entry in entries
                if _filter_active_directory_entries_for_profile(
                    [dict(entry.get("payload") or {})], profile_for_filter, target_kind
                )
            ]
            # A business OU module maps the final business entities (schools,
            # sites, teams…) while the parent OU supplies fields such as
            # "Niveau".  Keeping a parent like "Elementaire" as an entity
            # polluted the child field's drop-down with hierarchy values.
            # Apply this only to the data-driven hierarchy profiles; generic
            # OU imports still keep their historic all-OU behaviour.
            if list(options.get("dn_ou_field_mappings") or []):
                normalized_dns = [
                    _active_directory_entry_dn(dict(entry.get("payload") or {})).strip().casefold()
                    for entry in entries
                ]
                entries = [
                    entry for index, entry in enumerate(entries)
                    if normalized_dns[index]
                    and not any(
                        other_dn != normalized_dns[index]
                        and other_dn.endswith(f",{normalized_dns[index]}")
                        for other_dn in normalized_dns
                    )
                ]
        # Keep list fields derived from a DN level in sync with the directory
        # too.  The resulting field is a real drop-down in the UI, without a
        # hard-coded list of school levels (or any other organisation terms).
        dn_list_keys = {
            str(row.get("field_key") or "").strip()
            for row in list(options.get("dn_ou_field_mappings") or [])
            if isinstance(row, dict)
        }
        if dn_list_keys:
            dynamic_options: dict[str, list[str]] = {key: [] for key in dn_list_keys}
            for entry in entries:
                entry_payload = dict(entry.get("payload") or {})
                for row in list(options.get("dn_ou_field_mappings") or []):
                    if not isinstance(row, dict):
                        continue
                    key = str(row.get("field_key") or "").strip()
                    try:
                        level = max(0, int(row.get("dn_ou_level", 0)))
                    except (TypeError, ValueError):
                        level = 0
                    value = _active_directory_dn_ou_component(_active_directory_entry_dn(entry_payload), level)
                    if value and value not in dynamic_options.get(key, []):
                        dynamic_options.setdefault(key, []).append(value)
            changed_fields = []
            changed = False
            for field in list(service.get("fields") or []):
                updated_field = dict(field)
                key = str(updated_field.get("field_key") or "").strip()
                if key in dynamic_options and str(updated_field.get("field_kind") or "").lower() == "list":
                    field_options = ",".join(dynamic_options[key])
                    changed = changed or str(updated_field.get("options") or "") != field_options
                    updated_field["options"] = field_options
                changed_fields.append(updated_field)
            schema_saver = getattr(api.logs, "save_custom_service", None)
            if changed and callable(schema_saver):
                service = schema_saver(code=service_code, label=str(service.get("label") or service_code), is_active=bool(service.get("is_active", True)), is_technical=bool(service.get("is_technical", False)), credentials_enabled=bool(service.get("credentials_enabled", False)), child_enabled=bool(service.get("child_enabled", False)), child_label=str(service.get("child_label") or "Elements lies"), sort_order=int(service.get("sort_order") or 100), fields=changed_fields, icon=str(service.get("icon") or ""), color=str(service.get("color") or ""), treeview_config=str(service.get("treeview_config") or ""))
        existing = {str(row.get("id") or ""): row for row in api.logs.list_custom_service_records(service_code=service_code)}
        for entry in entries:
            payload = dict(entry.get("payload") or {})
            entry_source = str(payload.get("__sync_source_id") or "primary").strip() or "primary"
            if requested_source_id and entry_source != requested_source_id:
                continue
            if allowed_sources and entry_source not in allowed_sources:
                continue
            external_id = str(entry.get("external_id") or "").strip()
            if not external_id:
                summary["skipped"] += 1
                continue
            profile_id = str(raw_profile.get("id") or raw_profile.get("code") or service_code)
            record_id = "ad_" + hashlib.sha1(f"{profile_id}:{external_id}".encode("utf-8")).hexdigest()
            # Records imported by the former one-shot AD action used the
            # target kind as their key. Reuse that key once, so enabling the
            # recurring mapping never duplicates existing imported records.
            legacy_record_id = "ad_" + hashlib.sha1(f"{target_kind}:{external_id}".encode("utf-8")).hexdigest()
            values = {
                field_key: (
                    _directory_agent_status(payload)
                    if attribute == "__ad_account_status__"
                    else _active_directory_import_value_to_text(_ldap_entry_attribute_value(payload, attribute))
                )
                for attribute, field_key in mappings
            }
            # A hierarchy mapping reads an OU component directly from the DN:
            # 0 = current OU, 1 = parent OU, etc.  This is deliberately data
            # driven, so "Niveau"/"Ecole" are examples rather than AD rules.
            for mapping in list(options.get("dn_ou_field_mappings") or []):
                if not isinstance(mapping, dict):
                    continue
                field_key = str(mapping.get("field_key") or "").strip()
                if field_key not in valid_keys:
                    continue
                try:
                    level = max(0, int(mapping.get("dn_ou_level", 0)))
                except (TypeError, ValueError):
                    level = 0
                values[field_key] = _active_directory_dn_ou_component(_active_directory_entry_dn(payload), level)
            previous = existing.get(record_id) or existing.get(legacy_record_id)
            if previous and str(previous.get("id") or "") == legacy_record_id:
                record_id = legacy_record_id
            try:
                normalized = validate_record_values(
                    fields=list(service.get("fields") or []), values=values, fill_defaults=previous is None,
                )
            except ValueError:
                summary["skipped"] += 1
                continue
            merged = dict(previous.get("values") or {}) if previous else {}
            merged.update(normalized)
            try:
                saver(service_code=service_code, record_id=record_id, values=merged, children=[],
                      change_source="active_directory", sync_source_kind="active_directory",
                      sync_target_kind=f"profile:{profile_id}", sync_external_id=external_id, sync_status="active")
            except (ValueError, RuntimeError):
                summary["skipped"] += 1
                continue
            summary["updated" if previous else "created"] += 1
            existing[record_id] = {"id": record_id, "values": merged}
        if target_kind == "organizational_units":
            trasher = getattr(api.logs, "trash_stale_synced_custom_service_records", None)
            if callable(trasher):
                profile_id = str(raw_profile.get("id") or raw_profile.get("code") or service_code)
                try:
                    trasher(
                        service_code=service_code,
                        source_kind="active_directory",
                        target_kind=f"profile:{profile_id}",
                        active_external_ids={str(entry.get("external_id") or "").strip() for entry in entries if str(entry.get("external_id") or "").strip()},
                        reason="Exclu du mappage Active Directory",
                    )
                except (ValueError, RuntimeError):
                    pass
        # Optional automatic user -> business OU relation.  Both sides are
        # matched on their DN, so this also works for a module named Ecoles,
        # Sites, Directions, or any other hierarchy.
        relation_source = str(options.get("relation_source_module") or "").strip().lower()
        if target_kind == "organizational_units" and relation_source:
            relation_rows = getattr(api.logs, "list_custom_service_relations", lambda **_kwargs: [])(service_code=relation_source)
            relation = next((row for row in relation_rows if str(row.get("target_service_code") or "").strip().lower() == service_code), None)
            link_saver = getattr(api.logs, "save_custom_service_record_relation_link", None)
            source_rows = getattr(api.logs, "list_custom_service_records", lambda **_kwargs: [])(service_code=relation_source)
            dn_field = str(options.get("relation_user_dn_field") or "ou_chemin_ad_dn")
            if relation and callable(link_saver):
                profile_id = str(raw_profile.get("id") or raw_profile.get("code") or service_code)
                targets = {}
                for entry in entries:
                    payload = dict(entry.get("payload") or {})
                    external_id = str(entry.get("external_id") or "").strip()
                    if external_id:
                        targets[_normalize_active_directory_dn(_active_directory_entry_dn(payload))] = "ad_" + hashlib.sha1(f"{profile_id}:{external_id}".encode("utf-8")).hexdigest()
                # Use persisted record ids rather than only the deterministic
                # prediction above: legacy imports may have kept their older
                # id, which previously made the link insertion fail silently.
                for target_row in api.logs.list_custom_service_records(service_code=service_code):
                    target_dn = str((target_row.get("values") or {}).get("ou_ad_dn") or "")
                    target_id = str(target_row.get("id") or "").strip()
                    if target_dn and target_id:
                        targets[_normalize_active_directory_dn(target_dn)] = target_id
                for source_row in source_rows:
                    # Users have CN first: remove it and compare their OU DN.
                    raw_dn = str((source_row.get("values") or {}).get(dn_field) or "")
                    user_ou_dn = ",".join(part for part in _split_active_directory_dn(raw_dn) if not part.upper().startswith("CN="))
                    target_id = targets.get(_normalize_active_directory_dn(user_ou_dn))
                    # User accounts often live below a technical OU such as
                    # "Utilisateurs".  Walk upward until the nearest business
                    # OU imported by this module is found (Fabre, Maurettes,
                    # etc.), rather than requiring the exact DN to match.
                    if not target_id:
                        parent_parts = _split_active_directory_dn(user_ou_dn)
                        while parent_parts and not target_id:
                            parent_parts = parent_parts[1:]
                            target_id = targets.get(_normalize_active_directory_dn(",".join(parent_parts)))
                    if target_id:
                        try:
                            link_saver(service_code=relation_source, record_id=str(source_row.get("id") or ""), relation_id=int(relation.get("id") or 0), linked_record_id=target_id)
                        except (ValueError, RuntimeError):
                            pass
        summary["profiles"] += 1
    return summary


def _normalize_active_directory_sync_now_mode(value: str) -> str:
    normalized = str(value or "").strip().lower().replace("-", "_")
    aliases = {
        "normal": "normal",
        "standard": "normal",
        "force": "force_rebuild",
        "forced": "force_rebuild",
        "force_rebuild": "force_rebuild",
        "rebuild": "force_rebuild",
        "reset": "reset_ad",
        "reset_ad": "reset_ad",
        "reinitialisation": "reset_ad",
    }
    return aliases.get(normalized, "normal")


def _normalize_active_directory_sync_target_kind(value: str) -> str:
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
    return normalized if normalized in ACTIVE_DIRECTORY_SYNC_AVAILABLE_ATTRIBUTES else "users"


def _active_directory_list_option(value) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        raw_items = value
    else:
        raw_items = re.split(r"[\n;]+", str(value or ""))
    items: list[str] = []
    for item in raw_items:
        for part in str(item or "").split(",") if not _looks_like_distinguished_name(item) else [item]:
            normalized = str(part or "").strip()
            if normalized and normalized not in items:
                items.append(normalized)
    return items


def _looks_like_distinguished_name(value) -> bool:
    return bool(re.search(r"(^|,)\s*(OU|CN|DC)=", str(value or ""), flags=re.IGNORECASE))


def _normalize_custom_service_duplicate_value(field_key: str, value: object) -> str:
    return normalize_duplicate_value(field_key, value)


def _required_import_probe_rows(rows: list[dict], existing_rows: list[dict], policy: str, field_key: str, upsert_existing: bool) -> list[dict]:
    existing_ids = {str(row.get("id") or "").strip() for row in existing_rows}
    duplicates = {}
    for existing in existing_rows:
        value = _normalize_custom_service_duplicate_value(field_key, dict(existing.get("values") or {}).get(field_key)) if field_key else ""
        if value and value not in duplicates:
            duplicates[value] = str(existing.get("id") or "").strip()
    result = []
    for row in rows:
        probe = dict(row)
        record_id = str(probe.get("record_id") or "").strip()
        value = _normalize_custom_service_duplicate_value(field_key, dict(probe.get("values") or {}).get(field_key)) if field_key else ""
        if not record_id and value in duplicates:
            if policy == "skip":
                continue
            if policy == "update":
                record_id = duplicates[value]
                probe["record_id"] = record_id
        if record_id in existing_ids and record_id and not upsert_existing:
            continue
        result.append(probe)
        if value and value not in duplicates:
            duplicates[value] = record_id
    return result


def _group_custom_service_record_duplicates(rows: list[dict] | None, *, field_key: str) -> list[tuple[str, list[dict]]]:
    """Return stable duplicate groups shared by analysis and batch processing."""
    groups: dict[str, list[dict]] = {}
    for source_row in list(rows or []):
        row = dict(source_row or {})
        normalized_value = _normalize_custom_service_duplicate_value(
            field_key,
            dict(row.get("values") or {}).get(field_key),
        )
        if normalized_value:
            groups.setdefault(normalized_value, []).append(row)
    return [
        (
            normalized_value,
            sorted(items, key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or ""))),
        )
        for normalized_value, items in sorted(groups.items())
        if len(items) > 1
    ]


def _build_custom_service_package(manager, payload: CustomServicePackageExportRequest) -> dict[str, object]:
    """Build a portable, dependency-aware package without credentials or files."""
    requested_codes = {
        str(code or "").strip().lower()
        for code in list(payload.service_codes or [])
        if str(code or "").strip()
    }
    services_by_code = {
        str(service.get("code") or "").strip().lower(): dict(service or {})
        for service in manager.list_custom_services()
    }
    missing = sorted(requested_codes.difference(services_by_code))
    if missing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Module(s) introuvable(s) : {', '.join(missing)}.")
    service_codes = sorted(requested_codes)
    relations = [
        dict(relation or {})
        for relation in manager.list_custom_service_relations()
        if str((relation or {}).get("source_service_code") or "").strip().lower() in requested_codes
        and str((relation or {}).get("target_service_code") or "").strip().lower() in requested_codes
    ]
    relation_ids = {int(relation.get("id") or 0) for relation in relations}
    relation_key_by_id = {
        int(relation.get("id") or 0): _custom_service_package_relation_key(relation)
        for relation in relations
    }
    package_relations = [
        {
            key: value
            for key, value in relation.items()
            if key not in {"id", "created_at", "updated_at", "service_code"}
        }
        for relation in relations
    ]
    records: dict[str, list[dict]] = {}
    links: list[dict[str, str]] = []
    if bool(payload.include_records):
        for code in service_codes:
            records[code] = [
                {
                    "id": str(record.get("id") or ""),
                    "values": dict(record.get("values") or {}),
                    "children": list(record.get("children") or []),
                }
                for record in manager.list_custom_service_records(service_code=code)
            ]
        if bool(payload.include_relation_links):
            for link in manager.list_custom_service_relation_link_graph():
                relation_id = int((link or {}).get("relation_id") or 0)
                if relation_id not in relation_ids:
                    continue
                links.append({
                    "relation_key": relation_key_by_id[relation_id],
                    "source_record_id": str(link.get("source_record_id") or ""),
                    "target_record_id": str(link.get("target_record_id") or ""),
                })
    shared_lists: list[dict] = []
    if bool(payload.include_shared_lists):
        shared_codes = {
            str(field.get("shared_list_code") or "").strip().lower()
            for code in service_codes
            for field in list(services_by_code[code].get("fields") or [])
            if str(field.get("list_source_kind") or "").strip().lower() == "shared"
        }
        shared_lists = [
            {
                "definition": dict(item or {}),
                "items": manager.list_shared_list_items(list_code=str(item.get("code") or "")),
            }
            for item in manager.list_shared_lists()
            if str(item.get("code") or "").strip().lower() in shared_codes and not item.get("is_dynamic")
        ]
    return {
        "format": "itops-custom-service-package-v1",
        "manifest": {
            "service_codes": service_codes,
            "include_records": bool(payload.include_records),
            "include_relation_links": bool(payload.include_records and payload.include_relation_links),
            "include_shared_lists": bool(payload.include_shared_lists),
        },
        "services": [services_by_code[code] for code in service_codes],
        "relations": package_relations,
        "records": records,
        "relation_links": links,
        "shared_lists": shared_lists,
    }


def _build_purchases_relations_audit(manager) -> dict[str, object]:
    """Export a self-contained audit of Purchases and every directly linked module."""
    services = [dict(service or {}) for service in manager.list_custom_services()]
    by_code = {
        str(service.get("code") or "").strip().lower(): service
        for service in services
        if str(service.get("code") or "").strip()
    }
    purchase_code = next(
        (code for code in ("achats", "achat", "commandes_informatiques") if code in by_code),
        "",
    )
    if not purchase_code:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Module Achat introuvable. Les codes attendus sont achats, achat ou commandes_informatiques.",
        )
    direct_relations = [
        dict(relation or {})
        for relation in manager.list_custom_service_relations()
        if purchase_code in {
            str((relation or {}).get("source_service_code") or "").strip().lower(),
            str((relation or {}).get("target_service_code") or "").strip().lower(),
        }
    ]
    service_codes = {purchase_code}
    for relation in direct_relations:
        for key in ("source_service_code", "target_service_code"):
            code = str(relation.get(key) or "").strip().lower()
            if code in by_code:
                service_codes.add(code)
    package = _build_custom_service_package(
        manager,
        CustomServicePackageExportRequest(
            service_codes=sorted(service_codes),
            include_records=True,
            include_relation_links=True,
            include_shared_lists=True,
        ),
    )
    purchase_records = list(package.get("records", {}).get(purchase_code, []) or [])
    purchase_ids = {str(record.get("id") or "").strip() for record in purchase_records}
    purchase_ids.discard("")
    relation_audit: list[dict[str, object]] = []
    links_by_relation_id: dict[int, list[dict]] = {}
    for link in manager.list_custom_service_relation_link_graph():
        if isinstance(link, dict):
            relation_id = int(link.get("relation_id") or 0)
            if relation_id > 0:
                links_by_relation_id.setdefault(relation_id, []).append(link)
    for relation in sorted(direct_relations, key=lambda item: int(item.get("id") or 0)):
        source_code = str(relation.get("source_service_code") or "").strip().lower()
        target_code = str(relation.get("target_service_code") or "").strip().lower()
        relation_key = _custom_service_package_relation_key(relation)
        relation_id = int(relation.get("id") or 0)
        links = links_by_relation_id.get(relation_id, [])
        linked_purchase_ids = {
            str((link.get("source_record_id") if source_code == purchase_code else link.get("target_record_id")) or "").strip()
            for link in links
        }
        linked_purchase_ids.discard("")
        relation_audit.append({
            "relation_id": relation_id,
            "relation_key": relation_key,
            "source_service_code": source_code,
            "target_service_code": target_code,
            "display_label": str(relation.get("display_label") or ""),
            "verb": str(relation.get("verb") or ""),
            "cardinality": str(relation.get("cardinality") or ""),
            "required": bool(relation.get("required", False)),
            "is_active": bool(relation.get("is_active", True)),
            "link_count": len(links),
            "purchases_linked_count": len(linked_purchase_ids),
            "purchases_without_link_count": len(purchase_ids - linked_purchase_ids),
            "purchases_without_link_ids": sorted(purchase_ids - linked_purchase_ids),
            "links": [
                {
                    "source_record_id": str(link.get("source_record_id") or ""),
                    "target_record_id": str(link.get("target_record_id") or ""),
                }
                for link in links
            ],
        })
    return {
        "format": "itops-purchases-relations-audit-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "purchase_service_code": purchase_code,
        "purpose": "Verification des relations des achats informatiques avec tous leurs modules lies.",
        "summary": {
            "purchase_records_count": len(purchase_ids),
            "custom_module_codes": sorted(service_codes),
            "linked_entity_codes": sorted({
                str(relation.get(key) or "").strip().lower()
                for relation in direct_relations
                for key in ("source_service_code", "target_service_code")
                if str(relation.get(key) or "").strip()
            }),
            "relations_count": len(direct_relations),
            "relation_links_count": sum(len(item["links"]) for item in relation_audit),
        },
        "relation_audit": relation_audit,
        "module_package": package,
    }


def _decode_custom_service_package(content_base64: str) -> dict:
    try:
        package = json.loads(_decode_base64_payload(content_base64=content_base64).decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Paquet de modules JSON invalide.") from exc
    if not isinstance(package, dict) or package.get("format") not in {"itops-custom-service-package-v1", "itops-engagement-data-migration-v1"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Format de paquet de modules non pris en charge.")
    return package


def _selected_custom_service_package_codes(package: dict, requested_codes: list[str]) -> set[str]:
    available = {
        str(service.get("code") or "").strip().lower()
        for service in list(package.get("services") or []) if isinstance(service, dict)
    }
    requested = {str(code or "").strip().lower() for code in list(requested_codes or []) if str(code or "").strip()}
    selected = requested or available
    missing = sorted(selected.difference(available))
    if missing:
        raise ValueError(f"Module(s) absent(s) du paquet : {', '.join(missing)}.")
    return selected


def _preview_custom_service_package_import(manager, package: dict, payload: CustomServicePackageImportRequest) -> dict[str, object]:
    if package.get("format") == "itops-engagement-data-migration-v1":
        records = list(package.get("records") or [])
        links = list(package.get("links") or [])
        source_code = str(package.get("source_service_code") or "commandes_informatiques").strip().lower()
        target_code = str(package.get("target_service_code") or "engagements").strip().lower()
        matching_relations = [
            relation
            for relation in manager.list_custom_service_relations()
            if str(relation.get("source_service_code") or "").strip().lower() == source_code
            and str(relation.get("target_service_code") or "").strip().lower() == target_code
        ]
        cardinality_change = len(matching_relations) == 1 and str(
            matching_relations[0].get("cardinality") or matching_relations[0].get("relation_type") or ""
        ).strip().lower() == "one_to_many"
        return {
            "format": str(package.get("format") or ""),
            "services": [{"code": str(package.get("target_service_code") or "engagements"), "action": "data_only"}],
            "relations": 1 if cardinality_change else 0,
            "records": len(records) if payload.include_records else 0,
            "relation_links": len(links) if payload.include_records and payload.include_relation_links else 0,
            "shared_lists": 0,
        }
    selected_codes = _selected_custom_service_package_codes(package, payload.service_codes)
    existing_codes = {str(service.get("code") or "").strip().lower() for service in manager.list_custom_services()}
    relations = [
        relation for relation in list(package.get("relations") or [])
        if isinstance(relation, dict)
        and str(relation.get("source_service_code") or "").strip().lower() in selected_codes
        and str(relation.get("target_service_code") or "").strip().lower() in selected_codes
    ]
    records = package.get("records") if isinstance(package.get("records"), dict) else {}
    return {
        "format": str(package.get("format") or ""),
        "services": [
            {"code": code, "action": "update" if code in existing_codes else "create"}
            for code in sorted(selected_codes)
        ],
        "relations": len(relations),
        "records": sum(len(list(records.get(code) or [])) for code in selected_codes) if payload.include_records else 0,
        "relation_links": len(list(package.get("relation_links") or [])) if payload.include_records and payload.include_relation_links else 0,
        "shared_lists": len(list(package.get("shared_lists") or [])) if payload.include_shared_lists else 0,
    }


def _apply_custom_service_package_import(manager, package: dict, payload: CustomServicePackageImportRequest, *, changed_by: str) -> dict[str, object]:
    if package.get("format") == "itops-engagement-data-migration-v1":
        return _apply_engagement_data_migration(manager, package, payload, changed_by=changed_by)
    selected_codes = _selected_custom_service_package_codes(package, payload.service_codes)
    conflict_mode = str(payload.conflict_mode or "update").strip().lower()
    if conflict_mode not in {"update", "skip"}:
        raise ValueError("Mode de conflit invalide.")
    existing_codes = {str(service.get("code") or "").strip().lower() for service in manager.list_custom_services()}
    services = {
        str(service.get("code") or "").strip().lower(): dict(service or {})
        for service in list(package.get("services") or []) if isinstance(service, dict)
    }
    result = {"services_created": 0, "services_updated": 0, "services_skipped": 0, "relations": 0, "records": 0, "relation_links": 0, "shared_lists": 0}
    if payload.include_shared_lists:
        for raw_list in list(package.get("shared_lists") or []):
            definition = dict((raw_list or {}).get("definition") or {})
            code = str(definition.get("code") or "").strip().lower()
            if not code:
                continue
            manager.save_shared_list(code=code, label=str(definition.get("label") or code), is_system=False, sort_order=int(definition.get("sort_order") or 100))
            for item in list((raw_list or {}).get("items") or []):
                manager.save_shared_list_item(list_code=code, code=str((item or {}).get("code") or ""), label=str((item or {}).get("label") or ""), is_active=bool((item or {}).get("is_active", True)), sort_order=int((item or {}).get("sort_order") or 100))
            result["shared_lists"] += 1
    for code in sorted(selected_codes):
        if code in existing_codes and conflict_mode == "skip":
            result["services_skipped"] += 1
            continue
        service = services[code]
        manager.save_custom_service(
            code=code, label=str(service.get("label") or code), is_active=bool(service.get("is_active", True)),
            is_technical=bool(service.get("is_technical", False)), credentials_enabled=bool(service.get("credentials_enabled", False)),
            child_enabled=bool(service.get("child_enabled", False)), child_label=str(service.get("child_label") or "Elements lies"),
            sort_order=int(service.get("sort_order") or 100), fields=list(service.get("fields") or []), icon=str(service.get("icon") or ""),
            color=str(service.get("color") or ""), treeview_config=str(service.get("treeview_config") or ""),
            owner_subject=changed_by if code not in existing_codes else "",
        )
        result["services_updated" if code in existing_codes else "services_created"] += 1
    relation_ids: dict[str, int] = {}
    existing_relation_ids = {
        _custom_service_package_relation_key(relation): int(relation.get("id") or 0)
        for relation in manager.list_custom_service_relations()
    }
    for relation in list(package.get("relations") or []):
        if not isinstance(relation, dict):
            continue
        source = str(relation.get("source_service_code") or "").strip().lower()
        target = str(relation.get("target_service_code") or "").strip().lower()
        if source not in selected_codes or target not in selected_codes:
            continue
        relation_key = _custom_service_package_relation_key(relation)
        relation_payload = dict(relation)
        if existing_relation_ids.get(relation_key):
            relation_payload["id"] = existing_relation_ids[relation_key]
        saved = manager.save_custom_service_relation(source_service_code=source, relation=relation_payload)
        relation_ids[relation_key] = int(saved.get("id") or 0)
        result["relations"] += 1
    if payload.include_records:
        for code in sorted(selected_codes):
            for record in list((package.get("records") or {}).get(code) or []):
                if not isinstance(record, dict):
                    continue
                manager.save_custom_service_record(service_code=code, record_id=str(record.get("id") or ""), values=dict(record.get("values") or {}), children=list(record.get("children") or []), change_source="package_import", changed_by=changed_by)
                result["records"] += 1
        if payload.include_relation_links:
            for link in list(package.get("relation_links") or []):
                if not isinstance(link, dict):
                    continue
                relation_id = relation_ids.get(str(link.get("relation_key") or ""), 0)
                if not relation_id:
                    continue
                relation = next((item for item in manager.list_custom_service_relations() if int(item.get("id") or 0) == relation_id), None)
                if not relation:
                    continue
                manager.save_custom_service_record_relation_link(service_code=str(relation.get("source_service_code") or ""), record_id=str(link.get("source_record_id") or ""), relation_id=relation_id, linked_record_id=str(link.get("target_record_id") or ""), changed_by=changed_by)
                result["relation_links"] += 1
    return result


def _apply_engagement_data_migration(manager, package: dict, payload: CustomServicePackageImportRequest, *, changed_by: str) -> dict[str, object]:
    """Apply engagement data and the one required, link-preserving cardinality migration."""
    source_code = str(package.get("source_service_code") or "commandes_informatiques").strip().lower()
    target_code = str(package.get("target_service_code") or "engagements").strip().lower()
    services = {str(row.get("code") or "").strip().lower() for row in manager.list_custom_services()}
    if source_code not in services or target_code not in services:
        raise ValueError("Les modules Achat et Engagements doivent exister avant la migration.")
    source_relations = list(manager.list_custom_service_relations(service_code=source_code) or [])
    matching_relations = [
        row for row in source_relations
        if str(row.get("source_service_code") or "").strip().lower() == source_code
        and str(row.get("target_service_code") or "").strip().lower() == target_code
    ]
    if not matching_relations:
        raise ValueError("Relation Achat vers Engagements introuvable.")
    if len(matching_relations) > 1:
        raise ValueError("Plusieurs relations Achat vers Engagements existent. Supprimez ou fusionnez le doublon avant la migration.")
    relation = matching_relations[0]
    cardinality = str(relation.get("cardinality") or relation.get("relation_type") or "").strip().lower()
    cardinality_migrated = False
    if cardinality == "one_to_many":
        replacement_relations = []
        relation_id = int(relation.get("id") or 0)
        for source_relation in source_relations:
            replacement = dict(source_relation or {})
            if int(replacement.get("id") or 0) == relation_id:
                replacement["cardinality"] = "many_to_one"
                replacement["relation_type"] = "many_to_one"
            replacement_relations.append(replacement)
        saved_relations = manager.replace_custom_service_relations(
            service_code=source_code,
            relations=replacement_relations,
        )
        relation = next((
            row for row in saved_relations
            if str(row.get("source_service_code") or "").strip().lower() == source_code
            and str(row.get("target_service_code") or "").strip().lower() == target_code
        ), None)
        if not relation:
            raise ValueError("Mise a jour de la relation Achat vers Engagements impossible.")
        cardinality_migrated = True
        cardinality = "many_to_one"
    if cardinality not in {"many_to_one", "many_to_many"}:
        raise ValueError("La relation Achat vers Engagements doit etre reglee sur Plusieurs vers un ou Plusieurs vers plusieurs.")
    result = {"services_created": 0, "services_updated": 0, "services_skipped": 0, "relations": 1 if cardinality_migrated else 0, "records": 0, "relation_links": 0, "shared_lists": 0}
    if not payload.include_records:
        return result
    for record in list(package.get("records") or []):
        if not isinstance(record, dict):
            continue
        manager.save_custom_service_record(service_code=target_code, record_id=str(record.get("id") or ""), values=dict(record.get("values") or {}), children=list(record.get("children") or []), change_source="engagement_migration", changed_by=changed_by)
        result["records"] += 1
    if payload.include_relation_links:
        relation_id = int(relation.get("id") or 0)
        for link in list(package.get("links") or []):
            if not isinstance(link, dict):
                continue
            manager.save_custom_service_record_relation_link(service_code=source_code, record_id=str(link.get("source_record_id") or ""), relation_id=relation_id, linked_record_id=str(link.get("target_record_id") or ""), changed_by=changed_by)
            result["relation_links"] += 1
    return result


def _custom_service_package_relation_key(relation: dict) -> str:
    return "|".join(
        str((relation or {}).get(key) or "").strip().lower()
        for key in ("source_service_code", "target_service_code", "display_label", "verb", "cardinality")
    )


def _active_directory_managed_record_field_keys(*, record: dict | None, profiles: list[dict]) -> set[str]:
    """Return the fields a record's configured AD source can overwrite."""
    source_kind = str((record or {}).get("sync_source_kind") or "").strip().lower()
    if source_kind != "active_directory":
        return set()

    target_kind = str((record or {}).get("sync_target_kind") or "").strip()
    if target_kind == "email_accounts":
        # The built-in email synchronization only writes the address.  Alias,
        # account type, service reference and status remain local ITops data.
        return {"address"}
    if not target_kind.startswith("profile:"):
        # Older one-shot AD imports did not persist their mapping.  They do not
        # represent a recurring source capable of overwriting local changes.
        return set()

    profile_id = target_kind.removeprefix("profile:").strip()
    profile = next(
        (
            item for item in profiles
            if isinstance(item, dict)
            and str(item.get("id") or item.get("code") or "").strip() == profile_id
            and bool(item.get("is_active", True))
        ),
        None,
    )
    if not isinstance(profile, dict):
        return set()

    options = dict(profile.get("options") or {})
    mapped_fields = {
        str(mapping.get("field_key") or "").strip()
        for mapping in list(options.get("field_mappings") or [])
        if isinstance(mapping, dict)
        and str(mapping.get("target") or "existing").strip().lower() != "ignore"
        and str(mapping.get("attribute") or "").strip()
    }
    mapped_fields.update(
        str(mapping.get("field_key") or "").strip()
        for mapping in list(options.get("dn_ou_field_mappings") or [])
        if isinstance(mapping, dict)
    )
    return {field_key for field_key in mapped_fields if field_key}


def _normalize_active_directory_profile_options(options, target_kind: str = "users") -> dict:
    normalized_target = _normalize_active_directory_sync_target_kind(target_kind)
    source = dict(options) if isinstance(options, dict) else {}
    normalized = dict(source)
    if normalized_target != "organizational_units":
        return normalized

    root_dn = str(source.get("ou_root_dn") or source.get("root_dn") or "").strip()
    if root_dn:
        normalized["ou_root_dn"] = root_dn
    else:
        normalized.pop("ou_root_dn", None)
    raw_depth = source.get("ou_max_depth", source.get("max_depth", None))
    if raw_depth is None or str(raw_depth).strip() == "":
        normalized.pop("ou_max_depth", None)
    else:
        try:
            normalized["ou_max_depth"] = max(0, min(50, int(raw_depth)))
        except (TypeError, ValueError):
            normalized.pop("ou_max_depth", None)
    excluded_names = _active_directory_list_option(source.get("excluded_ou_names", source.get("ou_excluded_names", [])))
    excluded_dns = _active_directory_list_option(source.get("excluded_ou_dns", source.get("ou_excluded_dns", [])))
    if excluded_names:
        normalized["excluded_ou_names"] = excluded_names
    else:
        normalized.pop("excluded_ou_names", None)
    if excluded_dns:
        normalized["excluded_ou_dns"] = excluded_dns
    else:
        normalized.pop("excluded_ou_dns", None)
    return normalized


def _active_directory_fetch_attributes_for_profile(attributes: list[str], target_kind: str) -> list[str]:
    values = [str(attribute or "").strip() for attribute in list(attributes or []) if str(attribute or "").strip()]
    if _normalize_active_directory_sync_target_kind(target_kind) == "organizational_units":
        values.extend(["distinguishedName", "ou", "name"])
    return list(dict.fromkeys(values))


def _active_directory_profile_search_base(profile: ActiveDirectorySyncProfile, default_base_dn: str) -> str:
    options = profile.options if isinstance(profile.options, dict) else {}
    if _normalize_active_directory_sync_target_kind(profile.target_kind) == "organizational_units":
        root_dn = str(options.get("ou_root_dn") or "").strip()
        if root_dn:
            return root_dn
    return str(profile.search_base or default_base_dn or "").strip()


def _active_directory_entry_cache_key(entry: dict) -> str:
    for attribute in ("objectGUID", "distinguishedName", "sAMAccountName", "userPrincipalName", "name", "ou"):
        value = _ldap_entry_attribute_value(entry, attribute)
        text = _active_directory_scalar_text(value)
        if text:
            return f"{attribute.lower()}:{text.lower()}"
    return json.dumps(_json_safe_ldap_value(entry), ensure_ascii=False, sort_keys=True)


def _active_directory_scalar_text(value) -> str:
    if isinstance(value, (list, tuple)):
        return _active_directory_scalar_text(value[0] if value else "")
    if isinstance(value, bytes):
        return value.hex()
    return str(value or "").strip()


def _split_active_directory_dn(dn: str) -> list[str]:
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


def _normalize_active_directory_dn(dn: str) -> str:
    return ",".join(part.strip().lower() for part in _split_active_directory_dn(dn))


def _active_directory_dn_is_under(dn: str, root_dn: str) -> bool:
    normalized_dn = _normalize_active_directory_dn(dn)
    normalized_root = _normalize_active_directory_dn(root_dn)
    return bool(normalized_dn and normalized_root and (normalized_dn == normalized_root or normalized_dn.endswith(f",{normalized_root}")))


def _active_directory_dn_depth_from_root(dn: str, root_dn: str) -> int | None:
    if not _active_directory_dn_is_under(dn, root_dn):
        return None
    dn_parts = _split_active_directory_dn(dn)
    root_parts = _split_active_directory_dn(root_dn)
    return max(0, len(dn_parts) - len(root_parts))


def _active_directory_entry_dn(entry: dict) -> str:
    return _active_directory_scalar_text(_ldap_entry_attribute_value(entry, "distinguishedName"))


def _active_directory_entry_ou_name(entry: dict) -> str:
    return (
        _active_directory_scalar_text(_ldap_entry_attribute_value(entry, "ou"))
        or _active_directory_scalar_text(_ldap_entry_attribute_value(entry, "name"))
    )


def _active_directory_dn_ou_component(dn: str, level: int = 0) -> str:
    """Return OU at `level` from the leaf side of a DN (without OU=)."""
    ous = []
    for part in _split_active_directory_dn(dn):
        if part.upper().startswith("OU="):
            ous.append(part[3:].strip())
    return ous[level] if 0 <= level < len(ous) else ""


def _filter_active_directory_entries_for_profile(entries: list[dict], profile: ActiveDirectorySyncProfile, target_kind: str) -> list[dict]:
    if _normalize_active_directory_sync_target_kind(target_kind) != "organizational_units":
        return list(entries or [])
    options = _normalize_active_directory_profile_options(profile.options, target_kind)
    root_dn = str(options.get("ou_root_dn") or "").strip()
    max_depth = options.get("ou_max_depth")
    excluded_names = {
        _directory_normalized_label(item)
        for item in list(options.get("excluded_ou_names") or [])
        if str(item or "").strip()
    }
    excluded_names.update(TECHNICAL_ACTIVE_DIRECTORY_OU_NAMES)
    excluded_dns = [str(item or "").strip() for item in list(options.get("excluded_ou_dns") or []) if str(item or "").strip()]
    filtered: list[dict] = []
    for entry in list(entries or []):
        dn = _active_directory_entry_dn(entry)
        if root_dn:
            depth = _active_directory_dn_depth_from_root(dn, root_dn)
            if depth is None:
                continue
            if max_depth is not None and depth > int(max_depth):
                continue
        if dn and any(_active_directory_dn_is_under(dn, excluded_dn) for excluded_dn in excluded_dns):
            continue
        name = _directory_normalized_label(_active_directory_entry_ou_name(entry))
        if name and name in excluded_names:
            continue
        filtered.append(entry)
    return filtered


def _active_directory_sync_profile_response(profile: dict) -> ActiveDirectorySyncProfile:
    target_kind = _normalize_active_directory_sync_target_kind(str((profile or {}).get("target_kind") or "users"))
    search_filter = str((profile or {}).get("search_filter") or ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[target_kind])
    if target_kind == "users" and search_filter.strip() == LEGACY_ACTIVE_DIRECTORY_ACTIVE_USERS_FILTER:
        search_filter = ACTIVE_DIRECTORY_SYNC_DEFAULT_FILTERS[target_kind]
    selected = [
        str(attribute or "").strip()
        for attribute in list((profile or {}).get("selected_attributes") or [])
        if str(attribute or "").strip()
    ]
    return ActiveDirectorySyncProfile(
        id=str((profile or {}).get("id") or ""),
        source_kind="active_directory",
        code=str((profile or {}).get("code") or ""),
        label=str((profile or {}).get("label") or ""),
        target_kind=target_kind,
        search_base=str((profile or {}).get("search_base") or ""),
        search_filter=search_filter,
        selected_attributes=selected or list(ACTIVE_DIRECTORY_SYNC_AVAILABLE_ATTRIBUTES[target_kind][:6]),
        options=_normalize_active_directory_profile_options((profile or {}).get("options"), target_kind),
        is_active=bool((profile or {}).get("is_active", True)),
        created_at=str((profile or {}).get("created_at") or ""),
        updated_at=str((profile or {}).get("updated_at") or ""),
    )


def _json_safe_ldap_value(value):
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [_json_safe_ldap_value(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe_ldap_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe_ldap_value(item) for key, item in value.items()}
    return str(value)


def _active_directory_import_value_to_text(value) -> str:
    safe_value = _json_safe_ldap_value(value)
    if isinstance(safe_value, list):
        return ", ".join(str(item or "").strip() for item in safe_value if str(item or "").strip())
    if isinstance(safe_value, dict):
        return json.dumps(safe_value, ensure_ascii=False, sort_keys=True)
    return str(safe_value or "").strip()


def _ldap_entry_attribute_value(row: dict, attribute: str):
    if not isinstance(row, dict):
        return None
    raw_attribute = str(attribute or "").strip()
    if raw_attribute in row:
        return row.get(raw_attribute)
    wanted = raw_attribute.lower()
    for key, value in row.items():
        if str(key or "").strip().lower() == wanted:
            return value
    return None


def _normalize_dashboard_scope(scope: str) -> str:
    normalized = str(scope or "").strip().lower()
    if not normalized:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Scope dashboard requis.")
    if not re.fullmatch(r"[a-z0-9_-]{1,80}", normalized):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Scope dashboard invalide.")
    return normalized


def _normalize_dashboard_card_ids(values: list[str]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for value in list(values or []):
        card_id = str(value or "").strip()
        if not card_id or card_id in seen:
            continue
        if len(card_id) > 160:
            continue
        seen.add(card_id)
        normalized.append(card_id)
    return normalized


def _build_dashboard_preferences_response(scope: str, rows: list[dict]) -> DashboardPreferencesResponse:
    ordered: list[str] = []
    hidden: list[str] = []
    pinned: list[str] = []
    for row in list(rows or []):
        card_id = str(row.get("card_id") or "").strip()
        if not card_id:
            continue
        ordered.append(card_id)
        if bool(row.get("is_hidden")):
            hidden.append(card_id)
        if bool(row.get("is_pinned", True)):
            pinned.append(card_id)
    return DashboardPreferencesResponse(scope=scope, cards_order=ordered, hidden_cards=hidden, pinned_cards=pinned)


def _settings_version_token(settings_payload: dict) -> str:
    payload = {str(key): value for key, value in dict(settings_payload or {}).items() if str(key) != "version_token"}
    return _stable_version_token(payload)


def _build_monitoring_snapshot(model: DevicesModel, runtime: MonitoringRuntimeService) -> dict:
    types: list[MonitoringTypeStateResponse] = []
    total_online = total_offline = total_idle = total_devices = 0
    with model.lock:
        for type_code, meta in model.type_definitions.items():
            devices = [device for device in model.device_data.get(type_code, {}).values() if is_deployed_device(device)]
            online = sum(1 for device in devices if str(getattr(device, "status", "")).strip().lower() == "online")
            offline = sum(1 for device in devices if str(getattr(device, "status", "")).strip().lower() == "offline")
            idle = sum(1 for device in devices if str(getattr(device, "status", "")).strip().lower() == "idle")
            total = len(devices)
            total_online += online
            total_offline += offline
            total_idle += idle
            total_devices += total
            types.append(
                MonitoringTypeStateResponse(
                    type_code=str(type_code),
                    label=str(meta.get("label", type_code)),
                    monitoring_enabled=bool(meta.get("monitoring_enabled", True)),
                    config_backups_enabled=meta.get("config_backups_enabled", None),
                    running=bool(model.do_run.get(type_code, False)),
                    total=total,
                    online=online,
                    offline=offline,
                    idle=idle,
                )
            )
    state = runtime.state()
    return {
        "summary": MonitoringSummaryResponse(
            running_types=state.running_types,
            monitored_types=state.monitored_types,
            running_any=state.running_any,
            running_all=state.running_all,
            total=total_devices,
            online=total_online,
            offline=total_offline,
            idle=total_idle,
        ),
        "types": types,
        "devices": model.build_status_snapshot(deployed_only=True),
    }


def _watermark_assets_root() -> Path:
    app_data_root = Path(os.environ.get("LOCALAPPDATA") or str(Path.home()))
    target_dir = app_data_root / "NetworkMonitoringProject" / "assets"
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir


def _watermark_source_target_path() -> Path:
    return _watermark_assets_root() / "custom_watermark_source.png"


def _watermark_rendered_target_path() -> Path:
    return _watermark_assets_root() / "custom_watermark.png"


def _safe_watermark_opacity(value: object, default: float = 0.16) -> float:
    try:
        normalized = float(value if value is not None else default)
    except (TypeError, ValueError):
        normalized = float(default)
    return min(1.0, max(0.05, normalized))


def _safe_watermark_zoom_percent(value: object, default: int = 100) -> int:
    try:
        normalized = int(value if value is not None else default)
    except (TypeError, ValueError):
        normalized = int(default)
    return min(220, max(40, normalized))


def _safe_watermark_offset(value: object, *, minimum: int, maximum: int, default: int = 0) -> int:
    try:
        normalized = int(value if value is not None else default)
    except (TypeError, ValueError):
        normalized = int(default)
    return min(maximum, max(minimum, normalized))


def _store_watermark_source_from_bytes(raw_bytes: bytes) -> str:
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Image de fond vide.")
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Image de fond trop volumineuse.")
    try:
        from PIL import Image  # type: ignore
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Traitement image indisponible (Pillow manquant).",
        ) from exc

    source_path = _watermark_source_target_path()
    try:
        with Image.open(BytesIO(raw_bytes)) as image:
            image.convert("RGBA").save(source_path, format="PNG")
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Image invalide: {exc}") from exc
    return str(source_path)


def _materialize_watermark(
    *,
    source_path: str,
    opacity: float,
    offset_x: int,
    offset_y: int,
    zoom_percent: int,
    source_baseline_opacity: float = 1.0,
) -> str:
    src = Path(str(source_path or "").strip())
    if not src.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image source introuvable.")
    try:
        from PIL import Image, ImageEnhance  # type: ignore
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Traitement image indisponible (Pillow manquant).",
        ) from exc

    target_opacity = _safe_watermark_opacity(opacity, default=0.16)
    baseline_opacity = _safe_watermark_opacity(source_baseline_opacity, default=1.0)
    zoom_factor = max(0.4, min(2.2, float(zoom_percent) / 100.0))
    canvas_width, canvas_height = 720, 420

    try:
        with Image.open(src) as image:
            wm = image.convert("RGBA")
        scaled_width = max(1, int(round(wm.width * zoom_factor)))
        scaled_height = max(1, int(round(wm.height * zoom_factor)))
        wm = wm.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (canvas_width, canvas_height), (0, 0, 0, 0))
        left = int(round((canvas_width - scaled_width) / 2.0 + float(offset_x)))
        top = int(round((canvas_height - scaled_height) / 2.0 + float(offset_y)))
        canvas.alpha_composite(wm, (left, top))
        alpha = canvas.split()[-1]
        alpha = ImageEnhance.Brightness(alpha).enhance(target_opacity / baseline_opacity)
        canvas.putalpha(alpha)
        target = _watermark_rendered_target_path()
        canvas.save(target, format="PNG")
        return str(target)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Traitement image impossible: {exc}",
        ) from exc


def _build_watermark_state_response(settings: NotificationSettings) -> WatermarkStateResponse:
    watermark_path = str(getattr(settings, "watermark_image_path", "") or "").strip()
    enabled = bool(watermark_path and Path(watermark_path).is_file())
    return WatermarkStateResponse(
        enabled=enabled,
        opacity=_safe_watermark_opacity(getattr(settings, "watermark_opacity", 0.16), default=0.16),
        offset_x=_safe_watermark_offset(getattr(settings, "watermark_offset_x", 0), minimum=-300, maximum=300, default=0),
        offset_y=_safe_watermark_offset(getattr(settings, "watermark_offset_y", 0), minimum=-220, maximum=220, default=0),
        zoom_percent=_safe_watermark_zoom_percent(getattr(settings, "watermark_zoom_percent", 100), default=100),
        image_url="/ui/watermark-image" if enabled else "",
    )


def _apply_watermark_settings(settings: NotificationSettings, payload: WatermarkApplyRequest) -> None:
    source_payload = str(getattr(payload, "content_base64", "") or "").strip()
    current_rendered = str(getattr(settings, "watermark_image_path", "") or "").strip()
    current_source = str(getattr(settings, "watermark_source_path", "") or "").strip()
    current_opacity = _safe_watermark_opacity(getattr(settings, "watermark_opacity", 0.16), default=0.16)

    opacity = _safe_watermark_opacity(getattr(payload, "opacity", 0.16), default=0.16)
    offset_x = _safe_watermark_offset(getattr(payload, "offset_x", 0), minimum=-300, maximum=300, default=0)
    offset_y = _safe_watermark_offset(getattr(payload, "offset_y", 0), minimum=-220, maximum=220, default=0)
    zoom_percent = _safe_watermark_zoom_percent(getattr(payload, "zoom_percent", 100), default=100)

    baseline_opacity = 1.0
    if source_payload:
        raw_bytes = _decode_base64_payload(content_base64=source_payload)
        source_path = _store_watermark_source_from_bytes(raw_bytes)
    else:
        if current_source and Path(current_source).is_file():
            source_path = current_source
        elif current_rendered and Path(current_rendered).is_file():
            source_path = current_rendered
            baseline_opacity = current_opacity
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Aucune image de fond configuree. Utiliser Importer d'abord.",
            )

    rendered_path = _materialize_watermark(
        source_path=source_path,
        opacity=opacity,
        offset_x=offset_x,
        offset_y=offset_y,
        zoom_percent=zoom_percent,
        source_baseline_opacity=baseline_opacity,
    )

    try:
        has_dedicated_source = bool(Path(source_path).resolve() != Path(rendered_path).resolve())
    except Exception:
        has_dedicated_source = source_path != rendered_path

    settings.watermark_source_path = source_path if has_dedicated_source else ""
    settings.watermark_image_path = rendered_path
    settings.watermark_opacity = opacity
    settings.watermark_offset_x = offset_x
    settings.watermark_offset_y = offset_y
    settings.watermark_zoom_percent = zoom_percent


def _resolve_watermark_response(settings: NotificationSettings) -> FileResponse:
    watermark_path = str(getattr(settings, "watermark_image_path", "") or "").strip()
    if not watermark_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Aucun watermark configure.")
    path = Path(watermark_path)
    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Fichier watermark introuvable.")
    return FileResponse(path)


def _build_ui_config_response(settings: NotificationSettings) -> UiConfigResponse:
    theme_overrides_json = str(getattr(settings, "theme_overrides_json", "") or "")
    theme = resolve_theme(
        str(getattr(settings, "ui_theme", "light") or "light"),
        theme_overrides_json,
    )
    theme_palettes = {
        key: dict(resolve_theme(key, theme_overrides_json).colors)
        for key in ("light", "dark")
    }
    watermark_path = str(getattr(settings, "watermark_image_path", "") or "").strip()
    watermark_enabled = bool(watermark_path and Path(watermark_path).is_file())
    return UiConfigResponse(
        app_version=APP_VERSION,
        environment_label=environment_banner_label(),
        ui_theme=theme.key,
        theme_colors=dict(theme.colors),
        theme_palettes=theme_palettes,
        theme_editor_color_keys=list(list_editor_color_keys()),
        watermark_enabled=watermark_enabled,
        watermark_opacity=_safe_watermark_opacity(getattr(settings, "watermark_opacity", 0.16), default=0.16),
        watermark_offset_x=_safe_watermark_offset(getattr(settings, "watermark_offset_x", 0), minimum=-300, maximum=300, default=0),
        watermark_offset_y=_safe_watermark_offset(getattr(settings, "watermark_offset_y", 0), minimum=-220, maximum=220, default=0),
        watermark_zoom_percent=_safe_watermark_zoom_percent(getattr(settings, "watermark_zoom_percent", 100), default=100),
        watermark_url="/ui/watermark-image" if watermark_enabled else "",
    )


def _websocket_backend_supported() -> bool:
    return importlib.util.find_spec("websockets") is not None or importlib.util.find_spec("wsproto") is not None
