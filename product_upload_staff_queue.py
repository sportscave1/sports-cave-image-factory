"""Durable staff requests, restricted to the paired desktop and exact artwork."""
import hashlib
import json
import logging
import re
import secrets
from time import monotonic
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from threading import BoundedSemaphore
from copy import deepcopy
from database_read_pool import display_capable, display_connection
from product_upload_live_refresh import queue_revision
from product_upload_staff_mapping import SoldOutReview

LABELS = ('Waiting for desktop companion', 'Preparing the original PSD', 'Generating mockups',
          'Saving WebPs to Dropbox', 'Opening the ChatGPT project',
          'ChatGPT submitted · waiting for live publication and PSD mapping',
          'Published and PSD mapped', 'Needs attention')
PERCENT = (0, 12, 34, 62, 83, 93, 100, 0)
LOG = logging.getLogger(__name__)
CONTROL_KEY = 'product_upload_queue_enabled'
POLL_KEY = 'product_upload_queue_last_poll'
# Claims are short and serial. Orders/design activity must not consume every
# admission slot before the upload queue can authenticate and claim its next job.
_UPLOAD_POLL_SLOTS = BoundedSemaphore(1)
STALL_MINUTES = 30
CANCELLED = 'Cancelled by user.'
MAPPING_RESUME = 'Verified publication · waiting to resume PSD mapping'
ROOM_READY = 'Living Room recovered · 8/8 WebPs verified · ready to resume Shopify'
APPROVAL_WAIT = 'Approval needed · open See chat to review the Shopify changes. This upload will keep checking automatically.'
CHAT_KEY = 'staff_upload_chat:'
CANCEL_KEY = 'staff_upload_cancel:'
CHAT_URL = re.compile(r'https://chatgpt\.com/g/g-p-6a387a17627081918e1700ec2783a12b(?:-sc-mockups-uploads)?/c/[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}')


def _lock_upload_queue(cur):
    # Upload claims/pause/restarts serialize with each other, independently of
    # Design/Ads transactions that also use the shared desktop heartbeat row.
    cur.execute("SELECT pg_advisory_xact_lock(hashtext('product-upload-queue-claims-v1'))")


def chat_url(value):
    return value if isinstance(value, str) and CHAT_URL.fullmatch(value) else ''


def _add_chat_links(cur, jobs):
    if not jobs:
        return
    cur.execute('SELECT key,value FROM app_settings WHERE key=ANY(%s)',
                ([prefix + job['dispatch_id'] for job in jobs for prefix in (CHAT_KEY, CANCEL_KEY)],))
    receipts = {row['key']: row['value'] for row in cur.fetchall()}
    for job in jobs:
        stopped = receipts.get(CANCEL_KEY + job['dispatch_id'])
        if isinstance(stopped, dict) and stopped.get('id') == job['id'] and job['stage'] != 6:
            stage, updated = job['stage'], job['updated_at']
            job.update(stopped)
            job['updated_at'] = updated
            job['restartable'] = stage == 7
        job['chat_url'] = chat_url(receipts.get(CHAT_KEY + job['dispatch_id']))


def cancellation_requested(cur, attempt):
    cur.execute('SELECT 1 FROM app_settings WHERE key=%s', (CANCEL_KEY + str(attempt),))
    return bool(cur.fetchone())


def _remember_chat(job, value):
    address = chat_url(value)
    if not address:
        return
    attempt = str(job['id'])
    with connect() as conn, conn.cursor() as cur:
        # Bind the link to the delivery attempt. A late browser report must not
        # attach an old conversation to a restarted or cancelled upload.
        cur.execute('''INSERT INTO app_settings(key,value,updated_at)
            SELECT %s,%s::jsonb,now() FROM product_upload_staff_jobs
            WHERE COALESCE(dispatch_id,id)=%s AND worker_actor=%s AND stage BETWEEN 4 AND 5
            ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()
            WHERE app_settings.value IS DISTINCT FROM EXCLUDED.value''',
                    (CHAT_KEY + attempt, json.dumps(address), job['id'], job['worker_actor']))


def _cancel_checkpoint(token, key):
    """Fast authenticated stop check, independent of provider work and claims."""
    key = UUID(str(key))
    from companion_read_connection import read_connection
    with read_connection(connect) as conn, conn.cursor() as cur:
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton AND token_hash=%s', (digest(token),))
        if not cur.fetchone():
            raise PermissionError('Pair this Edge profile in Companion → Companion Queues.')
        cur.execute('''SELECT stage FROM product_upload_staff_jobs
            WHERE dispatch_id=%s OR (dispatch_id IS NULL AND id=%s)''', (key, key))
        row = cur.fetchone()
        stopped = cancellation_requested(cur, key)
    return {'stop': {'id': str(key)}} if not row or row['stage'] == 7 or stopped else {}


@display_capable
def connect():
    from product_upload_api import connect as upload_connect
    return upload_connect()


def enqueue(user, source, title, sport, *, ad_country=None, start=False):
    if ad_country is not None:
        import design_publish_ad as ad
        sport, ad_country = ad.check_request(user, sport, ad_country)
    from design_review_validation import final_psd
    if not final_psd(source) or not source.get('id') or not source.get('rev'):
        raise ValueError('Choose a current PSD from Design Studio Review.')
    resume = start and can_control_queues(user)
    replaced = False
    with connect() as conn, conn.cursor() as cur:
        # Serialize explicit replacement with desktop claims and queue controls.
        _lock_upload_queue(cur)
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',
                    ('staff-upload:' + source['id'] + ':' + source['rev'],))
        cur.execute('''INSERT INTO product_upload_staff_jobs(id,source_id,source_rev,title,sport)
            VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT(source_id,source_rev) DO NOTHING RETURNING *''',
                    (uuid4(), source['id'], source['rev'], title, sport))
        job = cur.fetchone()
        if not job:
            cur.execute('SELECT * FROM product_upload_staff_jobs WHERE source_id=%s AND source_rev=%s',
                        (source['id'], source['rev']))
            job = cur.fetchone()
            intake = None
            # Intake -> job is also the mapping worker's lock order.
            if job['stage'] != 0 and job['intake_id']:
                cur.execute('SELECT data FROM product_upload_intakes WHERE id=%s FOR UPDATE', (job['intake_id'],))
                intake = cur.fetchone()
            cur.execute('SELECT * FROM product_upload_staff_jobs WHERE id=%s FOR UPDATE', (job['id'],))
            job = cur.fetchone()
            if job['stage'] != 0:
                job = _reset_attempt(cur, job, intake)
                replaced = True
        key = job['id']
        if resume and job['stage'] < 6:
            cur.execute('''INSERT INTO app_settings(key,value,updated_at) VALUES(%s,'true'::jsonb,now())
                ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()''', (CONTROL_KEY,))
        cur.execute('''INSERT INTO product_upload_staff_requests(requester,job_id)
            VALUES (%s,%s) ON CONFLICT DO NOTHING''', (user['id'], key))
        if ad_country is not None:
            ad.enqueue(cur, key, user['id'], sport, ad_country)
    if replaced and job['intake_id']:
        from product_upload_jobs import JOBS
        JOBS.begin_staff_attempt(str(job['intake_id']), job['worker_actor'],
                                 str(job['dispatch_id']), full=True)
    LOG.info('staff_upload_queued job=%s dispatch=%s replaced=%s',
             job['id'], job.get('dispatch_id') or job['id'], replaced)
    # A committed request must not leave the header showing a cached completion.
    _HEADER_DISPLAYS.invalidate_matching(lambda _: True)
    return key


def list_jobs(actor=None, *, display_only=False):
    from design_publish_ad import PREFIX, public as ad_public
    from companion_read_connection import read_connection
    with (read_connection(connect) if display_only else connect()) as conn, conn.cursor() as cur:
        if actor is None:
            cur.execute('''SELECT * FROM (SELECT * FROM product_upload_staff_jobs
                ORDER BY (stage BETWEEN 1 AND 5) DESC, (stage = 0) DESC,
                    updated_at DESC LIMIT 20) recent
                ORDER BY (stage BETWEEN 1 AND 5) DESC, (stage = 0) DESC,
                    (stage = 6) DESC, updated_at DESC LIMIT 20''')
        else:
            cur.execute('''SELECT * FROM (SELECT j.* FROM product_upload_staff_requests r
                JOIN product_upload_staff_jobs j ON j.id=r.job_id WHERE r.requester=%s
                ORDER BY (j.stage BETWEEN 1 AND 5) DESC, (j.stage = 0) DESC,
                j.updated_at DESC LIMIT 20) recent
                ORDER BY (stage BETWEEN 1 AND 5) DESC, (stage = 0) DESC,
                (stage = 6) DESC, updated_at DESC LIMIT 20''', (actor,))
        rows = cur.fetchall()
        # Status remains truthful even when the desktop is disconnected.
        for row in rows:
            if not display_only and 1 <= row['stage'] <= 3 and row['updated_at'] < datetime.now(timezone.utc) - timedelta(minutes=STALL_MINUTES):
                cur.execute('''UPDATE product_upload_staff_jobs SET stage=7,
                    message=%s,updated_at=now() WHERE id=%s AND stage BETWEEN 1 AND 5
                    AND updated_at=%s RETURNING *''',
                    ('No verified progress for 30 minutes. Review the upload and ChatGPT conversation, then explicitly restart or cancel.', row['id'], row['updated_at']))
                stopped = cur.fetchone()
                if stopped:
                    row.update(stopped)
        project = display_job if display_only else public
        jobs = [project(row) for row in rows]
        _add_chat_links(cur, jobs)
        if jobs:
            cur.execute('SELECT value FROM app_settings WHERE key=ANY(%s)',
                        ([PREFIX + job['id'] for job in jobs],))
            ads = {row['value']['upload']: ad_public(row['value']) for row in cur.fetchall()}
            for job in jobs:
                if job['id'] in ads:
                    job['ad'] = ads[job['id']]
            # Upload order must not change while a completed upload's ad waits
            # for Meta. The independent Ads panel owns that unfinished work.
        cur.execute('''SELECT
            (SELECT seen_at FROM product_upload_desktop WHERE singleton) AS seen_at,
            (SELECT updated_at FROM app_settings WHERE key=%s) AS polled_at,
            (SELECT value FROM app_settings WHERE key=%s) AS enabled''', (POLL_KEY, CONTROL_KEY))
        status = cur.fetchone()
        enabled = status['enabled'] is not False
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=95)
    online = bool(status['seen_at'] and status['seen_at'] > cutoff)
    polling = bool(status['polled_at'] and status['polled_at'] > cutoff)
    for job in jobs:
        if job['stage'] == 0:
            job['label'] = ('Queue paused' if not enabled else
                            'Queued · waiting for upload slot' if polling else
                            'Upload connection retrying automatically' if online else LABELS[0])
    return dict(jobs=jobs, online=online, upload_polling=polling,
                upload_report_at=status['polled_at'].timestamp() if status['polled_at'] else None)


def public(row):
    stage = row['stage']
    label, percent = LABELS[stage], PERCENT[stage]
    if stage == 5 and (' · one room at a time' in row['message'] or
                       row['message'].startswith(('Three rooms saved ·', 'Three rooms generated ·'))):
        label = row['message']
    if stage == 5 and row['storefront']:
        label, percent = 'Shopify published · Upload Companion handling PSD', 96
    if str(row.get('source_rev', '')).startswith('media:'):
        if stage == 6:
            label = 'Product images updated'
        elif stage == 5 and label in (LABELS[5], 'Shopify published · Upload Companion handling PSD'):
            label = 'Verifying the existing product gallery'
    cancelled = stage == 7 and row['message'].startswith(CANCELLED)
    stalled = 1 <= stage <= 5 and row['updated_at'] < datetime.now(timezone.utc) - timedelta(minutes=10)
    detail = row['message']
    checkpoint = None
    placement = False
    if stage == 5:
        from product_upload_room_stages import LABELS as rooms
        for number, room in enumerate(rooms, 1):
            placement = detail == f'{room} · Companion preparing empty frame and Photoshop placement'
            if placement or detail == f'ChatGPT · {room} · one room at a time':
                checkpoint = number
                break
        if detail.startswith(('Three rooms generated ·', 'Three rooms saved ·')):
            checkpoint = 4
    if stage == 5 and row['message'] == APPROVAL_WAIT:
        label, stalled = 'Approval needed · see chat', False
    elif stage == 7 and detail == ROOM_READY:
        label, percent = '8/8 images verified · ready for Shopify', 95
    elif stage == 7 and detail == SoldOutReview.message:
        label, percent = 'Sold out · review PSD mapping', 96
    elif cancelled:
        label = 'Cancelled'
    elif stage == 5 and ('manual review' in detail.lower() or 'Check Companion for empty frame' in detail):
        label, stalled = 'Needs review · check Companion', False
    elif stalled and stage == 5 and row['storefront'] and detail.startswith('Shopify published · waiting for Edition Ops'):
        label = 'Shopify live · Edition Ops sync delayed'
        detail = 'Waiting for Edition Ops to register this listing before mapping the PSD. Do not republish.'
    elif stalled and placement:
        label = f'Needs attention · {room} stalled'
        detail = (f'Room {checkpoint}/3 · No verified empty-frame placement for at least 10 minutes. '
                  'Check the existing chat and Photoshop receipt. Do not resend.')
    elif stalled and checkpoint in (1, 2, 3):
        label = f'{checkpoint}/3 {room} · open chat'
        detail = (f'{room} has no verified update for 10 minutes. Open the existing chat in Edge, '
                  'scroll to the latest response and leave it visible while Companion checks. Do not resend.')
    elif stalled:
        label = ('Needs attention · Waiting for verified progress' if stage == 5
                 else 'Needs attention · upload stalled')
    return dict(id=str(row['id']), dispatch_id=str(row.get('dispatch_id') or row['id']), title=row['title'], stage=stage, label=label,
                chat_url=chat_url(row.get('chat_url')),
                percent=percent, detail=detail, storefront=row['storefront'],
                checkpoint=checkpoint, placement_stalled=stalled and placement,
                room_ready=stage == 7 and detail == ROOM_READY,
                manual=label == 'Needs review · check Companion' or (stage == 7 and detail in (ROOM_READY, SoldOutReview.message)),
                updated_at=row['updated_at'].isoformat(), restartable=stage == 7,
                cancellable=stage != 6 and not cancelled, cancelled=cancelled, stalled=stalled,
                shopify_resumable=bool(stage == 7 and row.get('intake_id') and 'SHOPIFY' in row['message'].upper()))


def display_job(row):
    """Describe the durable upload checkpoint without changing worker or recovery decisions."""
    job = public(row)
    stage, detail = job['stage'], job['detail']
    phase = ('queued', 'prepare', 'generate', 'save', 'handoff', 'verify', 'complete', 'error')[stage]
    label = job['label']
    if job['cancelled']:
        phase = 'cancelled'
    elif detail == APPROVAL_WAIT and stage == 5:
        phase = 'approval'
    elif job['manual']:
        phase = 'review'
    elif job['stalled']:
        phase = 'stalled'
    elif stage in (1, 2, 3):
        # Ready marks the end of one local operation, never the entire upload.
        count = re.search(r' · (\d+) of (\d+)$', detail)
        if detail == 'Ready' or detail.startswith('Ready · '):
            label = {1: 'PSD ready · awaiting mockups', 2: 'Mockups ready · awaiting save',
                     3: 'Dropbox save complete · preparing handoff'}[stage]
        elif count:
            label = f"{label} · {count[1]}/{count[2]}"
        elif detail == 'Waiting to start':
            label = {1: 'PSD preparation queued', 2: 'Mockups queued', 3: 'Dropbox save queued'}[stage]
        elif detail.startswith(('Retrying PSD', 'Waiting for renderer', 'Waiting for source preparation')):
            label = detail
    elif stage == 4 and detail.startswith('ChatGPT handoff unconfirmed'):
        phase, label = 'review', 'Handoff unconfirmed · check chat'
    elif stage == 5:
        if detail.startswith('Could not verify publication'):
            phase, label = 'retry', 'Verification failed · retrying'
        elif detail.startswith('The current room prompt needs attention'):
            phase, label = 'review', 'Room handoff · check chat'
        elif detail.startswith('Waiting for the returned room image'):
            phase, label = 'room', 'Waiting for room image'
        elif detail.startswith('Waiting for the current room'):
            phase, label = 'save', 'Waiting for room save'
        elif detail.startswith('Photoshop placement verified'):
            phase, label = 'placement', 'Placement verified · next frame'
        elif job['storefront'] or detail.startswith('Resuming verified publication'):
            phase, label = 'mapping', 'Mapping original PSD'
            if detail.startswith('Shopify published · waiting for Edition Ops'):
                phase, label = 'sync', 'Shopify live · syncing Edition Ops'
            elif detail.startswith('Shopify published · waiting for the complete Dropbox'):
                phase, label = 'files', 'Shopify live · checking WebPs'
            elif detail and not detail.startswith(('Shopify published · companion is mapping', 'Resuming verified publication')):
                phase, label = 'retry', 'PSD mapping · retrying'
        elif job['checkpoint'] in (1, 2, 3):
            from product_upload_room_stages import LABELS as rooms
            n = job['checkpoint']
            placing = 'Companion preparing empty frame' in detail
            phase = 'placement' if placing else 'room'
            label = f"{n}/3 {rooms[n-1]} · " + ('Companion placement' if placing else 'ChatGPT')
        elif job['checkpoint'] == 4:
            phase, label = 'shopify', '3/3 rooms · Shopify handoff'
        elif detail.startswith('ChatGPT resumed'):
            label = 'Verifying Shopify upload'
        elif label == LABELS[5]:
            label = 'ChatGPT accepted · awaiting checkpoint'
    elif stage == 7:
        if detail.startswith('ChatGPT reported an upload failure:'):
            label = 'ChatGPT stopped · ' + detail.split(':', 1)[1].strip()[:42]
        elif 'Shopify' in detail:
            label = 'Shopify · needs attention'
    return dict(job, label=label, phase=phase)


def cancel(key, user, expected, attempt=None, *, _deleting=False):
    """Commit the stop receipt before waiting for any in-flight provider locks."""
    key = UUID(str(key))
    if not isinstance(expected, str) or not expected:
        raise ValueError('Refresh the upload status before cancelling.')
    from os_accounts import can_delete_files
    administrator = can_control_queues(user) or (_deleting and can_delete_files(user))
    with connect() as conn, conn.cursor() as cur:
        cur.execute('''SELECT j.* FROM product_upload_staff_jobs j WHERE j.id=%s AND
            (%s OR EXISTS(SELECT 1 FROM product_upload_staff_requests r
                          WHERE r.job_id=j.id AND r.requester=%s))''', (key, administrator, user['id']))
        job = cur.fetchone()
        if not job:
            raise PermissionError('This upload is unavailable to this account.')
        dispatch = str(job.get('dispatch_id') or job['id'])
        if job['stage'] == 7 and job['message'].startswith(CANCELLED) and (not attempt or attempt == dispatch):
            result = public(job)
            _add_chat_links(cur, [result])
            return result
        changed = dispatch != attempt if attempt else job['updated_at'] != datetime.fromisoformat(expected)
        if job['stage'] == 6 or changed:
            raise ValueError('This upload changed or already completed. Refresh its status.')
        result = public(dict(job, stage=7, updated_at=datetime.now(timezone.utc),
            message=CANCELLED + ' Automatic processing stopped; completed files and listings are retained.'))
        # The receipt is independent of intake and job row locks. It is also the
        # fence checked by workers before further progress or provider steps.
        cur.execute('''INSERT INTO app_settings(key,value,updated_at)
            SELECT %s,%s::jsonb,now() FROM product_upload_staff_jobs
            WHERE id=%s AND COALESCE(dispatch_id,id)=%s AND stage<>6
            ON CONFLICT(key) DO NOTHING''', (CANCEL_KEY + dispatch, json.dumps(result), key, dispatch))
        cur.execute('SELECT value FROM app_settings WHERE key=%s', (CANCEL_KEY + dispatch,))
        saved = cur.fetchone()
        if not saved:
            raise ValueError('This upload changed or already completed. Refresh its status.')
        result = dict(saved['value'])
        _add_chat_links(cur, [result])
        result['restartable'] = False
    if job['intake_id']:
        from product_upload_jobs import JOBS
        JOBS.cancel(str(job['intake_id']), job['worker_actor'], attempt=dispatch)
    try:
        result = dict(_finish_cancel(key, user, expected, dispatch, _deleting=_deleting),
                      chat_url=result.get('chat_url', ''))
    except ValueError:
        # An explicit restart can retire this attempt after the stop committed.
        # Its replacement has a different key and is never cancelled here.
        LOG.info('staff_upload_cancel_attempt_retired job=%s', key)
    except Exception as error:
        # The stop is already durable. A cleanup connection failure must not
        # report a rejected cancellation or delay the browser's stop signal.
        LOG.warning('staff_upload_cancel_cleanup_deferred job=%s error_type=%s', key, type(error).__name__)
    _HEADER_DISPLAYS.invalidate_matching(lambda _: True)
    from companion_display import invalidate
    invalidate()
    return result


def _finish_cancel(key, user, expected, attempt=None, *, _deleting=False):
    key = UUID(str(key))
    if not isinstance(expected, str) or not expected:
        raise ValueError('Refresh the upload status before cancelling.')
    from os_accounts import can_delete_files
    administrator = can_control_queues(user) or (_deleting and can_delete_files(user))
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout = '100ms'")
        _lock_upload_queue(cur)
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        cur.execute('SELECT intake_id FROM product_upload_staff_jobs WHERE id=%s', (key,))
        selected = cur.fetchone()
        if not selected:
            raise ValueError('This upload is unavailable. Refresh its status.')
        intake = None
        if selected['intake_id']:
            cur.execute('SELECT data FROM product_upload_intakes WHERE id=%s FOR UPDATE', (selected['intake_id'],))
            intake = cur.fetchone()
        cur.execute('''SELECT j.* FROM product_upload_staff_jobs j WHERE j.id=%s AND
            (%s OR EXISTS(SELECT 1 FROM product_upload_staff_requests r
                          WHERE r.job_id=j.id AND r.requester=%s)) FOR UPDATE''',
                    (key, administrator, user['id']))
        job = cur.fetchone()
        if not job:
            raise PermissionError('This upload is unavailable to this account.')
        if job['stage'] == 7 and job['message'].startswith(CANCELLED):
            return public(job)
        changed = (str(job.get('dispatch_id') or job['id']) != attempt if attempt
                   else job['updated_at'] != datetime.fromisoformat(expected))
        if job['stage'] == 6 or changed:
            raise ValueError('This upload changed or already completed. Refresh its status.')
        if intake:
            data = dict(intake['data'])
            data['staff_upload_cancelled'] = str(job.get('dispatch_id') or job['id'])
            cur.execute('UPDATE product_upload_intakes SET data=%s::jsonb,updated_at=now() WHERE id=%s',
                        (json.dumps(data), job['intake_id']))
        cur.execute('''UPDATE product_upload_staff_jobs SET stage=7,message=%s,updated_at=now()
            WHERE id=%s RETURNING *''', (CANCELLED + ' Automatic processing stopped; completed files and listings are retained.', key))
        result = public(cur.fetchone())
    LOG.info('staff_upload_cancelled job=%s dispatch=%s previous_stage=%s',
             job['id'], job.get('dispatch_id') or job['id'], job['stage'])
    return result


def cancel_for_deletion(source, user):
    """A recoverable Review deletion also stops pending uploads of this file."""
    from os_accounts import can_delete_files
    if not can_delete_files(user):
        raise PermissionError('Your account does not have permission to delete Dropbox files.')
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM product_upload_staff_jobs WHERE source_id=%s AND stage<>6',
                    (source['id'],))
        jobs = cur.fetchall()
    for job in jobs:
        cancel(job['id'], user, job['updated_at'].isoformat(),
               str(job.get('dispatch_id') or job['id']), _deleting=True)


def delivery(row):
    """Existing installed companions see a new job ID only after an explicit reset."""
    return dict(row, id=row.get('dispatch_id') or row['id']) if row else None


def restart(key, user, expected, *, recovery=False):
    """Resume a reconciled handoff or mapping conflict; otherwise restart preparation."""
    key = UUID(str(key))
    if not isinstance(expected, str) or not expected:
        raise ValueError('Refresh the upload status before restarting.')
    administrator = can_control_queues(user)
    # Provider reads must not hold the desktop claim lock. Recheck the exact
    # job and package below before accepting this read-only recovery evidence.
    with connect() as conn, conn.cursor() as cur:
        cur.execute('''SELECT j.* FROM product_upload_staff_jobs j WHERE j.id=%s AND
            (%s OR EXISTS(SELECT 1 FROM product_upload_staff_requests r
                          WHERE r.job_id=j.id AND r.requester=%s))''',
                    (key, administrator, user['id']))
        before = cur.fetchone()
    if not before:
        raise PermissionError('This upload is unavailable to this account.')
    if before['stage'] != 7 or before['updated_at'] != datetime.fromisoformat(expected):
        raise ValueError('This upload changed or is no longer failed. Refresh its status.')
    if before['message'] == ROOM_READY:
        raise ValueError('All eight files are saved. Use Resume Shopify to keep these rooms.')
    reconciled = None
    if before['message'] in ('ChatGPT reported an upload failure: DROPBOX',
                             'ChatGPT reported an upload failure: SHOPIFY',
                             'ChatGPT reported an upload failure: GENERATION'):
        from product_upload_staff_mapping import reconciled_version
        reconciled = reconciled_version(connect, delivery(before))
    with connect() as conn, conn.cursor() as cur:
        # Match claim locking and intake -> job ordering used by mapping.
        _lock_upload_queue(cur)
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        cur.execute('SELECT intake_id FROM product_upload_staff_jobs WHERE id=%s', (key,))
        selected = cur.fetchone()
        if not selected:
            raise ValueError('This upload is unavailable. Refresh its status.')
        intake = None
        if selected['intake_id']:
            cur.execute('SELECT * FROM product_upload_intakes WHERE id=%s FOR UPDATE', (selected['intake_id'],))
            intake = cur.fetchone()
        cur.execute('''SELECT j.* FROM product_upload_staff_jobs j WHERE j.id=%s AND
            (%s OR EXISTS(SELECT 1 FROM product_upload_staff_requests r
                          WHERE r.job_id=j.id AND r.requester=%s)) FOR UPDATE''',
                    (key, administrator, user['id']))
        job = cur.fetchone()
        if not job:
            raise PermissionError('This upload is unavailable to this account.')
        if job['stage'] != 7 or job['updated_at'] != datetime.fromisoformat(expected):
            raise ValueError('This upload changed or is no longer failed. Refresh its status.')
        if recovery and (not administrator or not _enabled(cur) or job['message'].startswith(CANCELLED)
                         or cancellation_requested(cur, job.get('dispatch_id') or key)):
            raise ValueError('Recovery stopped by an operator.')
        if reconciled and (not intake or job['intake_id'] != before['intake_id']
                           or job['worker_actor'] != before['worker_actor']
                           or job.get('dispatch_id') != before.get('dispatch_id')):
            raise ValueError('The upload assignment changed during recovery. Refresh its status.')
        sold_out_review = job['message'] == SoldOutReview.message
        if intake and (reconciled or sold_out_review or job['message'].startswith('Destination conflict:')):
            data = dict(intake['data'])
            saved = data.get('staff_mapping') or {}
            dispatch = str(job.get('dispatch_id') or job['id'])
            same_package = (saved.get('job') == dispatch
                    and saved.get('source') == data.get('source')
                    and saved.get('source', {}).get('id') == job['source_id']
                    and queue_revision(data) == job['source_rev'])
            if reconciled and (not same_package or saved.get('version') != reconciled
                               or saved.get('mode') != intake.get('mode')):
                raise ValueError('The upload package changed during recovery. Refresh its status.')
            if same_package and (reconciled or saved.get('verified')):
                # The regular mapping worker rechecks the complete package;
                # restart is never itself a publication or mapping receipt.
                if reconciled:
                    saved['verified'] = False
                data['staff_mapping_resume'] = dispatch
                cur.execute('UPDATE product_upload_intakes SET data=%s::jsonb,updated_at=now() WHERE id=%s',
                            (json.dumps(data), job['intake_id']))
                cur.execute('''UPDATE product_upload_staff_jobs SET stage=0,message=%s,updated_at=now()
                    WHERE id=%s RETURNING *''', (MAPPING_RESUME, key))
                return public(cur.fetchone())
        if sold_out_review:
            raise ValueError('The verified PSD package changed. Review Edition Ops before continuing.')
        if recovery:
            raise ValueError('A verified same-package resume is required.')
        result = public(_reset_attempt(cur, job, intake))
    _HEADER_DISPLAYS.invalidate_matching(lambda _: True)
    return result


def _reset_attempt(cur, job, intake):
    """Retire the delivery token; retain product identity and audit receipts."""
    # Design Review can enqueue the same PSD again without going through
    # restart(). Never retire a verified package from that second entry point.
    if job['stage'] == 7 and job['message'] == ROOM_READY:
        raise ValueError('All eight files are saved. Use Resume Shopify in Uploads to keep the recovered rooms.')
    attempt = uuid4()
    if intake:
        data = dict(intake['data'])
        data.pop('staff_upload_cancelled', None)
        history = list(data.get('staff_upload_restarts') or [])
        cur.execute('SELECT value FROM app_settings WHERE key=%s',
                    (CHAT_KEY + str(job.get('dispatch_id') or job['id']),))
        old_chat = cur.fetchone()
        history.append(dict(previous_dispatch=str(job.get('dispatch_id') or job['id']),
                            reason=job['message'], at=datetime.now(timezone.utc).isoformat(),
                            chat_url=chat_url(old_chat['value']) if old_chat else '',
                            retired_outputs=deepcopy(dict(mockup_saves=data.get('mockup_saves'),
                                output=(data.get('upload_operation') or {}).get('output')))))
        data['staff_upload_restarts'] = history[-20:]
        data['staff_upload_attempt'] = str(attempt)
        data['staff_full_restart'] = str(attempt)
        from product_upload_source import invalidate
        invalidate({'data': data})
        # A user-started retry is a fresh three-room attempt. Archive prior
        # receipts above and reserve a new numbered destination through the
        # existing export flow. Never delete or overwrite earlier saved files.
        data.pop('mockup_saves', None)
        data.pop('server_artwork', None)
        data.update(state='Uploaded', reason='')
        data['design_review'] = dict(decision='approved', at=datetime.now(timezone.utc).isoformat())
        task = (data.get('upload_operation') or {}).get('sync_map') or {}
        if task.get('staff_job') == str(job.get('dispatch_id') or job['id']):
            task['staff_job'] = str(attempt)
            task.pop('lease', None)
            task.pop('lease_until', None)
        # Keep source, product identity and completed PSD mapping; the previous
        # output package is audit history only, never a new handoff source.
        data.pop('staff_mapping', None)
        cur.execute('UPDATE product_upload_intakes SET data=%s::jsonb,updated_at=now() WHERE id=%s',
                    (json.dumps(data), job['intake_id']))
    cur.execute('''UPDATE product_upload_staff_jobs SET stage=0,dispatch_id=%s,
        message='Restart queued · waiting to start',storefront='',created_at=now(),updated_at=now() WHERE id=%s RETURNING *''', (attempt, job['id']))
    return cur.fetchone()


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def pair(user):
    token = secrets.token_urlsafe(32)
    with connect() as conn, conn.cursor() as cur:
        cur.execute('''INSERT INTO product_upload_desktop(singleton,actor_id,token_hash)
            VALUES (true,%s,%s) ON CONFLICT(singleton) DO UPDATE SET token_hash=EXCLUDED.token_hash,
            actor_id=EXCLUDED.actor_id, seen_at=NULL
            WHERE product_upload_desktop.actor_id=EXCLUDED.actor_id RETURNING singleton''', (user['id'], digest(token)))
        if not cur.fetchone():
            raise ValueError('The desktop is already paired to another administrator.')
    return token


def _enabled(cur):
    cur.execute('SELECT value FROM app_settings WHERE key=%s', (CONTROL_KEY,))
    row = cur.fetchone()
    return row is None or row['value'] is not False


def settings(enabled=None):
    """Persist new-upload starts; never interrupt an already claimed upload."""
    with (connect() if enabled is not None else display_connection(connect)) as conn, conn.cursor() as cur:
        if enabled is not None:
            # Match desktop_tick without locking another queue's heartbeat.
            _lock_upload_queue(cur)
            cur.execute('''INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
                ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()''',
                (CONTROL_KEY, 'true' if enabled else 'false'))
        return dict(enabled=_enabled(cur))


def desktop_online():
    """Read only the heartbeat; displaying designs must not load/reconcile uploads."""
    from companion_read_connection import read_connection
    with read_connection(connect) as conn, conn.cursor() as cur:
        cur.execute("SELECT seen_at > now()-interval '95 seconds' AS online FROM product_upload_desktop WHERE singleton")
        row = cur.fetchone()
    return bool(row and row['online'])


def header_queue_status(*, include_ads=True, edition_context=None):
    from companion_header import enrich_queues
    with display_connection(connect) as conn, conn.cursor() as cur:
        cur.execute('''SELECT
            (SELECT count(*) FROM morning_design_jobs WHERE stage=0) AS design_waiting,
            (SELECT enabled FROM morning_design_control WHERE singleton) AS design_enabled,
            (SELECT count(*) FROM product_upload_staff_jobs WHERE stage=0
                AND NOT EXISTS(SELECT 1 FROM app_settings WHERE key=%s || COALESCE(dispatch_id,id)::text)) AS upload_waiting,
            (SELECT value FROM app_settings WHERE key='seo-sales:status') AS seo_status,
            (SELECT value FROM app_settings WHERE key=%s) AS upload_enabled''', (CANCEL_KEY, CONTROL_KEY))
        row = cur.fetchone()
    if edition_context is None:
        from auto_editions_header import snapshot
        editions = snapshot(connect)
    else:
        editions = edition_context()
    queues = {
        'seo': __import__('seo_sales_queue').header(row.get('seo_status')),
        'orders': __import__('orders_companion_header').snapshot(connect, editions=editions),
        'design': dict(waiting=row['design_waiting'], enabled=bool(row['design_enabled'])),
        'upload': dict(waiting=row['upload_waiting'], enabled=row['upload_enabled'] is not False),
    }
    if edition_context is None:
        queues['editions'] = editions
    return enrich_queues(queues) if include_ads else enrich_queues(queues, include_ads=False)


def can_control_queues(user):
    import os_accounts
    return os_accounts.is_admin(user) and os_accounts.can_access_page(user, 'Upload Companion')


def desktop_tick(token, *, room_recovery=False):
    from companion_poll_transaction import connection, authenticate_and_touch
    with connection(connect, slots=_UPLOAD_POLL_SLOTS) as conn, conn.cursor() as cur:
        # Always authenticate; pace the heartbeat and skip its row when another
        # queue owns it. A heartbeat collision must not prevent an upload poll.
        device = authenticate_and_touch(cur, digest(token))
    if not device:
        raise PermissionError('Pair this Edge profile in Companion → Companion Queues.')
    # Release the shared heartbeat before doing any claim or job bookkeeping.
    # Keep one admitted database transaction at a time for this queue.
    with connection(connect, slots=_UPLOAD_POLL_SLOTS) as conn, conn.cursor() as cur:
        _lock_upload_queue(cur)
        cur.execute('''UPDATE product_upload_staff_jobs SET stage=7,message=%s,updated_at=now()
            WHERE (stage BETWEEN 1 AND 5 OR stage=0) AND EXISTS(SELECT 1 FROM app_settings
            WHERE key=%s || COALESCE(dispatch_id,id)::text)''',
                    (CANCELLED + ' Automatic processing stopped; completed files and listings are retained.', CANCEL_KEY))
        # Capability telemetry only. Never grant access or advance a room from this field.
        poll = {'room_recovery': 1} if room_recovery else True
        cur.execute('''INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
            ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()''',
                    (POLL_KEY, json.dumps(poll)))
        cur.execute('SELECT * FROM product_upload_staff_jobs WHERE stage BETWEEN 1 AND 5')
        job = cur.fetchone()
        if not job and _enabled(cur):
            cur.execute('''UPDATE product_upload_staff_jobs SET stage=1,worker_actor=%s,updated_at=now()
                WHERE id=(SELECT id FROM product_upload_staff_jobs WHERE stage=0 ORDER BY created_at,id LIMIT 1)
                RETURNING *''', (device['actor_id'],))
            job = cur.fetchone()
            if job and job['message'] == MAPPING_RESUME:
                cur.execute('SELECT data FROM product_upload_intakes WHERE id=%s', (job['intake_id'],))
                intake = cur.fetchone()
                if not intake or intake['data'].get('staff_mapping_resume') != str(job.get('dispatch_id') or job['id']):
                    raise ValueError('The saved PSD mapping resume receipt changed.')
                cur.execute('''UPDATE product_upload_staff_jobs SET stage=5,
                    message='Resuming verified publication · mapping the original PSD'
                    WHERE id=%s RETURNING *''', (job['id'],))
                job = cur.fetchone()
    return delivery(job)


def worker_job(key, actor):
    with display_connection(connect) as conn, conn.cursor() as cur:
        cur.execute('''SELECT j.* FROM product_upload_staff_jobs j
            JOIN product_upload_desktop d ON d.actor_id=j.worker_actor
            WHERE COALESCE(j.dispatch_id,j.id)=%s AND j.worker_actor=%s AND j.stage BETWEEN 1 AND 5
            AND NOT EXISTS(SELECT 1 FROM app_settings WHERE key=%s || COALESCE(j.dispatch_id,j.id)::text)''', (UUID(key), actor, CANCEL_KEY))
        return delivery(cur.fetchone())


def advance(key, actor, stage, message='', *, intake=None, storefront='', allowed=None):
    if stage < 1 or stage > 7:
        raise ValueError('Unknown desktop job stage.')
    with connect() as conn, conn.cursor() as cur:
        cur.execute('''UPDATE product_upload_staff_jobs SET stage=%s, message=%s, storefront=%s,
            intake_id=COALESCE(intake_id,%s),updated_at=now()
            WHERE COALESCE(dispatch_id,id)=%s AND worker_actor=%s AND stage BETWEEN 1 AND 5 AND stage<=%s
            AND (stage<>%s OR message<>%s OR storefront<>%s OR (intake_id IS NULL AND %s::uuid IS NOT NULL))
            AND (%s::smallint[] IS NULL OR stage=ANY(%s::smallint[]))
            AND NOT EXISTS(SELECT 1 FROM app_settings WHERE key=%s || COALESCE(dispatch_id,id)::text)
            RETURNING id''',
            (stage, message[:1600], storefront, intake, key, actor, stage, stage, message[:1600], storefront, intake,
             allowed, allowed, CANCEL_KEY))
        changed = cur.fetchone() is not None
    if changed:
        _HEADER_DISPLAYS.invalidate_matching(lambda _: True)


def verify(job):
    """Read confirmed Edition Ops and Shopify state. A submitted prompt is never a success receipt."""
    from pathlib import PurePosixPath
    from product_upload_identity import tag
    from product_upload_intake import Intakes
    from product_upload_mapping import read_edition, tags
    from product_upload_services import Dropbox
    from psd_directory import ROOT
    from psd_mapping_store import STORE
    from shopify_sync import fetch_product_by_shopify_id, shopify_gid

    key = str(job['intake_id'])
    intake = Intakes(connect).read(key, job['worker_actor'])
    if not intake:
        return
    if intake['data'].get('staff_mapping'):
        from product_upload_staff_mapping import run

        def progress(message, storefront):
            advance(job['id'], job['worker_actor'], 5, message, storefront=storefront, allowed=[5])
        try:
            storefront = run(connect, job, intake, progress)
        except SoldOutReview as error:
            advance(job['id'], job['worker_actor'], 7, str(error), storefront=error.storefront, allowed=[5])
            return
        except (ValueError, PermissionError) as error:
            advance(job['id'], job['worker_actor'], 7, str(error), storefront=job['storefront'], allowed=[5])
            return
        if storefront:
            message = ('Product images updated · original PSD retained' if intake['data'].get('live_media_update')
                       else 'Original PSD mapped · handed to Auto Editions')
            advance(job['id'], job['worker_actor'], 6, message,
                    storefront=storefront, allowed=[5])
        return
    with connect() as conn, conn.cursor() as cur:
        cur.execute('''SELECT shopify_product_gid FROM product_psd_mappings
                       WHERE dropbox_file_id=%s''', (job['source_id'],))
        matches = cur.fetchall()
    if len(matches) != 1:
        return
    pid = matches[0]['shopify_product_gid']
    mapping = STORE.read_one(pid)
    if (not mapping or not mapping['verified'] or mapping['dropbox_file_id'] != job['source_id'] or
            PurePosixPath(mapping['path']).parent != PurePosixPath(ROOT)):
        return
    if not read_edition(connect, pid):
        return
    product = fetch_product_by_shopify_id(pid)
    data = intake['data']
    target = (data.get('metadata') or {}).get('shopify_product_id')
    correlated = tag(key) in tags(product) and (not target or shopify_gid('Product', target) == pid)
    if not correlated or product['shopify_product_id'] != pid or product['status'] != 'ACTIVE':
        return
    if not product.get('online_store_url'):
        return
    master = Dropbox().metadata_if_present(job['source_id'])
    if (master and master.get('path_display') == mapping['path'] and
            master.get('content_hash') == data['source'].get('content_hash')):
        advance(job['id'], job['worker_actor'], 6, storefront=product['online_store_url'], allowed=[5])


from display_snapshot import Snapshots
_HEADER_DISPLAYS = Snapshots(workers=2, ttl=2, retry=3, max_age=120, limit=32, byte_limit=8_000_000)


# Keep these checkpoints independent of the sequential upload, design
# and orders reads. No database work on the request thread.
_AD_DISPLAYS = Snapshots(workers=1, ttl=4, retry=3, max_age=120, limit=16)
_EDITION_DISPLAYS = Snapshots(workers=1, ttl=3, retry=3, max_age=60, limit=16)


def _header_read(name, loader, *args, **kwargs):
    started = monotonic()
    try:
        return loader(*args, **kwargs)
    finally:
        elapsed = monotonic() - started
        if elapsed >= 2:
            LOG.warning('slow_header_read section=%s seconds=%.2f', name, elapsed)


def _header_display(user):
    from workspace_display_cache import user_scope
    admin = can_control_queues(user)
    scope = user_scope(user)
    def read_editions():
        from auto_editions_header import snapshot as edition_status
        return _EDITION_DISPLAYS.read(scope, lambda: _header_read('editions', edition_status, connect))
    def load():
        result = _header_read('uploads', list_jobs, None if admin else user['id'], display_only=True)
        if admin:
            # Give Orders the same fresh PSD progress without serialising a second database read.
            result['queues'] = _header_read('other_queues', header_queue_status, include_ads=False,
                                            edition_context=lambda: read_editions()['value'])
        return result
    if admin:
        from companion_header import ads_status
        editions = read_editions()
        ads = _AD_DISPLAYS.read(scope, lambda: _header_read('ads', ads_status))
    snapshot = _HEADER_DISPLAYS.read((scope, admin), load)
    result = {**(snapshot['value'] or {}), 'display_state': snapshot['state'],
              'checked_at': snapshot['checked_at']}
    if admin:
        result['editions_display_state'] = editions['state']
        result['editions_checked_at'] = editions['checked_at']
        if editions['value'] is not None:
            result.setdefault('queues', {})['editions'] = editions['value']
        result['ads_display_state'] = ads['state']
        if ads['value'] is not None:
            result.setdefault('queues', {})['ads'] = ads['value']
    return result


def requested_status(user, key):
    """Read the exact durable receipt, including jobs outside the header's latest 20."""
    key = UUID(str(key))
    admin = can_control_queues(user)
    from companion_read_connection import read_connection
    with read_connection(connect) as conn, conn.cursor() as cur:
        cur.execute("""SELECT j.* FROM product_upload_staff_jobs j WHERE j.id=%s
            AND (%s OR EXISTS(SELECT 1 FROM product_upload_staff_requests r
                WHERE r.job_id=j.id AND r.requester=%s))""", (key, admin, user['id']))
        row = cur.fetchone()
        if not row:
            raise PermissionError('This upload request is unavailable to this account.')
        cur.execute("SELECT seen_at > now()-interval '95 seconds' AS online FROM product_upload_desktop WHERE singleton")
        device = cur.fetchone()
        enabled = _enabled(cur)
        job = display_job(row)
        _add_chat_links(cur, [job])
    return dict(job=job, online=bool(device and device['online']), enabled=enabled)


async def status_route(request):
    from files_upload_api import _request_user
    from product_upload_api import HEADERS, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        user = await run_in_threadpool(_request_user, request, required_page='Design Studio')
        if request.query_params.get('display') == '1':
            result = _header_display(user)
            requested = request.query_params.get('job_id')
            if requested:
                receipt = await run_in_threadpool(requested_status, user, requested)
                prior = next((job for job in result.get('jobs', []) if job['id'] == receipt['job']['id']), {})
                result['jobs'] = [dict(prior, **receipt['job']), *(job for job in result.get('jobs', []) if job['id'] != receipt['job']['id'])]
                result['online'] = receipt['online']
                result['display_state'] = 'ready'
                queues = result.setdefault('queues', {})
                upload = dict(queues.get('upload') or {}, enabled=receipt['enabled'], display=True)
                # A direct receipt can arrive before the cached queue counts.
                # Omit unknown counts rather than manufacturing a zero.
                upload.setdefault('waiting', None)
                queues['upload'] = upload
            from companion_status_payload import response
            return response(result, user, request, HEADERS)
        result = await run_in_threadpool(list_jobs, None if can_control_queues(user) else user['id'])
        if can_control_queues(user):
            result['queues'] = await run_in_threadpool(header_queue_status)
        return JSONResponse(result, headers=HEADERS)
    except Exception as error:
        return failure(error)


async def queue_control_route(request):
    from files_upload_api import _request_user, _same_origin
    from morning_design_queue import settings as design_settings
    from product_upload_api import HEADERS, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        if not request.headers.get('origin') or not _same_origin(request):
            raise PermissionError('Request origin rejected.')
        user = await run_in_threadpool(_request_user, request, required_page='Upload Companion')
        if not can_control_queues(user):
            raise PermissionError('An administrator must control the companion queues.')
        body = await request.json()
        if (not isinstance(body, dict) or body.get('queue') not in ('design', 'upload', 'ads')
                or not isinstance(body.get('enabled'), bool)):
            raise ValueError('Choose a companion queue and Play or Pause.')
        from design_publish_ad import settings as ad_settings
        update = {'design': design_settings, 'upload': settings, 'ads': ad_settings}[body['queue']]
        control = await run_in_threadpool(update, body['enabled'])
        from workspace_display_cache import user_scope
        _HEADER_DISPLAYS.invalidate((user_scope(user), True))
        if body['queue'] == 'ads':
            _AD_DISPLAYS.invalidate_matching(lambda _: True)
        return JSONResponse({'enabled': control['enabled']}, headers=HEADERS)
    except Exception as error:
        return failure(error)


async def restart_route(request):
    from files_upload_api import _request_user, _same_origin
    from product_upload_api import HEADERS, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        if not request.headers.get('origin') or not _same_origin(request):
            raise PermissionError('Request origin rejected.')
        user = await run_in_threadpool(_request_user, request, required_page='Design Studio')
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('Choose a failed upload to restart.')
        if request.url.path.endswith('/shopify-resume'):
            from product_upload_shopify_transfer import resume as action
        else:
            action = cancel if request.url.path.endswith('/cancel') else restart
        args = (body.get('id'), user, body.get('updated_at'))
        result = await run_in_threadpool(action, *args, **({'attempt': body.get('dispatch_id')} if action is cancel else {}))
        return JSONResponse({'job': result}, headers=HEADERS)
    except Exception as error:
        return failure(error)


async def pair_route(request):
    from product_upload_api import HEADERS, actor, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        user = await actor(request, write=True)
        if not can_control_queues(user):
            raise PermissionError('An administrator must pair the desktop.')
        return JSONResponse({'token': await run_in_threadpool(pair, user)}, headers=HEADERS)
    except Exception as error:
        return failure(error)


def tick(token, event):
    if event.get('control') in ('room-offer', 'room-prepare', 'room-receipt'):
        from product_upload_room_resume import recover
        return recover(token, event)
    if event.get('control') == 'cancel':
        return _cancel_checkpoint(token, event.get('id'))
    job = desktop_tick(token, room_recovery=event.get('room_recovery') == 1)
    stop = {}
    try:
        reported = UUID(str(event.get('id')))
    except ValueError:
        reported = None
    if reported:
        with connect() as conn, conn.cursor() as cur:
            cur.execute('''SELECT stage FROM product_upload_staff_jobs
                WHERE COALESCE(dispatch_id,id)=%s''', (reported,))
            previous = cur.fetchone()
        if not previous or previous['stage'] == 7:
            stop = {'stop': {'id': str(reported)}}
    if not job:
        return stop
    key, actor, stage = job['id'], job['worker_actor'], job['stage']
    if str(key) == event.get('id') and stage >= 4:
        _remember_chat(job, event.get('chat_url'))
        state = event.get('state')
        if stage == 4 and state == 'submitted':
            advance(key, actor, 5, allowed=[4])
            stage = 5
        elif stage == 4 and state == 'uncertain':
            # Browser acknowledgement can be lost while ChatGPT publishes. A
            # package-specific ready tag is positive evidence, never a resend.
            from product_upload_staff_mapping import publication_ready
            try:
                if publication_ready(connect, job):
                    advance(key, actor, 5, allowed=[4])
                    stage = 5
            except Exception:
                LOG.warning('Could not reconcile the unconfirmed upload receipt', exc_info=True)
    room_status = None
    if stage == 5:
        try:
            from product_upload_room_stages import checkpoint
            room_event = event.get('room_stage') if str(key) == event.get('id') else None
            room_event = room_event if isinstance(room_event, dict) else None
            room_status = checkpoint(connect, job, room_event)
            if room_status is not None and room_status.get('hold'):
                advance(key, actor, 5, room_status.get('pending') or 'Review the held room in Companion.',
                        storefront=job.get('storefront', ''), allowed=[5])
            elif room_status is not None and room_status['index'] < 3:
                label = room_status.get('pending') or (
                    f"ChatGPT · {('Man Cave', 'Office', 'Living Room')[room_status['index']]} · one room at a time")
                advance(key, actor, 5, label, storefront=job.get('storefront', ''), allowed=[5])
            elif (room_status is not None and room_status['index'] == 3
                  and room_event and room_event.get('index') == 2
                  and (' · one room at a time' in job.get('message', '') or room_status.get('recovered'))):
                detail = ('Three rooms generated · ChatGPT is converting, saving and running the existing Shopify upload'
                          if room_status['version'] == 2 else 'Three rooms saved · ChatGPT is running the existing Shopify upload')
                advance(key, actor, 5, detail,
                        storefront=job.get('storefront', ''), allowed=[5])
            if room_status is None or (room_status['index'] >= 3 and
                    (room_status['version'] == 1 or room_status.get('finish_submitted'))):
                verify(job)
        except Exception:
            LOG.warning('Desktop upload verification could not read live state', exc_info=True)
            with connect() as conn, conn.cursor() as cur:
                # An unsuccessful read is not progress and must not reset the timeout.
                cur.execute('''UPDATE product_upload_staff_jobs SET message=%s
                    WHERE COALESCE(dispatch_id,id)=%s AND stage=5''',
                    ('Could not verify publication or PSD mapping. Check the ChatGPT conversation and provider connection; verification will retry.', key))
    current = worker_job(str(key), actor)
    if not current:
        return stop
    # Older installed companions report observation timeouts as blockers. Those
    # are not failed provider operations and must not cancel a running response.
    observation_only = str(event.get('reason') or '').startswith((
        'ChatGPT finished responding, but publication and PSD mapping remain unverified.',
        'The companion cannot read the upload conversation.',
        'The upload conversation tab was closed before publication and PSD mapping were verified.',
    ))
    if str(key) == event.get('id') and current['stage'] == 4 and event.get('state') == 'uncertain':
        advance(key, actor, 4, 'ChatGPT handoff unconfirmed · check the existing conversation; no duplicate prompt will be sent.', allowed=[4])
    from product_upload_shopify_transfer import recovery_status
    recovery = recovery_status(current) if (current['stage'] == 5 and room_status is not None
        and not room_status.get('hold') and room_status['index'] >= 3) else None
    browser_failure = (str(key) == event.get('id') and current['stage'] >= 4
                       and not observation_only and event.get('state') in ('failed', 'blocked'))
    if recovery and event.get('shopify_resume') != recovery['id']:
        browser_failure = False  # The earlier response cannot fail an explicitly resumed transfer.
    elif (current['stage'] == 5 and str(key) == event.get('id') and not current.get('storefront')
          and room_status and room_status.get('finish_submitted') and not room_status.get('hold')
          and room_status['index'] == 3 and chat_url(event.get('chat_url'))):
        # Keep the provider verification above authoritative. An approval cannot
        # complete, restart or fail the job, even if an older client sent a blocker.
        legacy_approval = event.get('state') == 'blocked' and event.get('reason') in (
            'ChatGPT reported an upload failure: APPROVAL',
            'ChatGPT paused for an approval. Open the upload conversation to review the requested action.')
        if legacy_approval or (event.get('state') == 'submitted' and event.get('approval_pending') is True):
            browser_failure = False
            if current['message'] != APPROVAL_WAIT:
                advance(key, actor, 5, APPROVAL_WAIT, allowed=[5])
        elif current['message'] == APPROVAL_WAIT and event.get('approval_pending') is False:
            advance(key, actor, 5, 'ChatGPT resumed · verifying the Shopify upload', allowed=[5])
    if browser_failure and current['stage'] == 5 and current.get('intake_id'):
        with connect() as conn, conn.cursor() as cur:
            cur.execute('SELECT data FROM product_upload_intakes WHERE id=%s', (current['intake_id'],))
            intake = cur.fetchone()
        # An explicitly resumed mapping has no new ChatGPT work. Its old
        # conversation's blocker cannot cancel this independently verified step.
        browser_failure = not (intake and intake['data'].get('staff_mapping_resume') == str(key))
    if browser_failure:
        advance(key, actor, 7, str(event.get('reason') or 'ChatGPT stopped without a verified upload result.'), allowed=[4, 5])
        return {'stop': {'id': str(key)}}
    timeout = timedelta(minutes=STALL_MINUTES)
    if (str(key) == event.get('id') and current['stage'] == 4
            and event.get('state') == 'uncertain'
            and current['updated_at'] < datetime.now(timezone.utc) - timeout):
        advance(key, actor, 7,
                'ChatGPT handoff remains unconfirmed after 30 minutes. Queue slot released; '
                'saved files and the existing conversation are retained. Check that conversation '
                'before explicitly restarting; no duplicate prompt was sent.', allowed=[4])
        return {'stop': {'id': str(key)}}
    if current['stage'] < 4 and current['updated_at'] < datetime.now(timezone.utc) - timeout:
        detail = f"{current['message'] or LABELS[stage]} · timed out. Review Product Uploads and the ChatGPT conversation."
        advance(key, actor, 7, detail, storefront=current['storefront'],
                allowed=[stage])
        return {'stop': {'id': str(key)}}
    return dict(stop, job=dict(id=str(key), stage=current['stage'],
                              checkpoint=current['updated_at'].isoformat(),
                              **({'room_stage':room_status} if room_status is not None else {}),
                              **({'shopify_resume':recovery} if recovery else {})))


async def tick_route(request):
    from product_upload_api import HEADERS, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        authorization = request.headers.get('authorization', '')
        if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', authorization):
            raise PermissionError('Desktop credential required.')
        event = await request.json()
        if not isinstance(event, dict):
            raise ValueError('Invalid desktop job event.')
        result = await run_in_threadpool(tick, authorization[7:], event)
        return JSONResponse(result, headers=HEADERS)
    except Exception as error:
        response = failure(error)
        if response.status_code == 503:
            # Record the retry category without credentials, request contents or
            # provider exception messages. Temporary pressure retains the job.
            import logging
            logging.getLogger(__name__).warning('upload_poll_retry error_type=%s sqlstate=%s',
                                               type(error).__name__, getattr(error, 'sqlstate', None))
            response.headers['Retry-After'] = '1'
        return response


async def ad_tick_route(request):
    from design_publish_ad import tick_route
    return await tick_route(request)


async def shopify_file_route(request):
    from product_upload_shopify_transfer import file_route
    return await file_route(request)


async def ad_file_route(request):
    from ads_companion_transfer import file_route
    return await file_route(request)


async def ad_control_route(request):
    from ads_companion_controls import route
    return await route(request)


async def ad_quick_add_route(request):
    from ads_companion_quick_add import route
    return await route(request)


ROUTES = (
    ('/api/staff-product-uploads/shopify-file', shopify_file_route, ('POST',)),
    ('/api/staff-product-uploads/shopify-resume', restart_route, ('POST',)),
    ('/api/staff-product-uploads/ad-control', ad_control_route, ('POST',)),
    ('/api/staff-product-uploads/ad-quick-add', ad_quick_add_route, ('GET','POST')),
    ('/api/staff-product-uploads/ad-file', ad_file_route, ('POST',)),
    ('/api/staff-product-uploads/cancel', restart_route, ('POST',)),
    ('/api/staff-product-uploads/ad-tick', ad_tick_route, ('POST',)),
    ('/api/staff-product-uploads/restart', restart_route, ('POST',)),
    ('/api/staff-product-uploads/status', status_route, ('GET',)),
    ('/api/staff-product-uploads/queue-control', queue_control_route, ('POST',)),
    ('/api/staff-product-uploads/pair', pair_route, ('POST',)),
    ('/api/staff-product-uploads/tick', tick_route, ('POST',)),
)
