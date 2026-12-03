"""Live internal sources exposed through the shared-list contract."""

ENTITIES_LIST_CODE = "system_navigation_entities"


def is_entity_field(field: dict) -> bool:
    return (
        field.get("field_kind") == "list"
        and field.get("list_source_kind") == "shared"
        and str(field.get("shared_list_code") or "").strip().lower() == ENTITIES_LIST_CODE
    )


def entity_items(store) -> list[dict]:
    from monitoring.storage.mariadb_settings import MariaDBSettingsStore
    document = MariaDBSettingsStore(store).load_document("module_navigation") or {}
    return [{"list_code": ENTITIES_LIST_CODE, "code": row["code"], "label": row["label"],
             "is_active": True, "sort_order": index * 10}
            for index, row in enumerate(document.get("entities", []))]


def entity_list(store) -> dict:
    return {"code": ENTITIES_LIST_CODE, "label": "Entités de l’application", "is_system": True,
            "is_dynamic": True, "source_kind": "navigation_entities", "sort_order": -10,
            "item_count": len(entity_items(store))}


def require_editable_list(code: str) -> None:
    if str(code or "").strip().lower() == ENTITIES_LIST_CODE:
        raise ValueError("Cette liste dynamique est gérée dans Configuration > Entités et navigation.")


def resolve_field_options(store, fields: list[dict]) -> list[dict]:
    """Keep legacy shared lists label-based; internal sources use stable codes."""
    cache: dict[str, tuple[str, dict[str, str]]] = {}
    result = []
    for source in fields or []:
        field = dict(source)
        code = str(field.get("shared_list_code") or "").strip().lower()
        if field.get("field_kind") == "list" and field.get("list_source_kind") == "shared" and code:
            if code not in cache:
                items = [item for item in store.list_shared_list_items(list_code=code)
                         if item.get("is_active", True) and str(item.get("label") or "").strip()]
                dynamic = code == ENTITIES_LIST_CODE
                options = ",".join(str(item["code"] if dynamic else item["label"]).strip() for item in items)
                labels = {item["code"]: item["label"] for item in items} if dynamic else {}
                cache[code] = options, labels
            options, labels = cache[code]
            field["options"] = options
            field["option_labels"] = dict(labels)
        result.append(field)
    return result


def validate_source_defaults(fields: list[dict]) -> None:
    for field in fields:
        if not is_entity_field(field):
            continue
        allowed = set(field.get("option_labels", {}))
        values = [field.get("default_value")]
        if field.get("quick_filter_default") == "value":
            values.append(field.get("quick_filter_default_value"))
        if any(value and value not in allowed for value in values):
            raise ValueError(f"La valeur par défaut du champ {field.get('label')} doit référencer une entité existante.")


def validate_entity_removal(store, previous: list[dict], entities: list[dict]) -> None:
    removed = {row["code"] for row in previous} - {row["code"] for row in entities}
    if not removed:
        return
    for service in getattr(store, "list_custom_services", lambda: [])():
        if any(is_entity_field(field) for field in service.get("fields", [])):
            label = service.get("label") or service.get("code")
            raise ValueError(
                f"Suppression impossible : la source Entités est utilisée par un champ du module {label}. "
                "Retirez cette référence avant de supprimer une entité."
            )
