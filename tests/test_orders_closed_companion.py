"""Synthetic PostgreSQL contracts; no application startup or external services."""
import json

import pytest
from test_auto_editions_jobs import database
from test_orders_auto_jpg import tables

import order_completion
import orders_companion_header as header


@pytest.mark.parametrize('financial,cancelled,refund,label', [
    ('REFUNDED', '', {'closed': True, 'status': 'Refunded'}, 'Refunded'),
    ('refunded', '', None, 'Refunded'),
    ('paid', '2026-12-07T00:00:00Z', None, 'Cancelled'),
    ('paid', '', {'cancelled_at': '2026-12-07T00:00:00Z'}, 'Cancelled'),
    ('PARTIALLY_REFUNDED', '', {'closed': False, 'status': 'Partially Refunded'}, None),
    ('REFUNDED', '', {'closed': False, 'status': 'Refund Pending'}, None),
    ('REFUNDED', '', {'closed': False}, None),
    ('paid', '', None, None),
])
@pytest.mark.parametrize('identity', ['snapshot', 'allocation', 'frame'])
def test_closed_orders_override_stale_failures_without_rewriting_history(
        database, monkeypatch, financial, cancelled, refund, label, identity):
    jobs, sql = database
    tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    sql.execute('ALTER TABLE edition_orders ADD COLUMN shopify_order_id text')
    payload = {'_orders_refund': refund} if refund is not None else {}
    sql.execute('INSERT INTO shopify_orders VALUES(%s,%s,%s,%s,%s::jsonb)',
        ('gid://shopify/Order/3607', '#SC3607', financial, cancelled, json.dumps(payload)))
    aid = 1 if identity != 'frame' else 4503599627370497
    value = dict(allocation_id=aid, status='Needs review', active=True,
        order_reference='#SC3607', upload_retry_pending=True,
        signin_wait={'state': 'waiting'}, last_failure={'message': 'Old artwork error'})
    if identity == 'snapshot':
        value['snapshot'] = {'identity': {'order_id': '3607'}}
    elif identity == 'allocation':
        sql.execute("UPDATE edition_orders SET shopify_order_id='gid://shopify/Order/3607'")
    else:
        sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            ('certificate_frame_unit:'+str(aid), json.dumps({'shopify_order_id':'gid://shopify/Order/3607'})))
    key = 'prodigi_prepare_failure:'+str(aid)
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)', (key,json.dumps(value)))
    monkeypatch.setattr('prodigi_preparation.enabled', lambda: True)
    result = header.snapshot(jobs.connect)
    assert not result.get('unavailable')
    item, = result['jobs']
    if label:
        assert (item['state'], item['label'], item['percent']) == ('complete', label, 100)
        assert item['crossed_out'] and not item['can_restart']
        assert result['waiting'] == 0 and item['detail'] == ''
    else:
        assert item['state'] == 'waiting' and not item['crossed_out']
        assert result['waiting'] == 1
    sql.execute('SELECT value FROM app_settings WHERE key=%s', (key,))
    assert sql.fetchone()['value'] == value


def test_notification_filter_uses_current_order_state_and_keeps_unrelated_activity(database):
    _, sql = database
    tables(sql)
    sql.execute('ALTER TABLE edition_orders ADD COLUMN shopify_order_id text')
    sql.execute("UPDATE edition_orders SET shopify_order_id='gid://shopify/Order/3607'")
    sql.execute("INSERT INTO shopify_orders VALUES('gid://shopify/Order/3607','#SC3607','refunded','', '{}')")
    sql.execute("INSERT INTO shopify_orders VALUES('gid://shopify/Order/3608','#SC3608','paid','', '{}')")
    def notice(entity, name='', source='Orders'):
        return dict(entity_type='order', entity_id=entity, source=source,
            new_value={'page':source, 'metadata':{'order':name}}, event_type='certificate_generation_failed')
    rows = [notice('1'), notice('gid://shopify/Order/3607'), notice('', '#SC3607'),
            notice('gid://shopify/Order/3608', '#SC3608'), notice('1', source='Ads')]
    original = json.dumps(rows)
    assert order_completion.suppress_closed_order_activity(sql, rows) == rows[3:]
    assert json.dumps(rows) == original
    # An explicit order name prevents allocation/order numeric-ID collisions
    # from suppressing an active order's notice.
    active_notice = notice('1', '#SC3608')
    assert order_completion.suppress_closed_order_activity(sql, [active_notice]) == [active_notice]
    events = [{'shopify_order_id': order_id} for order_id in
              ('3607', 'gid://shopify/Order/3607', 'gid://shopify/Order/3608', 'missing')]
    assert order_completion.suppress_closed_order_events(sql, events) == events[2:]
