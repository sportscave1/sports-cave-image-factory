"""HTTP/presenter contracts over the real disposable database page selector."""
import json
import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient
import orders_feed as feed
import orders_listing as listing
from tests.test_orders_database_pagination import database,sql,seed


@pytest.fixture
def page_source(sql,monkeypatch):
    cur,calls=sql
    seed(cur,120)
    import order_allocator,orders_display_reads,orders_prodigi_grid as grid,psd_directory,inbox_companion
    feed._windows.clear();hydrations=[];status_reads=[]
    monkeypatch.setattr(inbox_companion,'available',lambda:False)
    def mirror(**kw):
        assert 'order_ids' in kw and len(kw['order_ids'])<=150
        hydrations.append(list(kw['order_ids']))
        cur.execute("""SELECT o.shopify_order_id,l.shopify_line_item_id,e.id AS edition_order_id,
          o.order_name AS \"order\",o.created_at,e.allocation_index,l.shopify_product_id,
          e.edition_number,e.edition_total FROM shopify_orders o
          JOIN shopify_order_lines l USING(shopify_order_id)
          JOIN edition_orders e ON e.shopify_line_item_id=l.shopify_line_item_id
          WHERE o.shopify_order_id=ANY(%s)""",(kw['order_ids'],))
        return {'rows':cur.fetchall()}
    def statuses(ids,**options):
        assert len(ids)<=150;status_reads.append(ids)
        cur.execute("SELECT key,value FROM app_settings WHERE key=ANY(%s)",(['prodigi_prepare:'+str(i) for i in ids],))
        return {r['key'].split(':')[1]:r['value'] for r in cur.fetchall()}
    monkeypatch.setattr(order_allocator,'load_hybrid_orders_snapshot',mirror)
    monkeypatch.setattr(orders_display_reads,'download_links',lambda _: {})
    monkeypatch.setattr(psd_directory,'page_directory',lambda: {})
    monkeypatch.setattr(orders_display_reads,'resources',lambda rows: ({},{}))
    monkeypatch.setattr(grid,'batch_status',statuses)
    return cur,calls,hydrations,status_reads


def test_page_hydrates_only_requested_orders_and_counts_are_separate(page_source):
    cur,calls,hydrations,status_reads=page_source;actor={'id':'synthetic','admin':True}
    first=feed.page_window(actor,'',purpose='initial')
    second=feed.page_window(actor,'',page=1,cursor=first['page_info']['next_cursor'],purpose='next')
    assert first['order']==['allocation:'+str(i) for i in range(120,70,-1)]
    assert second['order']==['allocation:'+str(i) for i in range(70,20,-1)]
    assert first['page_info']['counts'] is None
    assert all(len(ids)==50 for ids in hydrations+status_reads)
    assert len(feed.recalled(actor,'',second['version'])['raw'])==50
    assert feed.recalled({'id':'other','admin':True},'',second['version']) is None
    assert [operation for operation,_ in calls].count('orders.page.identities')==2
    assert [operation for operation,_ in calls].count('orders.page.status_summary')==2
    counts=listing.counts(actor)
    assert counts['counts']['all']==120
    assert len(json.dumps(second))<200000


def test_global_filter_finds_older_units_before_paging(page_source):
    cur,_,hydrations,_=page_source
    cur.execute("INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1','{\"status\":\"Needs review\"}')")
    result=feed.page_window({'id':'synthetic','admin':True},'',filter='attention')
    assert result['order']==['allocation:1']
    assert hydrations==[['gid://shopify/Order/000001']]
    assert result['rows'][0]['review']['can_restart'] is True


def test_open_supplier_siblings_are_pinned_without_inflating_page_size(page_source):
    cur,_,_,_=page_source;actor={'id':'synthetic','admin':True}
    for i in (1,119,120):
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            ('prodigi_prepare:'+str(i),json.dumps({'status':'Queued','order_id':'synthetic-group'})))
    first=feed.page_window(actor,'')
    second=feed.page_window(actor,'',page=1,opened='allocation:120',cursor=first['page_info']['next_cursor'])
    assert len(second['rows'])==53
    assert {r['id'] for r in second['rows'] if r['pinned']}=={'allocation:120','allocation:119','allocation:1'}
    assert len([r for r in second['rows'] if not r['pinned']])==50
    third=feed.page_window(actor,'',page=2,opened='allocation:120',cursor=second['page_info']['next_cursor'])
    assert next(r for r in third['rows'] if r['id']=='allocation:1')['pinned'] is False


@pytest.mark.parametrize('page,kind',[(-1,'all'),(True,'all'),(1,'unknown'),(10001,'all')])
def test_invalid_page_requests_are_rejected(page_source,page,kind):
    with pytest.raises(ValueError):feed.page_window({'id':'synthetic'},'',page=page,filter=kind)


def test_paged_http_contract_and_independent_counts(page_source,monkeypatch):
    import files_upload_api
    actor={'id':'synthetic-http','admin':True}
    auth=[]
    def user(request,**kw):auth.append(kw);return actor
    monkeypatch.setattr(files_upload_api,'_request_user',user)
    client=TestClient(Starlette(routes=[Route('/feed',feed.feed,methods=['POST']),Route('/counts',feed.page_counts,methods=['POST'])]))
    first=client.post('/feed',json=dict(query='',known={},page=0,filter='all',opened='',cursor=None,purpose='initial'))
    assert first.status_code==200,first.text
    body=first.json()
    second=client.post('/feed',json=dict(query='',known={},page=1,filter='all',opened='',cursor=body['page_info']['next_cursor'],purpose='next'))
    assert second.status_code==200,second.text
    assert second.json()['order'][0]=='allocation:70'
    assert 'orders_page;dur=' in second.headers['server-timing']
    counts=client.post('/counts',json=dict(query=''))
    assert counts.status_code==200 and counts.json()['counts']['all']==120
    assert auth==[{'required_page':'Orders'}]*3
    assert client.post('/feed',json=dict(query='',known={},page=9,filter='all',opened='',cursor=None,purpose='next')).status_code==409


def test_initial_page_reader_uses_paging_without_legacy_history_builder(page_source,monkeypatch):
    import orders_page
    monkeypatch.setattr(orders_page,'_configured_supabase_backend',lambda:object())
    monkeypatch.setattr(feed,'build',lambda *a,**kw:pytest.fail('Full-history builder was called'))
    payload=orders_page._read_orders_snapshot(actor={'id':'synthetic','admin':True})
    assert len(payload['rows'])==50 and payload['paging']['page_info']['has_next']
    assert orders_page.DEFAULT_VISIBLE_ROW_LIMIT==50


def test_only_explicit_selections_are_retained_across_pages():
    from orders_prodigi_grid import retain_selected_rows
    history=[{'edition_order_id':i} for i in range(1,10001)]
    page=[{'edition_order_id':i,'fresh':True} for i in range(51,101)]
    kept=retain_selected_rows(page,history,['allocation:1','allocation:60'])
    assert len(kept)==51
    assert next(r for r in kept if r['edition_order_id']==60)['fresh'] is True
    assert any(r['edition_order_id']==1 for r in kept)
    assert len(retain_selected_rows(page,kept,[]))==50
