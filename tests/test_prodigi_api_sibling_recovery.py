"""Four-item recovery with real disposable SQL and retained supplier intents."""
from copy import deepcopy
import json
import pytest
import prodigi_preparation as prep
import prodigi_api_artwork as api
import prodigi_browser as browser
from test_auto_editions_jobs import database
from test_prodigi_preparation import store,offline,snapshot
from test_prodigi_api_artwork import prepared


@pytest.fixture
def grouped(prepared,store,monkeypatch):
    value,supplier,checkpoints,persist=prepared
    monkeypatch.setattr(prep,'connect',store)
    snaps={1:snapshot()};blanks={}
    for aid in (2,3,4):
        item=dict(id=str(86+aid),merchantReference=str(455+aid),quantity=1,sku=None,attributes={},assets=[])
        # Target is 88; use unique sibling IDs 92/93/94 instead.
        item['id']=str(90+aid)
        supplier.data['items'].append(item);blanks[aid]=deepcopy(item)
        snaps[aid]=deepcopy(snapshot());snaps[aid].update(allocation_id=aid)
        snaps[aid]['identity']['line_id']=item['merchantReference']
        snaps[aid]['mapping'].update(frame='Black',prodigi_frame_colour='Black')
    monkeypatch.setattr(prep,'resolve',lambda aid:deepcopy(snaps[aid]))
    def select(aid,verified=True):
        item=next(i for i in supplier.data['items'] if i['id']==str(90+aid))
        item.update(sku=snaps[aid]['mapping']['prodigi_code'],attributes={'color':'black'},
            catalogueVariantId='variant-'+str(aid),name='Selected '+str(aid))
        row=dict(allocation_id=aid,order_id='99',item_id=item['id'],snapshot=deepcopy(snaps[aid]),
            status='Queued',product_browser=dict(started=True,verified=verified,sku=item['sku'],blank_item=blanks[aid]))
        with store() as conn,conn.cursor() as q:prep.save(q,row)
    return value,supplier,checkpoints,persist,snaps,select


@pytest.mark.parametrize('lost',['ingest','patch'])
def test_verified_sibling_selections_resume_same_original_after_restart_without_repeat_writes(grouped,lost):
    value,supplier,checkpoints,persist,snaps,select=grouped;supplier.lost=lost
    def run():api.run(value,supplier,prep.resolve,lambda _:'https://archive.example/exact.jpg',persist)
    with pytest.raises(api.ReadUnavailable):run()
    retained=deepcopy(checkpoints[-1]);name=retained['api_artwork']['name']
    value.clear();value.update(retained);supplier.lost=None
    select(2);select(3)
    run()
    assert value['api_artwork']['phase']=='verified'
    assert value['api_artwork']['name']==name and supplier.writes==['ingest','patch']
    evidence=value['api_artwork']['business_reconciliations'][-1]
    assert evidence['verified_siblings']==['92','93']
    assert value['snapshot']==snaps[1] and value['item_id']=='88' and not value.get('submission')
    assert 'https://' not in str(evidence) and 'black' not in str(evidence)
    run();assert supplier.writes==['ingest','patch']


@pytest.mark.parametrize('change',['unverified','sku','frame','source','quantity','recipient','shipping','currency','ambiguous'])
def test_unproved_business_change_never_acquires_a_new_patch(grouped,change):
    value,supplier,_,persist,snaps,select=grouped;supplier.lost='ingest'
    with pytest.raises(api.ReadUnavailable):api.run(value,supplier,prep.resolve,lambda _:'https://archive.example/a',persist)
    supplier.lost=None;select(2,verified=change!='unverified')
    sibling=supplier.data['items'][1]
    if change=='sku':sibling['sku']='UNKNOWN'
    if change=='frame':sibling['attributes']['color']='white'
    if change=='source':snaps[2]['job_id']='changed'
    if change=='quantity':sibling['quantity']=2
    if change=='recipient':supplier.data['recipient']={'name':'Changed private value'}
    if change=='shipping':supplier.data['shippingMethod']='Different'
    if change=='currency':
        old=value['api_artwork']['before']['items'][1]
        old.update(unitPrice={'amount':'1','currency':'USD'},lineTotal={'amount':'1','currency':'USD'})
        sibling.update(unitPrice={'amount':'1','currency':'AUD'},lineTotal={'amount':'1','currency':'AUD'})
    if change=='ambiguous':
        row=dict(allocation_id=99,order_id='99',item_id=sibling['id'])
        with prep.connect() as conn,conn.cursor() as q:prep.save(q,row)
    before=deepcopy(value['api_artwork']['before'])
    with pytest.raises(ValueError):api.run(value,supplier,prep.resolve,lambda _:pytest.fail('No new ingestion'),persist)
    assert supplier.writes==['ingest'] and value['api_artwork']['before']==before
    assert value['api_artwork']['phase']=='ingest_intent'


@pytest.mark.parametrize('old',[{}, {'unitPrice':None,'lineTotal':None}])
def test_initial_supplier_quote_is_equivalent_to_an_unpriced_null_pair(old):
    from prodigi_reset import same_reset_business
    before={'items':[dict(id='1',**old)]}
    after={'items':[dict(id='1',unitPrice={'amount':'10','currency':'AUD'},lineTotal={'amount':'10','currency':'AUD'})]}
    assert same_reset_business(before,after)
    after['items'][0]['lineTotal']['currency']='USD'
    assert not same_reset_business(before,after)
