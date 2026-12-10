"""Reproduce temporary-upload loss without provider writes or live I/O."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from urllib.parse import urlencode
import pytest
import requests

import prodigi_browser as browser
import prodigi_preparation as prep
import prodigi_retained_original as retained
from test_prodigi_browser import handoff, offline, render_url
from test_prodigi_upload_recovery import waiting, write, KEY
from test_prodigi_preparation import store, snapshot, value, order
from test_auto_editions_jobs import database
from test_prodigi_reset import draft

ASSET = '12345678-1234-4234-8234-123456789abc'
SOURCE = 'https://live-services.pwinty.com/image-library/transform/6b1a1ad3f1a475f5e9fbe0b1/image?access_token=synthetic&preview=false'
SAS = dict(st='2026-12-10T03:00:00Z', se='2027-01-09T03:00:00Z', sp='r', sv='2026-02-06',
           sr='b', sig='A' * 43 + '=', versionId='2026-12-10T03:00:00.1234567Z')
UNSIGNED_TRANSFORM = 'https://' + retained.TEMPORARY_HOST + '/temporary/' + ASSET + '.png'
TRANSFORM = UNSIGNED_TRANSFORM + '?' + urlencode(SAS)
ORIGINAL = 'https://' + retained.TEMPORARY_HOST + '/temporary/' + ASSET + '.jpg'


@pytest.mark.parametrize('query', [None, SAS, {k:v for k,v in SAS.items() if k!='versionId'}])
def test_supplier_temporary_blob_accepts_only_its_exact_unsigned_or_signed_read_url(query):
    url=UNSIGNED_TRANSFORM + ('?' + urlencode(query) if query else '')
    assert retained._temporary_blob(url, 'png') == url


@pytest.mark.parametrize('defect', ['write', 'container', 'missing_signature', 'bad_signature', 'duplicate',
    'unknown', 'blank', 'bad_version', 'impossible_date', 'reversed', 'redirect', 'fragment', 'host', 'path'])
def test_temporary_blob_rejects_changed_storage_or_non_read_sas(defect):
    query=dict(SAS); url=UNSIGNED_TRANSFORM
    if defect=='write': query['sp']='rw'
    if defect=='container': query['sr']='c'
    if defect=='missing_signature': query.pop('sig')
    if defect=='bad_signature': query['sig']='synthetic-invalid'
    if defect=='unknown': query['extra']='1'
    if defect=='blank': query['st']=''
    if defect=='bad_version': query['versionId']='not-a-version'
    if defect=='impossible_date': query['st']='2026-02-30T03:00:00Z'
    if defect=='reversed': query['se']=query['st']
    if defect=='redirect': query['redirect']='https://attacker.invalid/'
    if defect=='host': url=url.replace(retained.TEMPORARY_HOST,'attacker.invalid')
    if defect=='path': url=url.replace('/temporary/','/another-container/')
    url+='?'+urlencode(query)
    if defect=='duplicate': url+='&sp=r'
    if defect=='fragment': url+='#other'
    with pytest.raises(ValueError): retained._temporary_blob(url, 'png')


def asset(snap, filename='pinned.jpg'):
    return dict(id=ASSET, name=filename.removesuffix('.jpg'), sizeBytes=snap['output']['bytes'],
                mimeType='image/jpeg', dimensions=dict(zip(('widthPx', 'heightPx'), snap['dimensions'])),
                url='https://live-services.pwinty.com/synthetic-original')


@pytest.mark.parametrize('defect', [None, 'id', 'name', 'bytes', 'dimensions', 'mime', 'checksum', 'missing'])
def test_before_save_requires_exact_retained_identity_metadata_and_bytes(monkeypatch, defect):
    snap = snapshot(); row = asset(snap)
    if defect == 'id': row['id'] = 'another'
    if defect == 'name': row['name'] = 'different-edition'
    if defect == 'bytes': row['sizeBytes'] += 1
    if defect == 'dimensions': row['dimensions']['heightPx'] += 1
    if defect == 'mime': row['mimeType'] = 'image/png'
    reads = []
    monkeypatch.setattr(browser, 'verify_file', lambda url, output: reads.append(url) or defect not in ('checksum', 'missing'))
    provider = SimpleNamespace(asset=lambda aid: deepcopy(row), assets=lambda: pytest.fail('Do not scan the account library'))
    if defect is None:
        assert retained.verify(provider, ASSET, 'pinned.jpg', snap) == ASSET
        assert reads == [row['url']]
    else:
        with pytest.raises(ValueError): retained.verify(provider, ASSET, 'pinned.jpg', snap)
        if defect not in ('checksum', 'missing'): assert not reads


@pytest.mark.parametrize('hint',[None,ASSET])
@pytest.mark.parametrize('verified',[True,False])
def test_observed_asset_get_omits_size_but_still_requires_complete_original_bytes(monkeypatch,hint,verified):
    snap=snapshot();listed=asset(snap);detail=deepcopy(listed);detail.pop('sizeBytes')
    reads=[]
    provider=SimpleNamespace(assets=lambda:[listed],asset=lambda _:detail)
    monkeypatch.setattr(browser,'verify_file',lambda url,output:reads.append((url,output)) or verified)
    if verified:assert retained.verify(provider,hint,'pinned.jpg',snap)==ASSET
    else:
        with pytest.raises(ValueError):retained.verify(provider,hint,'pinned.jpg',snap)
    assert reads==[(detail['url'],snap['output'])]


@pytest.mark.parametrize('available',[True,False])
def test_saved_retained_original_reconciles_actual_get_schema_without_another_save(waiting,monkeypatch,available):
    db,provider,plan,_=waiting
    saved=prep.read(1);saved['status']='Browser uploading';saved['browser']['retained_original_required']=True;write(db,saved)
    detail=asset(saved['snapshot'],plan['filename']);detail.pop('sizeBytes')
    provider.asset=lambda _:deepcopy(detail)
    provider.assets=lambda:pytest.fail('A retained identity must not scan the account library')
    monkeypatch.setattr(browser,'verify_file',lambda *_:True)
    assert browser.permit(KEY,plan['token'],plan['sha256'],asset_id=ASSET)=={'permitted':True}
    provider.artwork('99','88',render_url(),'a'*32)
    monkeypatch.setattr(browser,'verify_file',lambda *_:available)
    browser.finish(KEY,plan['token'],'save')
    receipt=prep.read(1)['browser']
    assert bool(receipt.get('verified')) is available
    if available:
        assert receipt['original_asset_id']==ASSET and receipt['original_sha256']==plan['sha256']
        browser.finish(KEY,plan['token'])
    else:assert prep.read(1)['status']=='Needs review'
    assert len(provider.writes)==1


@pytest.mark.parametrize('stop_message',[
    'Supplier original-file metadata differs from the archived JPG.',
    'Changed sibling artwork has not passed its own Save verification.',
    'Changed sibling product has not passed its own selection verification.'])
def test_legacy_metadata_stop_recovers_read_only_without_repeating_save(waiting,monkeypatch,stop_message):
    db,provider,plan,_=waiting
    saved=prep.read(1);saved['status']='Browser uploading';saved['browser']['retained_original_required']=True;write(db,saved)
    saved['browser'].pop('client_error',None);write(db,saved)
    detail=asset(saved['snapshot'],plan['filename']);detail.pop('sizeBytes')
    provider.asset=lambda _:deepcopy(detail)
    provider.assets=lambda:pytest.fail('Pinned recovery must not scan the account library')
    assert browser.permit(KEY,plan['token'],plan['sha256'],asset_id=ASSET)=={'permitted':True}
    provider.artwork('99','88',render_url(),'a'*32)
    original=browser.verify_original
    def legacy(*args,**kwargs):
        raise ValueError(stop_message)
    monkeypatch.setattr(browser,'verify_original',legacy)
    assert browser.finish(KEY,plan['token'],'save')['status']=='Needs review'
    assert prep.read(1)['browser']['started'] is True
    monkeypatch.setattr(browser,'verify_original',original)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    receipt=prep.read(1)['browser']
    assert receipt['verified'] and receipt['original_sha256']==plan['sha256']
    assert receipt['original_asset_id']==ASSET and len(provider.writes)==1
    with pytest.raises(ValueError,match='already'):browser.permit(KEY,plan['token'],plan['sha256'],asset_id=ASSET)


@pytest.mark.parametrize('defect',[None,'asset','retention','source','companion','retained_sha','checksum','failure_type','client_error'])
def test_legacy_metadata_recovery_requires_pinned_retained_checksum_proof(defect):
    sha='a'*64
    value=dict(status='Needs review',snapshot=dict(output=dict(sha256=sha)),
        browser=dict(started=True,last_stage='save',retained_original_required=True,retained_asset_id=ASSET,
            retained_original_sha256=sha,companion_sha256=sha),
        last_failure=dict(stage='artwork.save',error_type='ValueError',
            message='Supplier original-file metadata differs from the archived JPG. Browser stage: save.'))
    receipt=value['browser']
    if defect=='asset':receipt['retained_asset_id']='temporary-transform-id'
    if defect=='retention':receipt['retained_original_required']=False
    if defect=='source':value['snapshot']['output']['sha256']='b'*64
    if defect=='companion':receipt['companion_sha256']='b'*64
    if defect=='retained_sha':receipt['retained_original_sha256']='b'*64
    if defect=='checksum':value['last_failure']['message']='Supplier artwork does not match the exact archived numbered JPG. Browser stage: save.'
    if defect=='failure_type':value['last_failure']['error_type']='OtherError'
    if defect=='client_error':receipt['client_error']='The Save control failed.'
    assert browser.saved_readback_candidate(value) is (defect is None)


def test_retained_original_is_rechecked_after_long_byte_verification(waiting, monkeypatch):
    db, provider, plan, _ = waiting
    saved = prep.read(1); saved.update(status='Browser uploading')
    saved['browser']['retained_original_required'] = True; write(db, saved)
    provider.asset = lambda _: asset(saved['snapshot'], plan['filename'])
    def changed(*_):
        provider.data['recipient'] = {'name': 'Different synthetic recipient'}
        return True
    monkeypatch.setattr(browser, 'verify_file', changed)
    with pytest.raises(ValueError, match='changed while verifying'):
        browser.permit(KEY, plan['token'], plan['sha256'], asset_id=ASSET)
    assert prep.read(1)['browser']['started'] is False and not provider.writes


def test_retention_failure_never_consumes_save_and_success_pins_asset(waiting, monkeypatch):
    db, provider, plan, _ = waiting
    saved = prep.read(1); saved.update(status='Browser uploading')
    saved['browser']['retained_original_required'] = True; write(db, saved)
    with pytest.raises(ValueError, match='not retained'):
        browser.permit(KEY, plan['token'], plan['sha256'])
    assert prep.read(1)['browser']['started'] is False
    provider.asset = lambda _: asset(saved['snapshot'], plan['filename'])
    monkeypatch.setattr(browser, 'verify_file', lambda *_: True)
    assert browser.permit(KEY, plan['token'], plan['sha256'], asset_id=ASSET) == {'permitted': True}
    receipt = prep.read(1)['browser']
    assert receipt['retained_asset_id'] == ASSET and receipt['retained_original_sha256'] == plan['sha256']
    with pytest.raises(ValueError, match='already'):
        browser.permit(KEY, plan['token'], plan['sha256'], asset_id=ASSET)
    assert not provider.writes


@pytest.mark.parametrize('defect', [None, 'missing', 'duplicate', 'temporary_id', 'changed_detail', 'checksum'])
def test_automatic_attachment_resolves_one_fresh_original_before_save(monkeypatch, defect):
    snap=snapshot();row=asset(snap);reads=[]
    listed=deepcopy(row)
    if defect=='temporary_id': listed['id']='6b1a1ad3f1a475f5e9fbe0b1'
    rows=[] if defect=='missing' else [listed,deepcopy(listed)] if defect=='duplicate' else [listed]
    if defect=='changed_detail': row['sizeBytes']+=1
    monkeypatch.setattr(browser,'verify_file',lambda url,output: reads.append(url) or defect!='checksum')
    provider=SimpleNamespace(assets=lambda:rows,asset=lambda aid:deepcopy(row))
    if defect is None:
        assert retained.verify(provider,None,'pinned.jpg',snap)==ASSET
        assert reads==[row['url']]
    else:
        with pytest.raises(ValueError):retained.verify(provider,None,'pinned.jpg',snap)
        if defect!='checksum':assert not reads


def test_automatic_attachment_still_uses_single_use_permit_and_pins_original(waiting,monkeypatch):
    db,provider,plan,_=waiting
    saved=prep.read(1);saved['status']='Browser uploading';saved['browser']['retained_original_required']=True;write(db,saved)
    original=asset(saved['snapshot'],plan['filename'])
    provider.assets=lambda:[deepcopy(original)]
    provider.asset=lambda aid:deepcopy(original)
    monkeypatch.setattr(browser,'verify_file',lambda *_:True)
    assert browser.permit(KEY,plan['token'],plan['sha256'])=={'permitted':True}
    receipt=prep.read(1)['browser']
    assert receipt['retained_asset_id']==ASSET and receipt['retained_original_sha256']==plan['sha256']
    with pytest.raises(ValueError,match='already'):browser.permit(KEY,plan['token'],plan['sha256'])
    assert not provider.writes


def test_independent_supplier_status_progress_does_not_invalidate_retained_bytes(waiting, monkeypatch):
    db, provider, plan, _ = waiting
    saved=prep.read(1); saved.update(status='Browser uploading')
    saved['browser']['retained_original_required']=True; write(db,saved)
    provider.asset=lambda _:asset(saved['snapshot'],plan['filename'])
    def progress(*_):
        provider.data['items'][0]['status']='checking'
        provider.data['items'][0]['productionTime']={'state':'not_started'}
        return True
    monkeypatch.setattr(browser,'verify_file',progress)
    assert browser.permit(KEY,plan['token'],plan['sha256'],asset_id=ASSET)=={'permitted':True}
    assert prep.read(1)['browser']['retained_asset_id']==ASSET and not provider.writes


def test_capable_handoff_requires_retention_and_keeps_same_allocated_artwork(waiting):
    db, provider, previous, _ = waiting
    saved = prep.read(1); saved.pop('browser'); saved.update(status=browser.WAITING); write(db, saved)
    plan = browser.claim(exact_item_supported=True, retained_upload_supported=True)
    assert plan['retain_original'] is True
    assert prep.read(1)['browser']['retained_original_required'] is True
    assert plan['sha256'] == previous['sha256'] and not provider.writes


def test_only_advertised_retention_capability_is_forwarded_to_the_guarded_claim(monkeypatch):
    import asyncio
    import prodigi_preparation_api as api
    calls=[]
    monkeypatch.setattr(browser,'claim',lambda **kw:calls.append(kw) or {'key':'fixture'})
    request=SimpleNamespace(headers={'x-sports-cave-orders-browser':'1','x-sports-cave-orders-retained-original':'1'})
    assert asyncio.run(api.ready_handoff(request,False))=={'key':'fixture'}
    assert calls==[dict(exact_item_supported=False,reset_supported=False,retained_upload_supported=True)]


def test_saved_original_readback_uses_the_pinned_asset_without_account_scan(monkeypatch):
    snap = snapshot(); row = asset(snap)
    provider = SimpleNamespace(asset=lambda _: deepcopy(row), assets=lambda: pytest.fail('Unneeded library scan'))
    monkeypatch.setattr(browser, 'verify_file', lambda *_: True)
    assert browser.verify_original(provider, row['url'], 'pinned.jpg', snap['output'], snap['dimensions'], asset_id=ASSET) == (ASSET, True)


@pytest.mark.parametrize('kind', ['artwork', 'product', 'document', 'merge'])
def test_retained_asset_hint_can_only_reach_the_artwork_save_permit(monkeypatch, kind):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    import prodigi_preparation_api as api
    calls=[]
    monkeypatch.setattr(api,'desktop',lambda *a,**k:{'id':'owner'})
    monkeypatch.setattr(browser,'permit',lambda *args,**kwargs:calls.append((args,kwargs)) or {'permitted':True})
    client=TestClient(Starlette(routes=[Route('/browser/permit',api.browser_action,methods=['POST'])]))
    prefix={'artwork':'','product':'product:','document':'document:','merge':'merge:'}[kind]
    response=client.post('/browser/permit',headers={'Authorization':'Bearer '+'b'*43},
        json=dict(key=prefix+KEY,token='a'*43,sha256='f'*64,asset_id=ASSET))
    assert response.status_code==(200 if kind=='artwork' else 409)
    assert bool(calls)==(kind=='artwork')
    if calls: assert calls[0][1]=={'asset_id':ASSET}


class Response:
    def __init__(self, status, headers=None): self.status_code=status; self.headers=headers or {}
    def __enter__(self): return self
    def __exit__(self, *args): pass


def temporary_reads(monkeypatch, dimensions, defect=None):
    headers = {'x-ms-meta-is_truncated': 'false', 'x-ms-meta-pixel_width': str(dimensions[0]),
               'x-ms-meta-pixel_height': str(dimensions[1]), 'x-ms-meta-source_image_url': ORIGINAL}
    if defect == 'dimensions': headers['x-ms-meta-pixel_width'] = '1'
    if defect == 'truncated': headers['x-ms-meta-is_truncated'] = 'true'
    if defect == 'original_host': headers['x-ms-meta-source_image_url'] = ORIGINAL.replace(retained.TEMPORARY_HOST, 'attacker.invalid')
    calls=[]
    def get(url, **kwargs):
        calls.append(url); assert kwargs['allow_redirects'] is False and kwargs['stream']
        if url == SOURCE: return Response(302, {'Location': TRANSFORM if defect != 'transform_host' else 'https://attacker.invalid/asset'})
        if url == TRANSFORM: return Response(200, headers)
        assert url == ORIGINAL
        return Response(200 if defect == 'original_present' else 404)
    monkeypatch.setattr(requests, 'get', get)
    return calls


def expired():
    saved=value(); snap=saved['snapshot']; supplier=order()
    saved.update(status='Needs review', browser=dict(started=True,last_stage='readback',
        companion_sha256=snap['output']['sha256'],save_permitted_at=(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()))
    supplier['items'][0]['assets']=[dict(printArea='default',url=render_url(image=SOURCE))]
    return saved,snap,supplier,supplier['items'][0]


@pytest.mark.parametrize('defect', [None, 'dimensions', 'truncated', 'original_host', 'transform_host', 'original_present'])
def test_temporary_proof_requires_exact_supplier_storage_and_an_expired_original(monkeypatch, defect):
    saved,snap,supplier,item=expired(); calls=temporary_reads(monkeypatch,snap['dimensions'],defect)
    if defect in ('original_host', 'transform_host'):
        with pytest.raises(ValueError): retained.expired_temporary_upload(saved,snap,supplier,item)
        assert not any('attacker.invalid' in url for url in calls)
    else:
        result=retained.expired_temporary_upload(saved,snap,supplier,item)
        assert bool(result) == (defect is None)
        if result: assert result['assets_hash']==prep.digest(item['assets']) and result['original_unavailable']
    assert not saved['browser'].get('verified'), 'Expired metadata never verifies artwork'


@pytest.mark.parametrize('defect', ['recent', 'unstarted', 'verified', 'checksum', 'source', 'submission', 'hidden', 'preview'])
def test_expired_original_does_not_override_save_source_or_submission_fences(monkeypatch, defect):
    saved,snap,supplier,item=expired()
    if defect=='recent': saved['browser']['save_permitted_at']=prep.now()
    if defect=='unstarted': saved['browser']['started']=False
    if defect=='verified': saved['browser']['verified']=True
    if defect=='checksum': saved['browser']['companion_sha256']='f'*64
    if defect=='source': snap=deepcopy(snap); snap['number']+=1
    if defect=='submission': saved['submission']={'intent_at':prep.now()}
    if defect=='hidden': saved['hidden']=True
    if defect=='preview': item['assets'][0]['url']=render_url(image=SOURCE.replace('preview=false','preview=true'))
    monkeypatch.setattr(requests,'get',lambda *_a,**_k:pytest.fail('Reject ineligible replacement before supplier access'))
    assert retained.expired_temporary_upload(saved,snap,supplier,item) is None


@pytest.mark.parametrize('changed', [False, True])
def test_only_explicit_reset_can_replace_a_stable_saved_temporary_image(draft, monkeypatch, changed):
    import prodigi_reset as reset
    provider,snap=draft; saved=prep.read(1)
    saved['browser'].update(verified=False,last_stage='readback',companion_sha256=snap['output']['sha256'],
        save_permitted_at=(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat())
    provider.data['items'][0]['assets']=[dict(printArea='default',url=render_url(image=SOURCE))]
    with prep.connect() as c,c.cursor() as q: prep.save(q,saved)
    monkeypatch.setattr(browser,'recheck',lambda *_:None)
    temporary_reads(monkeypatch,snap['dimensions'])
    previous=retained.expired_temporary_upload
    def proof(*args):
        result=previous(*args)
        if changed: provider.data['shippingMethod']='Express'
        return result
    monkeypatch.setattr(retained,'expired_temporary_upload',proof)
    if changed:
        with pytest.raises(ValueError,match='changed before'): reset.reset_order({'id':'owner'},1)
        assert not prep.read(1).get('reset_generation')
    else:
        result=reset.reset_order({'id':'owner'},1)
        assert result['reset_authorisation']['replacement_basis']['original_unavailable']
        assert result['snapshot']==snap and result['order_id']==saved['order_id']
        with prep.connect() as c,c.cursor() as q:
            q.execute("SELECT value FROM app_settings WHERE key LIKE 'prodigi_reset_history:1:%%'")
            history=q.fetchall()
        assert len(history)==1 and not history[0]['value']['browser'].get('verified')
    assert not provider.writes
