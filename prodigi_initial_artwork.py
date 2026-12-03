"""One initial artwork replacement under current owner automation authority.

Only newly admitted requests receive this scope. Existing failures, prior Saves,
grouped orders and manual resets keep their normal reconciliation paths. The
ordinary Reset claim and Save fences still pin the exact supplier asset/business.
"""
from copy import deepcopy
import uuid

import prodigi_preparation as prep

POLICY = 'owner-first-import-v1'


def permission(user, snapshot):
    from prodigi_submission import setting
    current = setting()
    if (current.get('enabled') is not True or not current.get('changed_at')
            or str(current.get('actor') or '') != str(user['id'])):
        return None
    return dict(policy=POLICY, actor=str(user['id']),
                changed_at=current['changed_at'], allocation_id=snapshot['allocation_id'],
                job_id=snapshot['job_id'], identity_hash=prep.digest(snapshot['identity']))


def current_permission(value, snapshot):
    from prodigi_submission import setting
    scope = value.get('initial_artwork_permission') or {}
    if (scope.get('policy') != POLICY or scope.get('actor') != value.get('requester')
            or scope.get('allocation_id') != value.get('allocation_id')
            or scope.get('job_id') != snapshot.get('job_id')
            or scope.get('identity_hash') != prep.digest(snapshot.get('identity'))):
        return False
    current = setting()
    return (current.get('enabled') is True and current.get('actor') == scope.get('actor')
            and bool(current.get('changed_at')) and current['changed_at'] == scope.get('changed_at'))


def require_current(value, snapshot):
    # Explicit owner Reset remains independent of automatic submission settings.
    if (value.get('reset_authorisation') or {}).get('policy') == POLICY:
        if not current_permission(value, snapshot):
            raise ValueError('Initial artwork replacement authorisation changed. Review this same order before Reset.')
        from inbox_companion import submission_guard
        submission_guard(value)


def authorise(value, snapshot, order, item):
    from prodigi_browser import business, has_existing_artwork
    if (not value.get('initial_artwork_permission') or not has_existing_artwork(item)
            or not value.get('browser_requested') or value.get('status') != 'Queued'
            or any(value.get(k) for k in ('browser', 'product_browser', 'write_intent',
                'document_write_intent', 'dashboard_qa', 'submission', 'reset_generation',
                'reset_authorisation', 'upload_recovery', 'merge_pending', 'consolidation_binding'))
            or snapshot.get('source_kind') == 'framed_certificate'):
        return False
    history = value.get('history') or []
    if (not 1 <= len(history) <= 2 or history[0].get('event') != 'requested'
            or history[0].get('actor') != value.get('requester')
            or any(event.get('event') not in ('requested', 'existing_item_matched') for event in history)):
        return False
    # Restrict first-import authority to one identified unit and one default image.
    # Multi-item orders and unknown/empty asset representations require full Reset.
    assets = item.get('assets') or []
    if (len(order.get('items') or []) != 1 or len(assets) != 1
            or not isinstance(assets[0], dict) or assets[0].get('printArea') != 'default'
            or not isinstance(assets[0].get('url'), str) or not assets[0]['url'].startswith('https://')
            or order.get('charges') or order.get('shipments') or order.get('issues')):
        return False
    if any(not isinstance(event, dict) or any(event.get(k) in
            ('in_production', 'partially_shipped', 'shipped', 'completed')
            for k in ('status', 'toStatus', 'fromStatus', 'stage'))
            for event in order.get('statusHistory') or []):
        return False
    if not current_permission(value, snapshot):
        return False
    # validate_order also enforces editable state, exact Shopify order/line,
    # quantity, SKU, frame and single print area. There is no supplier write here.
    prep.validate_order(order, snapshot, value['order_id'], value['item_id'])
    from inbox_companion import submission_guard
    submission_guard(value)
    generation = str(uuid.uuid4())
    value['reset_generation'] = generation
    value['reset_authorisation'] = dict(policy=POLICY, generation=generation,
        order_id=str(order['id']), item_id=str(item['id']),
        before=business(order, item['id']), assets=deepcopy(assets))
    value.setdefault('history', []).append(dict(at=prep.now(),
        event='initial_import_artwork_authorised', actor=value['requester'], generation=generation))
    return True
