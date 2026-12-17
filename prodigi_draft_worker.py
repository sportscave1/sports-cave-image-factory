"""Render processing for existing numbered Shopify drafts only.

Activation requires a future Shopify cutover, the owner's submission and artwork
settings, and the existing release guard. This module cannot create orders or
submit them. Successful QA hands off to the existing one-shot submission worker.
"""
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
import logging
import os
import threading
from urllib.parse import urlsplit

import prodigi_api_artwork as artwork
import prodigi_browser as browser
import prodigi_dashboard_qa as qa
import prodigi_preparation as prep
import prodigi_stage as stages
from prodigi_client import ReadUnavailable

ENV = 'SPORTS_CAVE_NUMBERED_DRAFT_SINCE'
_gate = threading.Lock()


def configuration():
    since = os.getenv(ENV)
    if not since or not prep.enabled():
        return None
    from prodigi_submission import setting
    from orders_api_artwork import setting as routing
    auth = setting()
    if (auth.get('enabled') is not True or not auth.get('numbered_guard_since')
            or not routing().get('enabled') or not datetime.fromisoformat(since).tzinfo
            or datetime.fromisoformat(since) < datetime.fromisoformat(auth['numbered_guard_since'])):
        return None
    return dict(auth, numbered_guard_since=since)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def draft(order):
    events = order.get('statusHistory') or []
    require(order.get('status') == 'draft' and prep.editable_order(order)
            and 'submit' in order.get('allowedActions', []) and events
            and all(e.get('status') == 'draft' for e in events),
            'Only never-submitted, editable Shopify drafts are eligible.')


def quote(client, order):
    items = [dict(catalogueVariantId=x['sku'], quantity=x['quantity'],
                  attributes=x.get('attributes') or {}) for x in order['items']]
    branding = order['branding']
    required = {'packingSlipColor', 'stickerExteriorRound'}
    require(set(branding) == required and all(
        urlsplit(branding[k]['url']).scheme == 'https' and urlsplit(branding[k]['url']).hostname
        for k in required), 'Cannot verify saved inserts.')
    response = client.transport.request('POST','https://api.prodigi.com/v5/quotes/order',
        headers={'X-API-Key':client.key}, timeout=(5,30), allow_redirects=False,
        json=dict(items=items, shippingAddress=order['recipient']['address'],
                  branding=dict(inserts=sorted(required))))
    if response.status_code != 200:
        raise ReadUnavailable('Supplier quote unavailable.')
    opts = []
    currencies = set()
    for option in response.json()['data']['shippingOptions']:
        cost = option['cost']
        cents = Decimal(cost['amount']) * 100
        require(cents.is_finite() and cents == int(cents), 'Ambiguous shipping price.')
        currencies.add(cost['currency'])
        symbol = {'AUD':'$', 'USD':'$', 'GBP':'£', 'EUR':'€'}[cost['currency']]
        opts.append(dict(service=option['method'].lower(), cents=int(cents), currency=symbol))
    require(len(currencies) == 1, 'Inconsistent quote currency.')
    return opts


def evaluate_group(units, order, client, resolver):
    draft(order)
    require(len(units) == len(order['items']) and units, 'Incomplete draft.')
    require(len({str(x['item_id']) for x in units}) == len(units), 'Repeated supplier line.')
    us = order['recipient']['address']['countryCode'].upper() == 'US'
    require(not us, 'US tax declaration requires dashboard verification.')
    require(len({qa.intent(u['snapshot']['shipping']) for u in units}) == 1,
            'Inconsistent shipping instruction.')
    options = quote(client, order)
    selected = qa.clean(order['shippingMethod'])
    pinned = qa.pinned_order(order)
    pinned['shippingMethod'] = order['shippingMethod']
    updates = deepcopy(units)
    hashes = set()
    for unit in updates:
        receipt = unit.get('api_artwork') or {}
        require(unit['status'] in (qa.WAITING, 'Waiting for order')
                and not any(unit.get(k) for k in ('hidden','submission','merge_pending','reset_generation'))
                and receipt.get('phase') == 'verified' and not receipt.get('browser_fallback')
                and not browser.has_existing_artwork({'assets':receipt['target_assets']})
                and unit['browser'].get('api_artwork') is True,
                'Only verified original uploads to blank drafts qualify.')
        snap, _, item = qa.current_for_order(unit, order, resolver)
        require(item.get('sizing') == 'fitPrintArea' and snap['output']['sha256'] not in hashes,
                'Wrong fit or repeated numbered artwork.')
        hashes.add(snap['output']['sha256'])
        target = qa.shipping_choice(options, qa.intent(snap['shipping']), selected)
        require(target == selected, 'Supplier shipping needs a dashboard change.')
        artwork.ensure_quality(unit, snap, client)
        proof = dict(item_id=str(item['id']), sku=item['sku'],
                     colour=(item.get('attributes') or {}).get('color',''),
                     quality=artwork.QUALITY_EVIDENCE,
                     shipping=dict(options=options, selected=selected),
                     inserts=dict(saved=[dict(name=k) for k in sorted(order['branding'])]))
        unit['dashboard_qa'] = dict(source='prodigi-v5-draft', before=order,
            shipping=dict(options=options, current=selected, target=target), tax_required=False,
            batch=[u['allocation_id'] for u in units], item_only=False, policy=qa.POLICY)
        result = qa.evaluate(unit, snap, order, item, proof, identity_verified=qa.identity_proof(snap))
        require(set(result['checks']) == set(qa.CHECKS) and all(result['checks'].values()),
                'Incomplete supplier QA.')
        unit['dashboard_qa'].update(verified=True, evidence=proof, checked_at=prep.now(),
                                    validated_order_hash=prep.digest(pinned))
        unit.update(status='Ready for manual payment', checks=result['checks'], qa=result,
                    message='Verified existing supplier draft. Awaiting the guarded automatic submission.')
    return updates


def unique_import(client, snap, oid):
    raw = str(snap['identity']['order_id']).split('/')[-1]
    name = snap['order_reference']
    aliases = {raw, 'gid://shopify/Order/'+raw, name, name.lstrip('#')}
    found = set()
    for ref in sorted(aliases):
        for row in client.find(ref):
            if str(row.get('merchantReference')) in aliases:
                found.add(str(row['id']))
    require(found == {oid}, 'The Shopify import is missing or ambiguous.')


def check_order(oid, auth):
    from prodigi_release_guard import allocations, scope
    from prodigi_order_group import members
    client = prep.Client()
    with stages.edit(browser.LOCK, allow_tracking_backoff=True) as q:
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
                     AND value->>'order_id'=%s ORDER BY key""", (oid,))
        rows = q.fetchall()
        if not rows or any(r['value']['status'] not in (qa.WAITING,'Waiting for order') for r in rows):
            return
        first = rows[0]['value']
        if not scope(first, auth):
            return
        order = client.order(oid)
        draft(order)
        if order['recipient']['address']['countryCode'].upper() == 'US':
            return
        resolver = stages.resolver_once(prep.resolve)
        units = members(first, order, resolver)
        require(len(units) == len(rows), 'Supplier group membership changed.')
        with prep.connect() as conn, conn.cursor() as cur:
            allocations(cur, units, auth)
        unique_import(client, first['snapshot'], oid)
        updates = evaluate_group(units, order, client, resolver)
        require(configuration() == auth, 'Automation scope changed.')
        for unit in updates:
            unit['dashboard_qa']['since']=auth['numbered_guard_since']
            browser.save(q, prep.PREFIX+str(unit['allocation_id']), unit)


def check_waiting(auth):
    with prep.connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT value->>'order_id' AS oid FROM app_settings
            WHERE key LIKE 'prodigi_prepare:%%' AND value->>'status'=%s
            AND value->'api_artwork'->>'phase'='verified' AND NOT value ? 'submission'
            AND NOT COALESCE((value->>'hidden')::boolean,false)
            GROUP BY 1 ORDER BY min(updated_at)""", (qa.WAITING,))
        orders = cur.fetchall()
    for row in orders:
        try:
            check_order(row['oid'], auth)
        except Exception as exc:
            logging.info('Draft QA deferred order=%s kind=%s',row['oid'],type(exc).__name__)


def wake_artwork(auth):
    # Only wake already admitted, unchanged API jobs. Leave all other work
    # to its normal Companion path. The original queue still owns the lease.
    import orders_api_artwork
    from prodigi_release_guard import scope
    from prodigi_initial_artwork import current_permission
    with prep.connect() as conn,conn.cursor() as q:
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value->>'status' IN ('API artwork waiting','API artwork uploading')
            AND NOT value ? 'submission' AND NOT value ? 'browser'
            AND NOT value ? 'reset_generation' AND NOT value ? 'reset_authorisation'
            AND NOT COALESCE((value->>'hidden')::boolean,false)
            AND COALESCE((value->'api_artwork'->>'retry_at')::timestamptz,'epoch')<=now()
            ORDER BY updated_at LIMIT 20""")
        rows=q.fetchall()
    for row in rows:
        try:
            unit=row['value']
            snap=unit['snapshot']
            if (snap['recipient']['address']['countryCode'].upper()=='US'
                    or not current_permission(unit,snap) or not scope(unit,auth)):
                continue
            provider=prep.Client()
            order=provider.order(unit['order_id'])
            draft(order)
            item=prep.validate_order(order,snap,unit['order_id'],unit['item_id'],
                                     binding=unit.get('consolidation_binding'))
            prior=unit.get('api_artwork') or {}
            if browser.has_existing_artwork(item) and not (
                    prior.get('phase')=='patch_intent' and 'target_assets' in prior and
                    not browser.has_existing_artwork({'assets':prior['target_assets']})):
                continue
            orders_api_artwork.kick(draft_key=row['key'])
            return
        except Exception as exc:
            logging.info('Draft artwork deferred kind=%s',type(exc).__name__)


def kick():
    if not os.getenv(ENV) or not _gate.acquire(blocking=False):
        return

    def work():
        try:
            auth = configuration()
            if not auth:
                return
            import prodigi_submission
            import prodigi_units
            from prodigi_draft_split import advance
            for step in (lambda:wake_artwork(auth), lambda:prodigi_units.admit(cloud=auth),
                         lambda:advance(auth), lambda:check_waiting(auth), prodigi_submission.kick):
                try:
                    step()
                except Exception as exc:
                    logging.warning('Existing draft processing deferred kind=%s',type(exc).__name__)
        finally:
            _gate.release()
    threading.Thread(target=work, daemon=True, name='numbered-drafts').start()
