"""Paired desktop with fake Dropbox. No provider or business action."""
import hashlib
import json
import time
from io import BytesIO
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PIL import Image

from tests.test_product_upload_room_stages import database, env, setup_staged, ADMIN
from product_upload_room_resume import LOST
import product_upload_shopify_transfer as transfer


def test_recover_only_the_held_room(env,monkeypatch):
    queue,token,job,key,result,_,verify=setup_staged(env,monkeypatch)
    store,sql,provider=env
    stages=result['room_stages']['stages']
    chat='https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/c/'+str(uuid4())
    for i,color in enumerate(('red','green','blue')):
        event=dict(id=stages[i]['id'],index=i,plate_client=1,failure='plate_only' if i else 'refusal',
                   complete=False,image=False)
        msg=dict(id=job,state='submitted',room_stage=event,chat_url=chat)
        ticket=queue.tick(token,msg)['job']['room_stage']['room_ticket']
        image=BytesIO()
        Image.new('RGB',(1024,1024),color).save(image,'WEBP',lossless=True)
        raw=image.getvalue()
        sha=hashlib.sha256(hashlib.sha256(raw).digest()).hexdigest()
        path=ticket['folder']+'/'+ticket['filename']
        meta=dict(id='id:'+color,rev='123',name=ticket['filename'],path_display=path,
                  content_hash=sha,size=len(raw))
        receipt=dict(ticket=ticket,qa=True,empty_frame=True,content_hash=sha,plate=str(i)*64)
        if i==2:
            break
        provider.files[path]=meta
        provider.api.get_psd_file_response.return_value=meta,Mock(iter_content=lambda **kw:[raw])
        event['receipt']=receipt
        assert queue.tick(token,msg)['job']['room_stage']['index']==i+1
    prior=store.read(key,ADMIN['id'])['data']['staff_mapping']['room_stages']['completed']
    queue.advance(job,ADMIN['id'],7,LOST)
    def latest():
        with queue.connect() as conn,conn.cursor() as cur:
            cur.execute('SELECT * FROM product_upload_staff_jobs WHERE id=%s',(job,))
            return queue.public(cur.fetchone())
    failed=latest()
    query=dict(control='room-offer')
    with pytest.raises(PermissionError):
        queue.tick('wrong',query)
    assert not queue.tick(token,query)
    cid=str(uuid4())
    watch=dict(lane='upload',incident=cid,status='Needs attention',eligible=True,seen=time.time(),
               latest=dict(stage=7,state='failed',id=job,dispatch=job,updated=failed['updated_at'],room_contact_lost=True))
    with queue.connect() as conn,conn.cursor() as cur:
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                    ('recovery_fix:v1',json.dumps(dict(watches={'upload:'+job:watch}))))
    offer=queue.tick(token,query)['offer']
    assert offer['chat']==chat and offer['ticket']==ticket
    check=dict(control='room-prepare',offer=offer,incident=cid)
    assert not queue.tick(token,dict(check,offer=dict(offer,chat='other')))
    assert queue.tick(token,check)==dict(ready=True,receipt_only=False)
    queue.settings(False)
    assert not queue.tick(token,check)
    queue.settings(True)
    complete=dict(check,control='room-receipt',receipt=receipt)
    assert queue.tick(token,complete)==dict(wait=True)
    provider.files[path]=meta
    provider.api.get_psd_file_response.return_value=meta,Mock(iter_content=lambda **kw:[raw])
    assert queue.tick(token,check)['receipt_only']
    assert not queue.tick(token,dict(complete,receipt=dict(receipt,empty_frame=False)))
    assert queue.tick(token,dict(complete,receipt=dict(receipt,qa=False)))==dict(wait=True)
    assert queue.tick(token,complete)==dict(verified=True)
    assert not queue.tick(token,complete)
    rooms=store.read(key,ADMIN['id'])['data']['staff_mapping']['room_stages']
    assert rooms['completed'][:2]==prior and len(rooms['completed'])==3 and not rooms.get('finish_submitted')
    assert 'held' not in rooms and rooms['completed'][2]['ticket']==ticket
    ready=latest()
    assert ready['shopify_resumable'] and ready['manual'] and ready['dispatch_id']==job
    import recovery_signals as signals
    from recovery_companion import browser_idle
    signal=signals.checkpoint('upload',dict(ready,state='failed'))
    assert signal['room_ready'] and signal['state']=='pending'
    feeds={lane:dict(jobs=[],online=True,enabled=True) for lane in signals.LANES}
    feeds['upload']['jobs']=[signal]
    monitor=dict(watches={'upload:'+job:watch})
    signals.observe(monitor,feeds,int(time.time()))
    signals.observe(monitor,feeds,int(time.time())+30)
    assert not monitor['watches'] and len(monitor['history'])==1
    assert monitor['history'][0]['status']=='Images recovered' and browser_idle(feeds)
    with pytest.raises(ValueError,match='Resume Shopify'):
        queue.restart(job,ADMIN,ready['updated_at'])
    source=store.read(key,ADMIN['id'])['data']['source']
    with pytest.raises(ValueError,match='Resume Shopify'):
        queue.enqueue(ADMIN,source,'Same artwork','Motorsport')
    assert latest()['dispatch_id']==job and latest()['room_ready']
    assert store.read(key,ADMIN['id'])['data']['staff_mapping']['room_stages']==rooms
    # Simulate a separate administrator decision, never use a real Shopify service.
    provider.files[path]['rev']='different'
    with pytest.raises(ValueError):
        transfer.resume(job,ADMIN,ready['updated_at'])
    provider.files[path]['rev']='123'
    assert transfer.resume(job,ADMIN,ready['updated_at'])['stage']==5
    restored=store.read(key,ADMIN['id'])['data']['staff_mapping']['shopify_resume']
    assert restored['previous_marker']=='SC_UPLOAD_STAGE: '+ticket['nonce']*2
    assert restored['empty_finish'] and 'STEP 2 — Convert' not in restored['prompt']
    verify.assert_not_called()
