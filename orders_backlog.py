"""Admit old paid allocations independently of the recent Orders history window."""
import prodigi_preparation as prep
import json
from companion_poll_transaction import connection


def candidates(limit=3):
    with connection(prep.connect) as conn,conn.cursor() as q:
        q.execute("SELECT value FROM app_settings WHERE key='orders_backlog_cursor' FOR UPDATE");saved=q.fetchone()
        cursor=int((saved or {}).get('value',{}).get('after_id',0))
        sql="""SELECT e.id,COALESCE(NULLIF(o.order_name,''),e.shopify_order_name) AS order_reference
            FROM edition_orders e JOIN shopify_orders o ON o.shopify_order_id=ANY(ARRAY[
                e.shopify_order_id,split_part(e.shopify_order_id,'/',-1),
                'gid://shopify/Order/'||split_part(e.shopify_order_id,'/',-1)])
            LEFT JOIN app_settings p ON p.key='prodigi_prepare:'||e.id::text
            LEFT JOIN app_settings f ON f.key='prodigi_prepare_failure:'||e.id::text
            WHERE e.status='assigned' AND e.allocation_valid=true AND e.identity_enforced=true
              AND e.invalidated_at IS NULL AND to_jsonb(e)->>'cancelled_at' IS NULL
              AND COALESCE(to_jsonb(e)->>'duplicate_allocation_warning','') IN ('','false')
              AND o.cancelled_at IS NULL AND lower(COALESCE(o.financial_status,'')) IN ('paid','partially_refunded')
              AND lower(COALESCE(o.fulfillment_status,'')) NOT IN ('fulfilled','complete','completed')
              AND NOT EXISTS (SELECT 1 FROM prodigi_dispatch_rows pd WHERE pd.shopify_line_item_id=ANY(ARRAY[
                    e.shopify_line_item_id,split_part(e.shopify_line_item_id,'/',-1),
                    'gid://shopify/LineItem/'||split_part(e.shopify_line_item_id,'/',-1)])
                  AND lower(trim(COALESCE(pd.prodigi_status,''))) IN ('complete','completed','fulfilled','fulfilled in shopify'))
              AND p.key IS NULL AND NOT COALESCE((f.value->>'active')::boolean,false)
              AND e.id>%s ORDER BY e.id ASC LIMIT %s"""
        args=(cursor,max(1,min(int(limit),30)))
        q.execute(sql,args);rows=q.fetchall()
        if not rows and cursor:
            q.execute(sql,(0,args[1]));rows=q.fetchall()
        q.execute("INSERT INTO app_settings(key,value,updated_at) VALUES('orders_backlog_cursor',%s::jsonb,now()) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()",
                  (json.dumps({'after_id':max((r['id'] for r in rows),default=0)}),))
        return rows


def rows(limit=3):
    import order_allocator
    wanted=candidates(limit);by_order={}
    for unit in wanted:
        name=unit.get('order_reference')
        if name:by_order.setdefault(name,set()).add(str(unit['id']))
    result=[]
    for reference,ids in list(by_order.items())[:3]:
        source=order_allocator.load_hybrid_orders_snapshot(limit=5,search=reference) or {}
        result.extend(r for r in source.get('rows',[]) if str(r.get('edition_order_id')) in ids)
    return result
