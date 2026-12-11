"""Same-order product/API admission is fenced through the durable journal."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
import pytest
import prodigi_preparation as prep
import prodigi_product_browser as product
import prodigi_browser as browser
import orders_api_artwork as worker
import prodigi_api_artwork as api
import prodigi_dashboard_qa as qa
from test_auto_editions_jobs import database
from test_prodigi_preparation import store,offline
from test_prodigi_product_browser import blank,saved
from test_orders_api_artwork import ready
from test_prodigi_upload_recovery import waiting
from test_prodigi_browser import handoff
from test_prodigi_dashboard_qa import fixture as qa_fixture


@pytest.mark.parametrize('phase',['prepared','ingest_intent','patch_intent','browser_fallback'])
def test_pending_original_holds_product_lane_even_between_worker_leases(blank,phase):
    peer=dict(allocation_id=2,order_id='99',item_id='other',status='API artwork waiting',
        api_artwork=dict(policy=api.POLICY,phase=phase))
    with prep.connect() as conn,conn.cursor() as q:prep.save(q,peer)
    assert product.claim() is None and not saved().get('product_browser')
    peer['api_artwork']['phase']='verified'
    with prep.connect() as conn,conn.cursor() as q:prep.save(q,peer)
    assert product.claim()['kind']=='product'


def test_unrelated_order_does_not_block_product_selection(blank):
    with prep.connect() as conn,conn.cursor() as q:
        prep.save(q,dict(allocation_id=2,order_id='unrelated',status='API artwork waiting',
            api_artwork=dict(policy=api.POLICY,phase='ingest_intent')))
    assert product.claim()['kind']=='product'


def test_new_api_lease_between_planning_and_commit_discards_product_claim(blank,monkeypatch):
    original=browser.save;once=[]
    def race(stage,key,value):
        if not once:
            once.append(True)
            with prep.connect() as conn,conn.cursor() as q:
                q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                    ('orders_api_artwork_lease:99',json.dumps(dict(owner='synthetic',until=(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat()))))
        return original(stage,key,value)
    monkeypatch.setattr(browser,'save',race)
    assert product.claim() is None and not saved().get('product_browser')


def test_api_waits_until_sibling_product_selection_has_a_verified_receipt(ready):
    db,supplier=ready
    peer=dict(allocation_id=2,order_id='99',item_id='other',status='Selecting product',
              product_browser=dict(started=True,verified=False))
    with db() as conn,conn.cursor() as q:prep.save(q,peer)
    assert worker.tick() is False and supplier.writes==[]
    peer['product_browser']['verified']=True
    with db() as conn,conn.cursor() as q:prep.save(q,peer)
    assert worker.tick() is True and supplier.writes==['ingest','patch']


def test_legacy_business_failure_is_readmitted_to_same_intent_not_a_reset(ready):
    db,supplier=ready;supplier.lost='ingest'
    assert worker.tick() is False
    value=prep.read(1);receipt=deepcopy(value['api_artwork'])
    value.update(status='Needs review',message='The API artwork source or draft business details changed.')
    value['api_artwork']['retry_at']='2020-01-01T00:00:00+00:00'
    with db() as conn,conn.cursor() as q:prep.save(q,value)
    supplier.lost=None
    assert worker.tick()
    current=prep.read(1)
    assert current['api_artwork']['name']==receipt['name'] and supplier.writes==['ingest','patch']
    assert current['api_artwork']['business_recovery_policy']=='verified-sibling-products-v1'
    assert current['api_artwork']['phase']=='verified' and not current.get('reset_generation')


@pytest.mark.parametrize('phase',['prepared','ingest_intent','patch_intent','browser_fallback'])
def test_qa_waits_for_pending_sibling_original_even_between_leases(store,monkeypatch,phase):
    value,snap,supplier,_=qa_fixture()
    monkeypatch.setattr(browser,'context',lambda _:(supplier,lambda _:snap,None,False))
    peer=dict(allocation_id=2,order_id='99',item_id='other',status='API artwork waiting',
              api_artwork=dict(policy=api.POLICY,phase=phase))
    with store() as conn,conn.cursor() as q:
        prep.save(q,value);prep.save(q,peer)
    assert qa.claim() is None and not prep.read(1).get('dashboard_qa')
    peer['api_artwork']['phase']='verified'
    with store() as conn,conn.cursor() as q:prep.save(q,peer)
    assert qa.claim()['kind']=='qa'


def test_qa_plan_discards_if_api_lease_appears_before_commit(store,monkeypatch):
    value,snap,supplier,_=qa_fixture()
    monkeypatch.setattr(browser,'context',lambda _:(supplier,lambda _:snap,None,False))
    with store() as conn,conn.cursor() as q:prep.save(q,value)
    original=browser.save;once=[]
    def race(stage,key,current):
        if not once:
            once.append(True)
            with store() as conn,conn.cursor() as q:
                q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                    ('orders_api_artwork_lease:99',json.dumps(dict(owner='synthetic',until=(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat()))))
        return original(stage,key,current)
    monkeypatch.setattr(browser,'save',race)
    assert qa.claim() is None and not prep.read(1).get('dashboard_qa')


def test_active_qa_fences_api_until_the_qa_handoff_finishes(ready):
    db,supplier=ready
    peer=dict(allocation_id=2,order_id='99',item_id='other',status=qa.ACTIVE,
              dashboard_qa=dict(started=False,verified=False))
    with db() as conn,conn.cursor() as q:prep.save(q,peer)
    assert worker.tick() is False and supplier.writes==[]
    peer.update(status='Waiting for order');peer['dashboard_qa']['verified']=True
    with db() as conn,conn.cursor() as q:prep.save(q,peer)
    assert worker.tick() and supplier.writes==['ingest','patch']


def test_active_qa_fences_product_selection(blank):
    peer=dict(allocation_id=2,order_id='99',item_id='other',status=qa.ACTIVE,
              dashboard_qa=dict(started=False,verified=False))
    with prep.connect() as conn,conn.cursor() as q:prep.save(q,peer)
    assert product.claim() is None and not saved().get('product_browser')


def test_unrelated_api_and_product_work_does_not_block_qa(store,monkeypatch):
    value,snap,supplier,_=qa_fixture()
    monkeypatch.setattr(browser,'context',lambda _:(supplier,lambda _:snap,None,False))
    with store() as conn,conn.cursor() as q:
        prep.save(q,value)
        prep.save(q,dict(allocation_id=2,order_id='unrelated',api_artwork=dict(phase='patch_intent'),
                         product_browser=dict(verified=False)))
    assert qa.claim()['kind']=='qa'
