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


def handoff(monkeypatch, row=None, job=None):
    row = deepcopy(row or saved_row())
    row['mode'] = 'LIVE'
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
    monkeypatch.setattr('prompt_store.get_prompt', lambda key, default, **kw: default)
    result = prepare(result, row, receipt, 'Legacy complete three-room brief',
                     staff_job=str(job or uuid4()), room_specs=(INSTRUCTIONS + '\nKeep custom 92 cm width.', texts))
    return result, output


def test_room_turns_are_isolated_and_only_shopify_transfer_section_changes(monkeypatch):
    result, output = handoff(monkeypatch)
    protocol = result['room_stages']
    assert len(protocol['stages']) == 4
    assert [x['role'] for x in protocol['stages']] == ['man-cave', 'office', 'living-room', 'shopify']
    for index, stage in enumerate(protocol['stages'][:3]):
        text = stage['prompt']
        assert 'ONE image-generation call for this room only' in text
        assert 'output-count field, set it to 1' in text
        assert 'original black-frame attachment supplied with THIS message' in text
        assert 'automatically continue to another room or Shopify' in text
        assert 'no quality gate' not in text  # Advisory wording is explicit below.
        assert 'without a quality gate or replacement render' in text
        assert 'Keep my custom bronze lamp.' in text and 'Keep custom 92 cm width.' in text
        assert 'lossless WebP, method 1' in text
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
    existing = result['prompt'][result['prompt'].index('STEP 3 — COMPLETE THE EXISTING DROPBOX WEBP FOLDER'):]
    from product_upload_shopify_transfer import prompt
    assert prompt(existing) in shopify
    assert existing.split('3. RETRIEVAL AND SHOPIFY MEDIA TRANSFER',1)[0] in shopify
    assert existing[existing.index('\n\n4. '):] in shopify
    assert protocol['stages'][3]['shopify_files'] is True
    assert 'upload_file' in shopify and 'actual attached local file path' in shopify
    assert 'First reconcile Shopify files already confirmed' in shopify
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


def setup_staged(env, monkeypatch):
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
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch)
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
