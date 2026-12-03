from copy import deepcopy
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from monitoring.api.app import _register_admin_routes, _directory_agents_page
from monitoring.config.settings import NotificationSettings
from monitoring.services.dashboard_overview import build_dashboard_overview, dashboard_filters, normalize_dashboard_indicators, network_equipment_overview, directory_agents_overview
from monitoring.storage.mariadb_manager import MariaDBFileManager


def service():
    return {'code': 'copiers', 'fields': [
        {'field_key': 'site', 'label': 'Entité', 'field_kind': 'list', 'options': 'Mairie,Ecole', 'quick_filter': True, 'quick_filter_default': 'none'},
        {'field_key': 'status', 'field_kind': 'list', 'options': 'Actif,En attente', 'quick_filter': True, 'quick_filter_default': 'value', 'quick_filter_default_value': 'Actif'},
        {'field_key': 'password', 'quick_filter': True}],
        'tile_config': {'dashboard_indicators': [{'label': 'à traiter', 'field': 'status', 'value': 'En attente'}]}}


def test_scopes_and_indicators_reuse_index_and_never_return_records():
    calls = []
    def query(**kwargs):
        calls.append(kwargs)
        assert kwargs['count_only'] is True
        filters = kwargs['field_filters']
        return {'total': 4 if filters.get('site', {}).get('value') == 'Ecole' else 12, 'items': [{'secret': 'never return'}]}
    store = SimpleNamespace(get_custom_service=lambda **kw: service(), query_custom_service_record_index=query)
    modules = [{'code': 'service_copiers', 'granted': True, 'is_active': True, 'route_path': '/#service=copiers'},
               {'code': 'denied', 'granted': False, 'is_active': True, 'route_path': '/#service=hidden'},
               {'code': 'technical', 'granted': True, 'is_active': True, 'is_technical': True, 'route_path': '/#service=technical'}]
    entities = [{'code': 'school', 'modules': [{'module_code': 'service_copiers', 'filters': {'site': 'Ecole'}}]}]
    authorized = []
    result = build_dashboard_overview(store, modules, entities, authorized.append)['cards']
    assert set(result) == {'service_copiers', 'entity:school:service_copiers'}
    assert result['entity:school:service_copiers']['total'] == 4
    assert authorized == ['copiers']
    assert all(call['service_code'] == 'copiers' for call in calls)
    assert calls[-1]['field_filters']['site']['value'] == 'Ecole'
    assert calls[-1]['field_filters']['status']['value'] == 'En attente'
    assert 'secret' not in str(result) and 'items' not in str(result)


def test_invalid_or_denied_view_is_unavailable_without_unfiltered_fallback():
    calls = []
    store = SimpleNamespace(get_custom_service=lambda **kw: service(), query_custom_service_record_index=lambda **kw: calls.append(kw) or {'total': 3})
    module = {'code': 'copiers', 'granted': True, 'is_active': True, 'route_path': '#service=copiers'}
    entities = [{'code': 'school', 'modules': [{'module_code': 'copiers', 'filters': {'removed': 'Ecole'}}]}]
    result = build_dashboard_overview(store, [module], entities, lambda code: None)['cards']
    assert result['entity:school:copiers']['status'] == 'unavailable'
    assert all('removed' not in row['field_filters'] for row in calls)
    calls.clear()
    def deny(code):
        raise PermissionError('Denied')
    assert build_dashboard_overview(store, [module], entities, deny)['cards']['copiers']['total'] is None
    assert not calls


def test_empty_overrides_clear_defaults_and_indicator_cannot_escape_entity():
    assert dashboard_filters(service(), {'status': ''}) == {}
    calls = []
    store = SimpleNamespace(get_custom_service=lambda **kw: service(), query_custom_service_record_index=lambda **kw: calls.append(kw) or {'total': 7})
    module = {'code': 'copiers', 'granted': True, 'is_active': True, 'route_path': '#service=copiers'}
    entities = [{'code': 'active', 'modules': [{'module_code': 'copiers', 'filters': {'status': 'Actif'}}]}]
    result = build_dashboard_overview(store, [module], entities, lambda code: None)['cards']
    assert result['entity:active:copiers']['indicators'][0]['value'] == 0
    # Identical requests across cards share their count within the response.
    assert len(calls) == 2


@pytest.mark.parametrize('row', [
    {'label': 'Secret', 'field': 'password', 'value': 'hidden'},
    {'label': 'Invalid', 'field': 'site', 'value': 'Unknown'},
    {'label': '', 'field': 'site', 'value': 'Mairie'},
])
def test_indicator_validation_rejects_secrets_unknown_filters_and_incomplete_rows(row):
    with pytest.raises(ValueError):
        normalize_dashboard_indicators(service(), [row])


def test_overview_route_intersects_role_entities_and_sets_no_store(monkeypatch):
    document = {'entities': [{'code': code, 'label': code, 'modules': [{'module_code': 'copiers', 'filters': {}}]} for code in ['school', 'town']]}
    monkeypatch.setattr('monitoring.api.app.MariaDBSettingsStore', lambda store: SimpleNamespace(load_document=lambda key: deepcopy(document)))
    monkeypatch.setattr('monitoring.api.app.backfill_record_index', lambda **kw: None)
    captured = {}
    def build(store, modules, entities, authorize, **kwargs):
        captured['entities'] = entities
        return {'cards': {}}
    monkeypatch.setattr('monitoring.api.app.build_dashboard_overview', build)
    store = SimpleNamespace(list_subject_modules=lambda **kw: [{'code': 'copiers', 'granted': True, 'is_active': True}],
                            subject_navigation_entity_codes=lambda **kw: ['school'])
    app = FastAPI()
    _register_admin_routes(app, lambda: SimpleNamespace(logs=store), lambda: SimpleNamespace(subject='reader'))
    response = TestClient(app).get('/dashboard/overview')
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    assert [row['code'] for row in captured['entities']] == ['school']


def test_count_only_uses_parameterized_inventory_filters_without_loading_payloads(monkeypatch):
    statements = []
    cursor = SimpleNamespace(execute=lambda sql, params: statements.append((sql, params)), fetchone=lambda: (4,))
    manager = MariaDBFileManager.__new__(MariaDBFileManager)
    monkeypatch.setattr(manager, '_ensure_database', lambda: None)
    monkeypatch.setattr(manager, '_connect', lambda: nullcontext(SimpleNamespace(cursor=lambda: nullcontext(cursor))))
    result = manager.query_custom_service_record_index(service_code='copiers', count_only=True,
        field_filters={'site': {'mode': 'exact', 'value': 'Ecole', 'include_empty': False}})
    assert result['total'] == 4 and result['items'] == []
    assert len(statements) == 1 and 'COUNT(*)' in statements[0][0]
    assert 'Ecole' not in statements[0][0] and 'ecole' in statements[0][1]


def test_overview_uses_resolved_catalog_for_persisted_tile_config_and_shared_lists():
    resolved = []
    def resolve(code):
        resolved.append(code)
        return service()
    store = SimpleNamespace(query_custom_service_record_index=lambda **kw: {'total': 4})
    modules = [{'code': 'copiers', 'granted': True, 'is_active': True, 'route_path': '#service=copiers'}]
    cards = build_dashboard_overview(store, modules, [], lambda code: None, resolve_service=resolve)['cards']
    assert resolved == ['copiers']
    assert cards['copiers']['indicators'][0]['label'] == 'à traiter'


def test_network_primary_shortcuts_preserve_full_total_entity_filter_and_zero():
    devices = [{'device_type': code} for code in ['switch', 'switch', 'server', 'router']]
    types = [{'code': 'switch', 'label': 'Switches'}, {'code': 'server', 'label': 'Serveurs'}, {'code': 'router', 'label': 'Routeurs'}]
    result = network_equipment_overview(devices, types, {})
    assert result['total'] == 4  # Other types still contribute to the inventory total.
    assert [row['value'] for row in result['indicators']] == [2, 1]
    assert [row['id'] for row in result['indicators']] == ['type:switch', 'type:server']
    assert result['indicators'][1]['filters'] == {'device_type': 'server'}
    assert network_equipment_overview(devices[:2], types, {})['indicators'][1]['value'] == 0
    assert network_equipment_overview(devices, types, {'device_type': 'server'})['total'] == 1
    with pytest.raises(ValueError):
        network_equipment_overview(devices, types, {'device_type': 'removed'})


def test_agent_counts_use_same_projection_as_inventory_with_manual_secondary_and_technical_users():
    def entry(identifier, **payload):
        return {'external_id': identifier, 'payload': {'displayName': identifier, **payload}}
    entries = [entry('active'), entry('disabled', userAccountControl=514),
               entry('secondary', __sync_source_id='secondary'),
               entry('technical', distinguishedName='CN=robot,OU=Services techniques,DC=example,DC=test')]
    store = SimpleNamespace(list_sync_source_cache_entries=lambda **kw: entries,
        list_manual_directory_users=lambda **kw: [{'id': 'manual', 'display_name': 'Manuel'}, {'id': 'trash', 'sync_status': 'trashed'}])
    settings = NotificationSettings(active_directory_sync_technical_accounts=True,
                                    active_directory_base_dn='DC=example,DC=test',
                                    active_directory_technical_accounts_ou_dn='OU=Services techniques,DC=example,DC=test')
    api = SimpleNamespace(logs=store, settings_service=SimpleNamespace(get=lambda: settings))
    counts = _directory_agents_page(api=api, view='all', export_all=True, count_only=True)
    assert counts == {'total': 3, 'active': 2, 'disabled': 1}
    assert _directory_agents_page(api=api, view='all', export_all=True)['total'] == counts['total']
    summary = directory_agents_overview(counts, {})
    assert summary['total'] == 3
    assert [(row['id'], row['value']) for row in summary['indicators']] == [('agents:active', 2)]
    scoped = directory_agents_overview(counts, {'__directory_agent_view': 'active'})
    assert scoped['total'] == 2 and scoped['indicators'][0]['disabled'] is False
    disabled = directory_agents_overview(counts, {'__directory_agent_view': 'disabled'})
    assert disabled['total'] == 1 and disabled['indicators'][0]['disabled'] is True
    assert disabled['indicators'][0]['value'] == 0


def test_native_summary_provider_requires_granted_active_module_and_receives_entity_scope():
    calls = []
    modules = [{'code': code, 'granted': granted, 'is_active': True, 'route_path': '/'+code}
               for code, granted in [('network_equipment', True), ('directory_agents', False)]]
    entities = [{'code': 'school', 'modules': [{'module_code': 'network_equipment', 'filters': {'device_type': 'server'}}]}]
    def provider(code, opening):
        calls.append((code, opening))
        return {'status': 'ready', 'total': 2}
    result = build_dashboard_overview(SimpleNamespace(), modules, entities, lambda code: None, native_overview=provider)['cards']
    assert set(result) == {'network_equipment', 'entity:school:network_equipment'}
    assert calls == [('network_equipment', {}), ('network_equipment', {'device_type': 'server'})]
