"""Pre-Save timeout recovery after independently verified sibling progress."""
from copy import deepcopy
import pytest
import prodigi_browser as browser
import prodigi_preparation as prep
import prodigi_upload_recovery as recovery
from test_prodigi_upload_recovery import waiting,write,KEY
from test_prodigi_browser import handoff,offline
from test_prodigi_preparation import store
from test_auto_editions_jobs import database


def sibling(waiting,monkeypatch,*,selected=False):
    store,p,_,resolver=waiting;v=prep.read(1)
    old=deepcopy(p.data['items'][0]);old.update(id='89',merchantReference='sibling-line',assets=[],sizing='fillPrintArea')
    if selected:old.update(sku=None,attributes={})
    p.data['items'].append(deepcopy(old))
    v['browser']['before']=browser.business(p.data,'88');write(store,v)
    snap=deepcopy(v['snapshot']);snap.update(allocation_id=2,number=13,rendered_number=13,job_id='e'*64)
    snap['identity']['line_id']='sibling-line';snap['output']['sha256']='b'*64
    receipt=dict(allocation_id=2,order_id='99',item_id='89',snapshot=snap,status='Waiting for order',
        browser=dict(started=True,verified=True,original_sha256='b'*64,original_asset_id='sibling-asset',filename='sibling.jpg'))
    new=p.data['items'][1]
    if selected:
        receipt['product_browser']=dict(started=True,verified=True,blank_item=deepcopy(old),sku='GLOBAL-CFP-A2')
        new.update(sku='GLOBAL-CFP-A2',attributes={'color':'natural'},name='Selected product',catalogueVariantId='GLOBAL-CFP-A2')
    new.update(assets=[dict(url='https://fixture/sibling-render',printArea='default')],sizing='fitPrintArea',
        unitPrice={'amount':'12.00','currency':'USD'},lineTotal={'amount':'12.00','currency':'USD'})
    write(store,receipt)
    sources={1:resolver(1),2:deepcopy(snap)}
    _,_,link,_=browser.context(KEY)
    monkeypatch.setattr(browser,'context',lambda _: (p,lambda aid:deepcopy(sources[aid]),link,False))
    monkeypatch.setattr(browser,'original_file',lambda *_:'https://fixture/sibling-original')
    monkeypatch.setattr(browser,'verify_original',lambda *_:('sibling-asset',True))
    return store,p,receipt,sources


@pytest.mark.parametrize('selected',[False,True])
def test_verified_sibling_progress_advances_only_a_new_empty_claim(waiting,monkeypatch,selected):
    _,_,old,_=waiting;store,p,_,_=sibling(waiting,monkeypatch,selected=selected)
    assert recovery.recover({'id':'owner'})==1
    v=prep.read(1);proof=v['upload_recovery']['verification']
    assert proof['verified_siblings']==['89']
    assert proof['verified_selected_siblings']==(['89'] if selected else [])
    assert not v.get('reset_authorisation') and browser.finish(KEY,old['token'])['status']=='Handoff unavailable'
    plan=browser.claim(exact_item_supported=True,upload_recovery_supported=True)
    assert plan and plan['item_id']=='88' and plan['token']!=old['token']
    p.data['items'][1]['unitPrice']['amount']='13.00'
    with pytest.raises(ValueError,match='changed before Save'):browser.permit(KEY,plan['token'],plan['sha256'])
    assert prep.read(1)['browser']['started'] is False and not p.writes


@pytest.mark.parametrize('change',['unverified','unstarted','sibling_source','original_asset','target_asset','address','quantity','shipping','currency','partial_quote','source','save','intent'])
def test_every_source_business_and_consumed_save_fence_remains(waiting,monkeypatch,change):
    store,p,receipt,sources=sibling(waiting,monkeypatch);v=prep.read(1)
    if change=='unverified':receipt['browser']['verified']=False
    if change=='unstarted':receipt['browser']['started']=False
    if change=='sibling_source':sources[2]['output']['sha256']='c'*64
    if change=='original_asset':monkeypatch.setattr(browser,'verify_original',lambda *_:('wrong-original',True))
    if change=='target_asset':p.data['items'][0]['assets']=[{'url':'unexpected'}]
    if change=='address':p.data['recipient']={'name':'Changed private value'}
    if change=='quantity':p.data['items'][1]['quantity']=2
    if change=='shipping':p.data['shippingMethod']='Express'
    if change=='currency':p.data['items'][1]['unitPrice']['currency']='AUD'
    if change=='partial_quote':p.data['items'][1].pop('lineTotal')
    if change=='source':sources[1]['output']['sha256']='d'*64
    if change=='save':v['browser']['started']=True
    if change=='intent':v['write_intent']=True
    write(store,receipt);write(store,v)
    assert recovery.recover({'id':'owner'})==0
    assert prep.read(1).get('browser') and not prep.read(1).get('upload_recovery') and not p.writes
