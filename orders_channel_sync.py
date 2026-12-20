"""One native channel refresh for delayed Shopify imports. No order creation."""
import json
import re
import secrets
import time

from orders_import_status import ORDER_WAIT, THRESHOLD

PENDING = 'orders_channel_sync:pending'
GLOBAL = 'orders_channel_sync:last'
PREFIX = 'orders_channel_sync:shopify:'


def eligible(value):
    retry = value.get('preflight_retry') or {}
    identity = (value.get('snapshot') or {}).get('identity') or {}
    order = re.fullmatch(r'(?:gid://shopify/Order/)?([1-9][0-9]{0,19})', str(identity.get('order_id')))
    if (order and re.fullmatch(r'(?:gid://shopify/LineItem/)?[1-9][0-9]{0,19}', str(identity.get('line_id')))
            and value.get('status') == 'Queued' and value.get('message') == ORDER_WAIT
            and retry.get('stage') == 'supplier_match' and retry.get('empty_checks', 0) >= THRESHOLD
            and value.get('fingerprint') and value.get('browser_requested')
            and not any(value.get(k) for k in ('hidden', 'submission', 'order_id', 'item_id', 'browser',
                'write_intent', 'document_write_intent', 'product_browser', 'api_artwork', 'closed_order',
                'merge_pending', 'consolidation_binding', 'signin_wait', 'channel_refresh'))):
        return order[1]


def offer(q, value):
    """Only after a fresh, empty supplier search and successful CAS in the same transaction."""
    order = eligible(value)
    if not order:
        return
    ticket = dict(key='prodigi_prepare:' + str(value['allocation_id']), fingerprint=value['fingerprint'])
    q.execute("""INSERT INTO app_settings(key,value,updated_at)
        SELECT %s,%s::jsonb,now() WHERE NOT EXISTS (
            SELECT 1 FROM app_settings WHERE key=%s OR (key=%s AND updated_at>now()-interval '61 minutes'))
        ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()
        WHERE app_settings.updated_at<now()-interval '90 seconds'""",
        (PENDING, json.dumps(ticket), PREFIX+order, GLOBAL))


def claim():
    """Spend both fences before delivery. An uncertain click is never replayed."""
    import prodigi_preparation as prep
    from orders_api_artwork import routed
    if not prep.enabled():
        return
    with prep.connect() as conn, conn.cursor() as q:
        q.execute("""SELECT value FROM app_settings WHERE key=%s
            AND updated_at>now()-interval '90 seconds' FOR UPDATE SKIP LOCKED""", (PENDING,))
        pending = q.fetchone()
        if not pending:
            return
        ticket = pending['value']
        q.execute('DELETE FROM app_settings WHERE key=%s', (PENDING,))
        key = ticket['key']
        if not re.fullmatch(r'prodigi_prepare:[1-9][0-9]*', key):
            return
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE SKIP LOCKED', (key,))
        row = q.fetchone()
        value = row['value'] if row else {}
        order = eligible(value)
        if not order or value['fingerprint'] != ticket['fingerprint'] or not routed(value, q):
            return
        q.execute("""SELECT 1 FROM app_settings WHERE
            (key='recovery_fix:enabled' AND value<>'true'::jsonb)
            OR (key=%s AND value->>'blocking'='true')
            OR (key LIKE 'prodigi_prepare:%%' AND key<>%s
                AND value#>>'{snapshot,identity,order_id}' IN (%s,%s)
                AND (coalesce(value->>'order_id','')<>'' OR value ? 'submission'
                     OR value->>'write_intent'='true')) LIMIT 1""",
            ('inbox_companion_order:'+order, key, order, 'gid://shopify/Order/'+order))
        if q.fetchone():
            return
        nonce = secrets.token_hex(16)
        receipt = json.dumps(dict(nonce=nonce, key=key))
        q.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
            ON CONFLICT(key) DO NOTHING RETURNING key""", (PREFIX+order, receipt))
        if not q.fetchone():
            return
        q.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
            ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()
            WHERE app_settings.updated_at<now()-interval '61 minutes' RETURNING key""", (GLOBAL, receipt))
        if not q.fetchone():
            q.execute('DELETE FROM app_settings WHERE key=%s', (PREFIX+order,))
            return
        q.execute("""UPDATE app_settings SET value=jsonb_set(value,'{channel_refresh}','"dispatched"')
            WHERE key=%s""", (key,))
        return dict(nonce=nonce, expires=int(time.time())+45)
