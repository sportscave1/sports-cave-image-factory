"""Repair a signed Orders observation before any attachment attempt.

Codex diagnoses offline. Only the leased Orders scheduler can requeue, and
only the existing API worker can upload or attach. No new order or QA permit.
"""
from copy import deepcopy
from datetime import datetime
import json
import logging
import os
import re
import tempfile

import auto_editions as editions
import auto_editions_runtime as runtime
import prodigi_api_artwork as api
import prodigi_browser as browser
import prodigi_full_qa as full
import prodigi_preparation as prep
import prodigi_submission as submission
import orders_api_artwork as worker
from recovery_companion import CONTROL, STATE

# Historical failures only, for recovery of already blocked drafts.
COLOUR = 'Before supplier upload: The JPG has no embedded colour profile; a verified colour policy is required.'
INVALID = 'Before supplier upload: The JPG colour profile is invalid; a verified colour policy is required.'
EMPTY = 'Supplier original repeatedly differs from the archived JPG; automatic writes stopped.'
LABELS = {COLOUR: 'Missing embedded ICC', INVALID: 'Invalid embedded ICC', EMPTY: 'Empty supplier original'}


def same_empty_failure(job, sent, now):
    # A passive supplier status poll advances updated_at every ten minutes.
    # The original failure time survives that poll. A fresh signed observation
    # still has to match the current database row before AND after remote reads.
    if (job.get('stage')!='Checking supplier original'
            or 'Empty supplier original' not in job.get('evidence', [])
            or not job.get('observed_failure')):
        return False
    try:
        failed=datetime.fromisoformat(job['observed_failure']).timestamp()
        if not 0 <= now-failed <= 86400:
            return False
        if sent.get('observed_failure'):
            return sent['observed_failure']==job['observed_failure']
        # Older signed diagnoses only carried the DB timestamp. Accept only
        # the original failure write, never a later operator retry.
        return abs(datetime.fromisoformat(sent['updated']).timestamp()-failed)<=5
    except (KeyError, ValueError, TypeError, OverflowError):
        return False


def observations(state, now):
    checks = []
    for watch in state['watches'].values():
        job = watch.get('latest', {})
        sent = watch.get('sent') or {}
        if (watch.get('lane') == 'orders' and watch.get('incident') and watch.get('seen') == now
                and not watch.get('held') and job.get('state') == 'failed'
                and watch.get('diagnosis_checked') == watch['incident']
                and watch.get('online')
                and all(job.get(k) == sent.get(k) for k in ('id', 'stage', 'state', 'evidence'))
                and ((watch.get('sent_at', 0) >= now - 3600 and job.get('updated') == sent.get('updated'))
                     or (watch.get('sent_at', 0) >= now - 86400 and same_empty_failure(job, sent, now)))
                and set(job['evidence']).intersection(LABELS.values())):
            checks.append(dict(unit=job['id'], observed=job['updated'], incident=watch['incident'],
                               labels=job['evidence'], failure_at=job.get('observed_failure')))
    return checks[:32]


def empty_read(details, output):
    return (details.get('reason') == 'declared_size' and details.get('http_status') == 200
            and details.get('content_type') == 'image/jpeg' and details.get('declared_bytes') == 0
            and details.get('actual_bytes') is None and details.get('expected_bytes') == output['bytes']
            and details.get('expected_sha256') == output['sha256'])


def eligible(value, result, auth):
    fail = value.get('last_failure') or {}
    receipt = value.get('api_artwork') or {}
    snap = value.get('snapshot') or {}
    output = snap.get('output') or {}
    identity = snap.get('identity') or {}
    scope = value.get('initial_artwork_permission') or {}
    product = value.get('product_browser') or {}
    aid = value.get('allocation_id')
    if (value.get('status') != 'Needs review' or not fail.get('at')
            or fail.get('stage') != 'api.artwork' or fail.get('code') != 'api.artwork.ValueError'
            or fail.get('message') != value.get('message') or value.get('message') not in LABELS
            or value.get('browser_requested') is not True or (product and product.get('verified') is not True)
            or any(k in value for k in ('submission','submission_intent','write_intent','browser','dashboard_qa',
                'unit_split','merge_pending','consolidation_binding','document_write_intent','document_browser',
                'upload_recovery','manual_required','closed_order','certificate_url','signin_wait','psd_recovery'))
            or value.get('hidden') or not value.get('order_id') or not value.get('item_id')
            or not auth.get('enabled') or str(auth.get('actor')) != value.get('requester')
            or scope.get('actor') != value['requester'] or not auth.get('changed_at')
            or auth['changed_at'] != scope.get('changed_at') or scope.get('job_id') != snap.get('job_id')
            or scope.get('identity_hash') != prep.digest(identity) or scope.get('allocation_id') != aid
            or type(aid) is not int or aid != snap.get('allocation_id') or aid != identity.get('allocation_id')
            or snap.get('source_kind') or snap.get('draft_preparation') is not True
            or prep.digest(snap) != value.get('fingerprint') or editions.fingerprint(identity) != snap.get('job_id')
            or output.get('identity') != identity or output.get('archive_status') != 'TEST'
            or result.get('output') != output or result.get('retained') is not True
            or result.get('test_only') is not True or result.get('print_ready') is not False
            or result.get('dimensions') != snap.get('dimensions')
            or result.get('sha256') != output.get('sha256') or not re.fullmatch('[0-9a-f]{64}',output.get('sha256',''))
            or not 0 < output.get('bytes',0) <= 128 * 1024**2):
        return False
    if value['message'] in (COLOUR, INVALID):
        # Historical pre-upload failures can resume only before any API intent.
        return not set(receipt) - {'retry_at','recoveries','edit_window_recovery_policy'}
    reads = receipt.get('readback_history') or []
    mismatch = receipt.get('original_read_mismatch') or {}
    return (receipt.get('phase') == 'ingest_intent' and receipt.get('policy') == api.POLICY
            and receipt.get('attempts') == 0 and receipt.get('target_assets') == []
            and all(receipt.get(k) == value[k] for k in ('order_id','item_id'))
            and receipt.get('source_sha256') == output['sha256']
            and re.fullmatch(api.UUID, receipt.get('asset_id','')) is not None
            and not any(k in receipt for k in ('patch_at','verified_at','prior_ingest_record',
                                              'business_conflict','browser_fallback','item_update_rejected'))
            and not value.get('reset_authorisation') and not value.get('reset_generation')
            and len(reads) >= 3 and mismatch.get('observations') == len(reads)
            and empty_read(mismatch.get('last_read',{}),output)
            and all(h.get('kind') == 'original' and h.get('outcome') == 'empty'
                    and empty_read(h,output) for h in reads)
            and (datetime.fromisoformat(reads[-1]['at']) - datetime.fromisoformat(reads[0]['at'])).total_seconds() >= 120)


def candidates(q):
    from order_completion import completion_sql
    from product_upload_mapping_hold import held
    from worker_health import control
    q.execute("""SELECT s.value->'artwork_checks' AS checks, a.value AS auth
        FROM app_settings s JOIN app_settings a ON a.key=%s AND a.value->'enabled'='true'::jsonb
        JOIN app_settings r ON r.key=%s AND r.value->'enabled'='true'::jsonb
        WHERE s.key=%s AND s.updated_at>now()-interval '100 seconds' AND s.value->'enabled'='true'::jsonb
        AND NOT EXISTS(SELECT 1 FROM app_settings WHERE key=%s AND value IS DISTINCT FROM 'true'::jsonb)
        FOR SHARE OF a,r""", (submission.SETTING,worker.SETTING,STATE,CONTROL))
    state = q.fetchone() or {}
    if not state.get('checks') or control(q)['paused']:
        return
    checks = {prep.PREFIX+c['unit']: c for c in state['checks']}
    q.execute("""SELECT p.key,p.value,p.updated_at,j.result FROM app_settings p
        JOIN edition_orders e ON p.key='prodigi_prepare:'||e.id::text
        JOIN auto_edition_jobs j ON j.id=p.value#>>'{snapshot,job_id}' AND j.status='Ready'
        JOIN shopify_orders o ON o.shopify_order_id IN (e.shopify_order_id,
            split_part(e.shopify_order_id,'/',-1),'gid://shopify/Order/'||split_part(e.shopify_order_id,'/',-1))
        JOIN product_psd_mappings m ON m.shopify_product_gid=e.shopify_product_gid
        WHERE p.key=ANY(%s) AND p.value->>'status'='Needs review'
        AND p.value->>'message'=ANY(%s) AND p.updated_at>now()-interval '1 hour'
        AND p.value->>'allocation_id'=e.id::text AND e.status='assigned'
        AND e.allocation_valid AND e.identity_enforced AND e.invalidated_at IS NULL
        AND to_jsonb(e)->>'cancelled_at' IS NULL AND coalesce(to_jsonb(e)->>'duplicate_allocation_warning','false')='false'
        AND m.dropbox_file_id=p.value#>>'{snapshot,identity,source,file_id}'
        AND e.shopify_product_gid=p.value#>>'{snapshot,identity,source,product_gid}'
        AND j.payload->'identity'=p.value#>'{snapshot,identity}'
        AND lower(o.financial_status)='paid' AND (""" + completion_sql('o') + """) IS NULL
        AND lower(coalesce(to_jsonb(o)->>'fulfillment_status','unfulfilled'))='unfulfilled'
        AND NOT EXISTS (SELECT 1 FROM prodigi_dispatch_rows d WHERE d.row_id='edition-order|'||e.id::text
            AND (to_jsonb(d)->>'submitted_at' IS NOT NULL OR d.prodigi_status IS NOT NULL))
        AND NOT EXISTS (SELECT 1 FROM app_settings s WHERE s.key='prodigi_submit_order:'||(p.value->>'order_id')
            OR (s.key='inbox_companion_order:'||split_part(e.shopify_order_id,'/',-1) AND s.value->>'blocking'='true')
            OR (s.key='orders_api_artwork_lease:'||(p.value->>'order_id') AND (s.value->>'until')::timestamptz>now())
            OR (s.key LIKE 'prodigi_prepare:%%' AND s.key<>p.key AND s.value->>'order_id'=p.value->>'order_id'
                AND (s.value ? 'submission' OR s.value->>'item_id'=p.value->>'item_id'
                     OR s.value->>'status'='Checking dashboard QA')))
        ORDER BY p.updated_at FOR SHARE OF e,o,m,j""", (list(checks),list(LABELS)))
    rows = q.fetchall()
    for row in rows:
        check, v = checks[row['key']], row['value']
        if (row['updated_at'] != datetime.fromisoformat(check['observed'])
                or (check.get('failure_at') and check['failure_at'] != (v.get('last_failure') or {}).get('at'))
                or LABELS[v['message']] not in check['labels']
                or not eligible(v,row['result'],state['auth'])):
            continue
        source = v['snapshot']['identity']['source']
        if not held(q,source['product_gid'],source['file_id']):
            yield v,row['result'],check['incident']


def verified_placements(value, order, item, provider):
    """Accept only independently saved sibling artwork on the same blank draft."""
    before = value['api_artwork']['before']
    if item.get('assets') != [] or not api.unchanged(before, order):
        raise ValueError('Supplier draft or target changed.')
    if api.placements(before) == api.placements(order):
        return []
    # Keep the target in this comparison, including its original sizing.
    baseline = browser.business(before, '')
    with prep.connect() as conn, conn.cursor() as q:
        checked, siblings = browser.verified_sibling_baseline(
            q, dict(value, browser=dict(before=baseline)), order, item['id'], provider, prep.resolve)
    if not siblings or api.placements(checked) != api.placements(order):
        raise ValueError('Supplier artwork changed outside verified sibling saves.')
    return siblings


def prepare(original, incident):
    from prodigi_initial_artwork import current_permission
    from prodigi_artwork import fetch
    value = deepcopy(original)
    provider = api.Adapter()
    snap, order, item = api.guard(value,provider,prep.resolve)
    if (not current_permission(value,snap) or order.get('status') != 'draft'
            or order.get('issues') or item.get('quantity') != 1
            or any(h.get(k) == 'submitted' for h in order.get('statusHistory') or []
                   for k in ('status','stage','fromStatus','toStatus'))):
        raise ValueError('Unchanged, unsubmitted owner draft required.')
    api.authorised(value,snap,order,item)
    job, _ = runtime.job_for(value['allocation_id'])
    if (job['id'] != snap['job_id'] or job['identity'] != snap['identity'] or job.get('production')
            or job['number'] != snap['number'] or job['total'] != snap['total']):
        raise ValueError('Approved allocation changed.')
    record = 'orders_artwork_history:' + str(value['allocation_id']) + ':' + incident
    with tempfile.TemporaryDirectory(prefix='orders-artwork-') as folder:
        path = fetch(snap,folder)
        if editions.file_hash(path) != snap['output']['sha256'] or path.stat().st_size != snap['output']['bytes']:
            raise ValueError('Archived bytes changed.')
        if value['message'] in (COLOUR, INVALID):
            value.pop('api_artwork',None)  # Scheduler backoff only, never an upload intent.
            action = 'archived_original_requeued'
        else:
            receipt = value['api_artwork']
            siblings = verified_placements(value, order, item, provider)
            try:
                api.verify_asset(provider,receipt['asset_id'],snap)
            except browser.OriginalMismatch as error:
                if not empty_read(error.read_diagnostics,snap['output']):
                    raise
                # Preserve the exact original business baseline and empty target.
                # One new unique upload name, with the complete old journal archived.
                value['api_artwork'] = dict(policy=api.POLICY,phase='prepared',attempts=0,
                    order_id=value['order_id'],item_id=value['item_id'],target_assets=[],
                    before=receipt['before'],source_sha256=snap['output']['sha256'],
                    name='SC-API-'+str(value['allocation_id'])+'-'+incident,
                    prior_ingest_record=record)
                action = 'empty_original_reingest_queued'
            else:
                receipt['retry_at'] = prep.now()
                action = 'original_now_readable'
            value['api_artwork']['empty_recovery_placements'] = api.placements(order)
            if siblings:
                value['api_artwork']['verified_siblings'] = siblings
    value.pop('last_failure')
    value.update(status='API artwork waiting', message='Archived artwork checked. Waiting for supplier verification and full QA.')
    value.setdefault('history',[]).append(dict(event=action,at=prep.now(),archive=record))
    return value, record


def enabled():
    return (prep.enabled() and runtime.enabled() and full.live_enabled()
            and os.getenv('SPORTS_CAVE_ORDERS_AUTO_JPG','true').lower() == 'true')


def reserve_read(incident):
    # Bound expensive checks per signed incident and avoid starving other cases.
    with prep.connect() as conn, conn.cursor() as q:
        q.execute("""INSERT INTO app_settings AS a(key,value,updated_at)
            VALUES(%s,'{"attempt":1}'::jsonb,now()) ON CONFLICT(key) DO UPDATE
            SET value=jsonb_build_object('attempt',(a.value->>'attempt')::int+1),updated_at=now()
            WHERE a.updated_at<now()-interval '2 minutes' AND (a.value->>'attempt')::int<3
            AND NOT a.value ? 'held' RETURNING key""",('orders_artwork_read:'+incident,))
        return bool(q.fetchone())


def recover(actor):
    if not enabled():
        return False
    prep.require_user(actor)
    with prep.connect() as conn, conn.cursor() as q:
        pending = list(candidates(q))
    for original, result, incident in pending:
        if not reserve_read(incident):
            continue
        try:
            value, record = prepare(original,incident)
        except api.ReadUnavailable:
            raise  # The scheduler honours its own backoff and the per-incident limit.
        except (ValueError, KeyError, TypeError, PermissionError) as error:
            with prep.connect() as conn, conn.cursor() as q:
                q.execute("""UPDATE app_settings SET value=value||'{"held":true}'::jsonb,updated_at=now()
                    WHERE key=%s""", ('orders_artwork_read:'+incident,))
            logging.getLogger(__name__).warning('Artwork recovery held kind=%s',type(error).__name__)
            continue
        # No database locks across remote reads. Recheck the observation, pause,
        # mapping, original job, lease and submission fence in one transaction.
        with prep.connect() as conn, conn.cursor() as q:
            for lock in (submission.LOCK,prep.LOCK,browser.LOCK,worker.LOCK):
                q.execute('SELECT pg_advisory_xact_lock(%s)',(lock,))
            if not enabled() or (original,result,incident) not in candidates(q):
                return False
            q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())',
                      (record,json.dumps(original)))
            if not prep.save(q,value,expected=original):
                raise prep.PreparationChanged('Draft changed during repair.')
        return True
    return False
