"""Reproduce ready metadata with missing print bytes; entirely synthetic I/O."""
from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace
import pytest
import requests
from PIL import Image
import prodigi_print_transport as transport
import prodigi_browser as browser
import prodigi_submission as submission
import prodigi_status_sync as sync
from prodigi_client import ReadUnavailable
from test_prodigi_submission import ready
from test_prodigi_browser import render_url
from test_auto_editions_jobs import database
from test_prodigi_preparation import store,offline

SOURCE='https://live-services.pwinty.com/image-library/transform/synthetic/image?access_token=synthetic&preview=false'


def png():
    data=BytesIO();Image.new('RGB',(150,100),'gold').save(data,format='PNG');return data.getvalue()


class Response:
    def __init__(self,data=b'',status=200,**headers):
        self.status_code=status;self.data=data
        self.headers={'Content-Type':'image/png','Content-Length':str(len(data)),**headers}
        self.closed=False
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    def close(self):self.closed=True
    def iter_content(self,_):yield self.data


def fake(monkeypatch,response):
    calls=[]
    def get(url,**kw):
        calls.append((url,kw));return response
    monkeypatch.setattr(requests,'get',get)
    return calls


def test_ready_owned_transform_with_http204_is_not_verified(monkeypatch):
    row=dict(id='synthetic',assetId='asset',url=SOURCE,status='ready')
    provider=SimpleNamespace(asset_transformations=lambda _:[row])
    response=Response(status=204);calls=fake(monkeypatch,response)
    with pytest.raises(ReadUnavailable,match='not download-ready'):
        browser.verified_print_transform(provider,'asset',SOURCE)
    assert len(calls)==1 and response.closed


def test_download_requires_real_complete_pixels_and_expected_geometry(monkeypatch):
    response=Response(png());calls=fake(monkeypatch,response)
    proof=transport.download(SOURCE,dimensions=[150,100])
    assert proof['dimensions']==[150,100] and proof['bytes']==len(png()) and response.closed
    assert calls[0][1]['allow_redirects'] is False
    assert set(calls[0][1]['headers'])=={'Cache-Control','Pragma'}
    with pytest.raises(ValueError,match='dimensions'):
        transport.download(SOURCE,dimensions=[100,150])


@pytest.mark.parametrize('response',[
    Response(status=204),Response(status=400),Response(status=429),Response(status=500),
    Response(b'<html>error</html>',**{'Content-Type':'text/html'}),Response(),
    Response(b'not a real PNG'),Response(png(),**{'Content-Length':'100000'}),
])
def test_unavailable_empty_html_corrupt_and_truncated_images_cannot_pass(monkeypatch,response):
    fake(monkeypatch,response)
    with pytest.raises(ReadUnavailable):transport.download(SOURCE)
    assert response.closed


@pytest.mark.parametrize('url',[
    SOURCE.replace('https:','http:'),SOURCE.replace('live-services.pwinty.com','unapproved.invalid'),
    SOURCE.replace('https://','https://user:password@'),SOURCE+'#fragment',
])
def test_unknown_locations_are_rejected_before_network(monkeypatch,url):
    monkeypatch.setattr(requests,'get',lambda *a,**k:pytest.fail('No unapproved network'))
    with pytest.raises(ValueError):transport.download(url)


def test_actual_saved_render_is_rechecked_before_submission(monkeypatch):
    value,snap,provider,auth=ready();value['browser']['api_artwork']=True
    provider.data['items'][0]['assets'][0]['url']=render_url()
    value['url_hash']=__import__('prodigi_preparation').digest(render_url())
    import prodigi_dashboard_qa as qa
    pinned=qa.pinned_order(provider.data);pinned['shippingMethod']=provider.data.get('shippingMethod')
    value['dashboard_qa']['validated_order_hash']=__import__('prodigi_preparation').digest(pinned)
    calls=fake(monkeypatch,Response(status=400))
    with pytest.raises(ReadUnavailable):submission.checked(value,provider,lambda _:snap,auth)
    assert len(calls)==1 and calls[0][0]==render_url() and not provider.submits
    assert 'submission' not in value and 'production_transport' not in value


def test_production_failure_remains_visible_after_certificate_completion():
    value,snap,provider,auth=ready()
    value.update(status='Complete',certificate_url='https://fixture/certificate.pdf',submission={'confirmed':True,'finalised':True})
    provider.data['status']='on_hold';provider.data['items'][0]['assets'][0]['status']='FailedToDownload'
    before=deepcopy(value)
    sync.refresh(value,provider.data,lambda _:None)
    assert value['status']=='Needs review' and value['supplier_sync']['artwork_issue']['active']
    assert value['certificate_url']==before['certificate_url'] and value['submission']['confirmed']
    assert value['snapshot']==before['snapshot'] and not provider.submits


@pytest.mark.parametrize('change',['missing_item','missing_status','pending'])
def test_missing_match_and_incomplete_metadata_never_reopen_complete_order(change):
    value,snap,provider,auth=ready();value.update(status='Complete',submission={'confirmed':True})
    provider.data['status']='shipped'
    if change=='missing_item':provider.data['items'][0]['id']='different'
    if change=='missing_status':provider.data['items'][0]['assets'][0].pop('status',None)
    if change=='pending':provider.data['items'][0]['assets'][0]['status']='NotYetDownloaded'
    sync.refresh(value,provider.data,lambda _:None)
    assert value['status']=='Complete' and not value['supplier_sync'].get('artwork_issue') and not provider.submits


def test_cleared_supplier_flag_requires_new_download_before_resolving(monkeypatch):
    value,snap,provider,auth=ready()
    value.update(status='Needs review',submission={'confirmed':True},supplier_sync={
        'artwork_issue':dict(active=True,previous_status='Complete')})
    provider.data['status']='in_production';seen=[]
    def check(*args):seen.append(True)
    monkeypatch.setattr(transport,'verify_item',check)
    sync.refresh(value,provider.data,lambda _:None)
    assert seen==[True] and value['status']=='Complete' and not value['supplier_sync']['artwork_issue']['active']
    assert not provider.submits


def test_readiness_read_does_not_change_the_candidate_used_by_the_submission_fence(monkeypatch):
    value,snap,provider,auth=ready();before=deepcopy(value)
    item=provider.data['items'][0]
    item['assets'][0]['url']='https://fixture.blob.core.windows.net/art/original.jpg'
    monkeypatch.setattr(browser,'verify_file',lambda url,output:True)
    proof=transport.verify_item(value,snap,item)
    assert proof['source_sha256']==snap['output']['sha256'] and value==before


def test_pending_pixels_retry_read_only_then_submit_once_when_ready(store,monkeypatch):
    import json
    import prodigi_preparation as prep
    value,snap,provider,auth=ready();value['browser']['api_artwork']=True
    monkeypatch.setattr(prep,'Client',lambda:provider)
    monkeypatch.setattr(prep,'resolve',lambda _:snap)
    reads=[]
    def check(*args):
        reads.append(True)
        if len(reads)==1:raise ReadUnavailable('Production pixels pending')
        return {'policy':transport.POLICY}
    monkeypatch.setattr(transport,'verify_item',check)
    with store() as conn,conn.cursor() as q:
        prep.save(q,value)
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(submission.SETTING,json.dumps(auth)))
    submission.tick()
    pending=prep.read(1)
    assert pending['status']=='Awaiting production image' and 'submission' not in pending and not provider.submits
    submission.tick();assert len(reads)==1
    with store() as conn,conn.cursor() as q:
        q.execute("UPDATE app_settings SET value=jsonb_set(value,'{submit_check_after}','\"2020-01-01T00:00:00Z\"'::jsonb) WHERE key='prodigi_prepare:1'")
    submission.tick()
    assert provider.submits==['99'] and prep.read(1)['submission']['confirmed']
    assert prep.read(1)['snapshot']==pending['snapshot'] and 'reset_generation' not in prep.read(1)


def test_old_status_readback_cannot_erase_a_new_support_recovery(store,monkeypatch):
    import prodigi_preparation as prep
    value,snap,provider,auth=ready()
    value.update(status='Complete',certificate_url='https://fixture/certificate.pdf',submission={
        'confirmed':True,'finalised':True,'lease_until':'2020-01-01T00:00:00Z'})
    provider.data['status']='shipped'
    with store() as conn,conn.cursor() as q:prep.save(q,value)
    def order(_):
        current=prep.read(1)
        current.update(status='Needs review',message='Verified replacement sent to support',
                       supplier_artwork_recovery={'state':'awaiting_support_confirmation'})
        with store() as conn,conn.cursor() as q:prep.save(q,current)
        return deepcopy(provider.data)
    provider.order=order
    monkeypatch.setattr(prep,'Client',lambda:provider)
    monkeypatch.setattr(submission,'kick',lambda:None)
    monkeypatch.setattr(sync,'reconcile_external',lambda:None)
    sync.tick()
    saved=prep.read(1)
    assert saved['status']=='Needs review' and saved['message']=='Verified replacement sent to support'
    assert saved['submission']['confirmed'] and saved['supplier_artwork_recovery']['state']=='awaiting_support_confirmation'


def test_late_certificate_worker_cannot_clear_a_new_artwork_incident(store):
    import prodigi_preparation as prep
    value,snap,provider,auth=ready()
    value.update(status='Complete',certificate_url='https://fixture/certificate.pdf',submission={
        'confirmed':True,'finalised':True,'intent_at':'2026-01-01T00:00:00Z','actor':'synthetic','claim_id':'synthetic'})
    with store() as conn,conn.cursor() as q:prep.save(q,value)
    old=deepcopy(value);current=deepcopy(value)
    current.update(status='Needs review',supplier_artwork_recovery={'state':'awaiting_support_confirmation'})
    with store() as conn,conn.cursor() as q:prep.save(q,current)
    assert submission._save(old) is False
    assert prep.read(1)['status']=='Needs review' and prep.read(1)['supplier_artwork_recovery']==current['supplier_artwork_recovery']


def test_processing_pixels_are_shown_as_waiting_without_a_restart_action():
    import orders_prodigi_grid as grid
    state=grid.action_state({'status':'Awaiting production image','message':'Checking the same saved original'})
    assert state['label']=='Waiting for production image' and state['tone']=='pending' and state['action']==''


def pending_draft():
    import hashlib
    import prodigi_preparation as prep
    import prodigi_dashboard_qa as qa
    value,snap,provider,auth=ready()
    item=provider.data['items'][0]
    url='https://live-services.pwinty.com/image-library/synthetic/original'
    item.update(sizing='fitPrintArea',assets=[dict(url=url,printArea='default',status='NotYetDownloaded')])
    sha=hashlib.sha256(b'x'*100).hexdigest()
    snap['output']['sha256']=sha
    value.update(snapshot=snap,fingerprint=prep.digest(snap),url_hash=prep.digest(url),
        api_artwork=dict(phase='verified',source_sha256=sha,asset_id='original'))
    value['browser'].update(api_artwork=True,supplier_original_bytes_verified=True,
                            original_asset_id='original',original_sha256=sha)
    pinned=qa.pinned_order(provider.data);pinned['shippingMethod']=provider.data.get('shippingMethod')
    value['dashboard_qa'].update(before=deepcopy(provider.data),validated_order_hash=prep.digest(pinned))
    return value,snap,provider,auth


@pytest.mark.parametrize('change',['valid','different','empty','missing','regression','changed_url','fallback','hold','inprogress','api_id'])
def test_single_api_draft_requires_immediate_byte_proof_and_unchanged_final_get(monkeypatch,change):
    value,snap,provider,auth=pending_draft()
    asset=provider.data['items'][0]['assets'][0]
    response=Response(b'y'*100 if change=='different' else b'x'*100,
                      status={'empty':204,'missing':404}.get(change,200))
    calls=fake(monkeypatch,response)
    if change=='regression':value['dashboard_qa']['before']['items'][0]['assets'][0]['status']='Complete'
    if change=='fallback':value['api_artwork']['browser_fallback']={'policy':'other'}
    if change=='hold':provider.data['status']='on_hold'
    if change=='inprogress':asset['status']='InProgress'
    if change=='api_id':value['api_artwork']['asset_id']='other'
    if change=='changed_url':
        read=provider.order
        def changed(key):
            result=deepcopy(read(key))
            asset['url']+='-other'
            return result
        provider.order=changed
    value['submission']={'intent_at':auth['changed_at']}
    submission.run(value,provider,lambda _:snap,lambda _:None,may_post=True,authorisation=auth)
    assert provider.submits==(['99'] if change=='valid' else [])
    assert not value['submission'].get('confirmed')  # post-submit pending is never accepted
    if change=='valid':
        assert len(calls)==1
        asset['status']='Complete'
        submission.run(value,provider,lambda _:snap,lambda _:None)
        assert value['submission']['confirmed'] and provider.submits==['99']


def test_pending_api_original_freshly_hashed_before_reservation_and_again_before_post(store,monkeypatch):
    import json
    import prodigi_preparation as prep
    value,snap,provider,auth=pending_draft()
    monkeypatch.setattr(prep,'Client',lambda:provider)
    monkeypatch.setattr(prep,'resolve',lambda _:snap)
    calls=fake(monkeypatch,Response(b'x'*100))
    with store() as conn,conn.cursor() as q:
        prep.save(q,value)
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(submission.SETTING,json.dumps(auth)))
    submission.tick()
    assert len(calls)==2 and provider.submits==['99']
    saved=prep.read(1)
    assert saved['submission']['attempted_at'] and not saved['submission'].get('confirmed')
    assert saved['status']=='Submitted' and saved['submission']['download_pending']
    submission.tick()
    assert provider.submits==['99']


@pytest.mark.parametrize('change',['pending','no_attempt','issue','different','missing','failed','production'])
def test_posted_draft_tracks_supplier_hold_without_confirming_pending_download(change):
    value,snap,provider,auth=pending_draft()
    value.update(status='Submission uncertain',submission=dict(attempted_at=auth['changed_at']))
    provider.data['status']='on_hold'
    asset=provider.data['items'][0]['assets'][0]
    if change=='no_attempt':value['submission'].pop('attempted_at')
    if change=='issue':provider.data['issues']=[{'code':'failure'}]
    if change=='different':asset['url']+='-other'
    if change=='missing':provider.data['items'][0]['assets']=[]
    if change=='failed':asset['status']='FailedToDownload'
    if change=='production':provider.data['status']='in_production'
    submission.run(value,provider,lambda _:snap,lambda _:None,certificate=None)
    assert not value['submission'].get('confirmed') and not value.get('certificate_url')
    assert not provider.submits
    if change=='production':
        assert value['status']=='Submitted' and value['submission']['download_pending']
        return
    if change!='pending':
        assert value['status']=='Submission uncertain'
        return
    assert value['status']=='Submitted' and value['submission']['download_pending']
    provider.data['status']='in_production'
    asset['status']='Complete'
    sync.refresh(value,provider.data,lambda _:None)
    assert value['status']=='Certificate pending' and value['submission']['finalised']
    assert 'download_pending' not in value['submission'] and not provider.submits
