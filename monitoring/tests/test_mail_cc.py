"""Copies use the same validated contract from configuration through SMTP."""
from types import SimpleNamespace
import smtplib

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from monitoring.api.app import _register_admin_routes, _register_settings_routes
from monitoring.api.schemas import NotificationTemplateUpsertRequest, SettingsUpdateRequest
from monitoring.config.settings import NotificationSettings
from monitoring.config.settings_codec import build_notification_settings_kwargs, build_settings_payload
from monitoring.services.mail_addresses import normalize_email_addresses
from monitoring.services.mail_templates import mail_template_cc
from monitoring.services.provider_requests import prepare_mail_provider_request, ProviderRequestError
from monitoring.storage.mariadb_bootstrap import MariaDBBootstrapper
from monitoring.tests.test_provider_requests import _Store
from monitoring.utils.notifications import send_alert_email


def test_cc_normalizes_multiple_addresses_and_removes_duplicates():
    value = ' Copy@Example.org ; other@example.org,copy@example.org '
    assert normalize_email_addresses(value) == ['copy@example.org', 'other@example.org']
    payload = dict(code='test', label='Test', subject_template='Subject', body_template='Body', cc=value)
    assert NotificationTemplateUpsertRequest(**payload).cc == 'copy@example.org, other@example.org'
    assert SettingsUpdateRequest(provider_cc=value).provider_cc == 'copy@example.org, other@example.org'
    assert normalize_email_addresses('') == []


def test_cc_checks_the_stored_length_after_normalizing_separators():
    value = ';'.join(f'{index}@example.org' for index in range(125))
    assert len(value) < 2000
    assert len(value.replace(';',', ')) > 2000
    with pytest.raises(ValueError,match='normalisation'):
        normalize_email_addresses(value)
    with pytest.raises(ValueError):
        SettingsUpdateRequest(provider_cc=value)


@pytest.mark.parametrize('value', ['invalid', 'valid@example.org;invalid', 'a@example.org\r\nBcc: other@example.org', 'a' * 2001])
def test_cc_rejects_invalid_addresses_and_header_injection(value):
    with pytest.raises(ValueError):
        normalize_email_addresses(value)
    with pytest.raises(ValueError):
        SettingsUpdateRequest(provider_cc=value)
    with pytest.raises(ValueError):
        NotificationTemplateUpsertRequest(code='test', label='Test', subject_template='Subject', body_template='Body', cc=value)


def test_template_cc_overrides_provider_defaults_without_affecting_internal_notifications():
    settings = NotificationSettings(provider_cc='default@example.org')
    assert mail_template_cc(settings, None) == []
    assert mail_template_cc(settings, None, sender_kind='provider') == ['default@example.org']
    assert mail_template_cc(settings, {'cc':''}, sender_kind='provider') == ['default@example.org']
    assert mail_template_cc(settings, {'cc':'model@example.org'}, sender_kind='provider') == ['model@example.org']
    assert mail_template_cc(settings, {'cc':'model@example.org'}) == ['model@example.org']
    assert settings.provider_cc == 'default@example.org'
    restored = NotificationSettings(**build_notification_settings_kwargs(build_settings_payload(settings)))
    assert restored.provider_cc == settings.provider_cc
    assert NotificationSettings(**build_notification_settings_kwargs({})).provider_cc == ''


@pytest.mark.parametrize(('kind','copies','expected'), [
    ('provider',None,'default@example.org'), ('internal',None,None),
    ('provider',['model@example.org','MODEL@example.org','to@example.org'],'model@example.org'),
    ('provider',[],None), ('internal',['model@example.org'],'model@example.org'),
])
def test_smtp_includes_cc_for_delivery_and_deduplicates_primary_recipients(monkeypatch, kind, copies, expected):
    sent, envelopes = [], []
    send_message = smtplib.SMTP.send_message
    smtp = SimpleNamespace(ehlo_or_helo_if_needed=lambda:None, quit=lambda:None,
        sendmail=lambda sender,recipients,data,*args,**kwargs:envelopes.append(recipients))
    def deliver(message):
        sent.append(message)
        return send_message(smtp,message)
    smtp.send_message = deliver
    monkeypatch.setattr('smtplib.SMTP', lambda *args, **kwargs:smtp)
    settings = NotificationSettings(smtp_host='smtp.example.org', recipients='to@example.org', provider_cc='default@example.org')
    send_alert_email('Subject','Body',settings=settings,sender_kind=kind,cc=copies)
    assert sent[0]['To'] == 'to@example.org'
    assert (str(sent[0]['Cc']) if sent[0]['Cc'] is not None else None) == expected
    assert sent[0]['Bcc'] is None
    assert envelopes == [['to@example.org', *([expected] if expected else [])]]


def test_settings_api_saves_preserves_and_clears_provider_cc():
    saved = {'settings':NotificationSettings()}
    service = SimpleNamespace(get=lambda:saved['settings'],save=lambda settings:saved.update(settings=settings))
    api = SimpleNamespace(settings_service=service,monitoring=SimpleNamespace(apply_notification_settings=lambda settings:None),
                          auth=SimpleNamespace(set_session_ttl_seconds=lambda seconds:None))
    session = lambda:SimpleNamespace(subject='sa')
    app = FastAPI()
    _register_settings_routes(app,lambda:api,session,session)
    client = TestClient(app)
    current = client.get('/settings').json()
    result = client.put('/settings',json={**current,'provider_cc':'Copy@Example.org;other@example.org'})
    assert result.status_code == 200,result.text
    assert saved['settings'].provider_cc == result.json()['provider_cc'] == 'copy@example.org, other@example.org'
    legacy = result.json()
    legacy.pop('provider_cc')
    result = client.put('/settings',json=legacy)
    assert result.status_code == 200,result.text
    assert result.json()['provider_cc'] == 'copy@example.org, other@example.org'
    assert client.put('/settings',json={**result.json(),'provider_cc':'bad'}).status_code == 422
    result = client.put('/settings',json={**result.json(),'provider_cc':''})
    assert result.status_code == 200,result.text
    assert saved['settings'].provider_cc == ''


def test_template_api_roundtrips_cc_preserves_omission_and_allows_clearing():
    saved = {}
    def save(**payload):
        saved.update(payload)
        return saved
    app = FastAPI()
    session = lambda:SimpleNamespace(subject='sa')
    _register_settings_routes(app,lambda:SimpleNamespace(logs=SimpleNamespace(save_notification_template=save)),session,session)
    client = TestClient(app)
    payload = dict(code='test',label='Test',subject_template='Subject',body_template='Body')
    created = client.post('/notifications/templates',json={**payload,'cc':'Copy@Example.org;other@example.org'})
    assert created.status_code == 200, created.text
    assert created.json()['cc'] == 'copy@example.org, other@example.org'
    assert client.put('/notifications/templates/test',json=payload).json()['cc'] == created.json()['cc']
    assert client.put('/notifications/templates/test',json={**payload,'cc':''}).json()['cc'] == ''
    assert client.put('/notifications/templates/test',json={**payload,'cc':'invalid'}).status_code == 422


@pytest.mark.parametrize(('configured','expected'), [
    ('model@example.org;second@example.org','model@example.org, second@example.org'),
    ('provider@example.org',''),
])
def test_provider_preview_delivery_and_followup_share_the_resolved_copies(monkeypatch, configured, expected):
    deliveries = []
    store = _Store()
    original = store.list_notification_templates
    model_cc = {'value':''}
    store.list_notification_templates = lambda **kwargs:[{**row,'cc':model_cc['value']} for row in original(**kwargs)]
    settings = NotificationSettings(smtp_host='smtp.example.org',provider_cc='default@example.org')
    app = FastAPI()
    _register_admin_routes(app,lambda:SimpleNamespace(logs=store,settings_service=SimpleNamespace(get=lambda:settings)),
                           lambda:SimpleNamespace(subject='editor'))
    monkeypatch.setattr('monitoring.api.app.send_alert_email',lambda *args,**kwargs:deliveries.append(kwargs))
    client = TestClient(app)
    payload = dict(action_code='add_alias',record_id='mail-1',target_value='alias@example.org')
    preview = client.post('/provider-requests/preview',json=payload)
    assert preview.status_code == 200, preview.text
    assert preview.json()['cc'] == 'default@example.org'
    model_cc['value'] = configured
    preview = client.post('/provider-requests/preview',json=payload)
    sent = client.post('/provider-requests',json=payload)
    assert sent.status_code == 201, sent.text
    assert sent.json()['cc'] == preview.json()['cc'] == expected
    assert deliveries[0]['cc'] == (expected.split(', ') if expected else [])
    followup = client.get('/followups/request-1')
    assert followup.status_code == 200, followup.text
    assert followup.json()['cc'] == sent.json()['cc']
    assert settings.provider_cc == 'default@example.org'


def test_provider_preparation_rejects_invalid_cc_before_creating_a_request():
    store = _Store()
    with pytest.raises(ProviderRequestError,match='copie'):
        prepare_mail_provider_request(store=store,settings=NotificationSettings(provider_cc='invalid'),
            action_code='add_alias',record_id='mail-1',target_value='alias@example.org')
    assert not store.requests


@pytest.mark.parametrize('table', ['notification_templates','provider_requests'])
def test_cc_schema_upgrade_is_additive_and_idempotent(monkeypatch, table):
    statements, columns = [], set()
    class Cursor:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def execute(self,sql):
            statements.append(sql)
            columns.add('cc')
    monkeypatch.setattr(MariaDBBootstrapper,'_column_exists',lambda *args,**kwargs:kwargs['column_name'] != 'cc' or 'cc' in columns)
    migration = (MariaDBBootstrapper.ensure_notification_template_columns if table == 'notification_templates'
                 else MariaDBBootstrapper.ensure_provider_request_columns)
    for _ in range(2):
        migration(SimpleNamespace(cursor=Cursor),'test')
    assert statements == [f"ALTER TABLE {table} ADD COLUMN cc VARCHAR(2000) NOT NULL DEFAULT ''"]
