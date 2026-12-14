"""Exercise the live badge aggregate against disposable PostgreSQL."""
import json
import supabase_backend as backend
from tests.test_orders_database_pagination import database, sql


def test_badge_reconciles_supplier_progress_by_order_line_and_copy(sql):
    cur,_=sql
    cur.execute("""
        ALTER TABLE shopify_orders ADD COLUMN financial_status text DEFAULT 'paid', ADD COLUMN cancelled_at timestamptz;
        INSERT INTO shopify_orders(shopify_order_id,fulfillment_status)
            SELECT 'gid://shopify/Order/'||i,'UNFULFILLED' FROM generate_series(1,3) i;
        INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,quantity)
            VALUES ('gid://shopify/Order/1','11',1),('gid://shopify/Order/1','gid://shopify/LineItem/11',1),
                   ('gid://shopify/Order/2','22',1),('gid://shopify/Order/3','33',1);
    """)

    def count():
        return backend.get_order_action_summary()['action_required_count']

    def unit(key,order,line,supplier='in_production',ordinal=1,status='Submitted',**fields):
        value=dict(snapshot=dict(identity=dict(order_id=order,line_id=line,ordinal=ordinal)),
                   status=status,submission=dict(supplier_status=supplier,checked_at='2026-01-01T00:00:00Z'),**fields)
        cur.execute("""INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value""",('prodigi_prepare:'+str(key),json.dumps(value)))

    assert count()==3
    unit(1,'1','11',certificate_url='https://fixture/certificate')
    unit(2,'2','gid://shopify/LineItem/22')
    unit(3,'3','33','on_hold')
    assert backend.get_order_action_summary()==dict(action_required_count=1,badge_label='1')
    for state in ('paused','failed','cancelled','unknown'):
        unit(3,'3','33',state)
        assert count()==1
    unit(3,'3','33','completed')
    assert count()==0
    unit(2,'2','22',status='Needs review')
    assert count()==1
    unit(2,'2','22',supplier_sync=dict(artwork_issue=dict(active=True)))
    assert count()==1
    unit(2,'2','22',supplier_sync=dict(delayed=True))
    assert count()==1
    unit(2,'1','22')
    assert count()==1
    unit(2,'2','22',status='Certificate pending')
    assert count()==0
    cur.execute("""INSERT INTO app_settings(key,value) VALUES('inbox_companion_order:2','{"blocking":true}')""")
    assert count()==1
    cur.execute("""UPDATE app_settings SET value='{}' WHERE key='inbox_companion_order:2';
        UPDATE shopify_order_lines SET quantity=2 WHERE shopify_line_item_id='22'""")
    assert count()==1
    unit(4,'2','22',ordinal=1)
    assert count()==1
    unit(4,'2','22',ordinal=2)
    assert count()==0
    cur.execute("INSERT INTO shopify_order_lines(shopify_order_id,shopify_line_item_id,quantity) VALUES('gid://shopify/Order/2','23',1)")
    assert count()==1
