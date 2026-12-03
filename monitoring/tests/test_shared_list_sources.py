from copy import deepcopy
from contextlib import nullcontext

import pytest

from monitoring.api.schemas import CustomServiceFieldResponse
from monitoring.services.custom_service_schema import validate_record_values
from monitoring.services.shared_list_sources import (
    ENTITIES_LIST_CODE, entity_items, entity_list, resolve_field_options, validate_entity_removal,
    validate_source_defaults,
)
from monitoring.storage.mariadb_manager import MariaDBFileManager
from monitoring.tests.test_custom_service_owner_routes import _client


def field():
    return {"field_key": "entite", "label": "Entité", "field_kind": "list",
            "list_source_kind": "shared", "shared_list_code": ENTITIES_LIST_CODE,
            "quick_filter": True}


@pytest.fixture
def document(monkeypatch):
    data = {"entities": [{"code": "ecole", "label": "École, primaire"},
                         {"code": "mairie", "label": "Mairie"}]}
    monkeypatch.setattr("monitoring.storage.mariadb_settings.MariaDBSettingsStore.load_document",
                        lambda self, key: deepcopy(data))
    return data


def test_internal_source_is_live_and_preserves_codes_after_rename(document):
    manager = MariaDBFileManager()
    fields = resolve_field_options(manager, [field()])
    assert fields[0]["options"] == "ecole,mairie"
    assert fields[0]["option_labels"]["ecole"] == "École, primaire"
    assert CustomServiceFieldResponse(**fields[0]).option_labels == fields[0]["option_labels"]
    values = validate_record_values(fields=fields, values={"entite": "ecole"}, fill_defaults=False)
    document["entities"][0]["label"] = "Écoles municipales"
    refreshed = resolve_field_options(manager, [field()])
    assert refreshed[0]["option_labels"][values["entite"]] == "Écoles municipales"
    assert refreshed[0]["options"] == fields[0]["options"]
    document["entities"].append({"code": "centre", "label": "Centre"})
    assert len(manager.list_shared_list_items(list_code=ENTITIES_LIST_CODE)) == 3


def test_catalog_exposes_internal_source_without_persisting_a_copy(document, monkeypatch):
    manager = MariaDBFileManager()
    class Cursor:
        def execute(self, *args): pass
        def fetchall(self): return []
    class Connection:
        def cursor(self): return nullcontext(Cursor())
    monkeypatch.setattr(manager, "_ensure_database", lambda: None)
    monkeypatch.setattr(manager, "_connect", lambda: nullcontext(Connection()))
    assert manager.list_shared_lists() == [entity_list(manager)]
    assert manager.get_shared_list(code=ENTITIES_LIST_CODE)["is_dynamic"]


def test_legacy_lists_still_store_labels_and_failures_are_not_silenced(document):
    class Store:
        def list_shared_list_items(self, **kw):
            return [{"code": "a", "label": " Actif "}, {"code": "old", "label": "Ancien", "is_active": False},
                    {"code": "empty", "label": " "}]
    legacy = {**field(), "shared_list_code": "statuts"}
    resolved = resolve_field_options(Store(), [legacy])[0]
    assert resolved["options"] == "Actif" and resolved["option_labels"] == {}
    assert legacy.get("options") is None
    class Broken:
        def list_shared_list_items(self, **kw): raise RuntimeError("unavailable")
    with pytest.raises(RuntimeError): resolve_field_options(Broken(), [field()])


def test_invalid_or_empty_entity_source_rejects_record_values(document):
    for value in ["École, primaire", "unknown"]:
        with pytest.raises(ValueError):
            validate_record_values(fields=resolve_field_options(MariaDBFileManager(), [field()]),
                                   values={"entite": value}, fill_defaults=False)
    document["entities"] = []
    with pytest.raises(ValueError):
        validate_record_values(fields=resolve_field_options(MariaDBFileManager(), [field()]),
                               values={"entite": "ecole"}, fill_defaults=False)


def test_source_defaults_are_validated_against_live_codes(document):
    store = MariaDBFileManager()
    validate_source_defaults(resolve_field_options(store, [{**field(), "default_value": "ecole"}]))
    for settings in [{"default_value": "École"},
                     {"quick_filter_default": "value", "quick_filter_default_value": "unknown"}]:
        with pytest.raises(ValueError, match="entité existante"):
            validate_source_defaults(resolve_field_options(store, [{**field(), **settings}]))


def test_fields_using_the_same_source_load_it_once_and_keep_independent_labels(document):
    calls = []

    class Store:
        def list_shared_list_items(self, *, list_code):
            calls.append(list_code)
            return entity_items(self)

    fields = resolve_field_options(Store(), [field(), {**field(), "field_key": "autre_entite"}])
    assert calls == [ENTITIES_LIST_CODE]
    assert fields[0]["options"] == fields[1]["options"] == "ecole,mairie"
    fields[0]["option_labels"]["ecole"] = "Changed"
    assert fields[1]["option_labels"]["ecole"] == "École, primaire"


def test_storage_forbids_internal_source_writes():
    manager = MariaDBFileManager()
    calls = [lambda: manager.save_shared_list(code=ENTITIES_LIST_CODE, label="X", is_system=False, sort_order=1),
             lambda: manager.delete_shared_list(code=ENTITIES_LIST_CODE),
             lambda: manager.save_shared_list_item(list_code=ENTITIES_LIST_CODE, code="x", label="X", is_active=True, sort_order=1),
             lambda: manager.delete_shared_list_item(list_code=ENTITIES_LIST_CODE, code="ecole")]
    for call in calls:
        with pytest.raises(ValueError, match="liste dynamique"): call()


def test_entity_removal_is_blocked_while_a_module_uses_the_source(document):
    class Store:
        def list_custom_services(self): return [{"label": "Copieurs", "fields": [field()]}]
    previous = document["entities"]
    validate_entity_removal(Store(), previous, [{**row, "label": "Renommée"} for row in previous])
    with pytest.raises(ValueError, match="Copieurs"):
        validate_entity_removal(Store(), previous, previous[1:])


def test_api_resolves_entity_codes_and_forbids_mutations(document):
    client, store, actor = _client()
    actor["subject"] = "admin-user"
    store.rows["existing"]["fields"] = [field()]
    store.list_shared_lists = lambda: [entity_list(store)]
    store.list_shared_list_items = lambda **kw: entity_items(store)
    store.save_shared_list = lambda **kw: pytest.fail("must not persist source")
    assert client.get('/admin/shared-lists').json()[0]["is_dynamic"]
    response = client.get('/admin/custom-services')
    assert response.status_code == 200, response.text
    assert response.json()[0]["fields"][0]["option_labels"]["ecole"] == "École, primaire"
    prefix = f'/admin/shared-lists/{ENTITIES_LIST_CODE}'
    assert client.get(prefix + '/items').json()[0]["code"] == "ecole"
    store.list_auth_modules = lambda: [{"code": "service_existing", "route_path": "/#service=existing"}]
    catalog = client.get('/admin/navigation/entities').json()['catalog']
    assert catalog[0]['fields'][0]['options'] == ['ecole', 'mairie']
    assert catalog[0]['fields'][0]['option_labels']['ecole'] == 'École, primaire'
    response = client.put('/admin/navigation/entities', json={"revision": 0, "entities": document['entities'][1:]})
    assert response.status_code == 422 and 'Suppression impossible' in response.text
    for method, path, payload in [('put', prefix, {"label": "X"}), ('delete', prefix, None),
                                  ('post', prefix + '/items', {"label": "X"}),
                                  ('put', prefix + '/items/ecole', {"label": "X"}),
                                  ('delete', prefix + '/items/ecole', None)]:
        response = client.request(method, path, **({"json": payload} if payload else {}))
        assert response.status_code == 409, response.text
