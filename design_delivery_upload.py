"""Job-scoped Review delivery independent of the ChatGPT Dropbox file adapter.

The capability grants creation of one immutable PSD/receipt pair only. It cannot
list/download files, overwrite an existing design, publish, or control the queue.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import unicodedata
from pathlib import PurePosixPath

ORIGIN = 'https://sports-cave-image-factory.onrender.com'
PREFIX = 'design_delivery_upload:'
CHUNK = 4 * 1024 * 1024


def without_instructions(prompt):
    return re.sub(r'\n\n\*\*DIRECT APP REVIEW DELIVERY.*?\*\*END DIRECT APP REVIEW DELIVERY\*\*\n', '', prompt, flags=re.S)


def _load(cur, key):
    cur.execute('SELECT value FROM app_settings WHERE key=%s', (key,))
    row = cur.fetchone()
    return row['value'] if row else None


def _save(cur, key, value):
    cur.execute('''INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)
        ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()''',
        (key, json.dumps(value)))


def _secret(cur):
    key = PREFIX + 'signing_key'
    cur.execute('''INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)
        ON CONFLICT(key) DO NOTHING''', (key, json.dumps(secrets.token_hex(32))))
    return _load(cur, key).encode()


def capability(job, cur):
    from morning_design_queue import _output_key
    body = json.dumps([str(job['id']), _output_key(job), int(time.time()) + 48*3600], separators=(',', ':')).encode()
    encoded = base64.urlsafe_b64encode(body).decode().rstrip('=')
    signature = hmac.new(_secret(cur), encoded.encode(), hashlib.sha256).hexdigest()
    return encoded + '.' + signature


def companion_seen(version):
    from datetime import datetime, timezone
    from morning_design_queue import connect
    with connect() as conn, conn.cursor() as cur:
        _save(cur, PREFIX+'companion', dict(version=version, seen_at=datetime.now(timezone.utc).isoformat(), library_transfer=True))


def pending_deliveries(cur):
    from morning_design_queue import _output_key, CHAT
    cur.execute('''SELECT * FROM morning_design_jobs WHERE stage BETWEEN 2 AND 5
        AND file_id='' AND chat_url<>'' AND updated_at>now()-interval '48 hours'
        AND section<>'edit' AND prompt NOT LIKE 'SPORTS CAVE EXISTING DESIGN REFRESH%'
        AND message NOT LIKE 'Cancelled by user.%' AND message NOT LIKE 'Moved to pending by user.%'
        ORDER BY updated_at DESC,id LIMIT 12''')
    return [dict(id=str(job['id']), stage=job['stage'], output=_output_key(job), chat=job['chat_url'],
                 capability=capability(job, cur)) for job in cur.fetchall()
            if CHAT.fullmatch(job['chat_url']) and job['section'] != 'edit'
            and not job['prompt'].startswith('SPORTS CAVE EXISTING DESIGN REFRESH\n')]


def instructions(job):
    from morning_design_queue import connect, _output_key
    # Existing-product edits need revision updates, never the create-only grant.
    if job.get('section') == 'edit' or job['prompt'].startswith('SPORTS CAVE EXISTING DESIGN REFRESH\n'):
        return ''
    with connect() as conn, conn.cursor() as cur:
        token = capability(job, cur)
    return f'''\n\n**DIRECT APP REVIEW DELIVERY — use this instead of the Dropbox upload adapter**
The completed original PSD and JSON can be delivered from this runtime with Python requests to the existing Sports Cave app. This job-scoped capability expires in 48 hours and can only create this job's Review files. Keep it out of artwork, JSON, reports and final responses.
Base URL: {ORIGIN}/api/morning-designs/delivery/
Authorization header: Bearer {token}
Use POST start with JSON {{"name":"<exact final title>.psd","size":<file bytes>,"content_hash":"<Dropbox content hash>"}}. Compute Dropbox content_hash as SHA256 of concatenated binary SHA256 digests of consecutive 4194304-byte file blocks (not the normal file SHA256). Keep normal SHA256 in the integrity manifest too.
start returns offset and state. If state is not complete, POST chunk with raw file bytes, at most 4194304 bytes, headers X-Upload-Offset (decimal), and X-Upload-Final:true on the last chunk. Seek to the returned offset before each chunk. Use requests timeouts (15,120). After an uncertain HTTP outcome, POST status with JSON {{}}; use its acknowledged offset before retrying, never blindly resend or regenerate. A lost server session can be restarted with the SAME start descriptor; an existing file is reused only if its size and content hash match. Never choose a new name to evade a conflict.
After the PSD completes, POST receipt with the provisional upload JSON as the JSON body, retaining morning_design_job_id="{_output_key(job)}" and all honest source/visual/manual-review notes. The app binds dropbox_file_id/dropbox_revision/dropbox_path to the verified saved PSD, validates the handoff, and creates its matching Review/JSON sidecar. It returns the verified PSD and receipt metadata. Only these actual saved receipts establish delivery. This does not publish a Shopify product or ad. Do not use the broken Dropbox source_file adapter when this direct transfer is available. Preserve registered originals if network access fails.
If this runtime has no network/DNS access, do not keep retrying. The paired browser Companion can transfer the preserved originals automatically. Save the PSD and provisional JSON into the Library, OPEN their saved Library records to get their actual persistent libfile_ identifiers (not file_000 runtime IDs), and include a table whose first column is the exact Filename and second column is its Library URL. Include exactly one final .psd row and its matching .upload.json row. URLs must be https://chatgpt.com/library?file_id=<actual persistent libfile_ ID>. No ZIP, public sharing, invented IDs or credentials in this table. Preserve morning_design_job_id="{_output_key(job)}" in the provisional JSON and every source/quality note. Put SC_DESIGN_FILES: {_output_key(job)} after the table, BEFORE any SC_DESIGN_BLOCKED line. The Companion verifies the original files and saved receipts; do not claim delivery before that verification. This fallback needs no further generation or user approval.
**END DIRECT APP REVIEW DELIVERY**\n'''


def _authorize(cur, token, *, now=None, lock=False):
    from morning_design_queue import _output_key, CANCELLED
    try:
        encoded, signature = token.split('.')
        expected = hmac.new(_secret(cur), encoded.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
        key, output, expires = json.loads(base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)))
        if type(expires) is not int or not (now or time.time()) < expires <= (now or time.time()) + 49*3600:
            raise ValueError()
        cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s' + (' FOR UPDATE' if lock else ''), (key,))
        job = cur.fetchone()
        if (not job or _output_key(job) != output or job['section'] == 'edit'
                or job['prompt'].startswith('SPORTS CAVE EXISTING DESIGN REFRESH\n')
                or job['message'].startswith((CANCELLED, 'Moved to pending by user.'))):
            raise ValueError()
        return job
    except (ValueError, TypeError, KeyError):
        raise PermissionError('This design delivery capability is invalid, expired or retired.') from None


def _verified(provider, state):
    meta = provider.metadata_if_present(state['path'])
    if not meta:
        return None
    if (meta.get('size') != state['size'] or meta.get('content_hash') != state['content_hash']
            or not meta.get('id') or not meta.get('rev')):
        raise ValueError('Existing Review artwork differs. Original files are preserved; review the conflict.')
    return meta


def transfer(token, action, payload=None, *, chunk=b'', offset=None, final=False):
    from morning_design_queue import connect, _output_key
    from product_upload_services import Dropbox
    from product_upload_dropbox import REVIEW
    from design_review_metadata import handoff_paths, _handoff_details
    from files_upload_api import UPLOAD_MANAGER, invalidate_directory_cache, invalidate_thumbnail_cache
    with connect() as conn, conn.cursor() as cur:
        # Read authorization under the same lock as writes, so a concurrent
        # cancellation/retry cannot leave a previously read grant usable.
        job = _authorize(cur, token, lock=True)
        key = PREFIX + _output_key(job)
        state = _load(cur, key)
        if job['file_id'] and (not state or state.get('metadata', {}).get('id') != job['file_id']):
            raise ValueError('This job already has a delivered artwork. No second file may be created.')
        provider = Dropbox()
        if action == 'start':
            name = payload.get('name', '')
            size = payload.get('size')
            content_hash = payload.get('content_hash', '')
            if (not isinstance(name, str) or not 5 <= len(name) <= 200 or
                    name != PurePosixPath(name).name or name != name.strip(' .') or
                    unicodedata.normalize('NFC', name) != name or
                    any(ord(c) < 32 or c in '\\/:<>"|?*' for c in name) or
                    not name.endswith('.psd') or type(size) is not int or not 26 <= size <= 512*1024*1024 or
                    not isinstance(content_hash, str) or not re.fullmatch('[a-f0-9]{64}', content_hash)):
                raise ValueError('Choose one bounded, named PSD with its exact byte size and Dropbox hash.')
            descriptor = dict(path=REVIEW + '/' + name, size=size, content_hash=content_hash)
            if state and any(state.get(k) != v for k, v in descriptor.items()):
                raise ValueError('This job already has a different transfer. Original files are preserved.')
            state = state or descriptor
            meta = _verified(provider, state)
            if meta:
                state.update(metadata=meta, offset=size, state='complete')
            else:
                current = None
                if state.get('upload_id'):
                    try:
                        current = UPLOAD_MANAGER.status(state['upload_id'], state['upload_secret'])
                    except Exception:
                        pass  # Restart only the same descriptor after process/session loss.
                if not current:
                    current = UPLOAD_MANAGER.start(access_token=provider.token,
                        root_path=provider.context['root_path'], current_path=REVIEW,
                        relative_path=name, size=size, conflict='cancel',
                        user={'id':'design-queue','display_name':'Design queue'})
                state.update(current)
        elif not state:
            raise ValueError('Start this job transfer first.')
        elif action == 'chunk':
            if not chunk or len(chunk) > CHUNK or type(offset) is not int:
                raise ValueError('Send a bounded chunk with an explicit acknowledged offset.')
            if offset == 0 and not chunk.startswith(b'8BPS\x00\x01'):
                raise ValueError('The original file must be a PSD.')
            if state.get('state') != 'complete':
                state.update(UPLOAD_MANAGER.append(state['upload_id'], state['upload_secret'], offset, chunk, final=final))
        elif action == 'status':
            if state.get('state') != 'complete':
                state.update(UPLOAD_MANAGER.status(state['upload_id'], state['upload_secret']))
        elif action == 'receipt':
            if not isinstance(payload, dict) or payload.get('morning_design_job_id') != _output_key(job):
                raise ValueError('The matching original job receipt is required.')
            if payload.get('upload_intent') != 'new_product' or payload.get('existing_shopify_product_id'):
                raise ValueError('This grant creates new-design Review files only; it cannot replace an existing product.')
            meta = _verified(provider, state)
            if not meta:
                raise ValueError('The original PSD is not yet delivered.')
            value = dict(payload, dropbox_file_id=meta['id'], dropbox_revision=meta['rev'], dropbox_path=meta['path_display'])
            _handoff_details(value, meta)
            raw = json.dumps(value, ensure_ascii=False, indent=2).encode()
            if len(raw) > 32768:
                raise ValueError('The artwork receipt exceeds 32 KiB.')
            path = handoff_paths(meta['path_display'])[0]
            existing = provider.metadata_if_present(path)
            if existing:
                from design_review_metadata import _read_sidecar
                saved, actual = _read_sidecar(provider, existing)
                if saved != value:
                    raise ValueError('An existing receipt differs. Original receipt preserved.')
                receipt = actual
            else:
                session = provider.api.start_upload_session(provider.token)
                receipt = provider.api.finish_upload_session(provider.token, session, 0, raw, path)
                from design_review_metadata import _read_sidecar
                saved, actual = _read_sidecar(provider, receipt)
                if saved != value:
                    raise ValueError('The saved receipt could not be verified.')
            state.update(receipt=receipt, metadata=meta, state='complete', offset=state['size'])
        else:
            raise ValueError('Unknown design delivery action.')
        if state.get('state') == 'completed':
            state['state'] = 'complete'
        if state.get('state') == 'complete':
            state['metadata'] = _verified(provider, state)
            if not state['metadata']:
                raise ValueError('The completed PSD cannot be verified.')
            invalidate_directory_cache(REVIEW, handoff_paths(state['path'])[0].rsplit('/', 1)[0])
            invalidate_thumbnail_cache(state['path'])
        _save(cur, key, state)
        return {k: state[k] for k in ('state', 'offset', 'size', 'metadata', 'receipt') if k in state}


async def route(request):
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    from product_upload_api import HEADERS, failure
    try:
        authorization = request.headers.get('authorization', '')
        if not authorization.startswith('Bearer ') or len(authorization) > 600:
            raise PermissionError('A job-scoped delivery capability is required.')
        action = request.path_params['action']
        # Authenticate before reading large bodies or making provider requests.
        from morning_design_queue import connect
        def authorize():
            with connect() as conn, conn.cursor() as cur:
                _authorize(cur, authorization[7:])
        await run_in_threadpool(authorize)
        limit = CHUNK if action == 'chunk' else 32768
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > limit:
                raise ValueError('The design delivery request exceeds its bounded size.')
            body.extend(part)
        if action == 'chunk':
            text = request.headers.get('x-upload-offset', '')
            if not text.isdecimal() or len(text) > 12:
                raise ValueError('An explicit upload offset is required.')
            result = await run_in_threadpool(transfer, authorization[7:], action,
                chunk=bytes(body), offset=int(text), final=request.headers.get('x-upload-final') == 'true')
        else:
            result = await run_in_threadpool(transfer, authorization[7:], action, json.loads(body or b'{}'))
        return JSONResponse(result, headers=HEADERS)
    except Exception as error:
        return failure(error)


ROUTES = (('/api/morning-designs/delivery/{action}', route, ('POST',)),)
