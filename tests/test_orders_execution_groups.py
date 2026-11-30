from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
import pytest
import orders_execution as execution
import prodigi_preparation as prep
import prodigi_browser as browser
import prodigi_dashboard_qa as qa
import prodigi_product_browser as product
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_product_browser import blank
from test_prodigi_order_group import pair
from test_prodigi_dashboard_qa import options

WORKER='00000000-0000-4000-8000-000000000001'


def ack(plan,kind):
    return execution.acknowledge(dict(key=plan['key'],kind=kind,token=plan['token'],action='accept',worker_id=WORKER,version='1.7.68',stage='received'))


def expire(kind):
    with prep.connect() as c,c.cursor() as q:
        q.execute("UPDATE app_settings SET value=jsonb_set(value,'{lease_until}',%s::jsonb) WHERE key=%s",
                  (json.dumps((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()),'orders_execution:1:'+kind))


def grouped(pair,monkeypatch):
    a,b,p,_=pair
    monkeypatch.setattr(browser,'context',lambda _:(p,prep.resolve,None,False))
    with prep.connect() as c,c.cursor() as q:
        for unit in (a,b):
            unit.pop('dashboard_qa');unit.pop('submission',None);unit['status']=qa.WAITING;prep.save(q,unit)
    plan=qa.claim(exact_item_supported=True,batch_supported=True,sequential_supported=True,item_qa_supported=True,lease_supported=True)
    assert plan['lease_required']
    return plan,p


def test_product_selection_requires_ack_and_expired_unused_leases_cannot_be_replayed(blank):
    plan=product.claim(lease_supported=True)
    with pytest.raises(PermissionError):product.permit(plan['key'],plan['token'],plan['sha256'])
    ack(plan,'product')
    assert product.permit(plan['key'],plan['token'],plan['sha256'])=={'permitted':True}
    with pytest.raises(ValueError):product.permit(plan['key'],plan['token'],plan['sha256'])
    assert not blank.writes


def test_grouped_qa_siblings_share_one_primary_execution_lease(pair,monkeypatch):
    plan,p=grouped(pair,monkeypatch)
    with prep.connect() as c,c.cursor() as q:
        for aid in (1,2):
            value=prep.read(aid);value['dashboard_qa']['claimed_at']=(datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat();prep.save(q,value)
    ack(plan,'qa')
    assert prep.read(2)['dashboard_qa']['execution_allocation_id']==1
    assert execution.recover({'id':'fixture'})==0
    expire('qa')
    assert execution.recover({'id':'fixture'})==1
    assert all(prep.read(i)['status']==qa.WAITING for i in (1,2))
    assert all('dashboard_qa' not in prep.read(i) for i in (1,2))
    assert qa.finish(plan['key'],plan['token'],None)['status']=='Handoff unavailable'
    assert not p.writes


def test_consumed_grouped_qa_permission_is_isolated_for_readback_without_rearming(pair,monkeypatch):
    plan,p=grouped(pair,monkeypatch);ack(plan,'qa');expire('qa')
    with prep.connect() as c,c.cursor() as q:
        for aid in (1,2):
            value=prep.read(aid);value['dashboard_qa'].update(started=True,claimed_at=(datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat());prep.save(q,value)
    assert execution.recover({'id':'fixture'})==1
    assert all(prep.read(i)['status']=='Needs review' and prep.read(i)['dashboard_qa']['started'] for i in (1,2))
    assert not p.writes


def test_grouped_shipping_permission_requires_the_primary_execution_ack(pair,monkeypatch):
    plan,p=grouped(pair,monkeypatch)
    evidence=dict(options=options(),current='standard',target='budget')
    with pytest.raises(PermissionError):qa.permit(plan['key'],plan['token'],evidence)
    ack(plan,'qa')
    assert qa.permit(plan['key'],plan['token'],evidence)['permitted'] is True
    assert all(prep.read(i)['dashboard_qa']['started'] for i in (1,2))
    assert not p.writes


def test_blocked_first_qa_candidate_does_not_starve_the_next_eligible_edition(pair,monkeypatch):
    a,b,p,_=pair
    monkeypatch.setattr(browser,'context',lambda _:(p,prep.resolve,None,False))
    with prep.connect() as c,c.cursor() as q:
        for unit in (a,b):
            unit.pop('submission',None);unit['status']=qa.WAITING
            if unit['allocation_id']==2:unit.pop('dashboard_qa')
            prep.save(q,unit)
    plan=qa.claim(exact_item_supported=True)
    assert plan['key']=='prodigi_prepare:2' and not p.writes
