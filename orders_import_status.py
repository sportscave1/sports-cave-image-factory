"""Shared display and diagnostics for pre-write supplier lookup retries."""
ORDER_WAIT = 'Waiting for the existing Shopify order to appear in Prodigi; no new order will be created.'
LINE_WAIT = 'Waiting for this Shopify line to appear in the existing supplier draft.'
IMPORTS = {ORDER_WAIT: 'order', LINE_WAIT: 'line'}
LABELS = {'order': 'Prodigi import missing', 'line': 'Prodigi line missing',
          'source_identity': 'Artwork lookup delayed', 'supplier_match': 'Prodigi lookup delayed'}
THRESHOLD = 4


def retry_seconds(message, fallback):
    # Only an empty successful lookup can use the shorter interval.
    return min(fallback, 180) if message in IMPORTS else fallback


def checkpoint(value):
    retry = value.get('preflight_retry') or {}
    count = retry.get('failures') if isinstance(retry, dict) else None
    if (value.get('status') != 'Queued' or type(count) is not int or count <= 0
            or value.get('submission') or value.get('write_intent')):
        return None
    code = IMPORTS.get(value.get('message'), retry.get('stage'))
    if code not in LABELS:
        code = 'supplier_match'
    label = LABELS[code]
    if code == 'order':
        detail = 'No matching order in Prodigi. Waiting for the existing import.'
        if value.get('channel_refresh') == 'dispatched':
            detail = 'Channel refresh requested. Waiting for the existing Prodigi import.'
    elif code == 'line':
        detail = 'The imported order is missing this exact Shopify line.'
    else:
        detail = 'The source check is unavailable.' if code == 'source_identity' else 'The supplier lookup is unavailable.'
    return dict(code=code, label=label, failed=count >= THRESHOLD,
                detail=f'{detail} {count} checks. Retrying automatically.',
                retry_at=retry.get('retry_at'), count=count)
