"""Offline tests for the signed, one-shot exercise. No real queue or browser."""
import json
import subprocess
from uuid import uuid4

import pytest
import recovery_companion as server
from scripts.studio import recovery_fix as ctl
from tests.test_auto_editions_header import database, discovery_store, pglite_database, store


def test_exercise_signed_claim_and_completion_do_not_touch_queues(store, monkeypatch):
    queue, sql = store
    sql.execute("CREATE TABLE IF NOT EXISTS app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now())")
    monkeypatch.setattr(server, 'snapshot', lambda *_: {
        key:dict(enabled=True,online=True,jobs=[]) for key in server.LANES})
    monkeypatch.setattr(server,'resume', lambda *_:pytest.fail('Never resume customer jobs'))
    monkeypatch.setattr(server,'browser_idle',lambda _:False)
    monkeypatch.setenv('RENDER_GIT_COMMIT','base')
    case = dict(id=str(uuid4()), revision='base', at=10, failure='premature_completion')
    def tick(n, **body):
        return server.tick(queue.connect, body, n, n)
    for i, changed in enumerate([dict(at=-1000), dict(revision='other'), dict(id='bad'), dict(failure='other')],1):
        assert not tick(i, ready=True, self_test=dict(case, **changed))['dispatch']
    watch = tick(10, ready=True, self_test=case)['dispatch']
    assert watch['lane']=='exercise' and watch['probe_revision']=='base'
    assert watch['reason']=='Failed' and watch['sent']['id']==case['id']
    assert not tick(11, ready=True, self_test=case)['dispatch']
    gate=tick(12, check=watch['incident'])
    assert gate['allowed'] and gate['release_allowed'] and not gate['idle']
    monkeypatch.setenv('RENDER_GIT_COMMIT','repair')
    assert tick(13, check=watch['incident'])['revision']=='repair'
    tick(14, result=dict(incident=watch['incident'], commit='repair', ok=True, retry=True, edge_invoked=True))
    tick(15, ready=True)
    state=server.read(queue.connect)[0]
    assert not state['watches'] and not state.get('self_test')
    assert state['history'][0]['status']=='Self-test verified in isolated Edge'
    assert not tick(16,ready=True,self_test=dict(case,revision='repair'))['dispatch']


def test_exercise_limits_and_independent_check(tmp_path, monkeypatch):
    monkeypatch.setattr(ctl,'HOME',tmp_path)
    request=dict(id=str(uuid4()), revision='base', at=int(ctl.time.time()))
    assert not ctl.exercise_request()
    (tmp_path/'self-test.request').write_text(json.dumps(request))
    assert ctl.exercise_request()['failure']=='premature_completion'
    assert ctl.scope('exercise', [ctl.PROBE_TEST,ctl.PROBE])
    for path in ('app.py','scripts/studio/recovery_fix.py','windows-upload-companion/ad-queue.js',
                 'tests/test_recovery_other.py'):
        assert not ctl.scope('exercise', [ctl.PROBE_TEST,path])
    file=tmp_path/ctl.PROBE
    file.parent.mkdir()
    file.write_text(ctl.PROBE_SOURCE)
    with pytest.raises(subprocess.CalledProcessError):
        ctl.verify_probe(tmp_path)
    file.write_text('def complete(n,m,r): return m > 0 and n == m and r')
    ctl.verify_probe(tmp_path)


def test_exercise_never_reloads_paired_extension(tmp_path,monkeypatch):
    monkeypatch.setattr(ctl,'task_for',lambda *_:(tmp_path,dict(id='fixture',owner='owner'),'base'))
    (tmp_path/'tests').mkdir()
    monkeypatch.setattr(ctl,'poll',lambda **_:dict(revision='fixed',allowed=True,idle=False))
    monkeypatch.setattr(ctl,'diagnose',lambda *_:dict(outcome='patch',retry=False,reload=True,message='test'))
    monkeypatch.setattr(ctl,'release',lambda *_:('fixed',[]))
    monkeypatch.setattr(ctl,'reload_edge',lambda *_:pytest.fail('Paired profile must stay untouched'))
    called=[]
    monkeypatch.setattr(ctl,'exercise_edge',lambda *args:called.append(args[-1]))
    result=ctl.investigate(tmp_path,dict(lane='exercise',incident=str(uuid4()),probe_revision='base'),'fake')
    assert called==['fixed'] and result['ok'] and result['edge_invoked'] and not result['retry']
