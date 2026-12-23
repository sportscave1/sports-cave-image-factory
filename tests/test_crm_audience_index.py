"""Synthetic campaign projections. No provider calls or real customers."""
from dataclasses import replace
from datetime import timedelta
import json
import os
import time
import uuid
from crm_campaign_audience_jobs import cached
from unittest.mock import Mock,patch

import pytest
from crm_campaign_audience_index import Index,cold_count,rebuild,summarize,update
from crm_campaign_audience_jobs import expired,key_for,request,tick
from crm_campaign_send import final_audience
from crm_campaign_store import CampaignStore
from crm_logic import now,recipient_hash
from crm_shopify import Shopify,gid
from tests.crm_db_fixture import connect
from tests.crm_fixtures import ShopifyFixture
from tests.test_crm_audience_jobs import DOC
from tests.test_crm_fast_review import store as mock_store

S1,S2=gid(100,'Segment'),gid(101,'Segment')


def setup(count=10):
    wire=ShopifyFixture(count)
    for c in wire.customers:c['emailMarketingConsent']['marketingState']='SUBSCRIBED'
    db=mock_store()
    db.q.return_value=[]
    shop=Shopify(wire)
    idx=Index()
    idx.refresh(shop,db)
    return idx,shop,wire,db


def test_market_parity_bulk_no_private_profiles_and_no_shopify_on_warm_reads():
    index,shop,wire,db=setup(2868)
    before=len(wire.calls)
    t=time.perf_counter()
    counts={m:index.count(shop,db,dict(DOC,market=m),{}) for m in index.view.markets}
    print('six warm selections ms',round(1000*(time.perf_counter()-t),2))
    assert len(wire.calls)==before
    for m,row in counts.items():
        fresh=final_audience(shop,db,dict(DOC,market=m))
        assert all(row[k]==fresh[k] for k in ('eligible','members','excluded'))
    assert len(wire.calls)>before
    for private in ('@','token=','firstName','https://','Collector '):
        assert private not in str(index.view)
    assert index.count(shop,db,DOC,{'version':'changed'}) is None
    assert index.count(Mock(namespace='other'),db,DOC,{}) is None
    assert index.count(shop,db,dict(DOC,campaign_key='sc_journal_x'),{}) is None
    assert index.count(shop,db,dict(DOC,market_audience=False),{}) is None
    index.view=replace(index.view,started=time.time()-301)
    assert index.count(shop,db,DOC,{}) is None


def test_location_intersects_union_dedupes_and_never_broadens_missing_sport():
    index,shop,wire,db=setup()
    index.view=replace(index.view,sports={S1:{gid(1),gid(2),gid(3)},S2:{gid(3),gid(6)}},sport_stamp=time.time())
    doc=dict(DOC,market='AU',shopify_segment_store=shop.namespace,shopify_segment_ids=[S2,S1])
    assert index.count(shop,db,doc,{})['eligible']==2
    assert index.count(shop,db,dict(doc,market='Global'),{})['eligible']==4
    assert index.count(shop,db,dict(doc,shopify_segment_store='wrong'),{}) is None
    assert index.count(shop,db,dict(doc,shopify_segment_ids=[gid(999,'Segment')]),{}) is None
    index.view=replace(index.view,sport_stamp=time.time()-301)
    assert index.count(shop,db,doc,{}) is None


def test_signed_event_reloads_current_facts_once_and_rebuilds_when_ambiguous():
    index,shop,wire,db=setup()
    v=replace(index.view,bindings={k:gid(i+1,'Segment') for i,k in enumerate(index.view.markets)})
    wire.customers[0]['emailMarketingConsent']['marketingState']='UNSUBSCRIBED'
    db.q.return_value=[dict(event_id='one',topic='customers_email_marketing_consent/update',related_customer_id=gid(1))]
    before=len(wire.calls)
    new=update(v,shop,db,{'version':1})
    assert gid(1) not in new.markets['Global'] and gid(1) in v.markets['Global']
    assert len(wire.calls)-before==2
    assert update(new,shop,db,{'version':2}).contacts==new.contacts
    assert len(wire.calls)-before==2
    db.q.return_value=[dict(event_id='r',topic='customers/redact',related_customer_id=gid(2))]
    assert gid(2) not in update(new,shop,db,{}).contacts
    db.q.return_value=[dict(event_id='s',topic='segments/update',related_customer_id='')]
    assert update(new,shop,db,{}) is None
    db.q.return_value=[dict(event_id='o',topic='orders/paid',related_customer_id=gid(3))]
    with patch.object(shop,'campaign_customer_batch',return_value=[]):
        assert update(new,shop,db,{}) is None
    with patch('crm_campaign_audience_index.changed_memberships',return_value={v.bindings['Global']}):
        refresh=update(new,shop,db,{})
        assert gid(3) not in refresh.markets['AU'] and gid(3) in refresh.markets['Global']


def test_conflicting_nonmember_suppression_and_unique_expiry_buckets():
    idx,shop,wire,db=setup(7)
    rows=wire.customers
    rows[1]['email']=rows[0]['email']
    rows[6]['email']=rows[5]['email']
    rows[6]['emailMarketingConsent']['marketingState']='UNSUBSCRIBED'
    view=rebuild(shop,db,{})
    at=now()
    cutoff=at-timedelta(hours=16)
    address=recipient_hash(rows[0]['email'])
    db.active_suppression_hashes.return_value=({recipient_hash(rows[3]['email'])},{gid(5)})
    db.q.return_value=[dict(recipient_hash=address,submitted=cutoff),
        dict(recipient_hash=recipient_hash(rows[2]['email']),submitted=cutoff+timedelta(seconds=70))]
    result=summarize(view,view.markets['Global'],db,16,at)
    assert result['excluded']==dict(smart_sending=3,local_suppression=2,conflicting_consent=1)
    assert result['eligible']==0 and result['members']==6
    release=result['smart_release']
    assert release['first']==int(at.timestamp())+1 and release['last']==release['first']+70
    assert release['total']==2
    job=dict(summary=result,finished=time.time())
    assert not expired(job,at.timestamp()) and expired(job,release['first'])
    db.q.return_value=[]
    fresh=summarize(view,view.markets['Global'],db,16,at+timedelta(seconds=71))
    assert fresh['eligible']==2 and fresh['excluded']['duplicate']==1
    assert 'smart_release' not in fresh
    assert address not in json.dumps(result)


@pytest.mark.skipif(os.getenv('CRM_TEST_POSTGRES')!='1',reason='Disposable PostgreSQL only')
def test_durable_worker_uses_index_and_recomputes_when_hold_expires():
    idx,shop,wire,_=setup(2868)
    db=CampaignStore(connect)
    key=key_for(shop,DOC)
    revision=db.state('cache_version')
    idx.view=replace(idx.view,revision=revision)
    calls=len(wire.calls)
    with patch('crm_campaign_audience_jobs.final_audience',side_effect=AssertionError('No rescan')):
        start=time.perf_counter()
        request(db,key,DOC)
        assert tick(db,shop,idx)
        job=request(db,key,DOC)
        print('warm local SQL queue through Ready ms',round((time.perf_counter()-start)*1000,2))
        assert job['status']=='ready' and job['summary']['eligible']==2868
        assert 'recipients' not in json.dumps(job)
        job['summary']['smart_release']={'first':time.time()-1}
        db.set_state(key,job)
        # Even with no browser poll, one worker refreshes an expired bucket.
        assert tick(db,shop,idx)
        assert not tick(db,shop,idx)
        assert request(db,key,DOC)['status']=='ready' and len(wire.calls)==calls
    newer=update(idx.view,shop,db,{'version':2})
    assert newer.revision=={'version':2}


def test_expiry_label_uses_sydney_time_and_omits_stale_predictions():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string("""
from crm_campaign_controls import release_forecast
release_forecast(dict(hours=16,total=216,first=1798048597,last=1798048631,upcoming=[[1798048597,100]]),False)
release_forecast({'total':99},True)
""")
    app.run()
    assert not app.exception
    text=str([c.value for c in app.caption])
    assert '216' in text and 'AEDT' in text and '+100' in text and 'Updating' in text and '99' not in text


def test_new_buyer_generation_loads_without_market_rescan_and_older_webhooks_fail_closed():
    idx,shop,wire,db=setup()
    from crm_buyer_segments import snapshot_key
    before=len(wire.calls)
    buyers={'timestamp':time.time(),'segments':{S1:{'members':[gid(2)]}}}
    db.state.side_effect=lambda key:buyers if key==snapshot_key(shop) else {}
    buyers['source_at']=buyers['timestamp']-5
    db.q.return_value=[{'event_id':'newer'}]
    idx.refresh(shop,db)
    assert not idx.view.sports
    assert db.q.call_args.args[1]==(buyers['source_at'],)
    db.q.return_value=[]
    idx.next_buyer_check=0
    idx.refresh(shop,db)
    assert idx.view.sports=={S1:{gid(2)}} and len(wire.calls)==before


def test_cold_selection_reuses_eligibility_and_reports_upcoming_releases():
    idx,shop,wire,db=setup(501)
    h=recipient_hash(wire.customers[0]['email'])
    db.q.return_value=[dict(recipient_hash=h,submitted=now()-timedelta(hours=3))]
    db.recent_marketing_hashes.return_value={h}
    fresh=final_audience(shop,db,DOC)
    summary=cold_count(shop,db,DOC)
    assert summary['smart_release']['total']==1
    assert all(summary[k]==fresh[k] for k in ('eligible','members','excluded'))
    assert 'profiles' not in summary and 'recipients' not in summary


@pytest.mark.skipif(os.getenv('CRM_TEST_POSTGRES')!='1',reason='Disposable PostgreSQL only')
def test_persisted_receipts_and_local_optouts_invalidate_ready_selection():
    idx,shop,wire,_=setup(8)
    db=CampaignStore(connect)
    db.seed()
    key=key_for(shop,dict(DOC,smart_hours=13))
    doc=dict(DOC,smart_hours=13)
    idx.view=replace(idx.view,revision=db.state('cache_version'))
    address=recipient_hash(wire.customers[0]['email'])
    ids=[str(uuid.uuid4()) for _ in range(3)]
    try:
        request(db,key,doc)
        assert tick(db,shop,idx)
        job=request(db,key,doc)
        assert job['status']=='ready' and job['summary']['eligible']==8
        with db.db() as conn:
            assert cached(conn,key,time.time())==job
            assert cached(conn,key,time.time()+301) is None
        for i,(hours,test) in enumerate([(9,False),(4,False),(1,True)]):
            db.q("""INSERT INTO crm_marketing_sends(idempotency_key,template_id,template_version,
              status,provider_email_id,first_submitted_at,test_send,recipient_hash)
              SELECT %s,template_id,version,'ACCEPTED',%s,now()-(%s*interval '1 hour'),%s,%s
              FROM crm_template_versions LIMIT 1""",(ids[i],ids[i],hours,test,address))
        with db.db() as conn:assert cached(conn,key,time.time()) is None
        assert request(db,key,doc)['status']=='queued'
        with db.db() as conn:assert cached(conn,key,time.time())['status']=='queued'
        assert tick(db,shop,idx)
        summary=request(db,key,doc)['summary']
        assert summary['eligible']==7 and summary['smart_release']['total']==1
        assert abs(summary['smart_release']['first']-time.time()-9*3600)<5
        db.suppress(address,None,'unsubscribe','fixture')
        with db.db() as conn:assert cached(conn,key,time.time()) is None
        assert request(db,key,doc)['status']=='queued'
        assert tick(db,shop,idx)
        summary=request(db,key,doc)['summary']
        assert summary['excluded']=={'local_suppression':1}
        assert 'smart_release' not in summary
    finally:
        db.q('DELETE FROM crm_marketing_sends WHERE idempotency_key=ANY(%s)',(ids,))
        db.q("DELETE FROM crm_suppressions WHERE recipient_hash=%s AND source='fixture'",(address,))
