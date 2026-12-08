import asyncio
import os
from contextlib import nullcontext
from email.utils import parseaddr
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from fastapi import FastAPI
from fastapi.testclient import TestClient

from monitoring.api.app import _execute_notification_task, _register_settings_routes, _register_admin_routes
from monitoring.api.schemas import NotificationTemplateUpsertRequest
from monitoring.config.settings import NotificationSettings
from monitoring.services.mail_templates import mail_template_settings
from monitoring.services.monitoring_service import MonitoringService
from monitoring.services.provider_requests import prepare_mail_provider_request
from monitoring.storage.mariadb_manager import MariaDBFileManager
from monitoring.storage.mariadb_bootstrap import MariaDBBootstrapper
from monitoring.utils.notifications import send_alert_email


def test_template_sender_keeps_global_settings_and_smtp_credentials_unchanged():
    settings = NotificationSettings(user='smtp-login',password='test-secret',
        internal_sender_address='global@example.org',provider_sender_address='provider@example.org')
    assert mail_template_settings(settings,None) is settings
    assert mail_template_settings(settings,{'sender_address':''}) is settings
    selected = mail_template_settings(settings,{'sender_address':' Model@Example.org '})
    assert selected.internal_sender_address == selected.provider_sender_address == 'model@example.org'
    assert selected.user == settings.user and selected.password == settings.password
    assert settings.internal_sender_address == 'global@example.org'
    assert settings.provider_sender_address == 'provider@example.org'


@pytest.mark.parametrize('address',['invalid','a@example.org,b@example.org','a@example.org\r\nBcc: other@example.org','{{record.email}}'])
def test_template_sender_is_a_single_literal_address_validated_at_both_boundaries(address):
    payload = dict(label='Test',subject_template='Subject',body_template='Body',sender_address=address)
    with pytest.raises(ValidationError):
        NotificationTemplateUpsertRequest(**payload)
    with pytest.raises(ValueError):
        mail_template_settings(NotificationSettings(),payload)
    manager = MariaDBFileManager.__new__(MariaDBFileManager)
    with pytest.raises(ValueError):
        manager.save_notification_template(code='test',module_code='',task_type='',**payload)


@pytest.mark.parametrize('kind',['internal','provider'])
def test_smtp_from_uses_template_address_with_the_existing_sender_name(monkeypatch, kind):
    sent = []
    smtp = SimpleNamespace(ehlo_or_helo_if_needed=lambda:None,send_message=sent.append,quit=lambda:None)
    monkeypatch.setattr('smtplib.SMTP',lambda *args,**kwargs:smtp)
    settings = NotificationSettings(smtp_host='smtp.example.org',recipients='recipient@example.org',
        internal_sender_name='ITops',provider_sender_name='Service IT')
    send_alert_email('Subject','Body',settings=mail_template_settings(settings,{'sender_address':'model@example.org'}),sender_kind=kind)
    assert parseaddr(str(sent[0]['From'])) == ('ITops' if kind == 'internal' else 'Service IT','model@example.org')


def test_scheduled_notification_uses_the_same_selected_template_for_content_and_sender(monkeypatch):
    deliveries, lookups = [], []
    template = {'subject_template':'Subject','body_template':'Body','sender_address':'tasks@example.org','cc':'task-copy@example.org'}
    def find(**kwargs):
        lookups.append(kwargs)
        return template
    store = SimpleNamespace(find_notification_template=find,set_notification_task_status=lambda **kw:kw)
    settings = NotificationSettings()
    services = SimpleNamespace(logs=store,settings_service=SimpleNamespace(get=lambda:settings))
    monkeypatch.setattr('monitoring.api.app.send_alert_email',lambda *a,**kw:deliveries.append((a,kw)))
    result = _execute_notification_task(services,{'id':'one','status':'pending','source_service_code':'assets'})
    assert result['status'] == 'sent'
    assert len(lookups) == 1
    assert deliveries[0][0] == ('Subject','Body')
    assert deliveries[0][1]['settings'].internal_sender_address == 'tasks@example.org'
    assert deliveries[0][1]['cc'] == ['task-copy@example.org']
    assert settings.internal_sender_address == ''


def test_monitoring_uses_its_template_sender_without_changing_global_settings():
    delivered = []
    store = SimpleNamespace(find_notification_template_exact=lambda **kw:{'sender_address':'monitoring@example.org','cc':'monitoring-copy@example.org'})
    settings = NotificationSettings()
    service = MonitoringService(SimpleNamespace(),logs_store=store,
        notifier_settings_provider=lambda:settings,notifier=lambda *args,**kw:delivered.append(kw))
    try:
        asyncio.run(service._emit_notification(title='Alert',message='Body',dtype='switch',
            device=SimpleNamespace(),on_notification=None))
        assert delivered[0]['settings'].internal_sender_address == 'monitoring@example.org'
        assert delivered[0]['cc'] == ['monitoring-copy@example.org']
        assert settings.internal_sender_address == ''
    finally:
        service.shutdown()


def test_monitoring_reuses_the_selected_template_for_content_sender_and_cc():
    lookups, deliveries = [], []
    model = {'is_active':True,'subject_template':'Subject','body_template':'Body',
             'sender_address':'monitor@example.org','cc':'copy@example.org'}
    def find(**kwargs):
        lookups.append(kwargs)
        assert len(lookups) == 1
        return model
    settings = NotificationSettings()
    service = MonitoringService(SimpleNamespace(),logs_store=SimpleNamespace(find_notification_template_exact=find),
        notifier_settings_provider=lambda:settings,notifier=lambda *args,**kwargs:deliveries.append((args,kwargs)))
    device = SimpleNamespace(name='Switch',ip='192.0.2.1')
    try:
        enabled, title, body, selected = service._build_monitoring_notification_content(
            dtype='switch',device=device,old_status='online',new_status='offline')
        assert enabled
        asyncio.run(service._emit_notification(title=title,message=body,dtype='switch',device=device,
            on_notification=None,template=selected))
        assert len(lookups) == 1
        assert deliveries[0][0] == ('Subject','Body')
        assert deliveries[0][1]['settings'].internal_sender_address == 'monitor@example.org'
        assert deliveries[0][1]['cc'] == ['copy@example.org']
    finally:
        service.shutdown()


def test_provider_preparation_carries_the_template_sender():
    template = {'recipient':'provider@example.org','sender_address':'requests@example.org',
        'subject_template':'Subject','body_template':'Body'}
    store = SimpleNamespace(list_custom_service_records=lambda **kw:[],find_notification_template_exact=lambda **kw:template)
    result = prepare_mail_provider_request(store=store,settings=NotificationSettings(),action_code='create',target_value='new@example.org')
    assert result['sender_address'] == 'requests@example.org'


def test_record_mail_approval_applies_its_template_sender(monkeypatch):
    deliveries = []
    draft = {'id':'mail','status':'awaiting_approval','target_value':'template','original_values':{},'events':[{}]}
    service = {'code':'quotes','tile_config':{'record_mail':{'enabled':True}}}
    template = {'is_active':True,'module_code':'quotes','task_type':'record:preview','sender_address':'quotes@example.org','cc':'quotes-copy@example.org'}
    store = SimpleNamespace(subject_has_module_permission=lambda **kw:True,record_mail_id=lambda *args:'mail',
        get_provider_request=lambda **kw:draft,get_notification_template=lambda **kw:template,
        get_custom_service=lambda **kw:service,
        change_record_mail=lambda **kw:{'id':'mail','subject':'Subject','body':'Body','recipient':'recipient@example.org','status':'sent'})
    settings = NotificationSettings(smtp_host='smtp.example.org')
    app = FastAPI()
    api = SimpleNamespace(logs=store,settings_service=SimpleNamespace(get=lambda:settings))
    _register_admin_routes(app,lambda:api,lambda:SimpleNamespace(subject='editor'))
    monkeypatch.setattr('monitoring.api.app.send_alert_email',lambda *a,**kw:deliveries.append(kw))
    response = TestClient(app).post('/admin/custom-services/quotes/records/r/mail/approve',
        json={'revision':1,'recipient':'recipient@example.org','subject':'Subject','body':'Body'})
    assert response.status_code == 200,response.text
    assert deliveries[0]['settings'].provider_sender_address == 'quotes@example.org'
    assert deliveries[0]['cc'] == ['quotes-copy@example.org']
    assert settings.provider_sender_address == ''


def test_template_api_roundtrips_sender_and_keeps_legacy_updates_compatible():
    saved = {}
    def save(**payload):
        saved.update(payload)
        return saved
    store = SimpleNamespace(save_notification_template=save)
    app = FastAPI()
    session = lambda:SimpleNamespace(subject='sa')
    _register_settings_routes(app,lambda:SimpleNamespace(logs=store),session,session)
    client = TestClient(app)
    payload = dict(code='test',label='Test',subject_template='Subject',body_template='Body',sender_address='Model@Example.org')
    response = client.post('/notifications/templates',json=payload)
    assert response.status_code == 200,response.text
    assert response.json()['sender_address'] == 'model@example.org'
    payload.pop('sender_address')
    response = client.put('/notifications/templates/test',json=payload)
    assert response.json()['sender_address'] == 'model@example.org'
    response = client.put('/notifications/templates/test',json={**payload,'sender_address':''})
    assert response.json()['sender_address'] == ''
    response = client.put('/notifications/templates/test',json={**payload,'sender_address':'invalid'})
    assert response.status_code == 422


def test_sender_schema_upgrade_is_additive_and_idempotent(monkeypatch):
    columns, statements = {'recipient', 'cc'}, []
    class Cursor:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def execute(self,sql):
            statements.append(sql)
            columns.add('sender_address')
    connection = SimpleNamespace(cursor=Cursor)
    monkeypatch.setattr(MariaDBBootstrapper,'_column_exists',lambda *args,**kwargs:kwargs['column_name'] in columns)
    MariaDBBootstrapper.ensure_notification_template_columns(connection,'test')
    MariaDBBootstrapper.ensure_notification_template_columns(connection,'test')
    assert len(statements) == 1
    assert statements[0] == "ALTER TABLE notification_templates ADD COLUMN sender_address VARCHAR(254) NOT NULL DEFAULT ''"


@pytest.mark.skipif(os.getenv('ITOPS_TEST_TEMP_MARIADB') != '1',reason='requires temporary MariaDB tables')
def test_mail_sender_and_cc_roundtrip_in_temporary_tables():
    import pymysql
    conn = pymysql.connect(host=os.getenv('NMP_MARIADB_HOST','127.0.0.1'),port=int(os.getenv('NMP_MARIADB_PORT','3306')),
        user=os.getenv('NMP_MARIADB_USER','root'),password=os.getenv('NMP_MARIADB_PASSWORD',''),
        database=os.getenv('NMP_MARIADB_DATABASE','network_monitoring'),charset='utf8mb4')
    try:
        with conn.cursor() as cur:
            cur.execute("""CREATE TEMPORARY TABLE notification_templates (
                code VARCHAR(191) PRIMARY KEY,label VARCHAR(255),module_code VARCHAR(191),task_type VARCHAR(191),
                subject_template VARCHAR(255),body_template TEXT,recipient VARCHAR(500),
                is_active TINYINT,is_default TINYINT,created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,sender_address VARCHAR(254) NOT NULL DEFAULT '',
                cc VARCHAR(2000) NOT NULL DEFAULT '')""")
        manager = MariaDBFileManager.__new__(MariaDBFileManager)
        manager._ensure_database = lambda:None
        manager._connect = lambda:nullcontext(conn)
        payload = dict(code='test',label='Test',module_code='monitoring',task_type='monitoring:status_change',
                       subject_template='Subject',body_template='Body')
        created = manager.save_notification_template(**payload,sender_address='Model@Example.org',cc='Copy@Example.org;other@example.org')
        assert created['sender_address'] == 'model@example.org'
        assert created['cc'] == 'copy@example.org, other@example.org'
        assert manager.save_notification_template(**payload)['sender_address'] == 'model@example.org'
        assert manager.save_notification_template(**payload)['cc'] == created['cc']
        assert manager.list_notification_templates()[0]['sender_address'] == 'model@example.org'
        assert manager.find_notification_template(module_code='monitoring',task_type='monitoring:status_change')['sender_address'] == 'model@example.org'
        assert manager.find_notification_template_exact(module_code='monitoring',task_type='monitoring:status_change')['sender_address'] == 'model@example.org'
        assert manager.save_notification_template(**payload,sender_address='')['sender_address'] == ''
        assert manager.save_notification_template(**payload,cc='')['cc'] == ''
        with conn.cursor() as cur:
            cur.execute("""CREATE TEMPORARY TABLE provider_requests (
                id VARCHAR(191) PRIMARY KEY,module_code VARCHAR(191),record_id VARCHAR(191),action_code VARCHAR(64),
                target_value VARCHAR(500),reminder_due_at DATETIME,recipient VARCHAR(500),subject VARCHAR(255),body TEXT,
                expected_values_json TEXT,original_values_json TEXT,confirmed_values_json TEXT,events_json TEXT,
                requested_by VARCHAR(191),resolved_by VARCHAR(191),status VARCHAR(32),resolution_note TEXT,
                sent_at DATETIME,resolved_at DATETIME,created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,cc VARCHAR(2000) NOT NULL DEFAULT '')""")
        request = manager.create_provider_request(module_code='emails',record_id='r',action_code='add_alias',
            target_value='alias@example.org',recipient='provider@example.org',subject='Subject',body='Body',
            expected_values={},confirmed_values={},requested_by='test',cc='Copy@Example.org;other@example.org')
        assert request['cc'] == 'copy@example.org, other@example.org'
        assert manager.get_provider_request(request_id=request['id'])['cc'] == request['cc']
    finally:
        conn.close()
