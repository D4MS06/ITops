import asyncio
import subprocess
from threading import RLock
from types import SimpleNamespace

import pytest

from monitoring.config.settings import NotificationSettings
from monitoring.models.device import Device
from monitoring.services.monitoring_cycle_state import MonitoringCycleState
from monitoring.services.monitoring_service import MonitoringService
import monitoring.services.monitoring_service as monitoring_module


def _run_probes(monkeypatch, probes, *, outage=True, recovery=True):
    device = Device('192.0.2.1', 'Switch test', '', 'switch', 'test-switch')
    device.deployment_status = 'deploye'
    device.status = 'online'
    model = SimpleNamespace(lock=RLock(), do_run={'switch':True}, device_data={'switch':{'test-switch':device}},
                            notify_flags={'switch':{'test-switch':True}})
    logs, notifications = [], []
    store = SimpleNamespace(record_status_log=lambda **event: logs.append(event))
    settings = NotificationSettings(offline_delay_seconds=30, online_recovery_delay_seconds=30,
                                    monitoring_notify_on_outage=outage, monitoring_notify_on_recovery=recovery)
    service = MonitoringService(model, logs_store=store,
        notifier=lambda title, message, **kwargs: notifications.append((title, message)),
        notifier_settings_provider=lambda: settings)
    service.apply_notification_settings(settings)
    position = 0
    now = 0.0

    async def checker(_device):
        nonlocal position, now
        now, reachable = probes[position]
        position += 1
        if position == len(probes):
            model.do_run['switch'] = False
        return reachable

    async def no_wait(_delay):
        pass

    monkeypatch.setattr(monitoring_module.asyncio, 'sleep', no_wait)
    service._clock = lambda: now
    try:
        asyncio.run(service.monitor_devices('switch', reachability_checker=checker))
        return device.status, logs, notifications
    finally:
        service.shutdown()


OUTAGE_AND_RECOVERY = [(0,False),(8,False),(16,False),(24,False),(32,False),
                       (34,True),(44,True),(54,True),(64,True)]


def test_short_failure_burst_does_not_send_an_outage(monkeypatch):
    status, logs, notifications = _run_probes(monkeypatch,
        [(0,False),(2,False),(4,False),(6,False),(8,False),(10,True)])
    assert status == 'online'
    assert logs == notifications == []


def test_recovery_is_not_lost_during_the_outage_notification_cooldown(monkeypatch):
    status, logs, notifications = _run_probes(monkeypatch, OUTAGE_AND_RECOVERY)
    assert status == 'online'
    assert [row['new_status'] for row in logs] == ['offline','online']
    assert len(notifications) == 2
    assert '5 echec(s)' in logs[0]['details']
    assert '32.0 s' in logs[0]['details']
    assert '4 reponse(s)' in logs[1]['details']


@pytest.mark.parametrize(('outage','recovery','count'), [(False,True,1),(True,False,1),(False,False,0)])
def test_notification_switches_are_preserved(monkeypatch, outage, recovery, count):
    _, logs, notifications = _run_probes(monkeypatch, OUTAGE_AND_RECOVERY, outage=outage, recovery=recovery)
    assert len(logs) == 2
    assert len(notifications) == count


def test_repeated_outages_still_obey_their_cooldown_and_removed_devices_are_pruned():
    service = MonitoringService(SimpleNamespace(), logs_store=SimpleNamespace())
    try:
        def send(status, now):
            return service._should_send_notification(dtype='switch',device_id='one',new_status=status,now=now)
        assert send('offline',0)
        assert send('online',30)
        assert not send('offline',60)
        assert not send('online',90)
        assert send('offline',120)
        assert send('online',150)
        MonitoringCycleState().prune(set(),service._last_notification_sent_at['switch'])
        assert service._last_notification_sent_at['switch'] == {}
    finally:
        service.shutdown()


@pytest.mark.parametrize('error', [OSError('probe unavailable'),subprocess.TimeoutExpired('ping',3)])
def test_local_ping_execution_errors_are_unknown_not_host_failures(monkeypatch, error):
    monkeypatch.setattr(monitoring_module.platform,'system',lambda:'Linux')
    def broken_probe(*args, **kwargs):
        raise error
    monkeypatch.setattr(monitoring_module.subprocess,'run',broken_probe)
    assert MonitoringService.ping_with_system_command('192.0.2.1') is None


@pytest.mark.parametrize(('returncode','reachable'), [(0,True),(1,False)])
def test_completed_ping_results_keep_their_reachability_semantics(monkeypatch, returncode, reachable):
    monkeypatch.setattr(monitoring_module.platform,'system',lambda:'Linux')
    monkeypatch.setattr(monitoring_module.subprocess,'run',lambda *a,**kw: SimpleNamespace(returncode=returncode))
    assert MonitoringService.ping_with_system_command('192.0.2.1') is reachable


def test_probe_errors_do_not_accumulate_towards_an_outage(monkeypatch):
    status, logs, notifications = _run_probes(monkeypatch,[(0,None),(10,None),(20,None),(40,None)])
    assert status == 'idle'
    assert logs == notifications == []


def test_normal_aioping_timeout_does_not_disable_the_async_probe(monkeypatch):
    async def timeout(*args, **kwargs):
        raise TimeoutError('Ping timeout')
    monkeypatch.setattr(monitoring_module,'aioping',SimpleNamespace(ping=timeout))
    service = MonitoringService(SimpleNamespace(),logs_store=SimpleNamespace())
    service._use_aioping = True
    try:
        device = Device('192.0.2.1','Switch test','','switch')
        assert asyncio.run(service.is_device_reachable(device)) is False
        assert service._use_aioping is True
    finally:
        service.shutdown()
