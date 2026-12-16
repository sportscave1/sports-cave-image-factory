"""Recover unspent submission preflight; never replay a marked supplier POST."""
from datetime import datetime, timezone, timedelta
import json
import time
import uuid
from copy import deepcopy
import prodigi_preparation as prep

POLICY = 'submission-post-boundary-v1'
READ_DELAY = 5


def signature(value):
    receipt = value.get('submission') or {}
    return prep.digest(dict(unit={k:value.get(k) for k in (
        'allocation_id','order_id','item_id','snapshot','fingerprint','browser','api_artwork','consolidation_binding','url_hash',
        'qa','checks','dashboard_qa','hidden','certificate_url')},
        intent={k:receipt.get(k) for k in ('intent_at','actor','leader_allocation','items',
            'policy','claim_id','phase','attempted_at','confirmed','finalised','adopted_paused','numbered_action','release_order','guard_since','print_manifest')}))


def eligible(value, expected_intent, *, allow_legacy=False):
    from prodigi_submission import ACCEPTED
    receipt = value.get('submission') or {}
    if (value.get('status') not in ('Submitting','Submission uncertain') or value.get('hidden')
            or value.get('certificate_url') or receipt.get('confirmed') or receipt.get('finalised')
            or receipt.get('adopted_paused') or receipt.get('observed_external')
            or receipt.get('attempted_at') or receipt.get('supplier_status') in ACCEPTED
            or receipt.get('intent_at') != expected_intent
            or int(value.get('submission_preflight_recoveries',0)) >= 3):
        raise ValueError('This submission is not an unused recoverable preflight.')
    legacy = not receipt.get('policy') and not receipt.get('phase')
    if not (receipt.get('policy') == POLICY and receipt.get('phase') == 'preflight'
            or type(allow_legacy) is bool and allow_legacy and legacy):
        raise ValueError('A supplier POST may have started; automatic resubmission is forbidden.')
    stamp = datetime.now(timezone.utc)
    if (datetime.fromisoformat(receipt['lease_until']) > stamp
            or (stamp-datetime.fromisoformat(expected_intent)).total_seconds() < (900 if legacy else 120)):
        raise ValueError('The original submission must settle and its lease must expire first.')


def draft(order, oid):
    from prodigi_submission import ACCEPTED
    if (str(order.get('id')) != oid or order.get('status') != 'draft'
            or 'submit' not in order.get('allowedActions',[]) or order.get('charges')
            or order.get('shipments') or order.get('issues')
            or any(h.get('status') in ACCEPTED|{'pending_submission'} for h in order.get('statusHistory') or [])):
        raise ValueError('The supplier has not proved this same unsubmitted, uncharged draft.')


def fresh_group(value, provider, resolver):
    from prodigi_dashboard_qa import current_for_order, pinned_order
    from prodigi_order_group import members
    from prodigi_stage import resolver_once
    source = resolver_once(resolver)
    order = provider.order(value['order_id'])
    draft(order,value['order_id'])
    units = members(value,order,source)
    for unit in units:
        current_for_order(unit,order,source)
    pinned = pinned_order(order)
    pinned['shippingMethod'] = order.get('shippingMethod')
    return units,prep.digest(pinned)


def recover(user, allocation_id, *, expected_intent, allow_legacy=False):
    """Explicit admin review for old unmarked intents; new unspent phases may resume."""
    import prodigi_submission as submit
    import prodigi_browser as browser
    from inbox_companion import submission_guard
    from prodigi_full_qa import live_enabled
    prep.require_user(user)
    auth = submit.setting()
    if not prep.enabled() or not live_enabled() or not auth.get('enabled'):
        raise ValueError('Owner-enabled automatic submission is required.')
    value = prep.read(int(allocation_id))
    eligible(value,expected_intent,allow_legacy=allow_legacy)
    receipt = value['submission']
    leader = receipt.get('leader_allocation',value['allocation_id'])
    if leader != value['allocation_id']:
        raise ValueError('Review the original group submission leader.')
    submission_guard(value)
    provider = prep.Client()
    units,first = fresh_group(value,provider,prep.resolve)
    before = {v['allocation_id']:signature(v) for v in units}
    for unit in units:
        eligible(unit,expected_intent,allow_legacy=allow_legacy)
    time.sleep(READ_DELAY)
    units,second = fresh_group(prep.read(value['allocation_id']),provider,prep.resolve)
    if first != second or {v['allocation_id']:signature(v) for v in units} != before:
        raise ValueError('The source or supplier draft changed between independent reads.')
    recovery_id = str(uuid.uuid4())
    marker = dict(id=recovery_id,previous_intent_at=expected_intent,allocations=sorted(before),
                  actor=str(user['id']),proof=second,legacy_review=bool(allow_legacy),
                  expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat())
    with prep.connect() as conn,conn.cursor() as q:
        q.execute("SET LOCAL lock_timeout='750ms'")
        for lock in (submit.LOCK,prep.LOCK,browser.LOCK):
            q.execute('SELECT pg_advisory_xact_lock(%s)',(lock,))
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR SHARE',(submit.SETTING,))
        if (q.fetchone() or {}).get('value') != auth:
            raise ValueError('Owner submission settings changed during review.')
        q.execute("SELECT value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%' AND value->>'order_id'=%s AND NOT COALESCE((value->>'hidden')::boolean,false) ORDER BY key FOR UPDATE",(value['order_id'],))
        current = [r['value'] for r in q.fetchall()]
        if {v['allocation_id']:signature(v) for v in current} != before:
            raise ValueError('The reviewed group advanced before recovery committed.')
        for unit in current:
            eligible(unit,expected_intent,allow_legacy=allow_legacy)
        fence_key = 'prodigi_submit_order:'+value['order_id']
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(fence_key,))
        fence = (q.fetchone() or {}).get('value') or {}
        if (fence.get('allocation_id') != leader or fence.get('retry') or fence.get('attempted_at')
                or receipt.get('policy') == POLICY and fence.get('claim_id') != receipt.get('claim_id')
                or receipt.get('policy') != POLICY and fence.get('claim_id')):
            raise ValueError('The original supplier submission fence changed.')
        history_key = 'prodigi_submission_recovery:'+value['order_id']+':'+recovery_id
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                  (history_key,json.dumps(dict(marker=marker,fence=fence,receipts={str(v['allocation_id']):v['submission'] for v in current}))))
        fence.update(retry=marker)
        q.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s',(json.dumps(fence),fence_key))
        for unit in current:
            unit.setdefault('submission_history',[]).append(dict(recovery_id=recovery_id,receipt=unit.pop('submission')))
            old_qa = unit.pop('dashboard_qa',None)
            if old_qa:
                unit.setdefault('dashboard_qa_history',[]).append({k:old_qa.get(k) for k in ('policy','claimed_at','checked_at','verified')})
            unit.update(submission_retry=marker,submission_preflight_recoveries=int(unit.get('submission_preflight_recoveries',0))+1,
                        submission_preflight_probe_failures=0,
                        status='Awaiting dashboard QA',checks={},message='Unsubmitted draft independently verified; refreshing all QA before one guarded submission.')
            prep.save(q,unit)
    return recovery_id


def _pending_review(units, record, marker):
    """Only the archived intent or that exact already-recovered unit may exist."""
    if (datetime.fromisoformat(marker['expires_at']) <= datetime.now(timezone.utc)
            or sorted(v['allocation_id'] for v in units) != marker['allocations']):
        raise ValueError('The reviewed allocation group changed.')
    stale = 0
    keys = ('intent_at','actor','leader_allocation','items','policy','claim_id','phase',
            'attempted_at','confirmed','finalised','adopted_paused','observed_external')
    for unit in units:
        archived = record['receipts'].get(str(unit['allocation_id']))
        if (not archived or unit.get('hidden') or unit.get('certificate_url')
                or unit.get('status') == 'Checking dashboard QA'):
            raise ValueError('A reviewed unit is hidden, finalised or actively checking QA.')
        receipt = unit.get('submission')
        qa_rejection = (unit.get('status') == 'Needs review' and not unit.get('dashboard_qa')
            and unit.get('message') == 'A submitted item cannot enter a new draft QA batch.'
            and (unit.get('last_failure') or {}).get('code') == 'dashboard_qa.VerificationError')
        if receipt:
            eligible(unit,marker['previous_intent_at'],allow_legacy=marker['legacy_review'])
            if any(receipt.get(k) != archived.get(k) for k in keys):
                raise ValueError('A restored intent differs from the archived review.')
            stale += 1
        elif (not qa_rejection and unit.get('status') not in ('Checking QA','Awaiting dashboard QA','Needs QA','Ready for manual payment')
                or unit.get('submission_retry') != marker
                or not any(h.get('recovery_id') == marker['id'] and h.get('receipt') == archived
                           for h in unit.get('submission_history',[]))):
            raise ValueError('The already-recovered unit lost its exact archived review.')
    if not stale or stale == len(units):
        raise ValueError('This is not a partially overwritten recovery.')


def _pending_qa_review(units, record, marker):
    """A fresh owner review may retire only settled, unspent QA ownership."""
    if sorted(v['allocation_id'] for v in units) != marker['allocations']:
        raise ValueError('The reviewed allocation group changed.')
    unspent = set()
    for unit in units:
        archived = record['receipts'].get(str(unit['allocation_id']))
        if (not archived or unit.get('submission') or unit.get('hidden') or unit.get('certificate_url')
                or unit.get('submission_retry') != marker
                or not any(h.get('recovery_id') == marker['id'] and h.get('receipt') == archived
                           for h in unit.get('submission_history',[]))):
            raise ValueError('The original unsubmitted reviewed unit changed.')
        receipt = unit.get('dashboard_qa') or {}
        known_rejection = (unit.get('message') == 'A submitted item cannot enter a new draft QA batch.'
            and (unit.get('last_failure') or {}).get('code') == 'dashboard_qa.VerificationError')
        if unit.get('status') == 'Needs review':
            if not receipt and not known_rejection:
                raise ValueError('An unrelated review cannot be retired.')
        elif unit.get('status') not in ('Checking QA','Awaiting dashboard QA','Checking dashboard QA','Ready for manual payment','Needs QA'):
            raise ValueError('This reviewed unit cannot enter a fresh QA batch.')
        if receipt:
            from prodigi_dashboard_qa import POLICY as QA_POLICY
            if (receipt.get('policy') != QA_POLICY or sorted(receipt.get('batch') or []) != marker['allocations']
                    or not receipt.get('token_hash') or receipt.get('started') is not False and receipt.get('verified') is not True):
                raise ValueError('An uncertain or consumed QA permit cannot be retired.')
            if receipt.get('verified') is not True:
                if (datetime.now(timezone.utc)-datetime.fromisoformat(receipt['claimed_at'])).total_seconds() < 900:
                    raise ValueError('The unstarted QA batch must settle before retirement.')
                unspent.add((receipt['token_hash'],receipt['claimed_at']))
    if len(unspent) > 1:
        raise ValueError('Several outstanding QA ownership claims require separate review.')


def refresh_review(user, allocation_id, *, recovery_id):
    """Explicit fresh owner review; never renews an attempted supplier POST."""
    return resume_review(user,allocation_id,recovery_id=recovery_id,_refresh_qa=True)


def resume_review(user, allocation_id, *, recovery_id, _refresh_qa=False):
    """Finish one recorded review after an older sibling readback won a race."""
    import prodigi_submission as submit
    import prodigi_browser as browser
    from inbox_companion import submission_guard
    from prodigi_full_qa import live_enabled
    if type(_refresh_qa) is not bool:
        raise ValueError('A literal explicit owner review is required.')
    prep.require_user(user)
    auth = submit.setting()
    if not prep.enabled() or not live_enabled() or not auth.get('enabled'):
        raise ValueError('Owner-enabled automatic submission is required.')
    value = prep.read(int(allocation_id))
    key = 'prodigi_submission_recovery:'+value['order_id']+':'+str(recovery_id)
    with prep.connect() as conn,conn.cursor() as q:
        q.execute('SELECT value FROM app_settings WHERE key=%s',(key,))
        record = (q.fetchone() or {}).get('value') or {}
    marker = record.get('marker') or {}
    if (marker.get('id') != recovery_id or marker.get('actor') != str(user['id'])
            or value.get('submission_retry') != marker
            or record.get('fence',{}).get('allocation_id') != value['allocation_id']
            or not _refresh_qa and datetime.fromisoformat(marker['expires_at']) <= datetime.now(timezone.utc)
            or int(record.get('resumed',0)) >= 3):
        raise ValueError('The exact original pending review is unavailable.')
    submission_guard(value)
    validate = _pending_qa_review if _refresh_qa else _pending_review
    provider = prep.Client()
    units, first = fresh_group(value,provider,prep.resolve)
    validate(units,record,marker)
    before = {v['allocation_id']:signature(v) for v in units}
    time.sleep(READ_DELAY)
    units, second = fresh_group(prep.read(value['allocation_id']),provider,prep.resolve)
    validate(units,record,marker)
    if (first != second or second != marker['proof']
            or {v['allocation_id']:signature(v) for v in units} != before):
        raise ValueError('The reviewed source or supplier draft advanced.')
    with prep.connect() as conn,conn.cursor() as q:
        q.execute("SET LOCAL lock_timeout='750ms'")
        for lock in (submit.LOCK,prep.LOCK,browser.LOCK):
            q.execute('SELECT pg_advisory_xact_lock(%s)',(lock,))
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR SHARE',(submit.SETTING,))
        if (q.fetchone() or {}).get('value') != auth:
            raise ValueError('Owner submission settings changed during review.')
        q.execute("SELECT value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%' AND value->>'order_id'=%s AND NOT COALESCE((value->>'hidden')::boolean,false) ORDER BY key FOR UPDATE",(value['order_id'],))
        current = [r['value'] for r in q.fetchall()]
        if {v['allocation_id']:signature(v) for v in current} != before:
            raise ValueError('The reviewed group advanced before recovery resumed.')
        validate(current,record,marker)
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',('prodigi_submit_order:'+value['order_id'],))
        fence = (q.fetchone() or {}).get('value') or {}
        if fence != dict(record['fence'],retry=marker) or fence.get('attempted_at'):
            raise ValueError('The pending review fence was spent or changed.')
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(key,))
        if (q.fetchone() or {}).get('value') != record:
            raise ValueError('The archived review changed.')
        if _refresh_qa:
            record.setdefault('previous_markers',[]).append(deepcopy(marker))
            marker = dict(marker,expires_at=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),renewed_at=prep.now())
            record['marker'] = marker
            record['refreshed'] = int(record.get('refreshed',0))+1
            fence['retry'] = marker
            q.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s',
                      (json.dumps(fence),'prodigi_submit_order:'+value['order_id']))
        for unit in current:
            if unit.get('submission'):
                late = unit.pop('submission')
                unit.setdefault('submission_history',[]).append(dict(recovery_id=recovery_id,
                    receipt=record['receipts'][str(unit['allocation_id'])],late_readback=late))
                unit['submission_preflight_recoveries']=int(unit.get('submission_preflight_recoveries',0))+1
            old_qa = unit.pop('dashboard_qa',None)
            if old_qa:
                retired = {k:old_qa.get(k) for k in ('policy','claimed_at','checked_at','verified','started','token_hash','batch')}
                retired.update(retired_by_review=recovery_id)
                unit.setdefault('dashboard_qa_history',[]).append(retired)
            if _refresh_qa and unit.get('last_failure'):
                unit.setdefault('submission_recovery_failures',[]).append(unit.pop('last_failure'))
            unit.update(submission_retry=marker,status='Awaiting dashboard QA',checks={},
                        message='Original reviewed draft restored; refreshing whole-order QA before one guarded submission.')
            prep.save(q,unit)
        record.update(resumed=int(record.get('resumed',0))+1,resumed_at=prep.now())
        q.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s',(json.dumps(record),key))
    return recovery_id


def reserve_fence(q, value, units, receipt):
    key = 'prodigi_submit_order:'+value['order_id']
    fresh = dict(allocation_id=value['allocation_id'],at=prep.now(),claim_id=receipt['claim_id'])
    q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) ON CONFLICT(key) DO NOTHING RETURNING key',(key,json.dumps(fresh)))
    if q.fetchone():
        return True
    q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(key,))
    fence = (q.fetchone() or {}).get('value') or {}
    marker = value.get('submission_retry') or {}
    if (not marker or fence.get('retry') != marker
            or datetime.fromisoformat(marker['expires_at']) <= datetime.now(timezone.utc)
            or sorted(v['allocation_id'] for v in units) != marker['allocations']
            or any(v.get('submission_retry') != marker for v in units)):
        return False
    receipt['recovery_id'] = marker['id']
    fresh['recovered_from'] = marker['id']
    q.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s',(json.dumps(fresh),key))
    for unit in units:
        unit.pop('submission_retry',None)
    return True


def mark_post(value, units, auth):
    """A committed marker and current ownership are required before the HTTP POST."""
    import prodigi_submission as submit
    receipt = value['submission']
    with prep.connect() as conn,conn.cursor() as q:
        q.execute('SELECT pg_advisory_xact_lock(%s)',(submit.LOCK,))
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR SHARE',(submit.SETTING,))
        if (q.fetchone() or {}).get('value') != auth:
            raise ValueError('Owner submission settings changed before POST.')
        q.execute("SELECT value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%' AND value->>'order_id'=%s AND NOT COALESCE((value->>'hidden')::boolean,false) ORDER BY key FOR UPDATE",(value['order_id'],))
        current = [r['value'] for r in q.fetchall()]
        if {v['allocation_id']:signature(v) for v in current} != {v['allocation_id']:signature(v) for v in units}:
            raise ValueError('Submission ownership changed before POST.')
        stamp = datetime.now(timezone.utc)
        for unit in current:
            attempt = unit.get('submission') or {}
            qa = unit.get('dashboard_qa') or {}
            age = (stamp-datetime.fromisoformat(qa['checked_at'])).total_seconds()
            if (attempt.get('policy') != POLICY or attempt.get('claim_id') != receipt.get('claim_id')
                    or attempt.get('phase') != 'preflight' or attempt.get('attempted_at')
                    or datetime.fromisoformat(attempt['lease_until']) <= stamp
                    or not -30 <= age <= 300 or qa['checked_at'] < auth['changed_at']):
                raise ValueError('The exact fresh unspent submission claim is unavailable.')
        if receipt.get('numbered_action'):
            from prodigi_release_guard import allocations
            allocations(q,current,auth)
        key = 'prodigi_submit_order:'+value['order_id']
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(key,))
        fence = (q.fetchone() or {}).get('value') or {}
        if fence.get('claim_id') != receipt.get('claim_id') or fence.get('attempted_at'):
            raise ValueError('The supplier POST permit is already spent or changed.')
        # If the commit acknowledgement is lost, conservatively retain the spent
        # marker in memory too. A later error save must never call it unspent.
        for unit in units:
            unit['submission'].update(phase='posting',attempted_at=stamp.isoformat())
        fence['attempted_at'] = stamp.isoformat()
        q.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s',(json.dumps(fence),key))
        for unit in current:
            unit['submission'].update(phase='posting',attempted_at=stamp.isoformat())
            prep.save(q,unit)


def recover_unspent():
    """Only this protocol's provably unspent preflight can recover automatically."""
    with prep.connect() as conn,conn.cursor() as q:
        q.execute("""SELECT value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
          AND value->>'status' IN ('Submitting','Submission uncertain')
          AND value->'submission'->>'policy'=%s AND value->'submission'->>'phase'='preflight'
          AND NOT value->'submission' ? 'attempted_at'
          AND NOT COALESCE((value->'submission'->>'confirmed')::boolean,false)
          AND (value->'submission'->>'lease_until')::timestamptz<=now()
          AND (value->'submission'->>'intent_at')::timestamptz<now()-interval '120 seconds'
          AND COALESCE((value->>'submission_preflight_retry_after')::timestamptz,'epoch')<=now()
          AND COALESCE(value->'submission'->>'leader_allocation',value->>'allocation_id')=value->>'allocation_id'
          AND COALESCE((value->>'submission_preflight_recoveries')::int,0)<3
          ORDER BY updated_at LIMIT 1""",(POLICY,))
        row = q.fetchone()
    if not row:
        return False
    import os_accounts
    value = row['value']
    user = os_accounts.PostgresAccountStore().get_user(value['submission']['actor'])
    try:
        recover(user,value['allocation_id'],expected_intent=value['submission']['intent_at'])
        return True
    except Exception as error:
        # A failed dependency must yield this candidate rather than occupy every
        # submission tick. Record diagnostics without changing its POST fence.
        try:
            with prep.connect() as conn,conn.cursor() as q:
                q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(prep.PREFIX+str(value['allocation_id']),))
                current=(q.fetchone() or {}).get('value') or {}
                receipt=current.get('submission') or {}
                if (receipt.get('claim_id')==value['submission'].get('claim_id')
                        and receipt.get('policy')==POLICY and receipt.get('phase')=='preflight'
                        and not receipt.get('attempted_at') and not receipt.get('confirmed')):
                    failures=int(current.get('submission_preflight_probe_failures',0))+1
                    current.update(submission_preflight_probe_failures=failures,
                                   submission_preflight_error=type(error).__name__,
                                   submission_preflight_retry_after=(datetime.now(timezone.utc)+timedelta(seconds=min(900,60*2**min(failures-1,4)))).isoformat())
                    prep.save(q,current)
        except Exception:
            __import__('logging').getLogger(__name__).warning('Submission preflight readback will retry')
        return False
