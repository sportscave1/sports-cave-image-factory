"""Capability fences and real chunk manager, using disposable PostgreSQL only."""
import hashlib
import json
from datetime import date

import pytest
import design_delivery_upload as delivery
import morning_design_queue as queue
from test_morning_design_queue import store, publish
from test_auto_editions_jobs import database


@pytest.fixture
def setup(store, monkeypatch, request):
    cur, desktop = store
    locked = getattr(request, "param", None) == "locked-title"
    if hasattr(request, "param") and not locked:
        key, approval = request.param
        signed_offer = stage_approved(cur, monkeypatch, key, approval)
        job = queue.tick(desktop, [], version="1.7.114", protected=signed_offer)['jobs'][0]
    else:
        if locked:
            queue.insert_suggestion(cur, "2026-11-17", "manual", dict(title="Design 0",
                approved_display_title="Design 0", recommendation="Create a collector design."))
        else:
            publish(cur, count=1)
        job = queue.tick(desktop, [])['jobs'][0]
    assert 'Bearer ' not in job['prompt']
    token = delivery.capability(job, cur)
    import files_upload_api as files
    import product_upload_services as services
    import dropbox_integration as dbx
    from product_upload_dropbox import REVIEW
    saved = {}
    buffers = {}
    class Provider:
        token = 'synthetic-only'
        context = {'root_path':'/Sportscave Team Folder'}
        api = dbx
        def metadata_if_present(self, path):
            return next((v['meta'] for k,v in saved.items() if path in (k,v['meta']['id'])), None)
        def download_response(self, meta):
            raise AssertionError('Use the exact revision-bound sidecar test adapter')
    monkeypatch.setattr(services, 'Dropbox', Provider)
    monkeypatch.setattr(files, 'UPLOAD_MANAGER', files.DropboxChunkUploadManager())
    monkeypatch.setattr(dbx, 'resolve_upload_destination', lambda access,path,conflict: None if path in saved else dict(path=path,mode='add'))
    def start(access, data=b''):
        key = str(len(buffers)); buffers[key] = bytes(data); return key
    def append(access, key, offset, data):
        assert len(buffers[key]) == offset
        buffers[key] += data
    def finish(access, key, offset, data, path, **kwargs):
        assert path not in saved and len(buffers[key]) == offset
        raw = buffers[key] + bytes(data)
        content_hash = hashlib.sha256(b''.join(hashlib.sha256(raw[i:i+4194304]).digest() for i in range(0,len(raw),4194304))).hexdigest()
        meta = dict(id='id:synthetic-'+str(len(saved)),rev='0123456789abcdef',path_display=path,name=path.rsplit('/',1)[-1],size=len(raw),content_hash=content_hash, **{'.tag':'file'})
        saved[path] = dict(raw=raw,meta=meta)
        return meta
    monkeypatch.setattr(dbx, 'start_upload_session', start)
    monkeypatch.setattr(dbx, 'append_upload_session', append)
    monkeypatch.setattr(dbx, 'finish_upload_session', finish)
    monkeypatch.setattr(files, 'invalidate_directory_cache', lambda *a:None)
    monkeypatch.setattr(files, 'invalidate_thumbnail_cache', lambda *a:None)
    monkeypatch.setattr(files.files_preview_cache, 'queue_saved_file', lambda *a,**k:None)
    import design_review_metadata
    monkeypatch.setattr(design_review_metadata, '_read_sidecar', lambda provider,meta: (json.loads(saved[meta['path_display']]['raw']),meta))
    raw = b'8BPS\x00\x01' + b'x'*100
    descriptor = dict(name='Original.psd',size=len(raw),content_hash=hashlib.sha256(hashlib.sha256(raw).digest()).hexdigest())
    return cur,job,token,raw,descriptor,saved,files,REVIEW


def test_create_resume_verify_receipt_and_idempotent_retry(setup):
    cur,job,token,raw,descriptor,saved,files,review = setup
    assert delivery.transfer(token,'start',descriptor)['offset'] == 0
    assert delivery.transfer(token,'chunk',chunk=raw[:40],offset=0)['offset'] == 40
    assert delivery.transfer(token,'status')['offset'] == 40
    with pytest.raises(Exception,match='Resume from byte 40'):
        delivery.transfer(token,'chunk',chunk=raw[:40],offset=0)
    result = delivery.transfer(token,'chunk',chunk=raw[40:],offset=40,final=True)
    assert result['state'] == 'complete'
    assert result['metadata']['size'] == len(raw)
    value = dict(design_title='Original',sport='Tennis',upload_intent='new_product',
        morning_design_job_id=job['id'],review_status='needs_attention',review_notes='Original visual limitations retained.')
    result = delivery.transfer(token,'receipt',value)
    receipt = json.loads(saved[review+'/JSON/Original.upload.json']['raw'])
    assert receipt['morning_design_job_id'] == job['id']
    assert receipt['dropbox_file_id'] == result['metadata']['id']
    assert receipt['review_notes'] == value['review_notes']
    assert delivery.transfer(token,'receipt',value) == result
    assert len(saved) == 2
    assert delivery.transfer(token,'start',descriptor)['state'] == 'complete'
    # Delivery itself never forges a completed queue row: normal receipt scanner owns that.
    cur.execute('SELECT file_id FROM morning_design_jobs WHERE id=%s',(job['id'],))
    assert cur.fetchone()['file_id'] == ''


@pytest.mark.parametrize("setup", ["locked-title"], indirect=True)
@pytest.mark.parametrize("sport", ["NFL", "Tennis"])
def test_protected_pair_through_home_and_delivery(setup, sport):
    from dataclasses import replace
    from test_design_protected_handoff import assets
    from design_protected_handoff import creative_prompt, review_pair
    from design_review_metadata import _handoff_details

    _, job, token, _, _, saved, _, review = setup
    approval, bundle = assets(sport)
    approval = replace(approval, output=job["id"], title="Design 0")
    prompt = creative_prompt(approval, job)
    assert "Create a collector design." in prompt and job["id"] in prompt
    metadata = dict(morning_design_job_id=job["id"], sport=sport, upload_intent="new_product",
                    review_notes="Synthetic only. Likeness and licensing unresolved.")
    names, raw, value = review_pair(approval, bundle, metadata, [])
    digest = hashlib.sha256(hashlib.sha256(raw).digest()).hexdigest()
    descriptor = dict(name=names[0], size=len(raw), content_hash=digest)
    delivery.transfer(token, "start", descriptor)
    delivery.transfer(token, "chunk", chunk=raw, offset=0, final=True)
    assert len(saved) == 1
    assert delivery.transfer(token, "start", descriptor)["state"] == "complete"
    result = delivery.transfer(token, "receipt", value)
    assert delivery.transfer(token, "receipt", value) == result and len(saved) == 2
    sidecar = json.loads(saved[review + "/JSON/" + names[1]]["raw"])
    assert "review_status" not in sidecar and "review_notes" not in sidecar
    assert _handoff_details(sidecar, result["metadata"])["review_status"] == "delivered"
    assert sidecar["psd_sha256"] == hashlib.sha256(saved[review + "/" + names[0]]["raw"]).hexdigest()
    assert sidecar["dropbox_revision"] == result["metadata"]["rev"]
    with pytest.raises(ValueError):
        _handoff_details(sidecar, dict(result["metadata"], rev="stale"))


def test_conflict_hash_and_job_receipt_fences(setup):
    cur,job,token,raw,descriptor,saved,files,review = setup
    delivery.transfer(token,'start',descriptor)
    with pytest.raises(ValueError,match='different transfer'):
        delivery.transfer(token,'start',dict(descriptor,name='Duplicate.psd'))
    with pytest.raises(ValueError,match='must be a PSD'):
        delivery.transfer(token,'chunk',chunk=b'not an original',offset=0)
    with pytest.raises(ValueError,match='original job receipt'):
        delivery.transfer(token,'receipt',{'morning_design_job_id':'another'})
    delivery.transfer(token,'chunk',chunk=raw,offset=0,final=True)
    saved[review+'/Original.psd']['meta']['content_hash']='0'*64
    with pytest.raises(ValueError,match='differs'):
        delivery.transfer(token,'start',descriptor)


def test_lost_process_session_restarts_same_descriptor_and_bounds(setup):
    cur,job,token,raw,descriptor,saved,files,review = setup
    delivery.transfer(token,'start',descriptor)
    delivery.transfer(token,'chunk',chunk=raw[:40],offset=0)
    files.UPLOAD_MANAGER._records.clear()
    assert delivery.transfer(token,'start',descriptor)['offset'] == 0
    current = next(row for row in queue.list_jobs(display_only=True) if row['id'] == job['id'])
    assert current['phase'] == 'reupload' and current['label'] == 'Re-uploading PSD · 0%'
    for name in ['../escape.psd','bad\\escape.psd','Other.png']:
        with pytest.raises(ValueError,match='bounded'):
            delivery.transfer(token,'start',dict(descriptor,name=name))
    with pytest.raises(ValueError,match='bounded'):
        delivery.transfer(token,'chunk',chunk=b'x'*(delivery.CHUNK+1),offset=0)


def test_tampered_expired_retired_capabilities_and_no_provider_access(setup,monkeypatch):
    cur,job,token,raw,descriptor,saved,files,review = setup
    with pytest.raises(PermissionError):
        delivery.transfer(token[:-1]+('a' if token[-1]!='a' else 'b'),'start',descriptor)
    with pytest.raises(PermissionError):
        delivery._authorize(cur,token,now=10**12)
    cur.execute("UPDATE morning_design_jobs SET message='Cancelled by user.' WHERE id=%s",(job['id'],))
    with pytest.raises(PermissionError):
        delivery.transfer(token,'start',descriptor)
    cur.execute("UPDATE morning_design_jobs SET message='',prompt=prompt || E'\\nQueue output receipt: 11111111-1111-4111-8111-111111111111\\n' WHERE id=%s",(job['id'],))
    with pytest.raises(PermissionError):
        delivery.transfer(token,'start',descriptor)
    assert not saved


def test_capability_does_not_cover_revision_edits(setup):
    cur,job,token,raw,descriptor,saved,files,review = setup
    assert delivery.instructions(dict(id=job['id'],section='edit',prompt='existing edit')) == ''
    cur.execute("UPDATE morning_design_jobs SET section='edit' WHERE id=%s",(job['id'],))
    with pytest.raises(PermissionError):
        delivery.transfer(token,'start',descriptor)


def test_delivery_instructions_can_be_renewed_without_losing_retry_receipts(setup):
    cur,job,token,raw,descriptor,saved,files,review = setup
    suffix = '\nQueue retry receipt: 11111111-1111-4111-8111-111111111111\n'
    stripped = delivery.without_instructions(job['prompt'] + suffix)
    assert 'Authorization header: Bearer' not in stripped
    assert stripped.endswith(suffix)
    cur.execute("UPDATE morning_design_jobs SET file_id='id:another' WHERE id=%s",(job['id'],))
    with pytest.raises(ValueError,match='second file'):
        delivery.transfer(token,'start',descriptor)


def test_http_auth_body_bounds_and_real_route_flow(setup):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    cur,job,token,raw,descriptor,saved,files,review = setup
    app = Starlette(routes=[Route('/api/morning-designs/delivery/{action}',delivery.route,methods=['POST'])])
    with TestClient(app) as client:
        assert client.post('/api/morning-designs/delivery/start',json=descriptor).status_code == 403
        headers = {'Authorization':'Bearer '+token}
        assert client.post('/api/morning-designs/delivery/start',json=descriptor,headers=headers).status_code == 200
        assert client.post('/api/morning-designs/delivery/receipt',content=b'x'*32769,headers=headers).status_code == 409
        response = client.post('/api/morning-designs/delivery/chunk',content=raw,
            headers={**headers,'X-Upload-Offset':'0','X-Upload-Final':'true'})
        assert response.status_code == 200
        assert response.json()['state'] == 'complete'


def test_paired_companion_gets_only_eligible_original_delivery_grants(setup):
    cur,job,token,raw,descriptor,saved,files,review = setup
    source='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654-sports-cave-designs/c/11111111-1111-4111-8111-111111111111'
    cur.execute("UPDATE morning_design_jobs SET stage=5,chat_url=%s WHERE id=%s",(source,job['id']))
    result=delivery.pending_deliveries(cur)
    assert len(result)==1 and result[0]['chat']==source and result[0]['output']==job['id']
    assert str(delivery._authorize(cur,result[0]['capability'])['id'])==job['id']
    cur.execute("UPDATE morning_design_jobs SET message='Moved to pending by user.' WHERE id=%s",(job['id'],))
    assert delivery.pending_deliveries(cur)==[]


def test_live_status_reads_transport_progress_without_exposing_upload_credentials(setup):
    import design_delivery_health as health
    cur,job,token,raw,descriptor,saved,files,review=setup
    cur.execute('UPDATE morning_design_jobs SET stage=5 WHERE id=%s',(job['id'],))
    delivery.transfer(token,'start',descriptor)
    delivery.companion_seen('1.7.80')
    from home_brief_calendar import HISTORY_PREFIX
    cur.execute('SELECT value FROM app_settings WHERE key=%s',(HISTORY_PREFIX+'2026-11-17',))
    edition=cur.fetchone()['value']
    result=health.status(date(2026,11,17),edition,connect=queue.connect)
    assert result['available'] and result['counts']['active']==1
    assert result['companion_transfer_ready'] and not result['needs_attention']
    assert 'upload_secret' not in str(result) and 'signing_key' not in str(result)
    cur.execute("UPDATE morning_design_jobs SET message='',file_id='id:delivered' WHERE id=%s",(job['id'],))
    assert delivery.pending_deliveries(cur)==[]


def test_poatan_recovery_preserves_chat_artwork_and_job_after_approval_failure(setup, monkeypatch):
    import product_upload_staff_queue as staff
    cur,job,_,raw,descriptor,saved,files,review = setup
    key = '6c584470-90dc-5a12-b87f-973863cc0bfa'
    chat = 'https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/11111111-1111-4111-8111-111111111111'
    title = 'Poatan – Alex Pereira Wall Art'
    cur.execute("""UPDATE morning_design_jobs SET id=%s,title=%s,stage=5,chat_url=%s,
        prompt=%s,message='SC_DESIGN_BLOCKED: Direct Review transfer rejected by automatic approval review'
        WHERE id=%s""",(key,title,chat,job['prompt'].replace(job['id'],key),job['id']))
    original = delivery.pending_deliveries(cur)[0]
    report = dict(id=key, output=key, revision=0, code='links')
    delivery.record_attempt(cur, report)
    delivery.record_attempt(cur, report)
    assert not delivery.pending_deliveries(cur)
    cur.execute("UPDATE morning_design_jobs SET updated_at=now()-interval '7 days'")
    status = queue.list_jobs(display_only=True)[0]
    assert status['can_recover'] and 'attempt 1' in status['detail']
    monkeypatch.setattr(staff, 'can_control_queues', lambda user:True)
    queue.control(key, {}, status['updated_at'], 'recover')
    delivery.record_attempt(cur, report)
    retry = delivery.pending_deliveries(cur)[0]
    assert retry['revision']==2 and original['chat']==retry['chat']==chat and retry['stage']==5
    token=retry['capability']
    descriptor['name']=title+'.psd'
    delivery.transfer(token,'start',descriptor)
    delivery.transfer(token,'chunk',chunk=raw,offset=0,final=True)
    payload=dict(design_title=title,sport='MMA',upload_intent='new_product',
        morning_design_job_id=key,review_status='needs_attention',review_notes='Photographic review pending.')
    result=delivery.transfer(token,'receipt',payload)
    assert result['metadata']['rev'] and result['receipt']['rev']
    assert len(saved)==2 and saved[review+'/'+descriptor['name']]['raw']==raw
    assert 'Verified PSD revision' in queue.list_jobs(display_only=True)[0]['detail']
    assert not delivery.pending_deliveries(cur)
    import design_review_page
    from test_morning_design_queue import VERIFY_OUTPUTS
    monkeypatch.setattr(design_review_page, '_folder_entries', lambda provider, folder:
                        [v['meta'] for v in saved.values() if v['meta']['path_display'].rsplit('/',1)[0]==folder])
    cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s',(key,))
    verified=VERIFY_OUTPUTS([cur.fetchone()])[key]
    assert verified['source']['id']==result['metadata']['id']
    assert verified['stage']==4 and 'Photographic review pending' in verified['message']


def test_handoff_frees_generation_slot_and_holds_mismatched_originals(store):
    cur,token=store
    publish(cur,count=2)
    first=queue.tick(token,[])['jobs'][0]
    chat='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/11111111-1111-4111-8111-111111111111'
    event=dict(id=first['id'],state='submitted',finished=True,generating=False,chat_url=chat,files_ready=first['id'])
    result=queue.tick(token,[event])
    assert result['jobs'][0]['id']!=first['id']
    assert next(j for j in queue.list_jobs(display_only=True) if j['id']==first['id'])['label']=='Artwork exported · verifying files'
    original=result['delivery_jobs'][0]
    assert original['stage']==5 and original['output']==first['id']
    report=dict(id=first['id'],output=first['id'],revision=0,code='identity')
    assert queue.tick(token,[],recovery=report)['delivery_jobs']==[]
    assert 'paused for inspection' in next(j for j in queue.list_jobs(display_only=True) if j['id']==first['id'])['detail']


def test_retry_schedule_rotates_backlog_without_renewing_old_chats(store, monkeypatch):
    cur,token=store
    publish(cur, count=14)
    queue.tick(token, [])
    cur.execute("""UPDATE morning_design_jobs SET stage=5,
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' || id::text""")
    batch=delivery.pending_deliveries(cur)
    assert len(batch)==12
    first=batch[0]
    report=dict(id=first['id'], output=first['output'], code='network')
    now=int(delivery.time.time())
    for revision,delay in enumerate((30,120,300,900,1800,3600,3600)):
        delivery.record_attempt(cur, dict(report,revision=revision))
        state=delivery._load(cur,delivery.RECOVERY+first['output'])
        assert state['attempts']==revision+1 and now+delay<=state['due']<=now+delay+5
    next_batch=delivery.pending_deliveries(cur)
    assert len(next_batch)==12 and first['id'] not in {j['id'] for j in next_batch}
    assert {j['id'] for j in next_batch}-{j['id'] for j in batch}
    cur.execute("UPDATE morning_design_jobs SET updated_at=now()-interval '10 days',prompt='old snapshot'")
    assert not delivery.pending_deliveries(cur)
    state['due']=0
    delivery._save(cur,delivery.RECOVERY+first['output'],state)
    assert not delivery.pending_deliveries(cur)
    cur.execute("UPDATE morning_design_jobs SET prompt=%s WHERE id=%s", (delivery.EXPORT_MARKER,first['id']))
    assert [j['id'] for j in delivery.pending_deliveries(cur)]==[first['id']]


def test_missing_legacy_links_pause_until_manual_recover(setup, monkeypatch):
    import product_upload_staff_queue as staff
    cur, job, *_ = setup
    key = job['id']
    cur.execute("""UPDATE morning_design_jobs SET stage=5, prompt='legacy brief',
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' || id::text
        WHERE id=%s""", (key,))
    name = delivery.RECOVERY + key
    for revision in range(4):
        retry, = delivery.pending_deliveries(cur)
        assert retry['request_links'] == (revision == 2)
        delivery.record_attempt(cur, dict(id=key, output=key, revision=revision, code='links'))
        state = delivery._load(cur, name)
        state['due'] = 0
        delivery._save(cur, name, state)
    assert state['hold'] and not delivery.pending_deliveries(cur)
    delivery.record_attempt(cur, dict(id=key, output=key, revision=4, code='network'))
    assert delivery._load(cur, name) == state
    monkeypatch.setattr(staff, 'can_control_queues', lambda user: True)
    status = queue.list_jobs(display_only=True)[0]
    assert 'paused for inspection' in status['detail']
    queue.control(key, {}, status['updated_at'], 'recover')
    resumed, = delivery.pending_deliveries(cur)
    assert resumed['output'] == key and resumed['revision'] == 5


def test_archive_wait_does_not_open_legacy_chat_or_hit_chat_limit(setup):
    cur, job, *_ = setup
    key = job['id']
    cur.execute("""UPDATE morning_design_jobs SET stage=5, prompt=%s,
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' || id::text
        WHERE id=%s""", (delivery.EXPORT_MARKER, key))
    for revision in range(6):
        delivery.record_attempt(cur, dict(id=key, output=key, revision=revision, code='sync'))
    state = delivery._load(cur, delivery.RECOVERY + key)
    assert not state['hold']
    delivery._save(cur, delivery.RECOVERY + key, dict(state, due=0))
    retry, = delivery.pending_deliveries(cur)
    assert retry['export_pair'] and not retry['request_links']


def test_admin_saved_pair_uses_same_receipt_and_refuses_mismatches(setup, monkeypatch):
    from io import BytesIO
    import product_upload_staff_queue as staff
    cur,job,_,raw,descriptor,saved,files,review=setup
    chat='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/11111111-1111-4111-8111-111111111111'
    cur.execute('UPDATE morning_design_jobs SET stage=5,chat_url=%s RETURNING updated_at',(chat,))
    stamp=cur.fetchone()['updated_at'].isoformat()
    def file(name,content):
        data=BytesIO(content)
        data.name=name
        data.size=len(content)
        return data
    def run(key, admin=True):
        value=dict(design_title='Original',sport='Combat',upload_intent='new_product',
                   morning_design_job_id=key,review_status='needs_attention')
        return delivery.recover_pair(admin,job['id'],stamp,
            [file('Original.upload.json', json.dumps(value).encode()),file('Original.psd',raw)])
    monkeypatch.setattr(staff, 'can_control_queues', bool)
    with pytest.raises(PermissionError):run(job['id'],False)
    with pytest.raises(ValueError):run('wrong')
    assert not saved
    assert run(job['id'])['receipt']['rev']
    assert saved[review+'/Original.psd']['raw']==raw and len(saved)==2

# All keys, permissions and files below are synthetic. No desktop state is read
# except the explicitly requested read-only master in the native integration test.
def make_approval(sport):
    from dataclasses import asdict
    from time import time
    from uuid import uuid4
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from design_protected_contract import VERSION
    from design_protected_handoff import MASTER, ApprovedSource
    source = ApprovedSource(str(uuid4()), "Fixture", sport, "fixture://local", "Synthetic test only",
                            MASTER, hashlib.sha256(fixture_image("original", sport)).hexdigest())
    return Ed25519PrivateKey.generate(), dict(version=VERSION, issued=int(time())-10, source=asdict(source),
                                              source_verified=True, rights_confirmed=True)


def fixture_image(role, sport):
    from PIL import Image, ImageDraw
    from io import BytesIO
    image = Image.new("L" if role == "mask" else "RGB", (2835, 2004),
                      {"original": "navy" if sport == "NFL" else "green", "plate":"gold", "mask":0}[role])
    if role == "original":
        ImageDraw.Draw(image).rectangle((1250, 200, 1450, 500), fill="white")
    if role == "mask":
        ImageDraw.Draw(image).ellipse((900, 100, 2300, 1900), fill=255)
    buf = BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def stage_approved(cur, monkeypatch, key, approval):
    from design_protected_contract import KEY, signed
    monkeypatch.setenv(KEY, key.public_key().public_bytes_raw().hex())
    src = approval["source"]
    queue.insert_suggestion(cur, "2026-12-14", "manual",
        dict(title=src["title"], approved_display_title=src["title"], recommendation="Dated fixture", markets=["USA"]), key=src["output"])
    return signed(key, "source-v1", approval)


@pytest.mark.parametrize("version", ["1.7.112", "1.7.113", "1.7.114"])
def test_no_short_prompt_without_matching_host(store, monkeypatch, version):
    cur, desktop = store
    key, approval = make_approval("NFL")
    offer = stage_approved(cur, monkeypatch, key, approval)
    if version == "1.7.114":
        offer["value"]["source"]["subject"] = "substitution"
    job = queue.tick(desktop, [], version=version, protected=offer)["jobs"][0]
    assert "COMPANION REVIEW HANDOFF" in job["prompt"]
    assert "Sports Cave Designs" not in job["prompt"].split("**COMPANION REVIEW HANDOFF**")[-1]
    assert "Companion Exports" in job["prompt"] and "psd_sha256" in job["prompt"]
    assert job["id"]+".zip" in job["prompt"] and "Ready for Review" in job["prompt"]
    assert "actual saved PSD stem" in job["prompt"]
    assert "SC_EDITION_PLAQUE" in job["prompt"]


def test_protected_negotiation_and_readback(store, monkeypatch):
    from design_protected_contract import VERSION, fingerprint, signed
    cur, desktop = store
    key, approval = make_approval("NFL")
    offer = stage_approved(cur, monkeypatch, key, approval)
    job = queue.tick(desktop, [], version=VERSION, protected=offer)["jobs"][0]
    assert ".mask.png" in job["prompt"] and "COMPANION REVIEW HANDOFF" not in job["prompt"]
    held = queue.tick(desktop, [], version="1.7.113")["jobs"][0]
    assert not held["prompt"] and held["receipt"] == job["receipt"]
    assert queue.tick(desktop, [], version=VERSION, protected=offer)["jobs"] == [job]
    assert fingerprint(approval) not in job["prompt"]


@pytest.mark.parametrize("setup", [make_approval("NFL"), make_approval("Tennis")], indirect=True,
                         ids=["NFL", "Tennis"])
def test_attested_upload(setup, request):
    import os
    from design_protected_contract import signed, fingerprint, saved_pair
    from product_upload_lifecycle import filename
    cur, job, token, raw, descriptor, saved, _, review = setup
    key, approval = request.node.callspec.params["setup"]
    sport = approval["source"]["subject"]
    assert ".plate.png" in job["prompt"] and "Generate the subject" not in job["prompt"]
    value = dict(morning_design_job_id=job["id"], sport=sport,
                 design_story="Fixture", upload_intent="new_product",
                 teams=[], intended_collections=[], athletes=[sport])
    if os.getenv("SC_TEST_NATIVE_DESIGN") == "1":
        import base64
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from design_protected_native import Host, MASTER_PATH
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "approved.json").write_text(json.dumps(approval))
            (folder / job["id"]).mkdir()
            (folder / job["id"] / "original.png").write_bytes(fixture_image("original", sport))
            host = Host(folder, MASTER_PATH, key)
            assert host.handle({"action":"offer"}) == signed(key, "source-v1", approval)
            bound = dict(output=job["id"], binding=fingerprint(approval))
            for role in ("mask", "plate"):
                png = fixture_image(role, sport)
                value[role+"_sha256"] = hashlib.sha256(png).hexdigest()
                host.handle(dict(bound, action=role, data=base64.b64encode(png).decode()))
            answer = host.handle(dict(bound, action="assemble", metadata=value))
            descriptor, value, raw = answer["descriptor"], answer["review"], host.psd
            assert value["native_inspection"].startswith("verified|")
            assert base64.b64decode(host.handle(dict(action="read", offset=0))["data"]) == raw[:524288]
    else:
        proof = dict(size=len(raw), content_hash=descriptor["content_hash"], approval=approval,
                     review_hash=fingerprint(value))
        descriptor.update(name=filename("Fixture – "+sport+" Wall Art"),
                          attestation=signed(key, "assembly-v1", proof))
    with pytest.raises(ValueError):
        delivery.transfer(token, "start", dict(descriptor, content_hash="b"*64))
    assert not saved
    path = review+"/"+descriptor["name"]
    saved[path] = dict(meta=dict(id="id:existing"))
    delivery.transfer(token, "start", descriptor)
    for offset in range(0, len(raw), delivery.CHUNK):
        part = raw[offset:offset+delivery.CHUNK]
        delivery.transfer(token, "chunk", chunk=part, offset=offset, final=offset+len(part)==len(raw))
    assert delivery.transfer(token, "start", descriptor)["offset"] == len(raw)
    with pytest.raises(ValueError):
        delivery.transfer(token, "receipt", dict(value, review_status="ready_for_review"))
    result = delivery.transfer(token, "receipt", value)
    assert result == delivery.transfer(token, "receipt", value)
    assert result["metadata"]["path_display"] == path[:-4]+" - v2.psd"
    assert result["receipt"]["name"] == descriptor["name"][:-4]+" - v2.upload.json"
    cur.execute("SELECT * FROM morning_design_jobs WHERE id=%s", (job["id"],))
    record = cur.fetchone()
    assert saved_pair(record, result["metadata"], result["receipt"], value)
    assert not saved_pair(record, result["metadata"], dict(result["receipt"], rev="wrong"), value)


def test_fresh_export_no_accept_waits_for_both_review_revisions(setup, store, tmp_path, monkeypatch):
    import zipfile
    import design_review_page
    from design_protected_native import review_export
    monkeypatch.setattr("design_protected_native.HOME", tmp_path)
    from test_morning_design_queue import VERIFY_OUTPUTS
    cur, job, _, raw, descriptor, saved, _, root = setup
    output = job["id"]
    assert "SC_REVIEW_EXPORT_V1" in job["prompt"]
    chat = "https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/" + output
    cur.execute("UPDATE morning_design_jobs SET chat_url=%s,stage=2 WHERE id=%s", (chat, output))
    task = delivery.pending_deliveries(cur)[0]
    assert task["export_pair"] and task["output"] == output
    token = task["capability"]
    assert review_export(output, tmp_path) == (None, {"waiting": True})
    review = dict(morning_design_job_id=output, design_title="Original", upload_intent="new_product",
                  psd_sha256=hashlib.sha256(raw).hexdigest(), review_status="needs_attention",
                  review_notes="Check print detail")
    def write(meta):
        with zipfile.ZipFile(tmp_path / (output + ".zip"), "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Original.psd", raw)
            archive.writestr("Original.upload.json", json.dumps(meta))
    for invalid in (dict(morning_design_job_id="other"), dict(psd_sha256="0"*64)):
        write(review | invalid)
        with pytest.raises(ValueError):
            review_export(output, tmp_path)
    write(review)
    assert review_export(output, tmp_path, lambda _: 1/0)[1]["failure"] == "photoshop"
    from scripts.design_processor import ProcessorBusy
    from scripts.photoshop_dispatch import PhotoshopActivationUnavailable
    def fail(error):
        raise error
    for error in [PhotoshopActivationUnavailable(), ProcessorBusy(), ProcessorBusy()]:
        assert review_export(output, tmp_path, lambda _: fail(error))[1]["failure"] == "photoshop"
    diagnostic = json.loads((tmp_path / f"review-{output}.log").read_text())
    assert diagnostic["reason"] == "ProcessorBusy"
    assert diagnostic["previous_failure"]["reason"] == "PhotoshopActivationUnavailable"
    content, result = review_export(output, tmp_path, lambda _: "verified|28|001 / 100")
    assert content == raw and result["descriptor"] == descriptor
    monkeypatch.setattr(design_review_page, "_folder_entries", lambda provider, folder:
                        [v["meta"] for k, v in saved.items() if k.rsplit("/",1)[0] == folder])
    monkeypatch.setattr(queue, "verify_outputs", VERIFY_OUTPUTS)
    queue._sidecar_cache.clear()
    def scan():
        cur.execute("SELECT * FROM morning_design_jobs WHERE id=%s", (output,))
        return VERIFY_OUTPUTS([cur.fetchone()])
    delivery.transfer(token, "start", result["descriptor"])
    delivery.transfer(token, "chunk", chunk=content, offset=0, final=True)
    assert not scan()
    delivery.transfer(token, "receipt", result["review"])
    receipt = saved[root + "/JSON/Original.upload.json"]["meta"]
    revision = receipt["rev"]
    receipt["rev"] = "unrelated"
    assert not scan()
    receipt["rev"] = revision
    verified = scan()[output]
    assert verified["stage"] == 4 and "Check print detail" in verified["message"]
    queue.tick(store[1], [])
    completed = next(j for j in queue.list_jobs(display_only=True) if j["id"] == output)
    assert completed["label"] == "Done" and completed["file_path"] == root + "/Original.psd"
    assert "Check print detail" in completed["detail"] and not completed["can_recover"]
    assert len(saved) == 2


def test_header_tracks_real_bytes_and_commits_pair_without_another_tick(setup, store, monkeypatch):
    from companion_header import enrich_queues
    import design_publish_ad
    import design_review_metadata
    import product_upload_staff_queue
    cur, job, token, raw, descriptor, saved, _, review = setup
    output = job["id"]
    desktop = store[1]
    chat = "https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/" + output
    event = dict(id=output, state="submitted", chat_url=chat, generating=True)
    queue.tick(desktop, [event])
    monkeypatch.setattr(design_publish_ad, "dashboard", lambda: dict(jobs=[], online=True, enabled=True))

    def header():
        rows = enrich_queues(dict(upload={}, design={}))["design"]["jobs"]
        return next(j for j in rows if j["id"] == output)

    first = header()
    assert first["estimated"] and first["phase"] == "creating" and first["percent"] == 0
    queue.tick(desktop, [dict(event, activity="fingerprint")])
    active = header()
    assert active["last_signal"] and active["started_at"] == first["started_at"]
    assert "fingerprint" not in str(active)
    queue.tick(desktop, [dict(event, activity="fingerprint", finished=True, generating=False)])
    assert header()["phase"] == "checking"
    delivery.transfer(token, "start", descriptor)
    delivery.transfer(token, "chunk", chunk=raw[:40], offset=0)
    assert header()["percent"] == 37
    queue.tick(desktop, [dict(event, finished=True, generating=False, files_ready=output)])
    job = header()
    assert job["state"] == "running" and job["label"] == "Uploading PSD · 37%"
    assert job["phase"] == "upload" and "Ready for Review" not in job["detail"]
    assert job["started_at"] == first["started_at"]
    assert not job["estimated"] and not job["can_recover"]
    delivery.transfer(token, "chunk", chunk=raw[40:], offset=40, final=True)
    assert header()["label"] == "PSD uploaded · verifying JSON"
    assert header()["state"] == "running" and header()["percent"] < 100
    receipt = dict(morning_design_job_id=output, upload_intent="new_product", design_title="Original")
    read = design_review_metadata._read_sidecar
    monkeypatch.setattr(design_review_metadata, "_read_sidecar",
                        lambda provider, meta: (read(provider, meta)[0], dict(meta, rev="changed")))
    with pytest.raises(ValueError, match="revisions changed"):
        delivery.transfer(token, "receipt", receipt)
    assert header()["state"] == "running"
    monkeypatch.setattr(design_review_metadata, "_read_sidecar", read)
    invalidated = []
    monkeypatch.setattr(product_upload_staff_queue._HEADER_DISPLAYS, "invalidate_matching",
                        lambda predicate: invalidated.append(predicate(None)))
    delivery.transfer(token, "receipt", receipt)
    assert invalidated == [True]
    done = header()
    assert done["state"] == "complete" and done["label"] == "Done" and done["percent"] == 100
    assert "Total " in done["detail"] and "Verification " in done["detail"]
    before = delivery._load(cur, delivery.TIMING + output)
    assert {"queued", "claimed", "submitted", "ready", "transfer", "psd", "done"} <= before.keys()
    delivery.transfer(token, "receipt", receipt)
    assert before == delivery._load(cur, delivery.TIMING + output)
    assert len(saved) == 2


def test_retry_display_uses_attempt_clock_and_does_not_scan_before_receipt(setup, monkeypatch):
    import design_review_page
    from test_morning_design_queue import VERIFY_OUTPUTS
    cur, job, _, raw, descriptor, _, _, _ = setup
    attempt = "33333333-3333-4333-8333-333333333333"
    cur.execute("""UPDATE morning_design_jobs SET prompt=prompt || %s,stage=5,
        message='Ready for Review. Companion is verifying both originals.' WHERE id=%s RETURNING *""",
        ("\nQueue output receipt: " + attempt + "\n", job["id"]))
    retry = cur.fetchone()
    monkeypatch.setattr(design_review_page, "_folder_entries", lambda *a: pytest.fail("early scan"))
    assert not VERIFY_OUTPUTS([retry])
    delivery.checkpoint(cur, attempt, queued=100, claimed=103)
    token = delivery.capability(retry, cur)
    delivery.transfer(token, "start", descriptor)
    delivery.transfer(token, "chunk", chunk=raw[:53], offset=0)
    displayed = queue.list_jobs(display_only=True)[0]
    assert displayed["percent"] == 50 and "Queue 3.0s" in displayed["detail"]
    cur.execute("UPDATE app_settings SET updated_at=now()-interval '6 minutes' WHERE key=%s",
                (delivery.PREFIX + attempt,))
    stalled = queue.list_jobs(display_only=True)[0]
    assert not stalled["transferring"] and "No transfer progress" in stalled["detail"]


def test_partial_network_interruption_shows_retry_before_attention(setup):
    cur, job, token, raw, descriptor, *_ = setup
    key = job['id']
    cur.execute("""UPDATE morning_design_jobs SET stage=5, prompt=%s, message='Ready for Review.',
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' || id::text
        WHERE id=%s""", (delivery.EXPORT_MARKER, key))
    delivery.transfer(token, 'start', descriptor)
    delivery.transfer(token, 'chunk', chunk=raw[:40], offset=0)
    delivery.record_attempt(cur, dict(id=key, output=key, revision=0, code='network'))
    row = queue.list_jobs(display_only=True)[0]
    assert row['phase'] == 'retry' and row['transferring']
    assert 'retry scheduled' in row['label'] and 'interrupted at 37%' in row['detail']
    assert 'Ready for Review' not in row['detail']
    assert delivery.transfer(token, 'start', descriptor)['offset'] == 40
    delivery.transfer(token, 'chunk', chunk=raw[40:60], offset=40)
    assert queue.list_jobs(display_only=True)[0]['phase'] == 'upload'


def test_export_first_network_interruption_after_photoshop_uses_short_delay(setup):
    cur, job, *_ = setup
    key = job['id']
    cur.execute("""UPDATE morning_design_jobs SET stage=5, prompt=%s,
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' || id::text
        WHERE id=%s""", (delivery.EXPORT_MARKER, key))
    for revision, code in enumerate(['photoshop'] * 4 + ['network'] * 2):
        delivery.record_attempt(cur, dict(id=key, output=key, revision=revision, code=code))
        if code == 'network':
            state = delivery._load(cur, delivery.RECOVERY + key)
            assert state['attempts'] == revision + 1
            expected = 30 if revision == 4 else 120
            assert expected - 2 <= state['due'] - delivery.time.time() <= expected + 1


def test_export_photoshop_retry_budget_is_separate_from_sync(setup):
    cur, job, *_ = setup
    key = job['id']
    cur.execute("""UPDATE morning_design_jobs SET stage=5, prompt=%s, message='Ready for Review.',
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' || id::text
        WHERE id=%s""", (delivery.EXPORT_MARKER, key))
    for revision, code in enumerate(['sync'] * 8 + ['photoshop'] * 6):
        delivery.record_attempt(cur, dict(id=key, output=key, revision=revision, code=code))
        state = delivery._load(cur, delivery.RECOVERY + key)
        assert state['hold'] == (revision == 13)
        cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s', (key,))
        status = delivery.diagnostics(cur, [cur.fetchone()])[str(key)]
        if revision < 10:
            assert not status.get('review_warning')
        else:
            assert status['review_warning'] == 'photoshop'
            assert status['checks'] == revision - 7
            assert f'check {revision-7} of 6' in status['detail']
        if revision == 8:
            assert 28 <= state['due'] - delivery.time.time() <= 31
            assert queue.list_jobs(display_only=True)[0]['label'] == 'Photoshop verification · retry scheduled'
    assert not delivery.pending_deliveries(cur)
    shown = queue.list_jobs(display_only=True)[0]
    assert shown['can_recover'] and 'processor lock' in shown['detail']

@pytest.mark.parametrize('kind', ['linked', 'draft', 'legacy', 'ambiguous', 'scene'])
def test_companion_edit_transfer_preserves_selected_target(setup, store, monkeypatch, kind):
    scene = kind == 'scene'
    if scene:
        kind = 'draft'
    from unittest.mock import AsyncMock
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    import product_upload_api as api
    from product_upload_services import Dropbox
    from psd_directory import ROOT
    import design_edit_delivery as edits
    import design_review_replace
    from test_morning_design_queue import VERIFY_OUTPUTS
    cur, job, token, raw, descriptor, saved, _, review = setup
    path = review + '/Selected.psd'
    source = dict(id='id:selected', rev='old', path_display=path, name='Selected.psd',
                  content_hash='original', size=100, **{'.tag':'file'})
    saved[path] = dict(meta=source)
    old = dict(design_title='Selected', morning_design_job_id='inherited', upload_intent='existing_product_refresh',
               existing_shopify_product_id='123', dropbox_file_id=source['id'], dropbox_revision='old', dropbox_path=path)
    side = review + '/JSON/Selected.upload.json'
    if kind == 'linked':
        saved[side] = dict(meta=dict(id='id:side', rev='old-json', path_display=side), raw=json.dumps(old))
    if kind in ('legacy', 'ambiguous'):
        live_path = ROOT + '/Selected.psd'
        for number in ([123] if kind == 'legacy' else [123, 456]):
            gid = 'gid://shopify/Product/' + str(number)
            cur.execute("INSERT INTO shopify_products(shopify_product_id,status) VALUES(%s,'ACTIVE')",(gid,))
            cur.execute('INSERT INTO product_psd_mappings(shopify_product_gid,dropbox_file_id,file_path) VALUES(%s,%s,%s)',
                        (gid, 'id:live'+str(number), live_path))
        if kind == 'legacy':
            saved[live_path] = dict(meta=dict(source,id='id:live123',path_display=live_path))
    monkeypatch.setattr(api, '_gallery_review_user', AsyncMock(return_value={'id':'reviewer'}))
    monkeypatch.setattr(api, 'Dropbox', Dropbox)
    route = '/api/design-review/edit-queue'
    with TestClient(Starlette(routes=[Route(route,api.review_edit_enqueue,methods=['POST'])])) as client:
        def post(rev='old', **extra):
            return client.post(route, params=dict(id=source['id'],rev=rev),
                               json=dict(comments='Only move the title',**extra),headers={'Origin':'http://testserver'})
        assert post('stale').status_code == 409
        response = post()
        if kind == 'ambiguous':
            assert response.status_code == 409 and 'No unique active' in response.json()['error']
            assert 'unpublished_source' not in response.json()
            assert post(unpublished_source='forged').status_code == 409
            cur.execute("SELECT id FROM morning_design_jobs WHERE section='edit'")
            assert not cur.fetchone() and len(saved) == 1
            return
        if kind == 'draft':
            assert response.status_code == 409 and not response.json()['queued']
            confirmation = response.json()['unpublished_source']
            source['rev'] = 'changed'
            assert post('changed',unpublished_source=confirmation).status_code == 409
            source['rev'] = 'old'
            response = post(unpublished_source=confirmation)
            assert len(saved) == 1
        assert response.status_code == 200, response.text
    cur.execute('UPDATE morning_design_jobs SET stage=4 WHERE id=%s',(job['id'],))
    job, = queue.tick(store[1], [])['jobs']
    assert job['id'] == response.json()['id'] and edits.DRAFT not in job['prompt']
    chat = 'https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' + job['id']
    cur.execute("UPDATE morning_design_jobs SET stage=2, chat_url=%s WHERE id=%s", (chat, job['id']))
    if scene:
        assert job['id'] + '.background.png' in job['prompt']
        queue.tick(store[1], [dict(id=job['id'], state='blocked', finished=True, generating=False,
                                   chat_url=chat, reason='Image generation blocked. Background SHA256 ' + 'a'*64)])
    offer, = delivery.pending_deliveries(cur)
    assert offer['export_pair'] and offer['output'] == job['id']
    token = offer['capability']
    delivery.transfer(token, 'start', descriptor)
    delivery.transfer(token, 'chunk', chunk=raw, offset=0, final=True)
    payload = dict(morning_design_job_id=job['id'], upload_intent='new_product', design_story='Updated',
                   psd_sha256=hashlib.sha256(raw).hexdigest())
    if scene:
        payload.update(scene_background_sha256='a'*64, review_status='needs_attention')
        with pytest.raises(ValueError, match='scene receipt'):
            delivery.transfer(token, 'receipt', dict(payload, scene_background_sha256='0'*64))
    if kind == 'draft':
        source['content_hash'] = 'changed'
        with pytest.raises(ValueError, match='confirmed unpublished'):
            delivery.transfer(token, 'receipt', payload)
        assert side not in saved
        source['content_hash'] = 'original'
    with pytest.raises(ValueError, match='selected job'):
        delivery.transfer(token, 'receipt', dict(payload, review_edit_source_revision='wrong'))
    result = delivery.transfer(token, 'receipt', payload)
    assert ' - EDIT-old - STAGING' in result['metadata']['name']
    value = json.loads(saved[result['receipt']['path_display']]['raw'])
    if kind == 'draft':
        assert value['upload_intent'] == 'new_product' and not value.get('existing_shopify_product_id')
    elif kind == 'legacy':
        assert value['existing_shopify_product_id'] == 'gid://shopify/Product/123'
        assert saved[live_path]['meta']['rev'] == 'old'
    else:
        assert value['existing_shopify_product_id'] == '123' and value['morning_design_job_id'] == 'inherited'
    assert value['review_edit_job_id'] == job['id'] and value['design_story'] == 'Updated'
    cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s', (job['id'],))
    row = cur.fetchone()
    assert row['stage'] == 5 and source['rev'] == 'old'
    if kind == 'linked':
        # A layer hold must show immediately even with fresh upload receipts.
        def reject(*args, **kwargs):
            raise design_review_replace.ArtworkStructureError('Missing hidden ORIGINAL EDITABLE ARTWORK.')
        monkeypatch.setattr(design_review_replace, 'apply', reject)
        VERIFY_OUTPUTS([row])
        held = next(item for item in queue.list_jobs(display_only=True) if item['id'] == job['id'])
        assert held['can_recover'] and not held['transferring']
        assert 'Review delivery failed. Staged edit retained.' in held['detail']
        assert 'Missing hidden ORIGINAL EDITABLE ARTWORK' in held['detail']
        monkeypatch.setattr('product_upload_staff_queue.can_control_queues', lambda user: True)
        queue.control(job['id'], {}, held['updated_at'], 'recover')
        assert not delivery.pending_deliveries(cur)
    def apply(provider, original, trial, staged, companion):
        assert staged == result['metadata']['path_display'] and companion['edit_id'] == job['id']
        assert companion['confirmed_draft'] is (kind == 'draft')
        if scene:
            assert companion['scene_background_sha256'] == 'a'*64
        final = dict(source, rev='new', content_hash=descriptor['content_hash'])
        if kind == 'linked':
            companion['label_repair'] = dict(source_hash=descriptor['content_hash'],
                                            content_hash='new-hash', sha256='b'*64, size=1234)
            final.update(content_hash='new-hash', size=1234)
            value['psd_sha256'] = 'b'*64
        saved[path]['meta'] = final
        saved[side]['raw'] = json.dumps(dict(value, dropbox_file_id=source['id'], dropbox_revision='new', dropbox_path=path))
        saved[side]['meta']['rev'] = 'new-json'
        return final, None, []
    monkeypatch.setattr(design_review_replace, 'apply', apply)
    VERIFY_OUTPUTS([row])
    cur.execute('SELECT * FROM morning_design_jobs WHERE id=%s', (job['id'],))
    done = cur.fetchone()
    assert done['stage'] == 4 and done['file_rev'] == 'new' and done['file_path'] == path
    if kind == 'linked':
        assert 'repaired and verified' in done['message']
        delivered = delivery._load(cur, delivery.PREFIX + job['id'])
        assert delivered['content_hash'] == 'new-hash' and delivered['offset'] == 1234
        assert delivered['label_repair']['source_hash'] == descriptor['content_hash']
    assert delivery.diagnostics(cur, [done])[job['id']]['applied_source_revision'] == 'old'
    if scene:
        assert 'Original subject and uniform retained' in done['message']
    assert not delivery.pending_deliveries(cur)


def test_legacy_edit_restores_only_byte_identical_mapped_review_copy(setup):
    from design_edit_delivery import legacy_link, legacy_marker, brief, staged_value, SHARED
    from design_review_metadata import _handoff_details
    from product_upload_services import Dropbox
    from psd_directory import ROOT
    cur, job, _, _, _, saved, _, review = setup
    source = dict(id='id:review', rev='before', name='Legacy.psd', size=120, content_hash='identical',
                  path_display=review+'/Legacy.psd', **{'.tag':'file'})
    live = dict(source, id='id:live', path_display=ROOT+'/Legacy.psd')
    for item in (source, live):
        saved[item['path_display']] = dict(meta=item)
    target = 'gid://shopify/Product/123'
    cur.execute("INSERT INTO shopify_products(shopify_product_id,status) VALUES(%s,'ACTIVE')",(target,))
    cur.execute('INSERT INTO product_psd_mappings(shopify_product_gid,dropbox_file_id,file_path) VALUES(%s,%s,%s)',
                (target,live['id'],live['path_display']))
    provider = Dropbox()
    live['content_hash'] = 'other'
    with pytest.raises(ValueError, match='differs'):
        legacy_link(provider, source)
    live['content_hash'] = 'identical'
    details = _handoff_details(legacy_link(provider, source), source)
    prompt = brief('Keep the title', source) + SHARED + legacy_marker(details)
    row = dict(id=job['id'], file_id=source['id'], file_rev='before', section='edit', prompt=prompt)
    row['prompt'] += delivery.instructions(row)
    payload = dict(morning_design_job_id=job['id'], upload_intent='new_product')
    with pytest.raises(ValueError, match='mapping changed'):
        staged_value(provider,dict(row,prompt=prompt.replace(target,'wrong')),payload)
    assert len(saved) == 2
    value = staged_value(provider,row,payload)
    assert value['existing_shopify_product_id'] == target and value['upload_intent'] == 'existing_product_refresh'
    assert value['review_edit_source_revision'] == 'before' and value['review_edit_job_id'] == job['id']
    assert len(saved) == 3 and review+'/JSON/Legacy.upload.json' in saved
    assert saved[live['path_display']]['meta'] == live

def test_one_active_transfer_does_not_turn_waiting_design_into_a_failure(store):
    from uuid import uuid4
    from datetime import datetime, timezone, timedelta
    cur, _ = store
    first, second = str(uuid4()), str(uuid4())
    earlier = datetime.now(timezone.utc)-timedelta(minutes=10)
    jobs = [dict(id=key, stage=5, section='manual', message='Ready for Review.',
                 updated_at=earlier, prompt='', file_path='') for key in (first, second)]
    delivery._save(cur, delivery.PREFIX+first, dict(size=10000,offset=3500))
    delivery._save(cur, delivery.RECOVERY+second, dict(
        code='photoshop', photoshop_checks=4, attempts=6, hold=False, due=1))
    progress = delivery.diagnostics(cur,jobs)
    assert progress[first]['percent']==35
    assert progress[second]['label']=='Waiting for current PSD transfer'
    assert 'review_warning' not in progress[second]
    cur.execute("UPDATE app_settings SET updated_at=now()-interval '6 minutes' WHERE key=%s",
                (delivery.PREFIX+first,))
    progress = delivery.diagnostics(cur,jobs)
    assert progress[first]['review_warning']=='stalled'
    assert progress[second]['review_warning']=='photoshop'
    assert 'retry due' in progress[second]['label']
    delivery._save(cur, delivery.RECOVERY+second, dict(
        code='photoshop', photoshop_checks=6, attempts=8, hold=True, due=1))
    progress = delivery.diagnostics(cur,jobs)
    assert not progress[second]['label'] and 'paused' in progress[second]['detail']


@pytest.mark.parametrize('code', ['host','network','sync'])
def test_only_repeated_or_overdue_export_warnings_reach_repair(setup, code):
    from datetime import datetime, timezone, timedelta
    cur, job, *_ = setup
    key = job['id']
    cur.execute("""UPDATE morning_design_jobs SET stage=5, prompt=%s, message='Ready for Review.',
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' || id::text
        WHERE id=%s RETURNING *""",(delivery.EXPORT_MARKER,key))
    row=cur.fetchone()
    for n in range(3):
        delivery.record_attempt(cur,dict(id=key,output=key,revision=n,code=code))
        diag=delivery.diagnostics(cur,[row])[key]
        if n<2 or code=='sync':
            assert 'review_warning' not in diag
    row['updated_at']=datetime.now(timezone.utc)-timedelta(minutes=6)
    assert delivery.diagnostics(cur,[row])[key]['review_warning']==code
    assert 'review_warning' not in delivery.diagnostics(cur,[dict(row,stage=2)])[key]

def test_daily_status_shares_transient_retry_and_repeated_warning(setup):
    import design_delivery_health as health
    from home_brief_calendar import HISTORY_PREFIX
    cur,job,*_=setup
    cur.execute('SELECT value FROM app_settings WHERE key=%s',(HISTORY_PREFIX+'2026-11-17',))
    edition=cur.fetchone()['value']
    delivery.companion_seen('1.7.124')
    key=job['id']
    cur.execute("""UPDATE morning_design_jobs SET stage=5, message='Ready for Review.',
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/' || id::text
        WHERE id=%s""",(key,))
    for n in range(3):
        delivery.record_attempt(cur,dict(id=key,output=key,revision=n,code='photoshop'))
        result=health.status(date(2026,11,17),edition,connect=queue.connect)
        assert not result['ready']
        if n<2:
            assert result['counts']['active']==1 and not result['failures']
        else:
            assert result['needs_attention'] and result['counts']['incomplete']==1
            assert result['failures'][0]['reason']==delivery.REVIEW_WARNINGS['photoshop']
