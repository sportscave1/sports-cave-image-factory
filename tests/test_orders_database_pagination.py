"""Real disposable PostgreSQL contracts for the database pagination boundary."""
import json
from copy import deepcopy
import pytest
import orders_listing as listing
import orders_feed as feed
from tests.test_auto_editions_jobs import database


@pytest.fixture
def sql(database,monkeypatch):
    _,cur=database
    cur.execute("""
      CREATE TABLE shopify_orders(shopify_order_id text PRIMARY KEY,order_name text,order_number text,
        customer_name text,customer_email text,created_at timestamptz,source_name text,fulfillment_status text,raw_json jsonb DEFAULT '{}');
      CREATE TABLE shopify_order_lines(id bigserial,shopify_order_id text,shopify_line_item_id text,
        shopify_product_id text,quantity integer,product_title text,variant_title text,sku text,shopify_handle text);
      CREATE TABLE edition_orders(id bigint PRIMARY KEY,shopify_order_id text,shopify_line_item_id text,
        product_title text,variant_title text,edition_number integer,edition_total integer,allocation_index integer,
        shopify_product_gid text,status text,allocation_valid boolean,identity_enforced boolean,invalidated_at timestamptz,
        cancelled_at timestamptz,duplicate_allocation_warning text);
      CREATE TABLE manual_order_line_editions(id bigserial,external_order_id text,external_line_item_id text,
        canonical_product_gid text,source_channel text,edition_number integer,edition_total integer);
      CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now());
      CREATE TABLE collector_frame_requests(request_reference text,status text,framed_shopify_order_id text,
        frame_variant_id text,certificate_row_id bigint,original_shopify_order_id text,shopify_customer_id text,certificate_id text);
      CREATE TABLE certificates(id bigint PRIMARY KEY,shopify_order_id text,shopify_customer_id text,
        certificate_id text,edition_number integer,edition_limit integer,edition_total integer);
      CREATE TABLE prodigi_dispatch_rows(row_id text,shopify_line_item_id text,prodigi_status text,updated_at timestamptz,submitted_at timestamptz);
      CREATE TABLE auto_edition_onboarding(product_gid text,status text,reset_cancellation jsonb,replacement jsonb);
      CREATE TABLE auto_edition_onboarding_audit(id bigserial,product_gid text,event text,detail jsonb);
      CREATE INDEX orders_paging_fixture_date ON shopify_orders(created_at DESC,shopify_order_id DESC);
      CREATE INDEX orders_paging_fixture_lines ON shopify_order_lines(shopify_order_id);
      CREATE INDEX orders_paging_fixture_allocations ON edition_orders(shopify_line_item_id);
      CREATE INDEX orders_paging_fixture_allocation_orders ON edition_orders(shopify_order_id);
    """)
    import supabase_backend as db,inbox_companion
    calls=[]
    def read(operation,fn):
        value=fn(cur);calls.append((operation,len(value) if isinstance(value,list) else 1))
        return value,dict(duration_ms=1)
    monkeypatch.setattr(db,'_run_read_operation',read)
    monkeypatch.setattr(feed,'allowed',lambda actor:actor.get('admin',False))
    monkeypatch.setattr(inbox_companion,'available',lambda:True)
    return cur,calls


def seed(cur,count=125):
    cur.execute("""INSERT INTO shopify_orders
      SELECT 'gid://shopify/Order/'||lpad(i::text,6,'0'),'#SYN'||i,i::text,
        'Synthetic customer','synthetic@example.invalid','2026-01-01'::timestamptz,'web','',
        '{"financial_status":"paid"}'::jsonb FROM generate_series(1,%s) i""",(count,))
    cur.execute("""INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,shopify_product_id,
      quantity,product_title,variant_title,sku,shopify_handle)
      SELECT shopify_order_id,'gid://shopify/LineItem/'||order_number,'100',1,'Synthetic print','Black','SYN','synthetic'
      FROM shopify_orders""")
    cur.execute("""INSERT INTO edition_orders(id,shopify_order_id,shopify_line_item_id,edition_number,edition_total,
        allocation_index,shopify_product_gid,status,allocation_valid,identity_enforced)
      SELECT o.order_number::bigint,o.shopify_order_id,l.shopify_line_item_id,1,100,1,
        'gid://shopify/Product/100','assigned',true,true
      FROM shopify_orders o JOIN shopify_order_lines l USING(shopify_order_id)""")


def ids(result):return [r['aid'] for r in result['keys']]


def test_keyset_covers_tied_dates_and_previous_without_duplicates(sql):
    cur,calls=sql;seed(cur)
    actor={'id':'synthetic','admin':True}
    first=listing.select_page(actor)
    second=listing.select_page(actor,cursor=first['page_info']['next_cursor'])
    third=listing.select_page(actor,cursor=second['page_info']['next_cursor'])
    assert ids(first)+ids(second)+ids(third)==[str(i) for i in range(125,0,-1)]
    assert third['page_info']['has_next'] is False
    assert ids(listing.select_page(actor,cursor=second['page_info']['previous_cursor']))==ids(first)
    assert calls==[('orders.page.identities',51),('orders.page.identities',51),
                   ('orders.page.identities',25),('orders.page.identities',50)]
    assert set(first['keys'][0])=={'stamp','order_id','line_id','unit_index','aid','category'}
    assert first['page_info']['counts'] is None


def test_window_collapses_outside_mirror_and_falls_back_when_short(sql):
    cur,_ = sql
    seed(cur,120)
    actor = {'id':'synthetic','admin':True}
    # Newer numeric duplicates sit inside the window. Their preferred GID
    # mirrors are distant. None may displace or hide the real 51st unit.
    cur.execute("""INSERT INTO shopify_orders(shopify_order_id,order_number,created_at)
        SELECT lpad(order_number,6,'0'),order_number,'2026-06-01' FROM shopify_orders WHERE order_number::int<=55;
        INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,quantity)
        SELECT shopify_order_id,order_number,1 FROM shopify_orders WHERE shopify_order_id=lpad(order_number,6,'0')""")
    first=listing.select_page(actor)
    assert ids(first)==[str(i) for i in range(120,70,-1)]
    assert first['page_info']['has_next']
    cur.execute("DELETE FROM shopify_orders WHERE shopify_order_id=lpad(order_number,6,'0') AND order_number::int>1")
    assert ids(listing.select_page(actor))==ids(first)
    assert ids(listing.select_page(actor,kind='progress'))==ids(first)
    assert ids(listing.select_page(actor,query='#SYN22'))==['22']


def test_page_limits_expansion_and_avoids_whole_order_json(sql):
    cur,_=sql
    seed(cur,110)
    cur.execute("ALTER TABLE shopify_orders ADD COLUMN raw jsonb DEFAULT '{}'")
    statement=listing.index_sql(cur)
    assert 'to_jsonb(o)' not in statement and 'to_jsonb(e)' not in statement
    window,args=listing._window(statement,dict(before=False,anchor=None,boundary=None),'DESC')
    cur.execute(window+' SELECT count(*) AS n FROM lines',(*args,*listing.index_params('',True)))
    assert cur.fetchone()['n']==listing.PAGE_SIZE+2


def test_new_arrivals_stay_outside_an_existing_cursor_window(sql):
    cur,_=sql;seed(cur)
    actor={'id':'synthetic'};first=listing.select_page(actor)
    cur.execute("""INSERT INTO shopify_orders VALUES('new','#NEW','999','Synthetic','synthetic@example.invalid',
      '2026-12-07','web','','{}')""")
    cur.execute("""INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,quantity) VALUES('new','new-line',1)""")
    second=listing.select_page(actor,cursor=first['page_info']['next_cursor'])
    assert ids(second)==[str(i) for i in range(75,25,-1)]
    assert listing.select_page(actor)['keys'][0]['order_id']=='new'


def test_quantity_units_are_not_lost_at_page_boundaries(sql):
    cur,_=sql;seed(cur,2)
    cur.execute('DELETE FROM edition_orders')
    cur.execute('UPDATE shopify_order_lines SET quantity=62 WHERE shopify_line_item_id=%s',('gid://shopify/LineItem/2',))
    actor={'id':'synthetic'};one=listing.select_page(actor);two=listing.select_page(actor,cursor=one['page_info']['next_cursor'])
    keys=one['keys']+two['keys']
    assert len(keys)==63
    assert len({(k['order_id'],k['line_id'],k['unit_index']) for k in keys})==63
    assert listing.counts(actor)['counts']['all']==63


def test_numeric_and_gid_mirrors_count_and_page_as_one_unit(sql):
    cur,_=sql;seed(cur,60)
    cur.execute("""UPDATE shopify_orders SET created_at=created_at+order_number::integer*interval '1 second';
      INSERT INTO shopify_orders
      SELECT regexp_replace(shopify_order_id,'^.*/',''),order_name,order_number,customer_name,
        customer_email,created_at,source_name,fulfillment_status,raw_json FROM shopify_orders;
      INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,shopify_product_id,
        quantity,product_title,variant_title,sku,shopify_handle)
      SELECT regexp_replace(shopify_order_id,'^.*/',''),regexp_replace(shopify_line_item_id,'^.*/',''),
        shopify_product_id,quantity,product_title,variant_title,sku,shopify_handle FROM shopify_order_lines;
      INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1','{"status":"Needs review"}');
    """)
    actor={'id':'synthetic','admin':True}
    first=listing.select_page(actor);second=listing.select_page(actor,cursor=first['page_info']['next_cursor'])
    assert len(first['keys'])==50 and len(second['keys'])==10
    assert ids(first)+ids(second)==[str(i) for i in range(60,0,-1)]
    assert ids(listing.select_page(actor,cursor=second['page_info']['previous_cursor']))==ids(first)
    assert ids(listing.select_page(actor,kind='attention'))==['1']
    counts=listing.counts(actor)
    assert counts['orders']==60 and counts['counts']['all']==60 and counts['counts']['attention']==1


def test_missing_mirror_quantity_uses_saved_line_quantity(sql):
    cur,_=sql;seed(cur,1)
    cur.execute('DELETE FROM edition_orders; UPDATE shopify_order_lines SET quantity=NULL')
    cur.execute("""UPDATE shopify_orders SET raw_json='{"line_items":[{"id":"1","quantity":3}]}'::jsonb""")
    result=listing.select_page({'id':'synthetic'})
    assert [r['unit_index'] for r in result['keys']]==[3,2,1]


@pytest.mark.parametrize('submitted',[False,True])
def test_completed_dispatch_filters_out_late_matching_failure_but_keeps_real_submitted_incidents(sql,submitted):
    cur,_=sql;seed(cur,1)
    cur.execute("INSERT INTO prodigi_dispatch_rows(row_id,shopify_line_item_id,prodigi_status) VALUES('edition-order|1','1','Complete')")
    saved=dict(status='Needs review',last_failure={'stage':'supplier_match'})
    if submitted:saved['submission']={'confirmed':True}
    cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare:1',json.dumps(saved)))
    actor={'id':'synthetic','admin':True}
    counts=listing.counts(actor)['counts']
    assert counts['attention']==int(submitted) and counts['complete']==int(not submitted)
    assert ids(listing.select_page(actor,kind='attention' if submitted else 'complete'))==['1']


@pytest.mark.parametrize('kind,status',[('attention','Needs review'),('ready','Submitted'),
    ('ready','Ready for manual payment'),('ready','Certificate pending'),('complete','Complete'),('progress','Queued')])
def test_status_filter_happens_before_limit_and_counts_are_global(sql,kind,status):
    cur,_=sql;seed(cur)
    for i in (1,2):
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            ('prodigi_prepare:'+str(i),json.dumps({'status':status})))
    actor={'id':'synthetic','admin':True}
    result=listing.select_page(actor,kind=kind)
    if kind=='progress':
        assert len(result['keys'])==50
    else:
        assert ids(result)==['2','1']
    counts=listing.counts(actor)['counts']
    assert counts['all']==125 and sum(counts[k] for k in listing.KINDS[1:])==125
    assert counts[kind]==(125 if kind=='progress' else 2)
    assert listing.select_page(actor,query='#SYN1',kind=kind)['page_info']['filter']==kind


def test_import_retry_threshold_matches_action_count(sql):
    cur,_=sql
    seed(cur)
    for i,attempts in [(1,3),(2,4)]:
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            ('prodigi_prepare:'+str(i),json.dumps(dict(status='Queued',preflight_retry=dict(failures=attempts)))))
    actor={'id':'synthetic','admin':True}
    assert ids(listing.select_page(actor,kind='attention'))==['2']
    assert listing.counts(actor)['counts']['attention']==1


def test_hold_refund_dispatch_and_repair_precedence_match_presenter(sql):
    cur,_=sql;seed(cur,5)
    cur.execute("""UPDATE shopify_orders SET fulfillment_status='fulfilled' WHERE order_number IN ('1','2');
      UPDATE shopify_orders SET raw_json=raw_json||'{"_orders_refund":{"status":"Refunded","blocked":true}}' WHERE order_number='2';
      INSERT INTO app_settings(key,value) VALUES
        ('prodigi_prepare:1','{"status":"Submitted"}'),
        ('prodigi_prepare:3','{"status":"Complete"}'),
        ('inbox_companion_order:000003','{"blocking":true}');
      INSERT INTO auto_edition_onboarding VALUES('gid://shopify/Product/100','Blocked','{}','{}');
      INSERT INTO auto_edition_onboarding_audit(product_gid,event,detail)
        VALUES('gid://shopify/Product/100','edition_repair_request','{"state":"Codex repairing"}');
    """)
    result=listing.select_page({'id':'synthetic','admin':True})
    categories={r['aid']:r['category'] for r in result['keys']}
    assert categories=={'5':'progress','4':'progress','3':'attention','2':'progress','1':'ready'}
    # No action details can be obtained by changing the actor's cursor scope.
    token=result['page_info']['cursor']
    for actor in ({'id':'other','admin':True},{'id':'synthetic','admin':False},
                  {'id':'synthetic','admin':True,'session_version':2}):
        with pytest.raises(ValueError,match='expired'):
            listing.select_page(actor,cursor=token)


def test_manual_assignment_overrides_invalid_normal_and_preserves_distinct_units(sql):
    cur,_=sql;seed(cur,2)
    cur.execute("UPDATE edition_orders SET allocation_valid=false WHERE id=1")
    cur.execute("""INSERT INTO manual_order_line_editions(external_order_id,external_line_item_id,
      canonical_product_gid,source_channel,edition_number,edition_total)
      VALUES('000001','1','gid://shopify/Product/100','shopify',42,100)""")
    assert set(ids(listing.select_page({'id':'synthetic'})))=={'2','manual-edition:1'}
    cur.execute('UPDATE edition_orders SET allocation_valid=true WHERE id=1')
    assert set(ids(listing.select_page({'id':'synthetic'})))=={'2','1'}
    cur.execute("""UPDATE edition_orders SET allocation_valid=false WHERE id=1;
      UPDATE shopify_orders SET source_name='',raw_json=raw_json||'{"source_display":"Etsy marketplace"}' WHERE order_number='1';
      UPDATE manual_order_line_editions SET source_channel='etsy';""")
    assert set(ids(listing.select_page({'id':'synthetic'})))=={'2','manual-edition:1'}
    cur.execute("""UPDATE shopify_orders SET raw_json=raw_json||'{"source_display":"e-bay"}' WHERE order_number='1';
      UPDATE manual_order_line_editions SET source_channel='ebay';""")
    assert set(ids(listing.select_page({'id':'synthetic'})))=={'2','manual-edition:1'}


def test_cursor_rejects_tampering_filter_search_and_expiry(sql,monkeypatch):
    cur,_=sql;seed(cur)
    actor={'id':'synthetic'};token=listing.select_page(actor)['page_info']['next_cursor']
    for kw in ({'cursor':token+'x'},{'cursor':token,'kind':'attention'},{'cursor':token,'query':'another'}):
        with pytest.raises(ValueError,match='expired'):listing.select_page(actor,**kw)
    monkeypatch.setattr(listing.time,'time',lambda:10**12)
    with pytest.raises(ValueError,match='expired'):listing.select_page(actor,cursor=token)


def test_database_categories_match_the_existing_presenter(sql,monkeypatch):
    import orders_prodigi_grid as grid,inbox_companion
    from prodigi_upload_recovery import ERRORS
    cur,_=sql;seed(cur,1)
    monkeypatch.setattr(inbox_companion,'available',lambda:False)
    states=['Queued','Submitted','Complete','Certificate pending','Ready for manual payment',
            'Needs QA','Needs review','Submission uncertain','Status unavailable','Awaiting dashboard QA']
    cases=[{}]+[{'status':s} for s in states]+[
        {'status':s,'submission':{'supplier_status':supplier}}
        for s in ('Submitted','Complete') for supplier in ('cancelled','failed')]+[
        {'status':s,'signin_wait':{'state':'waiting'}} for s in states]+[
        {'status':'Needs review','upload_retry_pending':True,
         'browser':{'started':False,'verified':False,'last_stage':'picker','client_error':sorted(ERRORS)[0]}}]
    for complete in (False,True):
        cur.execute("UPDATE shopify_orders SET fulfillment_status=%s",('fulfilled' if complete else '',))
        for value in cases:
            cur.execute("""INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1',%s::jsonb)
              ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value""",(json.dumps(value),))
            raw=dict(edition_order_id=1,prodigi='Complete' if complete else 'Needs certificate')
            presented=grid.payload_rows([raw],[raw],{'1':deepcopy(value)},allowed=True)[0]
            expected=feed.category(presented)
            actual=listing.select_page({'id':'synthetic','admin':True})['keys'][0]['category']
            assert actual==expected,(complete,value,expected,actual)


def test_closed_history_stays_complete_despite_saved_review_or_customer_hold(sql):
    cur,_=sql;seed(cur,1)
    cur.execute("""INSERT INTO app_settings(key,value) VALUES
      ('prodigi_prepare:1','{"status":"Needs QA"}'),
      ('inbox_companion_order:000001','{"blocking":true}');""")
    actor={'id':'synthetic','admin':True}
    for raw in ({'financial_status':'refunded'}, {'cancelled_at':'2026-12-08T00:00:00Z'},
                {'_orders_refund':{'closed':True}}):
        cur.execute('UPDATE shopify_orders SET raw_json=%s::jsonb',(json.dumps(raw),))
        assert ids(listing.select_page(actor,kind='complete'))==['1']
        assert ids(listing.select_page(actor,kind='attention'))==[]
    cur.execute('UPDATE shopify_orders SET raw_json=%s::jsonb',
                (json.dumps({'financial_status':'refunded','_orders_refund':{'closed':False,'status':'Refund Pending'}}),))
    assert ids(listing.select_page(actor,kind='attention'))==['1']


def test_optional_feature_tables_can_be_absent(sql):
    cur,_=sql;seed(cur,2)
    cur.execute('DROP TABLE manual_order_line_editions; DROP TABLE collector_frame_requests; DROP TABLE auto_edition_onboarding; DROP TABLE auto_edition_onboarding_audit;')
    assert ids(listing.select_page({'id':'synthetic'}))==['2','1']
    assert listing.counts({'id':'synthetic'})['counts']['all']==2


def test_large_history_keeps_database_response_and_hydration_window_bounded(sql):
    import time
    cur,calls=sql;seed(cur,10000)
    cur.execute('ANALYZE')
    cur.execute('EXPLAIN (FORMAT JSON) '+listing.index_sql(cur)+
        ' SELECT * FROM classified ORDER BY stamp DESC,order_id DESC,line_id DESC,unit_index DESC LIMIT 51',
        listing.index_params('',False))
    from pathlib import Path
    evidence=Path('.local/phase1-evidence');evidence.mkdir(parents=True,exist_ok=True)
    (evidence/'large-history-plan.json').write_text(json.dumps(cur.fetchone(),default=str,indent=2),encoding='utf-8')
    started=time.perf_counter()
    result=listing.select_page({'id':'synthetic'})
    elapsed=round((time.perf_counter()-started)*1000,2)
    assert len(result['keys'])==50
    assert calls==[('orders.page.identities',51)]
    assert len(json.dumps(result,default=str))<25000
    print('QA_BENCH '+json.dumps(dict(history_orders=10000,page_units=50,
        identity_records_returned=51,local_selector_ms=elapsed)))


def test_frame_membership_retains_paid_line_owner_and_certificate_fences(sql,database):
    import certificate_frame_fulfilment as frames
    cur,_=sql;jobs,_=database;seed(cur,1)
    oid='gid://shopify/Order/000001';variant='gid://shopify/ProductVariant/321'
    unit=dict(id=9876543210,shopify_order_id=oid,shopify_line_item_id='gid://shopify/LineItem/1',
        shopify_variant_id=variant,request_reference='synthetic-reference',certificate_row_id=21,
        unit_ordinal=1,edition_number=27,edition_total=100)
    raw=dict(financial_status='paid',customer={'id':101},line_items=[
        dict(id=1,variant_id=321,quantity=1,properties=[dict(name='_sports_cave_frame_request',value='synthetic-reference')])])
    cur.execute("INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)",
        (frames.PREFIX+str(unit['id']),json.dumps(unit)))
    cur.execute("""INSERT INTO collector_frame_requests VALUES('synthetic-reference','ordered',%s,%s,21,
      'gid://shopify/Order/20','gid://shopify/Customer/101','synthetic-certificate')""",(oid,variant))
    cur.execute("""INSERT INTO certificates VALUES(21,'20','101','synthetic-certificate',27,100,100)""")
    def install(value):cur.execute('UPDATE shopify_orders SET raw_json=%s::jsonb',(json.dumps(value),))
    install(raw)
    assert frames._read(unit['id'],jobs.connect)[0]==unit
    assert ids(listing.select_page({'id':'synthetic'}))==[str(unit['id'])]
    for change in (
        lambda r:r.update(customer={'id':202}),
        lambda r:r.update(cancelled_at='2026-12-07'),
        lambda r:r.update(refunds=[{}]),
        lambda r:r.update(financial_status='pending'),
        lambda r:r.update(_orders_refund={'blocked':True}),
        lambda r:r['line_items'][0].update(variant_id=999),
        lambda r:r['line_items'][0].update(quantity=0),
        lambda r:r['line_items'][0].update(properties=[]),
        lambda r:r['line_items'].append(deepcopy(r['line_items'][0])),
    ):
        changed=deepcopy(raw);change(changed);install(changed)
        with pytest.raises(ValueError):frames._read(unit['id'],jobs.connect)
        assert ids(listing.select_page({'id':'synthetic'}))==['1']


def test_populated_certificate_history_uses_bounded_identity_lookups(sql):
    """Realistic duplicates must not rescan/serialize all certificates per unit."""
    cur,_=sql;seed(cur,80)
    cur.execute("""
      ALTER TABLE certificates ADD COLUMN related_edition_order_id uuid,
        ADD COLUMN edition_order_id text,ADD COLUMN shopify_file_url text,ADD COLUMN metadata jsonb;
      CREATE INDEX certificate_identity_related ON certificates(related_edition_order_id);
      CREATE INDEX certificate_identity_legacy ON certificates(edition_order_id);
      INSERT INTO edition_orders SELECT id+1000,shopify_order_id,shopify_line_item_id,product_title,
        variant_title,edition_number,edition_total,allocation_index,shopify_product_gid,status,
        allocation_valid,identity_enforced,invalidated_at,cancelled_at,duplicate_allocation_warning
        FROM edition_orders;
      INSERT INTO certificates(id,edition_order_id,certificate_id,shopify_file_url,metadata)
        SELECT i,(1000+i)::text,'preferred-'||i,'https://fixture.invalid/'||i||'.pdf',
          jsonb_build_object('unrelated_history',repeat(md5(i::text),200)) FROM generate_series(1,80) i;
      INSERT INTO certificates(id,edition_order_id,metadata)
        SELECT i,'unrelated-'||i,jsonb_build_object('unrelated_history',repeat(md5(i::text),200))
        FROM generate_series(81,1500) i;
      ANALYZE;
    """)
    frame=dict(id=9876543210,shopify_order_id='gid://shopify/Order/000080',
        shopify_line_item_id='gid://shopify/LineItem/80',shopify_variant_id='gid://shopify/ProductVariant/321',
        request_reference='populated-frame',certificate_row_id=80,unit_ordinal=1,edition_number=27,edition_total=100)
    cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
        ('certificate_frame_unit:'+str(frame['id']),json.dumps(frame)))
    cur.execute("""INSERT INTO collector_frame_requests VALUES('populated-frame','ordered',%s,%s,80,
        'gid://shopify/Order/20','gid://shopify/Customer/101','frame-certificate')""",
        (frame['shopify_order_id'],frame['shopify_variant_id']))
    cur.execute("""UPDATE certificates SET shopify_order_id='20',shopify_customer_id='101',certificate_id='frame-certificate',
        edition_number=27,edition_limit=100,edition_total=100 WHERE id=80;
      ANALYZE;""")
    raw=dict(financial_status='paid',customer={'id':101},line_items=[dict(id=80,variant_id=321,quantity=1,
        properties=[dict(name='_sports_cave_frame_request',value='populated-frame')])])
    cur.execute('UPDATE shopify_orders SET raw_json=%s::jsonb WHERE order_number=%s',(json.dumps(raw),'80'))
    actor={'id':'synthetic','admin':True}
    first=listing.select_page(actor);second=listing.select_page(actor,cursor=first['page_info']['next_cursor'])
    assert ids(first)+ids(second)==[str(frame['id'])]+[str(i+1000) for i in range(79,0,-1)]
    assert listing.counts(actor)['counts']['all']==80
    assert listing.review_keys(actor,'','1079')[0]['aid']=='1079'
    cur.execute('EXPLAIN (ANALYZE, FORMAT JSON) '+listing.index_sql(cur)+
        ' SELECT * FROM classified ORDER BY stamp DESC,order_id DESC,line_id DESC,unit_index DESC LIMIT 51',
        listing.index_params('',True))
    plan=cur.fetchone()['QUERY PLAN'][0]
    def nodes(node):
        yield node
        for child in node.get('Plans',[]):yield from nodes(child)
    certificate_work=sum((n.get('Actual Rows',0)+n.get('Rows Removed by Filter',0))*n.get('Actual Loops',0)
        for n in nodes(plan['Plan']) if n.get('Relation Name')=='certificates')
    # A history scan for every duplicate would visit > 200,000 rows here.
    assert certificate_work<=10*(1500+160),certificate_work
    print('QA_BENCH '+json.dumps(dict(certificate_history=1500,duplicate_allocations=160,
        certificate_rows_visited=certificate_work,selector_ms=plan['Execution Time'])))


def test_uuid_certificate_identity_and_legacy_fallback_keep_precedence(sql):
    cur,_=sql;seed(cur,2)
    cur.execute("""
      ALTER TABLE edition_orders ALTER COLUMN id TYPE uuid USING lpad(id::text,32,'0')::uuid;
      ALTER TABLE certificates ADD COLUMN related_edition_order_id uuid,ADD COLUMN edition_order_id text,
        ADD COLUMN shopify_file_url text;
      INSERT INTO edition_orders SELECT '00000000-0000-0000-0000-000000000099'::uuid,
        shopify_order_id,shopify_line_item_id,product_title,variant_title,edition_number,edition_total,
        allocation_index,shopify_product_gid,status,allocation_valid,identity_enforced,
        invalidated_at,cancelled_at,duplicate_allocation_warning FROM edition_orders
        WHERE id='00000000-0000-0000-0000-000000000001';
      INSERT INTO certificates(id,related_edition_order_id,edition_order_id,certificate_id,shopify_file_url)
        VALUES(1,'00000000-0000-0000-0000-000000000099',
          '00000000-0000-0000-0000-000000000001','preferred','https://fixture.invalid/preferred.pdf');
    """)
    actor={'id':'synthetic'}
    assert ids(listing.select_page(actor))==['00000000-0000-0000-0000-000000000002',
        '00000000-0000-0000-0000-000000000099']
    cur.execute("UPDATE certificates SET related_edition_order_id=NULL")
    assert ids(listing.select_page(actor))==['00000000-0000-0000-0000-000000000002',
        '00000000-0000-0000-0000-000000000001']


def install_hydration_schema(cur,jobs,monkeypatch):
    import supabase_backend as db,order_allocator,orders_read_batch
    cur.execute("""
      ALTER TABLE shopify_orders ADD COLUMN admin_url text,ADD COLUMN financial_status text,
        ADD COLUMN total_price numeric,ADD COLUMN currency text,ADD COLUMN remote_updated_at timestamptz,
        ADD COLUMN processed_at timestamptz,ADD COLUMN cancelled_at timestamptz,ADD COLUMN synced_at timestamptz;
      ALTER TABLE shopify_order_lines ADD COLUMN shopify_variant_id text,ADD COLUMN assignment_status text,
        ADD COLUMN last_error text,ADD COLUMN raw_json jsonb DEFAULT '{}';
      CREATE TABLE shopify_products(handle text,featured_image_url text,image_url text);
      ALTER TABLE edition_orders ADD COLUMN shopify_order_name text,ADD COLUMN shopify_product_id text,
        ADD COLUMN shopify_variant_id text,ADD COLUMN shopify_handle text,ADD COLUMN product_handle text,
        ADD COLUMN sku text,ADD COLUMN customer_name text,ADD COLUMN customer_email text,
        ADD COLUMN assigned_at timestamptz,ADD COLUMN certificate_status text,ADD COLUMN source text,
        ADD COLUMN manual_override boolean,ADD COLUMN source_channel text,ADD COLUMN external_order_id text,
        ADD COLUMN external_line_item_id text;
      ALTER TABLE manual_order_line_editions ADD COLUMN created_at timestamptz;
      ALTER TABLE certificates ADD COLUMN related_edition_order_id uuid,ADD COLUMN edition_order_id text,
        ADD COLUMN local_file_path text,ADD COLUMN shopify_file_url text,ADD COLUMN certificate_file_url text,
        ADD COLUMN certificate_pdf_url text,ADD COLUMN certificate_print_jpg_url text,
        ADD COLUMN certificate_preview_image_url text,ADD COLUMN shopify_pdf_file_id text,
        ADD COLUMN shopify_print_jpg_file_id text,ADD COLUMN shopify_preview_file_id text,
        ADD COLUMN asset_sync_status text,ADD COLUMN asset_sync_error text,ADD COLUMN generated_at timestamptz,
        ADD COLUMN updated_at timestamptz,ADD COLUMN certificate_r2_bucket text,ADD COLUMN certificate_r2_key text,
        ADD COLUMN certificate_preview_r2_bucket text,ADD COLUMN certificate_preview_r2_key text,
        ADD COLUMN certificate_status text,ADD COLUMN status text;
    """)
    # Execute the real enrichment SELECTs sequentially on this test's disposable
    # cursor. The production pipeline/lease semantics have their own V20 tests.
    def batch(cursor,readers):
        rows={}
        for name,reader in readers.items():
            if reader(cursor):rows[name]=cursor.fetchall()
        return dict(rows=rows,executed=set(rows))
    monkeypatch.setattr(orders_read_batch,'read_batch',batch)
    monkeypatch.setattr(db,'connect',jobs.connect)
    monkeypatch.setattr(order_allocator,'_configured_supabase_backend',lambda:db)


def test_real_database_hydration_selects_exact_orders_before_enriching(sql,database,monkeypatch):
    import supabase_backend as db,order_allocator,orders_read_batch
    cur,_=sql;jobs,_=database;seed(cur,120)
    install_hydration_schema(cur,jobs,monkeypatch)
    selected=['gid://shopify/Order/000001','gid://shopify/Order/000120']
    snapshot=order_allocator.load_hybrid_orders_snapshot(order_ids=selected,limit=2)
    assert {r['shopify_order_id'] for r in snapshot['rows']}==set(selected)
    assert {str(r['edition_order_id']) for r in snapshot['rows']}=={'1','120'}
    assert len(snapshot['rows'])==2
    cur.execute("""INSERT INTO edition_orders(id,shopify_order_id,shopify_line_item_id,
      edition_number,edition_total,allocation_index,status,allocation_valid,identity_enforced)
      VALUES(999,'gid://shopify/Order/000001','gid://shopify/LineItem/1',2,100,1,'assigned',true,true);
      INSERT INTO certificates(id,edition_order_id,certificate_id,shopify_file_url)
      VALUES(99,'999','synthetic-preferred','https://fixture.invalid/certificate.pdf');
      INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:999','{"status":"Complete"}'),
        ('prodigi_prepare:1','{"status":"Needs review"}');
    """)
    # The index and the existing canonical presenter must select the same saved
    # allocation when two representations describe one immutable unit.
    assert ids(listing.select_page({'id':'synthetic','admin':True},kind='complete'))==['999']
    snapshot=order_allocator.load_hybrid_orders_snapshot(order_ids=selected,limit=2)
    assert {str(r['edition_order_id']) for r in snapshot['rows']}=={'999','120'}
    cur.execute('DELETE FROM certificates WHERE id=99')
    assert ids(listing.select_page({'id':'synthetic','admin':True},kind='attention'))==['1']
    snapshot=order_allocator.load_hybrid_orders_snapshot(order_ids=selected,limit=2)
    assert {str(r['edition_order_id']) for r in snapshot['rows']}=={'1','120'}


def test_manual_production_is_an_item_scoped_display_only_handoff(sql,database,monkeypatch):
    import orders_prodigi_grid as grid
    import orders_artwork_repair
    monkeypatch.setattr(orders_artwork_repair,'batch',lambda *_:{})
    cur,_=sql
    seed(cur,2)
    actor={'id':'synthetic','admin':True}
    saved=dict(status='Needs review',order_id='order',item_id='first',
        production_review=dict(manual_status='in_production',manual_order_id='order',
            manual_item_id='first',support_contacted=True,manual_handoff='Complete'),
        submission=dict(confirmed=True,supplier_status='on_hold',artwork_checkpoint=dict(retrieval='failed')),
        supplier_sync=dict(artwork_issue=dict(active=True,kind='artwork_download')))
    for aid,item in [('1','first'),('2','second')]:
        cur.execute("INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)",
                    ('prodigi_prepare:'+aid,json.dumps(dict(saved,item_id=item))))
    assert ids(listing.select_page(actor,kind='ready'))==['1']
    assert ids(listing.select_page(actor,kind='attention'))==['2']
    for summary in (True,False):
        states=grid.batch_status(['1','2'],summary=summary,read_connection=database[0].connect)
        def view(aid):
            return grid.review(states[aid],{'edition_order_id':aid},'',summary=summary)
        assert view('1')['manual_production'] and view('1')['status']=='Submitted'
        assert view('1')['supplier_status']=='on_hold' and not view('1')['can_restart']
        assert not view('2')['manual_production'] and view('2')['has_error']
        assert states['1']['status']=='Needs review'
        if not summary:
            assert view('1')['checkpoints']['retrieval']=='failed'
        states['1']['_inbox']={'blocking':True}
        assert not view('1')['manual_production']
    for change in [dict(order_id='other'),dict(production_review={}),
                   dict(supplier_sync=dict(artwork_issue=dict(active=True,kind='supplier_reported_issue'))),
                   *[dict(submission=dict(saved['submission'],supplier_status=s)) for s in ('cancelled','failed','shipped','in_production')]]:
        cur.execute("SELECT "+listing.manual_production_sql('v')+" AS manual FROM (SELECT %s::jsonb v) x",
                    (json.dumps(dict(saved,**change)),))
        assert not cur.fetchone()['manual']
