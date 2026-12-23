from copy import deepcopy
from datetime import timedelta
from threading import Event,Thread
import time
import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

import orders_qa_delivery as delivery
import prodigi_preparation as prep
import prodigi_preparation_api as api
import prodigi_dashboard_qa as qa
import prodigi_browser as browser
import orders_execution as execution
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_order_group import pair
from test_prodigi_dashboard_qa import options as shipping_options

TOKEN='t'*43
OPTIONS=dict(tax_supported=True,exact_item_supported=True,batch_supported=True,
             sequential_supported=True,item_qa_supported=True,lease_supported=True)


@pytest.fixture
def queued(pair,monkeypatch):
    a,b,p,_=pair
    monkeypatch.setattr(api,'desktop',lambda *a,**k:{'id':'fixture'})
    monkeypatch.setattr(browser,'context',lambda _:(p,prep.resolve,None,False))
    with prep.connect() as c,c.cursor() as q:
        for unit in (a,b):
            unit.pop('dashboard_qa');unit.pop('submission',None);unit['status']=qa.WAITING;prep.save(q,unit)
    tasks=[]
    monkeypatch.setattr(delivery,'launch',lambda *args:tasks.append(args))
    return p,tasks


def test_paired_poll_forwards_insert_capability_to_exact_group_recovery(pair,store,monkeypatch):
    import orders_reconciliation as jobs
    import orders_diagnostics as diagnostic
    from test_prodigi_order_group import batch_plan
    plan,p,_=batch_plan(pair,monkeypatch)
    qa.finish(plan['key'],plan['token'],None,error=qa.INSERT_CLOSE)
    actor={'id':'fixture'}
    with store() as c,c.cursor() as q:
        for i in [1,2]:
            v=prep.read(i)
            v.update(qa_prepermit_recoveries=2,qa_prepermit_recovery_policy=qa.RECOVERY_POLICY,api_artwork=dict(phase='verified'))
            prep.save(q,v)
    rows=diagnostic.feed(store,['1','2'])['jobs']
    assert len(rows)==2
    for row in rows:
        assert row['order_evidence']==['Saved inserts check','Saved inserts dialog close timeout',
            'Before QA permit','Grouped draft QA','Pre-permit retries exhausted (2/2)','Supplier original verified']
    for name in ('orders_automatic.kick','prodigi_submission.kick','prodigi_status_sync.kick','orders_runtime.record_poll',
                 'orders_reconciliation.kick','prodigi_preparation_api._record_runtime_version'):
        monkeypatch.setattr(name,lambda *a,**k:None)
    async def idle(*args):return None
    monkeypatch.setattr(api,'ready_handoff',idle)
    monkeypatch.setattr(api,'desktop',lambda *a,**k:actor)
    client=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])]))
    headers={'Authorization':'Bearer '+TOKEN,'X-Sports-Cave-Orders-Version':'1.7.128','X-Sports-Cave-Orders-Lease':'1',
             'X-Sports-Cave-Orders-Item-QA':'1','X-Sports-Cave-Companion-Build':'1.7.128+sc.'+'b'*32}
    def poll():
        assert client.post('/tick',content='{}',headers=headers).status_code==200
        with store() as c,c.cursor() as q:
            q.execute("SELECT value FROM app_settings WHERE key='orders_reconcile_config'")
            task=dict(config=q.fetchone()['value'],value=dict(kind='qa'))
        return jobs.execute(task,actor)
    assert poll()==0
    headers['X-Sports-Cave-Orders-Insert-Close']='1'
    assert poll()==1 and poll()==0
    assert all(prep.read(i)['status']==qa.WAITING for i in [1,2])
    def fail_again(message=qa.INSERT_CLOSE):
        next_plan=qa.claim(tax_supported=True,exact_item_supported=True,batch_supported=True,lease_supported=True)
        qa.finish(next_plan['key'],next_plan['token'],None,error=message)
    fail_again()
    assert poll()==0
    headers['X-Sports-Cave-Orders-Insert-Wake']='1'
    assert poll()==1 and poll()==0
    assert all(prep.read(i)['qa_insert_wake_recovered'] for i in (1,2))
    fail_again(qa.INSERT_TIMEOUT)
    assert poll()==0
    headers['X-Sports-Cave-Orders-Insert-Visibility']='1'
    assert poll()==1 and poll()==0
    assert all(prep.read(i)['qa_insert_visibility_recovered'] for i in (1,2))
    fail_again(qa.INSERT_TIMEOUT)
    assert poll()==0
    assert not p.writes and not p.submits


def state():
    with prep.connect() as c,c.cursor() as q:return delivery.read(q)


def ready(queued):
    p,tasks=queued
    assert delivery.poll(TOKEN,OPTIONS)==dict(plan=None,pending=True)
    delivery.prepare(*tasks[-1])
    assert state()['state']=='ready'
    plan=delivery.poll(TOKEN,OPTIONS)['plan']
    assert plan and plan['lease_required']
    return plan,p


def test_lost_response_redelivers_exact_durable_plan_until_browser_acknowledges(queued):
    plan,p=ready(queued)
    assert delivery.poll(TOKEN,OPTIONS)['plan']==plan
    assert len(queued[1])==1
    execution.acknowledge(dict(key=plan['key'],kind='qa',token=plan['token'],action='accept',
        worker_id='00000000-0000-4000-8000-000000000001',version='1.7.70',stage='received'))
    assert delivery.poll(TOKEN,OPTIONS)==dict(plan=None,pending=False)
    assert 'plan' not in state() and prep.read(1)['status']==qa.ACTIVE and not p.writes


@pytest.mark.parametrize('change',['pairing','capabilities','reset','submitted','signin','hidden','consumed','expired'])
def test_obsolete_or_wrong_scope_handoff_never_reaches_browser(queued,change):
    plan,p=ready(queued);token=TOKEN;options=deepcopy(OPTIONS)
    if change=='pairing':token='x'*43
    elif change=='capabilities':options['tax_supported']=False
    elif change=='expired':
        with prep.connect() as c,c.cursor() as q:
            value=delivery.read(q);value['expires_at']=(delivery.stamp()-timedelta(seconds=1)).isoformat();delivery.save(q,value)
    else:
        with prep.connect() as c,c.cursor() as q:
            value=prep.read(2)
            if change=='reset':value.pop('dashboard_qa');value['status']='Queued'
            if change=='submitted':value['submission']={'confirmed':True}
            if change=='signin':value['signin_wait']={'state':'waiting'}
            if change=='hidden':value['hidden']=True
            if change=='consumed':value['dashboard_qa']['started']=True
            prep.save(q,value)
    assert delivery.poll(token,options)['plan'] is None
    assert 'plan' not in state() and not p.writes


def test_planning_lease_survives_polls_and_expired_owner_cannot_publish(queued,monkeypatch):
    p,tasks=queued
    delivery.poll(TOKEN,OPTIONS);first=tasks[-1]
    assert delivery.poll(TOKEN,OPTIONS)['pending'] and len(tasks)==1
    with prep.connect() as c,c.cursor() as q:
        value=delivery.read(q);value['lease_until']=(delivery.stamp()-timedelta(seconds=1)).isoformat();delivery.save(q,value)
    delivery.poll(TOKEN,OPTIONS);second=tasks[-1]
    assert len(tasks)==2 and first[0]['owner']!=second[0]['owner']
    delivery.prepare(*first)
    assert state()['owner']==second[0]['owner'] and prep.read(1)['status']==qa.WAITING
    delivery.prepare(*second)
    assert delivery.poll(TOKEN,OPTIONS)['plan'] and not p.writes


def test_background_auth_failure_is_bounded_and_never_creates_a_qa_claim(queued,monkeypatch,caplog):
    p,tasks=queued
    delivery.poll(TOKEN,OPTIONS)
    monkeypatch.setattr(api,'desktop',lambda *a,**k:(_ for _ in ()).throw(PermissionError('private-credential-data')))
    delivery.prepare(*tasks[-1])
    assert state()['state']=='idle' and state()['error_type']=='PermissionError'
    assert delivery.poll(TOKEN,OPTIONS)==dict(plan=None,pending=False)
    assert len(tasks)==1 and prep.read(1)['status']==qa.WAITING and not p.writes
    assert TOKEN not in caplog.text and 'private-credential-data' not in caplog.text


def test_delivered_token_still_requires_fresh_unchanged_supplier_check_before_permit(queued):
    plan,p=ready(queued)
    execution.acknowledge(dict(key=plan['key'],kind='qa',token=plan['token'],action='accept',
        worker_id='00000000-0000-4000-8000-000000000001',version='1.7.70',stage='received'))
    p.data['recipient']['address']['line1']='Changed after delivery'
    with pytest.raises(ValueError):qa.permit(plan['key'],plan['token'],dict(options=shipping_options(),current='standard',target='budget'))
    assert not prep.read(1)['dashboard_qa']['started'] and not prep.read(2)['dashboard_qa']['started'] and not p.writes


def test_http_poll_returns_while_slow_grouped_source_check_is_still_running(queued,monkeypatch):
    import orders_handoff_delivery as active_delivery
    p,obsolete_tasks=queued;entered,released,finished=Event(),Event(),Event();original=qa.claim
    def slow(**options):
        entered.set();assert released.wait(5)
        return original(**options)
    def launch(*args):
        def run():
            try:active_delivery.prepare(*args)
            finally:finished.set()
        Thread(target=run,daemon=True).start()
    monkeypatch.setattr(active_delivery,'launch',launch)
    monkeypatch.setattr(qa,'claim',slow)
    for name in ('orders_automatic.kick','prodigi_submission.kick','prodigi_status_sync.kick','orders_runtime.record_poll'):
        monkeypatch.setattr(name,lambda *a,**k:None)
    monkeypatch.setattr(api,'_record_runtime_version',lambda *_:None)
    monkeypatch.setattr(api,'_kick_durable_recovery',lambda *a:None)
    monkeypatch.setattr(browser,'claim',lambda **k:pytest.fail('Native upload must not steal the pending QA handoff'))
    client=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])]))
    headers={'Authorization':'Bearer '+TOKEN,'X-Sports-Cave-Orders-Version':'1.7.70','X-Sports-Cave-Orders-Lease':'1',
        **{'X-Sports-Cave-Orders-'+k:'1' for k in ('QA','Tax','Products','QA-Batch','Sequential','Item-QA','Browser')}}
    try:
        started=time.monotonic();response=client.post('/tick',content='{}',headers=headers)
        assert response.status_code==200 and response.json()['browser'] is None
        assert time.monotonic()-started<1 and entered.wait(1) and not finished.is_set()
    finally:
        released.set();assert finished.wait(5)
    plan=active_delivery.poll(TOKEN,{k.lower():v for k,v in headers.items()})
    assert plan and not p.writes and not obsolete_tasks
