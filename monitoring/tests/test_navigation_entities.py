from contextlib import nullcontext
from copy import deepcopy
import os
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from monitoring.api.app import _register_admin_routes
from monitoring.services.navigation_entities import normalize_entities, module_filter_catalog, visible_entities
from monitoring.storage.mariadb_manager import MariaDBFileManager
from monitoring.storage.mariadb_settings import MariaDBSettingsStore


def store():
    modules = [{"code":"service_copieur","label":"Copieurs","is_active":True,"route_path":"/#service=copieur","granted":True},
               {"code":"denied","label":"Interdit","is_active":True,"route_path":"/denied","granted":False}]
    return SimpleNamespace(list_auth_modules=lambda:modules,list_subject_modules=lambda **kw:modules,
        subject_navigation_entity_codes=lambda **kw:None,
        subject_has_auth_role=lambda **kw:kw["subject"]=="admin",
        get_custom_service=lambda **kw:{"fields":[{"field_key":"site","label":"Site","field_kind":"list","options":"Mairie,Ecole","quick_filter":True}]})


def entities():
    return [{"code":code,"label":label,"modules":[{"module_code":"service_copieur","filters":{"site":label}}]}
            for code,label in [("mairie","Mairie"),("ecole","Ecole")]]


def test_many_to_many_views_validate_default_filters_without_granting_rights():
    catalog=module_filter_catalog(store())
    rows=normalize_entities(entities(),catalog)
    assert rows[0]["modules"][0]["filters"]=={"site":"Mairie"}
    assert rows[1]["modules"][0]["filters"]=={"site":"Ecole"}
    assert visible_entities({"entities":rows},[])==[]
    rows[0]["modules"].append({"module_code":"denied","filters":{}})
    visible=visible_entities({"entities":rows},store().list_subject_modules())
    assert len(visible)==2 and len(visible[0]["modules"])==1


@pytest.mark.parametrize("change", ["duplicate_entity","duplicate_module","unknown_module","unknown_filter","bad_value","bad_entity"])
def test_invalid_navigation_is_rejected(change):
    rows=entities()
    if change=="duplicate_entity":rows[1]["code"]="mairie"
    if change=="duplicate_module":rows[0]["modules"]*=2
    if change=="unknown_module":rows[0]["modules"][0]["module_code"]="missing"
    if change=="unknown_filter":rows[0]["modules"][0]["filters"]={"password":"secret"}
    if change=="bad_value":rows[0]["modules"][0]["filters"]={"site":"Unknown"}
    if change=="bad_entity":rows[0]=None
    with pytest.raises(ValueError):normalize_entities(rows,module_filter_catalog(store()))


def test_explicit_empty_filter_clears_a_module_default():
    rows=entities();rows[0]["modules"][0]["filters"]={"site":""}
    assert normalize_entities(rows,module_filter_catalog(store()))[0]["modules"][0]["filters"]=={"site":""}


def test_entity_colors_validate_roundtrip_and_preserve_legacy_clients():
    rows = entities()
    rows[0]['color'] = '#AABBCC'
    normalized = normalize_entities(rows, module_filter_catalog(store()))
    assert normalized[0]['color'] == '#aabbcc'
    assert normalized[1]['color'] == '#eab308'
    legacy = entities()
    assert normalize_entities(legacy, module_filter_catalog(store()), normalized)[0]['color'] == '#aabbcc'
    assert visible_entities({'entities': normalized}, store().list_subject_modules())[0]['color'] == '#aabbcc'
    for invalid in ['red', '#123', 'url(secret)', None]:
        rows[0]['color'] = invalid
        with pytest.raises(ValueError):
            normalize_entities(rows, module_filter_catalog(store()))


def test_schema_changes_allow_incremental_repair_without_silently_clearing_other_views():
    previous=entities()
    catalog=module_filter_catalog(store());catalog[0]['fields']=[]
    changed=deepcopy(previous);changed[0]['modules'][0]['filters']={}
    result=normalize_entities(changed,catalog,previous)
    assert result[0]['modules'][0]['filters']=={}
    assert result[1]['modules'][0]['filters']=={'site':'Ecole'}
    changed[1]['modules'][0]['filters']={'site':'new value'}
    with pytest.raises(ValueError):normalize_entities(changed,catalog,previous)


def test_routes_authorization_validation_and_concurrent_save(monkeypatch):
    document={"revision":0,"entities":[]}
    class Settings:
        def __init__(self,*args):pass
        def load_document(self,*args):return deepcopy(document)
        def save_versioned_document(self,_key,payload,expected_revision):
            if expected_revision!=document["revision"]:raise ValueError("Navigation modifiée")
            document.update(deepcopy(payload),revision=expected_revision+1)
            return deepcopy(document)
    monkeypatch.setattr("monitoring.api.app.MariaDBSettingsStore",Settings)
    actor={"subject":"reader"};api=SimpleNamespace(logs=store());app=FastAPI()
    _register_admin_routes(app,lambda:api,lambda:SimpleNamespace(**actor))
    client=TestClient(app)
    payload={"revision":0,"entities":entities()}
    assert client.put('/admin/navigation/entities',json=payload).status_code==403
    actor['subject']='admin'
    assert client.get('/admin/navigation/entities').json()['catalog'][0]['fields'][0]['key']=='site'
    response=client.put('/admin/navigation/entities',json=payload)
    assert response.status_code==200 and response.json()['revision']==1
    assert client.put('/admin/navigation/entities',json=payload).status_code==409
    actor['subject']='reader'
    assert len(client.get('/navigation/entities').json()['entities'])==2
    assert client.get('/admin/navigation/entities').status_code==403


@pytest.mark.skipif(os.getenv('ITOPS_TEST_MARIADB')!='1',reason='requires ITops MariaDB')
def test_versioned_document_uses_existing_settings_table_and_preserves_other_keys(monkeypatch):
    manager=MariaDBFileManager()
    with manager._connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute('CREATE TEMPORARY TABLE app_settings(setting_key VARCHAR(191) PRIMARY KEY,payload_json LONGTEXT NOT NULL)')
            cursor.execute("INSERT INTO app_settings VALUES ('unrelated','{\"untouched\":true}')")
        conn.commit()
        monkeypatch.setattr(manager,'_ensure_database',lambda:None)
        monkeypatch.setattr(manager,'_open_connection',lambda:nullcontext(conn))
        settings=MariaDBSettingsStore(manager)
        assert settings.load_document('module_navigation') is None
        saved=settings.save_versioned_document('module_navigation',{'entities':entities()},expected_revision=0)
        assert saved['revision']==1
        with pytest.raises(ValueError):settings.save_versioned_document('module_navigation',{'entities':[]},expected_revision=0)
        assert settings.load_document('module_navigation')['entities']==entities()
        assert settings.load_document('unrelated')=={'untouched':True}
