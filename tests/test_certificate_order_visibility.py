"""Synthetic read-only rows; no credentials, network, or application startup."""
from types import SimpleNamespace

import certificate_frame_fulfilment as frames
import order_allocator


def test_framed_purchase_keeps_dates_for_page_and_live_feed(monkeypatch):
    import collector_vault as vault
    import orders_page

    current = dict(id=frames.BASE + 1, source_kind='framed_certificate',
        shopify_order_id='gid://shopify/Order/94', shopify_order_name='#SC94',
        shopify_line_item_id='gid://shopify/LineItem/4', certificate_row_id=12,
        product_title='Framed Collector Certificate — Synthetic',
        variant_title='Black / S', edition_number=18, edition_total=100)
    raw = dict(created_at='2026-11-28T10:00:00Z',
        processed_at='2026-11-28T10:01:00Z', customer_name='Synthetic Owner')

    class Reader:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def cursor(self): return self
        def execute(self, *args): pass
        def fetchall(self): return [dict(value=current)]

    monkeypatch.setattr(frames, '_read', lambda *args:
        (dict(current), {}, raw, dict(shopify_customer_id='101')))
    monkeypatch.setattr(vault, '_certificate_public_row', lambda row: {})
    rows = [dict(order='#SC95', shopify_order_id='95', shopify_line_item_id='5',
                 created_at='2026-11-29T10:00:00Z', processed_at='2026-11-29T10:01:00Z'),
            dict(order='#SC93', shopify_order_id='93', shopify_line_item_id='3',
                 created_at='2026-11-27T10:00:00Z', processed_at='2026-11-27T10:01:00Z')]
    backend = SimpleNamespace(connect=Reader,
        list_hybrid_order_rows=lambda **kwargs: rows)
    monkeypatch.setattr(order_allocator, '_configured_supabase_backend', lambda: backend)
    monkeypatch.setattr(order_allocator, '_snapshot_rows_from_supabase_order_rows', lambda value: value)

    snapshot = order_allocator.load_hybrid_orders_snapshot()
    assert [row['order'] for row in snapshot['rows']] == ['#SC95', '#SC94', '#SC93']
    framed = snapshot['rows'][1]
    assert framed['created_at'] == raw['created_at']
    assert framed['processed_at'] == raw['processed_at']
    assert framed['edition_order_id'] == current['id']
    assert framed['edition_number'] == 18
    assert [row['order'] for row in orders_page._sort_rows(snapshot['rows'])] == ['#SC95', '#SC94', '#SC93']
