"""Upload contention/restart regression; synthetic packages and loopback only."""
import asyncio
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from unittest.mock import Mock,patch
import zipfile

import pytest
import requests
from starlette.requests import Request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/studio'))
import auto_editions_local as local
import auto_editions_setup_api as setup
from companion_transfer import Controller


@pytest.fixture
def retained(tmp_path,monkeypatch):
    root=tmp_path/'Documents/SportsCaveAutoEditions';folder=root/('a'*48);folder.mkdir(parents=True)
    monkeypatch.setattr(Path,'home',lambda:tmp_path)
    monkeypatch.setattr(local,'HOST_FILE',root/'isolated-host.dpapi')
    monkeypatch.setattr(local,'JOBS',{})
    monkeypatch.setattr(local,'RECOVERY_CURSOR',0)
    monkeypatch.setattr(local,'HOST_STOP',threading.Event())
    monkeypatch.setattr(local,'HOST_WAKE',threading.Event())
    monkeypatch.setattr(local,'HOST_BUSY',threading.Event())
    monkeypatch.setattr(local,'cancellation_check',lambda *a,**kw:False)
    controller=Controller();controller.configure({'mode':'Maximum speed'})
    monkeypatch.setattr(local,'transfer_controller',lambda:controller)
    monkeypatch.setattr(local,'release_verified_temporary_files',Mock())
    ctx=dict(automatic=True,product_gid='gid://shopify/Product/1',lease_token='synthetic-owned',
             source={'file_id':'id:synthetic','revision':'rev1'},total=100,number=37)
    archive=folder/'prepared.zip'
    manifest=dict(source=ctx['source'],edition_total=100,source_dimensions=[2835,2004],
                  preparation_geometry={'scale':4},colour_evidence={'icc_sha256':'a'*64,'pixels_converted':False})
    with zipfile.ZipFile(archive,'w') as z:z.writestr('manifest.json',json.dumps(manifest))
    row=dict(context=ctx,folder=folder,status='Working',created=local.time.monotonic(),grant={},phase='Uploading')
    return row,archive


def test_busy_endpoint_defers_without_reading_body_or_consuming_grant():
    async def receive():raise AssertionError('Busy endpoint must not read a package body')
    request=Request(dict(type='http',method='POST',path='/',headers=[],query_string=b''),receive)
    lock=Mock();lock.acquire.return_value=False
    with patch.object(setup,'grant_context',return_value={'context':{},'actor_id':'synthetic'}),patch.object(setup,'IMPORT_LOCK',lock):
        response=asyncio.run(setup.package(request))
    assert response.status_code==503 and response.headers['retry-after']=='30'
    assert json.loads(response.body)['code']=='preparation_verifier_busy'
    lock.release.assert_not_called()
    lock.acquire.return_value=True
    with patch.object(setup,'grant_context',return_value={'context':{},'imported':True}),patch.object(setup,'IMPORT_LOCK',lock):
        assert asyncio.run(setup.package(request)).status_code==409
    lock.release.assert_called_once()


@pytest.mark.parametrize('legacy',[False,True])
def test_busy_survives_repeated_restarts_then_uploads_same_bytes(retained,monkeypatch,legacy):
    row,archive=retained;original=archive.read_bytes();received=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            received.append(self.rfile.read(int(self.headers['Content-Length'])))
            busy=len(received)<=5
            body=({'error':'Another preparation is being verified. Retry shortly.'} if legacy else
                  {'code':'preparation_verifier_busy','retryable':True}) if busy else {
                  'preparation_hash':'c'*64,'status':'Cloud Ready','source':row['context']['source']}
            data=json.dumps(body).encode()
            self.send_response((409 if legacy else 503) if busy else 200)
            self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    grant=dict(base_url=f'http://127.0.0.1:{server.server_port}',ticket='synthetic',secret='synthetic')
    row['grant']=grant;local.JOBS[archive.parent.name]=row
    monkeypatch.setattr(local,'context',lambda g:row['context'])
    monkeypatch.setattr(local,'reconnect',lambda r:None)
    monkeypatch.setattr(local,'host_request',lambda *a,**kw:{'grant':grant})
    native=Mock(side_effect=AssertionError('Upload recovery must never reopen Photoshop'))
    monkeypatch.setattr(local,'inspect',native);monkeypatch.setattr(local,'package_finished',native)
    failure=Mock();monkeypatch.setattr(local,'report_failure',failure)
    try:
        local.upload_prepared(archive.parent.name,archive)
        for cycle in range(5):
            saved=json.loads((archive.parent/'job-state.json').read_text())
            assert saved['status']=='Recovering' and saved['upload_recovery_pending']
            assert not saved['checkpoint_pending'] and saved['recovery_failures']==0
            assert saved['upload_archive_sha256']==hashlib.sha256(original).hexdigest()
            assert saved['retry_at']>local.time.time()
            # Simulate process loss: only the on-disk checkpoint survives.
            local.JOBS.clear();saved['retry_at']=0
            (archive.parent/'job-state.json').write_text(json.dumps(saved))
            assert local.recover_retained({})
            for _ in range(100):
                current=local.JOBS.get(archive.parent.name,{})
                if current.get('workers')==0 and current.get('status') in ('Prepared','Recovering'):break
                threading.Event().wait(.01)
            else:pytest.fail('Recovered worker did not settle')
        assert local.JOBS[archive.parent.name]['status']=='Prepared'
        assert received==[original]*6
        failure.assert_not_called();native.assert_not_called()
    finally:server.shutdown();server.server_close()


def pending(row,archive):
    row.update(status='Recovering',upload_recovery_pending=True,
        upload_archive_job=archive.parent.name,upload_archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest())
    local.journal(row)


@pytest.mark.parametrize('damage',['missing','changed','source','path'])
def test_recovery_never_regenerates_missing_changed_or_wrong_package(retained,monkeypatch,damage):
    row,archive=retained;pending(row,archive)
    saved=json.loads((archive.parent/'job-state.json').read_text())
    if damage=='missing':archive.unlink()
    if damage=='changed':archive.write_bytes(b'changed')
    if damage=='source':row['context']={**row['context'],'source':{'revision':'changed'}}
    if damage=='path':saved['upload_archive_job']='..'
    monkeypatch.setattr(local,'context',lambda g:row['context'])
    with patch.object(local,'inspect') as native,patch.object(local,'package_finished') as prepare,patch.object(local.threading,'Thread') as thread:
        with pytest.raises(ValueError):
            local.start({},resume_folder=archive.parent,upload_recovery=saved)
    native.assert_not_called();prepare.assert_not_called();thread.assert_not_called()


def test_completed_receipt_prevents_upload_replay_after_restart(retained,monkeypatch):
    row,archive=retained;pending(row,archive)
    result=dict(completed=dict(source=row['context']['source'],preparation_hash='c'*64,status='Cloud Ready'))
    monkeypatch.setattr(local,'host_request',lambda *a,**kw:result)
    with patch.object(local,'start') as start,patch('requests.Session.send') as body:
        assert local.recover_retained({})
    start.assert_not_called();body.assert_not_called()
    saved=json.loads((archive.parent/'job-state.json').read_text())
    assert saved['status']=='Prepared' and not saved['upload_recovery_pending']


def test_legacy_busy_checkpoint_migrates_to_upload_recovery(retained,monkeypatch):
    row,archive=retained
    row.update(status='Blocked',checkpoint_pending=True,
               error='Prepared package retained; Another preparation is being verified. Retry shortly. HTTP 409')
    local.journal(row)
    (archive.parent/'package-identity.json').write_text(json.dumps({'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}))
    monkeypatch.setattr(local,'host_request',lambda *a,**kw:{'grant':{}})
    with patch.object(local,'start') as start,patch.object(local,'report_failure') as failure:
        assert local.recover_retained({})
    assert start.call_args.kwargs['upload_recovery']['upload_recovery_pending']
    assert not start.call_args.kwargs['upload_recovery']['checkpoint_pending']
    failure.assert_not_called()


@pytest.mark.parametrize('code',[403,409])
def test_lost_ownership_never_resumes_upload(retained,monkeypatch,code):
    row,archive=retained;pending(row,archive)
    response=requests.Response();response.status_code=code
    monkeypatch.setattr(local,'host_request',Mock(side_effect=requests.HTTPError(response=response)))
    with patch.object(local,'start') as start:
        assert local.recover_retained({}) is False
    start.assert_not_called()
    saved=json.loads((archive.parent/'job-state.json').read_text())
    assert saved['status']=='Blocked' and not saved['upload_recovery_pending'] and archive.exists()


def test_deferred_upload_keeps_real_host_heartbeat(retained,monkeypatch):
    row,archive=retained;pending(row,archive)
    row['retry_at']=local.time.time()+30;local.journal(row)
    local.HOST_FILE.write_bytes(json.dumps(dict(base_url=next(iter(local.transfer.ALLOWED_ORIGINS)),token='synthetic')).encode())
    import device_trust
    monkeypatch.setattr(device_trust,'protect',lambda value,**kw:value)
    calls=[]
    def request(config,path,body):calls.append((path,body));return {}
    monkeypatch.setattr(local,'host_request',request)
    monkeypatch.setattr(local.HOST_WAKE,'wait',lambda delay:local.HOST_STOP.set())
    with patch.object(local,'start') as start:local.host_loop()
    assert calls==[('/api/auto-editions/onboarding/heartbeat',{})]
    start.assert_not_called()


def test_fresh_upload_retry_is_not_hidden_by_history_rotation(retained,monkeypatch):
    row,archive=retained;pending(row,archive)
    import os
    state=archive.parent/'job-state.json';os.utime(state,(1000,1000))
    for n in range(50):
        folder=local.HOST_FILE.parent/str(n);folder.mkdir()
        old=folder/'job-state.json';old.write_text(json.dumps(dict(context=row['context'],status='Prepared')))
        os.utime(old,(n+1,n+1))
    monkeypatch.setattr(local,'RECOVERY_CURSOR',25)
    calls=[]
    def remote(config,path,body):calls.append((path,body));return {'grant':{}}
    monkeypatch.setattr(local,'host_request',remote)
    with patch.object(local,'start') as start:assert local.recover_retained({})
    start.assert_called_once()
    assert calls[-1]==('/api/auto-editions/onboarding/heartbeat',
        dict(product_gid=row['context']['product_gid'],lease_token=row['context']['lease_token'],stage='Recovering'))
