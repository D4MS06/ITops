"""Shared permission contract for every ITops module."""
from __future__ import annotations

from collections.abc import Iterable
from hashlib import sha1
import json


FOLLOWUP_NOTIFICATION_PERMISSION = "notifications_followup"

SSH_PERMISSION_LABELS = {
    "ssh_connect": "Ouvrir un terminal SSH",
    "ssh_elevate": "Passer administrateur dans le terminal SSH",
    "ssh_role_admin": "Autoriser l’élévation sur tout le périmètre SSH nominatif du rôle",
    "ssh_manage_privileges": "Configurer les accès nominatifs et sudo",
    "ssh_manage_keys": "Gerer les cles SSH",
    "ssh_deploy_keys": "Deployer les cles SSH",
    "ssh_verify_hosts": "Valider les empreintes SSH",
}

MODULE_PERMISSION_CODES = (
    "read",
    "create",
    "update",
    "delete",
    "import",
    "export",
    "credentials_view",
    "credentials_manage",
    "configure",
    FOLLOWUP_NOTIFICATION_PERMISSION,
    *SSH_PERMISSION_LABELS,
)

# Sensitive capabilities must always be explicitly assigned.
MODULE_ACCESS_PERMISSION_CODES = tuple(
    code for code in MODULE_PERMISSION_CODES
    if code != FOLLOWUP_NOTIFICATION_PERMISSION and code not in SSH_PERMISSION_LABELS
)

MODULE_PERMISSION_LABELS = {
    **SSH_PERMISSION_LABELS,
    "read": "Lecture",
    "create": "Creer",
    "update": "Modifier",
    "delete": "Supprimer",
    "import": "Importer",
    "export": "Exporter",
    "credentials_view": "Voir les identifiants et mots de passe",
    "credentials_manage": "Modifier les identifiants et mots de passe",
    "configure": "Configurer le module",
    FOLLOWUP_NOTIFICATION_PERMISSION: "Recevoir les notifications de suivi",
}

ROLE_TEMPLATE_PERMISSIONS = {
    "administrator": (*MODULE_ACCESS_PERMISSION_CODES, FOLLOWUP_NOTIFICATION_PERMISSION),
    "business_manager": ("read", "create", "update", "delete", "import", "export"),
    "technician": ("read", "create", "update", "credentials_view", "credentials_manage"),
    "reader": ("read",),
}


def custom_service_module_code(service_code: object) -> str:
    """Return the canonical RBAC module code for a custom service.

    Custom-service codes are unconstrained user data, while auth-module codes
    are bounded.  The digest keeps the resulting code stable and unique when
    two long codes share the same prefix.
    """
    normalized = str(service_code or "").strip().lower() or "service"
    if normalized == "emails":
        return "service_emails"
    digest = sha1(normalized.encode("utf-8")).hexdigest()[:8]
    safe_base = "".join(character if character.isalnum() or character == "_" else "_" for character in normalized)
    max_base_len = max(1, 64 - len("service_") - len("_") - len(digest))
    return f"service_{safe_base[:max_base_len]}_{digest}"


def relation_entity_module_code(service_code: str) -> str:
    normalized = str(service_code or "").strip().lower()
    return {"utilisateurs": "directory_agents", "services": "directory_services"}.get(
        normalized, custom_service_module_code(normalized),
    )


def normalize_module_permissions(values: Iterable[object] | None, *, legacy_grant: bool = False) -> list[str]:
    """Return supported capabilities in the stable display order.

    Existing role/module links have no capability payload.  They keep their
    historical full access until an administrator explicitly saves the role.
    """
    requested = {str(value or "").strip().lower() for value in (values or [])} & set(MODULE_PERMISSION_CODES)
    if legacy_grant and not requested:
        requested = set(MODULE_ACCESS_PERMISSION_CODES)
    if "credentials_manage" in requested:
        requested.add("credentials_view")
    if requested - {"read"}:
        requested.add("read")
    return [permission for permission in MODULE_PERMISSION_CODES if permission in requested]


def decode_module_permissions(raw_permissions: object) -> list[str]:
    """Only the old empty-object marker represents a legacy full grant."""
    raw = "" if raw_permissions is None else str(raw_permissions).strip()
    if raw in {"", "{}"}:
        return list(MODULE_ACCESS_PERMISSION_CODES)
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    return normalize_module_permissions(parsed) if isinstance(parsed, list) else []


def permissions_allow(values: Iterable[object] | None, permission: str) -> bool:
    return str(permission or "").strip().lower() in set(normalize_module_permissions(values))


def effective_module_permissions(
    role_permissions: Iterable[object] | None,
    *,
    is_owner: bool = False,
    is_admin: bool = False,
) -> list[str]:
    """Combine shared role rights with account ownership or global administration."""
    permissions = normalize_module_permissions(role_permissions)
    if is_owner or is_admin:
        return [code for code in MODULE_PERMISSION_CODES if code in MODULE_ACCESS_PERMISSION_CODES or code in permissions]
    return permissions


def can_manage_owned_custom_service(*, subject: str, owner_subject: str, is_admin: bool, granted_permissions: Iterable[str], permission: str) -> bool:
    """A module owner keeps definition control after a role change."""
    del granted_permissions, permission
    if str(subject or "").strip().lower() == "sa" or is_admin:
        return True
    owner = str(owner_subject or "").strip().lower()
    actor = str(subject or "").strip().lower()
    return bool(owner and owner == actor)
