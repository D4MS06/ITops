"""Read-only overview adapters over the inventory's shared indexed query."""
from datetime import date
from collections import Counter

from monitoring.services.custom_service_schema import CUSTOM_SERVICE_CREDENTIAL_PURGE_KEYS
from monitoring.services.custom_service_index import normalize_record_query_filters


def dashboard_filters(service: dict, opening: dict) -> dict:
    fields = {field['field_key']: field for field in service.get('fields', [])
              if field.get('quick_filter') and field.get('field_key') not in CUSTOM_SERVICE_CREDENTIAL_PURGE_KEYS}
    values = {}
    for key, field in fields.items():
        if service.get('code') == 'emails' and key == 'type_compte':
            continue
        initial = field.get('quick_filter_default') or 'field_default'
        value = (str(date.today().year) if initial == 'current_year' and field.get('quick_filter_mode') == 'date_year'
                 else field.get('quick_filter_default_value', '') if initial == 'value'
                 else field.get('default_value', '') if initial == 'field_default' else '')
        if value is not None and value != '':
            values[key] = str(value)
    values.update(opening)
    return normalize_record_query_filters(service, values, strict=True)


def normalize_dashboard_indicators(service: dict, rows) -> list[dict]:
    if not isinstance(rows, list) or len(rows) > 2:
        raise ValueError('Une tuile accepte au maximum deux indicateurs complémentaires.')
    result = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError('Indicateur invalide.')
        label = str(row.get('label') or '').strip()
        field = str(row.get('field') or '').strip()
        value = str(row.get('value') or '').strip()
        if not label or len(label) > 80 or not value or len(value) > 500:
            raise ValueError('Chaque indicateur exige un libellé et une valeur de filtre.')
        dashboard_filters(service, {field: value})
        result.append({'id': f'indicator-{index}', 'label': label, 'field': field, 'value': value,
                       'attention': bool(row.get('attention', True))})
    return result


def network_equipment_overview(devices: list[dict], types: list[dict], opening: dict) -> dict:
    if set(opening) - {'device_type'}:
        raise ValueError('Filtre d’inventaire non pris en charge.')
    selected = str(opening.get('device_type') or '')
    catalog = {row['code']: row.get('label') or row['code'] for row in types}
    if selected and selected not in catalog:
        raise ValueError('Ce type d’équipement n’existe plus.')
    counts = Counter(str(row.get('device_type') or '') for row in devices if not selected or row.get('device_type') == selected)
    return {'status': 'ready', 'total': sum(counts.values()), 'total_label': 'équipements au total',
            'indicators': [{'id': f'type:{code}', 'label': label, 'value': counts[code], 'attention': False,
                            'filters': {'device_type': code}} for code, label in catalog.items()
                           if code in {'switch', 'server'} and (not selected or selected == code)]}


def directory_agents_overview(counts: dict, opening: dict) -> dict:
    if set(opening) - {'__directory_agent_view'}:
        raise ValueError('Filtre d’annuaire non pris en charge.')
    selected = opening.get('__directory_agent_view') or 'all'
    keys = {'all': 'total', 'active': 'active', 'disabled': 'disabled'}
    if selected not in keys:
        raise ValueError('Vue d’annuaire non prise en charge.')
    return {'status': 'ready', 'total': counts[keys[selected]],
            'total_label': {'all': 'agents au total', 'active': 'agents actifs', 'disabled': 'agents désactivés'}[selected],
            'indicators': [{'id': f'agents:{view}', 'label': label, 'value': counts[key] if selected in {'all', view} else 0, 'attention': False,
                            'filters': {'__directory_agent_view': view}, 'disabled': selected not in {'all', view}}
                           for view, key, label in [('active', 'active', 'Actifs')]]}


def build_dashboard_overview(store, modules: list[dict], entities: list[dict], authorize, resolve_service=None, native_overview=None) -> dict:
    """Never returns records, credentials, or totals from a role-hidden entity."""
    rows = {row['code']: row for row in modules if row.get('granted') and row.get('is_active') and not row.get('is_technical')}
    views = [(row['code'], row, {}) for row in rows.values()]
    views += [(f"entity:{entity['code']}:{view['module_code']}", rows[view['module_code']], view.get('filters', {}))
              for entity in entities for view in entity.get('modules', []) if view.get('module_code') in rows]
    result, cache, services = {}, {}, {}
    for view_id, module, opening in views:
        route = str(module.get('route_path') or '')
        if '#service=' not in route:
            if native_overview and module['code'] in {'network_equipment', 'directory_agents'}:
                try:
                    result[view_id] = native_overview(module['code'], opening)
                except Exception:
                    result[view_id] = {'total': None, 'indicators': [], 'status': 'unavailable'}
            continue
        code = route.split('#service=', 1)[1].split('&', 1)[0]
        try:
            if code not in services:
                authorize(code)
                services[code] = resolve_service(code) if resolve_service else store.get_custom_service(code=code)
            service = services[code]
            if not service:
                continue
            filters = dashboard_filters(service, opening)
            def count(criteria):
                key = (code, tuple(sorted((key, str(value)) for key, value in criteria.items())))
                if key not in cache:
                    cache[key] = int(store.query_custom_service_record_index(service_code=code, field_filters=criteria, count_only=True)['total'])
                return cache[key]
            total = count(filters)
            indicators = []
            for indicator in normalize_dashboard_indicators(service, service.get('tile_config', {}).get('dashboard_indicators', [])):
                # An indicator narrows the entity; it cannot replace its scope.
                key, value = indicator['field'], indicator['value']
                criteria = {**opening, key: value}
                conflict = key in opening and str(opening[key]).strip() not in {'', value}
                indicators.append({**indicator, 'value': 0 if conflict else count(dashboard_filters(service, criteria)),
                                   'filters': {key: value}, 'disabled': conflict})
            result[view_id] = {'total': total, 'indicators': indicators, 'status': 'ready'}
        except Exception:
            # One stale view or unavailable inventory must not erase the other cards.
            result[view_id] = {'total': None, 'indicators': [], 'status': 'unavailable'}
    return {'cards': result}
