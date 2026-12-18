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


def test_legacy_host_missing_photo_releases_queue(setup, store):
    cur, job, *_ = setup
    key = job['id']
    assert delivery.image_block(dict(blocked(key), reason='moderation_blocked'))
    queue.insert_suggestion(cur, "2026-11-17", "manual", dict(title="Next", recommendation="Next design"))
    result = queue.tick(store[1], [blocked(key)])
    assert result['jobs'][0]['id'] != key
    offer, = result['delivery_jobs']
    assert offer['fallback'] == dict(output=key, title='Design 0', edit=False)
    assert offer['export_pair']
    takeover = next(j for j in queue.list_jobs(display_only=True) if j['id'] == key)
    assert takeover['phase'] == 'photoshop' and takeover['transferring']
    assert not takeover['can_recover'] and 'blocked' not in takeover['detail']
    report = dict(code='photo_required', id=key, output=key, revision=offer['revision'])
    result = queue.tick(store[1], [], recovery=report)
    assert all(j['id'] != key for j in result['delivery_jobs'])
    row = next(j for j in queue.list_jobs(display_only=True) if j['id'] == key)
    assert row['stage'] == 5 and row['can_recover'] and row['label'] == delivery.PHOTO_REQUIRED
    assert not delivery._load(cur, delivery.PREFIX + key)


def test_takeover_reports_scheduled_retry_without_false_failure(setup, store):
    cur, job, *_ = setup
    key = job['id']
    offer, = queue.tick(store[1], [blocked(key)])['delivery_jobs']
    delivery.record_attempt(cur, dict(code='photoshop', id=key, output=key, revision=offer['revision']))
    row = next(j for j in queue.list_jobs(display_only=True) if j['id'] == key)
    assert row['phase'] == 'retry' and row['transferring'] and not row['can_recover']
    assert 'retry scheduled' in row['label'] and 'Next check' in row['detail']


def test_block_uses_existing_verified_pair_gate(setup, store):
    cur, job, _, raw, descriptor, saved, _, review = setup
    key = job['id']
    offer, = queue.tick(store[1], [blocked(key)])['delivery_jobs']
    token = offer['capability']
    delivery.transfer(token, 'start', descriptor)
    delivery.transfer(token, 'chunk', chunk=raw, offset=0, final=True)
    cur.execute('SELECT stage FROM morning_design_jobs WHERE id=%s', (key,))
    assert cur.fetchone()['stage'] != 4 and len(saved) == 1
    value = dict(morning_design_job_id=key, upload_intent='new_product', design_title='Original',
                 review_notes='Typography-only Photoshop composition.', psd_sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError):
        delivery.transfer(token, 'receipt', dict(value, morning_design_job_id='wrong'))
    delivery.transfer(token, 'receipt', value)
    row = next(j for j in queue.list_jobs(display_only=True) if j['id'] == key)
    assert row['stage'] == 4 and row['label'] == 'Done'
    cur.execute('SELECT message FROM morning_design_jobs WHERE id=%s', (key,))
    assert cur.fetchone()['message'] == 'Done'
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
    host = native.Host(tmp_path, tmp_path/"absent.psd", None)
    req = dict(action='review_export',output=key)
    assert host.handle(req) == {'waiting':True}
    req['fallback'] = dict(output=key,title='Test',edit=False)
    assert host.handle(req) == {'failure':'source_required'} and host.psd is None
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


@pytest.mark.parametrize("approval", ["absent", "wrong", "tampered"])
def test_only_typography_without_matching_approval(tmp_path, monkeypatch, approval):
    from types import SimpleNamespace
    import design_blocked_photo as fallback
    key = str(uuid4())
    folder = tmp_path / key
    folder.mkdir()
    (folder / "original.png").write_bytes(b"changed")
    source = SimpleNamespace(output=key if approval != "wrong" else str(uuid4()),
                             title="Test", original_hash="a"*64)
    if approval != "absent":
        monkeypatch.setattr(native, "read_approval", lambda _: ({}, source))
    master = tmp_path / "master.psd"
    master.write_bytes(b"synthetic")
    monkeypatch.setattr(fallback, "MASTER", hashlib.sha256(master.read_bytes()).hexdigest())
    monkeypatch.setattr(fallback, "_collector", lambda _: "protected")
    line = SimpleNamespace(is_visible=lambda: True, kind="type", text="Test", name="Heading")
    monkeypatch.setattr(fallback.PSDImage, "open", lambda _: SimpleNamespace(descendants=lambda: [line]))
    monkeypatch.setattr(native, "inspect_review", lambda _: "verified|28|001 / 100")
    def render(copy, image, result, title, subject, edit, alternate):
        assert image is None and not subject and not edit and title == "Test"
        assert copy != master
        result.write_bytes(b"typography")
    monkeypatch.setattr(fallback, "_render", render)
    request = dict(output=key, title="Test", edit=False)
    raw, result = fallback.prepare(key, request, tmp_path, master, None)
    assert raw == b"typography" and master.read_bytes() == b"synthetic"
    assert not result["review"]["source_photographs"] and not result["review"]["athletes"]
    assert result["review"]["psd_sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["review"]["morning_design_job_id"] == key
    assert "review_status" not in result["review"]
    line.text = "Wrong"
    assert fallback.prepare(key, request, tmp_path, master, None)[0] is None


def test_missing_review_copy_never_substitutes_typography(tmp_path):
    import design_blocked_photo as fallback
    key = str(uuid4())
    assert fallback.prepare(key, dict(output=key, title="Test", edit=True),
                            tmp_path, None, tmp_path / "exports") == (None, {"failure": "source_required"})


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

def test_background_receipt_is_scoped_to_draft_and_survives_recovery(setup, store):
    from design_edit_delivery import brief, SHARED, DRAFT, desktop_job
    from product_upload_dropbox import REVIEW
    cur, job, *_ = setup
    key = job["id"]
    source = dict(id="id:proof", rev="original", path_display=REVIEW + "/Draft.psd",
                  size=123, content_hash="1"*64)
    prompt = queue._job_prompt(key, "Draft", "**USER-REQUESTED NEW DESIGN**\n" +
                               brief("Adjust lighting", source)) + SHARED + DRAFT + "b"*64
    prompt += delivery.instructions(desktop_job(dict(job, section="edit", prompt=prompt)))
    assert key + ".background.png" in prompt
    cur.execute("UPDATE morning_design_jobs SET section='edit',file_id=%s,file_rev=%s,prompt=%s WHERE id=%s",
                (source["id"], source["rev"], prompt, key))
    event = dict(blocked(key), reason="Image generation blocked. Background SHA256 " + "a"*64)
    offer, = queue.tick(store[1], [event])["delivery_jobs"]
    assert offer["fallback"] == dict(output=key, title="Design 0", edit=True, source=source,
                                     unpublished=True, plate_sha256="a"*64)
    assert delivery.pending_deliveries(cur)[0]["fallback"] == offer["fallback"]


def test_plate_requires_job_path_exact_digest_and_rgb(tmp_path):
    from design_scene import studio_plate, plate_bytes
    output = str(uuid4())
    data, digest = studio_plate()
    (tmp_path / (output + ".background.png")).write_bytes(data)
    assert plate_bytes(tmp_path, output, digest) == data
    with pytest.raises(FileNotFoundError):
        plate_bytes(tmp_path, str(uuid4()), digest)
    with pytest.raises(ValueError):
        plate_bytes(tmp_path, output, "c"*64)
    bad = b"invalid" * 200
    (tmp_path / (output + ".background.png")).write_bytes(bad)
    with pytest.raises(OSError):
        plate_bytes(tmp_path, output, hashlib.sha256(bad).hexdigest())


def test_unnumbered_scene_rejects_hidden_collector_or_duplicate_subject():
    from types import SimpleNamespace
    from design_scene import scene_source
    class Doc(list):
        width, height, size = 1400, 1000, (1400, 1000)
    scene = SimpleNamespace(kind="smartobject", layer_id=1, name="Photograph", visible=True,
                            opacity=255, fill_opacity=255, clipping=False, has_mask=lambda: False,
                            width=1400, bbox=(0, 0, 1400, 1000),
                            smart_object=SimpleNamespace(kind="data", data=b"source"))
    assert scene_source(Doc([scene]))[0][0] == "Photograph"
    with pytest.raises(ValueError):
        scene_source(Doc([scene, scene]))
    for name in ["SC_EDITION_NUMBER", "#001 / 100", "limited-edition-plaque"]:
        with pytest.raises(ValueError):
            scene_source(Doc([scene, SimpleNamespace(kind="type", layer_id=2, name=name,
                                                     visible=False, text=name)]))

@pytest.mark.parametrize("side", ["left", "right"])
def test_bound_portrait_reaches_numbered_edit(setup, store, side):
    from design_edit_delivery import brief, SHARED, desktop_job
    from product_upload_dropbox import REVIEW
    cur, job, *_ = setup
    key = job["id"]
    source = dict(id="id:proof", rev="original", path_display=REVIEW + "/Art.psd",
                  size=123, content_hash="1"*64)
    prompt = queue._job_prompt(key, "Art", "**USER-REQUESTED NEW DESIGN**\n" +
                               brief("Change the portrait", source)) + SHARED
    prompt += delivery.instructions(desktop_job(dict(job, section="edit", prompt=prompt)))
    assert key + ".portrait.jpg" in prompt
    cur.execute("UPDATE morning_design_jobs SET section='edit',file_id=%s,file_rev=%s,prompt=%s WHERE id=%s",
                (source["id"], source["rev"], prompt, key))
    event = dict(blocked(key), reason=f"Image generation blocked. Portrait {side} SHA256 " + "a"*64)
    offer, = queue.tick(store[1], [event])["delivery_jobs"]
    assert offer["fallback"] == dict(output=key, title="Design 0", edit=True, source=source,
                                     portrait_side=side, portrait_sha256="a"*64)
    assert delivery.pending_deliveries(cur)[0]["fallback"] == offer["fallback"]


def test_portrait_is_scoped_to_job_and_digest(tmp_path):
    from design_layered_review import portrait_bytes
    from PIL import Image
    key = str(uuid4())
    path = tmp_path / (key + ".portrait.jpg")
    Image.new("RGB", (800, 900)).save(path)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert portrait_bytes(tmp_path, key, "right", digest) == raw
    with pytest.raises(FileNotFoundError):
        portrait_bytes(tmp_path, str(uuid4()), "left", digest)
    for side, check in [("top", digest), ("right", "a"*64), ("left", None)]:
        with pytest.raises(ValueError):
            portrait_bytes(tmp_path, key, side, check)
    Image.new("RGB", (100, 100)).save(path)
    with pytest.raises(ValueError):
        portrait_bytes(tmp_path, key, "left", hashlib.sha256(path.read_bytes()).hexdigest())


def test_layered_source_rejects_duplicate_or_missing_badges():
    from design_layered_review import source_state
    from types import SimpleNamespace
    class Doc(list):
        def descendants(self):
            return iter(self)
    doc = Doc()
    with pytest.raises(ValueError):
        source_state(doc, False)
    doc.extend([SimpleNamespace(name="SC_EDITION_PLAQUE", parent=doc, visible=True)]*2)
    with pytest.raises(ValueError):
        source_state(doc, False)


def test_blocked_layered_edit_rechecks_same_revision_before_hold(setup, store):
    from design_edit_delivery import brief, SHARED, desktop_job
    from product_upload_dropbox import REVIEW
    cur, job, *_ = setup
    key = job["id"]
    source = dict(id="id:layered", rev="selected", path_display=REVIEW + "/Layers.psd",
                  size=123, content_hash="1"*64)
    setup[5][source["path_display"]] = dict(meta=source)
    prompt = queue._job_prompt(key, "Layers", "**USER-REQUESTED NEW DESIGN**\n" +
                               brief("Darken", source)) + SHARED
    prompt += delivery.instructions(desktop_job(dict(job, section="edit", prompt=prompt)))
    cur.execute("UPDATE morning_design_jobs SET section='edit',file_id=%s,file_rev=%s,prompt=%s WHERE id=%s",
                (source["id"], source["rev"], prompt, key))
    event = dict(blocked(key), reason="Image generation blocked. Background unavailable.")
    offer, = queue.tick(store[1], [event])["delivery_jobs"]
    assert offer["fallback"]["source"] == source
    for i in range(3):
        report = dict(id=key, output=key, code="source_required", revision=i)
        delivery.record_attempt(cur, report)
        delivery.record_attempt(cur, report)
        state = delivery._load(cur, delivery.RECOVERY + key)
        assert state["source_checks"] == i+1 and state["hold"] == (i == 2)
        assert not delivery.pending_deliveries(cur)
        if i < 2:
            row = next(j for j in queue.list_jobs(display_only=True) if j["id"] == key)
            assert row["label"] == "Companion · rechecking PSD"
            delivery._save(cur, delivery.RECOVERY + key, dict(state, due=0))
            assert delivery.pending_deliveries(cur)[0]["fallback"] == offer["fallback"]
    row = next(j for j in queue.list_jobs(display_only=True) if j["id"] == key)
    assert row["label"] == delivery.SOURCE_REQUIRED
