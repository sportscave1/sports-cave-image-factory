from copy import deepcopy
import pytest
import requests
import prodigi_preparation as prep
import prodigi_browser as browser
import prodigi_recipient_recovery as recovery
from test_prodigi_dashboard_qa import fixture
from test_prodigi_preparation import store
from test_auto_editions_jobs import database
from test_prodigi_order_group import pair


@pytest.fixture
def incident(store,monkeypatch):
    monkeypatch.setattr(requests.sessions.Session,'request',lambda *a,**k:pytest.fail('Live network forbidden'))
    value,fresh,provider,_=fixture()
    fresh['recipient']=prep.shopify_recipient({'shipping_address':dict(name='Synthetic Customer',address1='1 Fixture Road',
        address2='Unit 4',company='Fixture Company',city='Fixture',province='Texas',province_code='TX',zip='70000',country_code='US')},'123')
    provider.data['recipient']=deepcopy(fresh['recipient'])
    value['browser']['started']=True
    old=deepcopy(fresh);old['recipient']=recovery.legacy_recipient(fresh)
    value.update(snapshot=old,fingerprint=prep.digest(old),status='Needs QA',
        write_intent=True,
        dashboard_qa=dict(item_only=True,started=False,verified=False),checks=dict(customer_address=False,final_check=False))
    monkeypatch.setattr(browser,'context',lambda _:(provider,lambda _:deepcopy(fresh),None,False))
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    with store() as c,c.cursor() as q:prep.save(q,value)
    return value,fresh,provider


def test_full_apartment_and_company_recovery_requeues_qa_without_supplier_writes(incident):
    value,fresh,provider=incident
    assert recovery.recover({'id':'owner'})==1
    saved=prep.read(1)
    assert saved['snapshot']==fresh and saved['fingerprint']==prep.digest(fresh)
    assert saved['browser']==value['browser'] and saved['url_hash']==value['url_hash']
    assert saved['write_intent'] is True # A consumed Save can never be repeated.
    assert saved['status']=='Awaiting dashboard QA' and not saved.get('dashboard_qa')
    assert saved['history'][-1]['previous_snapshot_hash']==value['fingerprint']
    assert recovery.recover({'id':'owner'})==0 and not provider.writes


@pytest.mark.parametrize('change',['source','unit','name','fingerprint','supplier_address','supplier_artwork','submission','intent','uncertain_save','binding','active_lease'])
def test_legacy_projection_repair_cannot_accept_other_changes(incident,store,change):
    value,fresh,provider=incident
    if change=='source':fresh['output']['sha256']='f'*64
    if change=='unit':fresh['recipient']['shopify_line2']['address2']='Unit 9';fresh['recipient']['address']['line2']='Unit 9, Fixture Company'
    if change=='name':fresh['recipient']['name']='Other Synthetic Customer'
    if change=='fingerprint':value['fingerprint']='f'*64
    if change=='supplier_address':provider.data['recipient']['address']['line1']='Other destination'
    if change=='supplier_artwork':provider.data['items'][0]['assets'][0]['url']='https://fixture/other'
    if change=='submission':value['submission']={'confirmed':True}
    if change=='intent':value['write_intent']={'started':True}
    if change=='uncertain_save':value['browser']['verified']=False
    if change=='binding':value['consolidation_binding']={'snapshot_hash':value['fingerprint']}
    if change=='active_lease':
        from orders_execution import POLICY
        from datetime import datetime,timezone,timedelta
        value['browser'].update(token_hash='claim',lease_required=True)
        lease=dict(policy=POLICY,claim='claim',lease_until=(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat())
        import json
        with store() as c,c.cursor() as q:
            q.execute("INSERT INTO app_settings(key,value) VALUES('orders_execution:1:artwork',%s::jsonb)",(json.dumps(lease),))
    with store() as c,c.cursor() as q:prep.save(q,value)
    assert not recovery.recover_one('prodigi_prepare:1')
    saved=prep.read(1)
    assert saved['snapshot']==value['snapshot'] and saved['status']=='Needs QA' and not provider.writes


@pytest.mark.parametrize('apartment,company,expected',[('Unit 4','Fixture Company','Unit 4, Fixture Company'),('','Fixture Company','Fixture Company'),('Unit 4','','Unit 4'),('','','')])
def test_shopify_line2_keeps_all_source_components(apartment,company,expected):
    recipient=prep.shopify_recipient({'shipping_address':dict(name='Fixture',address1='1 Road',address2=apartment,company=company,
        city='Town',province='Texas',zip='70000',country_code='US')},'123')
    assert (recipient['address']['line2'] or '')==expected
    from prodigi_qa import address_matches
    assert address_matches(recipient,deepcopy(recipient))
    wrong=deepcopy(recipient);wrong['address']['line2']='Unit 99'
    assert not address_matches(recipient,wrong)


@pytest.fixture
def recovering_group(pair,monkeypatch):
    import prodigi_dashboard_qa as qa
    a,b,p,_=pair
    recipient=prep.shopify_recipient({'shipping_address':dict(name='Synthetic Customer',address1='1 Fixture Road',
        address2='Unit 4',company='Fixture Company',city='Fixture',province='Victoria',province_code='VIC',zip='3000',country_code='AU')},'123')
    sources={}
    for value in (a,b):
        value['snapshot']['recipient']=deepcopy(recipient)
        value['fingerprint']=prep.digest(value['snapshot'])
        sources[value['allocation_id']]=deepcopy(value['snapshot'])
        value.pop('dashboard_qa',None)
    p.data['recipient']=deepcopy(recipient)
    a['snapshot']['recipient']=recovery.legacy_recipient(a['snapshot']);a['fingerprint']=prep.digest(a['snapshot'])
    a.update(status=browser.WAITING,browser={'started':False},write_intent=False)
    b.update(status='Needs review',message=recovery.SOURCE_WAIT,write_intent=True,
        last_failure={'stage':'dashboard_qa','message':recovery.SOURCE_WAIT},
        history=[{'event':'shopify_company_line2_recovered'}])
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    monkeypatch.setattr(prep,'resolve',lambda aid:deepcopy(sources[aid]))
    monkeypatch.setattr(browser,'context',lambda _:(p,prep.resolve,None,False))
    monkeypatch.setattr(qa,'identity_proof',lambda _:True)
    with prep.connect() as c,c.cursor() as q:
        for value in (a,b):prep.save(q,value)
    return a,b,p,sources


@pytest.mark.parametrize('tracking',[False,True])
def test_unready_legacy_sibling_does_not_fail_recovered_item_qa(recovering_group,monkeypatch,tracking):
    import prodigi_dashboard_qa as qa
    a,b,p,_=recovering_group
    if tracking:
        original=p.order
        def tracked(oid):
            value=prep.read(2);value['supplier_sync']={'next_at':'2099-01-01T00:00:00+00:00'}
            with prep.connect() as c,c.cursor() as q:prep.save(q,value)
            return original(oid)
        monkeypatch.setattr(p,'order',tracked)
    assert recovery.recover_qa_admission({'id':'owner'})==1
    if tracking:
        monkeypatch.setattr(p,'order',original)
        assert prep.read(2)['supplier_sync']['next_at']=='2099-01-01T00:00:00+00:00'
    saved=prep.read(2)
    assert saved['status']==qa.WAITING and saved['write_intent'] is True
    assert saved['browser']==b['browser'] and not saved.get('last_failure')
    plan=qa.claim(exact_item_supported=True,batch_supported=True,sequential_supported=True,item_qa_supported=True)
    assert plan['key']=='prodigi_prepare:2' and plan['item_only'] is True
    evidence=dict(item_id='89',sku=plan['sku'],colour=plan['colour'],quality='Excellent')
    assert qa.finish(plan['key'],plan['token'],evidence)['status']=='Waiting for order'
    assert prep.read(2)['checks']['customer_address'] is True
    assert not prep.read(2)['checks']['final_check'] and not p.writes and not p.submits


@pytest.mark.parametrize('change',['source','asset','submission','no_history','other_error','unverified','recovered','active_lease'])
def test_recovery_of_qa_admission_race_preserves_real_failures(recovering_group,change):
    a,b,p,sources=recovering_group
    if change=='source':sources[2]['output']['sha256']='f'*64
    if change=='asset':p.data['items'][1]['assets'][0]['url']='https://fixture/changed'
    if change=='submission':b['submission']={'confirmed':True}
    if change=='no_history':b['history']=[]
    if change=='other_error':b['message']='Actual supplier failure'
    if change=='unverified':b['browser']['verified']=False
    if change=='recovered':b['recipient_qa_admission_recovered']=True
    if change=='active_lease':
        from orders_execution import POLICY
        from datetime import datetime,timezone,timedelta
        import json
        b['browser']['token_hash']='claim'
        lease=dict(policy=POLICY,claim='claim',lease_until=(datetime.now(timezone.utc)+timedelta(minutes=2)).isoformat())
        with prep.connect() as c,c.cursor() as q:q.execute("INSERT INTO app_settings(key,value) VALUES('orders_execution:2:artwork',%s::jsonb)",(json.dumps(lease),))
    with prep.connect() as c,c.cursor() as q:prep.save(q,b)
    try:result=recovery.recover_one_qa_admission('prodigi_prepare:2')
    except ValueError:result=False
    assert not result and prep.read(2)['status']=='Needs review'
    assert not p.writes and not p.submits
