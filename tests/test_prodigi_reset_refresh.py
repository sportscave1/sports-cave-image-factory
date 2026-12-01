"""Reset refresh accepts verified progress, never a new supplier write."""
from copy import deepcopy
import pytest
import prodigi_browser as browser
import prodigi_reset as reset
import prodigi_preparation as prep
from test_prodigi_verified_sibling import VerifiedSiblingTests
from test_prodigi_reset import draft, store, database, save


def fixture(monkeypatch):
    ns,cur,value,order,sibling=VerifiedSiblingTests().fixture()
    original=browser.business(value['browser']['before'],'target')
    value.update(reset_generation='generation',reset_authorisation=dict(
        generation='generation',order_id='order',item_id='target',assets=[],before=original))
    value.pop('browser')
    monkeypatch.setattr(browser,'verified_sibling_baseline',ns['verified_sibling_baseline'])
    return ns,cur,value,order,sibling


def test_verified_sibling_refresh_preserves_original_owner_proof(monkeypatch):
    ns,cur,value,order,_=fixture(monkeypatch);old=deepcopy(value['reset_authorisation'])
    reset.advance_authorisation(cur,value,order,order['items'][0],None,None)
    assert reset.replacement_allowed(value,order,order['items'][0])
    assert value['reset_authorisation_history']==[old]
    assert value['reset_authorisation']['verified_siblings']==['sibling']
    assert not value.get('browser') and not value['reset_authorisation'].get('used_at')
    ns['verify_original'].assert_called_once()


@pytest.mark.parametrize('change',['target_asset','used','generation','address','sku','quantity','charges','unverified','checksum'])
def test_refresh_rejects_changed_authority_business_or_unverified_artwork(monkeypatch,change):
    ns,cur,value,order,sibling=fixture(monkeypatch)
    if change=='target_asset':order['items'][0]['assets']=[{'url':'unknown'}]
    if change=='used':value['reset_authorisation']['used_at']='already-used'
    if change=='generation':value['reset_generation']='other'
    if change=='address':order['recipient']['name']='Changed'
    if change=='sku':order['items'][1]['sku']='different'
    if change=='quantity':order['items'][0]['quantity']=2
    if change=='charges':order['charges']=[{'id':'paid'}]
    if change=='unverified':sibling['browser']['verified']=False
    if change=='checksum':sibling['browser']['original_sha256']='wrong'
    original=deepcopy(value)
    if change in ('unverified','checksum','sku'):
        with pytest.raises(ValueError):reset.advance_authorisation(cur,value,order,order['items'][0],None,None)
    else:reset.advance_authorisation(cur,value,order,order['items'][0],None,None)
    assert value==original
    assert not reset.replacement_allowed(value,order,order['items'][0])


def quote(amount='10',currency='AUD'):
    return {'amount':amount,'currency':currency}


@pytest.mark.parametrize('case,allowed',[
    ('repriced',True),('omitted',True),('first_quote',True),('currency',False),
    ('partial',False),('null',False),('negative',False),('nan',False),('extra',False),('mixed_currency',False)])
def test_only_valid_calculated_quote_pairs_may_advance(case,allowed):
    before={'items':[{'id':'target','sku':'A3','unitPrice':quote(),'lineTotal':quote()}]}
    current=deepcopy(before);item=current['items'][0]
    item.update(unitPrice=quote('12'),lineTotal=quote('12'))
    if case=='omitted':
        item.pop('unitPrice');item.pop('lineTotal')
    if case=='first_quote':
        before['items'][0].pop('unitPrice');before['items'][0].pop('lineTotal')
    if case=='currency':item.update(unitPrice=quote('12','USD'),lineTotal=quote('12','USD'))
    if case=='partial':item.pop('lineTotal')
    if case=='null':item['unitPrice']=None
    if case=='negative':item['unitPrice']=quote('-1')
    if case=='nan':item['unitPrice']=quote('NaN')
    if case=='extra':item['unitPrice']['unexpected']=True
    if case=='mixed_currency':item['unitPrice']=quote('12','USD')
    original=deepcopy((before,current))
    assert reset.same_reset_business(before,current) is allowed
    assert (before,current)==original


def test_claim_refreshes_quote_but_save_permit_still_pins_fresh_amount(draft):
    provider,_=draft
    provider.data['items'][0].update(unitPrice=quote(),lineTotal=quote())
    value=reset.reset_order({'id':'owner'},1)
    prep.run(value,provider,prep.resolve,None,save)
    provider.data['items'][0].update(unitPrice=quote('12'),lineTotal=quote('12'))
    plan=browser.claim(exact_item_supported=True,reset_supported=True)
    assert plan['replace_artwork'] is True
    value=prep.read(1)
    assert value['reset_authorisation']['before']['items'][0]['unitPrice']==quote('12')
    assert len(value['reset_authorisation_history'])==1
    provider.data['items'][0]['unitPrice']=quote('13')
    with pytest.raises(ValueError,match='changed before Save'):
        browser.permit(plan['key'],plan['token'],plan['sha256'])
    assert not prep.read(1)['browser']['started'] and not provider.writes


def selected_fixture(monkeypatch,*,uploaded=False):
    ns,cur,value,order,sibling=fixture(monkeypatch)
    previous=value['reset_authorisation']['before']['items'][1]
    previous.update(sku=None,attributes={})
    sibling['product_browser']=dict(started=True,verified=True,sku='A3',blank_item=deepcopy(previous))
    order['items'][1].update(attributes={'color':'black'},catalogueVariantId='variant',name='Selected')
    if not uploaded:
        order['items'][1].update(assets=[dict(id='empty',printArea='default',status='NotYetDownloaded',pageCount=0,required=True)],sizing='fillPrintArea')
        sibling.pop('browser')
    monkeypatch.setattr(browser,'snapshot',ns['snapshot'])
    monkeypatch.setattr(prep,'validate_order',ns['prep'].validate_order)
    return ns,cur,value,order,sibling


@pytest.mark.parametrize('uploaded',[False,True])
def test_separately_verified_product_selection_can_advance_with_or_without_later_saved_art(uploaded,monkeypatch):
    ns,cur,value,order,_=selected_fixture(monkeypatch,uploaded=uploaded)
    reset.advance_authorisation(cur,value,order,order['items'][0],None,None)
    assert reset.replacement_allowed(value,order,order['items'][0])
    assert value['reset_authorisation']['verified_selected_siblings']==['sibling']
    assert value['reset_authorisation']['verified_siblings']==(['sibling'] if uploaded else [])
    assert ns['verify_original'].call_count==int(uploaded)


@pytest.mark.parametrize('change',[
    'unverified','unstarted','missing','ambiguous','same_allocation','blank_id','blank_sku',
    'blank_art','blank_quantity','quantity','receipt_sku','source','mapping','unverified_saved_art'])
def test_selection_refresh_requires_original_blank_receipt_fresh_source_and_exact_mapping(change,monkeypatch):
    ns,cur,value,order,sibling=selected_fixture(monkeypatch,uploaded=change=='unverified_saved_art')
    receipt=sibling['product_browser']
    if change=='unverified':receipt['verified']=False
    if change=='unstarted':receipt['started']=False
    if change=='missing':cur.fetchall.return_value=[]
    if change=='ambiguous':cur.fetchall.return_value=[{'value':sibling},{'value':sibling}]
    if change=='same_allocation':sibling['allocation_id']=1
    if change=='blank_id':receipt['blank_item']['id']='other'
    if change=='blank_sku':receipt['blank_item']['sku']='already-selected'
    if change=='blank_art':receipt['blank_item']['assets']=[{'url':'unknown'}]
    if change=='blank_quantity':receipt['blank_item']['quantity']=2
    if change=='quantity':order['items'][1]['quantity']=2
    if change=='receipt_sku':receipt['sku']='wrong'
    if change=='source':ns['snapshot'].side_effect=ValueError('Changed source')
    if change=='mapping':ns['prep'].validate_order.side_effect=ValueError('Changed mapping')
    if change=='unverified_saved_art':sibling['browser']['verified']=False
    original=deepcopy(value)
    if change=='quantity':
        reset.advance_authorisation(cur,value,order,order['items'][0],None,None)
    else:
        with pytest.raises(ValueError):reset.advance_authorisation(cur,value,order,order['items'][0],None,None)
    assert value==original
    assert not reset.replacement_allowed(value,order,order['items'][0])


@pytest.mark.parametrize('message',reset.RETRY_MESSAGES)
def test_stopped_reset_recovers_original_unused_generation_only_after_full_fresh_verification(draft,message):
    provider,_=draft
    value=reset.reset_order({'id':'owner'},1)
    prep.run(value,provider,prep.resolve,None,save)
    value=prep.read(1);generation=value['reset_generation']
    value.update(status='Needs review',message=message);save(value)
    plan=browser.claim(exact_item_supported=True,reset_supported=True)
    assert plan['replace_artwork'] is True
    assert prep.read(1)['reset_generation']==generation
    assert not prep.read(1)['browser']['started'] and not provider.writes
    assert browser.permit(plan['key'],plan['token'],plan['sha256'])=={'permitted':True}


@pytest.mark.parametrize('change',['unknown_message','target_asset','used','generation','active_save','submission'])
def test_stopped_reset_cannot_recover_unknown_failure_target_changed_or_consumed_authority(draft,change):
    provider,_=draft
    value=reset.reset_order({'id':'owner'},1)
    prep.run(value,provider,prep.resolve,None,save)
    value=prep.read(1);value.update(status='Needs review',message=reset.RETRY_MESSAGES[2])
    if change=='unknown_message':value['message']='Needs a human decision'
    if change=='target_asset':provider.data['items'][0]['assets'][0]['url']='https://fixture/unknown'
    if change=='used':value['reset_authorisation']['used_at']=prep.now()
    if change=='generation':value['reset_generation']='different'
    if change=='active_save':value['browser']={'started':True,'verified':False}
    if change=='submission':value['submission']={'intent_at':prep.now()}
    save(value);original=prep.read(1)
    assert browser.claim(exact_item_supported=True,reset_supported=True) is None
    assert prep.read(1)==original and not provider.writes
