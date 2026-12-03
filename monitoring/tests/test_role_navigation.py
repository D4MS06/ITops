from contextlib import nullcontext
from copy import deepcopy
import os
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from monitoring.api.app import _register_admin_routes
from monitoring.services.navigation_entities import combine_role_entities, decode_role_entities, visible_entities
from monitoring.storage.mariadb_manager import MariaDBFileManager


def test_role_visibility_union_legacy_and_explicit_empty_selection():
    assert decode_role_entities(None) is None
    assert decode_role_entities('invalid') == []
    assert decode_role_entities('{}') == []
    assert combine_role_entities([]) == []
    assert combine_role_entities([[],['ecole'],['mairie','ecole']]) == ['ecole','mairie']
    assert combine_role_entities([['ecole'],None]) is None
    document={'entities':[{'code':code,'label':code,'modules':[{'module_code':'copier','filters':{}}]} for code in ['mairie','ecole']]}
    modules=[{'code':'copier','granted':True,'is_active':True}]
    assert [row['code'] for row in visible_entities(document,modules,['ecole'])] == ['ecole']
    assert visible_entities(document,modules,[]) == []
    assert visible_entities(document,[],['ecole']) == []
    assert modules == [{'code':'copier','granted':True,'is_active':True}]


def test_role_api_roundtrip_omitted_field_and_version_conflict(monkeypatch):
    document={'entities':[{'code':'mairie'},{'code':'ecole'}]}
    class Settings:
        def __init__(self,*args):pass
        def load_document(self,*args):return document
    monkeypatch.setattr('monitoring.api.app.MariaDBSettingsStore',Settings)
    roles={};actor={'subject':'admin'}
    def save(**kwargs):roles[kwargs['code']]={**roles.get(kwargs['code'],{}),**deepcopy(kwargs)}
    logs=SimpleNamespace(save_auth_role=save,list_auth_roles=lambda:list(roles.values()),subject_has_auth_role=lambda **kw:kw['subject']=='admin')
    app=FastAPI();_register_admin_routes(app,lambda:SimpleNamespace(logs=logs),lambda:SimpleNamespace(**actor))
    client=TestClient(app)
    body={'code':'school','label':'Ecole','module_codes':['copier'],'module_permissions':{'copier':['read']},'navigation_entity_codes':['ecole']}
    response=client.post('/admin/roles',json=body)
    assert response.status_code==200,response.text
    saved=response.json();assert saved['navigation_entity_codes']==['ecole']
    assert saved['module_permissions']=={'copier':['read']}
    body.update(version_token=saved['version_token'],navigation_entity_codes=['missing'])
    assert client.put('/admin/roles/school',json=body).status_code==422
    del body['navigation_entity_codes'];body['label']='Renamed'
    response=client.put('/admin/roles/school',json=body)
    assert response.status_code==200 and response.json()['navigation_entity_codes']==['ecole']
    body.update(version_token=response.json()['version_token'],navigation_entity_codes=[])
    response=client.put('/admin/roles/school',json=body)
    assert response.status_code==200 and response.json()['navigation_entity_codes']==[]
    assert response.json()['module_permissions']=={'copier':['read']}
    assert client.put('/admin/roles/school',json=body).status_code==409
    actor['subject']='reader'
    assert client.post('/admin/roles',json=body).status_code==403


@pytest.mark.skipif(os.getenv('ITOPS_TEST_MARIADB')!='1',reason='requires ITops MariaDB')
def test_persisted_role_navigation_inherits_without_changing_module_permissions(monkeypatch):
    manager=MariaDBFileManager()
    with manager._connect() as conn:
        with conn.cursor() as c:
            c.execute('CREATE TEMPORARY TABLE auth_roles(code VARCHAR(64) PRIMARY KEY,label VARCHAR(191),is_system TINYINT,sort_order INT,navigation_entities_json LONGTEXT NULL)')
            c.execute('CREATE TEMPORARY TABLE auth_role_modules(role_code VARCHAR(64),module_code VARCHAR(64),permissions_json LONGTEXT,PRIMARY KEY(role_code,module_code))')
            c.execute('CREATE TEMPORARY TABLE auth_users(subject VARCHAR(255) PRIMARY KEY,is_active TINYINT)')
            c.execute('CREATE TEMPORARY TABLE auth_user_roles(subject VARCHAR(255),role_code VARCHAR(64),PRIMARY KEY(subject,role_code))')
            c.execute('CREATE TEMPORARY TABLE auth_modules(code VARCHAR(64) PRIMARY KEY,label VARCHAR(191),route_path VARCHAR(191),is_active TINYINT,sort_order INT)')
            c.execute('CREATE TEMPORARY TABLE custom_services(code VARCHAR(64),owner_subject VARCHAR(255))')
            c.execute("INSERT INTO auth_users VALUES ('viewer',1)")
            c.execute("INSERT INTO auth_modules VALUES ('copier','Copiers','/copiers',1,1)")
        conn.commit()
        monkeypatch.setattr(manager,'_ensure_database',lambda:None)
        monkeypatch.setattr(manager,'_open_connection',lambda:nullcontext(conn))
        grant=dict(module_codes=['copier'],module_permissions={'copier':['read','update']})
        manager.save_auth_role(code='school',label='School',navigation_entity_codes=['ecole'],**grant)
        manager.save_auth_role(code='town',label='Town',navigation_entity_codes=['mairie'],**grant)
        with conn.cursor() as c:c.execute("INSERT INTO auth_user_roles VALUES ('viewer','school')")
        conn.commit()
        assert manager.subject_navigation_entity_codes(subject='viewer')==['ecole']
        assert manager.subject_has_module_permission(subject='viewer',module_code='copier',permission='update')
        with conn.cursor() as c:c.execute("INSERT INTO auth_user_roles VALUES ('viewer','town')")
        conn.commit()
        assert manager.subject_navigation_entity_codes(subject='viewer')==['ecole','mairie']
        manager.save_auth_role(code='school',label='School',navigation_entity_codes=[],**grant)
        assert manager.subject_navigation_entity_codes(subject='viewer')==['mairie']
        assert manager.subject_has_module_permission(subject='viewer',module_code='copier',permission='update')
        with conn.cursor() as c:c.execute("DELETE FROM auth_user_roles WHERE subject='viewer' AND role_code='town'")
        conn.commit()
        assert manager.subject_navigation_entity_codes(subject='viewer')==[]
        assert manager.subject_has_module_permission(subject='viewer',module_code='copier',permission='update')
        with conn.cursor() as c:c.execute("INSERT INTO auth_user_roles VALUES ('viewer','town')")
        conn.commit()
        manager.save_auth_role(code='town',label='Renamed',**grant)
        assert manager.subject_navigation_entity_codes(subject='viewer')==['mairie']
        assert next(row for row in manager.list_auth_roles() if row['code']=='school')['navigation_entity_codes']==[]
        manager.save_auth_role(code='legacy',label='Legacy',module_codes=[])
        with conn.cursor() as c:c.execute("INSERT INTO auth_user_roles VALUES ('viewer','legacy')")
        conn.commit()
        assert manager.subject_navigation_entity_codes(subject='viewer') is None
        with conn.cursor() as c:c.execute("UPDATE auth_users SET is_active=0 WHERE subject='viewer'")
        conn.commit()
        assert manager.subject_navigation_entity_codes(subject='viewer')==[]
