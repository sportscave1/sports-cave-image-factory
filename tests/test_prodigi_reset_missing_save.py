"""An authorised replacement that left an empty item can reuse its verified file."""
from copy import deepcopy
import pytest
import prodigi_browser as browser
import prodigi_preparation as prep
from test_prodigi_missing_save_recovery import missing,observe_twice,ago
from test_prodigi_upload_recovery import waiting,write,KEY
from test_prodigi_browser import handoff,offline,render_url
from test_prodigi_preparation import store
from test_auto_editions_jobs import database


@pytest.fixture
def replacement(missing):
    store,provider,plan,resolver=missing
    value=prep.read(1);receipt=value['browser']
    receipt['empty_slots']=[dict(url='https://fixture/old-approved-image',printArea='default')]
    value.update(reset_generation='owner-generation',requester='owner')
    value['reset_authorisation']=dict(generation='owner-generation',order_id=value['order_id'],
        item_id=value['item_id'],before=deepcopy(receipt['before']),assets=deepcopy(receipt['empty_slots']),
        used_at=receipt['save_permitted_at'])
    write(store,value)
    return store,provider,plan,resolver


@pytest.mark.parametrize('placeholder',[False,True])
def test_reset_empty_save_recovery_preserves_consumed_proof_and_requires_a_new_exact_permit(replacement,placeholder):
    store,provider,old,_=replacement
    if placeholder:provider.data['items'][0]['assets']=[dict(id='new-empty-slot',printArea='default',status='NotYetDownloaded',required=True,pageCount=0)]
    original=deepcopy(prep.read(1)['reset_authorisation'])
    observe_twice(store)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    value=prep.read(1)
    assert value['reset_generation']=='owner-generation'
    assert value['reset_authorisation_history'][-1]==original
    assert not value['reset_authorisation'].get('used_at')
    assert value['reset_authorisation']['assets']==provider.data['items'][0]['assets']
    assert value['reset_authorisation']['recovery_policy']=='confirmed-empty-reset-save-v1'
    assert value['missing_save_recovery']['attempts']==1
    assert browser.finish(KEY,old['token'])['status']=='Handoff unavailable'
    plan=browser.claim(exact_item_supported=True,reset_supported=True,upload_recovery_supported=True)
    assert plan['library_asset_id']=='asset-id' and plan['filename']==old['filename']
    assert plan['fresh_empty_item'] and 'replace_artwork' not in plan
    with pytest.raises(PermissionError):browser.permit(KEY,old['token'],old['sha256'])
    assert browser.permit(KEY,plan['token'],plan['sha256'])=={'permitted':True}
    assert prep.read(1)['reset_authorisation']['used_at']
    browser.finish(KEY,plan['token'],'save')
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert not provider.writes


@pytest.mark.parametrize('change',['generation','order','item','assets','before','unused','merge','source','submission','unknown_error','customer_hold'])
def test_recovery_never_rearms_a_different_unapproved_or_uncertain_reset(replacement,monkeypatch,change):
    store,provider,_,_=replacement;value=prep.read(1);proof=value['reset_authorisation']
    if change=='generation':value['reset_generation']='other'
    if change=='order':proof['order_id']='other'
    if change=='item':proof['item_id']='other'
    if change=='assets':proof['assets']=[]
    if change=='before':proof['before']['shippingMethod']='Express'
    if change=='unused':proof.pop('used_at')
    if change=='merge':value['merge_pending']={'fixture':True}
    if change=='source':value['snapshot']['output']['sha256']='f'*64
    if change=='submission':value['submission']={'intent_at':prep.now()}
    if change=='unknown_error':value['browser']['client_error']='Unknown failure'
    if change=='customer_hold':monkeypatch.setattr('inbox_companion.submission_guard',lambda _:(_ for _ in ()).throw(ValueError('Customer hold')))
    write(store,value)
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert prep.read(1).get('browser') and not prep.read(1).get('upload_recovery')
    assert not provider.writes


def test_missing_library_reset_recovery_uploads_only_the_same_pinned_jpg(replacement):
    store,provider,old,_=replacement;observe_twice(store)
    provider.assets=lambda:[]
    assert browser.recover_saved_uploads({'id':'owner'})==1
    value=prep.read(1)
    assert not value.get('browser') and not value['reset_authorisation'].get('used_at')
    assert value['missing_save_recovery']['attempts']==1
    plan=browser.claim(exact_item_supported=True,reset_supported=True,upload_recovery_supported=True)
    assert plan['filename']!=old['filename'] and not plan.get('library_asset_id')
    assert plan['sha256']==old['sha256'] and plan['order_id']==old['order_id'] and plan['item_id']==old['item_id']
    assert browser.permit(KEY,plan['token'],plan['sha256'])=={'permitted':True}
    assert not provider.writes


def test_late_supplier_attachment_is_read_back_without_rearming_reset(replacement,monkeypatch):
    _,provider,_,_=replacement
    provider.data['items'][0]['assets']=[dict(printArea='default',url=render_url(),status='complete')]
    provider.asset=lambda _:dict(url='https://live-services.pwinty.com/synthetic-original')
    monkeypatch.setattr(browser,'verify_original',lambda *a:('asset-id',True))
    assert browser.recover_saved_uploads({'id':'owner'})==1
    value=prep.read(1)
    assert value['browser']['verified'] and value['reset_authorisation']['used_at']
    assert not value.get('upload_recovery') and not value.get('reset_authorisation_history')
    assert not provider.writes


def test_owner_reset_queues_existing_empty_save_recovery_without_discarding_receipt(replacement,monkeypatch):
    import prodigi_reset as reset
    store,provider,_,_=replacement
    monkeypatch.setattr(prep,'enabled',lambda:True)
    first=reset.reset_order({'id':'owner'},1)
    assert first['status']=='Needs review' and first['browser']['started']
    assert first['missing_save_recovery']['observed_at']
    first['missing_save_recovery'].update(observed_at=ago(31),next_check_at=ago(1));write(store,first)
    queued=reset.reset_order({'id':'owner'},1)
    assert queued['status']=='Awaiting browser upload' and queued['upload_recovery']['asset_id']=='asset-id'
    assert queued['reset_generation']=='owner-generation' and not queued.get('browser')
    assert not provider.writes


@pytest.mark.parametrize('change',['verified_artwork','quantity','recipient'])
def test_empty_recovery_uses_verified_sibling_artwork_without_adopting_other_changes(replacement,monkeypatch,change):
    store,provider,_,_=replacement;value=prep.read(1)
    sibling=dict(id='89',sku='sibling-fixture',quantity=1,assets=[{'url':'https://fixture/old'}])
    value['browser']['before']['items'].append(deepcopy(sibling))
    value['reset_authorisation']['before']=deepcopy(value['browser']['before']);write(store,value)
    sibling['assets']=[{'url':'https://fixture/verified-new'}];provider.data['items'].append(sibling)
    def verified_only(cur,v,order,target,p,resolver):
        before=deepcopy(v['browser']['before'])
        before['items'][-1]['assets']=deepcopy(order['items'][-1]['assets'])
        return before,['89']
    monkeypatch.setattr(browser,'verified_sibling_baseline',verified_only)
    if change=='quantity':sibling['quantity']=2
    if change=='recipient':provider.data['recipient']={'name':'Changed fixture'}
    if change=='verified_artwork':
        observe_twice(store)
        assert browser.recover_saved_uploads({'id':'owner'})==1
    else:
        assert browser.recover_saved_uploads({'id':'owner'})==0
        assert not prep.read(1).get('upload_recovery')
    assert not provider.writes
