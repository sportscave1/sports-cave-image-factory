"""Aggregate worker, SQL leases, UI and audience authority. Synthetic data only."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading
import time
from unittest.mock import Mock, patch
import uuid

import pytest
from crm_campaign_audience_jobs import Display, claim, finish, key_for, request, tick
from crm_campaign_store import CampaignStore
from crm_campaign_send import final_audience, verify_recipients
from crm_campaign_review_reads import page_profiles
from crm_logic import now
from crm_shopify import Shopify
from tests.crm_db_fixture import connect
from tests.crm_fixtures import ShopifyFixture
from tests.test_crm_campaign_v2 import authority, profile
from tests.test_crm_fast_review import store as mock_store

DOC = dict(market='Global', market_audience=True, smart_hours=16, shopify_segment_ids=[])
SUMMARY = dict(members=2866, eligible=2800, complete=True, checked_at=now().isoformat(), excluded={'duplicate':66})
SQL = pytest.mark.skipif(os.getenv('CRM_TEST_POSTGRES')!='1', reason='Disposable PostgreSQL only')


def fixture():
    shop = authority([profile(1),profile(2,'NZ')])
    shop.namespace = uuid.uuid4().hex
    return shop, CampaignStore(connect), key_for(shop,DOC)


def test_selection_scope_and_content_independence():
    shop,_,key = fixture()
    assert key_for(shop,dict(DOC,content={'subject':'Another'},counts={'eligible':1})) == key
    for change in [dict(smart_hours=10),dict(market='AU'),dict(shopify_segment_ids=['a'])]:
        assert key_for(shop,{**DOC,**change}) != key
    assert key_for(shop,dict(DOC,shopify_segment_ids=['a','b'])) == key_for(shop,dict(DOC,shopify_segment_ids=['b','a']))
    assert key_for(Mock(namespace='other'),DOC) != key


def test_bulk_profiles_conflicts_include_nonmembers():
    wire = ShopifyFixture(2867)
    for customer in wire.customers:
        customer['emailMarketingConsent']['marketingState']='SUBSCRIBED'
    wire.customers[-1]['emailMarketingConsent']['marketingState']='UNSUBSCRIBED'
    wire.customers[-1]['email']=wire.customers[0]['email']
    wire.customers[2]['email']=wire.customers[1]['email']
    state = final_audience(Shopify(wire), mock_store(), DOC)
    assert (state['members'], state['eligible']) == (2866,2864)
    assert state['excluded']=={'duplicate':1,'conflicting_consent':1}
    assert len(wire.calls)==25
    assert len(set(r['hash'] for r in state['recipients']))==2864


def test_previous_review_cannot_authorize_changed_source():
    from crm_campaign_audience_prepare import prepare
    shop = authority([profile(1)])
    store = mock_store()
    job = prepare(None,shop,store,DOC,debounce=0)
    assert job.result()['eligible']==1
    store.state.return_value={'version':'changed'}
    with pytest.raises(ValueError,match='expired'): job.result()


def test_incomplete_or_timed_out_pages_never_authorize():
    shop = Mock()
    shop.campaign_identity_page.return_value={'nodes':[profile(1)],'pageInfo':{'hasNextPage':True,'endCursor':'same'}}
    with pytest.raises(ValueError): page_profiles(shop,set(),time.monotonic()+2)
    with pytest.raises(TimeoutError): page_profiles(shop,set(),time.monotonic()-1)
    recipients = [dict(id='a',hash='one'),dict(id='b',hash='one')]
    for counts in [dict(complete=True,eligible=2),dict(complete=False,eligible=2),dict(complete=True,eligible=1)]:
        with pytest.raises(ValueError): verify_recipients(counts,recipients)


@SQL
def test_concurrent_sessions_one_job_reload_suppression_and_revision():
    shop,store,key = fixture()
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs=list(pool.map(lambda _:request(store,key,DOC,True),range(8)))
    assert len({j['requested'] for j in jobs})==1
    assert tick(store,shop) and not tick(store,shop)
    job=request(CampaignStore(connect),key,DOC)
    assert job['status']=='ready' and job['summary']['eligible']==2
    assert 'example.test' not in json.dumps(job) and 'recipients' not in json.dumps(job)
    shop.campaign_member_ids.assert_called_once()
    store.invalidate()
    next_job=request(store,key,DOC)
    assert next_job['status']=='queued' and next_job['summary']==job['summary']
    old=claim(store,shop)[1]
    assert not claim(store,shop)
    store.invalidate()
    finish(store,key,old,SUMMARY)
    assert store.state(key)['error']=='source_changed'
    assert store.state(key)['summary']==job['summary']


@SQL
def test_worker_claims_literal_store_prefix_across_hex_suffixes():
    from crm_campaign_audience_jobs import prefix
    shop,store,key=fixture()
    other,_,other_key=fixture()
    request(store,other_key,DOC)
    for digit in '09af':
        candidate=prefix(shop)+digit*64
        request(store,candidate,DOC)
        assert claim(store,shop)[0]==candidate
    assert not claim(store,shop)
    assert claim(store,other)[0]==other_key


@SQL
def test_crash_reclaim_and_late_completion_fence():
    shop,store,key = fixture()
    request(store,key,DOC)
    _,old=claim(store,shop)
    store.set_state(key,dict(old,due=time.time()-1))
    _,fresh=claim(store,shop)
    assert fresh['attempt']==2 and fresh['token']!=old['token']
    finish(store,key,old,SUMMARY)
    assert not store.state(key).get('summary')
    finish(store,key,fresh,SUMMARY)
    assert request(store,key,DOC)['status']=='ready'


@SQL
def test_failure_backoff_exhaustion_and_manual_retry():
    shop,store,key = fixture()
    request(store,key,DOC)
    with patch('crm_campaign_audience_jobs.final_audience',side_effect=TimeoutError('sensitive@example.test')):
        for attempt in range(1,4):
            assert tick(store,shop)
            value=request(store,key,DOC)
            assert not tick(store,shop)
            assert value['attempt']==attempt and value['error']=='timeout'
            assert 'sensitive' not in json.dumps(value)
            if attempt<3:
                assert value['due']>time.time()
                store.set_state(key,dict(value,due=time.time()-1))
    assert request(store,key,DOC)['status']=='failed'
    assert request(store,key,DOC,True)['status']=='queued'
    assert tick(store,shop) and request(store,key,DOC)['status']=='ready'


def test_slow_read_does_not_block_or_overwrite_new_selection():
    display=Display()
    slow=threading.Event()
    shop,store,key=fixture()
    def read(store,key,doc,refresh):
        if doc['market']=='Global': slow.wait(3)
        return dict(status='ready',finished=time.time(),summary=dict(SUMMARY,eligible=1 if doc['market']=='AU' else 2))
    australia=dict(DOC,market='AU')
    with patch('crm_campaign_audience_jobs.request',side_effect=read) as loader:
        try:
            start=time.monotonic()
            for _ in range(100): assert display.read(shop,store,DOC)['status']=='queued'
            assert time.monotonic()-start<0.5
            display.read(shop,store,australia)
            for _ in range(100):
                if display.read(shop,store,australia)['status']=='ready':break
                time.sleep(.01)
        finally:
            slow.set()
            display.pool.shutdown()
        assert display.read(shop,store,australia)['summary']['eligible']==1
        assert loader.call_count==2


def test_streamlit_retry_ready_and_stale_without_scoped_rerun():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string("""
import streamlit as st
from crm_campaign_controls import verification_control
verification_control(None,None,{},'a')
""")
    with patch('crm_campaign_audience_jobs.DISPLAY.read') as read:
        read.return_value=dict(status='failed',error='timeout',summary=SUMMARY)
        app.run()
        assert 'Stale' in app.markdown[0].value and 'Failed' in app.markdown[0].value
        read.return_value=dict(status='queued',summary=SUMMARY)
        app.button[0].click().run()
        assert read.call_args.kwargs['refresh'] and not app.exception
        read.return_value=dict(status='ready',summary=SUMMARY)
        app.run()
        assert '2,800 eligible' in app.markdown[0].value and 'Ready' in app.markdown[0].value
        assert 'Last checked' in app.caption[1].value
        assert not app.exception
