"""Synthetic paired jobs only. No Photoshop, publishing or production data."""
import hashlib
import json
from uuid import uuid4
import zipfile

import pytest

import design_delivery_upload as delivery
import design_protected_native as native
import morning_design_queue as queue
from test_auto_editions_jobs import database
from test_morning_design_queue import store
from test_design_delivery_upload import setup


def blocked(key):
    return dict(id=key, state='blocked', finished=True, generating=False,
                reason='The image service rejected generation. The replacement PSD is still pending.',
                chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' + key)


@pytest.mark.parametrize('change', [
    {'generating': True}, {'finished': False}, {'state': 'uncertain'}, {'files_ready': 'receipt'},
    {'reason': 'Image generation blocked earlier. Both files delivered.'},
    {'reason': 'Photoshop verification failed'}, {'reason': 'Dropbox access denied'},
    {'reason': 'Network error'}, {'reason': 'Generation cancelled by user'}])
def test_no_fallback_for_non_image_or_incomplete_events(change):
    assert not delivery.image_block(blocked(str(uuid4())) | change)


def test_block_releases_queue_and_missing_photo_stops_only_this_job(setup, store):
    cur, job, *_ = setup
    key = job['id']
    assert delivery.image_block(dict(blocked(key), reason='moderation_blocked'))
    queue.insert_suggestion(cur, "2026-11-17", "manual", dict(title="Next", recommendation="Next design"))
    result = queue.tick(store[1], [blocked(key)])
    assert result['jobs'][0]['id'] != key
    offer, = result['delivery_jobs']
    assert offer['fallback'] == dict(output=key, title='Design 0', edit=False)
    assert offer['export_pair']
    report = dict(code='photo_required', id=key, output=key, revision=offer['revision'])
    result = queue.tick(store[1], [], recovery=report)
    assert all(j['id'] != key for j in result['delivery_jobs'])
    row = next(j for j in queue.list_jobs(display_only=True) if j['id'] == key)
    assert row['stage'] == 5 and row['can_recover'] and row['label'] == delivery.PHOTO_REQUIRED
    assert not delivery._load(cur, delivery.PREFIX + key)


def test_block_uses_existing_verified_pair_gate(setup, store):
    cur, job, _, raw, descriptor, saved, _, review = setup
    key = job['id']
    offer, = queue.tick(store[1], [blocked(key)])['delivery_jobs']
    token = offer['capability']
    delivery.transfer(token, 'start', descriptor)
    delivery.transfer(token, 'chunk', chunk=raw, offset=0, final=True)
    cur.execute('SELECT stage FROM morning_design_jobs WHERE id=%s', (key,))
    assert cur.fetchone()['stage'] != 4 and len(saved) == 1
    value = dict(morning_design_job_id=key, upload_intent='new_product', review_status='needs_attention',
                 review_notes='Photoshop fallback', psd_sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError):
        delivery.transfer(token, 'receipt', dict(value, morning_design_job_id='wrong'))
    delivery.transfer(token, 'receipt', value)
    row = next(j for j in queue.list_jobs(display_only=True) if j['id'] == key)
    assert row['stage'] == 4 and row['label'] == 'Done'
    assert set(saved) == {review+'/Original.psd',review+'/JSON/Original.upload.json'}
    assert not delivery.pending_deliveries(cur)


def test_existing_transfer_and_mismatched_chat_do_not_activate(setup, store):
    cur, job, token, _, descriptor, *_ = setup
    key = job['id']
    event = blocked(key)
    queue.tick(store[1], [dict(event, state='submitted', finished=False, generating=True)])
    queue.tick(store[1], [dict(event, chat_url=blocked(str(uuid4()))['chat_url'])])
    assert not delivery._load(cur, delivery.FALLBACK + key)
    delivery.transfer(token, 'start', descriptor)
    queue.tick(store[1], [event])
    assert not delivery._load(cur, delivery.FALLBACK + key)


def test_native_source_required_and_normal_zip_wins(tmp_path, monkeypatch):
    key = str(uuid4())
    monkeypatch.setattr(native, 'EXPORT_ROOT', tmp_path)
    host = native.Host(tmp_path, None, None)
    req = dict(action='review_export',output=key)
    assert host.handle(req) == {'waiting':True}
    req['fallback'] = dict(output=key,title='Test',edit=False)
    assert host.handle(req) == {'failure':'photo_required'} and host.psd is None
    import design_blocked_photo
    def forbidden(*args):
        pytest.fail('Never assemble when a ZIP exists')
    monkeypatch.setattr(design_blocked_photo,'prepare',forbidden)
    raw = b'8BPS\x00\x01' + bytes(40)
    value = dict(morning_design_job_id=key, upload_intent='new_product',
                 psd_sha256=hashlib.sha256(raw).hexdigest())
    with zipfile.ZipFile(tmp_path/(key+'.zip'),'w') as z:
        z.writestr('Normal.psd',raw)
        z.writestr('Normal.upload.json',json.dumps(value))
    original = native.review_export
    monkeypatch.setattr(native,'review_export',lambda k,r:original(k,r,lambda _: 'verified|28|001 / 100'))
    assert host.handle(req)['review'] == value
    assert host.psd == raw


def test_edit_fallback_bound_to_queued_revision(setup, store):
    from design_edit_delivery import brief, SHARED
    from product_upload_dropbox import REVIEW
    cur, job, *_ = setup
    key = job['id']
    source = dict(id='id:proof', rev='selected', path_display=REVIEW+'/Proof.psd',
                  size=123, content_hash='1'*64)
    prompt = queue._job_prompt(key, 'Test', '**USER-REQUESTED NEW DESIGN**\n' +
                               brief('Adjust background', source)) + SHARED
    prompt += delivery.instructions(dict(job, section='edit', prompt=prompt, file_id=source['id'],
                                         file_rev=source['rev']))
    cur.execute("UPDATE morning_design_jobs SET section='edit',file_id=%s,file_rev=%s,prompt=%s WHERE id=%s",
                (source['id'], source['rev'], prompt, key))
    offer, = queue.tick(store[1], [blocked(key)])['delivery_jobs']
    assert offer['fallback']['edit'] and offer['fallback']['source'] == source


def test_changed_or_wrong_approval_never_calls_photoshop(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import design_blocked_photo as fallback
    key = str(uuid4())
    folder = tmp_path / key
    folder.mkdir()
    (folder / 'original.png').write_bytes(b'changed')
    source = SimpleNamespace(output=key, title='Test', original_hash='a'*64)
    monkeypatch.setattr(native, 'read_approval', lambda _: ({}, source))
    monkeypatch.setattr(fallback, '_render', lambda *args: pytest.fail('unverified photo'))
    for title in ['Test', 'Another design']:
        raw, result = fallback.prepare(key, dict(output=key, title=title, edit=False),
                                       tmp_path, None, None)
        assert raw is None and result == {'failure': 'photo_required'}


def test_review_source_requires_exact_hash_and_direct_review_path(tmp_path):
    from design_blocked_photo import _review_source, _hash
    from product_upload_dropbox import REVIEW
    raw = b'8BPS' + bytes(50)
    (tmp_path / 'Proof.psd').write_bytes(raw)
    source = dict(path_display=REVIEW+'/Proof.psd', id='id:proof', rev='selected',
                  size=len(raw), content_hash=_hash(raw))
    assert _review_source(source, tmp_path) == raw
    for change in [dict(content_hash='0'*64), dict(path_display='/Live/Proof.psd'), dict(rev='')]:
        with pytest.raises(ValueError):
            _review_source(source | change, tmp_path)
