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
def setup(store, monkeypatch):
    cur, desktop = store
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
    assert verified['stage']==5 and 'Photographic review pending' in verified['message']


def test_handoff_frees_generation_slot_and_holds_mismatched_originals(store):
    cur,token=store
    publish(cur,count=2)
    first=queue.tick(token,[])['jobs'][0]
    chat='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/11111111-1111-4111-8111-111111111111'
    event=dict(id=first['id'],state='submitted',finished=True,generating=False,chat_url=chat,files_ready=first['id'])
    result=queue.tick(token,[event])
    assert result['jobs'][0]['id']!=first['id']
    assert next(j for j in queue.list_jobs(display_only=True) if j['id']==first['id'])['label']=='Artwork saved · checking delivery'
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
    report=dict(id=first['id'], output=first['output'], code='links')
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
    assert [j['id'] for j in delivery.pending_deliveries(cur)]==[first['id']]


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
