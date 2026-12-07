"""Phase 4: synthetic scale, failure recovery and operational signals.

Uses disposable PGlite and mocked provider transports, never an app preview or
production connection. Durations are local samples, not a production SLO claim.
"""
import json
import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

import orders_feed as feed
import orders_listing as listing
from tests.test_orders_lightweight import light
from tests.test_orders_database_pagination import database, sql


def client_for(monkeypatch):
    import files_upload_api
    monkeypatch.setattr(files_upload_api,'_request_user',lambda *a,**k:{'id':'synthetic','admin':True,'session_version':1})
    return TestClient(Starlette(routes=[Route('/feed',feed.feed,methods=['POST']),Route('/counts',feed.page_counts,methods=['POST'])]))


def request_body(**changes):
    return dict(query='',known={},page=0,filter='all',opened='',cursor=None,purpose='initial',**changes)


def test_five_thousand_orders_are_fully_reachable_with_bounded_pages_and_server_retention(light,monkeypatch,caplog):
    import supabase_backend as db
    cur,calls,_=light
    original_read=db._run_read_operation
    def timed_read(operation,fn):
        began=time.perf_counter();value,diagnostic=original_read(operation,fn)
        return value,{**diagnostic,'duration_ms':(time.perf_counter()-began)*1000}
    monkeypatch.setattr(db,'_run_read_operation',timed_read)
    cur.execute("""INSERT INTO shopify_orders(shopify_order_id,order_name,order_number,customer_name,
        customer_email,created_at,source_name,fulfillment_status,raw_json)
        SELECT 'gid://shopify/Order/'||lpad(i::text,6,'0'),'#SYN'||i,i::text,'Synthetic customer',
        'synthetic@example.invalid','2026-01-01'::timestamptz,'web','','{"financial_status":"paid"}'
        FROM generate_series(121,5000) i;
      INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,shopify_product_id,
        quantity,product_title,variant_title,sku,shopify_handle)
        SELECT shopify_order_id,'gid://shopify/LineItem/'||order_number,'100',1,'Synthetic print','Black','SYN','synthetic'
        FROM shopify_orders WHERE order_number::int>120;
      INSERT INTO edition_orders(id,shopify_order_id,shopify_line_item_id,edition_number,edition_total,
        allocation_index,shopify_product_gid,status,allocation_valid,identity_enforced)
        SELECT o.order_number::bigint,o.shopify_order_id,l.shopify_line_item_id,1,100,1,
        'gid://shopify/Product/100','assigned',true,true FROM shopify_orders o
        JOIN shopify_order_lines l USING(shopify_order_id) WHERE o.order_number::int>120;
      INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,shopify_product_id,
        quantity,product_title,variant_title,sku,shopify_handle)
        SELECT shopify_order_id,'gid://shopify/LineItem/'||(10000+order_number::int),'100',1,'Second synthetic print','Oak','SYN2','synthetic'
        FROM shopify_orders;
      INSERT INTO edition_orders(id,shopify_order_id,shopify_line_item_id,edition_number,edition_total,
        allocation_index,shopify_product_gid,status,allocation_valid,identity_enforced)
        SELECT 10000+o.order_number::bigint,o.shopify_order_id,'gid://shopify/LineItem/'||(10000+o.order_number::int),2,100,1,
        'gid://shopify/Product/100','assigned',true,true FROM shopify_orders o;
      INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1','{"status":"Needs review"}'),
        ('prodigi_prepare:5000','{"status":"Complete"}');
      ANALYZE;
    """)
    actor={'id':'synthetic','admin':True,'session_version':1}
    client=client_for(monkeypatch);caplog.set_level(logging.INFO,logger='orders_feed')
    seen=set();cursor=None;samples=[];payloads=[];first=None;started=time.perf_counter()
    for page in range(200):
        began=time.perf_counter()
        body=request_body();body.update(page=page,cursor=cursor,purpose='initial' if page==0 else 'next')
        response=client.post('/feed',json=body)
        assert response.status_code==200,response.text
        current=response.json()
        samples.append((time.perf_counter()-began)*1000)
        payloads.append(len(response.content))
        assert len(current['rows'])==50
        assert not seen.intersection(current['order'])
        seen.update(current['order']);cursor=current['page_info']['next_cursor']
        assert len(feed._windows)<=24
        assert sum(len(w['raw']) for w in feed._windows.values())<=1200
        assert all(r['details_loaded'] is False for r in current['rows'])
        if first is None:first=current
    assert len(seen)==10000 and cursor is None and not current['page_info']['has_next']
    assert max(payloads)<128*1024
    assert not any(op in ('orders.page.files','orders.page.review') for op,_ in calls)
    assert len([op for op,_ in calls if op=='orders.page.identities'])==200
    assert feed.recalled(actor,'',first['version']) is None
    assert len(feed.recalled(actor,'',current['version'])['raw'])==50
    aggregate=listing.counts(actor)
    assert aggregate['orders']==5000 and aggregate['counts']['all']==10000
    assert listing.select_page(actor,kind='attention')['keys'][0]['aid']=='1'
    assert listing.select_page(actor,kind='complete')['keys'][0]['aid']=='5000'
    ordered=sorted(samples)
    report=dict(dataset='synthetic PostgreSQL/PGlite; local timing only',orders=5000,units=10000,pages=200,
        page_size=50,duplicate_or_missing_units=0,initial_ms=round(samples[0],2),
        p50_ms=round(ordered[math.ceil(len(ordered)*.5)-1],2),p95_ms=round(ordered[math.ceil(len(ordered)*.95)-1],2),
        max_ms=round(max(samples),2),max_payload_bytes=max(payloads),retained_windows=len(feed._windows),
        retained_units=sum(len(w['raw']) for w in feed._windows.values()),
        total_s=round(time.perf_counter()-started,2))
    out=Path('.local/phase4-evidence');out.mkdir(parents=True,exist_ok=True)
    (out/'scale.json').write_text(json.dumps(report,indent=2)+'\n')
    (out/'server-synthetic.log').write_text('\n'.join(r.getMessage() for r in caplog.records if r.name=='orders_feed')+'\n')
    print('QA_BENCH '+json.dumps(report))


def test_source_outage_retains_last_server_window_and_same_cursor_recovers(light,monkeypatch):
    import order_allocator
    actor={'id':'synthetic','admin':True};first=feed.page_window(actor,'')
    original=order_allocator.load_hybrid_orders_snapshot
    monkeypatch.setattr(order_allocator,'load_hybrid_orders_snapshot',lambda **kw:None)
    with pytest.raises(RuntimeError,match='temporarily'):feed.page_window(actor,'',page=1,cursor=first['page_info']['next_cursor'])
    assert feed.recalled(actor,'',first['version'])['rows']==first['rows']
    monkeypatch.setattr(order_allocator,'load_hybrid_orders_snapshot',original)
    second=feed.page_window(actor,'',page=1,cursor=first['page_info']['next_cursor'])
    assert len(second['rows'])==50 and not set(second['order']).intersection(first['order'])


def test_counts_failure_does_not_block_next_and_recovery_recounts(light,monkeypatch,caplog):
    client=client_for(monkeypatch);first=client.post('/feed',json=request_body()).json()
    original=listing.counts
    def broken(*a):raise RuntimeError('private database diagnosis')
    with caplog.at_level(logging.WARNING,'orders_feed'):
        monkeypatch.setattr(listing,'counts',broken)
        assert client.post('/counts',json={'query':''}).status_code==503
    assert 'ORDERS_COUNTS deferred kind=RuntimeError' in caplog.text
    assert 'private database diagnosis' not in caplog.text
    second=request_body();second.update(page=1,cursor=first['page_info']['next_cursor'],purpose='next')
    assert client.post('/feed',json=second).status_code==200
    monkeypatch.setattr(listing,'counts',original)
    assert client.post('/counts',json={'query':''}).json()['counts']['all']==120


def test_rotated_session_cannot_recall_old_raw_review_window(light):
    actor={'id':'synthetic','admin':True,'session_version':1};result=feed.page_window(actor,'')
    assert feed.recalled({**actor,'session_version':2},'',result['version']) is None
    assert feed.recalled(actor,'',result['version']) is not None


def test_cursor_restart_returns_machine_code_and_latest_page_recovers(light,monkeypatch):
    client=client_for(monkeypatch);first=client.post('/feed',json=request_body()).json()
    monkeypatch.setattr(listing,'_SECRET',b'synthetic-restarted-server')
    body=request_body();body.update(page=1,cursor=first['page_info']['next_cursor'],purpose='next')
    response=client.post('/feed',json=body)
    assert response.status_code==409 and response.json()['code']=='orders_cursor_expired'
    assert 'no-store' in response.headers['cache-control']
    assert client.post('/feed',json=request_body()).status_code==200


def test_excess_concurrent_page_requests_reject_without_queuing_and_release_after_failure(monkeypatch):
    ready=threading.Barrier(3);release=threading.Event();gate=threading.BoundedSemaphore(2)
    monkeypatch.setattr(feed,'_page_builders',gate)
    def held(*a,**k):
        ready.wait(timeout=5);assert release.wait(5);raise RuntimeError('synthetic read failure')
    monkeypatch.setattr(feed,'_read_page_window',held)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending=[pool.submit(feed.page_window,{'id':'synthetic'},'') for _ in range(2)]
        try:
            ready.wait(timeout=5)
            started=time.perf_counter()
            for _ in range(100):
                with pytest.raises(feed.OrdersBusy):feed.page_window({'id':'synthetic'},'')
            assert time.perf_counter()-started<1
        finally:release.set()
        for future in pending:
            with pytest.raises(RuntimeError,match='synthetic'):future.result(timeout=5)
    monkeypatch.setattr(feed,'_read_page_window',lambda *a,**k:'recovered')
    assert feed.page_window({'id':'synthetic'},'')=='recovered'


def test_busy_http_has_bounded_retry_hint_and_counts_remain_independent(monkeypatch):
    monkeypatch.setattr(feed,'_page_builders',threading.BoundedSemaphore(0))
    monkeypatch.setattr(listing,'counts',lambda *a:dict(orders=0,counts=dict.fromkeys(listing.KINDS,0)))
    client=client_for(monkeypatch);response=client.post('/feed',json=request_body())
    assert response.status_code==503 and response.json()['code']=='orders_busy'
    assert response.headers['retry-after']=='1'
    assert client.post('/counts',json={'query':''}).status_code==200


def test_http_timing_and_logs_identify_stage_and_bytes_without_customer_or_cursor_data(light,monkeypatch,caplog):
    body=request_body();body['query']='Synthetic customer'
    with caplog.at_level(logging.INFO,'orders_feed'):
        response=client_for(monkeypatch).post('/feed',json=body)
    assert response.status_code==200
    for stage in ('page','index','hydrate','summary','review'):assert 'orders_'+stage+';dur=' in response.headers['server-timing']
    for field in ('index_ms=','hydrate_ms=','summary_ms=','review_ms=','changed=','review_errors=','bytes='):assert field in caplog.text
    assert 'ORDERS_HTTP status=200' in caplog.text
    for secret in (body['query'],'synthetic@example.invalid',response.json()['page_info']['next_cursor']):
        assert secret not in caplog.text
    assert 'bytes='+str(len(response.content)) in caplog.text
