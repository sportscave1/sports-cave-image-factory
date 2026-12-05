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
def recover_units():
    import prodigi_units as units
    from prodigi_consolidation import supported
    if not prep.enabled() or not supported():
        return False
    with units.edit() as q:
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_merge:%%'
            AND value->>'kind'='unit-split' AND value->>'phase'='Needs review'
            AND value->>'message'=%s AND value->'add'->>'started'='false'
            AND COALESCE(value->>'delivery_recovery_policy','')<>%s ORDER BY updated_at LIMIT 1""",
                  (SPLIT_ERROR, POLICY))
        row = q.fetchone()
        if not row:
            return False
        key, job = row['key'], row['value']
        if job.get('edit'):
            return False
        try:
            values, order = units.active_sources(q, job, prep.Client(), stages.resolver_once(prep.resolve))
            if not units.same(job['add']['before'], browser.business(order, '')):
                return False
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
