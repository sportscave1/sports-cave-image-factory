"""Real loopback transfer telemetry must remain acceptable to heartbeat intake."""
import time
import pytest
import requests
from companion_transfer import Controller, post_file
from companion_transfer_control import evidence
from worker_health import validate_heartbeat
from tests.test_companion_phase2_transfers import receiver, payload


def heartbeat(controller):
    return validate_heartbeat(dict(state='Recovering',stage='Recovery',protocol=1,
                                   transfer_control=controller.snapshot()))


def test_idle_connection_reset_does_not_disable_next_heartbeat(tmp_path):
    controller=Controller();controller.configure(dict(mode='Maximum speed'))
    package=payload(tmp_path,1024)
    with receiver() as (url,rows,_):
        post_file(controller,url+'/bulk',package,{})[0].raise_for_status()
        controller.session_last_used=time.monotonic()-61
        post_file(controller,url+'/bulk',package,{})[0].raise_for_status()
    beat=heartbeat(controller)
    assert len(rows)==2 and all(row['bytes']==1024 for row in rows)
    assert beat['transfer_control']['transfer']['connection_reset']=='idle'


def test_failed_request_reset_does_not_poison_recovery_heartbeat(tmp_path,monkeypatch):
    controller=Controller();controller.configure(dict(mode='Maximum speed'))
    package=payload(tmp_path,1024)
    def disconnected(*args,**kwargs):raise requests.ConnectionError('synthetic disconnect')
    monkeypatch.setattr(requests.Session,'send',disconnected)
    with pytest.raises(requests.ConnectionError):post_file(controller,'http://127.0.0.1:1/bulk',package,{})
    beat=heartbeat(controller)
    assert beat['transfer_control']['transfer']['connection_reset']=='request_failure'
    assert controller.session is None and not beat['transfer_control']['active_upload']


@pytest.mark.parametrize('invalid',['unknown','https://secret.invalid/token','',None,7,{},[]])
def test_connection_reset_accepts_only_the_defined_reasons(invalid):
    value=Controller().snapshot();value['transfer']['connection_reset']=invalid
    with pytest.raises(ValueError,match='connection reset'):evidence(value)


def test_new_reset_field_does_not_allow_other_unbounded_telemetry():
    value=Controller().snapshot();value['transfer'].update(connection_reset='idle',secret='never')
    with pytest.raises(ValueError,match='Bounded transfer counters'):evidence(value)
