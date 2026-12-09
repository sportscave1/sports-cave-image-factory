"""Consumed Save recovery uses independent empty reads and verified originals."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import pytest
import prodigi_browser as browser
import prodigi_preparation as prep
from test_prodigi_upload_recovery import waiting, write, KEY
from test_prodigi_browser import handoff, offline, render_url
from test_prodigi_preparation import store
from test_auto_editions_jobs import database
from test_prodigi_upload_siblings import sibling


def ago(seconds):
    return (datetime.now(timezone.utc)-timedelta(seconds=seconds)).isoformat()


@pytest.fixture
def missing(waiting,monkeypatch):
    store,provider,plan,resolver=waiting
    import inbox_companion
    monkeypatch.setattr(inbox_companion,'submission_guard',lambda _:None)
    value=prep.read(1);value.update(status='Browser uploading')
    value['browser'].pop('client_error',None);write(store,value)
    browser.permit(KEY,plan['token'],plan['sha256'])
    assert browser.finish(KEY,plan['token'],'save')['status']=='Needs review'
    value=prep.read(1);value['browser']['save_permitted_at']=ago(120);write(store,value)
    return store,provider,plan,resolver


def observe_twice(store):
    assert browser.recover_saved_uploads({'id':'owner'})==0
    value=prep.read(1)
    assert value['missing_save_recovery']['attempts']==0
    value['missing_save_recovery'].update(observed_at=ago(31),next_check_at=ago(1));write(store,value)


@pytest.mark.parametrize('change',['none','unverified_selection','unverified_artwork','source','business','delayed_target_art'])
def test_missing_save_after_sibling_selection_still_requires_stable_empty_proof(waiting,monkeypatch,change):
    store,p,old,_=waiting
    store,p,receipt,sources=sibling(waiting,monkeypatch,selected=True)
    progressed=deepcopy(p.data['items'][1])
    p.data['items'][1]=deepcopy(receipt['product_browser']['blank_item'])
    value=prep.read(1);value.update(status='Browser uploading')
    value['browser'].pop('client_error',None);write(store,value)
    browser.permit(KEY,old['token'],old['sha256'])
    p.data['items'][1]=progressed
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    assert browser.finish(KEY,old['token'],'readback')['status']=='Needs review'
    value=prep.read(1);assert browser.missing_save_candidate({**value,'browser':{**value['browser'],'save_permitted_at':ago(120)}})
    assert not value['browser'].get('readback_changed_fields')
    value['browser']['save_permitted_at']=ago(120);write(store,value)
    observe_twice(store)
    if change=='unverified_selection':receipt['product_browser']['verified']=False
    if change=='unverified_artwork':receipt['browser']['verified']=False
    if change=='source':sources[2]['output']['sha256']='c'*64
    if change=='business':p.data['shippingMethod']='Express'
    if change=='delayed_target_art':
        p.data['items'][0]['assets']=[dict(printArea='default',url='unexpected-original')]
        def verify(provider,url,name,*_):
            if name!='sibling.jpg':raise ValueError('Unexpected original asset')
            return 'sibling-asset',True
        monkeypatch.setattr(browser,'verify_original',verify)
    write(store,receipt)
    assert browser.recover_saved_uploads({'id':'owner'})==int(change=='none')
    value=prep.read(1)
    assert not p.writes
    if change!='none':
        assert value['browser']['started'] and not value.get('upload_recovery');return
    assert value['missing_save_recovery']['attempts']==1 and not value.get('browser')
    assert browser.finish(KEY,old['token'])['status']=='Handoff unavailable'
    plan=browser.claim(exact_item_supported=True,upload_recovery_supported=True)
    assert plan['token']!=old['token'] and plan['library_asset_id']=='asset-id'
    assert browser.permit(KEY,plan['token'],plan['sha256'])=={'permitted':True}
    with pytest.raises(ValueError):browser.permit(KEY,plan['token'],plan['sha256'])


def test_consumed_empty_save_requires_two_stable_reads_then_fresh_single_use_permit(missing):
    store,provider,old,_=missing
    observe_twice(store)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    value=prep.read(1)
    assert value['missing_save_recovery']['attempts']==1 and not value.get('browser')
    assert browser.finish(KEY,old['token'])['status']=='Handoff unavailable'
    with pytest.raises(PermissionError):browser.permit(KEY,old['token'],old['sha256'])
    plan=browser.claim(exact_item_supported=True,upload_recovery_supported=True)
    assert plan['token']!=old['token'] and plan['filename']==old['filename']
    assert plan['fresh_empty_item'] and plan['library_asset_id']=='asset-id'
    assert browser.permit(KEY,plan['token'],plan['sha256'])=={'permitted':True}
    with pytest.raises(ValueError):browser.permit(KEY,plan['token'],plan['sha256'])
    browser.finish(KEY,plan['token'],'save')
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert not provider.writes


@pytest.mark.parametrize('change',['none','wrong_id','missing_url','wrong_bytes','unavailable'])
def test_v5_library_without_list_url_requires_exact_original_before_recovery(missing,monkeypatch,change):
    store,p,old,_=missing
    listed=p.assets();listed[0].pop('url');p.assets=lambda:deepcopy(listed)
    calls=[]
    def original(asset_id):
        calls.append(asset_id)
        if change=='unavailable':raise OSError('Synthetic asset GET unavailable')
        return dict(id='wrong' if change=='wrong_id' else asset_id,
                    **({} if change=='missing_url' else {'url':'https://synthetic.blob.core.windows.net/exact-original'}))
    p.asset=original
    reads=[]
    def verify(url,output):
        reads.append((url,output['sha256']))
        if change=='wrong_bytes':raise ValueError('Supplier artwork does not match the exact archived numbered JPG.')
        return True
    monkeypatch.setattr(browser,'verify_file',verify)
    observe_twice(store)
    assert browser.recover_saved_uploads({'id':'owner'})==int(change=='none')
    assert calls==['asset-id'] and not p.writes
    value=prep.read(1)
    if change!='none':
        assert value['browser']['started'] and not value.get('upload_recovery');return
    assert reads==[('https://synthetic.blob.core.windows.net/exact-original',old['sha256'])]
    assert not value.get('browser') and value['upload_recovery']['asset_id']=='asset-id'


def test_recent_or_single_empty_read_never_repeats_save(missing):
    store,provider,_,_=missing;value=prep.read(1)
    value['browser']['save_permitted_at']=ago(10);write(store,value)
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert not prep.read(1).get('missing_save_recovery')
    value=prep.read(1);value['browser']['save_permitted_at']=ago(120);write(store,value)
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert prep.read(1)['browser']['started'] and not provider.writes


@pytest.mark.parametrize('change',['address','quantity','shipping','source','artwork','slots',
    'submission','intent','hidden','unknown','checksum','original_artwork','repeat','customer_hold'])
def test_uncertain_or_changed_work_never_gets_new_authority(missing,monkeypatch,change):
    store,p,_,_=missing;observe_twice(store);value=prep.read(1)
    if change=='address':p.data['recipient']={'name':'Changed synthetic recipient'}
    if change=='quantity':p.data['items'][0]['quantity']=2
    if change=='shipping':p.data['shippingMethod']='Express'
    if change=='source':value['snapshot']['output']['sha256']='f'*64
    if change=='artwork':p.data['items'][0]['assets']=[{'printArea':'default','url':'unexpected.jpg'}]
    if change=='slots':p.data['items'][0]['assets']=[dict(id='new-slot',printArea='default',status='NotYetDownloaded',required=True,pageCount=0)]
    if change=='submission':value['submission']={'intent_at':prep.now()}
    if change=='intent':value['write_intent']=True
    if change=='hidden':value['hidden']=True
    if change=='unknown':value['browser']['client_error']='Unknown failure'
    if change=='checksum':value['browser']['companion_sha256']='f'*64
    if change=='original_artwork':value['browser']['empty_slots']=[{'url':'original.jpg','printArea':'default'}]
    if change=='repeat':value['missing_save_recovery']['attempts']=1
    if change=='customer_hold':
        import inbox_companion
        def held(_):raise ValueError('Paused customer request')
        monkeypatch.setattr(inbox_companion,'submission_guard',held)
    write(store,value)
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert prep.read(1).get('browser') and not p.writes


def test_delayed_saved_asset_is_verified_without_another_permit(missing,monkeypatch):
    _,p,plan,_=missing
    p.data['items'][0]['assets']=[dict(printArea='default',url=render_url(),status='complete')]
    p.asset=lambda _:dict(url='https://live-services.pwinty.com/synthetic-original')
    monkeypatch.setattr(browser,'verify_original',lambda *a:('asset-id',True))
    assert browser.recover_saved_uploads({'id':'owner'})==1
    value=prep.read(1)
    assert value['browser']['verified'] and not value.get('missing_save_recovery')
    assert value['browser']['filename']==plan['filename'] and not p.writes


def test_late_attachment_between_recovery_and_new_permit_stops_save(missing):
    store,p,_,_=missing;observe_twice(store)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    plan=browser.claim(exact_item_supported=True,upload_recovery_supported=True)
    p.data['items'][0]['assets']=[dict(printArea='default',url='late.jpg')]
    with pytest.raises(ValueError):browser.permit(KEY,plan['token'],plan['sha256'])
    assert not p.writes


def test_placeholder_print_area_stays_recoverable(missing):
    store,p,plan,_=missing
    slot=dict(id='original-slot',printArea='default',status='NotYetDownloaded',required=True,pageCount=0)
    p.data['items'][0]['assets']=[slot]
    value=prep.read(1);value['browser']['empty_slots']=[deepcopy(slot)];write(store,value)
    assert browser.finish(KEY,plan['token'],'save')['status']=='Needs review'
    observe_twice(store)
    assert browser.recover_saved_uploads({'id':'owner'})==1 and not p.writes


def test_dependency_failure_preserves_receipt_without_stalling_poll(missing,monkeypatch):
    store,p,_,_=missing;observe_twice(store)
    def unavailable():raise RuntimeError('Synthetic asset library unavailable')
    p.assets=unavailable
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert prep.read(1)['browser']['started'] and not p.writes
    p.order=lambda *_:pytest.fail('A deferred library failure must not re-read on every poll')
    assert browser.recover_saved_uploads({'id':'owner'})==0


def test_failed_save_can_remove_original_empty_slot_and_calculated_target_prices(missing):
    store,p,_,_=missing;value=prep.read(1)
    value['browser']['empty_slots']=[dict(id='original-slot',printArea='default',status='NotYetDownloaded',required=True,pageCount=0)]
    value['browser']['before']['items'][0].update(unitPrice=dict(amount='63.75',currency='USD'),lineTotal=dict(amount='63.75',currency='USD'))
    write(store,value)
    observe_twice(store)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    plan=browser.claim(exact_item_supported=True,upload_recovery_supported=True)
    assert plan['fresh_empty_item'] and plan['library_asset_id']=='asset-id'
    assert browser.permit(KEY,plan['token'],plan['sha256'])=={'permitted':True}
    assert not p.writes


def test_missing_library_uses_one_fresh_upload_of_the_same_pinned_numbered_file(missing):
    store,p,old,_=missing;p.assets=lambda:[]
    observe_twice(store)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    plan=browser.claim(exact_item_supported=True,upload_recovery_supported=True)
    assert plan['fresh_empty_item'] and not plan.get('library_asset_id')
    assert plan['filename']!=old['filename'] and plan['sha256']==old['sha256']
    assert plan['order_id']==old['order_id'] and plan['item_id']==old['item_id']
    assert browser.permit(KEY,plan['token'],plan['sha256'])=={'permitted':True}
    p.data['items'][0]['assets']=[dict(printArea='default',url='unexpected.jpg')]
    assert browser.recover_saved_uploads({'id':'owner'})==0
    assert not p.writes


def test_consumed_save_price_readback_continues_with_backoff_without_a_second_save():
    import prodigi_browser as browser
    from datetime import datetime,timedelta,timezone
    value={'status':'Needs review','saved_readback_recoveries':4,'browser':{
        'started':True,'last_stage':'readback','readback_changed_fields':['items[0].unitPrice']}}
    assert browser.saved_readback_candidate(value)
    value['saved_readback_retry_at']=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()
    assert not browser.saved_readback_candidate(value)
    value['saved_readback_retry_at']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
    value['browser']['readback_changed_fields']=['recipient.address.line2']
    assert not browser.saved_readback_candidate(value)
    value['browser']['readback_changed_fields']=['items[0].unitPrice'];value['submission']={'intent':True}
    assert not browser.saved_readback_candidate(value)


@pytest.mark.parametrize('change',['omitted','null','partial','currency','quantity','recipient'])
def test_confirmed_empty_recovery_handles_optional_quote_omission_without_losing_business_fences(missing,change):
    store,p,_,_=missing
    sibling={'id':'89','sku':'different','quantity':1,'assets':[],
        'unitPrice':{'amount':'6.24','currency':'USD'},'lineTotal':{'amount':'6.24','currency':'USD'}}
    value=prep.read(1);value['browser']['before']['items'].append(deepcopy(sibling));write(store,value)
    p.data['items'].append(deepcopy(sibling));current=p.data['items'][-1]
    current.pop('unitPrice');current.pop('lineTotal')
    if change=='null':current.update(unitPrice=None,lineTotal=None)
    if change=='partial':current['unitPrice']={'amount':'6.24','currency':'USD'}
    if change=='currency':current.update(unitPrice={'amount':'6.24','currency':'AUD'},lineTotal={'amount':'6.24','currency':'AUD'})
    if change=='quantity':current['quantity']=2
    if change=='recipient':p.data['recipient']={'name':'Changed'}
    assert browser.recover_saved_uploads({'id':'owner'})==0
    value=prep.read(1)
    if change!='omitted':
        assert not value.get('missing_save_recovery') and value.get('browser');return
    value['missing_save_recovery'].update(observed_at=ago(31),next_check_at=ago(1));write(store,value)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    value=prep.read(1)
    assert not value.get('browser') and value['missing_save_recovery']['attempts']==1
    assert 'unitPrice' not in value['upload_recovery']['before']['items'][-1]
    assert not p.writes
