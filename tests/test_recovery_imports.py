"""Offline coverage of delayed imports and the signed, scoped release handshake."""
from datetime import datetime, timezone, timedelta
import json
import time

import pytest

from test_orders_api_intake import database, store, imported, fresh, OWNER
import prodigi_preparation as prep
import orders_diagnostics as diagnostics
import orders_prodigi_grid as grid
import orders_progress
import recovery_signals as signals
import recovery_companion as server
from scripts.studio import recovery_fix as agent


def test_late_import_escalates_then_resumes_without_restart(fresh,monkeypatch):
    _, supplier, connect, _ = fresh
    find = supplier.find
    supplier.find=lambda _: []
    prep.request(OWNER,1)
    for n in range(1,6):
        with connect() as c,c.cursor() as q:
            q.execute("""UPDATE app_settings SET value=value#-'{preflight_retry,retry_at}'
                         WHERE key='prodigi_prepare:1'""")
        current = prep.tick(queued_only=True)
        retry = current['preflight_retry']
        assert retry['failures']==n and retry['stage']=='supplier_match'
        assert datetime.fromisoformat(retry['retry_at']) <= datetime.now(timezone.utc)+timedelta(seconds=181)
        assert not supplier.writes and not current.get('order_id')
        job, = diagnostics.feed(connect,[])['jobs']
        assert job['stage']=='Prodigi import missing' and job['attempts']==n
        assert job['state']==('failed' if n>=4 else 'running')
        assert 'Automatic retry scheduled' in job['order_evidence'] and job['percent']==30
        header = dict(id='1',state='waiting')
        orders_progress.apply_progress(header,dict(value=current),None,False)
        assert header['label']==job['stage'] and header['percent']==30 and not header['can_restart']
        for summary in (True,False):
            view=grid.review(current,{'edition_order_id':1},'',summary=summary)
            assert view['status']==header['label'] and view['has_error']==(n>=4)
            assert not view['can_restart'] and not view.get('can_reset')
        assert not prep.tick(queued_only=True)
    supplier.find=find
    with connect() as c,c.cursor() as q:
        q.execute("UPDATE app_settings SET value=value#-'{preflight_retry,retry_at}' WHERE key='prodigi_prepare:1'")
    result=prep.tick(queued_only=True)
    assert result['status']=='API artwork waiting' and 'preflight_retry' not in result
    assert result['order_id']=='99' and result['item_id']=='88' and supplier.writes==[]


def test_orders_release_requires_fresh_checkpoint_and_new_desktop(store,monkeypatch):
    now=int(time.time())
    monkeypatch.setenv('RENDER_GIT_COMMIT','a'*40)
    original=dict(id='1',stage='Prodigi import missing',state='failed',attempts=4,percent=30,
        order_evidence=['Prodigi import missing','Automatic retry scheduled'],
        updated_at=datetime.now(timezone.utc).isoformat())
    feeds={key:dict(enabled=True,online=True,jobs=[]) for key in signals.LANES}
    feeds['orders']['jobs']=[signals.checkpoint('orders',original)]
    monkeypatch.setattr(server,'snapshot',lambda *_:feeds)
    monkeypatch.setattr(server,'resume',lambda *_:pytest.fail('Direct supplier replay'))
    wakes=[]
    monkeypatch.setattr('orders_reconciliation.wake_preparation',lambda _:wakes.append(True))
    def tick(i,**body):
        return server.tick(store,body,now+i,now+i)
    sent=tick(1,ready=True,order_diagnostics=True,order_release=True)['dispatch']
    assert sent['order_release']
    incident=sent['incident']
    feeds['orders']['jobs'][0]['attempts']=5
    assert tick(2,check=incident)['release_allowed']
    feeds['orders']['jobs'][0]['stage']='Checking QA'
    assert not tick(3,check=incident)['release_allowed']
    feeds['orders']['jobs'][0]['stage']=original['stage']
    tick(4,result=dict(incident=incident,ok=True,commit='a'*40))
    assert not tick(5,ready=True,order_diagnostics=True,order_release=True)['dispatch']
    assert server.read(store)[0]['watches']['orders:1']['status']=='Verifying'
    assert wakes==[True]
    feeds['orders']['jobs']=[signals.checkpoint('orders',dict(original,stage='API artwork waiting',state='running',attempts=0,order_evidence=[]))]
    assert tick(6)['incidents']==0


def test_parallel_order_slot_requires_matching_incident_and_groups_siblings(store,monkeypatch):
    now=int(time.time())
    raw=dict(stage='Grouped draft QA',state='failed',updated_at=datetime.now(timezone.utc).isoformat())
    feeds={k:dict(enabled=True,online=True,jobs=[]) for k in signals.LANES}
    feeds['editions']['jobs']=[signals.checkpoint('editions', dict(raw,id='gid://shopify/Product/1'))]
    monkeypatch.setattr(server,'snapshot',lambda *_:feeds)
    def tick(i,**body):
        return server.tick(store,dict(order_diagnostics=True,order_release=False,**body),now+i,now+i)['dispatch']
    first=tick(1,ready=True)
    feeds['orders']['jobs']=[signals.checkpoint('orders',dict(raw,id=str(i),qa_group='a'*32,
        order_evidence=['Grouped draft QA','Saved inserts supplier control timeout'])) for i in (1,2)]
    assert not tick(2,parallel_with='wrong')
    second=tick(3,parallel_with=first['incident'],prompt_version=1)
    assert second['lane']=='orders' and not second['order_release']
    assert second['prompt_fields']['failure']=='QA inserts: The expected Prodigi control did not finish loading.'
    assert not tick(4,parallel_with=first['incident'])
    tick(5,result=dict(incident=second['incident'],ok=False))
    assert not tick(6,parallel_with=first['incident'])


def test_insert_close_handoff_is_informational_and_never_replays(store,monkeypatch):
    now=int(time.time())
    labels=['Saved inserts dialog close timeout','Before QA permit','Supplier original verified',
            'Pre-permit retries exhausted (2/2)']
    raw=dict(id='1',stage='Checking dashboard QA',state='failed',attempts=0,percent=65,
             order_evidence=labels,updated_at=datetime.now(timezone.utc).isoformat())
    feeds={key:dict(enabled=True,online=True,jobs=[]) for key in signals.LANES}
    feeds['orders']['jobs']=[signals.checkpoint('orders',raw)]
    monkeypatch.setattr(server,'snapshot',lambda *_:feeds)
    monkeypatch.setattr(server,'resume',lambda *_:pytest.fail('Direct supplier replay'))
    monkeypatch.setattr('orders_reconciliation.wake_preparation',lambda _:pytest.fail('No wake'))
    def tick(i,**body):
        return server.tick(store,dict(ready=True,order_diagnostics=True,**body),now+i,now+i)
    incident=tick(1)['dispatch']['incident']
    tick(2,result=dict(incident=incident,ok=True,retry=False))
    assert server.read(store)[0]['watches']['orders:1']['status']=='Verifying'
    assert not tick(3)['dispatch']
    feeds['orders']['jobs']=[signals.checkpoint('orders',dict(raw,state='running',order_evidence=[]))]
    assert tick(4)['incidents']==0


@pytest.mark.parametrize('first,last,allowed,expected',[
    ('old','tested',True,True),('tested','new',True,False),('tested','tested',False,False)])
def test_insert_handoff_rechecks_revision_and_checkpoint(tmp_path,monkeypatch,first,last,allowed,expected):
    monkeypatch.setattr(agent,'task_for',lambda *_:(tmp_path,dict(id='test'),'tested'))
    replies=iter([dict(allowed=True,revision=first),dict(allowed=allowed,revision=last)])
    def check(**kw):
        assert kw==dict(check='fixture')
        return next(replies)
    monkeypatch.setattr(agent,'poll',check)
    monkeypatch.setattr(agent,'diagnose',lambda *_:dict(outcome='resume',message='Verified readback',retry=False,reload=False))
    commands=iter(['tested',''])
    monkeypatch.setattr(agent,'run',lambda *_:next(commands))
    labels=['Saved inserts dialog close timeout','Before QA permit','Supplier original verified',
            'Pre-permit retries exhausted (2/2)']
    result=agent.investigate(tmp_path,dict(lane='orders',incident='fixture',sent=dict(evidence=labels)),'test')
    assert result['ok'] is expected and not result.get('retry') and not result.get('commit')
    assert 'Verified readback' in result['message'] and next(replies,None) is None


def test_controller_routes_only_scoped_order_patch_through_tested_release(tmp_path,monkeypatch):
    test='tests/test_recovery_orders_synthetic.py'
    assert agent.scope('orders',['orders_progress.py',test])
    for excluded in ['prodigi_submission.py','orders_psd_recovery.py','recovery_signals.py','prodigi_client.py',
                     'orders_auto_jpg.py','scripts/studio/recovery_fix.py','orders_progress.py.bak','../orders_progress.py']:
        assert not agent.scope('orders',[excluded,test])
    (tmp_path/'tests').mkdir()
    (tmp_path/test).write_text('# synthetic regression')
    (tmp_path/'orders_progress.py').write_text('# tested change')
    monkeypatch.setattr(agent,'task_for',lambda *_:(tmp_path,dict(id='test',branch='fixture'),'abc'))
    monkeypatch.setattr(agent,'poll',lambda **_:dict(allowed=True,release_allowed=True,revision='abc'))
    monkeypatch.setattr(agent,'diagnose',lambda *_:dict(outcome='patch',message='fixture',retry=False,reload=False))
    commands=iter(['abc','fixture','orders_progress.py',test,''])
    monkeypatch.setattr(agent,'run',lambda *_:next(commands))
    calls=[]
    monkeypatch.setattr(agent,'release',lambda *args:(calls.append(args[2]) or ('b'*40,[])))
    result=agent.investigate(tmp_path,dict(lane='orders',incident='fixture',order_release=True),'test')
    assert calls==['orders'] and result['ok'] and not result['retry'] and result['commit']=='b'*40
