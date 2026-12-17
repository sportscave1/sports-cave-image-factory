"""Isolated existing-order flows, with no real supplier connection."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

import prodigi_draft_worker as worker
import prodigi_draft_split as split
import prodigi_units as units
import prodigi_preparation as prep
import prodigi_browser as browser
from test_auto_editions_jobs import database
from test_prodigi_preparation import store, offline, value, order
from test_prodigi_units import grouped, job
from test_prodigi_api_artwork import ASSET, URL


def draft_fields():
    return dict(statusHistory=[dict(status='draft')],allowedActions=['update','submit'],
                shippingMethod='Standard',branding=dict(
                    packingSlipColor=dict(url='https://example.org/slip'),
                    stickerExteriorRound=dict(url='https://example.org/logo')))


def quote(method,url,**kwargs):
    assert method=='POST' and url=='https://api.prodigi.com/v5/quotes/order'
    assert kwargs['allow_redirects'] is False
    assert all(i['catalogueVariantId']=='GLOBAL-CFP-A2' for i in kwargs['json']['items'])
    return SimpleNamespace(status_code=200,json=lambda:dict(data=dict(shippingOptions=[
        dict(method='Budget',cost=dict(amount='10.00',currency='USD')),
        dict(method='Standard',cost=dict(amount='10.00',currency='USD')),
        dict(method='Express',cost=dict(amount='20.00',currency='USD'))])))


@pytest.fixture
def ready(monkeypatch):
    client=SimpleNamespace(key='synthetic',transport=SimpleNamespace(request=quote))
    o=order()
    o.update(**draft_fields(),recipient=dict(name='Synthetic Test',address=dict(
        line1='1 Test',countryCode='AU',townOrCity='Sydney',postalOrZipCode='2000')))
    v=value()
    v['snapshot']['recipient']=deepcopy(o['recipient'])
    v['fingerprint']=prep.digest(v['snapshot'])
    v.update(api_artwork=dict(target_assets=[],asset_id=ASSET))
    item=o['items'][0]
    item.update(assets=[dict(url=URL,printArea='default',status='NotYetDownloaded')],sizing='fitPrintArea')
    worker.artwork.finish(v,o,item,v['snapshot'],lambda v:None)
    monkeypatch.setattr(worker.qa,'identity_proof',lambda s:True)
    monkeypatch.setattr(worker.artwork,'quality_matches',lambda v,s:True)
    return client,o,v


@pytest.mark.parametrize('count',[1,2])
def test_read_only_qa_group(ready,count):
    client,o,v=ready
    group=[v]
    if count==2:
        u=deepcopy(v)
        u.update(allocation_id=2,item_id='89')
        u['snapshot']['allocation_id']=2
        u['snapshot']['identity']['line_id']='457'
        u['snapshot']['output']['sha256']='b'*64
        u['fingerprint']=prep.digest(u['snapshot'])
        group.append(u)
        o['items'].append(dict(deepcopy(o['items'][0]),id='89',merchantReference='457'))
        o['items'][1]['assets'][0]['url']=URL+'2'
        u['url_hash']=prep.digest(URL+'2')
    checked=worker.evaluate_group(group,o,client,lambda aid:group[aid-1]['snapshot'])
    assert all(u['dashboard_qa']['verified'] and all(u['qa']['checks'].values()) for u in checked)
    assert all(u['status']==worker.qa.WAITING for u in group)


@pytest.mark.parametrize('change',[
    lambda o,v:o.update(status='on_hold'),
    lambda o,v:o['statusHistory'].append(dict(status='on_hold')),
    lambda o,v:o.update(branding={}),
    lambda o,v:o['recipient']['address'].update(countryCode='US'),
    lambda o,v:o.update(shippingMethod='Express'),
    lambda o,v:o['items'][0].update(quantity=2),
    lambda o,v:o['items'][0]['assets'][0].update(url='wrong'),
    lambda o,v:v['api_artwork'].update(target_assets=[dict(url='old')]),
    lambda o,v:v.update(submission=dict(attempted_at='earlier')),
])
def test_unsafe_never_passes(ready,change):
    client,o,v=ready
    change(o,v)
    with pytest.raises(ValueError):
        worker.evaluate_group([v],o,client,lambda aid:v['snapshot'])
    assert 'dashboard_qa' not in v


def test_off_by_default(monkeypatch):
    monkeypatch.delenv(worker.ENV,raising=False)
    assert not worker.configuration()
    assert not worker.kick()


@pytest.mark.parametrize('lost',[False,True])
def test_split_same_draft_once(grouped,monkeypatch,lost):
    store,p,sources=grouped
    p.data.update(**draft_fields())
    auth=dict(numbered_guard_since='2026-01-01T00:00:00Z')
    monkeypatch.setattr(worker,'configuration',lambda:auth)
    monkeypatch.setattr(split,'configuration',lambda:auth)
    monkeypatch.setattr('prodigi_release_guard.allocations',lambda *args:None)
    monkeypatch.setattr('prodigi_release_guard.scope',lambda *args:True)
    monkeypatch.setattr('prodigi_initial_artwork.current_permission',lambda *args:True)
    monkeypatch.setattr(worker.qa,'identity_proof',lambda s:True)
    monkeypatch.setattr(split.api,'verify_asset',lambda *args:True)
    monkeypatch.setattr(split.api,'verify_saved',lambda p,i,r,s:i['assets'][0]['url']==URL)
    monkeypatch.setattr('prodigi_artwork.issue',lambda s:'https://example.org/test')
    monkeypatch.setattr(split.api.Adapter,'ingest',lambda self,url,name:dict(id=ASSET,name=name))
    p.assets=lambda:[dict(id=ASSET,name='SC-SPLIT-2-'+'b'*24)]
    p.key='synthetic'
    writes=[]
    def request(method,url,**kwargs):
        assert url.startswith('https://api.prodigi.com/v5/orders/99/items')
        assert not kwargs['allow_redirects']
        writes.append(method)
        if method=='POST':
            assert job(store,key)['cloud_intent']['action']=='add'
            new=deepcopy(kwargs['json'])
            assert new['assets'][0]['assetId']==ASSET
            new.update(id='89',assets=[dict(url=URL,printArea='default')])
            p.data['items'].append(new)
        else:
            assert job(store,key)['cloud_intent']['action']=='reduce'
            assert url.endswith('/88') and kwargs['json']=={'quantity':1}
            p.data['items'][0]['quantity']=1
        if lost:
            raise TimeoutError()
        return SimpleNamespace(status_code=201 if method=='POST' else 200)
    p.transport=SimpleNamespace(request=request)
    key=units.admit(cloud=auth)
    assert key and units.claim() is None
    for _ in range(7):
        try:
            split.advance(auth)
        except TimeoutError:
            assert lost
    assert writes==['POST','PATCH']
    assert job(store,key)['phase']=='Complete'
    assert prep.read(1)['status']=='Queued'
    assert prep.read(2)['api_artwork']['phase']=='verified'
    assert prep.read(2)['item_id']=='89'
    assert sum(x['quantity'] for x in p.data['items'])==2


@pytest.mark.parametrize('count',[1,2])
def test_persist_and_revalidate_before_one_submit(ready,store,monkeypatch,count):
    import prodigi_submission as submission
    import prodigi_release_guard as release
    from test_prodigi_units import put
    client,o,v=ready
    client.order=lambda oid:deepcopy(o)
    client.find=lambda ref:[o] if ref=='#SC123' else []
    auth=dict(enabled=True,numbered_guard_since='2026-01-01T00:00:00Z',changed_at='2026-01-01T00:00:00Z')
    monkeypatch.setattr(worker,'configuration',lambda:auth)
    monkeypatch.setattr(prep,'Client',lambda:client)
    monkeypatch.setattr(release,'scope',lambda *args:True)
    monkeypatch.setattr(release,'allocations',lambda *args:None)
    monkeypatch.setattr('inbox_companion.submission_guard',lambda u:None)
    monkeypatch.setattr(browser,'verify_file',lambda url,out:True)
    v['api_artwork']['source_sha256']=v['snapshot']['output']['sha256']
    items=[v]
    if count==2:
        u=deepcopy(v)
        u.update(allocation_id=2,item_id='89')
        u['snapshot']['allocation_id']=2
        u['snapshot']['identity']['line_id']='457'
        u['snapshot']['output']['sha256']='b'*64
        u['fingerprint']=prep.digest(u['snapshot'])
        u['api_artwork']['source_sha256']='b'*64
        u['browser']['original_sha256']='b'*64
        items.append(u)
        o['items'].append(dict(deepcopy(o['items'][0]),id='89',merchantReference='457'))
        o['items'][1]['assets'][0]['url']=URL+'2'
        u['url_hash']=prep.digest(URL+'2')
    for unit in items:
        put(store,unit)
    monkeypatch.setattr(prep,'resolve',lambda aid:deepcopy(items[aid-1]['snapshot']))
    worker.check_order('99',auth)
    saved=prep.read(1)
    assert saved['status']=='Ready for manual payment'
    group=[]
    before=submission.checked(saved,client,prep.resolve,auth,units=group,numbered=True)
    assert len(group)==count
    assert release.preflight(client,before,group,auth)=='submit'
    o['items'][-1]['assets'][0]['url']='https://invalid.example/changed'
    with pytest.raises(ValueError):
        submission.checked(saved,client,prep.resolve,auth,numbered=True)


def test_duplicate_alias_stops_release():
    client=SimpleNamespace(find=lambda ref:[dict(id='98' if ref=='123' else '99',merchantReference=ref)])
    with pytest.raises(ValueError,match='ambiguous'):
        worker.unique_import(client,value()['snapshot'],'99')


def test_us_group_stays_on_existing_path(grouped,monkeypatch):
    store,p,sources=grouped
    p.data.update(**draft_fields())
    p.data['recipient']['address']['countryCode']='US'
    auth=dict(numbered_guard_since='2026-01-01T00:00:00Z')
    monkeypatch.setattr(worker,'configuration',lambda:auth)
    monkeypatch.setattr('prodigi_release_guard.scope',lambda *args:True)
    assert units.admit(cloud=auth) is None
    assert not p.writes and not prep.read(1).get('unit_split')
