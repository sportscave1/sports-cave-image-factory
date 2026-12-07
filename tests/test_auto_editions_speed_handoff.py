"""Synthetic SQL/PNG/ICC and loopback tests; no live credentials or providers."""
import asyncio
import json
from pathlib import Path
import shutil
import threading
import time
import uuid
from unittest.mock import Mock

import pytest
import auto_editions as ae
import auto_editions_technical as technical
import auto_editions_verification_handoff as handoff
from auto_editions_onboarding_store import Queue
from tests.test_auto_editions_technical import flow,store,database,pglite_database,PID,rows,protected
from tests.test_companion_phase2_transfers import receiver,payload
from companion_transfer import Controller,post_file


def reserve(flow):
    d,sql,record,assets,root=flow
    token=str(uuid.uuid4())
    sql.execute("UPDATE auto_edition_onboarding SET status='Preparing',lease_token=%s,lease_until=now()+interval '1 hour'",(token,))
    job=Queue(d.connect).checkpoint(PID,token,'fixture','Blocked','Technical verification pending.',
        digest=record['hash'],reserve_technical=True)
    assert job and job['state']=='Processing'
    return job


def test_import_reservation_excludes_cloud_worker_and_keeps_quality(flow):
    d,sql,record,assets,root=flow;before=protected(sql)
    job=reserve(flow);service=technical.Technical(d.connect)
    service.seed()
    assert service.claim(PID) is None
    assert len(rows(sql,'auto_edition_technical_checks'))==1
    sql.execute("SELECT EXTRACT(epoch FROM lease_until-now()) AS seconds FROM auto_edition_technical_checks")
    assert 0<float(sql.fetchone()['seconds'])<=300
    assets.fetch.side_effect=AssertionError('Fresh import must not download again')
    hashes={p.name:ae.file_hash(p) for p in root.glob('*.png')}
    assert service.run_one(assets,job=job,local_root=root)=='Cloud Ready'
    assert assets.fetch.call_count==0
    assert {p.name:ae.file_hash(p) for p in root.glob('*.png')}==hashes
    assert protected(sql)==before
    assert len([r for r in rows(sql,'auto_edition_onboarding_audit') if r['event']=='technical_cloud_ready'])==1


def test_interrupted_import_recovers_and_old_owner_cannot_commit(flow):
    d,sql,record,assets,root=flow
    job=reserve(flow);service=technical.Technical(d.connect)
    sql.execute("UPDATE auto_edition_technical_checks SET lease_until=now()-interval '1 second'")
    replacement=service.claim(PID)
    assert replacement['lease_token']!=job['lease_token']
    assert service.run_one(assets,job=job,local_root=root)=='Superseded'
    assert service.run_one(assets,job=replacement)=='Cloud Ready'
    assert len([r for r in rows(sql,'auto_edition_onboarding_audit') if r['event']=='technical_cloud_ready'])==1


@pytest.mark.parametrize('fault',['pixels','icc','source'])
def test_reserved_local_path_retains_integrity_gates(flow,fault):
    d,sql,record,assets,root=flow;job=reserve(flow)
    if fault=='source':assets.integration.psd_open_metadata.side_effect=lambda *a,**k:{'id':'id:changed'}
    else:
        from PIL import Image
        path=root/'number-2.png'
        with Image.open(path) as original:
            image=original.copy();icc=original.info.get('icc_profile')
        if fault=='pixels':image.putpixel((0,0),(123,45,67))
        image.save(path,icc_profile=icc if fault=='pixels' else None)
    assert technical.Technical(d.connect).run_one(assets,job=job,local_root=root)=='Failed'
    assert not rows(sql,'auto_edition_layouts')


def test_progress_renews_owner_but_expired_owner_never_resurrects(flow):
    d,sql,record,assets,root=flow;job=reserve(flow);service=technical.Technical(d.connect)
    sql.execute("UPDATE auto_edition_technical_checks SET lease_until=now()+interval '1 second'")
    assert service.renew(job)
    sql.execute("SELECT EXTRACT(epoch FROM lease_until-now()) AS seconds,reason FROM auto_edition_technical_checks")
    value=sql.fetchone();assert float(value['seconds'])>80 and value['reason']=='Verifying imported assets'
    sql.execute("UPDATE auto_edition_technical_checks SET lease_until=now()-interval '1 second'")
    assert service.renew(job) is False


def test_total_deadline_requeues_without_approval(flow,monkeypatch):
    d,sql,record,assets,root=flow;job=reserve(flow)
    monkeypatch.setattr(technical,'MAX_RUN_SECONDS',-1)
    assert technical.Technical(d.connect).run_one(assets,job=job,local_root=root)=='Pending'
    assert not rows(sql,'auto_edition_layouts')
    assert rows(sql,'auto_edition_technical_checks')[0]['lease_token'] is None


def test_async_receipt_precedes_verification_and_snapshot_survives_cleanup(flow,monkeypatch,tmp_path):
    import auto_editions_setup_api as api
    import auto_editions_onboarding_api as onboarding
    import product_upload_services
    import auto_editions_review_thumbnails
    from auto_editions_store import Preparations
    d,sql,record,assets,root=flow
    token=str(uuid.uuid4())
    sql.execute("UPDATE auto_edition_onboarding SET status='Preparing',lease_token=%s,lease_until=now()+interval '1 hour'",(token,))
    m=record['manifest'];scratch=tmp_path/'request';scratch.mkdir();archive=scratch/'package.zip';archive.write_bytes(b'fixture')
    def unpack(_,target,*args,**kw):
        for asset in [m['master'],*m['patches'].values()]:shutil.copyfile(root/asset['name'],target/asset['name'])
        return m,record['proofs']
    monkeypatch.setattr(api,'unpack',unpack)
    monkeypatch.setattr(api.runtime,'storage',lambda:assets)
    monkeypatch.setattr(api.runtime,'stores',lambda:(Preparations(d.connect),None))
    monkeypatch.setattr(onboarding,'queue',lambda:Queue(d.connect))
    monkeypatch.setattr(product_upload_services,'enabled',lambda:False)
    monkeypatch.setattr(auto_editions_review_thumbnails,'schedule_prepared',lambda *a:False)
    assets.publish_preparation=Mock(return_value=record['receipts'])
    entered=threading.Event();release=threading.Event();finished=threading.Event();result=[];snapshot=[]
    original=technical.Technical.run_one
    def delayed(self,*args,**kw):
        snapshot.append(Path(kw['local_root']));entered.set()
        try:
            assert release.wait(15)
            result.append(original(self,*args,**kw))
        finally:finished.set()
    monkeypatch.setattr(technical.Technical,'run_one',delayed)
    setup=dict(actor_id='fixture',context=dict(automatic=True,product_gid=PID,lease_token=token,
        source=m['source'],number=1,total=m['edition_total']))
    try:
        response=asyncio.run(api.import_archive(archive,setup,lambda:None,time.monotonic(),{}))
        assert entered.wait(5) and not finished.is_set()
        assert response['uploaded'] and response['verification_pending'] and response['status']=='Uploading'
        assert technical.Technical(d.connect).claim(PID) is None
        shutil.rmtree(scratch)
        assert all((snapshot[0]/a['name']).is_file() for a in [m['master'],*m['patches'].values()])
        assert handoff.schedule(Mock(),assets,{},m,root) is False  # bounded, no queued snapshots
    finally:
        release.set();assert finished.wait(15)
    assert result==['Cloud Ready'] and assets.fetch.call_count==0
    deadline=time.monotonic()+5
    while snapshot[0].exists() and time.monotonic()<deadline:time.sleep(.02)
    assert not snapshot[0].exists()


def test_failed_snapshot_releases_slot_and_retains_source(tmp_path):
    manifest=dict(master={'name':'missing.png'},patches={})
    with pytest.raises(ValueError):handoff.schedule(Mock(),Mock(),{},manifest,tmp_path)
    assert handoff.SLOT.acquire(blocking=False)
    handoff.SLOT.release()


@pytest.mark.parametrize('outcome',['Uploading','Cloud Ready','Failed'])
def test_reconnect_reports_actual_verification_outcome(flow,monkeypatch,outcome):
    import auto_editions_onboarding_api as api
    import files_upload_api as files
    from tests.test_auto_editions_api import request
    from tests.test_auto_editions_discovery import asset
    d,sql,record,assets,root=flow;job=reserve(flow)
    token=rows(sql,'auto_edition_onboarding')[0]['lease_token']
    with d.connect() as conn,conn.cursor() as cur:Queue.audit(cur,PID,'fixture','claimed',{'lease':str(token)})
    service=technical.Technical(d.connect)
    if outcome=='Cloud Ready':assert service.run_one(assets,job=job,local_root=root)=='Cloud Ready'
    if outcome=='Failed':service.fail(job,'Fixture verification failure')
    async def actor(_):return {'id':'fixture'}
    monkeypatch.setattr(api,'preparation_actor',actor)
    monkeypatch.setattr(api,'host_health',lambda *a:None)
    monkeypatch.setattr(api,'queue',lambda:Queue(d.connect))
    monkeypatch.setattr(files,'_dropbox_context',lambda:{'access_token':'synthetic'})
    monkeypatch.setattr(files.dropbox_integration,'psd_open_metadata',lambda *a,**kw:asset())
    req=request('POST',body=dict(product_gid=PID,lease_token=str(token)))
    req.scope['headers'].append((b'x-sports-cave-preparation-host',b'synthetic'))
    response=asyncio.run(api.reconnect(req))
    assert response.status_code==200,response.body
    value=json.loads(response.body)['completed']
    # Current production projects a failed verification as the Repair state.
    assert value['status']==('Repair' if outcome=='Failed' else outcome) and value['uploaded']
    assert value['verification_pending']==(outcome=='Uploading')


def test_idle_connection_is_refreshed_but_adjacent_requests_reuse(tmp_path):
    path=payload(tmp_path);controller=Controller();controller.configure(dict(mode='Maximum speed'))
    with receiver() as (url,records,connections):
        post_file(controller,url+'/bulk',path,{})
        post_file(controller,url+'/bulk',path,{})
        assert len(connections)==1
        controller.session_last_used-=61
        _,trace=post_file(controller,url+'/bulk',path,{})
        assert trace['connection_reset']=='idle' and len(connections)==2
        assert len(records)==3 and all(r['bytes']==path.stat().st_size for r in records)


def test_broken_connection_is_discarded_without_transport_replay(tmp_path):
    import requests
    path=payload(tmp_path,8*1024**2);controller=Controller();controller.configure(dict(mode='Maximum speed'))
    with receiver(stall=True) as (url,records,connections):
        with pytest.raises(requests.RequestException):post_file(controller,url+'/bulk',path,{},timeout=(.1,.1))
        assert controller.session is None and len(connections)==1 and not records
        assert controller.last['connection_reset']=='request_failure'
    with receiver() as (url,records,connections):
        response,_=post_file(controller,url+'/bulk',path,{})
        assert response.status_code==200 and len(records)==1
