"""Read-only order closure for Companion and historical notifications.

This changes display completion only; no supplier submission, fulfilment,
allocation or saved failure evidence is rewritten.
"""
import json


def completion_label(row):
    """Shared closed-history label for saved order rows and their presenters."""
    import order_refunds
    row = {} if row is None else row
    refund = order_refunds.state(row)
    sources = [row] + [row[key] for key in ('order_raw_json', 'raw_json', 'raw_payload')
                       if isinstance(row.get(key), dict)]
    financial = next((str(source.get('financial_status') or '').strip().lower()
                      for source in sources if source.get('financial_status')), '')
    projected = any('_orders_refund' in source for source in sources)
    if refund.get('closed') or (financial == 'refunded' and not projected):
        return 'Refunded'
    if refund.get('cancelled_at') or any(str(source.get('cancelled_at') or '').strip() for source in sources):
        return 'Cancelled'
    if projected:
        return ''
    displayed = str(row.get('prodigi') or '').strip()
    return displayed if displayed in ('Refunded', 'Cancelled') else ''


def completion_sql(alias):
    """Trusted internal SQL alias; preserve pending/partial refund work."""
    return f"""CASE
      WHEN {alias}.raw_json->'_orders_refund'->>'closed'='true'
        OR (LOWER(BTRIM({alias}.financial_status))='refunded'
          AND {alias}.raw_json->'_orders_refund' IS NULL) THEN 'Refunded'
      WHEN NULLIF(BTRIM(to_jsonb({alias})->>'cancelled_at'),'') IS NOT NULL
        OR NULLIF(BTRIM({alias}.raw_json->>'cancelled_at'),'') IS NOT NULL
        OR NULLIF(BTRIM({alias}.raw_json->'_orders_refund'->>'cancelled_at'),'') IS NOT NULL
        THEN 'Cancelled'
      END"""


def suppress_closed_order_activity(cur, rows):
    """Hide obsolete order notices, retaining the underlying audit history."""
    candidates = []
    for index, row in enumerate(rows):
        payload = row.get('new_value') or {}
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except (ValueError, TypeError):
                continue
        if not isinstance(payload, dict):
            continue
        if row.get('entity_type') != 'order' or (payload.get('page') or row.get('source')) != 'Orders':
            continue
        metadata = payload.get('metadata') or {}
        if not isinstance(metadata, dict):
            metadata = {}
        candidates.append(dict(index=index, entity_id=str(row.get('entity_id') or ''),
            order_name=str(metadata.get('order') or ''),
            order_id=str(metadata.get('shopify_order_id') or '')))
    if not candidates:
        return rows
    cur.execute("""SELECT DISTINCT notice.index FROM
        jsonb_to_recordset(%s::jsonb) AS notice(index int,entity_id text,order_name text,order_id text)
        LEFT JOIN edition_orders e ON e.id::text=notice.entity_id
        JOIN shopify_orders o ON (notice.order_name<>'' AND o.order_name=notice.order_name)
          OR (notice.order_name='' AND (o.shopify_order_id=to_jsonb(e)->>'shopify_order_id'
          OR o.shopify_order_id=NULLIF(notice.order_id,'')
          OR o.shopify_order_id=NULLIF(notice.entity_id,'')))
        WHERE ("""+completion_sql('o')+""") IS NOT NULL""", (json.dumps(candidates),))
    closed = {row['index'] for row in cur.fetchall()}
    return [row for index, row in enumerate(rows) if index not in closed]


def suppress_closed_order_events(cur, events):
    """Do not announce an old paid event after its order has closed."""
    candidates = [dict(index=index, order_id=str(event.get('shopify_order_id') or ''))
                  for index, event in enumerate(events)]
    cur.execute("""SELECT DISTINCT event.index FROM
        jsonb_to_recordset(%s::jsonb) AS event(index int,order_id text)
        JOIN shopify_orders o ON o.shopify_order_id IN (event.order_id,
          'gid://shopify/Order/'||regexp_replace(event.order_id,'^.*/',''))
        WHERE ("""+completion_sql('o')+""") IS NOT NULL""", (json.dumps(candidates),))
    closed = {row['index'] for row in cur.fetchall()}
    return [event for index, event in enumerate(events) if index not in closed]
