"""Offline quantity-two workflow, one-use edits and per-edition binding."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import pytest
import prodigi_units as units
import prodigi_preparation as prep
import prodigi_consolidation as merge
import prodigi_browser as browser
from test_prodigi_preparation import store,offline,Provider,value
from test_auto_editions_jobs import database


def put(store,v):
    with store() as c,c.cursor() as q:prep.save(q,v)


def job(store,key):
    with store() as c,c.cursor() as q:return merge.read_job(q,key)


def save_job(store,key,v):
    with store() as c,c.cursor() as q:units.save(q,key,v)


def recheck_now(store,key):
    saved=job(store,key);saved.pop('next_check_at',None);save_job(store,key,saved)


@pytest.fixture
def grouped(store,monkeypatch):
    p=Provider();p.mode='live';p.data['items'][0]['quantity']=2
    recipient=dict(name='Synthetic recipient',address=dict(line1='Fixture street',townOrCity='Fixture city',postalOrZipCode='1234',countryCode='AU'))
    p.data['recipient']=recipient
    first=value();first['snapshot']['recipient']=deepcopy(recipient);first.update(status='Needs review',browser_requested=True)
    second=deepcopy(first);second.update(allocation_id=2,order_id='',item_id='')
    second['snapshot'].update(allocation_id=2,number=13,rendered_number=13,job_id='e'*64,output=dict(sha256='b'*64,bytes=110))
    second['snapshot']['identity']['ordinal']=2
    sources={v['allocation_id']:deepcopy(v['snapshot']) for v in (first,second)}
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(merge,'supported',lambda:True)
    monkeypatch.setattr(prep,'resolve',lambda aid:deepcopy(sources[aid]))
    monkeypatch.setattr(prep,'Client',lambda:p)
    monkeypatch.setattr(units,'allocation_ids',lambda q,v:[1,2])
    for v in (first,second):
        v['fingerprint']=prep.digest(v['snapshot']);put(store,v)
    def patch(oid,iid,body):
        assert oid=='99' and set(body) in ({'quantity'},{'merchantReference'})
        p.writes.append((iid,deepcopy(body)))
        next(i for i in p.data['items'] if i['id']==iid).update(body)
    p.separate_numbered_item=patch
    return store,p,sources


def add_blank(p,*,iid='89'):
    p.data['items'].append(dict(id=iid,merchantReference=iid,sku='GLOBAL-CFP-A2',quantity=1,attributes={'color':'natural'},assets=[]))


def permitted_add(grouped):
    store,p,_=grouped;key=units.admit();assert key
    plan=units.claim();assert plan['kind']=='merge-add' and plan['key']=='merge:'+key
    assert merge.permit(plan['key'],plan['token'],plan['sha256'])==dict(permitted=True,order_id='99',operation='add-item')
    with pytest.raises(ValueError):merge.permit(plan['key'],plan['token'],plan['sha256'])
    return key,plan


def test_quantity_two_returns_to_normal_queue_with_unique_immutable_unit_bindings(grouped):
    store,p,sources=grouped;key,plan=permitted_add(grouped);original=deepcopy(sources)
    assert not p.writes and prep.read(1)['status']==units.PHASE
    add_blank(p)
    assert merge.finish(plan['key'],plan['token'],'product-readback')['status']==units.PHASE
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(p,'order',lambda *_:pytest.fail('Desktop polling must leave final quantity checks to advance'))
        assert units.claim() is None
    units.advance();units.advance();units.advance()
    assert p.writes==[('88',{'quantity':1})]
    assert job(store,key)['phase']=='Complete' and sum(i['quantity'] for i in p.data['items'])==2
    for aid,iid in ((1,'88'),(2,'89')):
        v=prep.read(aid);assert v['status']=='Queued' and v['item_id']==iid
        assert v['snapshot']==original[aid] and not v.get('browser') and not v.get('submission')
        assert prep.validate_order(p.data,sources[aid],'99',iid,binding=v['consolidation_binding'])['id']==iid
    units.advance();assert len(p.writes)==1 and units.admit() is None


@pytest.mark.parametrize('change',['source','ordinal','quantity','address','artwork','charged','production','mapping','started','missing_allocation'])
def test_admission_requires_every_empty_unspent_numbered_source(grouped,change,monkeypatch):
    store,p,sources=grouped
    if change=='source':sources[2]['output']['sha256']='c'*64
    if change=='ordinal':
        v=prep.read(2);v['snapshot']['identity']['ordinal']=1;put(store,v);sources[2]=v['snapshot']
    if change=='quantity':p.data['items'][0]['quantity']=3
    if change=='address':p.data['recipient']['address']['line1']='Changed'
    if change=='artwork':p.data['items'][0]['assets']=[{'url':'preserve'}]
    if change=='charged':p.data['charges']=[{'id':'paid'}]
    if change=='production':p.data['statusHistory']=[{'status':'in_production'}]
    if change=='mapping':p.data['items'][0]['attributes']['color']='black'
    if change=='started':
        v=prep.read(2);v['browser']={'started':True};put(store,v)
    if change=='missing_allocation':monkeypatch.setattr(units,'allocation_ids',lambda *_:[1])
    assert units.admit() is None and not p.writes and not prep.read(1).get('unit_split')


@pytest.mark.parametrize('change',['extra','original_quantity','original_artwork','address','wrong_sku','wrong_colour','new_artwork','new_quantity'])
def test_add_readback_rejects_unexpected_changes_without_patching_or_repeating_add(grouped,change):
    store,p,_=grouped;key,plan=permitted_add(grouped);add_blank(p)
    if change=='extra':add_blank(p,iid='90')
    if change=='original_quantity':p.data['items'][0]['quantity']=1
    if change=='original_artwork':p.data['items'][0]['assets']=[{'url':'unexpected'}]
    if change=='address':p.data['recipient']['address']['line1']='Changed'
    if change=='wrong_sku':p.data['items'][1]['sku']='GLOBAL-CFP-A1'
    if change=='wrong_colour':p.data['items'][1]['attributes']['color']='black'
    if change=='new_artwork':p.data['items'][1]['assets']=[{'url':'unexpected'}]
    if change=='new_quantity':p.data['items'][1]['quantity']=2
    assert merge.finish(plan['key'],plan['token'],'product-readback')['status']=='Needs review'
    assert units.claim() is None and not p.writes and prep.read(1)['status']=='Needs review'


@pytest.mark.parametrize('lost_ack',[True,False])
def test_uncertain_quantity_edit_is_read_back_and_never_sent_again(grouped,lost_ack):
    store,p,_=grouped;key,plan=permitted_add(grouped);add_blank(p)
    merge.finish(plan['key'],plan['token'],'product-readback');actual=p.separate_numbered_item
    def interrupted(oid,iid,body):
        if lost_ack:actual(oid,iid,body)
        else:p.writes.append((iid,deepcopy(body)))
        raise ValueError('Synthetic transport interrupted')
    p.separate_numbered_item=interrupted
    units.advance();assert len(p.writes)==1
    if lost_ack:
        assert not job(store,key).get('edit')
        p.separate_numbered_item=actual;units.advance();units.advance()
        assert job(store,key)['phase']=='Complete' and len(p.writes)==1
    else:
        units.advance();units.advance();assert len(p.writes)==1
        saved=job(store,key);saved['edit']['intent_at']=(datetime.now(timezone.utc)-timedelta(minutes=3)).isoformat();save_job(store,key,saved)
        units.advance();assert job(store,key)['phase']=='Needs review' and len(p.writes)==1


def test_lost_add_acknowledgement_is_reconciled_without_second_select(grouped):
    store,p,_=grouped;key,_=permitted_add(grouped);add_blank(p)
    assert units.claim() is None
    assert len(job(store,key)['copies'])==1 and not job(store,key).get('add') and not p.writes


def test_missing_add_stops_after_readback_window(grouped):
    store,p,_=grouped;key,_=permitted_add(grouped)
    assert units.claim() is None
    saved=job(store,key);saved['add']['permitted_at']=(datetime.now(timezone.utc)-timedelta(minutes=3)).isoformat();save_job(store,key,saved)
    assert units.claim() is None and job(store,key)['phase']=='Needs review' and not p.writes


@pytest.mark.parametrize('change',['ordinal','allocation','source','item','reference','duplicate_reference','quantity','address'])
def test_binding_rejects_other_ordinal_source_or_supplier_item(grouped,change):
    store,p,sources=grouped;_,plan=permitted_add(grouped);add_blank(p)
    merge.finish(plan['key'],plan['token'],'product-readback');units.advance();units.advance();units.advance()
    b=prep.read(2)['consolidation_binding'];snap=deepcopy(sources[2])
    if change=='ordinal':b['ordinal']=1
    if change=='allocation':b['allocation_id']=1
    if change=='source':snap['output']['sha256']='d'*64
    if change=='item':b['item_id']='88'
    if change=='reference':p.data['items'][1]['merchantReference']='other'
    if change=='duplicate_reference':p.data['items'][0]['merchantReference']=p.data['items'][1]['merchantReference']
    if change=='quantity':p.data['items'][1]['quantity']=2
    if change=='address':p.data['recipient']['name']='Different'
    with pytest.raises(ValueError):prep.validate_order(p.data,snap,'99','89',binding=b)


def test_completed_split_advances_only_its_untouched_siblings_structural_baseline(grouped):
    store,p,sources=grouped;key,plan=permitted_add(grouped);before=deepcopy(job(store,key)['before'])
    add_blank(p);merge.finish(plan['key'],plan['token'],'product-readback');units.advance();units.advance();units.advance()
    with store() as c,c.cursor() as q:
        baseline,proof=units.verified_baseline(q,{'allocation_id':3},before,p.data,lambda aid:sources[aid])
    assert proof==[key] and units.same(baseline,browser.business(p.data,''))
    assert before['items'][0]['quantity']==2


def test_older_single_item_failures_cannot_starve_grouped_orders(grouped):
    store,p,sources=grouped
    for aid in (3,4):
        v=deepcopy(prep.read(1));v['allocation_id']=aid
        v['snapshot']['identity']['line_id']='single-'+str(aid);put(store,v)
    with store() as c,c.cursor() as q:
        q.execute("UPDATE app_settings SET updated_at=now()-interval '1 day' WHERE key IN ('prodigi_prepare:3','prodigi_prepare:4')")
    assert units.admit() and not p.writes


def test_customer_hold_blocks_all_structural_changes(grouped,monkeypatch):
    _,p,_=grouped
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:(_ for _ in ()).throw(ValueError('Paused customer request')))
    assert units.admit() is None and not p.writes


@pytest.mark.parametrize('body',[{'quantity':2},{'quantity':True},{'quantity':1.0},{'quantity':1,'assets':[]},
    {'merchantReference':'arbitrary'},{'merchantReference':'SC-unit-2'},{'assets':[{'url':'unchanged'}]},{'metadata':{}},None])
def test_live_adapter_rejects_every_unscoped_quantity_reference_or_artwork_body(grouped,body):
    from prodigi_client import Client
    from types import SimpleNamespace
    client=Client('fixture-key',SimpleNamespace(request=lambda *_a,**_kw:pytest.fail('Forbidden supplier edit')))
    with pytest.raises(ValueError):client.separate_numbered_item('99','88',body)


def test_live_adapter_sends_only_the_exact_quantity_and_does_not_retry_timeout(grouped):
    from prodigi_client import Client
    from types import SimpleNamespace
    import requests
    calls=[]
    def transport(*args,**kwargs):
        calls.append((args,kwargs));raise requests.Timeout()
    client=Client('fixture-key',SimpleNamespace(request=transport))
    with pytest.raises(ValueError,match='uncertain'):client.separate_numbered_item('99','88',{'quantity':1})
    assert len(calls)==1 and calls[0][0]==('PATCH','https://api.prodigi.com/v5/orders/99/items/88')
    assert calls[0][1]['json']=={'quantity':1} and calls[0][1]['allow_redirects'] is False


def test_separated_copies_each_use_the_original_guarded_upload_and_single_save_permit(grouped,monkeypatch):
    store,p,sources=grouped;_,plan=permitted_add(grouped);add_blank(p)
    merge.finish(plan['key'],plan['token'],'product-readback');units.advance();units.advance();units.advance()
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','true')
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_FULL_QA_ENABLED','false')
    monkeypatch.setattr(browser,'context',lambda _: (p,prep.resolve,lambda _:('https://fixture/source','a'*32),False))
    monkeypatch.setattr(browser,'original_file',lambda *_:'https://fixture/numbered-original')
    monkeypatch.setattr(browser,'verify_original',lambda _p,_u,name,*_rest:('asset-'+name,True))
    for aid in (1,2):prep.run(prep.read(aid),p,prep.resolve,None,lambda v:put(store,v))
    plans=[]
    for aid,iid in ((1,'88'),(2,'89')):
        handoff=browser.claim(exact_item_supported=True);assert handoff and handoff['item_id']==iid
        assert handoff['sha256']==sources[aid]['output']['sha256']
        browser.permit(handoff['key'],handoff['token'],handoff['sha256'])
        with pytest.raises(ValueError):browser.permit(handoff['key'],handoff['token'],handoff['sha256'])
        item=next(i for i in p.data['items'] if i['id']==iid)
        item.update(assets=[{'url':'https://fixture/numbered-'+str(aid),'printArea':'default','status':'complete'}],sizing='fitPrintArea')
        assert browser.finish(handoff['key'],handoff['token'])['status']=='Needs QA'
        assert prep.read(aid)['browser']['verified'] and prep.read(aid)['browser']['original_sha256']==sources[aid]['output']['sha256']
        plans.append(handoff)
    assert plans[0]['filename']!=plans[1]['filename'] and plans[0]['sha256']!=plans[1]['sha256']


def test_unpermitted_transient_picker_failure_retires_only_the_unused_token(grouped):
    store,p,_=grouped;key=units.admit();old=units.claim()
    assert merge.finish(old['key'],old['token'],'product-search',error='Synthetic loading failure')['status']==units.PHASE
    assert units.claim() is None and not p.writes
    with pytest.raises(PermissionError):merge.permit(old['key'],old['token'],old['sha256'])
    saved=job(store,key);saved['retry_at']=prep.now();save_job(store,key,saved)
    assert saved['unused_history'][-1]['step']=='product-search'
    assert 'Synthetic loading failure' not in str(saved)
    replacement=units.claim()
    assert replacement['fresh_split_retry']
    assert replacement['token']!=old['token'] and replacement['sha256']==old['sha256']
    assert merge.permit(replacement['key'],replacement['token'],replacement['sha256'])['permitted']


def test_quantity_three_preserves_every_ordinal_and_total(grouped,monkeypatch):
    store,p,sources=grouped;p.data['items'][0]['quantity']=3
    third=deepcopy(prep.read(2));third['allocation_id']=3
    third['snapshot'].update(allocation_id=3,number=14,rendered_number=14,job_id='d'*64,output=dict(sha256='c'*64,bytes=120))
    third['snapshot']['identity']['ordinal']=3;third['fingerprint']=prep.digest(third['snapshot'])
    sources[3]=deepcopy(third['snapshot']);put(store,third)
    monkeypatch.setattr(units,'allocation_ids',lambda *_:[1,2,3])
    key=units.admit();assert key
    for iid in ('89','90'):
        plan=units.claim();merge.permit(plan['key'],plan['token'],plan['sha256']);add_blank(p,iid=iid)
        merge.finish(plan['key'],plan['token'],'product-readback')
    for _ in range(4):units.advance()
    assert job(store,key)['phase']=='Complete' and [i['quantity'] for i in p.data['items']]==[1,1,1]
    assert [prep.read(aid)['item_id'] for aid in (1,2,3)]==['88','89','90']


@pytest.mark.parametrize('changed',[False,True])
def test_an_unused_sibling_reset_can_advance_only_a_verified_split_structure(grouped,changed):
    import prodigi_reset as reset
    store,p,_=grouped
    target=deepcopy(p.data['items'][0]);target.update(id='91',merchantReference='other-line',quantity=1)
    p.data['items'].append(target)
    v=dict(allocation_id=3,reset_generation='generation',reset_authorisation=dict(generation='generation',
        order_id='99',item_id='91',assets=[],before=browser.business(p.data,'91')))
    old=deepcopy(v['reset_authorisation']);key,plan=permitted_add(grouped);add_blank(p)
    merge.finish(plan['key'],plan['token'],'product-readback');units.advance();units.advance();units.advance()
    if changed:p.data['recipient']['address']['line1']='Unexpected'
    with store() as c,c.cursor() as q:
        if changed:
            with pytest.raises(ValueError):reset.advance_authorisation(q,v,p.data,target,p,prep.resolve)
        else:reset.advance_authorisation(q,v,p.data,target,p,prep.resolve)
    if changed:assert v['reset_authorisation']==old
    else:
        assert reset.replacement_allowed(v,p.data,target) and v['reset_authorisation_history']==[old]
        assert v['reset_authorisation']['verified_unit_splits']==[key] and not v['reset_authorisation'].get('used_at')


def test_transient_add_readback_outage_keeps_exact_intent_without_another_add(grouped):
    from prodigi_client import ReadUnavailable
    store,p,_=grouped;key,plan=permitted_add(grouped);add_blank(p);read=p.order
    p.order=lambda _:(_ for _ in ()).throw(ReadUnavailable('Synthetic read outage'))
    assert merge.finish(plan['key'],plan['token'],'product-readback')['status']==units.PHASE
    assert units.claim() is None and job(store,key)['add']['started'] is True
    p.order=read;recheck_now(store,key);assert units.claim() is None
    assert len(job(store,key)['copies'])==1 and not job(store,key).get('add') and not p.writes


def test_edit_readback_outage_never_causes_permanent_failure_or_a_second_patch(grouped):
    from prodigi_client import ReadUnavailable
    store,p,_=grouped;key,plan=permitted_add(grouped);add_blank(p)
    merge.finish(plan['key'],plan['token'],'product-readback');patch=p.separate_numbered_item;read=p.order
    def edit_then_read_outage(*args):
        patch(*args);p.order=lambda _:(_ for _ in ()).throw(ReadUnavailable('Synthetic read outage'))
    p.separate_numbered_item=edit_then_read_outage
    units.advance();units.advance()
    assert job(store,key)['phase']==units.PHASE and job(store,key).get('edit') and len(p.writes)==1
    p.order=read;p.separate_numbered_item=patch;recheck_now(store,key)
    units.advance();assert not job(store,key).get('edit') and len(p.writes)==1
    units.advance();units.advance()
    assert job(store,key)['phase']=='Complete' and len(p.writes)==1


def test_separation_cannot_admit_an_order_id_changed_between_independent_reads(grouped):
    _,p,_=grouped;read=p.order;calls=[]
    def changed(key):
        result=read(key);calls.append(key)
        if len(calls)>1:result['id']='other-order'
        return result
    p.order=changed
    assert units.admit() is None and not p.writes and not prep.read(1).get('unit_split')


def test_two_grouped_lines_in_one_supplier_root_are_admitted_serially(grouped,monkeypatch):
    store,p,sources=grouped
    for aid,ordinal in ((3,1),(4,2)):
        v=deepcopy(prep.read(ordinal));v.update(allocation_id=aid,order_id='99' if ordinal==1 else '',item_id='91' if ordinal==1 else '')
        v['snapshot'].update(allocation_id=aid,number=aid+20,rendered_number=aid+20,job_id=str(aid)*64)
        v['snapshot']['identity']['line_id']='second-line';v['snapshot']['identity']['ordinal']=ordinal
        v['snapshot']['output']['sha256']=str(aid)*64;v['fingerprint']=prep.digest(v['snapshot'])
        sources[aid]=deepcopy(v['snapshot']);put(store,v)
    second=deepcopy(p.data['items'][0]);second.update(id='91',merchantReference='second-line');p.data['items'].append(second)
    monkeypatch.setattr(units,'allocation_ids',lambda q,v:[1,2] if v['allocation_id']==1 else [3,4])
    key=units.admit();assert key and units.admit() is None
    assert not prep.read(3).get('unit_split') and not p.writes
    plan=units.claim();merge.permit(plan['key'],plan['token'],plan['sha256']);add_blank(p)
    merge.finish(plan['key'],plan['token'],'product-readback');units.advance();units.advance();units.advance()
    assert job(store,key)['phase']=='Complete'
    next_key=units.admit();assert next_key and next_key!=key and prep.read(3)['unit_split']==next_key
    assert job(store,next_key)['before']['items'][0]['quantity']==1


def test_one_supplier_read_outage_cannot_starve_other_numbered_repairs(grouped,monkeypatch):
    from prodigi_client import ReadUnavailable
    store,p,_=grouped;first=units.admit();old=units.claim()
    second='prodigi_merge:'+'f'*32
    with store() as c,c.cursor() as q:
        units.save(q,second,dict(kind='unit-split',phase=units.PHASE,order_id='other-root',marker='healthy'))
        q.execute("UPDATE app_settings SET updated_at=now()-interval '1 day' WHERE key=%s",(first,))
    original=deepcopy(job(store,first)['add'])
    def read_plan(q,key,saved,*_):
        if key==first:raise ReadUnavailable('Synthetic single-root outage')
        return {'key':'healthy-plan'}
    monkeypatch.setattr(units,'plan',read_plan)
    assert units.claim() is None
    assert units.claim()=={'key':'healthy-plan'}
    deferred=job(store,first)
    assert deferred['add']==original and deferred['phase']==units.PHASE and deferred.get('next_check_at')
    assert not p.writes


def sibling_source(grouped,state):
    store,p,sources=grouped
    target=deepcopy(p.data['items'][0]);target.update(id='91',merchantReference='other-line',quantity=1)
    p.data['items'].append(target)
    v=deepcopy(prep.read(1));v.update(allocation_id=3,item_id='91',status=state)
    v['snapshot'].update(allocation_id=3,job_id='c'*64)
    v['snapshot']['identity']['line_id']='other-line';v['snapshot']['output']['sha256']='c'*64
    v['fingerprint']=prep.digest(v['snapshot']);sources[3]=deepcopy(v['snapshot']);put(store,v)
    return v


def test_an_active_unpermitted_sibling_blocks_structural_admission(grouped):
    store,p,_=grouped;v=sibling_source(grouped,'Browser uploading');v['browser']={'started':False};put(store,v)
    assert units.admit() is None and not p.writes and not prep.read(1).get('unit_split')


def test_admission_discards_a_snapshot_if_another_claim_started_during_supplier_reads(grouped):
    store,p,_=grouped;v=sibling_source(grouped,browser.WAITING);read=p.order;calls=[]
    def starts_claim(key):
        result=read(key);calls.append(key)
        if len(calls)==2:
            latest=prep.read(3);latest.update(status='Browser uploading',browser={'started':False});put(store,latest)
        return result
    p.order=starts_claim
    assert units.admit() is None and prep.read(3)['status']=='Browser uploading'
    assert not prep.read(1).get('unit_split') and not p.writes


@pytest.mark.parametrize('kind',['artwork','product','qa'])
def test_pending_root_does_not_issue_another_supplier_write_handoff(grouped,monkeypatch,kind):
    import prodigi_product_browser as product
    import prodigi_dashboard_qa as qa
    states={'artwork':browser.WAITING,'product':product.WAITING,'qa':qa.WAITING}
    store,p,_=grouped;sibling_source(grouped,states[kind]);assert units.admit()
    monkeypatch.setattr(browser,'context',lambda _:pytest.fail('A structural hold must precede all supplier reads/claims'))
    assert {'artwork':browser.claim,'product':product.claim,'qa':qa.claim}[kind]() is None
    assert not prep.read(3).get('browser') and not p.writes


def test_an_old_unused_save_permit_cannot_race_a_new_structural_hold(grouped,monkeypatch):
    store,p,_=grouped;sibling_source(grouped,browser.WAITING)
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','true')
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_FULL_QA_ENABLED','false')
    monkeypatch.setattr(browser,'context',lambda _: (p,prep.resolve,lambda _:('https://fixture/source','a'*32),False))
    first=prep.read(1);first['status']='Preparing';put(store,first)
    plan=browser.claim(exact_item_supported=True);assert plan and plan['item_id']=='91'
    first['status']='Needs review';put(store,first)
    assert units.admit() is None
    with store() as c,c.cursor() as q:
        units.save(q,'prodigi_merge:'+'f'*32,dict(kind='unit-split',phase=units.PHASE,order_id='99'))
    with pytest.raises(ValueError,match='not accepting another write'):
        browser.permit(plan['key'],plan['token'],plan['sha256'])
    assert prep.read(3)['browser']['started'] is False and not p.writes


def expired_sibling(grouped):
    store,p,_=grouped;v=sibling_source(grouped,'Browser uploading')
    v['browser']=dict(started=False,lease_required=True,token_hash=prep.digest('old-handoff'),
        claimed_at=(datetime.now(timezone.utc)-timedelta(hours=4)).isoformat(),
        filename='SC-3-'+v['snapshot']['job_id'][:16]+'-12345678.jpg',
        before=browser.business(p.data,'91'),empty_slots=[])
    put(store,v);return v


@pytest.mark.parametrize('kind',['artwork','product','qa'])
def test_unseparated_copies_take_priority_before_any_new_sibling_handoff(grouped,monkeypatch,kind):
    import prodigi_product_browser as product
    import prodigi_dashboard_qa as qa
    state={'artwork':browser.WAITING,'product':product.WAITING,'qa':qa.WAITING}[kind]
    sibling_source(grouped,state)
    monkeypatch.setattr(browser,'context',lambda _:pytest.fail('Unseparated copies must precede another handoff'))
    assert {'artwork':browser.claim,'product':product.claim,'qa':qa.claim}[kind]() is None


@pytest.mark.parametrize('price_changed',[False,True])
def test_expired_sibling_is_retired_atomically_then_rebases_through_completed_separation(grouped,monkeypatch,price_changed):
    store,p,_=grouped;old=expired_sibling(grouped);key=units.admit();assert key
    v=prep.read(3);assert not v.get('browser') and v['status']==browser.WAITING
    assert v['snapshot']==old['snapshot'] and not p.writes
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','true')
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_FULL_QA_ENABLED','false')
    monkeypatch.setattr(browser,'context',lambda _: (p,prep.resolve,lambda _:('https://fixture/source','a'*32),False))
    assert browser.claim(exact_item_supported=True,upload_recovery_supported=True) is None
    plan=units.claim();merge.permit(plan['key'],plan['token'],plan['sha256']);add_blank(p)
    merge.finish(plan['key'],plan['token']);units.advance();units.advance();units.advance()
    fresh=browser.claim(exact_item_supported=True,upload_recovery_supported=True)
    assert fresh and fresh['item_id']=='91' and fresh['fresh_empty_item'] is True
    assert prep.read(3)['upload_recovery']['verification']['verified_unit_splits']
    assert browser.finish(fresh['key'],'old-handoff')['status']=='Handoff unavailable'
    if price_changed:
        p.data['items'][-1].update(unitPrice={'amount':'12','currency':'USD'},lineTotal={'amount':'12','currency':'USD'})
        with pytest.raises(ValueError,match='changed before Save'):browser.permit(fresh['key'],fresh['token'],fresh['sha256'])
        assert prep.read(3)['browser']['started'] is False
    else:
        assert browser.permit(fresh['key'],fresh['token'],fresh['sha256'])=={'permitted':True}
        with pytest.raises(ValueError):browser.permit(fresh['key'],fresh['token'],fresh['sha256'])


@pytest.mark.parametrize('change',['live_lease','started','artwork','source','hold','submission','write','document','signin','exhausted'])
def test_stale_sibling_retirement_preserves_every_active_source_and_write_guard(grouped,monkeypatch,change):
    store,p,sources=grouped;v=expired_sibling(grouped)
    if change=='live_lease':
        save_job(store,'orders_execution:3:artwork',dict(policy='acknowledged-execution-v1',claim=v['browser']['token_hash'],
            lease_until=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()))
    if change=='started':v['browser']['started']=True
    if change=='artwork':p.data['items'][-1]['assets']=[{'url':'preserve'}]
    if change=='source':sources[3]['output']['sha256']='d'*64
    if change=='hold':
        monkeypatch.setenv('SPORTS_CAVE_INBOX_COMPANION_ENABLED','true')
        save_job(store,'inbox_companion_order:123',{'blocking':True})
    if change=='submission':v['submission']={'intent':True}
    if change=='write':v['write_intent']={'intent':True}
    if change=='document':v['document_write_intent']={'intent':True}
    if change=='signin':v['signin_wait']={'state':'waiting'}
    if change=='exhausted':v['last_failure']={'code':'execution.artwork.RetryExhausted'}
    put(store,v)
    assert units.admit() is None and prep.read(3).get('browser')==v['browser'] and not p.writes


def test_late_execution_ack_during_retirement_discards_the_whole_admission(grouped,monkeypatch):
    store,p,_=grouped;v=expired_sibling(grouped);resolve=prep.resolve;changed=[]
    def late_ack(aid):
        if aid==3 and not changed:
            save_job(store,'orders_execution:3:artwork',dict(policy='acknowledged-execution-v1',claim=v['browser']['token_hash'],
                lease_until=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()));changed.append(True)
        return resolve(aid)
    monkeypatch.setattr(prep,'resolve',late_ack)
    assert units.admit() is None and changed and not prep.read(1).get('unit_split')
    assert prep.read(3)['browser']==v['browser'] and not p.writes


def test_every_structural_supplier_and_source_check_runs_without_a_transaction(grouped,monkeypatch):
    from test_prodigi_stage import track_connections
    store,p,_=grouped;active=track_connections(monkeypatch)
    for name in ('order','find','separate_numbered_item'):
        original=getattr(p,name)
        def checked(*args,original=original,**kwargs):
            assert not active,'Supplier I/O must not retain a database transaction'
            return original(*args,**kwargs)
        monkeypatch.setattr(p,name,checked)
    resolve=prep.resolve;reads=[]
    def source(aid):
        assert not active,'Source checks must not retain a database transaction'
        reads.append(aid);return resolve(aid)
    monkeypatch.setattr(prep,'resolve',source)
    key=units.admit();assert key and reads==[1,2]
    plan=units.claim();merge.permit(plan['key'],plan['token'],plan['sha256'])
    add_blank(p);merge.finish(plan['key'],plan['token'])
    units.advance();units.advance();units.advance()
    assert job(store,key)['phase']=='Complete' and len(p.writes)==1 and not active


def test_owner_pause_during_admission_cannot_commit_a_structural_hold(grouped):
    store,p,_=grouped;read=p.order;changed=[]
    def pause(oid):
        if not changed:
            save_job(store,'orders_submit_after_qa',{'enabled':False});changed.append(True)
        return read(oid)
    p.order=pause
    assert units.admit() is None and changed
    assert not prep.read(1).get('unit_split') and not p.writes


def test_a_capability_heartbeat_during_supplier_reads_does_not_starve_admission(grouped):
    store,p,_=grouped;key='orders_merge_capability'
    save_job(store,key,{'policy':merge.POLICY});read=p.order
    def heartbeat(oid):
        save_job(store,key,{'policy':merge.POLICY});return read(oid)
    p.order=heartbeat
    assert units.admit() and not p.writes


def test_a_new_customer_hold_during_supplier_read_cannot_receive_an_add_permit(grouped,monkeypatch):
    import inbox_companion as inbox
    from prodigi_stage import Changed
    store,p,_=grouped;key=units.admit();plan=units.claim();read=p.order
    monkeypatch.setenv('SPORTS_CAVE_INBOX_COMPANION_ENABLED','true')
    def hold(oid):
        save_job(store,inbox.FLAG+'123',{'blocking':True});return read(oid)
    p.order=hold
    with pytest.raises(Changed):merge.permit(plan['key'],plan['token'],plan['sha256'])
    assert job(store,key)['add']['started'] is False and not p.writes


def test_a_missing_source_hash_cannot_be_routed_as_a_finish_event(grouped):
    store,p,_=grouped;key=units.admit();plan=units.claim();before=job(store,key)
    with pytest.raises(ValueError):merge.permit(plan['key'],plan['token'],None)
    assert job(store,key)==before and not p.writes


@pytest.mark.parametrize('operation',['claim','permit','finish','advance'])
def test_changed_copy_during_external_check_discards_every_pending_receipt(grouped,operation):
    store,p,_=grouped;key=units.admit();plan=None
    if operation!='claim':plan=units.claim()
    if operation in ('finish','advance'):
        merge.permit(plan['key'],plan['token'],plan['sha256']);add_blank(p)
    if operation=='advance':merge.finish(plan['key'],plan['token'])
    before=job(store,key);read=p.order;changed=[]
    def reset(oid):
        if not changed:
            copy=prep.read(2);copy.update(status='Needs repair',message='New review owns this copy');put(store,copy)
            changed.append(True)
        return read(oid)
    p.order=reset
    if operation=='claim':assert units.claim() is None
    elif operation=='advance':units.advance()
    else:
        from prodigi_stage import Changed
        with pytest.raises(Changed):
            if operation=='permit':merge.permit(plan['key'],plan['token'],plan['sha256'])
            else:merge.finish(plan['key'],plan['token'])
    assert changed and job(store,key)==before and not p.writes
    assert prep.read(2)['status']=='Needs repair'


def test_concurrent_unit_add_permits_consume_the_token_only_once(grouped):
    from prodigi_stage import Changed
    store,p,_=grouped;key=units.admit();plan=units.claim();read=p.order;winner=[];entered=[]
    def concurrent(oid):
        if not entered:
            entered.append(True);winner.append(merge.permit(plan['key'],plan['token'],plan['sha256']))
        return read(oid)
    p.order=concurrent
    with pytest.raises(Changed):merge.permit(plan['key'],plan['token'],plan['sha256'])
    assert winner==[dict(permitted=True,order_id='99',operation='add-item')]
    assert job(store,key)['add']['started'] is True and not p.writes


def test_large_quantity_split_preserves_all_ordinals_and_one_quantity_write(grouped,monkeypatch):
    store,p,sources=grouped
    count=12
    p.data['items'][0]['quantity']=count
    for aid in range(3,count+1):
        row=prep.read(2)
        row['allocation_id']=aid
        snap=row['snapshot']
        snap.update(allocation_id=aid,number=aid+11,rendered_number=aid+11)
        snap['identity']['ordinal']=aid
        snap['output']['sha256']=prep.digest(aid)
        row['fingerprint']=prep.digest(snap)
        sources[aid]=deepcopy(snap)
        put(store,row)
    monkeypatch.setattr(units,'allocation_ids',lambda *_:list(sources))
    key=units.admit()
    assert key
    for aid in range(2,count+1):
        plan=units.claim()
        assert merge.permit(plan['key'],plan['token'],plan['sha256'])['permitted']
        add_blank(p,iid=str(87+aid))
        merge.finish(plan['key'],plan['token'],'product-readback')
    units.advance()
    units.advance()
    assert job(store,key)['phase']=='Complete' and p.writes==[('88',{'quantity':1})]
    assert [prep.read(aid)['item_id'] for aid in sources]==[str(87+aid) for aid in sources]
    assert sum(i['quantity'] for i in p.data['items'])==count


@pytest.mark.parametrize('quantity',[99,None,0,'2'])
def test_expanded_order_must_fit_qa_before_first_add(grouped,quantity):
    store,p,_=grouped
    add_blank(p)
    p.data['items'][1]['quantity']=quantity
    assert units.admit() is None and not p.writes
