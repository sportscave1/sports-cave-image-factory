"""Explicit Reset can reconcile a selected empty item after a PSD upgrade.

Synthetic supplier reads only; no database, credentials, browser or API writes.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock
import pytest
import requests
import prodigi_reset_product as recovery
import prodigi_product_browser as product
import prodigi_preparation as prep
import prodigi_browser as browser
from test_prodigi_preparation import snapshot,order


@pytest.fixture
def scenario(monkeypatch):
    monkeypatch.setattr(requests.sessions.Session,'request',lambda *a,**kw:pytest.fail('Live IO forbidden'))
    old=snapshot();old['identity'].update(allocation_id=1,variant_id='variant',number=12,total=100,
        source=dict(product_gid='product',file_id='id:synthetic',revision='old',content_hash='old'),preparation='a'*64)
    fresh=deepcopy(old);fresh.update(job_id='b'*64,output=dict(sha256='c'*64,bytes=200))
    fresh['identity']['source'].update(revision='new',content_hash='new');fresh['identity']['preparation']='d'*64
    supplier=order();supplier.update(shippingMethod='Standard',recipient={'name':'Synthetic'})
    supplier['items'].append(dict(id='77',merchantReference='other-line',quantity=1,sku='OTHER',
        assets=[{'printArea':'default','url':'https://fixture.invalid/new-sibling.jpg'}],sizing={'fit':'verified'},
        unitPrice={'amount':'10','currency':'AUD'},lineTotal={'amount':'10','currency':'AUD'}))
    before=deepcopy(supplier);before['items'][0].update(sku=None,attributes={})
    before['items'][1].update(assets=[{'printArea':'default','url':'https://fixture.invalid/old-sibling.jpg'}],
        sizing={'fit':'old'},unitPrice=None,lineTotal=None)
    receipt=dict(started=True,permitted_at=(datetime.now(timezone.utc)-timedelta(minutes=20)).isoformat(),
        token_hash='old-token-hash',before=product.business(before,'88'),blank_item=deepcopy(before['items'][0]))
    value=dict(allocation_id=1,order_id='99',item_id='88',snapshot=old,fingerprint=prep.digest(old),
        status='Needs review',product_browser=receipt,last_failure={'stage':'product_selection.recheck'})
    saved=[];cur=Mock();provider=Mock();provider.order.side_effect=lambda key:deepcopy(supplier)
    @contextmanager
    def edit(_):yield cur
    monkeypatch.setattr(recovery.stages,'edit',edit)
    monkeypatch.setattr(prep,'require_user',lambda u:None)
    monkeypatch.setattr(browser,'read',lambda c,key:value)
    monkeypatch.setattr(browser,'save',lambda c,key,v:saved.append(deepcopy(v)))
    monkeypatch.setattr(prep,'preparation_snapshot',lambda u,aid:(deepcopy(fresh),False))
    monkeypatch.setattr(prep,'resolve',lambda aid:deepcopy(fresh))
    monkeypatch.setattr(browser,'context',lambda key:(provider,prep.resolve,None,False))
    monkeypatch.setattr('inbox_companion.submission_guard',lambda v:None)
    def verified(*args):
        # Existing independently tested sibling verifier returns only proven
        # asset/fit changes. Keep the original null quote baseline for regression.
        baseline=deepcopy(receipt['before'])
        baseline['items'][1].update(assets=deepcopy(supplier['items'][1]['assets']),sizing=deepcopy(supplier['items'][1]['sizing']))
        return baseline,['77'],[]
    monkeypatch.setattr(browser,'verified_sibling_progress',verified)
    return value,fresh,supplier,provider,saved


def test_explicit_reset_retires_expired_selection_without_fabricating_success_or_supplier_writes(scenario):
    value,fresh,supplier,provider,saved=scenario;original=deepcopy((value,supplier))
    assert recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1')
    assert len(saved)==1 and value['status']=='Needs review' and 'product_browser' not in value
    history=value['product_browser_history'][-1]
    assert not history.get('verified') and history['started'] is True
    assert history['retired_for_reset']['replacement_fingerprint']==prep.digest(fresh)
    assert history['retired_for_reset']['verified_upload_siblings']==['77']
    assert value['snapshot']==original[0]['snapshot'] and supplier==original[1]
    assert provider.method_calls==[('order',('99',),{}),('order',('99',),{})]


@pytest.mark.parametrize('field',['allocation_id','order_id','line_id','ordinal','variant_id','number','total'])
def test_another_allocation_cannot_acquire_reset_authority(scenario,field):
    value,fresh,*_=scenario;fresh['identity'][field]='changed'
    assert not recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1')
    assert not scenario[-1] and value['product_browser']['started']


@pytest.mark.parametrize('field',['recipient','shipping','mapping','certificate_url','product'])
def test_business_changes_are_not_treated_as_psd_upgrades(scenario,field):
    _,fresh,*_=scenario;fresh[field]={'changed':True}
    assert not recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1') and not scenario[-1]


@pytest.mark.parametrize('field',['file_id','product_gid'])
def test_a_different_source_file_or_product_remains_blocked(scenario,field):
    _,fresh,*_=scenario;fresh['identity']['source'][field]='changed'
    assert not recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1') and not scenario[-1]


@pytest.mark.parametrize('case',['fresh','started','verified','active','browser','write_intent','submission','api_artwork','signin','hidden','bad_fingerprint'])
def test_active_or_reserved_work_cannot_be_retired(scenario,case):
    value,*_=scenario
    if case=='fresh':value['product_browser']['permitted_at']=prep.now()
    if case=='started':value['product_browser']['started']=False
    if case=='verified':value['product_browser']['verified']=True
    if case=='active':value['status']='Selecting product'
    if case in ('browser','write_intent','submission','api_artwork'):value[case]={'reserved':True}
    if case=='signin':value['signin_wait']={'state':'waiting'}
    if case=='hidden':value['hidden']=True
    if case=='bad_fingerprint':value['fingerprint']='changed'
    assert not recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1') and not scenario[-1]


def test_live_execution_lease_prevents_retirement(scenario,monkeypatch):
    scenario[0]['product_browser']['lease_required']=True
    monkeypatch.setattr('orders_execution.read',lambda *a:{'live':True})
    monkeypatch.setattr('orders_execution.alive',lambda *a:True)
    assert not recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1') and not scenario[-1]


@pytest.mark.parametrize('case',['artwork','charged','shipped','production','wrong_sku','wrong_frame','quantity','recipient','currency'])
def test_actual_supplier_changes_do_not_get_hidden_by_owner_reset(scenario,case):
    _,_,supplier,_,saved=scenario
    if case=='artwork':supplier['items'][0]['assets']=[{'printArea':'default','url':'https://fixture.invalid/unknown.jpg'}]
    if case=='charged':supplier['charges']=[{'paid':True}]
    if case=='shipped':supplier['shipments']=[{'shipped':True}]
    if case=='production':supplier['status']='in_production'
    if case=='wrong_sku':supplier['items'][0]['sku']='WRONG'
    if case=='wrong_frame':supplier['items'][0]['attributes']['color']='white'
    if case=='quantity':supplier['items'][0]['quantity']=2
    if case=='recipient':supplier['recipient']={'name':'Changed'}
    if case=='currency':
        scenario[0]['product_browser']['before']['items'][1].update(
            unitPrice={'amount':'1','currency':'USD'},lineTotal={'amount':'1','currency':'USD'})
    try:assert recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1') is False
    except ValueError:pass
    assert not saved and scenario[0].get('product_browser')


def test_unverified_sibling_changes_stop_reset(scenario,monkeypatch):
    def fail(*args):raise ValueError('Changed sibling artwork has not passed its own Save verification.')
    monkeypatch.setattr(browser,'verified_sibling_progress',fail)
    with pytest.raises(ValueError,match='sibling artwork'):recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1')
    assert not scenario[-1]


def test_source_and_supplier_are_rechecked_after_slow_sibling_proofs(scenario,monkeypatch):
    monkeypatch.setattr(prep,'resolve',lambda aid:{'changed':'during readback'})
    assert not recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1') and not scenario[-1]
    monkeypatch.setattr(prep,'resolve',lambda aid:deepcopy(scenario[1]))
    changed=deepcopy(scenario[2]);changed['shippingMethod']='Changed'
    scenario[3].order.side_effect=[deepcopy(scenario[2]),changed]
    assert not recovery.retire_for_reset({'id':'owner'},'prodigi_prepare:1') and not scenario[-1]
