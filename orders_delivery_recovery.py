"""One guarded transition for drafts stopped by the old lost-delivery budget.

Reuse original source/empty-item evidence. Never replay a consumed supplier
permit, reset an order, clear a customer hold, or change edition identity.
"""
from copy import deepcopy
import re

import prodigi_preparation as prep
import prodigi_browser as browser
import prodigi_stage as stages

POLICY = 'durable-handoff-recovery-v1'
SPLIT_ERROR = 'Repeated pre-permit product loading failures require review; no Add was repeated.'


def recover_artwork(user):
    prep.require_user(user)
    from companion_poll_transaction import connection
    with connection(prep.connect) as c, c.cursor() as q:
        q.execute("""SELECT key FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value->>'status'='Needs review'
            AND value->'last_failure'->>'code'='execution.artwork.RetryExhausted'
            AND NOT value ? 'browser'
            AND value->'upload_recovery'->>'retirement_policy'='expired-unused-artwork-v1'
            AND COALESCE(value->>'delivery_recovery_policy','')<>%s ORDER BY updated_at LIMIT 1""", (POLICY,))
        keys = [r['key'] for r in q.fetchall()]
    for key in keys:
        try:
            return rearm_artwork(key)
        except (ValueError, PermissionError):
            return False
    return False


@stages.stale_result(False)
def rearm_artwork(key):
    from prodigi_upload_recovery import verified_baseline
    from inbox_companion import submission_guard
    with stages.edit(browser.LOCK) as q:
        value = browser.read(q, key)
        proof = value.get('upload_recovery') or {}
        if (not prep.enabled() or value.get('status') != 'Needs review'
                or (value.get('last_failure') or {}).get('code') != 'execution.artwork.RetryExhausted'
                or value.get('delivery_recovery_policy') == POLICY
                or proof.get('retirement_policy') != 'expired-unused-artwork-v1'
                or (value.get('signin_wait') or {}).get('state') == 'waiting'
                or any(value.get(k) for k in ('browser', 'submission', 'write_intent',
                    'document_write_intent', 'reset_authorisation', 'hidden'))):
            return False
        submission_guard(value)
        provider, resolver, _, sandbox = browser.context(key)
        if sandbox:
            return False
        resolver = stages.resolver_once(resolver)
        snap = browser.snapshot(value, resolver, False)
        order = provider.order(value['order_id'])
        item = prep.validate_order(order, snap, value['order_id'], value['item_id'],
                                   binding=value.get('consolidation_binding'))
        prefix = f'SC-{value["allocation_id"]}-{snap["job_id"][:16]}-'
        if (proof.get('source_sha256') != snap['output']['sha256']
                or not re.fullmatch(re.escape(prefix) + r'[a-f0-9]{8}\.jpg', proof.get('filename', ''))
                or browser.has_existing_artwork(item)
                or proof.get('empty_slots') != (item.get('assets') or [])):
            return False
        before, verification = verified_baseline(q, value, order, item, provider, resolver,
                                                 before=proof['before'])
        proof.update(before=before, verification=verification, retry_at=prep.now())
        value['delivery_recovery_previous'] = dict(failure=deepcopy(value['last_failure']),
            unacknowledged_handoff_recoveries=value.get('unacknowledged_handoff_recoveries', 0))
        value.pop('last_failure')
        value.update(delivery_recovery_policy=POLICY, status=browser.WAITING,
                     unacknowledged_handoff_recoveries=0,
                     message='Undelivered unused artwork handoff verified. Retrying through durable desktop delivery.')
        browser.save(q, key, value)
    return True


@stages.stale_result(False)
def recover_units(*, requested=None):
    import prodigi_units as units
    from prodigi_consolidation import supported
    if not prep.enabled() or not supported():
        return False
    if requested is None and recover_reference_edit():
        return True
    with units.edit() as q:
        query = """SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
            AND value->>'kind'='unit-split' AND value->>'phase'='Needs review'
            AND value->>'message'=%s AND value->'add'->>'started'='false'
            AND NOT value ? 'cloud_since' AND NOT value ? 'edit'
            AND NOT (value->'add' ? 'permitted_at')"""
        if requested is None:
            q.execute(query + """ AND COALESCE(value->>'delivery_recovery_policy','')<>%s
                ORDER BY updated_at LIMIT 1""", (SPLIT_ERROR, POLICY))
        else:
            q.execute(query + ' AND key=%s', (SPLIT_ERROR, requested['unit_split']))
        row = q.fetchone()
        if not row:
            return False
        key, job = row['key'], row['value']
        add = job['add']
        target = len(job['copies']) + 1
        if (add.get('started') is not False or not add.get('token_hash')
                or target >= len(job['unit_ids']) or job['unit_ids'][target] != add.get('allocation_id')):
            return False
        try:
            values, order = units.active_sources(q, job, prep.Client(), stages.resolver_once(prep.resolve))
            if (str(order.get('id')) != job['order_id']
                    or not units.same(add['before'], browser.business(order, ''))
                    or any(v.get('unit_split') != key or v.get('status') != 'Needs review'
                           or (v.get('last_failure') or {}).get('stage') != 'unit_split'
                           or v.get('api_artwork') or (v.get('signin_wait') or {}).get('state') == 'waiting'
                           for v in values)):
                return False
            if requested is not None:
                if requested not in values or units.allocation_ids(q, values[0]) != job['unit_ids']:
                    return False
                job['requested_retries'] = job.get('requested_retries', 0) + 1
                job['last_requested_at'] = prep.now()
        except (ValueError, PermissionError):
            return False
        job['delivery_recovery_previous'] = dict(add=deepcopy(job['add']),
                                                unused_retries=job.get('unused_retries', 0))
        job.pop('add')  # Retire the old unconsumed token atomically with every unit.
        job.update(phase=units.PHASE, delivery_recovery_policy=POLICY, unused_retries=0,
                   message='Unchanged numbered copies verified. Retrying through durable desktop delivery.')
        job.pop('retry_at', None)
        units.save(q, key, job)
        for value in values:
            value.update(status=units.PHASE, message=job['message'])
            if (value.get('last_failure') or {}).get('stage') == 'unit_split':
                value['delivery_recovery_previous'] = value.pop('last_failure')
            prep.save(q, value)
    return True


def recover_reference_edit():
    """Retire an unsupported reference intent only after unchanged readback.

    Never resend it, infer success, retire a quantity intent or add another copy.
    The normal one-use quantity workflow remains responsible for the next write.
    """
    from companion_poll_transaction import connection
    with connection(prep.connect) as c, c.cursor() as q:
        q.execute("""SELECT key FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
            AND value->>'kind'='unit-split' AND value->>'phase' IN ('Needs review',%s)
            AND value->'edit'->'body' ? 'merchantReference' ORDER BY updated_at LIMIT 5""", ('Separating numbered copies',))
        keys = [row['key'] for row in q.fetchall()]
    for key in keys:
        try:
            if rearm_reference_edit(key):
                return True
        except (ValueError, PermissionError):
            continue
    return False


@stages.stale_result(False)
def rearm_reference_edit(key):
    import prodigi_units as units
    with units.edit() as q:
        q.execute('SELECT key,value FROM app_settings WHERE key=%s', (key,))
        row = q.fetchone()
        job = row['value'] if row else {}
        edit = job.get('edit') or {}
        if (job.get('kind') != 'unit-split' or job.get('phase') not in ('Needs review', units.PHASE)
                or not edit):
            return False
        copies = [copy for copy in job['copies'] if copy['item_id'] == edit.get('item_id')]
        if (job.get('add') or len(copies) != 1
                or edit.get('body') != {'merchantReference': 'SC-unit-' + str(copies[0]['allocation_id'])}
                or (job['phase'] == 'Needs review' and job.get('message') !=
                    'The quantity/reference edit is unconfirmed or the draft changed. The edit will not be repeated.')
                or not units.same(edit['before'], job['current'])):
            return False
        try:
            values, order = units.active_sources(q, job, prep.Client(), stages.resolver_once(prep.resolve))
            if len(job['copies']) != len(values) - 1:
                return False
            units.require_copy_references(job, order)
        except (ValueError, PermissionError):
            return False
        job.update(reference_edit_recovery_previous=deepcopy(edit),
                   reference_edit_recovery_policy='retain-supplier-copy-reference-v1', phase=units.PHASE,
                   message='Unchanged supplier items verified. Retaining their existing references before the guarded quantity edit.')
        job.pop('edit')
        units.save(q, key, job)
        for value in values:
            value.update(status=units.PHASE, message=job['message'])
            if (value.get('last_failure') or {}).get('stage') == 'unit_split':
                value['reference_edit_recovery_previous'] = value.pop('last_failure')
            prep.save(q, value)
    return True
