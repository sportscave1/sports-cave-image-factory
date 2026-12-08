"""Durable receipt/lease for browser execution, separate from diagnostic progress.

Acknowledgement never grants a supplier write. Existing single-use permits also
check this lease under their final commit lock when the plan requires it.
"""
from datetime import datetime, timedelta, timezone
import hmac
import json
import re
from threading import BoundedSemaphore

import prodigi_preparation as prep
import prodigi_stage as stages
from companion_poll_transaction import connection

POLICY = 'acknowledged-execution-v1'
QA_RETRY_POLICY = 'acknowledged-qa-retries-v2'
SECONDS = 90
SLOTS = BoundedSemaphore(1)
# A busy reconciliation scan or concurrent authentication must not occupy the
# browser's acknowledgement/renewal slot. Each path remains independently bounded.
AUTH_SLOTS = BoundedSemaphore(1)
RECOVERY_SLOTS = BoundedSemaphore(1)
FIELDS = {'artwork': ('browser', 'Browser uploading'),
          'product': ('product_browser', 'Selecting product'),
          'qa': ('dashboard_qa', 'Checking dashboard QA')}


def identity(key, kind):
    match = re.fullmatch(r'(product:)?prodigi_prepare:([1-9][0-9]*)', key or '')
    if not match or kind not in FIELDS or bool(match[1]) != (kind == 'product'):
        raise ValueError('Unknown execution scope.')
    return 'prodigi_prepare:' + match[2], 'orders_execution:' + match[2] + ':' + kind


def current(value, kind, digest):
    field, state = FIELDS[kind]
    receipt = value.get(field) or {}
    return (value.get('status') == state and not value.get('hidden')
            and not value.get('submission')
            and (value.get('signin_wait') or {}).get('state') != 'waiting'
            and hmac.compare_digest(receipt.get('token_hash', ''), digest))


def acknowledge(data):
    from orders_runtime import LABELS, version
    if (not isinstance(data, dict) or set(data) != {'key', 'kind', 'token', 'action', 'worker_id', 'version', 'stage'}
            or not all(isinstance(v, str) for v in data.values())
            or not re.fullmatch(r'[A-Za-z0-9_-]{43}', data['token'])
            or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', data['worker_id'])
            or not version(data['version']) or data['stage'] not in LABELS
            or data['action'] not in ('accept', 'renew')):
        raise ValueError('Invalid execution acknowledgement.')
    key, lease_key = identity(data['key'], data['kind'])
    digest = prep.digest(data['token']); stamp = datetime.now(timezone.utc)
    import prodigi_browser as browser
    with connection(prep.connect, slots=SLOTS) as conn, conn.cursor() as q:
        q.execute('SELECT pg_advisory_xact_lock(%s)', (browser.LOCK,))
        q.execute('SELECT value FROM app_settings WHERE key=%s', (key,)); row = q.fetchone()
        value = row['value'] if row else {}
        if not current(value, data['kind'], digest):
            receipt=value.get(FIELDS[data['kind']][0]) or {}
            if (data['action']=='renew' and receipt.get('verified') is True
                    and hmac.compare_digest(receipt.get('token_hash',''),digest)):
                return {'status':'completed'}
            return {'status': 'retired'}
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE', (lease_key,)); row = q.fetchone()
        old = row['value'] if row else {}
        same = old.get('claim') == digest
        if same and old.get('worker_id') != data['worker_id']:
            raise PermissionError('Another browser owns this execution.')
        if data['action'] == 'renew' and (not same or datetime.fromisoformat(old['lease_until']) <= stamp):
            return {'status': 'expired'}
        if same and datetime.fromisoformat(old['lease_until']) <= stamp:
            return {'status': 'expired'}
        receipt = value[FIELDS[data['kind']][0]]
        if not same and (stamp-datetime.fromisoformat(receipt['claimed_at'])).total_seconds() > 900:
            return {'status': 'expired'}
        saved = dict(policy=POLICY, claim=digest, kind=data['kind'], worker_id=data['worker_id'],
                     accepted_at=old['accepted_at'] if same else stamp.isoformat(), seen_at=stamp.isoformat(),
                     lease_until=(stamp+timedelta(seconds=SECONDS)).isoformat(),
                     stage=data['stage'], version=data['version'])
        q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) '
                  'ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()',
                  (lease_key, json.dumps(saved)))
    return {'status': 'accepted', 'lease_seconds': SECONDS, 'claim_id': digest[:12]}


def require(stage, key, kind, token, value):
    if not (value.get(FIELDS[kind][0]) or {}).get('lease_required'):
        return
    _, lease_key = identity(key, kind); digest = prep.digest(token)
    def verify(q):
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE NOWAIT', (lease_key,))
        row = q.fetchone(); lease = row['value'] if row else {}
        if (lease.get('policy') != POLICY or lease.get('claim') != digest
                or datetime.fromisoformat(lease['lease_until']) <= datetime.now(timezone.utc)):
            raise PermissionError('Browser execution acknowledgement expired; reconcile this same item.')
    # Heartbeats must not invalidate a long read-only planning phase. Read the
    # latest lease atomically at the same final commit boundary as the permit.
    stage.validate(verify)


def read(stage, value, kind):
    aid=(value.get('dashboard_qa') or {}).get('execution_allocation_id',value['allocation_id']) if kind=='qa' else value['allocation_id']
    key = 'prodigi_prepare:' + str(aid)
    _, lease_key = identity(('product:' if kind == 'product' else '') + key, kind)
    stage.execute('SELECT key,value FROM app_settings WHERE key=%s', (lease_key,))
    row = stage.fetchone()
    return row['value'] if row else {}


def alive(value, lease, kind):
    try:
        return (lease.get('policy') == POLICY and lease.get('claim') == value[FIELDS[kind][0]]['token_hash']
                and datetime.fromisoformat(lease['lease_until']) > datetime.now(timezone.utc))
    except (KeyError, ValueError, TypeError):
        return False


def public(value, lease):
    kind = lease.get('kind')
    if kind not in FIELDS or not current(value, kind, lease.get('claim', '')):
        return {}
    return dict(claim_id=lease['claim'][:12], acknowledged=True, kind=kind,
                stage=lease.get('stage'), accepted_at=lease.get('accepted_at'),
                seen_at=lease.get('seen_at'), lease_until=lease.get('lease_until'), expired=not alive(value, lease, kind))


def recover(user, limit=2):
    prep.require_user(user)
    with connection(prep.connect, slots=RECOVERY_SLOTS) as conn, conn.cursor() as q:
        q.execute("""SELECT key FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND ((value->>'status'='Browser uploading' AND value->'browser'->>'lease_required'='true'
                    AND value->'browser'->>'started'='true')
              OR (value->>'status'='Checking dashboard QA' AND value->'dashboard_qa'->>'lease_required'='true')
              OR (value->>'status'='Needs review' AND value->'dashboard_qa'->>'lease_required'='true'
                    AND value->'dashboard_qa'->>'started'='false'
                    AND (COALESCE((value->>'execution_qa_recoveries')::int,0)<3
                         OR (value->'last_failure'->>'code'='execution.qa.RetryExhausted'
                             AND COALESCE(value->>'execution_qa_retry_policy','')<>%s))
                    AND COALESCE(value->'last_failure'->>'code','')<>'execution.qa.ChangedDraft'))
            AND NOT COALESCE((value->>'hidden')::boolean,false)
            AND COALESCE(value->'signin_wait'->>'state','')<>'waiting'
            AND NOT value ? 'submission' ORDER BY updated_at LIMIT %s""", (QA_RETRY_POLICY,limit))
        keys = [r['key'] for r in q.fetchall()]
    changed = 0
    for key in keys:
        try:changed += bool(_recover_execution(user, key))
        except (ValueError, PermissionError):pass
    return changed


@stages.stale_result(False)
def hold_changed(key, claim, kind):
    import prodigi_browser as browser
    field,state=FIELDS[kind]
    with stages.edit(browser.LOCK) as q:
        value=browser.read(q,key);receipt=value.get(field) or {}
        if (value.get('status')!=state or not receipt.get('lease_required') or receipt.get('started')
                or receipt.get('token_hash')!=claim or value.get('submission')
                or (value.get('signin_wait') or {}).get('state')=='waiting'):
            return False
        if (datetime.now(timezone.utc)-datetime.fromisoformat(receipt['claimed_at'])).total_seconds()<=SECONDS:
            return False
        if alive(value,read(q,value,kind),kind):return False
        value.update(status='Needs review',message='Source or supplier draft changed during recovery; review this edition. Other orders continue.')
        prep.record_failure(value,'execution.'+kind,value['message'],'ChangedDraft')
        browser.save(q,key,value)
    return True


@stages.stale_result(False)
def _recover_execution(user, key):
    import prodigi_browser as browser
    import prodigi_dashboard_qa as qa
    readback = False
    with stages.edit(browser.LOCK) as q:
        value = browser.read(q, key)
        kind = 'qa' if value.get('status') == qa.ACTIVE or (value.get('status')=='Needs review' and
                (value.get('dashboard_qa') or {}).get('lease_required') and not (value.get('dashboard_qa') or {}).get('verified')) else 'artwork'
        field, state = FIELDS[kind]; receipt = value.get(field) or {}
        if (value.get('status') not in (state,'Needs review') or not receipt.get('lease_required') or receipt.get('verified')
                or value.get('submission') or (value.get('signin_wait') or {}).get('state') == 'waiting'):
            return False
        if value.get('status')=='Needs review' and receipt.get('started'):return False
        if (datetime.now(timezone.utc)-datetime.fromisoformat(receipt['claimed_at'])).total_seconds() <= SECONDS:
            return False
        lease=read(q,value,kind)
        if alive(value, lease, kind):return False
        if kind == 'artwork':
            if not receipt.get('started'):return False  # Existing empty-item recovery owns this case.
            readback = True
            value.update(status='Needs review', message=browser.EXPIRED_SAVE_MESSAGE)
            browser.save(q, key, value)
        else:
            ids = receipt.get('batch') or [value['allocation_id']]
            units = []
            for aid in ids:
                unit = browser.read(q, prep.PREFIX+str(aid)); other = unit.get(field) or {}
                if (unit.get('status') not in (qa.ACTIVE,'Needs review') or unit.get('submission') or unit.get('hidden')
                        or unit.get('order_id')!=value.get('order_id') or other.get('batch',ids)!=ids
                        or other.get('verified') or not other.get('lease_required')
                        or other.get('token_hash') != receipt.get('token_hash')
                        or (unit.get('signin_wait') or {}).get('state') == 'waiting'):
                    return False
                units.append(unit)
            uncertain = any((u.get(field) or {}).get('started') for u in units)
            # A committed claim is not evidence the desktop received it. Poll
            # responses can be lost before accept; those must not consume the
            # executed-QA budget or permanently strand a whole supplier order.
            acknowledged=(lease.get('policy')==POLICY and lease.get('claim')==receipt.get('token_hash'))
            legacy_unreceived=(not acknowledged and all(
                u.get('execution_qa_retry_policy')!=QA_RETRY_POLICY for u in units))
            exhausted = not legacy_unreceived and any(u.get('execution_qa_recoveries', 0) >= 3 for u in units)
            invalid=False
            if not uncertain:
                provider, resolver, _, _ = browser.context(key)
                resolver = stages.resolver_once(resolver)
                try:
                    _, order, _ = qa.current(value, provider, resolver)
                    for unit in units:
                        qa.current_for_order(unit, order, resolver);other=unit[field]
                        if (qa.pinned_order(other['before']) != qa.pinned_order(order)
                                or qa.clean(other['before'].get('shippingMethod')) != qa.clean(order.get('shippingMethod'))):
                            invalid=True
                except (ValueError,PermissionError):invalid=True
            for unit in units:
                if uncertain or exhausted or invalid:
                    unit.update(status='Needs review', message='Interrupted QA needs saved-state review; other orders can continue.')
                    if exhausted:unit['execution_qa_retry_policy']=QA_RETRY_POLICY
                    prep.record_failure(unit, 'execution.qa', unit['message'], 'UncertainPermit' if uncertain else 'ChangedDraft' if invalid else 'RetryExhausted')
                else:
                    unit.setdefault('dashboard_qa_history', []).append({
                        **{k:unit[field].get(k) for k in ('claimed_at','started','item_only')},
                        'reason':'execution_expired' if acknowledged else 'handoff_unacknowledged',
                        'prior_recoveries':unit.get('execution_qa_recoveries',0)})
                    unit.pop(field);unit.pop('last_failure', None)
                    attempts=unit.get('execution_qa_delivery_retries',0)+(not acknowledged)
                    unit.update(status=qa.WAITING,
                                message='Retrying interrupted QA; verified artwork retained.' if acknowledged else 'Waiting to deliver QA to Companion; verified artwork retained.',
                                execution_qa_retry_policy=QA_RETRY_POLICY,
                                execution_qa_recoveries=(0 if legacy_unreceived else unit.get('execution_qa_recoveries',0))+int(acknowledged),
                                execution_qa_delivery_retries=attempts)
                    if not acknowledged:
                        unit['qa_delivery_retry_at']=(datetime.now(timezone.utc)+timedelta(
                            seconds=min(300,15*2**min(attempts-1,5)))).isoformat()
                browser.save(q, prep.PREFIX+str(unit['allocation_id']), unit)
    if readback:
        browser.recheck(user, key)  # Readback only; never grants another Save.
    return True


async def endpoint(request):
    from prodigi_preparation_api import desktop
    from product_upload_api import HEADERS, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    operation = 'authenticate'
    try:
        auth = request.headers.get('authorization', '')
        if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', auth):
            raise PermissionError('Pair this desktop first.')
        raw = bytearray()
        async for block in request.stream():
            raw.extend(block)
            if len(raw) > 1024:raise ValueError('Execution acknowledgement is too large.')
        await run_in_threadpool(desktop, auth[7:], slots=AUTH_SLOTS)
        operation = 'acknowledge'
        return JSONResponse(await run_in_threadpool(acknowledge, json.loads(raw)), headers=HEADERS)
    except Exception as error:
        response = failure(error)
        if response.status_code == 503:
            import logging
            from orders_execution_errors import ACK_UNAVAILABLE
            # Record the cause, never pairing credentials, worker tokens or PII.
            logging.getLogger(__name__).warning('Orders execution deferred operation=%s kind=%s',
                                               operation, type(error).__name__)
            return JSONResponse(dict(error=ACK_UNAVAILABLE, code='EXECUTION_UNAVAILABLE', retryable=True),
                                status_code=503, headers={**HEADERS, 'Retry-After': '1'})
        return response
