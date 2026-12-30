"""Isolated PostgreSQL onboarding: public Brock identity, simulated history/orders only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import threading
from unittest.mock import Mock
import pytest
from tests.test_auto_editions_jobs import database
import supabase_backend as db
import shopify_product_onboarding as onboarding

ROOT = Path(__file__).resolve().parents[1]
PID = 'gid://shopify/Product/15428753948979'


def test_shutdown_releases_lease_and_preserves_unstarted_receipts(state, monkeypatch):
    sql, _, _ = state
    for name in ('first', 'second'):
        db.claim_product_create_webhook_receipt({'id': '123'}, name, 'products/create')
    stop = threading.Event()
    seen = []
    def process(row, database, config):
        seen.append(row['webhook_id'])
        database._update_webhook_event_status(row['webhook_id'], 'processed')
        stop.set()
    monkeypatch.setattr(onboarding, 'process_receipt', process)
    scan = Mock()
    monkeypatch.setattr(onboarding, 'reconcile', scan)
    onboarding.tick(db=db, scan=True, stop=stop)
    assert len(seen) == 1
    scan.assert_not_called()
    assert sorted(r['status'] for r in rows(sql, 'webhook_events')) == ['processed', 'received']
    # Replacement can claim immediately; no ten-minute lease wait.
    stop.clear()
    onboarding.tick(db=db, stop=stop)
    assert len(seen) == 2 and len(set(seen)) == 2


def test_shutdown_mid_scan_replays_page_without_duplicates(state, monkeypatch):
    sql, _, api = state
    stop = threading.Event()
    api.return_value = ({'products': {'nodes': [
        {'id': PID, 'updatedAt': '2026-11-18T00:00:00Z'},
        {'id': 'gid://shopify/Product/999', 'updatedAt': '2026-11-18T00:00:00Z'}],
        'pageInfo': {'hasNextPage': False}}}, '2026-04')
    claim = db.claim_product_create_webhook_receipt
    def interrupted(*args, **kwargs):
        result = claim(*args, **kwargs)
        stop.set()
        return result
    monkeypatch.setattr(db, 'claim_product_create_webhook_receipt', interrupted)
    onboarding.reconcile(db, stop=stop)
    assert len(rows(sql, 'webhook_events')) == 1
    assert not db.get_app_setting(onboarding.CHECKPOINT, {}, ensure_schema_first=False)
    monkeypatch.setattr(db, 'claim_product_create_webhook_receipt', claim)
    onboarding.reconcile(db)
    assert len(rows(sql, 'webhook_events')) == 2
    assert db.get_app_setting(onboarding.CHECKPOINT, {}, ensure_schema_first=False)['checkpoint']


def test_fresh_deliveries_do_not_starve_older_uploads(state, monkeypatch):
    sql, _, _ = state
    sql.execute("INSERT INTO webhook_events(webhook_id,topic,status,payload,received_at) VALUES('older-upload','products/create','received','{}',now()-interval '1 minute'),('new-upload','products/create','received','{}',now())")
    seen = []
    monkeypatch.setattr(onboarding, 'process_receipt', lambda row, *a: seen.append(row['webhook_id']))
    onboarding.drain(db, limit=1)
    assert seen == ['older-upload']


def test_blocked_lease_does_not_postpone_recovery_scan(monkeypatch):
    stop = threading.Event()
    calls = []
    monkeypatch.setattr(onboarding, 'inspect_subscriptions', lambda: None)
    monkeypatch.setattr(onboarding.time, 'monotonic', lambda: 100)
    def tick(**kwargs):
        calls.append(kwargs['scan'])
        if len(calls) == 2:
            stop.set()
            return True
        return None
    monkeypatch.setattr(onboarding, 'tick', tick)
    monkeypatch.setattr(stop, 'wait', lambda _: None)
    onboarding.run(stop)
    assert calls == [True, True]


def test_product_process_handles_shutdown_signal_and_restores_handler(monkeypatch):
    import signal
    previous = signal.getsignal(signal.SIGTERM)
    def run(stop):
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        assert stop.is_set()
    monkeypatch.setattr(onboarding, 'run', run)
    assert onboarding.main() == 0
    assert signal.getsignal(signal.SIGTERM) == previous


def test_tick_bounds_scan_and_keeps_continuation_due(state, monkeypatch):
    _, _, _ = state
    db.set_app_setting(onboarding.CHECKPOINT, {'after': 'next-page'}, ensure_schema_first=False)
    drain, scan = Mock(return_value=0), Mock()
    monkeypatch.setattr(onboarding, 'drain', drain)
    monkeypatch.setattr(onboarding, 'reconcile', scan)
    assert onboarding.tick(db=db, scan=True) == 'scan_pending'
    assert drain.call_args.kwargs['limit'] == 5
    assert scan.call_args.kwargs['max_pages'] == 1
    assert scan.call_args.kwargs['page_size'] == 10

@pytest.fixture
def state(database, monkeypatch):
    monkeypatch.setenv('SHOPIFY_STORE_DOMAIN','fixture.myshopify.com')
    jobs, sql = database
    jobs.connect.commit = lambda self: None
    type(sql).rowcount = 1
    sql.execute((ROOT/'tests/fixtures/edition_base.sql').read_text().replace('CREATE ROLE anon; CREATE ROLE authenticated;', ''))
    for name in ('create_edition_runs_phase2.sql','20260825_atomic_edition_allocation_ledger.sql','20260912045939_independent_edition_cursor.sql','20261008041452_edition_version_transitions.sql','20261008045733_edition_version_guard_hardening.sql','20261008065000_explicit_edition_cursor_override.sql','20261008090000_edition_admin_cursor_repair.sql'):
        sql.execute((ROOT/'migrations'/name).read_text().replace('CREATE EXTENSION IF NOT EXISTS pgcrypto;', ''))
    sql.execute('''ALTER TABLE edition_orders ADD COLUMN product_handle text;
      ALTER TABLE edition_products ADD COLUMN raw jsonb, ADD COLUMN synced_at timestamptz;
      ALTER TABLE shopify_products ADD UNIQUE(shopify_product_id), ADD COLUMN legacy_resource_id text,
      ADD COLUMN title text, ADD COLUMN vendor text, ADD COLUMN product_type text, ADD COLUMN raw_json jsonb,
      ADD COLUMN raw jsonb, ADD COLUMN synced_at timestamptz, ADD COLUMN updated_at timestamptz;
      CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz);
      CREATE TABLE webhook_events(webhook_id text PRIMARY KEY,topic text,status text,shop_domain text,source text,payload jsonb,
      received_at timestamptz,processed_at timestamptz,error_message text,inserted_count int,skipped_count int,
      affected_handles_count int,processing_elapsed_ms int,new_order_inserted bool,shopify_order_id text,shopify_order_name text);''')
    monkeypatch.setattr(db,'connect',jobs.connect)
    monkeypatch.setattr(db,'is_configured',lambda:True)
    monkeypatch.setattr(db,'_mirror_pending_registered_product',lambda *a,**k:False)
    monkeypatch.setenv('AUTO_EDITIONS_V15_ENABLED','false')
    monkeypatch.setattr('product_sport_tag_sync.sync_product_sport_tags',lambda *a,**k:dict(status='verified',review=[]))
    product=dict(shopify_product_id=PID,legacy_resource_id=PID.rsplit('/',1)[-1],title='Peter Brock — King of the Mountain',
        handle='peter-brock-king-of-the-mountain-wall-art',status='ACTIVE',vendor='Sports Cave',product_type='Framed Art',
        created_at=(onboarding.now()-timedelta(hours=1)).isoformat(),metafields=[],tags=['sc-upload-2f31a872ebc54dcb8e9ea83bcf31bc11','sc-edition-limit-100'],
        online_store_url='https://fixture.invalid/brock',_edition_registration_canonical=True)
    monkeypatch.setattr(db.shopify_sync,'fetch_product_by_shopify_id',lambda *a,**k:deepcopy(product))
    history=Mock(return_value=({'orders':{'nodes':[],'pageInfo':{'hasNextPage':False}}},'2026-04'))
    monkeypatch.setattr(db.shopify_sync,'graphql_request',history)
    return sql,product,history


def deliver(event='local-create'):
    claim=db.claim_product_create_webhook_receipt({'id':PID.rsplit('/',1)[-1]},event,'products/create',shop_domain='fixture.myshopify.com')
    onboarding.drain(db)
    return claim


def rows(sql,table):
    sql.execute('SELECT * FROM '+table)
    return deepcopy(sql.fetchall())


def test_brock_targeted_import_duplicates_out_of_order_and_first_order(state):
    sql,p,history=state
    assert not deliver()['duplicate']
    before=rows(sql,'edition_products')
    assert len(before)==1
    row=before[0]
    assert row['shopify_product_gid']==PID
    assert (row['next_edition_number'],row['sold_count'],row['remaining_count'],row['edition_total'])==(1,0,100,100)
    assert len(rows(sql,'edition_runs'))==1
    assert not rows(sql,'edition_orders') and not rows(sql,'certificates')
    assert deliver()['duplicate']
    # Real existing SQL allocator; two retries of the same concurrent first order.
    def allocate(_):
        with db.connect() as conn, conn.cursor() as cur:
            cur.execute('SELECT allocate_edition_line_units_atomic(%s,%s,%s,%s,%s,%s,%s,%s) AS result',
                ('shopify','local-order','local-line',PID,1,'local-order','#LOCAL','local-line'))
            return cur.fetchone()['result']
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(allocate, i) for i in range(2)]
        futures.append(pool.submit(deliver,'out-of-order-old-event'))
        for future in futures:future.result()
    allocated=rows(sql,'edition_orders')
    assert len(allocated)==1 and allocated[0]['edition_number']==1
    assert len(rows(sql,'edition_runs'))==1
    assert rows(sql,'edition_products')[0]['next_edition_number']==2
    assert not rows(sql,'certificates')


def test_disabled_new_product_resumes_same_receipt_after_explicit_enable(state):
    sql, product, history = state
    product['metafields'] = [dict(namespace='sports_cave', key='edition_enabled', value='false')]
    deliver('disabled-new-product')
    assert not rows(sql, 'edition_products')
    receipt = rows(sql, 'webhook_events')[0]
    assert receipt['status'] == 'pending'
    assert receipt['error_message'] == 'explicitly_disabled_mirror_requires_review'
    history.assert_not_called()

    # The operator corrects Shopify metadata; retry must refetch current state.
    product['metafields'][0]['value'] = 'true'
    sql.execute("UPDATE webhook_events SET processed_at=now()-interval '2 hours'")
    onboarding.drain(db)
    edition = rows(sql, 'edition_products')[0]
    assert (edition['edition_total'], edition['next_edition_number'],
            edition['sold_count'], edition['remaining_count']) == (100, 1, 0, 100)
    assert len(rows(sql, 'edition_runs')) == 1
    assert rows(sql, 'webhook_events')[0]['status'] == 'processed'
    assert deliver('disabled-new-product')['duplicate']
    assert len(rows(sql, 'edition_products')) == 1
    assert not rows(sql, 'edition_orders')


def test_bulk_scan_retains_new_webhook_priority_without_processing_inside_scan(state, monkeypatch):
    sql, product, api = state
    db.claim_product_create_webhook_receipt(
        {'id': PID.rsplit('/', 1)[-1]}, 'urgent-upload', 'products/create',
        shop_domain='fixture.myshopify.com')
    scan_product = 'gid://shopify/Product/999'
    original = onboarding.process_receipt
    observed = []

    def process(row, database, config=None):
        observed.append(row['webhook_id'])
        if row['payload']['id'] == '999':
            # A queued upload must already be registered before scan work runs.
            assert len(rows(sql, 'edition_products')) == 1
            assert rows(sql, 'webhook_events')[0]['status'] == 'processed'
            database._update_webhook_event_status(row['webhook_id'], 'processed')
            return {}
        return original(row, database, config)

    def graphql(query, variables=None, **kwargs):
        if query == onboarding.PRODUCT_PAGE:
            return {'products': {'nodes': [dict(id=scan_product, updatedAt='2026-11-04T00:00:00Z')],
                                 'pageInfo': {'hasNextPage': False}}}, '2026-04'
        return {'orders': {'nodes': [], 'pageInfo': {'hasNextPage': False}}}, '2026-04'

    monkeypatch.setattr(onboarding, 'process_receipt', process)
    api.side_effect = graphql
    renew = Mock()
    onboarding.reconcile(db, renew=renew)
    assert observed == []
    onboarding.drain(db, renew=renew)
    assert observed[0] == 'urgent-upload'
    assert observed[1].startswith('edition-recovery-')
    assert len(rows(sql, 'edition_runs')) == 1
    assert renew.called
    assert db.get_app_setting(onboarding.CHECKPOINT, {}, ensure_schema_first=False)['checkpoint']


def test_late_metadata_and_retry_survive_worker_recreation(state):
    sql,p,history=state
    p['tags'].append('sc-edition-limit-75')
    deliver()
    assert not rows(sql,'edition_products')
    assert rows(sql,'webhook_events')[0]['status']=='pending'
    p['tags'].remove('sc-edition-limit-75')
    sql.execute("UPDATE webhook_events SET processed_at=now()-interval '2 hours'")
    history.side_effect=ConnectionError('simulated Shopify outage')
    onboarding.drain(db)
    assert rows(sql,'webhook_events')[0]['status']=='failed'
    assert not rows(sql,'edition_products')
    history.side_effect=None
    sql.execute("UPDATE webhook_events SET processed_at=now()-interval '2 hours'")
    onboarding.drain(db)
    assert len(rows(sql,'edition_products'))==1
    assert rows(sql,'webhook_events')[0]['status']=='processed'


def test_new_edition_and_allocations_feed_quiz_catalogue(state):
    from product_quiz_publish import compile_catalogue
    from product_quiz_store import QuizStore

    sql,product,_=state
    product['tags'].append('Sport: V8 Supercars')
    sql.execute('CREATE TABLE crm_runtime_state(key text PRIMARY KEY,value jsonb)')

    class LocalQuizStore(QuizStore):
        def q(self, statement, args=(), one=False):
            sql.execute(statement,args)
            return sql.fetchone() if one else sql.fetchall()

    store=LocalQuizStore()
    token=db._ACTIVE_DATABASE_READ_CURSOR.set(sql)
    try:
        assert store.catalogue_rows()==[]
        deliver()
        eligible,_=compile_catalogue(store.catalogue_rows(),{},{})
        assert [(p['id'],p['sports'],p['next_number'],p['edition_total']) for p in eligible]==[
            (PID,['V8 Supercars'],1,100)]
        sql.execute('SELECT allocate_edition_line_units_atomic(%s,%s,%s,%s,%s,%s,%s,%s)',
                    ('shopify','local-order','local-line',PID,1,'local-order','#LOCAL','local-line'))
        eligible,_=compile_catalogue(store.catalogue_rows(),{},{})
        assert eligible[0]['next_number']==2
    finally:
        db._ACTIVE_DATABASE_READ_CURSOR.reset(token)


def test_recovery_checkpoint_and_pagination_only_after_success(state):
    sql,p,history=state
    def api(query,variables=None,**kwargs):
        if query==onboarding.PRODUCT_PAGE:
            assert 'updated_at:>=' in variables['query']
            return {'products':{'nodes':[{'id':PID,'updatedAt':'2026-10-19T21:30:22Z'}],
                                'pageInfo':{'hasNextPage':False,'endCursor':None}}},'2026-04'
        return {'orders':{'nodes':[],'pageInfo':{'hasNextPage':False}}},'2026-04'
    history.side_effect=api
    onboarding.reconcile(db)
    assert not rows(sql,'edition_products')
    onboarding.drain(db)
    assert len(rows(sql,'edition_products'))==1
    checkpoint=db.get_app_setting(onboarding.CHECKPOINT,{},ensure_schema_first=False)
    assert checkpoint.get('checkpoint')
    history.side_effect=ConnectionError('page unavailable')
    with pytest.raises(ConnectionError):onboarding.reconcile(db)
    assert db.get_app_setting(onboarding.CHECKPOINT,{},ensure_schema_first=False)==checkpoint


def test_history_and_existing_manual_counters_never_reset(state):
    sql,p,history=state
    history.return_value=({'orders':{'nodes':[{'id':'prior','lineItems':{'nodes':[{'product':{'id':PID}}],'pageInfo':{'hasNextPage':False}}}],
                                     'pageInfo':{'hasNextPage':False}}},'2026-04')
    deliver()
    assert not rows(sql,'edition_products')
    assert rows(sql,'webhook_events')[0]['status']=='pending'
    history.return_value=({'orders':{'nodes':[],'pageInfo':{'hasNextPage':False}}},'2026-04')
    deliver('new-update')
    sql.execute("SELECT set_config('sports_cave.edition_version_action','activate',false)")
    sql.execute('UPDATE edition_products SET next_edition_number=53,sold_count=52,remaining_count=48,allow_counter_history_override=true')
    before=rows(sql,'edition_products')
    deliver('stale-event')
    after=rows(sql,'edition_products')
    for key in ('next_edition_number','sold_count','remaining_count','active_edition_run_id','allow_counter_history_override'):
        assert before[0][key]==after[0][key]

def test_signed_wrong_shop_and_failed_receipt_never_acknowledged(monkeypatch):
    import base64, hashlib, hmac
    from fastapi.testclient import TestClient
    import webhook_server
    monkeypatch.setenv('SHOPIFY_STORE_DOMAIN','fixture.myshopify.com')
    monkeypatch.setenv('SHOPIFY_WEBHOOK_SECRET','local-only-secret')
    monkeypatch.setattr(db,'is_configured',lambda:True)
    claim=Mock(side_effect=ConnectionError('disposable receipt database offline'))
    monkeypatch.setattr(db,'claim_product_create_webhook_receipt',claim)
    body=json.dumps({'id':15428753948979}).encode()
    sig=base64.b64encode(hmac.new(b'local-only-secret',body,hashlib.sha256).digest()).decode()
    client=TestClient(webhook_server.app)
    headers={'X-Shopify-Shop-Domain':'wrong.myshopify.com','X-Shopify-Hmac-Sha256':sig}
    assert client.post('/webhooks/shopify/products-create',content=body,headers=headers).status_code==401
    claim.assert_not_called()
    headers['X-Shopify-Shop-Domain']='fixture.myshopify.com'
    assert client.post('/webhooks/shopify/products-create',content=body+b' ',headers=headers).status_code==401
    claim.assert_not_called()
    assert client.post('/webhooks/shopify/products-create',content=body,headers=headers).status_code==500
    claim.assert_called_once()


def test_bounded_page_resume_and_overlap(state):
    sql,p,api=state
    calls=[]
    def page(query,variables=None,**kw):
        calls.append(variables)
        if variables['after'] is None:
            return {'products':{'nodes':[], 'pageInfo':{'hasNextPage':True,'endCursor':'second'}}},'2026-04'
        return {'products':{'nodes':[], 'pageInfo':{'hasNextPage':False}}},'2026-04'
    api.side_effect=page
    onboarding.reconcile(db,max_pages=1)
    continuation=db.get_app_setting(onboarding.CHECKPOINT,{},ensure_schema_first=False)
    assert continuation['after']=='second' and not continuation['checkpoint']
    onboarding.reconcile(db,max_pages=1)
    checkpoint=db.get_app_setting(onboarding.CHECKPOINT,{},ensure_schema_first=False)
    assert checkpoint=={'checkpoint':continuation['until']}
    assert calls[1]['query']==calls[0]['query'] and calls[1]['after']=='second'
    onboarding.reconcile(db,max_pages=1)
    assert calls[2]['after'] is None
    assert (datetime.fromisoformat(checkpoint['checkpoint'])-__import__('datetime').timedelta(minutes=10)).isoformat() in calls[2]['query']


def test_older_product_requires_complete_history_access(state):
    sql, product, api = state
    product['created_at'] = (onboarding.now()-timedelta(days=61)).isoformat()
    api.return_value = ({'currentAppInstallation': {'accessScopes': [{'handle': 'read_orders'}]}}, '2026-04')
    deliver()
    assert not rows(sql, 'edition_products')
    receipt, = rows(sql, 'webhook_events')
    assert receipt['status'] == 'pending' and 'complete order-history access' in receipt['error_message']


def test_unknown_or_expired_history_fails_closed(state):
    sql,p,api=state
    p['metafields']=[{'namespace':'sports_cave','key':'edition_status','value':'expired'}]
    deliver()
    assert not rows(sql,'edition_products')
    p['metafields']=[]
    api.return_value=({'orders':{'nodes':[{'id':'long-order','lineItems':{'nodes':[],'pageInfo':{'hasNextPage':True}}}], 'pageInfo':{'hasNextPage':False}}},'2026-04')
    deliver('uncertain-history')
    assert not rows(sql,'edition_products')
    assert all(r['status']=='pending' for r in rows(sql,'webhook_events'))


def test_durable_lease_excludes_other_consumers_and_recovers_after_expiry(state, monkeypatch):
    sql,p,history=state
    calls=[]
    def drain(*args, **kwargs):
        calls.append(1)
        kwargs['renew']()
        onboarding.tick(db=db)  # competing instance must not enter drain
    monkeypatch.setattr(onboarding,'drain',drain)
    onboarding.tick(db=db)
    assert calls == [1]
    onboarding.tick(db=db)
    assert calls == [1,1]  # normal release permits the next cycle
    db.set_app_setting(onboarding.LEASE, {'owner':'crashed','expires_at':'2000-01-01T00:00:00Z'}, ensure_schema_first=False)
    onboarding.tick(db=db)
    assert calls == [1,1,1]


def test_classification_review_is_pending_and_other_errors_remain_retryable(state, monkeypatch):
    sql,p,history=state
    db.claim_product_create_webhook_receipt({'id':PID.rsplit('/',1)[-1]},'review','products/update')
    result={'errors':['Sport classification review required: missing sport']}
    monkeypatch.setattr(db,'process_product_create_webhook',lambda *a,**k:result)
    row={'payload':{'id':PID},'webhook_id':'review','topic':'products/update'}
    assert onboarding.process_receipt(row,db)['status']=='pending'
    result['errors']=['database mirror unavailable']
    with pytest.raises(RuntimeError):onboarding.process_receipt(row,db)
    assert rows(sql,'webhook_events')[0]['status']=='failed'


def test_reused_catalog_handle_is_pending_without_overwriting_previous_identity(state):
    sql,p,history=state
    sql.execute("INSERT INTO shopify_products(shopify_product_id,handle) VALUES(%s,%s)",('gid://shopify/Product/15428059398451',p['handle']))
    deliver('reused-handle')
    assert rows(sql,'webhook_events')[0]['status']=='pending'
    assert 'identity/access could not be verified' in rows(sql,'webhook_events')[0]['error_message']
    assert not rows(sql,'edition_products') and not rows(sql,'edition_runs')
    assert rows(sql,'shopify_products')[0]['shopify_product_id']=='gid://shopify/Product/15428059398451'


@pytest.mark.parametrize('proof',['deleted','exists','failure','wrong-shop','no-scope','wrong-current','unknown'])
def test_cache_alias_reconciliation_requires_authoritative_deletion(state,proof):
    import shopify_cache_identity as identity
    sql,p,api=state
    old='gid://shopify/Product/15428059398451'
    sql.execute('INSERT INTO shopify_products(shopify_product_id,handle,raw) VALUES(%s,%s,%s::jsonb)',(old,p['handle'],json.dumps({'historic':'unchanged'})))
    original=rows(sql,'shopify_products')[0]
    result={'shop':{'myshopifyDomain':'fixture.myshopify.com'},'currentAppInstallation':{'accessScopes':[{'handle':'read_products'}]},
            'previous':None,'current':{'id':PID,'handle':p['handle']}}
    if proof=='exists':result['previous']={'id':old}
    if proof=='wrong-shop':result['shop']['myshopifyDomain']='other.myshopify.com'
    if proof=='no-scope':result['currentAppInstallation']['accessScopes']=[]
    if proof=='wrong-current':result['current']['id']=old
    if proof=='unknown':del result['previous']
    api.return_value=(result,'2026-04')
    if proof=='failure':api.side_effect=ConnectionError('API unavailable')
    if proof!='deleted':
        with pytest.raises((ValueError,ConnectionError)):identity.reconcile(db.connect,p)
        assert rows(sql,'shopify_products')==[original]
        assert not rows(sql,'app_settings')
    else:
        assert identity.reconcile(db.connect,p)
        retained=rows(sql,'shopify_products')[0]
        assert retained==dict(original,handle=None)
        archive=rows(sql,'app_settings')[0]['value']
        assert archive['product_id']==old and archive['released_handle']==p['handle']
        assert not identity.reconcile(db.connect,p)


def test_brock_deleted_cache_owner_imports_exact_new_identity_without_history_mutation(state):
    import shopify_cache_identity as identity
    sql,p,api=state
    old='gid://shopify/Product/15428059398451'
    sql.execute('INSERT INTO shopify_products(shopify_product_id,handle) VALUES(%s,%s)',(old,p['handle']))
    def query(q,**kw):
        if q==identity.QUERY:
            return {'shop':{'myshopifyDomain':'fixture.myshopify.com'},'currentAppInstallation':{'accessScopes':[{'handle':'read_products'}]},
                    'previous':None,'current':{'id':PID,'handle':p['handle']}},'2026-04'
        return {'orders':{'nodes':[],'pageInfo':{'hasNextPage':False}}},'2026-04'
    api.side_effect=query
    event=onboarding.enqueue(db.connect,'fixture.myshopify.com',PID)
    assert onboarding.enqueue(db.connect,'fixture.myshopify.com',PID)==event
    onboarding.drain(db)
    assert rows(sql,'webhook_events')[0]['status']=='processed'
    product=rows(sql,'edition_products')[0]
    assert (product['shopify_product_gid'],product['next_edition_number'],product['sold_count'],product['remaining_count'])==(PID,1,0,100)
    assert len(rows(sql,'edition_runs'))==1
    assert not rows(sql,'edition_orders') and not rows(sql,'certificates')
    deliver('older-duplicate')
    assert len(rows(sql,'edition_runs'))==1 and rows(sql,'edition_products')[0]['next_edition_number']==1
    assert {r['shopify_product_id']:r['handle'] for r in rows(sql,'shopify_products')}=={old:None,PID:p['handle']}


def test_native_queue_reuses_receipts_and_rejects_wrong_shop(state):
    sql,p,api=state
    db.claim_product_create_webhook_receipt({'id':PID.rsplit('/',1)[-1]},'real-delivery','products/update',shop_domain='fixture.myshopify.com')
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert set(pool.map(lambda _:onboarding.enqueue(db.connect,'fixture.myshopify.com',PID),range(3)))=={'real-delivery'}
    assert len(rows(sql,'webhook_events'))==1
    with pytest.raises(ValueError,match='shop'):onboarding.ensure(db.connect,'different.myshopify.com',PID)
    onboarding.drain(db)
    api.reset_mock()
    assert onboarding.ensure(db.connect,'fixture.myshopify.com',PID)['run_id']
    api.assert_not_called()


def test_cache_repair_preserves_predecessor_allocations_certificates_and_mapping(state):
    import shopify_cache_identity as identity
    sql,p,api=state
    deliver()
    # Simulated historical predecessor with an allocated first order.
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT allocate_edition_line_units_atomic(%s,%s,%s,%s,%s,%s,%s,%s)',
            ('shopify','historic-local','historic-line',PID,1,'historic-local','#LOCAL','historic-line'))
    sql.execute('CREATE TABLE product_psd_mappings(product_gid text,file_id text,revision text)')
    sql.execute("INSERT INTO product_psd_mappings VALUES(%s,'id:historic','r1')",(PID,))
    sql.execute("INSERT INTO certificates(edition_order_id,certificate_file_url) VALUES('1','fixture://historic-certificate')")
    tables=['edition_products','edition_runs','edition_orders','certificates','edition_allocation_tombstones','product_psd_mappings']
    before={t:rows(sql,t) for t in tables}
    new=dict(p,shopify_product_id='gid://shopify/Product/15429999999999',legacy_resource_id='15429999999999')
    api.return_value=({'shop':{'myshopifyDomain':'fixture.myshopify.com'},'currentAppInstallation':{'accessScopes':[{'handle':'read_products'}]},
                      'previous':None,'current':{'id':new['shopify_product_id'],'handle':new['handle']}},'2026-04')
    assert identity.reconcile(db.connect,new)
    assert {t:rows(sql,t) for t in tables}==before
    # Existing handle-keyed edition history requires review, never rekey or merge.
    plan=db._plan_edition_product_incremental_sync([dict(new,_onboarding_verified=True)],before['edition_products'])
    assert plan[0]['action']=='error'


def test_upload_without_psd_or_mapping_or_limit_imports_with_default(state):
    sql,p,history=state
    p['tags']=p['tags'][:1]
    # A legacy hold exists but must never be consulted for product registration.
    sql.execute('CREATE TABLE product_upload_mapping_holds(product_gid text,file_id text)')
    sql.execute('INSERT INTO product_upload_mapping_holds VALUES(%s,%s)',(PID,'held-psd'))
    assert not deliver()['duplicate']
    before=rows(sql,'edition_products')
    assert len(before)==1 and before[0]['edition_total']==100
    assert deliver()['duplicate']
    deliver('repeat-current-state')
    after=rows(sql,'edition_products')
    assert len(after)==1 and len(rows(sql,'edition_runs'))==1
    for key in ('id','edition_total','next_edition_number','sold_count','active_edition_run_id'):
        assert after[0][key]==before[0][key]


@pytest.mark.parametrize('tags', [['sc-edition-limit-invalid'], ['sc-edition-limit-100','sc-edition-limit-50']])
def test_invalid_or_conflicting_explicit_limit_never_falls_back(state,tags):
    sql,p,history=state
    p['tags']=tags
    deliver()
    assert not rows(sql,'edition_products')
    assert rows(sql,'webhook_events')[0]['status']=='pending'


def test_scan_persists_all_receipts_without_processing_poison_product(state,monkeypatch):
    sql,p,api=state
    api.return_value=({'products':{'nodes':[{'id':PID,'updatedAt':'2026-11-11T00:00:00Z'},
        {'id':'gid://shopify/Product/999','updatedAt':'2026-11-11T00:00:01Z'}],
        'pageInfo':{'hasNextPage':False}}},'2026-04')
    process=Mock(side_effect=RuntimeError('Throttled'))
    monkeypatch.setattr(onboarding,'process_receipt',process)
    onboarding.reconcile(db)
    process.assert_not_called()
    assert len(rows(sql,'webhook_events'))==2
    assert db.get_app_setting(onboarding.CHECKPOINT,{},ensure_schema_first=False)['checkpoint']
    onboarding.drain(db)
    assert process.call_count==2
    assert all(r['status']=='failed' for r in rows(sql,'webhook_events'))


def test_new_delivery_priority_with_reserved_retry_capacity(state,monkeypatch):
    sql,p,api=state
    for i in range(12):
        sql.execute("INSERT INTO webhook_events(webhook_id,topic,status,payload,received_at) VALUES(%s,'products/update','received','{}',now())",('fresh-'+str(i),))
    sql.execute("INSERT INTO webhook_events(webhook_id,topic,status,payload,received_at) VALUES('old-retry','products/update','pending','{}',now()-interval '1 day')")
    processed=[]
    monkeypatch.setattr(onboarding,'process_receipt',lambda row,*a:processed.append(row['webhook_id']))
    onboarding.drain(db,limit=5)
    assert all(e.startswith('fresh-') for e in processed[:4])
    assert processed[4]=='old-retry'


def test_throttle_retry_respects_backoff_and_progresses_alongside_new_and_old_work(state, monkeypatch):
    sql, _, _ = state
    sql.execute("""INSERT INTO webhook_events(webhook_id,topic,status,payload,received_at)
        SELECT 'review-'||i,'products/update','pending','{}',now()-interval '1 day'
        FROM generate_series(1,800) AS i""")
    for i in range(8):
        sql.execute("""INSERT INTO webhook_events(webhook_id,topic,status,payload,received_at)
            VALUES(%s,'products/create','received','{}',now())""", ('fresh-'+str(i),))
    throttled = "Shopify GraphQL sync failed. Errors: [{'extensions': {'code': 'THROTTLED'}}]"
    for key, attempts, age, error in [
            ('not-due', 1, 15, throttled), ('repeated', 4, 700, throttled),
            ('edition-recovery-scan', 1, 600, throttled), ('unrelated', 1, 500, 'Network error'),
            ('create', 1, 120, throttled), ('update', 1, 80, 'Shopify GraphQL sync failed. Status: 429. Response: ')]:
        sql.execute("""INSERT INTO webhook_events(webhook_id,topic,status,payload,received_at,processed_at,error_message)
            VALUES(%s,%s,'failed',%s::jsonb,now()-interval '1 hour',now()-%s*interval '1 second',%s)""",
            (key, 'products/create' if key=='create' else 'products/update',
             json.dumps({'_onboarding_attempts': attempts}), age, error))
    seen = []
    def process(row, database, config):
        seen.append(row['webhook_id'])
        database._update_webhook_event_status(row['webhook_id'], 'processed')
    monkeypatch.setattr(onboarding, 'process_receipt', process)
    for expected in ('create', 'update'):
        seen.clear()
        assert onboarding.drain(db, limit=5) == 5
        assert all(key.startswith('fresh-') for key in seen[:3])
        assert seen[3] == expected and seen[4].startswith('review-')
    seen.clear()
    onboarding.drain(db, limit=5)
    assert all(key.startswith(('fresh-', 'review-')) for key in seen)


def test_scan_receipt_failure_retains_checkpoint_and_replay_is_idempotent(state,monkeypatch):
    sql,p,api=state
    api.return_value=({'products':{'nodes':[{'id':PID,'updatedAt':'2026-11-11T00:00:00Z'},
        {'id':'gid://shopify/Product/999','updatedAt':'2026-11-11T00:00:01Z'}],
        'pageInfo':{'hasNextPage':False}}},'2026-04')
    claim=db.claim_product_create_webhook_receipt
    def interrupted(payload,*args,**kwargs):
        if payload['id']=='999':raise ConnectionError('receipt storage unavailable')
        return claim(payload,*args,**kwargs)
    monkeypatch.setattr(db,'claim_product_create_webhook_receipt',interrupted)
    with pytest.raises(ConnectionError):onboarding.reconcile(db)
    assert len(rows(sql,'webhook_events'))==1
    assert not db.get_app_setting(onboarding.CHECKPOINT,{},ensure_schema_first=False)
    monkeypatch.setattr(db,'claim_product_create_webhook_receipt',claim)
    onboarding.reconcile(db)
    assert len(rows(sql,'webhook_events'))==2
    assert db.get_app_setting(onboarding.CHECKPOINT,{},ensure_schema_first=False)['checkpoint']
