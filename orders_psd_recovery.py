"""Resume dashboard QA after a revision-only change to approved artwork.

The signed companion identifies candidates. Only a retained, identical numbered
file can replace a stale local reference. Supplier calls here are reads only.
"""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import os
import re

import auto_editions as ae
import auto_editions_runtime as runtime
import prodigi_api_artwork as artwork
import prodigi_dashboard_qa as qa
import prodigi_full_qa as full
import prodigi_preparation as prep
from orders_auto_jpg import SOURCE_CHANGED_MESSAGE
from prodigi_client import ReadUnavailable
from recovery_companion import CONTROL, STATE


def eligible(value):
    failure = value.get('last_failure') or {}
    api = value.get('api_artwork') or {}
    browser = value.get('browser') or {}
    product = value.get('product_browser') or {}
    old = value.get('snapshot') or {}
    sha = (old.get('output') or {}).get('sha256')
    return (value.get('status') == 'Needs review' and value.get('message') == SOURCE_CHANGED_MESSAGE
            and failure.get('at') and failure.get('code') == 'dashboard_qa.VerificationError'
            and failure.get('stage') == 'dashboard_qa' and failure.get('message') == SOURCE_CHANGED_MESSAGE
            and 'submission' not in value and not any(value.get(k) for k in (
                'dashboard_qa','merge_pending','unit_split','consolidation_binding',
                'document_browser','document_write_intent','certificate_url','hidden','closed_order',
                'manual_required','upload_retry_pending','upload_recovery','submission_intent'))
            and (value.get('signin_wait') or {}).get('state') != 'waiting'
            and set(value.get('checks') or {}) <= {'product_option','frame','size','edition_number'}
            and (not product or product.get('verified') is True)
            and type(value.get('allocation_id')) is int
            and old.get('allocation_id') == value['allocation_id'] and prep.digest(old) == value.get('fingerprint')
            and re.fullmatch('[a-f0-9]{64}', sha or '') and value.get('write_intent') is True
            and api.get('policy') == artwork.POLICY and api.get('phase') == 'verified'
            and api.get('asset_id') and api['asset_id'] == browser.get('original_asset_id')
            and api.get('source_sha256') == browser.get('original_sha256') == sha
            and all(value.get(k) and value[k] == api.get(k) for k in ('order_id','item_id'))
            and all(browser.get(k) is True for k in ('api_artwork','verified','full_image_fit_verified',
                                                      'supplier_original_bytes_verified')))


def same_master(old, job):
    before, after = old['identity'], job['identity']
    source, current = before['source'], after['source']
    # The existing approved layout may have been re-prepared. Every other
    # identity field (including export geometry and production policy) is pinned.
    return (ae.fingerprint(before) == old['job_id'] and ae.fingerprint(after) == job['id']
            and source['revision'] != current['revision']
            and ae.source_identity(source['product_gid'], dict(id=source['file_id'],
                rev=source['revision'], content_hash=source['content_hash'])) == source
            and dict(source, revision=current['revision']) == current
            and dict(before, source=current, preparation=after['preparation']) == after
            and job['number'] == old['number'] and job['total'] == old['total'])


def identical(old, fresh, job_id):
    return (same_master(old, dict(fresh, id=job_id)) and fresh['job_id'] == job_id == ae.fingerprint(fresh['identity'])
            and fresh['output']['sha256'] == old['output']['sha256']
            and prep.same_source(dict(old, identity=fresh['identity'], job_id=job_id,
                                      output=fresh['output']), fresh))


def candidates(q):
    from order_completion import completion_sql
    from orders_completed_guard import ledger_sql
    from product_upload_mapping_hold import held
    from worker_health import control
    from prodigi_submission import SETTING
    from prodigi_numbered_hold import PREFIX
    # The poll timestamp must match the journal version exactly. Never scan
    # historical failures or use a stale monitor after pause or disconnect.
    q.execute("""SELECT s.value->'psd_checks' AS checks FROM app_settings s
        JOIN app_settings a ON a.key=%s AND a.value->'enabled'='true'::jsonb
        WHERE s.key=%s AND s.updated_at>now()-interval '100 seconds'
          AND s.value->'enabled'='true'::jsonb
          AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key=%s AND value IS DISTINCT FROM 'true'::jsonb)
        FOR SHARE OF a""", (SETTING, STATE, CONTROL))
    checks = (q.fetchone() or {}).get('checks')
    if not checks:
        return
    observed = {prep.PREFIX + c['unit']: datetime.fromisoformat(c['observed']) for c in checks[:32]}
    q.execute("""SELECT p.key,p.value,p.updated_at,b.source,b.preparation_hash
        FROM app_settings p JOIN edition_orders e ON e.id=(p.value->>'allocation_id')::bigint
        JOIN auto_edition_onboarding b ON b.product_gid=e.shopify_product_gid
        JOIN product_psd_mappings m ON m.shopify_product_gid=b.product_gid AND m.dropbox_file_id=b.file_id
        JOIN shopify_orders o ON o.shopify_order_id IN (e.shopify_order_id,
            split_part(e.shopify_order_id,'/',-1),'gid://shopify/Order/'||split_part(e.shopify_order_id,'/',-1))
        WHERE p.key=ANY(%s) AND p.key='prodigi_prepare:'||e.id::text
          AND p.value->>'status'='Needs review' AND p.value->>'message'=%s
          AND e.status='assigned' AND e.allocation_valid AND e.identity_enforced AND e.invalidated_at IS NULL
          AND to_jsonb(e)->>'cancelled_at' IS NULL
          AND COALESCE(to_jsonb(e)->>'duplicate_allocation_warning','') IN ('','false')
          AND (""" + completion_sql('o') + """) IS NULL
          AND lower(coalesce(to_jsonb(o)->>'fulfillment_status','')) NOT IN ('fulfilled','complete','completed')
          AND b.status='Cloud Ready' AND b.source->>'file_id'=b.file_id
          AND b.source->>'product_gid'=b.product_gid AND b.preparation_hash IS NOT NULL
          AND b.source->>'revision'<>p.value#>>'{snapshot,identity,source,revision}'
          AND coalesce(b.replacement->>'manual_required','false')='false'
          AND coalesce(b.replacement->>'stage','Complete')='Complete'
          AND coalesce(b.reset_cancellation->>'stage','') NOT IN ('Cancelling','Confirmed')
          AND (SELECT count(*) FROM product_psd_mappings x WHERE
              x.dropbox_file_id=m.dropbox_file_id OR x.shopify_product_gid=m.shopify_product_gid)=1
          AND NOT EXISTS (SELECT 1 FROM auto_edition_jobs j
              WHERE j.id=p.value#>>'{psd_recovery,job_id}' AND j.status IN ('Queued','Generating')
              AND j.status=p.value#>>'{psd_recovery,state}'
              AND b.preparation_hash=p.value#>>'{psd_recovery,target}'
              AND (p.value#>>'{psd_recovery,started_at}')::timestamptz>now()-interval '30 minutes')
          AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key='prodigi_submit_order:'||(p.value->>'order_id'))
          AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key='inbox_companion_order:'||
              split_part(e.shopify_order_id,'/',-1) AND value->>'blocking'='true')
          AND NOT EXISTS (SELECT 1 FROM prodigi_dispatch_rows d WHERE d.row_id='edition-order|'||e.id::text
              AND (""" + ledger_sql() + """ OR to_jsonb(d)->>'submitted_at' IS NOT NULL))
        ORDER BY p.updated_at FOR SHARE OF b,e,m,o""", (list(observed), SOURCE_CHANGED_MESSAGE))
    rows = q.fetchall()
    if not rows or control(q)['paused']:
        return
    for row in rows:
        value, source = row['value'], row['source']
        if row['updated_at'] != observed[row['key']] or not eligible(value):
            continue
        progress = value.get('psd_recovery') or {}
        if (progress.get('failure_at') != value['last_failure']['at']
                or progress.get('target') != row['preparation_hash']):
            progress = dict(failure_at=value['last_failure']['at'], target=row['preparation_hash'],
                            started_at=prep.now())
        if progress.get('reason') or progress.get('next_at','') > prep.now():
            continue
        if held(q, source['product_gid'], source['file_id']):
            continue
        q.execute('SELECT value FROM app_settings WHERE key=%s', (PREFIX+prep.digest(value['order_id'])[:24],))
        yield value, progress, source, (q.fetchone() or {}).get('value')


def supplier(value, provider, hold):
    from prodigi_numbered_hold import belongs, history
    order = provider.order(value['order_id'])
    before = value['api_artwork']['before']
    if (len(order['items']) != 1 or not artwork.unchanged(before, order)
            or order['status'] != before['status']
            or any(event.get(k) == 'submitted' for event in order.get('statusHistory') or []
                   for k in ('status','toStatus','fromStatus','stage'))):
        raise ValueError('Draft changed')
    # Imported, pre-submission pause windows need a separate secured hold.
    if order['status'] != 'draft' and not (hold and hold.get('phase') == 'secured'
            and not hold.get('emergency') and belongs(order, hold) and hold.get('history') == history(order)):
        raise ValueError('Unverified pause')
    # The saved supplier URL and item must be pinned even before generation.
    item = prep.validate_order(order, value['snapshot'], value['order_id'], value['item_id'])
    assets = item.get('assets') or []
    if len(assets) != 1 or not assets[0].get('url') or prep.digest(assets[0]['url']) != value.get('url_hash'):
        raise ValueError('Saved artwork changed')
    return item


def advance(original, progress, source, hold, actor):
    from inbox_companion import submission_guard
    from requests.exceptions import RequestException
    value = deepcopy(original)
    old = value['snapshot']
    progress = dict(progress)
    progress.pop('next_at', None)
    value['psd_recovery'] = progress
    reason = 'source'
    try:
        submission_guard(value)
        _, jobs = runtime.stores()
        job_id = progress.get('job_id')
        if not job_id:
            job, _ = runtime.job_for(value['allocation_id'])
            if (not same_master(old, job) or job['identity']['source'] != source
                    or job['identity']['preparation'] != progress['target']):
                raise ValueError('Source identity changed')
            reason = 'supplier'
            supplier(value, prep.Client(), hold)
            reason = 'jpg'
            record = jobs.enqueue(job, str(actor['id']))
            progress['job_id'] = job_id = job['id']
        else:
            reason = 'jpg'
            record = jobs.read(job_id)
        if record['status'] in ('Queued','Generating'):
            if datetime.now(timezone.utc)-datetime.fromisoformat(progress['started_at']) > timedelta(minutes=30):
                reason = 'timeout'
                raise ValueError('Worker timed out')
            if progress.get('state') == record['status']:
                return original
            progress.update(state=record['status'])
            runtime.start_worker()
            return value
        if record['status'] != 'Ready':
            raise ValueError('JPG blocked')
        if progress.get('state') not in ('Verifying','Retry'):
            progress.update(state='Verifying')
            return value
        reason = 'snapshot'
        fresh = prep.resolve(value['allocation_id'])
        if (not identical(old, fresh, job_id) or fresh['identity']['source'] != source
                or fresh['identity']['preparation'] != progress['target']):
            raise ValueError('Artwork or allocation changed')
        reason = 'supplier'
        provider = prep.Client()
        item = supplier(value, provider, hold)
        if artwork.verify_saved(provider, item, value['api_artwork'], fresh) is not True:
            raise ValueError('Unverified supplier file')
        reason = 'quality'
        # Rebuild the quality proof for the new archived job. Never carry
        # forward a pass recorded against a different layout or archive.
        artwork.ensure_quality(value, fresh, provider)
        value.setdefault('history', []).append(dict(event='identical_artwork_recovered', at=prep.now(),
            previous_job=old['job_id'], job_id=job_id, previous_fingerprint=value['fingerprint'],
            previous_source=old['identity']['source'], sha256=fresh['output']['sha256']))
        value.update(checks={}, snapshot=fresh, fingerprint=prep.digest(fresh), status=qa.WAITING,
                     message='Repaired PSD and saved original verified. Waiting for dashboard QA.')
        value.pop('last_failure')
        value.pop('psd_recovery')
        return value
    except (ReadUnavailable, TimeoutError, RequestException) as error:
        failures = progress.get('failures', 0)+1
        if failures < 3:
            delay = max(30*failures, getattr(error, 'retry_after', 0) or 0)
            progress.update(state='Retry', failures=failures,
                            next_at=(datetime.now(timezone.utc)+timedelta(seconds=delay)).isoformat())
            return dict(original, psd_recovery=progress)
        reason = 'read'
    except (ValueError, KeyError, TypeError, PermissionError):
        pass
    progress.update(state='Blocked', reason=reason)
    return dict(original, psd_recovery=progress)


def recover(actor):
    from prodigi_submission import LOCK as submission_lock
    from prodigi_browser import LOCK as browser_lock
    if not (prep.enabled() and runtime.enabled() and full.live_enabled()
            and os.getenv('SPORTS_CAVE_ORDERS_AUTO_JPG','true').lower() == 'true'):
        return False
    prep.require_user(actor)
    with prep.connect() as conn, conn.cursor() as q:
        selection = next(candidates(q), None)
    if not selection:
        return False
    original, progress, source, hold = selection
    result = advance(*selection, actor)
    if result is original:
        return False
    # No database locks across provider/Dropbox I/O. Fence against a pause,
    # reset, manual repair, changed mapping or concurrent submission.
    with prep.connect() as conn, conn.cursor() as q:
        for lock in (submission_lock, prep.LOCK, browser_lock):
            q.execute('SELECT pg_advisory_xact_lock(%s)', (lock,))
        if not any(v == original and s == source and p['target'] == progress['target'] and h == hold
                   for v, p, s, h in candidates(q)):
            return False
        return prep.save(q, result, expected=original)
