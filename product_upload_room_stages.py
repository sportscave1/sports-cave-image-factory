"""Companion-owned room turns; ChatGPT retains conversion, Dropbox and Shopify work."""
import hashlib
import json
import re

LABELS = ('Man Cave', 'Office', 'Living Room')
ROLES = ('man-cave', 'office', 'living-room')
VERSION = 1
MARKER_KEY = 'staff_upload_rooms:'


def creative_text(text):
    """Keep creative requirements, replacing multi-card execution instead of appending rivals."""
    from product_upload_lifestyle import unified_instructions
    from product_upload_scene_execution import CREATIVE_FEEDBACK
    text = unified_instructions(text)
    for block in ('AUTOMATIC START', 'FINISHED MOCKUPS ONLY', 'IMAGE GENERATION LIMIT'):
        text = re.sub(re.escape(block) + r'[^\n]*\n.*?END ' + re.escape(block), '', text, flags=re.S)
    # The November 24 libraries/sequence are authoring aids. The resolved card
    # already contains the selected room. Keep its detailed product/photo rules.
    # Preserve authored additions after the canonical master, even though its
    # final multi-room creative summary is omitted from the single-room copy.
    body, end, custom = text.partition('**END SPORTS CAVE ULTIMATE 3-MOCKUP MASTER V6**')
    sections = re.split(r'(?m)(?=^#{1,2} \d+\. )', body)
    retired = (
        'ROLE AND PRIMARY OBJECTIVE', 'REQUIRED THREE PRODUCT PAGE CARDS',
        'ULTIMATE ROOM VARIATION ENGINE', 'PREMIUM WALL COLOUR AND TEXTURE SYSTEM',
        'CARD 1 — MAN CAVE SCENE LIBRARY', 'CARD 2 — OFFICE SCENE LIBRARY',
        'CARD 3 — LIVING ROOM SCENE LIBRARY', 'THREE DISTINCT HOMES',
        'THREE FULLY INDEPENDENT GENERATION PROMPTS', 'MANDATORY FINAL QUALITY CONTROL',
        'AUTOMATIC GENERATION AND REVISION WORKFLOW', 'MASTER CREATIVE STANDARD',
    )
    text = '\n'.join(part for part in sections if not (
        (match := re.match(r'^#{1,2} \d+\. ([^\n]+)', part))
        and any(match[1].startswith(title) for title in retired)))
    text += ('\n' + custom if end else '')
    text = text.replace(CREATIVE_FEEDBACK, 'Record creative differences as advisory notes; keep and save this returned image without regeneration.')
    text = re.sub(r'(?m)^# SPORTS CAVE — ULTIMATE 3-MOCKUP MASTER V6$', '', text)
    # Saved standalone overrides can carry the former three-card controller.
    workflow = re.compile(r'continue automatically|continue to (?:card|the next)|'
                          r'generate (?:all three|three|card [123])|three-card workflow|'
                          r'(?:write|output) (?:exactly )?three .*?prompts|'
                          r'generation sequence is controlled|ChatGPT controls this conversation', re.I)
    text = '\n'.join(' '.join(part for part in re.split(r'(?<=[.!?;]) +', line)
                              if not workflow.search(part)) for line in text.splitlines())
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def build(product, instructions, texts, *, reference, folder, files, conversion, shopify):
    from product_upload_scene_execution import visual_brief
    import mockup_product_prompts as scenes
    if len(texts) != 3 or any(not str(text).strip() for text in texts):
        raise ValueError('Three saved room briefs are required for staged uploads.')
    stages = []
    for index, (label, role, text) in enumerate(zip(LABELS, ROLES, texts), 1):
        filename = next(item['filename'] for item in files if item['role'] == role)
        body = (f'Run this Product Uploads workflow for {json.dumps(product, ensure_ascii=False)} — {label} only.\n\n'
                'The Companion controls the stages in this SAME conversation. This message authorises ONE image-generation call for this room only, with one requested output. '
                'If the image tool has an output-count field, set it to 1. '
                'Use only the marked IMAGE TOOL BRIEF as the image tool’s non-empty visual prompt; keep save instructions and stage markers outside that tool call. '
                'Generate now using ONLY the original black-frame attachment supplied with THIS message. Do not use an earlier room image as a reference. '
                'Do not generate other rooms, variations, a strip, collage or corrective renders. Do not automatically continue to another room or Shopify. '
                'These single-stage execution rules replace the old automatic three-card sequence in project guides.\n\n'
                + reference + '\n\n'
                + visual_brief(index, label, creative_text(text), known_rooms=scenes.ROOMS[scenes_key(index)],
                               shared=creative_text(instructions)) + '\n\n'
                'SAVE THIS ONE RESULT\n'
                + conversion.replace('Use the original Man Cave, Office and Living Room outputs.',
                                     'Use only the original output returned for this room in this turn.')
                .replace('each file', 'this file').replace('each role', 'this role')
                .replace('Use the exact role filenames in the ordered manifest below.', 'Use this stage’s exact role filename below.')
                + f'\nSave only this image as {json.dumps(filename)} in the exact existing Dropbox WEBP folder '
                + json.dumps(folder, ensure_ascii=False) + '. Preserve every existing file. Do not search old chats or old room images. '
                'If a transfer fails, retry only that transfer up to twice; never regenerate. If the save already completed, reuse its exact receipt. '
                'Read back this saved file’s ID, revision, content hash and byte count. Report those actual values. '
                'Creative differences are advisory: keep the image, save it and continue without a quality gate or replacement render. '
                'Respect actual tool safety decisions and required approvals. If a result or save is missing, explain the precise pending action without claiming completion.\n')
        identity = hashlib.sha256(body.encode()).hexdigest()
        marker = 'SC_UPLOAD_STAGE: ' + identity
        completion = 'SC_ROOM_SAVED: ' + identity
        stages.append(dict(id=identity, marker=marker, complete=completion, role=role, filename=filename,
                           prompt=marker + '\n' + body + '\nAfter the verified save, end with exactly this line:\n'
                           + completion + '\nEnd your response. The Companion sends the next stage.'))
    shopify += ('\n\nIf the workflow pauses, explain the precise pending action and end with exactly one applicable status: '
                'SC_UPLOAD_BLOCKED: DROPBOX, SC_UPLOAD_BLOCKED: SHOPIFY, SC_UPLOAD_BLOCKED: EDITION_SYNC, '
                'SC_UPLOAD_BLOCKED: PSD_MOVE, SC_UPLOAD_BLOCKED: PSD_MAPPING, or SC_UPLOAD_BLOCKED: APPROVAL.')
    # This is the existing Shopify/Companion prompt, not a new application writer.
    identity = hashlib.sha256(shopify.encode()).hexdigest()
    marker = 'SC_UPLOAD_STAGE: ' + identity
    stages.append(dict(id=identity, marker=marker, role='shopify', prompt=marker + '\n'
                       'The three room images from this attempt are saved alongside the five core WebPs. '
                       'Do not generate any images. Verify the eight exact files below and execute the existing upload prompt.\n\n'
                       + shopify))
    return dict(version=VERSION, stages=stages)


def scenes_key(index):
    from product_upload_lifestyle import FILENAMES
    return FILENAMES[index - 1]


def arm(connect, key, actor, mapping, protocol):
    """Never retrofit a new controller onto an already-dispatched legacy run."""
    from product_upload_intake import Intakes
    from product_upload_staff_mapping import require_job
    with Intakes(connect).locked(key, actor) as (row, cur):
        stage = require_job(cur, mapping['job'], row, stages=(1, 2, 3, 4))['stage']
        saved = row['data'].get('staff_mapping') or {}
        if saved.get('version') != mapping['version']:
            raise ValueError('The staged upload belongs to a different saved package.')
        old = saved.get('room_stages')
        if old:
            return old['protocol']
        if stage >= 4:
            return None
        saved['room_stages'] = dict(protocol=protocol, completed=[])
        cur.execute('''INSERT INTO app_settings(key,value,updated_at) VALUES(%s,'1'::jsonb,now())
            ON CONFLICT(key) DO NOTHING''', (MARKER_KEY + str(mapping['job']),))
    return protocol


def checkpoint(connect, job, event=None, *, provider=None):
    """Read only the current attempt's one exact path after its completed room turn."""
    from product_upload_staff_mapping import handoff_snapshot, require_job
    from product_upload_intake import Intakes
    from product_upload_services import Dropbox
    # Legacy jobs keep their original verification path without a new intake
    # dependency. Only an authenticated, source-bound arm writes this marker.
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT value FROM app_settings WHERE key=%s', (MARKER_KEY + str(job['id']),))
        if not cur.fetchone():
            return None
    row, saved = handoff_snapshot(connect, job)
    state = saved.get('room_stages') if row else None
    if not state:
        raise ValueError('The saved room stages no longer match this upload. Preserve its files and review the existing chat.')
    index = len(state['completed'])
    protocol = state['protocol']
    status = dict(version=VERSION, index=index)
    if index >= 3 or not isinstance(event, dict):
        return status
    stage = protocol['stages'][index]
    if event.get('id') != stage['id'] or event.get('index') != index:
        return status
    if event.get('complete') is not True:
        if event.get('state') in ('attention', 'uncertain', 'sending'):
            return dict(status, pending='The current room prompt needs attention in the existing chat; no prompt or image will be repeated.')
        return status
    path = saved['folder'] + '/' + stage['filename']
    meta = (provider or Dropbox()).metadata_if_present(path)
    if not meta:
        return dict(status, pending='Waiting for the current room’s Dropbox save; no new image will be requested.')
    if (meta.get('path_display', '').casefold() != path.casefold()
            or meta.get('name') != stage['filename']
            or not all(meta.get(k) for k in ('id', 'rev', 'content_hash', 'size'))):
        raise ValueError('The current room save does not match its exact filename and folder.')
    # Lock again after provider IO; cancellation, a restart or another poll may
    # have superseded this snapshot. Pin receipts without touching remote files.
    with Intakes(connect).locked(str(row['id']), job['worker_actor']) as (current, cur):
        require_job(cur, job['id'], current, stages=(5,))
        latest = current['data'].get('staff_mapping') or {}
        actual = latest.get('room_stages') or {}
        if (latest.get('version') != saved['version'] or actual.get('protocol') != protocol
                or len(actual.get('completed', [])) != index):
            return status
        if meta['id'] in {item['id'] for item in actual['completed']} | {
                item['file_id'] for item in latest['originals'].values()}:
            raise ValueError('The room save reused another image’s file identity.')
        actual['completed'].append({k: meta[k] for k in ('id', 'rev', 'content_hash', 'size', 'name', 'path_display')})
    return dict(status, index=index + 1)
