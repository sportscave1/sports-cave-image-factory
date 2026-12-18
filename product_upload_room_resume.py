"""Recover a lost third-room receipt. Never claim a new job or send a prompt."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from uuid import UUID

import product_upload_staff_queue as queue
from product_upload_live_refresh import check_master
from product_upload_room_recovery import verified_room, recovery_status
from product_upload_room_stages import ROLES, MARKER_KEY
from product_upload_staff_mapping import verify_webps

LOST = 'Room generation lost contact with the upload chat for too long.'


def _snapshot(cur, token, incident=None):
    from recovery_companion import STATE, CONTROL
    cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton AND token_hash=%s',
                (queue.digest(token),))
    device = cur.fetchone()
    if not device:
        raise PermissionError('Pair the original upload desktop.')
    cur.execute('SELECT key,value FROM app_settings WHERE key IN (%s,%s)', (STATE, CONTROL))
    settings = {r['key']:r['value'] for r in cur.fetchall()}
    monitor = settings.get(STATE) or {}
    if (settings.get(CONTROL, True) is not True or not monitor.get('enabled', True)
            or not queue._enabled(cur)):
        return
    cur.execute('SELECT 1 FROM product_upload_staff_jobs WHERE stage BETWEEN 0 AND 5 LIMIT 1')
    if cur.fetchone():
        return
    now = datetime.now(timezone.utc)
    for w in monitor.get('watches', {}).values():
        last = w.get('latest') or {}
        if (w.get('lane') != 'upload' or w.get('status') != 'Needs attention'
                or not w.get('incident') or (incident and w['incident'] != incident)
                or w.get('held') or not w.get('eligible') or not last.get('room_contact_lost')
                or last.get('state') != 'failed' or last.get('stage') != 7
                or not 0 <= now.timestamp()-w.get('seen', 0) < 180):
            continue
        cur.execute('''SELECT * FROM product_upload_staff_jobs WHERE id=%s AND stage=7 AND worker_actor=%s
            AND COALESCE(dispatch_id,id)=%s AND updated_at=%s AND COALESCE(storefront,'')='' ''',
            (UUID(last['id']), device['actor_id'], UUID(last['dispatch']), datetime.fromisoformat(last['updated'])))
        job = cur.fetchone()
        if (not job or not job['message'].startswith(LOST) or not job['intake_id']
                or now-job['updated_at'] > timedelta(hours=24)
                or queue.cancellation_requested(cur, last['dispatch'])):
            continue
        cur.execute('SELECT key,value FROM app_settings WHERE key IN (%s,%s)',
                    (queue.CHAT_KEY+last['dispatch'], MARKER_KEY+last['dispatch']))
        links = {r['key']:r['value'] for r in cur.fetchall()}
        url = queue.chat_url(links.get(queue.CHAT_KEY+last['dispatch']))
        if not url or links.get(MARKER_KEY+last['dispatch']) != 1:
            continue
        cur.execute('SELECT * FROM product_upload_intakes WHERE id=%s AND actor_id=%s',
                    (job['intake_id'], job['worker_actor']))
        row = cur.fetchone()
        if not row:
            continue
        data = row['data']
        saved = data.get('staff_mapping') or {}
        source = saved.get('source') or {}
        if (data.get('staff_upload_cancelled') or data.get('live_media_update') or saved.get('verified')
                or saved.get('shopify_resume') or saved.get('job') != last['dispatch']
                or data.get('staff_upload_attempt',last['dispatch']) != last['dispatch']
                or saved.get('mode') != row['mode'] or not saved.get('ready_tag')
                or source != data.get('source') or source.get('id') != job['source_id']
                or queue.queue_revision(data) != job['source_rev'] or not eligible(saved)):
            continue
        return dict(incident=w['incident'], chat=url, stamp=last['updated'], saved=saved,
                    intake=str(row['id']), actor=job['worker_actor'], id=last['id'])


def eligible(saved):
    state = saved.get('room_stages') or {}
    protocol = state.get('protocol') or {}
    stages = protocol.get('stages') or []
    prior = state.get('completed') or []
    held = state.get('held') or {}
    if (protocol.get('version') != 2 or len(stages) != 4 or len(prior) != 2
            or not state.get('recovery_enabled') or not state.get('plate_only')
            or state.get('finish_submitted') or state.get('restored') or held.get('failure') != 'plate_only'
            or len(saved.get('originals',{})) != 5 or len(saved.get('files',[])) != 8):
        return False
    for i, item in enumerate([*prior,dict(ticket=held)]):
        ticket = item.get('ticket') or {}
        if (ticket.get('job') != saved['job'] or ticket.get('package') != saved['version']
                or ticket.get('folder') != saved['folder'] or ticket.get('stage') != stages[i]['id']
                or ticket.get('index') != i or ticket.get('role') != ROLES[i]
                or ticket.get('filename') != stages[i]['filename'] or not ticket.get('nonce')
                or ticket.get('psd') != {k:saved['source'][k] for k in ('id','rev','content_hash')}
                or (i < 2 and (not item.get('pin') or item['id'] != ticket['stage']
                               or item['role'] != ROLES[i] or item['filename'] != ticket['filename']))):
            return False
    return True


def recover(token, event):
    from product_upload_services import Dropbox
    control = event['control']
    incident = event.get('incident')
    if control != 'room-offer' and not incident:
        return {}
    with queue.connect() as conn, conn.cursor() as cur:
        snap = _snapshot(cur, token, incident)
    if not snap:
        return {}
    saved = snap['saved']
    state = saved['room_stages']
    held = state['held']
    offer = dict(incident=snap['incident'], ticket=held, chat=snap['chat'],
                 anchor=state['protocol']['stages'][0]['marker'], path=saved['source']['path_display'])
    if control == 'room-offer':
        return dict(offer=offer)
    if event.get('offer') != offer:
        return {}
    provider = Dropbox()
    check_master(provider,saved)
    previous = [f for f in saved['files'] if f['filename'] != held['filename']]
    if len(previous) != 7 or not verify_webps(provider,dict(saved,files=previous)):
        return {}
    if control == 'room-prepare':
        occupied = provider.metadata_if_present(saved['folder']+'/'+held['filename'])
        with queue.connect() as conn, conn.cursor() as cur:
            if _snapshot(cur,token,incident) != snap:
                return {}
        return dict(ready=True, receipt_only=bool(occupied))
    receipt = event.get('receipt') or {}
    if control != 'room-receipt' or receipt.get('empty_frame') is not True:
        return {}
    meta = verified_room(provider, saved, held, receipt)
    if not meta:
        return dict(wait=True)
    updated = deepcopy(saved)
    rooms = updated['room_stages']
    rooms['completed'].append(meta)
    rooms.pop('held')
    rooms['restored'] = dict(incident=incident, chat=snap['chat'])
    # Test the actual finish handoff and recheck all the file pins. Never submit it.
    finish = recovery_status(dict(version=2,index=3), rooms, provider, updated)
    if finish.get('hold') or not finish.get('recovery_finish'):
        return {}
    with queue.connect() as conn, conn.cursor() as cur:
        queue._lock_upload_queue(cur)
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        cur.execute('SELECT id FROM product_upload_intakes WHERE id=%s FOR UPDATE',(snap['intake'],))
        cur.execute('SELECT id FROM product_upload_staff_jobs WHERE id=%s FOR UPDATE',(snap['id'],))
        if _snapshot(cur,token,incident) != snap:
            return {}
        import json
        cur.execute("""UPDATE product_upload_intakes SET data=jsonb_set(data,'{staff_mapping}',%s::jsonb),
                       updated_at=now() WHERE id=%s""",(json.dumps(updated),snap['intake']))
        cur.execute('UPDATE product_upload_staff_jobs SET message=%s,updated_at=now() WHERE id=%s',
                    (queue.ROOM_READY,snap['id']))
    queue._HEADER_DISPLAYS.invalidate_matching(lambda _:True)
    return dict(verified=True)
