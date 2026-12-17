from copy import deepcopy
from types import SimpleNamespace
import json
import pytest
import requests
import prodigi_preparation as prep
import prodigi_product_browser as product
import prodigi_browser as browser
from test_prodigi_preparation import store, Provider, snapshot, value
from test_auto_editions_jobs import database

KEY='prodigi_prepare:1'

@pytest.fixture
def blank(store,monkeypatch):
    monkeypatch.setattr(requests.sessions.Session,'request',lambda *a,**k:pytest.fail('Live network forbidden'))
    monkeypatch.setattr(prep,'connect',store)
    provider=Provider();provider.mode='live'
    provider.data['items'][0].update(sku=None,attributes={})
    v=value();v.update(status=product.WAITING,browser_requested=True)
    with store() as c,c.cursor() as q:prep.save(q,v)
    monkeypatch.setattr(browser,'context',lambda _: (provider,lambda _:snapshot(),None,False))
    return provider

def saved():return prep.read(1)

@pytest.mark.parametrize('case',['late','never','wrong_frame','changed_peer','stale','already_saved'])
def test_leased_post_click_readback_waits_only_for_the_same_blank(blank,monkeypatch,case):
    # Both products have the same SKU and colour. Only the intended ID counts.
    blank.data['items'].append(dict(id='89',merchantReference='457',sku='GLOBAL-CFP-A2',
        quantity=1,attributes={'color':'natural'},assets=[]))
    plan=product.claim()
    product.permit(plan['key'],plan['token'],plan['sha256'])
    v=saved()
    v['product_browser']['lease_required']=True
    with prep.connect() as c,c.cursor() as q:prep.save(q,v)
    waits=[]
    def selected():
        blank.data['items'][0].update(sku=plan['sku'],attributes={'color':'black' if case=='wrong_frame' else 'natural'})
    if case=='already_saved':selected()
    def settle(seconds):
        waits.append(seconds)
        if case=='never' or case=='late' and len(waits)==1:return
        if case=='changed_peer':blank.data['items'][1]['quantity']=2
        if case=='stale':
            changed=saved();changed['status']='Needs review';changed['message']='Changed by owner'
            with prep.connect() as c,c.cursor() as q:prep.save(q,changed)
        selected()
    monkeypatch.setattr(product,'time',SimpleNamespace(sleep=settle))
    product.finish(plan['key'],plan['token'],'product-readback',error='The expected Prodigi control did not finish loading.')
    current=saved()
    assert waits==([] if case=='already_saved' else [2,5] if case in ('late','never') else [2])
    assert bool(current['product_browser'].get('verified'))==(case in ('late','already_saved'))
    if case=='stale':assert current['message']=='Changed by owner'
    assert current['product_browser']['started'] and not blank.writes
    assert not current.get('submission') and not current.get('browser') and product.claim() is None


def test_blank_product_is_queued_before_artwork(blank):
    v=value();v['browser_requested']=True
    result=prep.run(v,blank,lambda _:snapshot(),lambda _:pytest.fail('No artwork before product'),lambda _:None)
    assert result['status']==product.WAITING and not blank.writes

def test_permitted_selection_continues_once_to_normal_artwork(blank):
    plan=product.claim();assert plan['sku']=='GLOBAL-CFP-A2' and plan['colour']=='Natural'
    assert product.claim() is None
    with pytest.raises(PermissionError):product.permit(plan['key'],'wrong',plan['sha256'])
    assert product.permit(plan['key'],plan['token'],plan['sha256'])=={'permitted':True}
    with pytest.raises(ValueError):product.permit(plan['key'],plan['token'],plan['sha256'])
    blank.data['items'][0].update(sku=plan['sku'],attributes={'color':'natural'},unitPrice={'amount':'1'})
    assert product.finish(plan['key'],plan['token'])['status']==browser.WAITING
    assert saved()['product_browser']['verified']
    v=saved()
    prep.run(v,blank,lambda _:snapshot(),lambda _:pytest.fail('No API artwork writes'),lambda _:None)
    assert v['status']=='Awaiting browser upload' and not blank.writes
    assert product.finish(plan['key'],plan['token'])['status']==browser.WAITING # persisted stage remains one-time

def test_verified_empty_product_handoff_can_clear_only_its_worker_editor(blank,monkeypatch):
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','true')
    p=product.claim();product.permit(p['key'],p['token'],p['sha256'])
    blank.data['items'][0].update(sku=p['sku'],attributes={'color':'natural'})
    product.finish(p['key'],p['token'])
    monkeypatch.setattr(browser,'context',lambda _: (blank,lambda _:snapshot(),lambda _:('https://fixture.invalid/art','fixture'),False))
    plan=browser.claim(exact_item_supported=True)
    assert plan['selected_empty_product'] is True and plan['item_id']=='88'
    assert saved()['browser']['started'] is False and not blank.writes
    assert browser.permit(KEY,plan['token'],plan['sha256'])=={'permitted':True}

@pytest.mark.parametrize('changed',['none','assets','address','started','submission','different_error'])
def test_known_auto_editor_recovery_rechecks_before_retrying(blank,monkeypatch,changed):
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','true')
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    p=product.claim();product.permit(p['key'],p['token'],p['sha256'])
    blank.data['items'][0].update(sku=p['sku'],attributes={'color':'natural'})
    product.finish(p['key'],p['token'])
    monkeypatch.setattr(browser,'context',lambda _: (blank,lambda _:snapshot(),lambda _:('https://fixture.invalid/art','fixture'),False))
    plan=browser.claim(exact_item_supported=True)
    assert browser.finish(KEY,plan['token'],'page',error='An existing editor requires manual review.')['status']=='Needs review'
    v=saved()
    if changed=='assets':blank.data['items'][0]['assets']=[{'url':'https://fixture.invalid/new','printArea':'default'}]
    if changed=='address':blank.data['recipient']={'name':'Different destination'}
    if changed=='started':v['browser']['started']=True
    if changed=='submission':v['submission']={'status':'submitted'}
    if changed=='different_error':v['browser']['client_error']='A different error'
    if changed in ('started','submission','different_error'):
        with prep.connect() as c,c.cursor() as q:prep.save(q,v)
    assert browser.recover_selected_empty_editors({'id':'fixture'})==(1 if changed=='none' else 0)
    assert saved()['status']==(browser.WAITING if changed=='none' else 'Needs review')
    assert not blank.writes

@pytest.mark.parametrize('change',[
    lambda o:o.update(status='in_production'),lambda o:o.update(charges=[{'amount':1}]),
    lambda o:o['items'][0].update(sku='GLOBAL-CFP-A1'),
    lambda o:o['items'][0].update(quantity=2),
    lambda o:o['items'][0].update(assets=[{'url':'https://fixture.invalid/art','printArea':'default'}]),
])
def test_unsafe_claims_do_not_issue_browser_plan(blank,change):
    change(blank.data)
    assert product.claim() is None
    assert saved()['status']=='Needs review' and not blank.writes


@pytest.mark.parametrize('state',['paused','on_hold'])
def test_editable_unpaid_hold_keeps_exact_single_use_product_selection_guards(blank,state):
    blank.data.update(status=state,allowedActions=['update','resume'])
    plan=product.claim()
    assert plan['order_id']=='99' and plan['item_id']=='88' and plan['sku']=='GLOBAL-CFP-A2'
    assert product.permit(plan['key'],plan['token'],plan['sha256'])=={'permitted':True}
    with pytest.raises(ValueError):product.permit(plan['key'],plan['token'],plan['sha256'])
    blank.data['items'][0].update(sku=plan['sku'],attributes={'color':'natural'})
    assert product.finish(plan['key'],plan['token'])['status']==browser.WAITING
    assert saved()['product_browser']['verified'] and blank.data['status']==state and not blank.writes

def test_concurrent_customer_or_item_change_blocks_permit(blank):
    p=product.claim();blank.data['recipient']={'name':'Changed'}
    with pytest.raises(ValueError,match='changed'):product.permit(p['key'],p['token'],p['sha256'])
    assert not saved()['product_browser']['started']

@pytest.mark.parametrize('change',[
    lambda o:o['items'][0].update(sku='GLOBAL-CFP-A2-BACKLOADER'),
    lambda o:o['items'][0].update(attributes={'color':'black'}),
    lambda o:o.update(shippingMethod='Express'),
    lambda o:o.update(recipient={'name':'Changed'}),
])
def test_readback_never_accepts_wrong_product_frame_or_business(blank,change):
    p=product.claim();product.permit(p['key'],p['token'],p['sha256'])
    blank.data['items'][0].update(sku=p['sku'],attributes={'color':'natural'})
    change(blank.data)
    assert product.finish(p['key'],p['token'])['status']=='Needs review'
    assert not saved()['product_browser'].get('verified') and not blank.writes

def test_uncertain_selection_is_not_repeated_and_can_be_read_back(blank,monkeypatch):
    p=product.claim();product.permit(p['key'],p['token'],p['sha256'])
    assert product.finish(p['key'],p['token'])['status']=='Needs review'
    assert product.claim() is None
    blank.data['items'][0].update(sku=p['sku'],attributes={'color':'natural'})
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    assert product.recheck({'id':'fixture'},KEY)['status']==browser.WAITING
    assert saved()['product_browser']['verified'] and not blank.writes

def test_preselect_client_error_is_preserved_without_overriding_supplier_truth(blank):
    p=product.claim();product.permit(p['key'],p['token'],p['sha256'])
    assert product.finish(p['key'],p['token'],'product-select',error='Catalogue card unavailable after permit')['status']=='Needs review'
    receipt=saved()['product_browser']
    assert receipt['client_stage']=='product-select' and receipt['client_error']=='Catalogue card unavailable after permit'
    assert 'Companion: Catalogue card unavailable after permit' in saved()['message']
    assert product.claim() is None and not receipt.get('verified') and not blank.writes

@pytest.mark.parametrize('case',['expired','young','changed','ordinary','after_click'])
def test_only_owner_reset_can_retire_an_expired_unchanged_preclick_blank(blank,monkeypatch,case):
    p=product.claim();product.permit(p['key'],p['token'],p['sha256'])
    product.finish(p['key'],p['token'],'product-select' if case!='after_click' else 'product-readback')
    v=saved()
    if case!='young':v['product_browser']['permitted_at']='2020-01-01T00:00:00+00:00'
    with prep.connect() as c,c.cursor() as q:prep.save(q,v)
    if case=='changed':blank.data['recipient']={'name':'Changed'}
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    try:product.recheck({'id':'fixture'},KEY,allow_expired_blank=case!='ordinary')
    except ValueError:
        assert case=='changed'
    assert ('product_browser' not in saved())==(case=='expired')
    assert not blank.writes

def test_owner_full_reset_requeues_the_proven_expired_blank_without_a_supplier_write(blank,monkeypatch):
    import prodigi_reset
    p=product.claim();product.permit(p['key'],p['token'],p['sha256']);product.finish(p['key'],p['token'],'product-select')
    v=saved();v['product_browser']['permitted_at']='2020-01-01T00:00:00+00:00'
    with prep.connect() as c,c.cursor() as q:prep.save(q,v)
    monkeypatch.setattr(prep,'require_user',lambda _:None);monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(prep,'preparation_snapshot',lambda *_:(snapshot(),False))
    monkeypatch.setattr(prep,'Client',lambda:blank)
    result=prodigi_reset.reset_order({'id':'fixture'},1)
    assert result['status']=='Queued' and result['reset_generation'] and not result.get('product_browser')
    assert not blank.writes and not blank.data['items'][0]['sku']
import os_pages

@pytest.mark.parametrize('reference',os_pages.PRODIGI_REFERENCE_MAPPINGS)
def test_all_16_original_mappings_select_and_verify(blank,reference,monkeypatch):
    snap=snapshot()
    snap['mapping']=os_pages.prodigi_mapping_for_variant(reference['sports_cave_variant'])
    v=value();v.update(snapshot=snap,fingerprint=prep.digest(snap),status=product.WAITING,browser_requested=True)
    with prep.connect() as c,c.cursor() as q:prep.save(q,v)
    monkeypatch.setattr(browser,'context',lambda _: (blank,lambda _:deepcopy(snap),None,False))
    plan=product.claim()
    assert plan['sku']==reference['prodigi_code']
    assert plan['colour']==('' if reference['sports_cave_frame']=='Unframed' else reference['prodigi_frame_colour'])
    product.permit(plan['key'],plan['token'],plan['sha256'])
    blank.data['items'][0].update(sku=plan['sku'],attributes={'color':plan['colour'].lower()} if plan['colour'] else {})
    assert product.finish(plan['key'],plan['token'])['status']==browser.WAITING
    assert saved()['product_browser']['verified']
def test_multiple_blank_items_are_targeted_by_id_and_serialised(blank):
    blank.data['items'].append(dict(id='89',merchantReference='other-line',sku=None,quantity=1,assets=[]))
    p=product.claim();assert p['item_id']=='88'
    v=value();v.update(allocation_id=2,item_id='89',status=product.WAITING,browser_requested=True)
    v['snapshot']['identity']['line_id']='other-line';v['fingerprint']=prep.digest(v['snapshot'])
    with prep.connect() as c,c.cursor() as q:prep.save(q,v)
    assert product.claim() is None
    product.permit(p['key'],p['token'],p['sha256'])
    blank.data['items'][0].update(sku=p['sku'],attributes={'color':'natural'})
    assert product.finish(p['key'],p['token'])['status']==browser.WAITING
    assert blank.data['items'][1]['sku'] is None


@pytest.mark.parametrize('case',['late_correct','changed_address','changed_asset','wrong_colour','charged','cooldown','previously_exhausted'])
def test_automatic_product_readback_never_repeats_select_and_requires_full_proof(blank,monkeypatch,case):
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    plan=product.claim();product.permit(plan['key'],plan['token'],plan['sha256'])
    assert product.finish(plan['key'],plan['token'],'product-readback',error='The expected Prodigi control did not finish loading.')['status']=='Needs review'
    blank.data['items'][0].update(sku=plan['sku'],attributes={'color':'natural'})
    if case=='changed_address':blank.data['recipient']={'name':'Synthetic changed recipient'}
    if case=='changed_asset':blank.data['items'][0]['assets']=[{'url':'https://fixture.invalid/new','printArea':'default'}]
    if case=='wrong_colour':blank.data['items'][0]['attributes']={'color':'black'}
    if case=='charged':blank.data['charges']=[{'id':'synthetic-paid'}]
    if case in ('cooldown','previously_exhausted'):
        v=saved();v.update(product_readback_recoveries=2,product_readback_recovery_policy=product.READBACK_POLICY)
        if case=='cooldown':v['product_readback_retry_at']='2999-01-01T00:00:00+00:00'
        with prep.connect() as c,c.cursor() as q:prep.save(q,v)
    assert product.recover_readbacks({'id':'fixture'})==(1 if case in ('late_correct','previously_exhausted') else 0)
    assert bool(saved()['product_browser'].get('verified'))==(case in ('late_correct','previously_exhausted'))
    assert not blank.writes and product.claim() is None


@pytest.mark.parametrize('stage',['product','product-search'])
@pytest.mark.parametrize('late_save',[False,True])
def test_interrupted_selection_reconciles_without_second_click(blank,monkeypatch,stage,late_save):
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    plan=product.claim()
    product.permit(plan['key'],plan['token'],plan['sha256'])
    product.finish(plan['key'],plan['token'],stage,error='The supplier browser response was interrupted. Verify the saved order before continuing.')
    if late_save:
        blank.data['items'][0].update(sku=plan['sku'],attributes={'color':'natural'})
    assert product.recover_readbacks({'id':'fixture'})==int(late_save)
    assert saved()['product_browser']['interrupted_stage']==stage
    if late_save:assert 'last_failure' not in saved()
    assert saved()['status']==(browser.WAITING if late_save else 'Needs review')
    assert product.claim() is None and not blank.writes


@pytest.mark.parametrize('case',['unchanged','sibling','live','wrong_stage','wrong_token','late_save','changed_before_permit'])
def test_confirmed_group_blank_requires_expired_post_click_and_two_matching_reads(blank,monkeypatch,case):
    from datetime import datetime,timezone,timedelta
    import orders_execution
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    sibling=dict(id='89',merchantReference='other',sku='GLOBAL-CFP-A2',quantity=1,
        assets=[dict(url='https://fixture/saved',printArea='default')])
    blank.data['items'].append(sibling)
    plan=product.claim()
    product.permit(plan['key'],plan['token'],plan['sha256'])
    if case=='changed_before_permit':
        product.finish(plan['key'],plan['token'],'product-readback',error='The expected Prodigi control did not finish loading.')
    else:
        product.finish(plan['key'],plan['token'],'product',error='The supplier browser response was interrupted. Verify the saved order before continuing.')
    now=datetime.now(timezone.utc)
    def ago(seconds):return (now-timedelta(seconds=seconds)).isoformat()
    def persist(v):
        with prep.connect() as c,c.cursor() as q:prep.save(q,v)
    v=saved()
    receipt=v['product_browser']
    receipt.update(lease_required=True,permitted_at=ago(1300))
    persist(v)
    lease=dict(policy=orders_execution.POLICY,kind='product',claim=receipt['token_hash'],
        stage='product-readback',seen_at=ago(300),lease_until=ago(210))
    monkeypatch.setattr(orders_execution,'read',lambda *_:lease)
    assert not product._recover_readback(KEY)
    v=saved()
    v['product_browser']['empty_read']['at']=ago(40)
    v.pop('product_readback_retry_at')
    persist(v)
    if case=='sibling':sibling['quantity']=2
    if case=='live':lease['lease_until']=ago(-60)
    if case=='wrong_stage':lease['stage']='product-select'
    if case=='wrong_token':lease['claim']='wrong'
    if case=='late_save':blank.data['items'][0].update(sku=plan['sku'],attributes={'color':'natural'})
    recovered=product._recover_readback(KEY)
    if case=='late_save':
        assert recovered and saved()['status']==browser.WAITING and product.claim() is None
    elif case in ('unchanged','changed_before_permit'):
        assert recovered and saved()['status']==product.WAITING
        fresh=product.claim()
        assert fresh['token']!=plan['token']
        with pytest.raises(PermissionError):product.permit(plan['key'],plan['token'],plan['sha256'])
        if case=='changed_before_permit':
            sibling['quantity']=2
            with pytest.raises(ValueError):product.permit(fresh['key'],fresh['token'],fresh['sha256'])
        else:
            assert product.permit(fresh['key'],fresh['token'],fresh['sha256'])['permitted']
            assert product.claim() is None
    else:
        assert not recovered and saved()['status']=='Needs review' and product.claim() is None
    assert not blank.writes


def test_product_readback_diagnostics_store_paths_without_values(blank):
    p=product.claim();product.permit(p['key'],p['token'],p['sha256'])
    blank.data['items'][0].update(sku=p['sku'],attributes={'color':'natural'})
    blank.data['recipient']={'name':'Never store this value in diagnostic paths'}
    product.finish(p['key'],p['token'],'product-readback')
    paths=saved()['product_browser']['readback_changed_fields']
    assert any(p.startswith('recipient') for p in paths)
    assert 'Never store' not in str(paths)


def test_changed_field_diagnostics_preserve_null_key_presence():
    assert product.changed_fields({},dict(unexpected=None))==['unexpected']
    assert product.changed_fields(dict(unexpected=None),{})==['unexpected']


@pytest.mark.parametrize('case',['prices','currency','quantity','sku','artwork','address','paid'])
def test_post_selection_allows_only_sibling_price_amount_recalculation(blank,case):
    sibling=dict(id='89',merchantReference='sibling-fixture',sku='GLOBAL-CFP-A2',quantity=1,
                 attributes={'color':'black'},assets=[dict(url='https://fixture/saved',printArea='default')],
                 unitPrice=dict(amount='52.94',currency='AUD'),lineTotal=dict(amount='52.94',currency='AUD'))
    blank.data['items'].append(sibling)
    p=product.claim();product.permit(p['key'],p['token'],p['sha256'])
    blank.data['items'][0].update(sku=p['sku'],attributes={'color':'natural'})
    sibling['unitPrice']['amount']='45.00';sibling['lineTotal']['amount']='45.00'
    if case=='currency':sibling['unitPrice']['currency']='USD'
    if case=='quantity':sibling['quantity']=2
    if case=='sku':sibling['sku']='GLOBAL-CFP-A1'
    if case=='artwork':sibling['assets'][0]['url']='https://fixture/wrong'
    if case=='address':blank.data['recipient']={'name':'Changed synthetic recipient'}
    if case=='paid':blank.data['charges']=[{'id':'fixture-paid'}]
    result=product.finish(p['key'],p['token'],'product-readback')
    assert result['status']==(browser.WAITING if case=='prices' else 'Needs review')
    assert bool(saved()['product_browser'].get('verified'))==(case=='prices')
    assert not blank.writes
    if case=='prices':
        receipt=saved()['product_browser']
        assert receipt['readback_changed_fields']==[]
        assert set(receipt['readback_repriced_fields'])=={'items[1].unitPrice.amount','items[1].lineTotal.amount'}


def test_price_changes_before_select_still_reject_the_permit(blank):
    blank.data['items'].append(dict(id='89',merchantReference='sibling',sku='GLOBAL-CFP-A2',quantity=1,
        assets=[],unitPrice=dict(amount='52.94',currency='AUD')))
    p=product.claim();blank.data['items'][1]['unitPrice']['amount']='45.00'
    with pytest.raises(ValueError,match='changed'):product.permit(p['key'],p['token'],p['sha256'])
    assert saved()['product_browser']['started'] is False and not blank.writes
