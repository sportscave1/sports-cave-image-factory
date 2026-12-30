"""One empty room for a rejected Auto Ads stage, under the existing Ads lease."""
import time
from uuid import uuid4

from ads_companion_stages import stage_id


def _step(value):
    job = value['ad_studio']
    step = dict(id=job['id'], ad=value['upload'], version=job['version'],
                rooms=len(job['rooms']), outputs=2)
    if not job['rooms']:
        step.update(marker=job['marker'], prompt=job['prompt'], sent=job['sent'],
                    sentAt=job.get('sent_at'))
    return step


def _refresh_scene(result, index):
    """Use only the frozen footer and the winner already in the bound Ads chat."""
    from ads_refresh_distinct import active

    context = result.get('creative_refresh_context') or {}
    plan = context.get('refresh_plan') or {}
    headlines = plan.get('on_image_headlines') or []
    if (not active(plan) or result.get('campaign_type') != 'Instant Experience'
            or len(headlines) != 3 or not (context.get('source_winner') or {}).get('image_sha256')
            or f"Refresh {index+1} headline: {headlines[index]}" not in result['master_prompt'].splitlines()):
        raise ValueError('Check the saved Creative Refresh winner and footer before Photoshop placement.')
    return (
        f"Empty room for refresh {index+1}. Use the original WINNER_IE banner attached in this chat "
        "only for its room type, atmosphere and lighting. Keep the same room type. Change the camera "
        "position and room layout so this photograph differs from the winner and the other rooms. "
        "Do not reproduce any artwork or people. Keep the whole frame above the footer.\n"
        "Full-width opaque near-black footer, bottom 18–20%, thin muted-gold separator, 64–72 px "
        "side margins. Two centred lines only, no supporting text. "
        f"Line 1 exactly “{headlines[index]}” in 42–48 px regular ivory serif, antique-gold 100 "
        "with a fine underline beneath the number only. Line 2 exactly “CLAIM YOUR EDITION” "
        "in 26–28 px antique gold.")


def _start(value, index):
    from mockup_studio import _master, _portrait, admin
    from mockup_studio_prompts import ADS, ad_scene, room_prompt
    from ads_companion_stages import _standard
    from product_upload_services import Dropbox
    from os_accounts import DEFAULT_STORE
    from design_publish_ad import COVERS

    try:
        admin(DEFAULT_STORE.get_user(value['requester']))
    except PermissionError as exc:
        raise ValueError('An administrator is required for Photoshop placement.') from exc
    pid = value.get('product_gid') or value['result']['product_id']
    if str(pid).isdigit():
        pid = 'gid://shopify/Product/' + str(pid)
    store = Dropbox()
    source = _master(store, pid)
    portrait = _portrait(store, source)
    if value.get('source') == 'creative_refresh':
        scene = _refresh_scene(value['result'], index)
    else:
        scene = ad_scene(_standard(value['result']['master_prompt'])[1][index], portrait)
    seed = uuid4().hex
    marker = f'SC_STUDIO_{seed}_{index+1}_0'
    folder = store.context['root_path'].rstrip('/') + '/Mockup Studio/Ads/' + seed
    return dict(id=seed, version=uuid4().hex, index=index, name=list(COVERS.values())[index],
                pid=pid, source=source, portrait=portrait, mode=ADS, review=False,
                folder=folder, rooms=[], outputs=[], sent=False, marker=marker,
                prompt=room_prompt(marker, scene, portrait))


def recover_export(value, payload):
    """Keep the export retired. Place missing slots under the existing Ads lease."""
    from ads_partial_delivery import refresh_rejections
    from design_publish_ad import CHAT, COVERS

    slots = refresh_rejections(value)
    receipts = value.get('artifacts') or {}
    required = {'ad_copy.csv', *(name for i, name in enumerate(COVERS.values()) if i not in slots)}
    if (not slots or not value.get('resume_token') or not CHAT.fullmatch(value.get('chat_url', ''))
            or not all(all(receipts.get(name, {}).get(k) for k in ('id', 'rev', 'hash', 'size'))
                       for name in required)):
        raise ValueError('Check original refresh exports before Photoshop placement.')
    if not value.get('ad_studio'):
        value['ad_studio'] = dict(_start(value, slots[0]), held_index=4)
        value.update(last_chat_activity_at=time.time(),
                     detail=f'Image {slots[0]+1} · Waiting for the saved export and an empty chat editor')
    job = value['ad_studio']
    if job['index'] != slots[0] or job.get('held_index') != 4:
        raise ValueError('The saved Photoshop cover changed.')
    if time.time() - value['last_chat_activity_at'] > 3600:
        raise ValueError('Check the original export chat and Photoshop before resuming.')
    value['cover_alert'] = f"Image {slots[0]+1} of 3 · Photoshop fallback"
    return dict(payload, export_studio=_step(value))


def checkpoint(value, event):
    index = value['cover_index']
    proof = event.get('cover_stage') or {}
    bound = (isinstance(proof, dict) and proof.get('index') == index
             and proof.get('id') == stage_id(value['upload'], index)
             and value.get('chat_url') and event.get('chat_url') == value['chat_url'])
    if not value.get('ad_studio'):
        if (not bound or value.get('posting_id')
                or event.get('state') not in ('submitted', 'blocked')
                or event.get('ad_outcomes') is not True or event.get('finished') is not True
                or event.get('generating') is not False or proof.get('unavailable') is not True
                or proof.get('complete') is not False or proof.get('providerRejected') is not True):
            return None
        now = time.time()
        if value['stage'] == 'opening':
            value.pop('prompt', None)
            value.pop('handoff_pending', None)
            value.update(stage='generating', generation_started_at=now,
                         timed_stage='generating', stage_started_at=now)
        # An older Companion may already have skipped a rejected draft. Repair
        # only confirmed failed reviews, under the current blocked turn's hold.
        failed = value.get('review_failed_covers') or {}
        missing = value.get('unavailable_covers') or {}
        target = next((i for i in range(index) if failed.get(str(i)) is True
                       and str(i) in missing and str(i) not in value.get('studio_covers', {})), index)
        value['ad_studio'] = dict(_start(value, target), held_index=index)
        value.update(last_chat_activity_at=now, detail=f'Image {target+1} blocked · preparing black frame')
        value.pop('draft_blocked', None)
    job = value['ad_studio']
    if job.get('held_index', job['index']) != index:
        raise ValueError('The Photoshop checkpoint does not match this cover.')
    if time.time() - value['last_chat_activity_at'] > 3600:
        raise ValueError('Check the saved room and Photoshop before resuming this cover.')
    value['cover_alert'] = f"Image {job['index']+1} of 3 · Photoshop fallback"
    reply = dict(id=value['upload'], stage='generating', studio=_step(value))
    if job['rooms'] and job.get('sent'):
        # Another queued ad can replace the desktop's current-job pointer.
        # Restore observation only from the pinned tab and its own journal.
        from design_publish_ad import _source_token
        reply['studio_resume'] = dict(receipt=_source_token(value['upload']), chat=value['chat_url'],
                                      marker=job['marker'], stage=stage_id(value['upload'], index), index=index)
        if value.get('resume_token') and not bound:
            value['detail'] = (f"Image {job['index']+1} · Waiting for Companion to reconnect the saved Photoshop room"
                               if not event.get('chat_url') else
                               f"Image {job['index']+1} · Checking original Ads stage before Photoshop")
        contact = event.get('studio_contact')
        if isinstance(contact, dict) and contact.get('id') == value['upload']:
            reason = contact.get('reason')
            if reason in ('journal', 'tab', 'room', 'stage'):
                value['detail'] = f"Image {job['index']+1} · Reconnecting saved Photoshop room · {reason}"
        # Older clients retired deferred journals like cancelled jobs. Supply
        # only the frozen New Ads assignments for an explicit desktop repair.
        if (event.get('restore_stages') is True and value.get('resume_token')
                and value.get('source') == 'new_ads' and value.get('reference')
                and not value.get('posting_id')):
            from ads_companion_queue import frozen_reference
            from ads_companion_stages import build
            from design_publish_ad import delivery_prompt
            original = frozen_reference(value, value['reference'])
            prompt = delivery_prompt(value['result'], original, value['folder'], value['upload'])
            reply['studio_resume']['protocol'] = build(dict(value, prompt=prompt))
    return reply


def _ad_room(data):
    """Keep the complete frame and footer when the provider returns a larger square."""
    from io import BytesIO
    from PIL import Image

    if not 0 < len(data) <= 15 * 1024**2:
        raise ValueError('Invalid room file size.')
    with Image.open(BytesIO(data), formats=('JPEG', 'PNG', 'WEBP')) as room:
        if room.width != room.height or not 768 <= room.width <= 4096 or getattr(room, 'is_animated', False):
            raise ValueError('Ads require a single full-size square room.')
        if room.width == 1024:
            return data
        out = BytesIO()
        room.convert('RGB').resize((1024, 1024), Image.Resampling.LANCZOS).save(out, 'PNG')
        return out.getvalue()


def transfer(value, requester, event, data):
    from io import BytesIO
    from PIL import Image
    import mockup_studio as studio
    from ads_companion_transfer import save_artifact, content_hash
    from design_publish_ad import COVERS
    from product_upload_services import Dropbox

    studio.admin(requester)
    job = value['ad_studio']
    studio._match(job, event)
    index = job['index']
    held = job.get('held_index', index)
    export = held == 4 and (value.get('blocked_collection') or {}).get('photoshop')
    if export:
        from ads_partial_delivery import refresh_rejections
        if refresh_rejections(value)[:1] != [index]:
            raise ValueError('The rejected export slot changed.')
    if (event['ad'] != value['upload'] or held != value['cover_index'] or value.get('posting_id')
            or not (export or 0 <= index <= held < 3) or job['name'] in value.get('artifacts', {})
            or job['name'] != list(COVERS.values())[index] or value['stage'] != 'generating'):
        raise ValueError('The active cover changed.')
    action = event['action']
    if action == 'poll':
        return _step(value)
    if action == 'plan':
        plan = studio._plan(job, single=True)
        plan['ad_frame'] = True
        job['planned'] = True
        value['detail'] = f'Photoshop · placing the approved master in image {index+1}'
        return plan
    if action == 'send' and not job['rooms'] and not job['sent']:
        job.update(sent=True, sent_at=int(time.time()))
        value['detail'] = f'Generating the black-frame room for image {index+1}'
    elif action == 'room' and not job['rooms'] and job['sent'] and event.get('marker') == job['marker']:
        job['rooms'].append(studio._file(job, _ad_room(data), False))
        value['detail'] = f'Photoshop · placing the approved master in image {index+1}'
    elif action == 'review' and job.get('planned'):
        job['review_opened'] = True
        value['detail'] = f'Check the frame corners for image {index+1} on the paired desktop'
    elif action == 'output' and job.get('planned') and event.get('slot') == 2:
        with Image.open(BytesIO(data)) as output:
            if output.size != (1024, 1024) or output.format != 'JPEG':
                raise ValueError('Invalid Photoshop cover.')
            output.load()
        digest = content_hash(data)
        if (not data or digest == job['rooms'][0]['content_hash']
                or any(r['hash'] == digest for r in value.get('artifacts', {}).values())
                or studio._master(Dropbox(), job['pid']) != job['source']):
            raise ValueError('Duplicate image or changed master.')
        save_artifact(value, job['name'], 'studio-' + job['id'], data)
        value.setdefault('studio_covers', {})[str(index)] = dict(
            room=job['rooms'][0]['id'], source=job['source']['id'], rev=job['source']['rev'])
        value.pop('ad_studio')
        value.pop('cover_alert', None)
        if export:
            blocker = value['blocked_collection']
            blocker['excluded'].remove(job['name'])
            value.setdefault('recovered_rejections', {})[str(index)] = value['unavailable_covers'].pop(str(index))
            value.update(last_chat_activity_at=time.time(), detail=f'Photoshop image {index+1} verified and saved')
            if not blocker['excluded']:
                value.pop('blocked_collection')
                value.pop('unavailable_covers')
                value.update(stage='failed', recovery_checked_version=1, recovered_set_ready=True,
                             detail='All three covers and copy saved. Review the recovered set before pressing Play to continue to Posting.')
            return {}
        if index < held:
            value['unavailable_covers'].pop(str(index))
            value['review_failed_covers'].pop(str(index))
        value.update(cover_index=held if index < held else index+1, last_chat_activity_at=time.time(),
                     detail=f'Photoshop image {index+1} verified and saved')
        return {}
    elif action == 'pause' and event.get('reason') in studio.ERRORS:
        message = studio.ERRORS[event['reason']]
        reason = event['reason']
        if reason == 'glass' and job.get('planned') and not job.get('review_opened'):
            job['review'] = True
            message = ('Could not verify all four inner frame edges. '
                       'Press Play to align the saved room on the paired desktop.')
        # A transient plan, poll or output transfer can fail before the
        # desktop receives an acknowledgement. Never replay a room request.
        # Rotate the version so a late response cannot occupy a retried slot.
        if (reason == 'transfer' and job.get('sent') is False and not job['rooms']
                and not job.get('planned') and job.get('permit_retries', 0) < 2):
            # No send permit committed. The next poll must recheck the exact
            # draft and obtain a fresh permit. A late old permit cannot win.
            retries = job.get('permit_retries', 0) + 1
            job.update(permit_retries=retries, version=uuid4().hex)
            value.update(last_chat_activity_at=time.time(),
                         detail=f'Image {index+1} · Rechecking unsent room request ({retries}/2)')
            return {}
        saved_room = job.get('sent') and len(job['rooms']) == 1
        retryable = reason == 'transfer' or (reason in ('photoshop', 'host') and job.get('planned'))
        if saved_room and retryable and not job.get('review') and not job.get('review_opened'):
            retries = job.get('placement_retries', 0)
            if retries < 2:
                operation = 'transfer' if reason == 'transfer' else 'placement'
                job.update(placement_retries=retries+1, planned=False, version=uuid4().hex)
                value.update(last_chat_activity_at=time.time(),
                             detail=f'Image {index+1} · Retrying saved Photoshop {operation} ({retries+1}/2)')
                return {}
        if reason == 'transfer' and job.get('sent') is False and not job['rooms']:
            message = 'Room request still unsent. Keep the draft open and press Play to resume.'
        elif reason == 'transfer' and not job['rooms']:
            message = 'Room transfer or image validation failed. Keep the room chat open to retry.'
        value.update(stage='failed', recovery_checked_version=1,
                     detail=f"Image {index+1} · " + message)
    else:
        raise ValueError('Unexpected Ads Studio event.')
    job['version'] = uuid4().hex
    value['last_chat_activity_at'] = time.time()
    return {} if value['stage'] == 'failed' else _step(value)
