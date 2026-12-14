"""Source-bound recovery of one failed, staged Product Uploads room."""
import base64
import json
import re
from io import BytesIO
from pathlib import PurePosixPath
from uuid import uuid4

from product_upload_room_stages import ROLES
from product_upload_shopify_transfer import pinned_bytes, MAX_FILE

REVIEW = 'Room held for manual review. Check permission, exact PSD, empty plate and placement QA in Companion. No new image request.'


def ticket(saved, index, failure):
    from product_upload_scene_execution import selected_value
    source = saved['source']
    stage = saved['room_stages']['protocol']['stages'][index]
    name = stage['filename']
    brief = stage['prompt'].partition('BEGIN IMAGE TOOL BRIEF ')[2].partition('Create a NEW independent room')[0]
    scene = {field: selected_value(brief, field) for field in
             ('Selected room', 'Selected camera angle', 'Selected wall colour', 'Selected wall finish')}
    if (not scene['Selected room'] or not scene['Selected camera angle']
            or stage['role'] != ROLES[index] or PurePosixPath(name).name != name or '\\' in name
            or not name.endswith('.webp') or not source.get('id') or not source.get('rev')
            or not source.get('path_display', '').lower().endswith('.psd')
            or not re.fullmatch('[a-f0-9]{64}', source.get('content_hash') or '')
            or [f['role'] for f in saved['files'] if f['filename'] == name] != [stage['role']]):
        return None
    return dict(job=saved['job'], package=saved['version'], index=index, stage=stage['id'],
                role=stage['role'], filename=name, folder=saved['folder'], failure=failure, scene=scene,
                nonce=uuid4().hex, psd={k: source[k] for k in ('id', 'rev', 'content_hash')})


def verified_room(provider, saved, request, receipt):
    from PIL import Image
    if (not request or not isinstance(receipt, dict) or receipt.get('ticket') != request
            or receipt.get('qa') is not True or not re.fullmatch('[a-f0-9]{64}', receipt.get('plate') or '')):
        return None
    name = request['filename']
    path = saved['folder'] + '/' + name
    meta = provider.metadata_if_present(path)
    if (not meta or meta.get('name') != name or meta.get('path_display') != path
            or not meta.get('rev') or not meta.get('id') or not 0 < meta.get('size', 0) <= MAX_FILE
            or meta.get('content_hash') != receipt.get('content_hash')):
        return None
    pins = list(saved['originals'].values()) + [x['pin'] for x in saved['room_stages']['completed'] if 'pin' in x]
    if any(p['file_id'] == meta['id'] or p['content_hash'] == meta['content_hash'] for p in pins):
        return None
    data = pinned_bytes(provider, meta)
    with Image.open(BytesIO(base64.b64decode(data['data']))) as image:
        if image.format != 'WEBP' or image.size != (1024, 1024) or image.mode != 'RGB' or image.is_animated:
            return None
        image.load()
    return dict(id=request['stage'], role=request['role'], filename=name, ticket=request,
                plate=receipt['plate'], pin=dict(file_id=meta['id'], revision=meta['rev'],
                size_bytes=meta['size'], content_hash=meta['content_hash']))


def recovery_status(status, state, provider, saved):
    placed = [item for item in state['completed'] if 'pin' in item]
    if not placed:
        return status
    status = dict(status, recovered=[item['id'] for item in placed])
    if status['index'] < 3:
        if any(item['ticket']['failure'] == 'refusal' for item in placed):
            return dict(status, hold=True, pending='Replacement verified. Manual review required before any further source use.')
        return status
    if state.get('finish_submitted'):
        return status
    from product_upload_live_refresh import check_master
    from product_upload_staff_mapping import verify_webps
    check_master(provider, saved)
    core = [f for f in saved['files'] if f['role'] in saved['originals']]
    if len(core) != 5 or not verify_webps(provider, dict(saved, files=core)):
        return dict(status, hold=True, pending=REVIEW)
    # The fourth message stays text-only. Keep the entire Shopify section intact.
    files = {}
    for item in placed:
        path = item['ticket']['folder'] + '/' + item['filename']
        meta = provider.metadata_if_present(path) or {}
        pin = item['pin']
        if (meta.get('path_display') != path or meta.get('id') != pin['file_id']
                or meta.get('rev') != pin['revision'] or meta.get('content_hash') != pin['content_hash']
                or meta.get('size') != pin['size_bytes']):
            return dict(status, hold=True, pending=REVIEW)
        files[item['filename']] = pin
    finish = state['protocol']['stages'][3]
    prompt = finish['prompt']
    start = prompt.index('\n')
    end = prompt.index(' With Pillow, apply ImageOps.exif_transpose')
    remaining = [item['role'] for item in state['completed'] if 'pin' not in item]
    intro = ('\nDo not generate images or retry failed requests. The following lifestyle WebPs are already '
             'saved and approved in the reserved folder. Verify these exact receipts before proceeding and '
             'stop on any discrepancy. Never regenerate, convert or overwrite them.\n' + json.dumps(files) +
             '\nSTEP 2 — Convert only the successful originals in this chat for ' + ', '.join(remaining) + '.')
    if not remaining:
        end = prompt.index('\nSTEP 3 —')
        intro = intro.split('\nSTEP 2')[0]
    prompt = (prompt[:start] + intro + prompt[end:]).replace('Use only the three room outputs generated in this attempt.',
        'Use only these outputs from this attempt.', 1).replace('Save only the three converted lifestyle originals',
        'Save only any remaining converted lifestyle originals', 1)
    return dict(status, recovery_finish=prompt)
