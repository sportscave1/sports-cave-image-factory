"""One standalone beta run. No ad, upload, storefront or edition queue mutations."""
import json
import re
import time
from io import BytesIO
from uuid import uuid4

from mockup_studio_prompts import LABELS
from product_upload_staff_queue import connect, digest

KEY = 'mockup_studio:v1'
ERRORS = {
    'chat': 'Open the Studio ChatGPT tab and check the composer or sign-in.',
    'image': 'No unique full-size image was available. Check the Studio conversation.',
    'host': 'Check the Mockup Studio helper and Photoshop on the paired computer.',
    'source': 'Check the linked master and its orientation. The downloaded file did not match.',
    'glass': 'Corner review closed. Resume when ready to align the frame.',
    'photoshop': 'Photoshop could not verify placement. Close open Photoshop dialogs and resume.',
    'transfer': 'Dropbox transfer could not be verified. The last completed file is retained.',
}


def admin(user):
    import os_accounts
    if not os_accounts.is_admin(user):
        raise PermissionError('Mockup Studio is available to administrators only.')


def _read(cur, lock=False):
    cur.execute('SELECT value FROM app_settings WHERE key=%s' + (' FOR UPDATE' if lock else ''), (KEY,))
    row = cur.fetchone()
    return row['value'] if row else {}


def current(user):
    admin(user)
    with connect() as conn, conn.cursor() as cur:
        return _read(cur)


def _write(cur, job):
    job.update(version=uuid4().hex, updated=int(time.time()))
    cur.execute('''INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
                   ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()''',
                (KEY, json.dumps(job)))


def _master(store, pid):
    import psd_directory
    from psd_mapping_store import STORE
    STORE.get_product(pid)
    mapping = STORE.read_one(pid)
    if not mapping or not psd_directory.link({'shopify_product_gid': pid}, {pid: mapping}):
        raise ValueError('Link an approved PSD in Edition Ops first.')
    fid = mapping['dropbox_file_id']
    meta = store.api.psd_open_metadata(store.token, fid, include_preview=False)
    if meta.get('id') != fid or not psd_directory.approved_file(meta):
        raise ValueError('The linked file is outside the approved PSD folder.')
    return _identity(meta)


def _identity(meta):
    record = {k: meta[k] for k in ('id', 'rev', 'name', 'size', 'content_hash')}
    if not record['id'] or not record['rev'] or not re.fullmatch('[a-f0-9]{64}', record['content_hash']):
        raise ValueError('Dropbox did not return a verified file.')
    return record


def _portrait(store, source):
    import struct
    meta, response = store.api.get_psd_file_response(store.token, source['id'], source['rev'])
    try:
        if _identity(meta) != source:
            raise ValueError('The linked PSD changed. Select the product again.')
        header = bytearray()
        for chunk in response.iter_content(chunk_size=26):
            header.extend(chunk)
            if len(header) >= 26:
                break
        if len(header) < 26 or header[:6] != b'8BPS\x00\x01':
            raise ValueError('The linked file is not a readable PSD.')
        height, width = struct.unpack('>II', header[14:22])
        if not width or not height:
            raise ValueError('The linked PSD has invalid dimensions.')
        return height > width
    finally:
        response.close()


def start(user, pid, record, seed, expected, *, expected_master):
    from mockup_studio_prompts import ADS, build
    from product_upload_services import Dropbox
    admin(user)
    if not re.fullmatch('[a-f0-9]{32}', seed):
        raise ValueError('Choose a new Studio set.')
    store = Dropbox()
    source = _master(store, pid)
    if source['id'] != expected_master:
        raise ValueError('The linked master changed. Refresh the product before starting.')
    portrait = _portrait(store, source)
    mode = ADS
    prompts = build(record, mode, seed, portrait)
    if len(prompts) != 3:
        raise ValueError('Could not prepare three rooms.')
    title = store.api.sanitize_path_component(source['name'][:-4])[:80].strip(' .') or 'Edition'
    folder = store.context['root_path'].rstrip('/') + '/Mockup Studio/' + title + '/' + mode + ' ' + seed
    job = dict(id=seed, requester=str(user['id']), pid=pid, mode=mode, title=title, prompts=prompts,
               source=source, folder=folder, portrait=portrait, review=False, rooms=[], outputs=[],
               state='running', sent=False, detail='Waiting for the paired Companion', attempt=0)
    with connect() as conn, conn.cursor() as cur:
        cur.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) '
                    'ON CONFLICT DO NOTHING', (KEY, '{}'))
        old = _read(cur, True)
        if old.get('state') in ('running', 'paused') or old.get('version') != expected or old.get('id') == seed:
            raise ValueError('The Studio run changed. Refresh before starting a new set.')
        _write(cur, job)


def _match(job, event):
    if not job or job.get('version') != event.get('version') or job['id'] != event.get('id'):
        raise ValueError('This Studio step has already changed.')


def control(user, job, action):
    admin(user)
    with connect() as conn, conn.cursor() as cur:
        live = _read(cur, True)
        _match(live, job)
        if live['state'] not in ('running', 'paused'):
            raise ValueError('This run has finished.')
        if action == 'cancel':
            live.update(state='cancelled', detail='Stopped. Saved files remain in Dropbox.')
        elif action == 'pause':
            live.update(state='paused', detail='Paused in Studio')
        elif action == 'resume':
            live.update(state='running', detail='Resuming the current step')
        elif action == 'replace' and live['state'] == 'paused' and len(live['rooms']) < 3:
            live.update(state='running', sent=False, attempt=live['attempt']+1,
                        detail='Waiting for a new room request')
        else:
            raise ValueError('Invalid Studio action.')
        _write(cur, live)


def attach_room(user, job, data):
    """Recover an original downloaded manually if the browser cannot read the image card."""
    admin(user)
    live = current(user)
    _match(live, job)
    if live['state'] != 'paused' or len(live['rooms']) >= 3 or not live['sent']:
        raise ValueError('Pause a missing room first.')
    transition(live, dict(action='room', marker=_step(live)['marker']), data)
    live['state'] = 'running'
    with connect() as conn, conn.cursor() as cur:
        _match(_read(cur, True), job)
        _write(cur, live)


def _step(job):
    info = dict(id=job['id'], version=job['version'], rooms=len(job['rooms']), outputs=len(job['outputs']))
    if info['rooms'] < 3:
        i = info['rooms']
        marker = f"SC_STUDIO_{job['id']}_{i+1}"
        unique = marker + '_' + str(job['attempt'])
        info.update(marker=unique, prompt=job['prompts'][i].replace(marker, unique, 1),
                    sent=job['sent'], sentAt=job.get('sent_at'))
    return info


def _plan(job, *, single=False):
    from product_upload_services import Dropbox
    if len(job['rooms']) != (1 if single else 3):
        raise ValueError('All three rooms must be received before compositing.')
    store = Dropbox()
    if _master(store, job['pid']) != job['source']:
        raise ValueError('The source revision or mapping changed. Start a new Studio run.')
    client = store.api.team_space_client(store.token)

    def link(item):
        response = client.files_get_temporary_link(item['id'])
        if _identity(store.api._metadata_to_dict(response.metadata)) != item:
            raise ValueError('A saved file changed.')
        return dict(url=response.link, hash=item['content_hash'], size=item['size'])

    rooms = [link(room) for room in job['rooms']]
    # Installed v1 helpers iterate from first to slot 2. Only the last slot
    # is reachable for a single Ads placement. No other files are supplied.
    return dict(source=link(job['source']), rooms=[None, None, *rooms] if single else rooms,
                first=2 if single else len(job['outputs']), review=job['review'], portrait=job['portrait'])


def _file(job, data, output):
    from PIL import Image
    from ads_companion_transfer import content_hash
    from product_upload_services import Dropbox
    from dropbox.files import WriteMode
    if not 0 < len(data) <= 15*1024**2:
        raise ValueError('Invalid Studio file size.')
    with Image.open(BytesIO(data)) as im:
        if abs(im.width-im.height) > 1 or not 768 <= im.width <= 4096 or getattr(im, 'is_animated', False):
            raise ValueError('Use a single full-size square room.')
        suffix = {'PNG': 'png', 'JPEG': 'jpg', 'WEBP': 'webp'}.get(im.format)
        if not suffix or (output and suffix != 'jpg'):
            raise ValueError('Invalid room or Photoshop export format.')
        im.load()
    checksum = content_hash(data)
    if any(x['content_hash'] == checksum for x in job['rooms'] + job['outputs']):
        raise ValueError('Duplicate room or export detected.')
    slot = len(job['outputs'] if output else job['rooms'])
    label = LABELS[job['mode']][slot]
    parent = job['folder'] + ('' if output else '/Rooms')
    path = f'{parent}/0{slot+1} {label}.{suffix}'
    store = Dropbox()
    root = store.context['root_path']
    if not store.api.path_is_within_root(parent, root.rstrip('/')+'/Mockup Studio'):
        raise ValueError('Studio destination changed.')
    client = store.api.team_space_client(store.token)
    if not slot and not output:
        store.api.ensure_folder_path(store.token, parent, root_path=root)
    # A lost acknowledgement may leave an identical file. Never replace a file.
    existing = store.api.get_metadata_if_exists(store.token, path, missing_only=True)
    if not existing:
        created = client.files_upload(data, path, mode=WriteMode.add, autorename=False, strict_conflict=True)
        existing = store.api._metadata_to_dict(created)
    if existing.get('content_hash') != checksum or existing.get('size') != len(data):
        raise ValueError('The Studio file did not match the Dropbox receipt.')
    return _identity(existing)


def transition(job, event, data=b''):
    """Validate one versioned event. Provider calls run outside DB locks."""
    action = event.get('action')
    n, k = len(job['rooms']), len(job['outputs'])
    if action == 'send' and n < 3 and not job['sent']:
        job.update(sent=True, sent_at=int(time.time()), detail=f'ChatGPT · generating room {n+1} of 3')
    elif action == 'room' and n < 3 and job['sent'] and event.get('marker') == _step(job)['marker']:
        job['rooms'].append(_file(job, data, False))
        job.update(sent=False, attempt=0, detail='Preparing Photoshop' if n == 2 else f'Room {n+1} saved')
    elif action == 'output' and n == 3 and k < 3 and event.get('slot') == k:
        job['outputs'].append(_file(job, data, True))
        job.update(detail=f'Photoshop · {k+1} of 3 saved')
        if k == 2:
            job.update(state='complete', detail='All three finished images saved in Dropbox')
    elif action == 'review' and n == 3 and k < 3:
        job.update(detail=f'Check room {k+1} corners on the paired desktop')
    elif action == 'pause' and event.get('reason') in ERRORS:
        job.update(state='paused', detail=ERRORS[event['reason']])
    else:
        raise ValueError('This Studio step cannot accept that event.')


def tick(token, event, data=b''):
    import os_accounts
    with connect() as conn, conn.cursor() as cur:
        cur.execute('''SELECT s.value FROM product_upload_desktop d LEFT JOIN app_settings s ON s.key=%s
                       WHERE d.singleton AND d.token_hash=%s''', (KEY, digest(token)))
        row = cur.fetchone()
        if not row:
            raise PermissionError('Pair the desktop first.')
        job = row['value'] or {}
    if job.get('state') != 'running':
        return {}
    admin(os_accounts.DEFAULT_STORE.get_user(job['requester']))
    if event.get('action') == 'poll':
        return _step(job)
    _match(job, event)
    if event.get('action') == 'plan':
        return _plan(job)
    transition(job, event, data)
    with connect() as conn, conn.cursor() as cur:
        _match(_read(cur, True), event)
        _write(cur, job)
    return _step(job) if job['state'] == 'running' else {}


async def route(request):
    from product_upload_api import HEADERS
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    auth = request.headers.get('authorization', '')
    if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', auth):
        return JSONResponse({}, 403, headers=HEADERS)
    try:
        event = dict(request.query_params)
        limit = 15*1024**2 if event.get('action') in ('room', 'output') else 0
        data = bytearray()
        async for chunk in request.stream():
            if len(data)+len(chunk) > limit:
                return JSONResponse({}, 413, headers=HEADERS)
            data.extend(chunk)
        if 'slot' in event:
            event['slot'] = int(event['slot'])
        if 'ad' in event:
            from design_publish_ad import tick as ad_tick
            result = await run_in_threadpool(ad_tick, auth[7:], {'id': event['ad']},
                                             studio_event=(event, bytes(data)))
            if 'studio' not in result:
                return JSONResponse({}, 409, headers=HEADERS)
            result = result['studio']
        else:
            result = await run_in_threadpool(tick, auth[7:], event, bytes(data))
        return JSONResponse(result, headers=HEADERS)
    except PermissionError:
        return JSONResponse({}, 403, headers=HEADERS)
    except ValueError:
        return JSONResponse({}, 409, headers=HEADERS)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning('mockup_studio_failure type=%s', type(exc).__name__)
        return JSONResponse({}, 503, headers=HEADERS)
