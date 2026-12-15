"""Companion-owned room turns; ChatGPT retains conversion, Dropbox and Shopify work."""
import hashlib
import json
import re

LABELS = ('Man Cave', 'Office', 'Living Room')
ROLES = ('man-cave', 'office', 'living-room')
VERSION = 2
MARKER_KEY = 'staff_upload_rooms:'


def creative_text(text):
    """Keep creative requirements, replacing multi-card execution instead of appending rivals."""
    from product_upload_lifestyle import INSTRUCTIONS, unified_instructions
    from product_upload_scene_execution import CREATIVE_FEEDBACK
    text = unified_instructions(text)
    menu = INSTRUCTIONS.partition('### Camera positions')[2].partition('### Composition rules')[0]
    text = text.replace('### Camera positions' + menu, '')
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
    text = text.replace(CREATIVE_FEEDBACK, 'Record creative differences as advisory notes; keep this returned image without regeneration.')
    text = re.sub(r'(?m)^# SPORTS CAVE — ULTIMATE 3-MOCKUP MASTER V6$', '', text)
    # Saved standalone overrides can carry the former three-card controller.
    workflow = re.compile(r'continue automatically|continue to (?:card|the next)|'
                          r'generate (?:all three|three|card [123])|three-card workflow|'
                          r'(?:write|output) (?:exactly )?three .*?prompts|'
                          r'generation sequence is controlled|ChatGPT controls this conversation', re.I)
    text = '\n'.join(' '.join(part for part in re.split(r'(?<=[.!?;]) +', line)
                              if not workflow.search(part)) for line in text.splitlines())
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def staged_views(texts):
    """Resolve the camera once per card, retaining the job's shuffled order."""
    import mockup_product_prompts as scenes
    from product_upload_scene_execution import selected_value
    presets = scenes.ANGLES[:3]
    views = dict(zip(presets, (
        'Front-on (0 degrees). Centre the lens directly opposite the frame at eye level. Both edges appear equally tall.',
        'Camera 20 degrees LEFT of centre looking right. Show the left side of the frame nearer and taller, with the wall receding to the right.',
        'Camera 20 degrees RIGHT of centre looking left. Show the right side of the frame nearer and taller, with the wall receding to the left.',
    )))
    selected = [selected_value(text, 'Selected camera angle') for text in texts]
    spare = iter(angle for angle in presets if angle not in selected)
    used = set()
    for text, angle in zip(texts, selected):
        choice = angle if angle and angle not in used else next(spare)
        used.add(choice)
        if angle in views or (choice != angle and angle in scenes.ANGLE_GUIDANCE):
            text = text.replace(scenes.ANGLE_GUIDANCE[angle], '')
        line = 'Selected camera angle: ' + views.get(choice, choice)
        if angle:
            text = re.sub(r'(?m)^Selected camera angle:[^\n]*$', lambda _: line, text)
        else:
            text += '\n' + line
        yield text


def build(product, instructions, texts, *, reference, files, finish):
    from product_upload_scene_execution import visual_brief
    import mockup_product_prompts as scenes
    if len(texts) != 3 or any(not str(text).strip() for text in texts):
        raise ValueError('Three saved room briefs are required for staged uploads.')
    stages = []
    for index, (label, role, text) in enumerate(zip(LABELS, ROLES, staged_views(texts)), 1):
        filename = next(item['filename'] for item in files if item['role'] == role)
        body = (f'Run this Product Uploads workflow for {json.dumps(product, ensure_ascii=False)} — {label} only.\n\n'
                'The Companion controls the stages in this SAME conversation. This message authorises ONE image-generation call for this room only, with one requested output. '
                'If the image tool has an output-count field, set it to 1. '
                'Use only the marked IMAGE TOOL BRIEF as the image tool’s non-empty visual prompt; keep stage markers outside that tool call. '
                'Generate now using ONLY the original black-frame attachment supplied with THIS message. Do not use an earlier room image as a reference. '
                'Do not generate other rooms, variations, a strip, collage or corrective renders. '
                'Do not convert, save to Dropbox, upload to Shopify or automatically continue to another room. '
                'Those actions belong to the fourth message after all three images have been generated. '
                'These single-stage execution rules replace the old automatic three-card sequence in project guides.\n\n'
                + reference + '\n\n'
                + visual_brief(index, label, creative_text(text), known_rooms=scenes.ROOMS[scenes_key(index)],
                               shared=creative_text(instructions)) + '\n\n'
                'Keep this single returned original available in this conversation for the fourth message. '
                'Creative differences are advisory; keep the returned image without regeneration. '
                'Do not search old chats or old room files. Respect actual tool safety decisions and required approvals. '
                'If no image was returned, report the precise failure and do not claim this stage completed.\n')
        identity = hashlib.sha256(body.encode()).hexdigest()
        marker = 'SC_UPLOAD_STAGE: ' + identity
        completion = 'SC_ROOM_GENERATED: ' + identity
        stages.append(dict(id=identity, marker=marker, complete=completion, role=role, filename=filename,
                           prompt=marker + '\n' + body + '\nOnly after the image has been returned, end with exactly this line:\n'
                           + completion + '\nEnd your response. The Companion sends the next stage.'))
    # Preserve the complete existing conversion/save/Shopify/handoff body exactly.
    # Message four carries text only; all three originals are already in this chat.
    identity = hashlib.sha256(finish.encode()).hexdigest()
    marker = 'SC_UPLOAD_STAGE: ' + identity
    stages.append(dict(id=identity, marker=marker, role='shopify', text_only=True, prompt=marker + '\n'
                       'The three room originals have been generated one at a time in this SAME conversation. '
                       'Use those originals and the five existing core WebPs. Do not generate any images. '
                       'Execute the complete existing workflow below in order, from conversion and Dropbox saving through Shopify and the final handoff.\n\n'
                       + finish))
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
        saved['room_stages'] = dict(protocol=protocol, completed=[], recovery_enabled=protocol['version'] == 2)
        cur.execute('''INSERT INTO app_settings(key,value,updated_at) VALUES(%s,'1'::jsonb,now())
            ON CONFLICT(key) DO NOTHING''', (MARKER_KEY + str(mapping['job']),))
    return protocol


def checkpoint(connect, job, event=None, *, provider=None):
    """Checkpoint generated originals; retain saved-file checks only for legacy v1 runs."""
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
    status = dict(version=protocol['version'], index=index)
    recovery = state.get('recovery_enabled') and protocol['version'] == 2
    if recovery:
        from product_upload_room_recovery import ticket, verified_room, recovery_status, REVIEW
        if any('pin' in item for item in state['completed']):
            status = recovery_status(status, state, provider or Dropbox(), saved)
            if status.get('hold') and not (index < 3 and state.get('plate_only') and 'held' in state):
                return status
        if index < 3:
            stage = protocol['stages'][index]
            matching = isinstance(event, dict) and event.get('index') == index and event.get('id') == stage['id']
            failure = event.get('failure') if matching else None
            if ('held' not in state and failure in ('refusal', 'fault')
                    and event.get('image') is False and event.get('complete') is False):
                request = ticket(saved, index, failure)
                if request and (provider or Dropbox()).metadata_if_present(saved['folder'] + '/' + stage['filename']):
                    request = None  # An existing output must never become a replacement target.
                with Intakes(connect).locked(str(row['id']), job['worker_actor']) as (current, cur):
                    require_job(cur, job['id'], current, stages=(5,))
                    latest = current['data']['staff_mapping']
                    actual = latest['room_stages']
                    if latest['version'] != saved['version'] or actual != state:
                        return dict(status, hold=True)
                    actual['held'] = request
                state['held'] = request
            if 'held' in state:
                request = state['held']
                waiting = dict(status, hold=True, pending=REVIEW, room_ticket=request)
                if request and event and event.get('plate_client') == 1:
                    waiting['source_path'] = saved['source']['path_display']
                    waiting['pending'] = f"{LABELS[index]} · Companion preparing empty frame and Photoshop placement"
                    if event.get('review') is True:
                        waiting['pending'] = f"{LABELS[index]} · Check Companion for empty frame or Photoshop review"
                if request:
                    from product_upload_live_refresh import check_master
                    try:
                        check_master(provider or Dropbox(), saved)
                    except ValueError:
                        return dict(status, hold=True, pending='PSD identity changed. Manual review required.')
                if (not request or not matching or failure != request['failure'] or not event.get('receipt')
                        or event.get('image') is not False or event.get('complete') is not False):
                    return waiting
                meta = verified_room(provider or Dropbox(), saved, request, event['receipt'])
                if not meta:
                    return waiting
    if index >= 3:
        if protocol['version'] == 2:
            finish = protocol['stages'][3]
            resume = saved.get('shopify_resume') or {}
            finish_ids = {finish['id']}
            if resume.get('text_only'):
                finish_ids.add(resume['id'])
            if (not state.get('finish_submitted') and isinstance(event, dict)
                    and event.get('index') == 3 and event.get('id') in finish_ids
                    and event.get('submitted') is True):
                with Intakes(connect).locked(str(row['id']), job['worker_actor']) as (current, cur):
                    require_job(cur, job['id'], current, stages=(5,))
                    latest = current['data'].get('staff_mapping') or {}
                    actual = latest.get('room_stages') or {}
                    if (latest.get('version') == saved['version'] and actual.get('protocol') == protocol
                            and len(actual.get('completed', [])) == 3):
                        actual['finish_submitted'] = True
                        state['finish_submitted'] = True
            status['finish_submitted'] = bool(state.get('finish_submitted'))
        return status
    if not isinstance(event, dict):
        return status
    stage = protocol['stages'][index]
    if event.get('id') != stage['id'] or event.get('index') != index:
        return status
    if recovery and 'held' in state:
        pass  # Only the verified native receipt above can release this slot.
    elif event.get('complete') is not True:
        if event.get('state') in ('attention', 'uncertain', 'sending'):
            return dict(status, pending='The current room prompt needs attention in the existing chat; no prompt or image will be repeated.')
        return status
    elif protocol['version'] == 2:
        if event.get('image') is not True:
            return dict(status, pending='Waiting for the returned room image in this chat; no generation will be repeated.')
        meta = dict(id=stage['id'], role=stage['role'], filename=stage['filename'], generated=True)
    else:
        # Existing v1 runs still save each room before advancing. Never reinterpret
        # their stored checkpoints as this new generation-only sequence.
        path = saved['folder'] + '/' + stage['filename']
        meta = (provider or Dropbox()).metadata_if_present(path)
        if not meta:
            return dict(status, pending='Waiting for the current room’s Dropbox save; no new image will be requested.')
        if (meta.get('path_display', '').casefold() != path.casefold()
                or meta.get('name') != stage['filename']
                or not all(meta.get(k) for k in ('id', 'rev', 'content_hash', 'size'))):
            raise ValueError('The current room save does not match its exact filename and folder.')
        meta = {k: meta[k] for k in ('id', 'rev', 'content_hash', 'size', 'name', 'path_display')}
    # A verified empty-frame client continues with empty rooms only. Never
    # reattach refused artwork, including on a lost response or legacy tick.
    plate_only = recovery and 'held' in state and 'pin' in meta and (
        state.get('plate_only') or (event.get('plate_client') == 1 and event.get('receipt', {}).get('empty_frame') is True))
    following = None
    if plate_only and index < 2:
        following = ticket(saved, index+1, 'plate_only')
        if following and (provider or Dropbox()).metadata_if_present(saved['folder'] + '/' + following['filename']):
            following = None
    # Recheck ownership before recording progress. No remote files are changed.
    with Intakes(connect).locked(str(row['id']), job['worker_actor']) as (current, cur):
        require_job(cur, job['id'], current, stages=(5,))
        latest = current['data'].get('staff_mapping') or {}
        actual = latest.get('room_stages') or {}
        if (latest.get('version') != saved['version'] or actual.get('protocol') != protocol
                or len(actual.get('completed', [])) != index or actual != state):
            return status
        if protocol['version'] == 1 and meta['id'] in {item['id'] for item in actual['completed']} | {
                item['file_id'] for item in latest['originals'].values()}:
            raise ValueError('The room save reused another image’s file identity.')
        actual.pop('held', None)
        actual['completed'].append(meta)
        if plate_only:
            actual['plate_only'] = True
            if index < 2:
                actual['held'] = following
    advanced = dict(version=protocol['version'], index=index + 1)
    if plate_only and index < 2:
        return dict(advanced, hold=True, pending='Photoshop placement verified · preparing next empty frame')
    if recovery and any('pin' in item for item in actual['completed']):
        return recovery_status(advanced, actual, provider or Dropbox(), saved)
    return advanced
