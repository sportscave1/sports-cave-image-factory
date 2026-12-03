import pytest
import orders_backlog as backlog
import prodigi_preparation as prep
from test_auto_editions_jobs import database
from test_prodigi_preparation import store


@pytest.fixture
def history(store):
    with store() as c,c.cursor() as q:
        q.execute('CREATE TABLE shopify_orders(shopify_order_id text PRIMARY KEY,order_name text,financial_status text,fulfillment_status text,cancelled_at timestamptz)')
        q.execute('CREATE TABLE edition_orders(id bigint PRIMARY KEY,shopify_order_id text,shopify_order_name text,shopify_line_item_id text,status text,allocation_valid boolean,identity_enforced boolean,invalidated_at timestamptz,assigned_at timestamptz DEFAULT now())')
        q.execute('CREATE TABLE prodigi_dispatch_rows(shopify_line_item_id text,prodigi_status text)')
        for i in range(1,81):
            q.execute("INSERT INTO shopify_orders VALUES(%s,%s,'paid','',NULL)",(str(i),'#SC'+str(i)))
            q.execute("INSERT INTO edition_orders(id,shopify_order_id,shopify_order_name,shopify_line_item_id,status,allocation_valid,identity_enforced) VALUES(%s,%s,%s,%s,'assigned',true,true)",(i,str(i),'#SC'+str(i),str(1000+i)))
    return store


def test_backlog_visits_old_orders_and_persists_fair_cursor_across_empty_filtered_results(history):
    assert [r['id'] for r in backlog.candidates()]==[1,2,3]
    assert [r['id'] for r in backlog.candidates()]==[4,5,6]
    with history() as c,c.cursor() as q:q.execute("UPDATE app_settings SET value=' {\"after_id\":80}'::jsonb WHERE key='orders_backlog_cursor'")
    assert [r['id'] for r in backlog.candidates()]==[1,2,3]


@pytest.mark.parametrize('blocked',['cancelled','refunded','invalid','prepared','failed','complete'])
def test_backlog_skips_ineligible_and_already_processed_units(history,blocked):
    with history() as c,c.cursor() as q:
        if blocked=='cancelled':q.execute("UPDATE shopify_orders SET cancelled_at=now() WHERE shopify_order_id='1'")
        if blocked=='refunded':q.execute("UPDATE shopify_orders SET financial_status='refunded' WHERE shopify_order_id='1'")
        if blocked=='invalid':q.execute('UPDATE edition_orders SET allocation_valid=false WHERE id=1')
        if blocked=='prepared':q.execute("INSERT INTO app_settings VALUES('prodigi_prepare:1','{}',now())")
        if blocked=='failed':q.execute("INSERT INTO app_settings VALUES('prodigi_prepare_failure:1','{\"active\":true}',now())")
        if blocked=='complete':q.execute("INSERT INTO prodigi_dispatch_rows VALUES('1001','Complete')")
    assert [r['id'] for r in backlog.candidates()]==[2,3,4]


def test_backlog_loads_only_exact_allocations_even_when_search_has_other_matches(history,monkeypatch):
    import order_allocator
    monkeypatch.setattr(order_allocator,'load_hybrid_orders_snapshot',lambda **_: {'rows':[{'edition_order_id':1},{'edition_order_id':999}]})
    assert backlog.rows()==[{'edition_order_id':1}]
