"""Read-only delivery of saved WebPs to ChatGPT; ChatGPT owns every Shopify write."""
import base64
import hashlib
import json
import re
from datetime import datetime
from uuid import UUID, uuid4

MAX_FILE = 16 * 1024**2
MAX_PACKAGE = 32 * 1024**2

LEGACY_STATUS = ('If the workflow pauses, explain the precise pending action and end with exactly one applicable status: '
                 'SC_UPLOAD_BLOCKED: DROPBOX, SC_UPLOAD_BLOCKED: SHOPIFY, SC_UPLOAD_BLOCKED: EDITION_SYNC, '
                 'SC_UPLOAD_BLOCKED: PSD_MOVE, SC_UPLOAD_BLOCKED: PSD_MAPPING, or SC_UPLOAD_BLOCKED: APPROVAL.')
STATUS = ('A pending asynchronous file uploader is not a failure; wait for its app-context receipt and continue. '
          'If a provider operation fails or an actual approval is required, explain the precise pending action and end with exactly one applicable status: '
          'SC_UPLOAD_BLOCKED: DROPBOX, SC_UPLOAD_BLOCKED: SHOPIFY, SC_UPLOAD_BLOCKED: EDITION_SYNC, '
          'SC_UPLOAD_BLOCKED: PSD_MOVE, SC_UPLOAD_BLOCKED: PSD_MAPPING, or SC_UPLOAD_BLOCKED: APPROVAL.')

LOCAL_TRANSFER = '''The Companion supplies all eight original WebPs as attachments to THIS message. Use these actual files, not Dropbox download URLs, thumbnails or generated replacements. Preserve their bytes, roles and ordered manifest.
First reconcile Shopify files already confirmed in this conversation. Reuse every matching READY file by its stable file ID. Reconcile uncertain uploads before requesting another copy. In particular, a recovery must retain the two files already confirmed READY; never restart the whole upload.
For each remaining file, call Shopify's supported upload_file with chatFile set to the actual attached local file path. Use only the tool's supported inputs. Start ONE file upload at a time. After opening that uploader, end the response so its widget can finish. Read its subsequent app-context update and verify that file's actual ID, URL and READY status before starting the next uploader. If the update is absent, query Shopify Files using that upload's since timestamp. A processing or unconfirmed upload is not permission to upload a duplicate. Continue from each completed receipt; do not stop the whole workflow just because an asynchronous uploader is still finishing.
Do not use fileCreate with a Dropbox temporary originalSource or attempt a network-download fallback. Do not change Dropbox sharing, convert these files, generate images or overwrite existing media. Shopify may assign a filename prefix/suffix; preserve the role-to-file-ID mapping and approved gallery order rather than uploading again to rename a file. Attach existing uploaded files by file ID, not by reimporting their CDN URLs.
Once all eight files are READY, continue the existing product, pricing, collection, publication and Companion handoff instructions below. ChatGPT performs those Shopify actions. Never invent a receipt or claim publication before its actual readback.'''


def prompt(text):
    """Replace the transfer section; keep the rest of the existing Shopify brief intact."""
    pattern = r'(?ms)(3\. RETRIEVAL AND SHOPIFY MEDIA TRANSFER\n).*?(?=\n\n4\. )'
    result, count = re.subn(pattern, lambda m: m[1] + LOCAL_TRANSFER, text, count=1)
    if count != 1:
        raise ValueError('The saved Shopify transfer section could not be identified. Existing files are retained.')
    return result.replace(LEGACY_STATUS, STATUS)


def manifest(saved):
    from product_upload_package import ORDER
    state = saved.get('room_stages') or {}
    rooms = state.get('completed') or []
    files = saved.get('files') or []
    if len(rooms) != 3 or tuple(item.get('role') for item in files) != ORDER:
        raise ValueError('Shopify transfer requires all eight saved WebPs. No images will be generated.')
    originals = saved.get('originals') or {}
    by_name = {item['name']: item for item in rooms}
    if len(by_name) != 3 or set(originals) != {'black-frame', 'size-guide', 'oak-frame', 'white-frame', 'unframed'}:
        raise ValueError('The saved eight-image receipts are incomplete.')
    result = []
    for item in files:
        name = item['filename']
        if '/' in name or '\\' in name or not name.endswith('.webp'):
            raise ValueError('Invalid saved WebP filename.')
        source = originals.get(item['role'])
        meta = (dict(id=source['file_id'], rev=source['revision'], content_hash=source['content_hash'],
                     size=source['size_bytes']) if source else by_name.get(name))
        if not meta or not all(meta.get(k) for k in ('id', 'rev', 'content_hash', 'size')):
            raise ValueError('A saved WebP receipt is missing. Preserve the existing package.')
        if not 0 < meta['size'] <= MAX_FILE:
            raise ValueError('A saved WebP exceeds the supported attachment size.')
        result.append(dict(role=item['role'], name=name, **{k: meta[k] for k in ('id', 'rev', 'content_hash', 'size')}))
    if (len({item['id'] for item in result}) != 8 or len({item['name'] for item in result}) != 8
            or sum(item['size'] for item in result) > MAX_PACKAGE):
        raise ValueError('The saved attachment package is invalid or too large.')
    return result


def pinned_bytes(provider, item):
    """Authenticated revision-pinned download, with no transformations or remote writes."""
    meta, response = provider.api.get_psd_file_response(provider.token, item['id'], item['rev'])
    try:
        if any(meta.get(k) != item[k] for k in ('id', 'rev', 'size', 'content_hash')):
            raise ValueError('A saved WebP revision changed; the existing images were preserved.')
        chunks, length = [], 0
        for chunk in response.iter_content(chunk_size=64 * 1024):
            length += len(chunk)
            if length > item['size']:
                raise ValueError('The saved WebP download exceeded its receipt.')
            chunks.append(chunk)
        data = b''.join(chunks)
        digest = hashlib.sha256(b''.join(hashlib.sha256(data[i:i+4*1024**2]).digest()
            for i in range(0, len(data), 4*1024**2))).hexdigest()
        if (len(data) != item['size'] or digest != item['content_hash'] or
                data[:4] != b'RIFF' or data[8:12] != b'WEBP'):
            raise ValueError('The downloaded WebP does not match its saved receipt.')
        return dict(name=item['name'], type='image/webp', size=len(data),
                    sha256=hashlib.sha256(data).hexdigest(), data=base64.b64encode(data).decode('ascii'))
    finally:
        response.close()


def payload(token, key, stage_id, role=None, *, provider=None):
    from product_upload_staff_mapping import handoff_snapshot
    from product_upload_services import Dropbox
    import product_upload_staff_queue as queue
    key = str(UUID(str(key)))
    with queue.connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton AND token_hash=%s', (queue.digest(token),))
        device = cur.fetchone()
        if not device:
            raise PermissionError('The paired desktop credential is required.')
    job = queue.worker_job(key, device['actor_id'])
    if not job or job['stage'] != 5:
        raise ValueError('This upload is no longer accepting Shopify attachments.')
    row, saved = handoff_snapshot(queue.connect, job)
    state = saved.get('room_stages') or {}
    if (state.get('protocol') or {}).get('version') == 2:
        raise ValueError('This fourth prompt is text-only; no image attachments are requested.')
    stage = (state.get('protocol', {}).get('stages') or [{}])[-1]
    resume = saved.get('shopify_resume') or {}
    if stage_id != (resume or stage).get('id') or not re.fullmatch(r'[a-f0-9]{64}', str(stage_id)):
        raise PermissionError('The attachment request belongs to a different stage.')
    files = manifest(saved)
    if role is None:
        return dict(files=files)
    item = next((item for item in files if item['role'] == role), None)
    if not item:
        raise ValueError('Unknown saved image role.')
    result = pinned_bytes(provider or Dropbox(), item)
    # A cancellation/restart during a provider read must not deliver into another run.
    current = queue.worker_job(key, device['actor_id'])
    if not current or current['stage'] != 5:
        raise ValueError('The upload was cancelled while reading its saved attachment.')
    return result


def resume(key, user, expected):
    """Explicit Shopify-only recovery; retain the job, chat, ready tag and image receipts."""
    import product_upload_staff_queue as queue
    if not queue.can_control_queues(user):
        raise PermissionError('A Companion administrator must resume this transfer.')
    key = UUID(str(key))
    # A lost-contact recovery has verified placement pins, not generation
    # markers. Revalidate before locking. Only an explicit resume can send.
    restored = None
    with queue.connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT * FROM product_upload_staff_jobs WHERE id=%s', (key,))
        before = cur.fetchone()
    if before and before['message'] == queue.ROOM_READY:
        from product_upload_staff_mapping import handoff_snapshot
        from product_upload_room_recovery import recovery_status as room_status
        from product_upload_services import Dropbox
        _, restored = handoff_snapshot(queue.connect, queue.delivery(before))
        rooms = restored.get('room_stages') or {}
        if (not rooms.get('restored') or rooms.get('finish_submitted') or restored.get('shopify_resume')
                or len(rooms.get('completed',[])) != 3 or not all(r.get('pin') for r in rooms['completed'])):
            raise ValueError('The recovered room receipts have changed.')
        checked = room_status(dict(index=3,version=2), rooms, Dropbox(), restored)
        if not checked.get('recovery_finish') or checked.get('hold'):
            raise ValueError('Check all eight saved images before resuming.')
    with queue.connect() as conn, conn.cursor() as cur:
        queue._lock_upload_queue(cur)
        cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
        desktop = cur.fetchone()
        cur.execute('SELECT intake_id FROM product_upload_staff_jobs WHERE id=%s', (key,))
        selected = cur.fetchone()
        if not selected or not selected['intake_id']:
            raise ValueError('This upload has no saved image package.')
        cur.execute('SELECT data,mode FROM product_upload_intakes WHERE id=%s FOR UPDATE', (selected['intake_id'],))
        intake = cur.fetchone()
        cur.execute('SELECT * FROM product_upload_staff_jobs WHERE id=%s FOR UPDATE', (key,))
        job = cur.fetchone()
        if job['stage'] != 7 or job['updated_at'] != datetime.fromisoformat(expected):
            raise ValueError('This upload changed. Refresh before resuming Shopify.')
        if not desktop or desktop['actor_id'] != job['worker_actor']:
            raise ValueError('Pair the original upload administrator before resuming this transfer.')
        cur.execute('SELECT 1 FROM product_upload_staff_jobs WHERE stage BETWEEN 1 AND 5')
        if cur.fetchone():
            raise ValueError('Another upload is active. Let it finish before resuming this transfer.')
        attempt = str(job.get('dispatch_id') or job['id'])
        if queue.cancellation_requested(cur, attempt):
            raise ValueError('This upload was explicitly cancelled. Its files remain preserved.')
        data = intake['data']
        saved = data.get('staff_mapping') or {}
        if (saved.get('job') != attempt or saved.get('source') != data.get('source')
                or saved.get('source', {}).get('id') != job['source_id']
                or queue.queue_revision(data) != job['source_rev']
                or saved.get('mode') != intake['mode'] or not saved.get('ready_tag')):
            raise ValueError('The saved package belongs to a different upload.')
        state = saved.get('room_stages') or {}
        protocol = state.get('protocol') or {}
        text_only = protocol.get('version') == 2
        if job['message'] == queue.ROOM_READY:
            if not text_only or saved != restored or not queue._enabled(cur):
                raise ValueError('The recovered upload changed or was paused.')
        elif text_only:
            completed = state.get('completed') or []
            if len(protocol.get('stages') or []) != 4 or len(completed) != 3 or any(
                item.get('id') != stage['id'] or item.get('generated') is not True
                for item, stage in zip(completed, protocol['stages'][:3])
            ):
                raise ValueError('All three generated originals must remain in the existing chat before resuming.')
        else:
            manifest(saved)
        cur.execute('SELECT value FROM app_settings WHERE key=%s', (queue.CHAT_KEY + attempt,))
        link = cur.fetchone()
        chat = queue.chat_url(link['value'] if link else '')
        if not chat:
            raise ValueError('The existing upload chat is unavailable. No new chat or generation was started.')
        previous = saved.get('shopify_resume') or protocol['stages'][3]
        predecessors = list(dict.fromkeys([previous['marker'],
            *(previous.get('previous_markers') or []), protocol['stages'][3]['marker']]))[:32]
        body = protocol['stages'][3]['prompt'] if text_only else prompt(protocol['stages'][3]['prompt'])
        if restored:
            if chat != state['restored']['chat'] or job['message'] != queue.ROOM_READY:
                raise ValueError('Recovered chat changed.')
            body = checked['recovery_finish']
            previous = dict(marker='SC_UPLOAD_STAGE: ' + state['completed'][2]['ticket']['nonce'] * 2)
            predecessors = [previous['marker']]
        identity = hashlib.sha256((body + str(uuid4())).encode()).hexdigest()
        marker = 'SC_UPLOAD_STAGE: ' + identity
        body = body.split('\n', 1)[1]
        saved['shopify_resume'] = dict(id=identity, marker=marker, chat_url=chat,
            anchor=protocol['stages'][0]['marker'], previous_marker=previous['marker'],
            previous_markers=predecessors,
            text_only=text_only,
            prompt=marker + '\nResume only the remaining workflow using this conversation’s existing originals. '
                   'Preserve every completed Dropbox save and reuse confirmed READY Shopify files from this chat. '
                   'Generate no images.\n\n' + body)
        if restored:
            saved['shopify_resume'].update(empty_finish=True, room_incident=state['restored']['incident'],
                                           prompt=marker + '\n' + body)
        cur.execute('UPDATE product_upload_intakes SET data=%s::jsonb,updated_at=now() WHERE id=%s',
                    (json.dumps(data), job['intake_id']))
        message = ('Resuming fourth prompt · Dropbox saves and Shopify upload' if text_only
                   else 'Resuming Shopify transfer from eight saved images')
        cur.execute('UPDATE product_upload_staff_jobs SET stage=5,message=%s,updated_at=now() WHERE id=%s RETURNING *', (message, key))
        result = queue.public(cur.fetchone())
    queue._HEADER_DISPLAYS.invalidate_matching(lambda _: True)
    return result


def recovery_status(job):
    from product_upload_staff_mapping import handoff_snapshot
    import product_upload_staff_queue as queue
    _, saved = handoff_snapshot(queue.connect, job)
    return saved.get('shopify_resume')


async def file_route(request):
    from product_upload_api import HEADERS, failure
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    try:
        authorization = request.headers.get('authorization', '')
        if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', authorization):
            raise PermissionError('Desktop credential required.')
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('Invalid saved-file request.')
        result = await run_in_threadpool(payload, authorization[7:], body.get('id'), body.get('stage'), body.get('role'))
        return JSONResponse(result, headers=HEADERS)
    except Exception as error:
        return failure(error)
