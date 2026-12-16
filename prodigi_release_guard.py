"""Only release future numbered orders with a freshly verified, complete manifest."""
import re

import requests
import prodigi_preparation as prep
from prodigi_client import ReadUnavailable

HELD = ('paused', 'on_hold')


def scope(value, auth):
    """Use Shopify creation time, never the age of a reset or a reimport."""
    start = auth.get('numbered_guard_since')
    snap = value['snapshot']
    if not start or snap.get('source_kind') == 'framed_certificate':
        return False
    ref = str(snap['identity']['order_id']).split('/')[-1]
    with prep.connect() as c, c.cursor() as q:
        q.execute("""SELECT created_at >= %s::timestamptz AS future FROM shopify_orders
                     WHERE shopify_order_id=ANY(%s)""", (start, [ref, 'gid://shopify/Order/'+ref]))
        rows = q.fetchall()
    if len(rows) != 1 or rows[0]['future'] is None:
        raise ReadUnavailable('Cannot confirm the Shopify order creation date. Retrying this order only.')
    return rows[0]['future']


def allocations(q, units, auth):
    """Recheck the complete paid allocation set, including repeated quantities."""
    ref = str(units[0]['snapshot']['identity']['order_id']).split('/')[-1]
    ids = [ref, 'gid://shopify/Order/'+ref]
    q.execute("SELECT value FROM app_settings WHERE key=%s FOR SHARE",('inbox_companion_order:'+ref,))
    if ((q.fetchone() or {}).get('value') or {}).get('blocking') is True:
        raise ValueError('Customer request blocks release of this order.')
    q.execute("""SELECT shopify_order_id FROM shopify_orders WHERE shopify_order_id=ANY(%s)
        AND created_at >= %s::timestamptz AND cancelled_at IS NULL AND lower(financial_status)='paid'
        AND lower(coalesce(fulfillment_status,'')) NOT IN ('fulfilled','complete','completed') FOR SHARE""",
        (ids, auth['numbered_guard_since']))
    if len(q.fetchall()) != 1:
        raise ValueError('Shopify payment or fulfilment changed. Review this order before release.')
    q.execute("""SELECT id,shopify_line_item_id,edition_number FROM edition_orders e
        WHERE shopify_order_id=ANY(%s) AND status='assigned' AND allocation_valid AND identity_enforced
        AND invalidated_at IS NULL AND to_jsonb(e)->>'cancelled_at' IS NULL
        AND coalesce(to_jsonb(e)->>'duplicate_allocation_warning','') IN ('','false') FOR SHARE""", (ids,))
    rows = {(str(r['id']), str(r['shopify_line_item_id']).split('/')[-1], str(r['edition_number'])) for r in q.fetchall()}
    expected = {(str(u['allocation_id']), str(u['snapshot']['identity']['line_id']).split('/')[-1],
                 str(u['snapshot']['number'])) for u in units}
    if len(expected) != len(units) or expected != rows:
        raise ValueError('The complete numbered Shopify allocation set differs from the supplier order.')


def verify_source(provider, unit, item):
    from prodigi_browser import original_file, verify_original, verify_file
    snap, browser = unit['snapshot'], unit.get('browser') or {}
    from prodigi_dashboard_qa import identity_proof
    if not identity_proof(snap):
        raise ValueError('The approved master or edition proof has changed. Review this order.')
    output = snap['output']
    sha = output.get('sha256')
    if (not re.fullmatch('[a-f0-9]{64}', sha or '') or browser.get('original_sha256') != sha
            or browser.get('supplier_original_bytes_verified') is not True
            or browser.get('full_image_fit_verified') is not True or browser.get('verified') is not True
            or snap.get('allocation_id') != unit['allocation_id']
            or not snap.get('number') or not snap.get('total')
            or snap.get('number') != snap.get('rendered_number') or snap.get('total') != snap.get('rendered_total')
            or prep.digest(snap) != unit.get('fingerprint')):
        raise ValueError('Numbered source, edition or original file evidence differs. Keep this order protected.')
    asset = item['assets'][0]
    url = asset['url']
    if prep.digest(url) != unit['url_hash'] or asset.get('printArea') != 'default':
        raise ValueError('The numbered attachment changed after QA.')
    try:
        if item.get('sizing') == 'fillPrintArea':
            source = original_file(url, snap['dimensions'])
            aid = browser.get('original_asset_id')
            if not aid or not browser.get('filename'):
                raise ValueError('The transformed print has no retained original identity.')
            found, verified = verify_original(provider,source,browser['filename'],output,snap['dimensions'],asset_id=aid,compare_pixels=True)
            if found != aid or not verified:
                raise ValueError('The transformed print no longer matches its original.')
        elif item.get('sizing') == 'fitPrintArea':
            if not verify_file(url, output):
                raise ReadUnavailable('Numbered original unavailable. Rechecking the same supplier item.')
        else:
            raise ValueError('Unknown print placement. Verify the full numbered image.')
    except (requests.RequestException,OSError):
        raise ReadUnavailable('Original read interrupted. Rechecking this order only.') from None
    return sha


def preflight(provider, order, units, auth):
    from prodigi_dashboard_qa import pinned_order
    from inbox_companion import submission_guard
    from prodigi_checkpoints import matches_original
    held = order['status'] in HELD
    if not prep.editable_order(order) or ('resume' if held else 'submit') not in order.get('allowedActions', []):
        raise ValueError('Prodigi has not authorised release of this existing order.')
    if held:
        from prodigi_numbered_hold import PREFIX, history, read
        with prep.connect() as c,c.cursor() as q:
            hold=read(q,PREFIX+prep.digest(str(order['id']))[:24])
        if (hold.get('phase')!='secured' or hold.get('since')!=auth['numbered_guard_since']
                or hold.get('order_id')!=str(order['id']) or hold.get('reference')!=str(order['merchantReference'])):
            raise ReadUnavailable('Awaiting confirmed indefinite protection on this numbered order. Check Companion connectivity.')
        if hold.get('emergency') or hold.get('history')!=history(order):
            raise ValueError('Supplier hold history changed. Review this order before release.')
    items = {str(i['id']): i for i in order['items']}
    if len(items) != len(order['items']) or len(items) != len(units):
        raise ValueError('Supplier line count or identity is ambiguous.')
    hashes = set()
    for unit in units:
        item = items.pop(str(unit['item_id']), None)
        if (not item or str(unit['order_id']) != str(order['id']) or not matches_original(unit,item)
                or unit.get('merge_pending') or unit.get('hidden') or unit.get('submission')):
            raise ValueError('The exact verified supplier line is no longer available.')
        if str(unit['snapshot']['identity']['order_id']).split('/')[-1] != str(units[0]['snapshot']['identity']['order_id']).split('/')[-1]:
            raise ValueError('Mixed Shopify orders require separate release evidence.')
        sha = verify_source(provider,unit,item)
        if sha in hashes:
            raise ValueError('Two numbered copies share one print file. Review the affected order.')
        hashes.add(sha)
    latest = provider.order(str(order['id']))
    if (not prep.editable_order(latest) or latest['status'] != order['status']
            or ('resume' if held else 'submit') not in latest.get('allowedActions', [])
            or any(latest.get(k) != order.get(k) for k in ('shippingMethod','usSalesTaxAlreadyCollected','statusHistory'))
            or pinned_order(latest) != pinned_order(order)
            or any(a.get('status') not in ('Complete','NotYetDownloaded','InProgress')
                   for i in latest['items'] for a in i['assets'])):
        raise ValueError('Supplier artwork, hold or order details changed during final verification.')
    from prodigi_submission import StaleQA
    from datetime import datetime,timezone
    for unit in units:
        submission_guard(unit)
        if (datetime.now(timezone.utc)-datetime.fromisoformat(unit['dashboard_qa']['checked_at'])).total_seconds()>295:
            raise StaleQA('Refreshing QA after a long print check.')
    with prep.connect() as c,c.cursor() as q:
        allocations(q,units,auth)
    return 'resume' if held else 'submit'
