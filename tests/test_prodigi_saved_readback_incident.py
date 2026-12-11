"""Synthetic reproduction of stranded HTTP/asset readback failures; no live I/O."""
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta
import pytest
import prodigi_browser as browser
import prodigi_preparation as prep
import prodigi_client as client
from test_prodigi_upload_recovery import waiting, write, KEY
from test_prodigi_browser import handoff, offline, render_url
from test_prodigi_preparation import store
from test_auto_editions_jobs import database
from test_prodigi_upload_siblings import sibling
from copy import deepcopy


def saved_with_selected_sibling(waiting,monkeypatch):
    """Own Save starts against a blank sibling; that sibling then progresses."""
    db,p,plan,_=waiting
    db,p,receipt,sources=sibling(waiting,monkeypatch,selected=True)
    progressed=deepcopy(p.data['items'][1])
    for field in ('unitPrice','lineTotal'):
        receipt['product_browser']['blank_item'][field]=deepcopy(progressed[field])
    write(db,receipt)
    p.data['items'][1]=deepcopy(receipt['product_browser']['blank_item'])
    value=prep.read(1);value.update(status='Browser uploading')
    value['browser']['before']=browser.business(p.data,'88')
    value['browser'].pop('client_error',None);write(db,value)
    browser.permit(KEY,plan['token'],plan['sha256'])
    p.artwork('99','88',render_url(),'a'*32)
    p.data['items'][1]=progressed
    monkeypatch.setattr(browser,'verify_original',lambda provider,url,name,*_:
        ('sibling-asset' if name=='sibling.jpg' else 'asset-id',True))
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    monkeypatch.setattr('prodigi_full_qa.enabled',lambda:False)
    return db,p,plan,receipt,sources


@pytest.mark.parametrize('stranded',[False,True])
def test_saved_readback_accepts_independently_selected_and_saved_sibling(waiting,monkeypatch,stranded):
    db,p,plan,_,_=saved_with_selected_sibling(waiting,monkeypatch)
    original=deepcopy(prep.read(1)['browser'])
    if stranded:
        value=prep.read(1);value.update(status='Needs review',last_failure=dict(
            stage='artwork.readback',error_type='ValueError',message='Supplier order changed or Save was not permitted. Review this exact draft. Browser stage: readback.'))
        value['browser'].update(last_stage='readback',readback_changed_fields=['items[1].sku'])
        write(db,value)
        assert browser.saved_readback_candidate(value)
        assert browser.recover_saved_uploads({'id':'owner'})==1
    else:
        assert browser.finish(KEY,plan['token'])['status']=='Needs QA'
    saved=prep.read(1);proof=saved['browser']
    assert proof['verified'] and proof['verified_selected_sibling_items']==['89']
    assert proof['verified_sibling_items']==['89']
    assert proof['before']==original['before'] and proof['token_hash']==original['token_hash']
    assert proof['save_permitted_at']==original['save_permitted_at'] and len(p.writes)==1
    with pytest.raises(ValueError):browser.permit(KEY,plan['token'],plan['sha256'])


@pytest.mark.parametrize('change',[
    'selection_unverified','selection_unstarted','wrong_sku','blank_source_changed',
    'artwork_unverified','artwork_asset','sibling_source','source','address','quantity','shipping','currency',
])
def test_saved_sibling_product_reconciliation_preserves_every_fence(waiting,monkeypatch,change):
    db,p,plan,receipt,sources=saved_with_selected_sibling(waiting,monkeypatch)
    if change=='selection_unverified':receipt['product_browser']['verified']=False
    if change=='selection_unstarted':receipt['product_browser']['started']=False
    if change=='wrong_sku':receipt['product_browser']['sku']='wrong'
    if change=='blank_source_changed':receipt['product_browser']['blank_item']['quantity']=2
    if change=='artwork_unverified':receipt['browser']['verified']=False
    if change=='artwork_asset':receipt['browser']['original_asset_id']='wrong'
    if change=='sibling_source':sources[2]['output']['sha256']='c'*64
    if change=='source':sources[1]['output']['sha256']='d'*64
    if change=='address':p.data['recipient']={'name':'Changed synthetic recipient'}
    if change=='quantity':p.data['items'][1]['quantity']=2
    if change=='shipping':p.data['shippingMethod']='Express'
    if change=='currency':p.data['items'][1]['unitPrice']['currency']='AUD'
    write(db,receipt)
    assert browser.finish(KEY,plan['token'])['status']=='Needs review'
    assert not prep.read(1)['browser'].get('verified') and len(p.writes)==1
    with pytest.raises(ValueError):browser.permit(KEY,plan['token'],plan['sha256'])


@pytest.mark.parametrize('failure',[
    {'stage':'artwork.save','error_type':'ReadUnavailable','message':'Prodigi returned HTTP 500; no replacement order was created. Browser stage: save.'},
    {'stage':'artwork.save','error_type':'ValueError','message':'The print image could not be bound to one original uploaded asset. Browser stage: save.'},
])
def test_saved_incident_is_reconciled_without_another_save(waiting,monkeypatch,failure):
    db,p,plan,_=waiting
    value=prep.read(1);value.update(status='Browser uploading');value['browser'].pop('client_error',None);write(db,value)
    browser.permit(KEY,plan['token'],plan['sha256'])
    p.artwork('99','88',render_url(),'a'*32)
    value=prep.read(1);value.update(status='Needs review',last_failure=failure)
    value['browser']['last_stage']='save';write(db,value)
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    monkeypatch.setattr('prodigi_full_qa.enabled',lambda:False)
    assert browser.saved_readback_candidate(value)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    saved=prep.read(1)
    assert saved['browser']['verified'] and saved['browser']['started']
    assert saved['browser']['token_hash']==value['browser']['token_hash']
    assert saved['browser']['save_permitted_at']==value['browser']['save_permitted_at']
    assert not saved.get('last_failure') and len(p.writes)==1
    with pytest.raises(ValueError):browser.permit(KEY,plan['token'],plan['sha256'])


def test_transient_readback_still_rejects_changed_customer_and_backs_off(waiting,monkeypatch):
    db,p,plan,_=waiting
    value=prep.read(1);value.update(status='Browser uploading');value['browser'].pop('client_error',None);write(db,value)
    browser.permit(KEY,plan['token'],plan['sha256'])
    value=prep.read(1);value.update(status='Needs review',last_failure=dict(stage='artwork.save',error_type='ReadUnavailable'))
    value['browser']['last_stage']='save';write(db,value)
    p.data['recipient']={'name':'Changed synthetic recipient'}
    assert browser.recover_saved_uploads({'id':'owner'})==0
    saved=prep.read(1)
    assert saved['status']=='Needs review' and not saved['browser'].get('verified')
    assert datetime.fromisoformat(saved['saved_readback_retry_at'])>datetime.now(timezone.utc)
    assert not browser.saved_readback_candidate(saved) and not p.writes


def test_assets_beyond_first_hundred_are_returned_once():
    calls=[]
    def request(method,url,**kwargs):
        calls.append((method,url))
        data=[{'id':str(n)} for n in range(1,101)] if 'offset=' not in url else [{'id':'later-original'}]
        return SimpleNamespace(status_code=200,json=lambda:{'data':data})
    result=client.Client('fixture',SimpleNamespace(request=request)).assets()
    assert result[-1]['id']=='later-original' and len(result)==101
    assert [u.rsplit('/v5',1)[1] for _,u in calls]==['/assets?limit=100','/assets?limit=100&offset=100']
    assert all(m=='GET' for m,_ in calls)


def test_overlapping_library_pages_are_not_accepted_as_complete():
    page=[{'id':str(n)} for n in range(1,101)]
    transport=SimpleNamespace(request=lambda *a,**kw:SimpleNamespace(status_code=200,json=lambda:{'data':page}))
    with pytest.raises(client.ReadUnavailable,match='changed during pagination'):
        client.Client('fixture',transport).assets()


def test_busy_consolidation_yields_without_supplier_submission(monkeypatch):
    import prodigi_submission as submit
    from companion_poll_transaction import PollBusy
    monkeypatch.setattr('prodigi_submission_recovery.recover_unspent',lambda:False)
    def busy():raise PollBusy('synthetic capacity pressure')
    monkeypatch.setattr('prodigi_consolidation.admit_pending',busy)
    monkeypatch.setattr(submit,'setting',lambda:pytest.fail('Busy admission cannot grant submission'))
    submit.tick()


@pytest.mark.parametrize('timer',['saved_readback_retry_at','api_rate_retry_at'])
def test_readback_obeys_both_local_backoff_and_supplier_cooldown(timer):
    value=dict(status='Needs review',browser=dict(started=True,last_stage='save'),
               last_failure=dict(stage='artwork.save',error_type='ReadUnavailable'))
    value[timer]=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
    assert not browser.saved_readback_candidate(value)


def test_asset_pagination_has_a_finite_read_budget():
    calls=[]
    def request(method,url,**kw):
        calls.append(url);start=len(calls)*100
        return SimpleNamespace(status_code=200,json=lambda:{'data':[{'id':str(start+n)} for n in range(100)]})
    with pytest.raises(client.ReadUnavailable,match='incomplete'):
        client.Client('fixture',SimpleNamespace(request=request)).assets()
    assert len(calls)==20 and calls[-1].endswith('offset=1900')


def test_one_unavailable_readback_does_not_starve_the_next_saved_order(store,monkeypatch):
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    with store() as c,c.cursor() as q:
        for aid in (1,2):
            prep.save(q,dict(allocation_id=aid,status='Needs review',
                browser=dict(started=True,last_stage='save'),
                last_failure=dict(stage='artwork.save',error_type='ReadUnavailable')))
    calls=[]
    def finish(key,*_):
        calls.append(key)
        if key.endswith(':1'):raise OSError('Synthetic first source unavailable')
        return {'status':'Needs QA'}
    monkeypatch.setattr(browser,'_finish',finish)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    assert calls==['prodigi_prepare:1','prodigi_prepare:2']


@pytest.mark.parametrize('changes',[
    {'sizeBytes':999}, {'mimeType':'image/png'}, {'dimensions':{'widthPx':1,'heightPx':2}},
])
def test_readback_pagination_does_not_weaken_original_metadata(monkeypatch,changes):
    asset=dict(id='fixture',name='pinned',sizeBytes=100,mimeType='image/jpeg',
               dimensions=dict(widthPx=4200,heightPx=5940),url='https://synthetic.blob.core.windows.net/original')
    asset.update(changes)
    provider=SimpleNamespace(assets=lambda:[asset],asset=lambda _:dict(url='https://live-services.pwinty.com/original'))
    monkeypatch.setattr(browser,'verify_file',lambda *_:pytest.fail('Invalid metadata cannot reach original-byte acceptance'))
    with pytest.raises(ValueError):
        browser.verify_original(provider,'https://live-services.pwinty.com/original','pinned.jpg',{'bytes':100},[4200,5940])


@pytest.mark.parametrize('source_ok,original_ok',[(True,True),(False,True),(True,False)])
def test_fresh_v5_download_alias_requires_both_exact_original_hashes(monkeypatch,source_ok,original_ok):
    source='https://live-services.pwinty.com/dashboard-original'
    fresh='https://synthetic.blob.core.windows.net/original?synthetic=fresh'
    asset=dict(id='fixture',name='pinned',sizeBytes=100,mimeType='image/jpeg',
               dimensions=dict(widthPx=4200,heightPx=5940)) # v5 lists omit URL
    provider=SimpleNamespace(assets=lambda:[asset],asset=lambda _:dict(id='fixture',url=fresh))
    reads=[]
    def verify(url,output):
        reads.append(url);return source_ok if url==source else original_ok
    monkeypatch.setattr(browser,'verify_file',verify)
    if source_ok and original_ok:
        assert browser.verify_original(provider,source,'pinned.jpg',{'bytes':100},[4200,5940])==('fixture',True)
        assert reads==[source,fresh]
    else:
        with pytest.raises(ValueError,match='bound to one original'):
            browser.verify_original(provider,source,'pinned.jpg',{'bytes':100},[4200,5940])


def test_alias_hash_mismatch_cannot_verify_artwork(monkeypatch):
    asset=dict(id='fixture',name='pinned',sizeBytes=100,mimeType='image/jpeg',
               dimensions=dict(widthPx=4200,heightPx=5940))
    provider=SimpleNamespace(assets=lambda:[asset],asset=lambda _:dict(id='fixture',url='https://synthetic.blob.core.windows.net/original'))
    def mismatch(*_):raise ValueError('Synthetic checksum mismatch')
    monkeypatch.setattr(browser,'verify_file',mismatch)
    with pytest.raises(ValueError,match='checksum mismatch'):
        browser.verify_original(provider,'https://live-services.pwinty.com/source','pinned.jpg',{'bytes':100},[4200,5940])


def test_duplicate_named_aliases_cannot_be_guessed(monkeypatch):
    asset=dict(name='pinned',sizeBytes=100,mimeType='image/jpeg',dimensions=dict(widthPx=4200,heightPx=5940))
    provider=SimpleNamespace(assets=lambda:[dict(asset,id='one'),dict(asset,id='two')],
        asset=lambda key:dict(id=key,url='https://synthetic.blob.core.windows.net/'+key))
    monkeypatch.setattr(browser,'verify_file',lambda *_:pytest.fail('Ambiguous assets cannot reach byte verification'))
    with pytest.raises(ValueError,match='bound to one original'):
        browser.verify_original(provider,'https://live-services.pwinty.com/source','pinned.jpg',{'bytes':100},[4200,5940])


TRANSFORM='https://live-services.pwinty.com/image-library/transform/transform-fixture/image?access_token=synthetic&preview=false'
ORIGINAL='https://live-services.pwinty.com/image-library/image/asset-id/original?access_token=synthetic'


@pytest.mark.parametrize('defect',[None,'owner','id','url','pending','preview','duplicate','checksum','missing_original','empty_transform'])
def test_real_dashboard_transform_recovers_only_with_owned_ready_transform_and_exact_original(waiting,monkeypatch,defect):
    db,p,plan,_=waiting
    value=prep.read(1);value.update(status='Browser uploading');value['browser'].pop('client_error',None);write(db,value)
    browser.permit(KEY,plan['token'],plan['sha256'])
    p.artwork('99','88',render_url(image=TRANSFORM),'a'*32)
    p.asset=lambda _:dict(id='asset-id',url=ORIGINAL)
    row=dict(id='transform-fixture',assetId='asset-id',url=TRANSFORM,status='ready') # observed legacy rows omit purpose/format
    if defect=='owner':row['assetId']='other'
    if defect=='id':row['id']='other'
    if defect=='url':row['url']=TRANSFORM.replace('transform-fixture','other')
    if defect=='pending':row['status']='pending'
    if defect=='preview':row['purpose']='preview'
    p.asset_transformations=lambda _:[row,row] if defect=='duplicate' else [row]
    def pixels(url,**kw):
        if defect=='empty_transform':raise client.ReadUnavailable('Production image has no pixels yet')
        return dict(bytes=100,dimensions=kw.get('dimensions'))
    monkeypatch.setattr('prodigi_print_transport.download',pixels)
    reads=[]
    def verify(url,output):
        reads.append(url)
        assert url==ORIGINAL,'Never hash a transformed render as the original JPG'
        if defect=='checksum':raise ValueError('Supplier artwork does not match the exact archived numbered JPG.')
        return defect!='missing_original'
    monkeypatch.setattr(browser,'verify_file',verify)
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    monkeypatch.setattr('prodigi_full_qa.enabled',lambda:False)
    value=prep.read(1);value.update(status='Needs review',last_failure=dict(stage='artwork.readback',error_type='ValueError',
        message='Supplier artwork does not match the exact archived numbered JPG. Browser stage: readback.'))
    value['browser']['last_stage']='readback';write(db,value)
    assert browser.saved_readback_candidate(value)
    assert browser.recover_saved_uploads({'id':'owner'})==int(defect is None)
    saved=prep.read(1)
    assert bool(saved['browser'].get('verified'))==(defect is None)
    assert saved['browser']['original_binding_policy']==browser.ORIGINAL_BINDING_POLICY
    assert len(p.writes)==1 and saved['browser']['save_permitted_at']==value['browser']['save_permitted_at']
    if defect is None:
        assert reads==[ORIGINAL] and saved['browser']['supplier_original_bytes_verified'] is True
    if defect=='checksum':
        saved.pop('saved_readback_retry_at',None)
        assert not browser.saved_readback_candidate(saved),'A new-policy checksum mismatch remains a hard stop'
    if defect=='empty_transform':
        saved.pop('saved_readback_retry_at',None);write(db,saved)
        assert browser.saved_readback_candidate(saved)
        monkeypatch.setattr('prodigi_print_transport.download',lambda *a,**kw:dict(bytes=100))
        assert browser.recover_saved_uploads({'id':'owner'})==1
        assert prep.read(1)['browser']['verified'] and len(p.writes)==1


@pytest.mark.parametrize('source',[
    TRANSFORM.replace('preview=false','preview=true'),TRANSFORM+'&crop=1',TRANSFORM+'&preview=false',
    TRANSFORM.replace('https:','http:'),TRANSFORM.replace('live-services.pwinty.com','attacker.invalid'),
])
def test_unknown_transform_query_or_origin_cannot_bind(source):
    p=SimpleNamespace(asset_transformations=lambda _:pytest.fail('Reject source before supplier lookup'))
    with pytest.raises(ValueError):browser.verified_print_transform(p,'asset-id',source)


def test_official_transform_lookup_is_read_only_and_paginated():
    calls=[]
    def request(method,url,**kwargs):
        calls.append((method,url))
        rows=[{'id':str(n)} for n in range(100)] if 'offset=' not in url else [{'id':'later-transform'}]
        return SimpleNamespace(status_code=200,json=lambda:{'data':rows})
    result=client.Client('fixture',SimpleNamespace(request=request)).asset_transformations('asset-id')
    assert result[-1]['id']=='later-transform' and len(result)==101
    assert all(m=='GET' for m,_ in calls)
    assert calls[-1][1].endswith('/assets/asset-id/transformations?limit=100&offset=100')


def test_transform_lookup_rejects_moving_pages():
    rows=[{'id':str(n)} for n in range(100)]
    transport=SimpleNamespace(request=lambda *a,**kw:SimpleNamespace(status_code=200,json=lambda:{'data':rows}))
    with pytest.raises(client.ReadUnavailable,match='changed during pagination'):
        client.Client('fixture',transport).asset_transformations('asset-id')
