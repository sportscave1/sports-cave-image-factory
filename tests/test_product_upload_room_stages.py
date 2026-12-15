"""Single-room composition and real disposable SQL checkpoints; cloud providers simulated."""
from copy import deepcopy
from uuid import uuid4
from unittest.mock import Mock

import pytest

from product_upload_chat_handoff import CORE, prepare
from product_upload_lifestyle import INSTRUCTIONS
from product_upload_room_stages import arm, creative_text
from tests.test_product_upload_package import saved_row
from tests.test_product_upload_staff_mapping import database, env, setup, ADMIN


def handoff(monkeypatch, row=None, job=None, *, custom=False):
    row = deepcopy(row or saved_row())
    row['mode'] = 'UPDATE' if row['data'].get('live_media_update') else 'LIVE'
    row['data']['name'] = 'Synthetic artwork'
    output = saved_row()['data']['upload_operation']['output']
    result = dict(product_name='Synthetic artwork', sport_category='Motorsport Wall Art',
                  product_image_manifest=output['manifest'])
    receipt = dict(destination=output['folder'], export_fingerprint='fixture',
                   generation_receipt='fixture',
                   successes=[item for item in output['files'] if item['metadata']['name'].removesuffix('.webp') in CORE])
    texts = ['Selected room: ' + room + '\nSelected wall colour: ' + colour +
             '\nSelected camera angle: Straight on\nKeep my custom bronze lamp.'
             for room, colour in zip(('Whiskey lounge / gentleman’s retreat', 'Executive office', 'Minimal bedroom'),
                                    ('charcoal', 'ivory', 'sand'))]
    monkeypatch.setattr('prompt_store.get_prompt', lambda key, default, **kw:
                        default + ('\nKEEP_CUSTOM_SAVED_COMMERCIAL_INSTRUCTIONS' if custom else ''))
    result = prepare(result, row, receipt, 'Legacy complete three-room brief',
                     staff_job=str(job or uuid4()), room_specs=(INSTRUCTIONS + '\nKeep custom 92 cm width.', texts))
    return result, output


def test_live_media_refresh_reuses_room_protocol_and_preserves_live_mapping(monkeypatch):
    row = deepcopy(saved_row())
    target = 'gid://shopify/Product/998899'
    row['data'].update(live_media_update=str(uuid4()), metadata=dict(shopify_product_id=target))
    result, _ = handoff(monkeypatch, row)
    stages = result['room_stages']['stages']
    assert [s['role'] for s in stages] == ['man-cave','office','living-room','shopify']
    finish = stages[-1]['prompt']
    assert target in finish and result['staff_mapping']['ready_tag'] in finish
    assert 'Do not move, remap' in finish and 'Never create a product in Update Existing mode' in finish
    assert 'Activate and publish that same product' not in finish


@pytest.mark.parametrize('custom', [False, True])
def test_three_generation_only_turns_then_complete_unchanged_text_only_finish(monkeypatch, custom):
    result, output = handoff(monkeypatch, custom=custom)
    protocol = result['room_stages']
    assert protocol['version'] == 2
    assert len(protocol['stages']) == 4
    assert [x['role'] for x in protocol['stages']] == ['man-cave', 'office', 'living-room', 'shopify']
    for index, stage in enumerate(protocol['stages'][:3]):
        text = stage['prompt']
        assert ('Front-on (0 degrees)', '20 degrees LEFT', '20 degrees RIGHT')[index] in text
        assert '### Camera positions' not in text
        assert 'ONE image-generation call for this room only' in text
        assert 'output-count field, set it to 1' in text
        assert 'original black-frame attachment supplied with THIS message' in text
        assert 'Do not convert, save to Dropbox, upload to Shopify or automatically continue' in text
        assert 'Creative differences are advisory' in text
        assert 'Keep my custom bronze lamp.' in text and 'Keep custom 92 cm width.' in text
        assert 'lossless WebP, method 1' not in text
        assert 'SAVE THIS ONE RESULT' not in text
        assert stage['complete'] == 'SC_ROOM_GENERATED: ' + stage['id']
        assert stage['filename'] == stage['role'] + '.webp'
        assert text.count('Selected room:') == 2  # Resolved header plus this saved card.
        assert 'GENERATE ALL THREE' not in text and 'Immediately continue to Card 2' not in text
        assert 'three complete standalone prompts' not in text
        for other in protocol['stages'][:3]:
            if other is not stage:
                assert other['filename'] not in text
        assert text.endswith('The Companion sends the next stage.')
    assert 'Make this unmistakably a bedroom' in protocol['stages'][2]['prompt']
    shopify = protocol['stages'][3]['prompt']
    assert 'Use Shopify staged uploads first' in shopify
    assert 'stagedUploadsCreate' in shopify and 'resourceUrl' in shopify
    assert 'originalSource set to the fresh URL' not in shopify
    start = 'STEP 2 — CONVERT THE THREE LIFESTYLE ORIGINALS FOR WEB USE'
    existing = result['prompt'][result['prompt'].index(start):]
    assert shopify[shopify.index(start):] == existing  # Exact complete suffix, no rewriting or omissions.
    if custom:
        assert 'KEEP_CUSTOM_SAVED_COMMERCIAL_INSTRUCTIONS' in shopify
    assert protocol['stages'][3]['text_only'] is True
    assert 'shopify_files' not in protocol['stages'][3]
    assert 'Companion supplies all eight' not in shopify
    assert 'filename explicitly set to the exact manifest filename' in shopify  # Original transfer section retained.
    assert 'Do not generate any images.' in shopify
    assert result['staff_mapping']['ready_tag'] in shopify
    assert output['folder'] + '/WEBP' in shopify


def test_saved_workflow_blocks_are_removed_not_layered_over_creative_customisations():
    text = creative_text(INSTRUCTIONS + '\nKeep cobalt walls, low camera and 92 cm width.')
    assert 'Keep cobalt walls, low camera and 92 cm width.' in text
    assert 'automatically' not in text
    assert 'THREE FULLY INDEPENDENT GENERATION PROMPTS' not in text
    assert 'PREMIUM CLEAR GLAZING' in text and 'ABSOLUTE PRODUCT AND ARTWORK LOCK' in text
    assert 'CARD 2 — OFFICE SCENE LIBRARY' not in text
    assert 'Keep the antique desk.' in creative_text('# 2. CUSTOM OFFICE COMPOSITION\nKeep the antique desk.')
    assert 'Keep cobalt walls.' in creative_text('Keep cobalt walls. Continue automatically to Card 2.')


def setup_staged(env, monkeypatch, *, legacy=False):
    import product_upload_staff_queue as queue
    import product_upload_services as services
    import product_upload_staff_mapping as mapping
    from pathlib import Path
    service, key, original, listing = setup(env, arrived=False)
    store, sql, provider = env
    root = Path(__file__).resolve().parents[1]
    for name in ('20261117110000_product_upload_staff_queue.sql', '20261118070000_product_upload_manual_restart.sql'):
        sql.execute((root / 'migrations' / name).read_text(encoding='utf-8'))
    monkeypatch.setattr(queue, 'connect', store.connect)
    monkeypatch.setattr(services, 'Dropbox', lambda: provider)
    monkeypatch.setattr('os_accounts.DEFAULT_STORE.get_user', lambda _: ADMIN)
    job = queue.enqueue({'id':'staff-fixture'}, original, 'Synthetic artwork', 'Motorsport')
    token = queue.pair(ADMIN)
    assert queue.tick(token, {})['job']['id'] == str(job)
    queue.advance(job, ADMIN['id'], 1, intake=key)
    row = store.read(key, ADMIN['id'])
    result, output = handoff(monkeypatch, row, job)
    if legacy:
        protocol = result['room_stages']
        protocol['version'] = 1
        for stage in protocol['stages'][:3]:
            stage['complete'] = 'SC_ROOM_SAVED: ' + stage['id']
        from product_upload_shopify_transfer import prompt
        stage = protocol['stages'][3]
        stage['prompt'] = stage['marker'] + '\n' + prompt(result['prompt'][result['prompt'].index('STEP 3 — COMPLETE THE EXISTING DROPBOX WEBP FOLDER'):])
        stage.pop('text_only')
        stage['shopify_files'] = True
    assert mapping.arm(store.connect, key, ADMIN['id'], result['staff_mapping'])
    assert arm(store.connect, key, ADMIN['id'], result['staff_mapping'], result['room_stages']) == result['room_stages']
    for item in output['files']:
        if item['metadata']['name'].removesuffix('.webp') in CORE:
            provider.files[item['metadata']['path_display']] = deepcopy(item['metadata'])
    queue.advance(job, ADMIN['id'], 4)
    verify = Mock()
    monkeypatch.setattr(queue, 'verify', verify)
    assert queue.tick(token, {'id':str(job), 'state':'submitted'})['job']['room_stage']['index'] == 0
    return queue, token, str(job), key, result, output, verify


def test_exact_current_room_saves_advance_once_then_chatgpt_shopify_verification_resumes(env, monkeypatch):
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch, legacy=True)
    store, sql, provider = env
    originals = deepcopy(provider.files)
    stages = result['room_stages']['stages']
    def tick(index, **extra):
        return queue.tick(token, {'id':job, 'state':'submitted',
                                 'room_stage':dict(id=stages[index]['id'], index=index, complete=True, **extra)})['job']['room_stage']
    # Out-of-order and missing saves cannot start the next room.
    assert tick(2)['index'] == 0
    assert tick(0)['index'] == 0
    assert 'pending' in tick(0)
    verify.assert_not_called()
    for index, stage in enumerate(stages[:3]):
        item = next(x['metadata'] for x in output['files'] if x['metadata']['name'] == stage['filename'])
        provider.files[item['path_display']] = deepcopy(item)
        status = tick(index)
        assert status['index'] == index + 1
        state = store.read(key, ADMIN['id'])['data']['staff_mapping']['room_stages']
        assert len(state['completed']) == index + 1
        assert state['completed'][-1]['id'] == item['id']
        if index < 2:
            verify.assert_not_called()
            # Lost acknowledgement / replay returns the already advanced state.
            assert tick(index)['index'] == index + 1
    verify.assert_called_once()
    assert all(provider.files[path] == value for path, value in originals.items())
    # Subsequent stage polling cannot erase verified publication, replace the
    # mapping checkpoint or continually reset its progress timestamp.
    queue.advance(job, ADMIN['id'], 5, 'Shopify published · mapping pending',
                  storefront='https://fixture.example/products/artwork')
    before = queue.worker_job(job, ADMIN['id'])
    queue.tick(token, {'id':job, 'state':'submitted', 'room_stage':None})
    after = queue.worker_job(job, ADMIN['id'])
    assert (after['message'], after['storefront'], after['updated_at']) == (
        before['message'], before['storefront'], before['updated_at'])


def test_uncertain_send_and_cancellation_preserve_completed_work_without_advance(env, monkeypatch):
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch)
    store, sql, provider = env
    stage = result['room_stages']['stages'][0]
    event = dict(id=job, state='submitted', room_stage=dict(id=stage['id'], index=0, complete=False, state='uncertain'))
    assert queue.tick(token, event)['job']['room_stage']['index'] == 0
    verify.assert_not_called()
    before = deepcopy(provider.files)
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)', (queue.CANCEL_KEY + job, '{}'))
    assert queue.tick(token, event).get('stop', {}).get('id') == job
    assert store.read(key, ADMIN['id'])['data']['staff_mapping']['room_stages']['completed'] == []
    assert provider.files == before


def test_generated_images_advance_without_dropbox_reads_then_fourth_prompt_owns_all_saves(env, monkeypatch):
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch)
    store, sql, provider = env
    before = deepcopy(provider.files)
    metadata = Mock(side_effect=AssertionError('No room is saved or inspected before the fourth message'))
    provider.metadata_if_present = metadata
    stages = result['room_stages']['stages']
    def tick(index, **extra):
        return queue.tick(token, dict(id=job, state='submitted', room_stage=dict(
            id=stages[index]['id'], index=index, complete=True, **extra)))['job']['room_stage']
    assert tick(2, image=True)['index'] == 0
    assert tick(0)['index'] == 0
    assert tick(0, image=False)['index'] == 0
    for index, stage in enumerate(stages[:3]):
        assert tick(index, image=True) == dict(version=2, index=index + 1)
        saved = store.read(key, ADMIN['id'])['data']['staff_mapping']['room_stages']['completed']
        assert len(saved) == index + 1
        assert saved[-1] == dict(id=stage['id'], role=stage['role'], filename=stage['filename'], generated=True)
        assert tick(index, image=True)['index'] == index + 1
        if index < 2: verify.assert_not_called()
    assert provider.files == before
    metadata.assert_not_called()
    verify.assert_not_called()  # No Shopify preflight before message four is actually submitted.
    status = queue.tick(token, dict(id=job, state='submitted', room_stage=dict(
        id=stages[0]['id'], index=3, submitted=True)))['job']['room_stage']
    assert status['finish_submitted'] is False
    verify.assert_not_called()
    status = queue.tick(token, dict(id=job, state='submitted', room_stage=dict(
        id=stages[3]['id'], index=3, submitted=True)))['job']['room_stage']
    assert status['finish_submitted'] is True
    verify.assert_called_once()
    from product_upload_shopify_transfer import payload
    with pytest.raises(ValueError, match='text-only'):
        payload(token, job, stages[3]['id'])


def test_fourth_prompt_recovery_stays_text_only_and_preserves_its_original_body(env, monkeypatch):
    import json
    from product_upload_shopify_transfer import resume
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch)
    store, sql, provider = env
    stages = result['room_stages']['stages']
    for index, stage in enumerate(stages[:3]):
        queue.tick(token, dict(id=job, state='submitted', room_stage=dict(
            id=stage['id'], index=index, complete=True, image=True)))
    chat = 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b-sc-mockups-uploads/c/01234567-0123-0123-0123-0123456789ab'
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)', (queue.CHAT_KEY + job, json.dumps(chat)))
    queue.advance(job, ADMIN['id'], 7, 'ChatGPT reported an upload failure: SHOPIFY')
    sql.execute('SELECT updated_at FROM product_upload_staff_jobs WHERE id=%s', (job,))
    before = deepcopy(store.read(key, ADMIN['id'])['data'])
    resume(job, ADMIN, sql.fetchone()['updated_at'].isoformat())
    after = store.read(key, ADMIN['id'])['data']
    recovery = after['staff_mapping'].pop('shopify_resume')
    assert after == before
    assert recovery['text_only'] is True and recovery['chat_url'] == chat
    assert 'Companion supplies all eight' not in recovery['prompt']
    shopify = recovery['prompt']
    assert 'Generate no images.' in shopify
    assert 'Use Shopify staged uploads first' in shopify
    assert 'stagedUploadsCreate' in shopify and 'resourceUrl' in shopify
    assert 'originalSource set to the fresh URL' not in shopify
    start = 'STEP 2 — CONVERT THE THREE LIFESTYLE ORIGINALS FOR WEB USE'
    assert recovery['prompt'][recovery['prompt'].index(start):] == result['prompt'][result['prompt'].index(start):]
    polled = queue.tick(token, dict(id=job, state='submitted', shopify_resume=recovery['id'],
        room_stage=dict(id=recovery['id'], index=3, submitted=True)))
    assert polled['job']['room_stage']['finish_submitted'] is True


def test_legacy_dispatched_upload_keeps_its_existing_protocol(env, monkeypatch):
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch)
    store, sql, provider = env
    with store.locked(key, ADMIN['id']) as (row, cur):
        row['data']['staff_mapping'].pop('room_stages')
        from product_upload_room_stages import MARKER_KEY
        cur.execute('DELETE FROM app_settings WHERE key=%s', (MARKER_KEY + job,))
        cur.execute('UPDATE product_upload_staff_jobs SET stage=4 WHERE COALESCE(dispatch_id,id)=%s', (job,))
    assert arm(store.connect, key, ADMIN['id'], result['staff_mapping'], result['room_stages']) is None
    # Existing stage 4/5 runs are never replaced with an unrelated controller.
    queue.tick(token, {'id':job, 'state':'submitted'})
    verify.assert_called_once()


def test_visual_prompt_sets_real_furniture_scale_and_reflections():
    from product_upload_scene_execution import visual_brief
    for index,label in enumerate(('Man Cave','Office','Living Room'),1):
        brief=visual_brief(index,label,'Selected room: '+label)
        for required in ('A1 print','87 cm wide × 62 cm high','2.5 metres','160 cm desk',
                         '180 cm console','220 cm sofa','mullions','wall-contact shadows','cast shadow'):
            assert required in brief
