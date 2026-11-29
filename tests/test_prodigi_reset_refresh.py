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
    if change in ('unverified','checksum'):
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
