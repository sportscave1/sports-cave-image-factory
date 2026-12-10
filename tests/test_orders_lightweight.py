"""Phase 2 contracts on disposable PostgreSQL, never on customer data."""
import json
import time
import pytest
import orders_feed as feed
import orders_listing as listing
import orders_display_reads as display_reads
from tests.test_orders_database_pagination import database,sql,seed,install_hydration_schema


@pytest.fixture
def light(sql,database,monkeypatch):
    import prodigi_preparation as queue,inbox_companion,auto_editions_runtime,requests
    cur,calls=sql;jobs,_=database;seed(cur,120)
    # Concurrent review jobs get independent production leases. This transport
    # fixture has one synthetic cursor, so serialize complete read callbacks.
    import threading,supabase_backend as db
    read=db._run_read_operation
    guard=threading.RLock()
    def locked_read(*args,**kwargs):
        with guard:return read(*args,**kwargs)
    monkeypatch.setattr(db,'_run_read_operation',locked_read)
    install_hydration_schema(cur,jobs,monkeypatch)
    cur.execute("""
      ALTER TABLE auto_edition_onboarding ADD COLUMN reason text,ADD COLUMN updated_at timestamptz,
        ADD COLUMN preparation_hash text;
      CREATE TABLE auto_edition_technical_checks(product_gid text,preparation_hash text,checkpoint_at timestamptz,reason text);
      CREATE TABLE product_psd_mappings(shopify_product_gid text PRIMARY KEY,dropbox_file_id text,file_path text);
      INSERT INTO product_psd_mappings VALUES('gid://shopify/Product/100','id:synthetic-original','/synthetic.psd');
    """)
    # Native psycopg cursors already expose their read-only connection property;
    # the PGlite transport needs the same connection supplied explicitly.
    if not hasattr(cur,'connection'):
        cur.connection=jobs.connect()
    monkeypatch.setattr(queue,'connect',lambda:pytest.fail('Listing must use its bounded read lease'))
    monkeypatch.setattr(inbox_companion,'available',lambda:False)
    monkeypatch.setattr(auto_editions_runtime,'enabled',lambda:False)
    monkeypatch.setattr(requests.sessions.Session,'request',lambda *a,**kw:pytest.fail('No external provider I/O in listing tests'))
    feed._windows.clear()
    return cur,calls,jobs


def test_initial_and_next_never_read_file_or_full_qa_records(light,monkeypatch):
    cur,calls,_=light;actor={'id':'synthetic','admin':True}
    sentinel='private-history-'+'x'*100000
    saved=dict(status='Needs review',message='Review this unit',snapshot={'identity':{'order_id':'120'},
        'history':sentinel,'output':{'sha256':'a'*64}},history=sentinel,
        dashboard_qa={'evidence':sentinel},browser_history=sentinel,checks={'final_check':False})
    cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare:120',json.dumps(saved)))
    monkeypatch.setattr(display_reads,'resources',lambda *_:pytest.fail('Page cannot wait for files'))
    first=feed.page_window(actor,'')
    second=feed.page_window(actor,'',page=1,cursor=first['page_info']['next_cursor'],purpose='next')
    assert len(first['rows'])==len(second['rows'])==50
    assert all(r['details_loaded'] is False and 'items' not in r['review'] for r in first['rows'])
    assert first['rows'][0]['review']['status']=='Needs review'
    assert sentinel not in json.dumps(first)
    assert len(json.dumps(first))<90000
    assert not any(op in ('orders.page.files','orders.page.review','orders.page.frames') for op,_ in calls)
    assert len(feed.recalled(actor,'',first['version'])['raw'])==50


def test_numeric_gid_mirror_aliases_assemble_distinct_full_pages(light):
    cur,_,_=light;actor={'id':'synthetic','admin':True}
    cur.execute("""UPDATE shopify_orders SET created_at=created_at+order_number::integer*interval '1 second';
      INSERT INTO shopify_orders(shopify_order_id,order_name,order_number,customer_name,customer_email,
        created_at,source_name,fulfillment_status,raw_json)
      SELECT regexp_replace(shopify_order_id,'^.*/',''),order_name,order_number,customer_name,customer_email,
        created_at,source_name,fulfillment_status,raw_json FROM shopify_orders;
      INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,shopify_product_id,quantity,
        product_title,variant_title,sku,shopify_handle)
      SELECT regexp_replace(shopify_order_id,'^.*/',''),regexp_replace(shopify_line_item_id,'^.*/',''),
        shopify_product_id,quantity,product_title,variant_title,sku,shopify_handle FROM shopify_order_lines;
    """)
    first=feed.page_window(actor,'')
    second=feed.page_window(actor,'',page=1,cursor=first['page_info']['next_cursor'],purpose='next')
    assert len(first['rows'])==len(second['rows'])==50
    assert len(set(first['order']+second['order']))==100
    assert len(feed.recalled(actor,'',first['version'])['raw'])==50
    previous=feed.page_window(actor,'',page=0,cursor=second['page_info']['previous_cursor'],purpose='previous')
    assert previous['order']==first['order']
    assert listing.counts(actor)['counts']['all']==120


def test_only_the_open_drawer_loads_files_and_full_qa(light,monkeypatch):
    from prodigi_dashboard_qa import CHECKS
    cur,calls,_=light;actor={'id':'synthetic','admin':True}
    saved=dict(status='Ready for manual payment',updated_at='2026-01-01T00:00:00Z',
        order_id='synthetic-supplier',checks={k:True for k in CHECKS},
        snapshot={'identity':{'order_id':'120'},'job_id':'a'*64,'output':{'sha256':'b'*64}},
        qa={'inserts':{'names':['Synthetic label']}})
    cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare:120',json.dumps(saved)))
    first=feed.page_window(actor,'')
    observed=[];original=display_reads.resources
    def resources(rows):
        observed.append([str(r['edition_order_id']) for r in rows])
        return original(rows)
    monkeypatch.setattr(display_reads,'resources',resources)
    detail=feed.page_window(actor,'',opened='allocation:120',cursor=first['page_info']['cursor'])
    opened=next(r for r in detail['rows'] if r['id']=='allocation:120')
    assert observed==[['120']]
    assert opened['details_loaded'] is True
    assert len(opened['review']['items'])==len(CHECKS)
    assert opened['review']['insert_names']==['Synthetic label']
    assert '/api/files-psd-open?' in opened['psd']
    assert opened['review']['proof_url']
    assert all(r['details_loaded'] is False for r in detail['rows'] if r['id']!='allocation:120')
    assert [op for op,_ in calls].count('orders.page.review')==1


def test_file_failure_keeps_table_and_blocks_unloaded_drawer_actions(light,monkeypatch):
    actor={'id':'synthetic','admin':True}
    first=feed.page_window(actor,'')
    def unavailable(_):raise RuntimeError('synthetic file lookup interruption')
    monkeypatch.setattr(display_reads,'resources',unavailable)
    result=feed.page_window(actor,'',opened=first['order'][0],cursor=first['page_info']['cursor'])
    assert result['order']==first['order']
    opened=result['rows'][0]
    assert opened['details_loaded'] is False and opened['details_error']
    assert 'items' not in opened['review']


def test_selected_units_avoid_large_order_json_and_unrelated_lines(light,monkeypatch):
    import order_allocator,supabase_backend as db
    cur,_,_=light;oid='gid://shopify/Order/000001'
    cur.execute('DELETE FROM shopify_order_lines; DELETE FROM edition_orders')
    cur.execute("""INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,shopify_product_id,
      quantity,product_title,variant_title,raw_json)
      SELECT %s,'gid://shopify/LineItem/'||i,'100',1,'Synthetic print','Black','{}'
      FROM generate_series(1,150) i""",(oid,))
    raw=dict(created_at='2026-01-01',shipping_lines=[{'title':'Express'}],shipping_address={'name':'Synthetic'},
        customer={'id':101},notes='private-order-blob-'+'z'*200000,
        _orders_refund={'status':'Refund Pending','blocked':True,'line_current_quantities':{str(i):1 for i in range(1,151)}},
        line_items=[dict(id=i,quantity=1,product_id='100',description='x'*1000) for i in range(1,151)])
    cur.execute('UPDATE shopify_orders SET raw_json=%s::jsonb WHERE shopify_order_id=%s',(json.dumps(raw),oid))
    keys=[dict(order_id=oid,line_id='gid://shopify/LineItem/'+str(i),unit_index=1,aid='') for i in range(1,6)]
    base_reads=[];last={}
    execute,fetchall=cur.execute,cur.fetchall
    def observe_execute(sql,args=()):
        last.update(sql=sql,args=args)
        return execute(sql,args)
    def observe_fetchall():
        records=fetchall()
        if last.get('sql','').lstrip().startswith('WITH') and 'FROM selected_orders o' in last['sql']:
            base_reads.append(dict(sql=last['sql'],args=last['args'],rows=len(records),
                bytes=len(json.dumps(records,default=str))))
        return records
    monkeypatch.setattr(cur,'execute',observe_execute);monkeypatch.setattr(cur,'fetchall',observe_fetchall)
    start=time.perf_counter()
    full=db.list_hybrid_order_rows(order_ids=[oid],limit=1)
    before_ms=round((time.perf_counter()-start)*1000,2)
    start=time.perf_counter()
    lean=db.list_hybrid_order_rows(order_ids=[oid],limit=1,unit_keys=keys)
    after_ms=round((time.perf_counter()-start)*1000,2)
    before_bytes=len(json.dumps(full,default=str));after_bytes=len(json.dumps(lean,default=str))
    assert len(full)==150 and len(lean)==5
    assert after_bytes<before_bytes/50
    assert base_reads[1]['bytes']<base_reads[0]['bytes']/20
    assert set(lean[0]['order_raw_json']['_orders_refund']['line_current_quantities'])=={'1','2','3','4','5'}
    snapshot=order_allocator.load_hybrid_orders_snapshot(order_ids=[oid],limit=1,unit_keys=keys)
    assert len(snapshot['rows'])==5
    assert all(r['_orders_refund']['blocked'] for r in snapshot['rows'])
    assert all(r['shipping_method']=='Express' for r in snapshot['rows'])
    from pathlib import Path
    out=Path('.local/phase2-evidence');out.mkdir(parents=True,exist_ok=True)
    execute('EXPLAIN (FORMAT JSON) '+base_reads[1]['sql'],base_reads[1]['args'])
    (out/'selected-lines-plan.json').write_text(json.dumps(fetchall(),default=str,indent=2),encoding='utf-8')
    print('QA_BENCH '+json.dumps(dict(case='large_order_projection',before_lines=150,after_lines=5,
        before_bytes=before_bytes,after_bytes=after_bytes,
        before_base_transfer_bytes=base_reads[0]['bytes'],after_base_transfer_bytes=base_reads[1]['bytes'],
        before_local_ms=before_ms,after_local_ms=after_ms)))


def test_quantity_expansion_is_bounded_to_selected_ordinals(light):
    import order_allocator
    cur,_,_=light;oid='gid://shopify/Order/000001';line='gid://shopify/LineItem/1'
    cur.execute('DELETE FROM edition_orders')
    cur.execute('UPDATE shopify_order_lines SET quantity=10000 WHERE shopify_line_item_id=%s',(line,))
    keys=[dict(order_id=oid,line_id=line,unit_index=i,aid='') for i in range(9996,10001)]
    snapshot=order_allocator.load_hybrid_orders_snapshot(order_ids=[oid],limit=1,unit_keys=keys)
    assert len(snapshot['rows'])==5
    assert {r['allocation_index'] for r in snapshot['rows']}==set(range(9996,10001))


def test_missing_allocation_index_uses_selected_canonical_ordinal(light):
    import order_allocator
    cur,_,_=light;oid='gid://shopify/Order/000001';line='gid://shopify/LineItem/1'
    cur.execute('UPDATE edition_orders SET allocation_index=NULL WHERE id=1')
    cur.execute("""INSERT INTO edition_orders(id,shopify_order_id,shopify_line_item_id,edition_number,
      edition_total,allocation_index,status,allocation_valid,identity_enforced)
      VALUES(999,%s,%s,2,100,NULL,'assigned',true,true)""",(oid,line))
    keys=[dict(order_id=oid,line_id=line,unit_index=2,aid='999')]
    snapshot=order_allocator.load_hybrid_orders_snapshot(order_ids=[oid],limit=1,unit_keys=keys)
    assert len(snapshot['rows'])==1
    assert snapshot['rows'][0]['allocation_index']==2
    assert snapshot['rows'][0]['edition_order_id']=='999'


def test_summary_status_matches_full_labels_without_qa_payload(light):
    import orders_prodigi_grid as grid
    from prodigi_dashboard_qa import CHECKS
    from prodigi_upload_recovery import LEGACY_READBACK_MESSAGE
    cur,_,_=light
    cases=[
        {'status':'Submitted','submission':{'supplier_status':'on_hold','large':'x'*100000}},
        {'status':'Complete','certificate_url':'https://fixture.invalid/cert'},
        {'status':'Needs review','checks':{k:True for k in CHECKS},'last_failure':{'message':'x'*100000}},
        {'status':'Needs review','upload_retry_pending':True,'browser':{'started':False,'last_stage':'readback','readback_changed_fields':[]},
         'last_failure':{'stage':'artwork.readback','error_type':'ValueError','message':LEGACY_READBACK_MESSAGE}},
    ]
    for value in cases:
        value.update(snapshot={'identity':{'order_id':'120'},'job_id':'a'*64,
            'output':{'sha256':'b'*64,'large':'x'*100000},'large':'x'*100000},history=['x'*100000])
        cur.execute("""INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:120',%s::jsonb)
          ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value""",(json.dumps(value),))
        full=grid.batch_status(['120'],read_connection=lambda:cur.connection)
        small=grid.batch_status(['120'],summary=True,read_connection=lambda:cur.connection)
        row=dict(edition_order_id=120,prodigi='Needs certificate')
        expected=grid.payload_rows([row],[row],full,allowed=True)[0]
        actual=grid.payload_rows([row],[row],small,allowed=True,summary=True)[0]
        assert feed.category(actual)==feed.category(expected)
        assert actual['review']['status']==expected['review']['status']
        assert 'large' not in small['120']['snapshot'] and 'history' not in small['120']
        assert small['120']['snapshot']['output']=={'sha256':'b'*64}
        assert actual['review']['preview']==expected['review']['preview']
        assert 'preview=1' in actual['review']['preview']
        assert len(json.dumps(small))<10000


def test_unused_certificate_diagnostics_stay_out_of_page_reads(light):
    import supabase_backend as db,order_allocator
    cur,_,_=light
    cur.execute("""INSERT INTO certificates(id,edition_order_id,certificate_id,certificate_file_url,asset_sync_error)
      VALUES(500,'120','synthetic-cert','https://fixture.invalid/certificate',%s)""",('diagnostic-'+'x'*200000,))
    oid='gid://shopify/Order/000120'
    keys=[dict(order_id=oid,line_id='gid://shopify/LineItem/120',unit_index=1,aid='120')]
    full=db.list_hybrid_order_rows(order_ids=[oid],limit=1)
    small=db.list_hybrid_order_rows(order_ids=[oid],limit=1,unit_keys=keys)
    assert full[0]['assignments'][0]['asset_sync_error'].startswith('diagnostic-')
    assert not small[0]['assignments'][0]['asset_sync_error']
    assert len(json.dumps(small,default=str))<len(json.dumps(full,default=str))/20
    before=order_allocator._snapshot_rows_from_supabase_order_rows(full)[0]
    after=order_allocator._snapshot_rows_from_supabase_order_rows(small,unit_keys=keys)[0]
    assert before['edition_number']==after['edition_number']==1
    assert before['certificate_pdf_url']==after['certificate_pdf_url']=='https://fixture.invalid/certificate'


def test_scoped_file_reads_keep_mapping_holds_and_exclude_other_products(light):
    from psd_mapping_store import PostgresMappings
    cur,_,jobs=light
    cur.execute("""
      CREATE TABLE product_upload_mapping_holds(operation_id uuid,product_gid text,file_id text);
      CREATE FUNCTION public.product_upload_mapping_complete(uuid,text,text) RETURNS boolean
        LANGUAGE SQL AS 'SELECT false';
      INSERT INTO product_psd_mappings VALUES('gid://shopify/Product/999','id:other','/other.psd');
      INSERT INTO product_upload_mapping_holds VALUES
        ('00000000-0000-4000-8000-000000000001','gid://shopify/Product/100','id:synthetic-original'),
        ('00000000-0000-4000-8000-000000000002','gid://shopify/Product/999','id:other');
    """)
    full=PostgresMappings._all(cur)
    selected=PostgresMappings(jobs.connect).read_products(['gid://shopify/Product/100'])
    assert set(selected)=={'gid://shopify/Product/100'}
    assert selected['gid://shopify/Product/100']==full['gid://shopify/Product/100']
    assert selected['gid://shopify/Product/100']['verified'] is False
    assert selected['gid://shopify/Product/100']['state']=='Mapping pending'
    assert PostgresMappings(jobs.connect).read_products([])=={}


@pytest.mark.parametrize('qa_passed',[True,False])
def test_compact_customer_hold_preserves_attention_filter_and_qa_hold_label(light,monkeypatch,qa_passed):
    import inbox_companion
    from prodigi_dashboard_qa import CHECKS
    cur,_,_=light
    monkeypatch.setattr(inbox_companion,'available',lambda:True)
    value=dict(status='Needs QA' if qa_passed else 'Queued',checks={k:qa_passed for k in CHECKS},
        snapshot={'identity':{'order_id':'000120'}})
    cur.execute("INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:120',%s::jsonb)",(json.dumps(value),))
    cur.execute("""INSERT INTO app_settings(key,value)
      VALUES('inbox_companion_order:000120','{"blocking":true,"kind":"address","label":"Customer address request"}')""")
    result=feed.page_window({'id':'synthetic','admin':True},'',filter='attention')
    assert result['order']==['allocation:120']
    assert result['rows'][0]['review']['status']==('Customer hold' if qa_passed else 'Queued')
    assert result['rows'][0]['review']['customer_hold'] is True
    assert result['rows'][0]['review']['can_restart'] is False
    assert 'None' not in result['rows'][0]['review']['message']


def test_review_click_reuses_listing_and_hydrates_only_current_group(light, monkeypatch):
    import order_allocator
    actor = {'id': 'synthetic', 'admin': True}
    first = feed.page_window(actor, '')
    known = {r['id']: r['revision'] for r in first['rows']}
    original = order_allocator.load_hybrid_orders_snapshot
    observed = []
    def source(**kwargs):
        observed.append(kwargs)
        return original(**kwargs)
    monkeypatch.setattr(order_allocator, 'load_hybrid_orders_snapshot', source)
    monkeypatch.setattr(listing, 'select_page', lambda *a: pytest.fail('Review must not rebuild the page'))
    detail = feed.page_window(actor, '', opened='allocation:120', known=known,
        cursor=first['page_info']['cursor'], purpose='review')
    assert detail['order'] == first['order']
    assert [r['id'] for r in detail['rows']] == ['allocation:120']
    assert detail['rows'][0]['details_loaded'] is True
    assert len(observed) == 1 and len(observed[0]['order_ids']) == 1
    assert len(observed[0]['unit_keys']) == 1
    # The next click rereads source truth even for the same unchanged status.
    detail = feed.page_window(actor, '', opened='allocation:120',
        cursor=first['page_info']['cursor'], purpose='review')
    assert len(observed) == 2
    assert all(r['revision'] == known[r['id']] for r in detail['rows'] if r['id'] != 'allocation:120')


def test_review_listing_cache_cannot_cross_actor_query_role_or_cursor(light):
    actor = {'id': 'synthetic', 'admin': True}
    first = feed.page_window(actor, '')
    cursor = first['page_info']['cursor']
    assert feed._review_base(actor, '', 0, 'all', cursor, 'allocation:120')
    for other in ({'id': 'other', 'admin': True}, {'id': 'synthetic', 'admin': False}):
        with pytest.raises(listing.CursorExpired):
            feed._review_base(other, '', 0, 'all', cursor, 'allocation:120')
    with pytest.raises(listing.CursorExpired):
        feed._review_base(actor, 'another search', 0, 'all', cursor, 'allocation:120')
    assert feed._review_base(actor, '', 0, 'all', cursor, 'allocation:1') is None
    feed._windows.clear()
    assert feed._review_base(actor, '', 0, 'all', cursor, 'allocation:120') is None


def test_review_click_reads_new_hold_and_keeps_unloaded_actions_blocked_on_failure(light, monkeypatch):
    import inbox_companion
    cur, _, _ = light
    actor = {'id': 'synthetic', 'admin': True}
    first = feed.page_window(actor, '')
    monkeypatch.setattr(inbox_companion, 'available', lambda: True)
    cur.execute("INSERT INTO app_settings(key,value) VALUES('inbox_companion_order:000120', %s::jsonb)",
        (json.dumps({'blocking': True, 'kind': 'address', 'label': 'Customer address request'}),))
    def failed(*args, **kwargs): raise RuntimeError('Synthetic file lookup interruption')
    monkeypatch.setattr(display_reads, 'resources', failed)
    detail = feed.page_window(actor, '', opened='allocation:120',
        cursor=first['page_info']['cursor'], purpose='review')
    row = next(r for r in detail['rows'] if r['id'] == 'allocation:120')
    assert row['review']['customer_hold'] is True
    assert row['details_loaded'] is False and row['details_error']
    assert row['review']['can_restart'] is False
    assert detail['order'] == first['order']


def test_review_click_includes_supplier_siblings_outside_visible_page(light):
    cur, _, _ = light
    actor = {'id': 'synthetic', 'admin': True}
    for allocation in (1, 120):
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            ('prodigi_prepare:' + str(allocation), json.dumps({'status': 'Submitted', 'order_id': 'synthetic-group'})))
    first = feed.page_window(actor, '')
    detail = feed.page_window(actor, '', opened='allocation:120', cursor=first['page_info']['cursor'], purpose='review')
    assert detail['order'][:50] == first['order']
    sibling = next(r for r in detail['rows'] if r['id'] == 'allocation:1')
    assert sibling['pinned'] is True and sibling['details_loaded'] is False
    assert next(r for r in detail['rows'] if r['id'] == 'allocation:120')['details_loaded'] is True

    next_detail = feed.page_window(actor, '', opened='allocation:119', cursor=first['page_info']['cursor'], purpose='review')
    assert 'allocation:1' not in next_detail['order']
    assert len(next_detail['order']) == 50


def test_review_scope_matches_history_without_expanding_unrelated_orders(light, monkeypatch):
    cur, _, _ = light
    actor = {'id': 'synthetic', 'admin': True}
    for aid in (1, 120):
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            ('prodigi_prepare:'+str(aid), json.dumps({'status':'Submitted','order_id':'synthetic-group'})))
    queries=[]
    original=cur.execute
    def execute(sql,args=()):
        if sql.startswith('\nWITH review_order_ids') or 'WITH review_order_ids AS' in sql:
            queries.append((sql,args))
        return original(sql,args)
    monkeypatch.setattr(cur,'execute',execute)
    selected=listing.review_keys(actor,'','120')
    assert {r['aid'] for r in selected}=={'1','120'}
    statement,params=queries[-1]
    original('EXPLAIN (ANALYZE, FORMAT JSON) '+statement,params)
    plan=cur.fetchall()
    def nodes(value):
        if isinstance(value,dict):
            yield value
            for child in value.values():yield from nodes(child)
        elif isinstance(value,list):
            for child in value:yield from nodes(child)
    orders=[n for n in nodes(plan) if n.get('Subplan Name')=='CTE orders']
    assert orders and orders[0]['Actual Rows']==2
    # Search and permission checks still apply after narrowing the source.
    assert {r['aid'] for r in listing.review_keys(actor,'#SYN120','120')}=={'120'}
    assert {r['aid'] for r in listing.review_keys({'id':'synthetic','admin':False},'','120')}=={'120'}


def test_parallel_full_review_reads_qa_only_for_the_open_unit(light, monkeypatch):
    import orders_prodigi_grid as grid
    cur, _, _ = light
    actor={'id':'synthetic','admin':True}
    for aid in (1,120):
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            ('prodigi_prepare:'+str(aid),json.dumps({'status':'Submitted','order_id':'synthetic-group'})))
    first=feed.page_window(actor,'')
    observed=[]
    original=grid.batch_status
    def status(ids,**kwargs):
        observed.append((list(map(str,ids)),kwargs.get('summary',False)))
        return original(ids,**kwargs)
    monkeypatch.setattr(grid,'batch_status',status)
    result=feed.page_window(actor,'',opened='allocation:120',cursor=first['page_info']['cursor'],purpose='review')
    assert sorted(observed)==[(['1'],True),(['120'],False)]
    assert next(r for r in result['rows'] if r['id']=='allocation:120')['details_loaded'] is True
    assert all(r['details_loaded'] is False for r in result['rows'] if r['id']!='allocation:120')


def test_manual_review_uses_bound_order_scope_and_keeps_canonical_fences(light):
    cur, _, _ = light
    actor={'id':'synthetic','admin':True}
    cur.execute('UPDATE edition_orders SET allocation_valid=false WHERE id=120')
    cur.execute("""INSERT INTO manual_order_line_editions(external_order_id,external_line_item_id,
        canonical_product_gid,source_channel,edition_number,edition_total)
        VALUES('000120','120','gid://shopify/Product/100','shopify',42,100)""")
    selected=listing.review_keys(actor,'','manual-edition:1',order_id='gid://shopify/Order/000120')
    assert [r['aid'] for r in selected]==['manual-edition:1']
    cur.execute('UPDATE edition_orders SET allocation_valid=true WHERE id=120')
    assert listing.review_keys(actor,'','manual-edition:1',order_id='gid://shopify/Order/000120')==[]
