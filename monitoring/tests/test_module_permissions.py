from monitoring.services.module_permissions import (
    ROLE_TEMPLATE_PERMISSIONS,
    SSH_PERMISSION_LABELS,
    MODULE_ACCESS_PERMISSION_CODES,
    FOLLOWUP_NOTIFICATION_PERMISSION,
    can_manage_owned_custom_service,
    custom_service_module_code,
    decode_module_permissions,
    effective_module_permissions,
    normalize_module_permissions,
)


def test_legacy_module_grant_keeps_full_access_during_migration():
    assert normalize_module_permissions([], legacy_grant=True) == list(MODULE_ACCESS_PERMISSION_CODES)
    assert decode_module_permissions("{}") == list(MODULE_ACCESS_PERMISSION_CODES)
    assert decode_module_permissions("[]") == []
    assert decode_module_permissions("invalid") == []
    assert decode_module_permissions(0) == []


def test_module_permissions_require_read_and_credential_view_for_management():
    assert normalize_module_permissions(["credentials_manage", "update"]) == [
        "read",
        "update",
        "credentials_view",
        "credentials_manage",
    ]


def test_custom_service_module_code_matches_the_rbac_catalogue_contract():
    assert custom_service_module_code("emails") == "service_emails"
    assert custom_service_module_code("marches") == "service_marches_ffbc0b30"


def test_module_definition_management_follows_ownership_not_builder_grants():
    allowed = dict(subject="alice", owner_subject="alice", is_admin=False, granted_permissions=[])
    assert can_manage_owned_custom_service(**allowed, permission="update")
    assert can_manage_owned_custom_service(**allowed, permission="delete")
    assert not can_manage_owned_custom_service(**{**allowed, "subject": "bob"}, permission="update")
    assert not can_manage_owned_custom_service(**{**allowed, "owner_subject": ""}, permission="update")
    assert can_manage_owned_custom_service(**{**allowed, "subject": "admin-user", "is_admin": True}, permission="delete")
    assert can_manage_owned_custom_service(subject="sa", owner_subject="", is_admin=False, granted_permissions=[], permission="delete")


def test_effective_permissions_are_role_rights_plus_personal_ownership_or_admin():
    assert effective_module_permissions(["read"]) == ["read"]
    assert effective_module_permissions(["read"], is_owner=True) == list(MODULE_ACCESS_PERMISSION_CODES)
    assert effective_module_permissions([], is_admin=True) == list(MODULE_ACCESS_PERMISSION_CODES)
    assert effective_module_permissions([FOLLOWUP_NOTIFICATION_PERMISSION], is_admin=True) == list(ROLE_TEMPLATE_PERMISSIONS["administrator"])
    assert normalize_module_permissions([FOLLOWUP_NOTIFICATION_PERMISSION]) == ["read", FOLLOWUP_NOTIFICATION_PERMISSION]
    assert normalize_module_permissions(["unknown_permission"]) == []


def test_ssh_permissions_require_explicit_grants():
    for grants in [decode_module_permissions("{}"), effective_module_permissions([], is_admin=True),
                   effective_module_permissions([], is_owner=True), *ROLE_TEMPLATE_PERMISSIONS.values()]:
        assert not set(grants).intersection(SSH_PERMISSION_LABELS)
    for code in SSH_PERMISSION_LABELS:
        assert effective_module_permissions([code]) == ["read", code]
        assert code in effective_module_permissions([code], is_admin=True)
