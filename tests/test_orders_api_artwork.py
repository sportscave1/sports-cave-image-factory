"""Real disposable SQL checkpoint/lease tests; no live supplier operations."""
from copy import deepcopy
import json
import pytest
import orders_api_artwork as worker
import prodigi_api_artwork as api
import prodigi_preparation as prep
from test_prodigi_upload_recovery import waiting,write,KEY
from test_prodigi_browser import handoff,offline
from test_prodigi_preparation import store
from test_auto_editions_jobs import database
from test_prodigi_api_artwork import Supplier
from test_prodigi_preparation import snapshot


@pytest.fixture
def ready(waiting,monkeypatch):
    db,original,_,_=waiting
    saved=prep.read(1);saved.pop('browser');saved['status']='Awaiting browser upload';write(db,saved)
    supplier=Supplier();supplier.data=deepcopy(original.data)
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_PREPARE','true')
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    monkeypatch.setattr(api,'Adapter',lambda:supplier)
    monkeypatch.setattr(prep,'resolve',lambda _:deepcopy(saved['snapshot']))
    monkeypatch.setattr('prodigi_artwork.issue',lambda _:'https://archive.example/exact.jpg')
    monkeypatch.setattr('prodigi_browser.verify_file',lambda *_:True)
    with db() as conn,conn.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(worker.SETTING,json.dumps(dict(enabled=True))))
    return db,supplier


def test_exact_wake_finds_item_behind_twenty_older_jobs(ready):
    db,supplier=ready
    with db() as conn,conn.cursor() as q:
        q.execute("""INSERT INTO app_settings(key,value,updated_at)
            SELECT 'prodigi_prepare:'||i,jsonb_build_object('status','Awaiting browser upload',
                'order_id',i::text,'allocation_id',i),now()-interval '1 day'
            FROM generate_series(2,21) i""")
    assert not worker.tick(draft_key='prodigi_prepare:22')
    assert supplier.writes==[]
    assert worker.tick(draft_key=KEY)
    assert supplier.writes==['ingest','patch'] and prep.read(1)['browser']['verified']
    assert prep.read(2)['status']=='Awaiting browser upload'


@pytest.mark.parametrize('changed',['none','owner_reset','lost_lease','persistent'])
def test_zero_length_retry_keeps_lease_and_write_fence(ready,monkeypatch,changed):
    from types import SimpleNamespace
    from prodigi_browser import OriginalMismatch
    db,supplier=ready
    reads=[];waits=[]
    def verify(*_):
        reads.append(1)
        if len(reads)==1 or changed=='persistent':
            raise OriginalMismatch('Not ready',reason='declared_size',http_status=200,
                content_type='image/jpeg',declared_bytes=0,expected_bytes=100,actual_bytes=None)
        return True
    def wait(delay):
        waits.append(delay)
        assert prep.read(1)['api_artwork']['readback_history'][-1]['outcome']=='empty'
        if changed=='owner_reset':
            row=prep.read(1);row['hidden']=True;write(db,row)
        if changed=='lost_lease':
            with db() as conn,conn.cursor() as q:
                q.execute("DELETE FROM app_settings WHERE key='orders_api_artwork_lease:99'")
    monkeypatch.setattr(api,'time',SimpleNamespace(sleep=wait))
    monkeypatch.setattr('prodigi_browser.verify_file',verify)
    assert worker.tick(draft_key=KEY) is (changed=='none')
    row=prep.read(1)
    assert waits==([2,5] if changed=='persistent' else [2])
    assert supplier.writes==(['ingest','patch'] if changed=='none' else ['ingest'])
    assert not row.get('submission')
    if changed=='none':
        assert row['browser']['verified'] and not row.get('last_failure')
    if changed=='persistent':
        assert row['status']=='API artwork waiting' and row['api_artwork']['recoveries']==1
        assert not worker.tick() and len(reads)==3
    if changed=='owner_reset':assert row['hidden']


@pytest.mark.parametrize('lost',[None,'ingest','patch'])
def test_durable_worker_recovers_lost_response_without_duplicate_item_updates(ready,lost):
    db,supplier=ready;supplier.lost=lost
    assert worker.tick() is (lost is None)
    if lost:
        saved=prep.read(1)
        assert saved['status']=='API artwork waiting' and not saved.get('browser')
        saved['api_artwork']['retry_at']='2020-01-01T00:00:00+00:00';write(db,saved)
        supplier.lost=None
        assert worker.tick()
    saved=prep.read(1)
    assert saved['api_artwork']['phase']=='verified' and saved['browser']['verified']
    assert saved['order_id']=='99' and saved['item_id']=='88' and not saved.get('submission')
    assert supplier.writes==['ingest','patch']
    assert not worker.tick() and supplier.writes==['ingest','patch']


def claim_rejected(ready,monkeypatch,replace,quoted=False):
    import prodigi_browser as browser
    db,supplier=ready;supplier.mode='live'
    supplier.data.update(status='on_hold',allowedActions=['update','resume'])
    if quoted:
        price=dict(amount='12.50',currency='USD')
        supplier.data['items'][0].update(unitPrice=price,lineTotal=price)
    if replace:
        supplier.data['items'][0]['assets']=[dict(printArea='default',url='https://synthetic.example/shopify-preview')]
        saved=prep.read(1);saved['reset_generation']='owner-reset'
        saved['reset_authorisation']=dict(generation='owner-reset',order_id='99',item_id='88',
            before=browser.business(supplier.data,'88'),assets=deepcopy(supplier.data['items'][0]['assets']))
        write(db,saved)
    def rejected(*_):
        supplier.writes.append('rejected_patch');raise api.ItemUpdateRejected('Rejected')
    supplier.attach=rejected
    assert worker.tick()
    saved=prep.read(1);snap=saved['snapshot']
    supplier.original.update(url='https://live-services.pwinty.com/synthetic-original',dimensions=None,sizeBytes=None)
    monkeypatch.setattr(browser,'context',lambda _:(supplier,lambda _:deepcopy(snap),lambda _:('https://fixture.invalid/source','a'*32),False))
    assert not worker.routed(saved) and worker.tick() is False
    assert browser.claim(exact_item_supported=True,retained_upload_supported=True) is None
    options=dict(exact_item_supported=True,reset_supported=True,retained_upload_supported=True,api_fallback_supported=True,hold_supported=True)
    plan=browser.claim(**options)
    assert bool(plan.get('replace_artwork')) is replace
    assert plan['api_original_fallback'] and plan['library_asset_id']==saved['api_artwork']['asset_id']
    assert plan['filename']==saved['api_artwork']['name']
    return db,supplier,plan,options


@pytest.mark.parametrize('replace',[False,True])
@pytest.mark.parametrize('restarted',[False,True,'orientation'])
def test_api_rejection_hands_existing_original_to_capable_browser_without_upload(ready,monkeypatch,replace,restarted):
    import prodigi_browser as browser
    from test_prodigi_browser import render_url
    db,supplier,plan,options=claim_rejected(ready,monkeypatch,replace)
    if restarted:
        original_plan=deepcopy(plan)
        unstarted=prep.read(1);unstarted['browser']['lease_required']=True;write(db,unstarted)
        if restarted=='orientation':
            browser.finish(KEY,plan['token'],'orientation','The expected Prodigi control did not finish loading.')
        else:
            browser.finish(KEY,plan['token'],'open','The supplier browser response was interrupted. Verify the saved order before continuing.')
        assert browser._recover_ready_editor({},KEY,page_supported=True)
        recovered=prep.read(1)
        assert recovered['status']==api.FALLBACK_WAITING and recovered['api_attachment_recoveries']==1
        with pytest.raises((ValueError,PermissionError)):browser.permit(KEY,original_plan['token'],plan['sha256'],plan['library_asset_id'],held_order='99')
        plan=browser.claim(**options)
        assert plan['token']!=original_plan['token'] and plan['library_asset_id']==original_plan['library_asset_id']
    assert browser.permit(KEY,plan['token'],plan['sha256'],plan['library_asset_id'],held_order='99')=={'permitted':True}
    with pytest.raises(ValueError):browser.permit(KEY,plan['token'],plan['sha256'],plan['library_asset_id'],held_order='99')
    supplier.data['issues']=[]
    supplier.data['items'][0]['assets']=[dict(printArea='default',url=render_url(image=supplier.original['url']))]
    browser.finish(KEY,plan['token'])
    result=prep.read(1)
    assert result['browser'].get('verified') and result['browser'].get('api_artwork'),result['message']
    assert result['api_artwork']['phase']=='verified'
    assert supplier.writes==['ingest','rejected_patch'] and not result.get('submission')


@pytest.mark.parametrize('change',['started','submission','hidden','write_intent','limit','business','asset'])
def test_unused_api_attachment_recovery_preserves_changed_or_consumed_receipts(monkeypatch,change):
    import prodigi_browser as browser
    original=order=Supplier().data
    v=dict(status='Needs review',api_artwork=dict(phase='browser_fallback'),browser=dict(
        started=False,lease_required=True,before=browser.business(order,'88'),library_asset_id='exact'))
    if change=='started':v['browser']['started']=True
    elif change in ('submission','hidden','write_intent'):v[change]=True
    elif change=='limit':v['api_attachment_recoveries']=3
    elif change=='business':original=deepcopy(order);original['shippingMethod']='Express'
    before=deepcopy(v)
    monkeypatch.setattr(browser,'checked',lambda *_:(snapshot(),original,original['items'][0]))
    monkeypatch.setattr(api,'fallback_original',lambda *_:'changed' if change=='asset' else 'exact')
    assert not api.recover_unused_fallback(v,None,None)
    assert v==before


@pytest.mark.parametrize('older_worker_overlap',[False,True])
def test_previously_recorded_explicit_409_reconciles_without_repeating_patch(ready,older_worker_overlap):
    db,supplier=ready;supplier.data.update(status='on_hold',allowedActions=['update','resume'])
    def rejected(*_):
        supplier.writes.append('rejected_patch');raise api.ProdigiError('Supplier artwork update rejected (HTTP 409).')
    supplier.attach=rejected
    assert not worker.tick()
    assert prep.read(1)['status']=='Needs review'
    saved=prep.read(1);saved['api_artwork']['retry_at']='2020-01-01T00:00:00+00:00';write(db,saved)
    if older_worker_overlap:
        saved['api_artwork'].update(attempts=2,browser_fallback=dict(policy=api.FALLBACK_POLICY,
            asset_id=saved['api_artwork']['asset_id'],source_sha256=saved['api_artwork']['source_sha256']))
        write(db,saved)
    assert worker.tick()
    assert prep.read(1)['api_artwork']['phase']=='browser_fallback'
    assert prep.read(1)['status']==api.FALLBACK_WAITING
    assert api.FALLBACK_WAITING not in ('Awaiting browser upload','API artwork waiting','API artwork uploading','Needs review')
    assert supplier.writes==['ingest','rejected_patch']
def test_second_worker_cannot_update_an_order_during_the_first_lease(ready):
    _,supplier=ready;attach=supplier.attach
    def overlap(*args):
        assert worker.tick() is False
        return attach(*args)
    supplier.attach=overlap
    assert worker.tick() and supplier.writes==['ingest','patch']


def test_reset_cannot_discard_an_inflight_api_receipt(ready,monkeypatch):
    _,supplier=ready;attach=supplier.attach
    from prodigi_reset import reset_order
    def overlap(*args):
        with pytest.raises(ValueError,match='must reconcile'):reset_order({'id':'owner'},1)
        return attach(*args)
    supplier.attach=overlap
    assert worker.tick() and supplier.writes==['ingest','patch']


def test_global_routing_waits_for_real_canary_artwork_and_dashboard_qa(ready):
    db,_=ready
    with db() as conn,conn.cursor() as q:
        q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',
            (json.dumps(dict(enabled=False,canary_allocation=1,activate_after_qa=True)),worker.SETTING))
    assert worker.tick()
    config=worker.setting()
    assert config.get('accepted_at') and config['enabled'] is False
    saved=prep.read(1);saved['dashboard_qa']={'verified':True};write(db,saved)
    worker.activate_after_proof()
    assert worker.setting()['enabled'] is True


def test_ready_canary_does_not_wait_behind_legacy_preparation_scans(ready):
    db,supplier=ready
    saved=prep.read(1);saved['status']='Queued';write(db,saved)
    with db() as conn,conn.cursor() as q:
        q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',
            (json.dumps(dict(enabled=False,canary_allocation=1)),worker.SETTING))
    assert worker.tick() and supplier.writes==['ingest','patch']


def test_api_dispatch_is_not_blocked_by_a_running_legacy_recovery_pass(monkeypatch):
    import orders_reconciliation as legacy
    calls=[]
    monkeypatch.setattr(worker,'kick',lambda:calls.append('api'))
    assert legacy._gate.acquire(blocking=False)
    try:assert legacy.kick() is False
    finally:legacy._gate.release()
    assert calls==['api']


def test_source_change_before_patch_loses_the_durable_fence(ready,monkeypatch):
    db,supplier=ready;verify=api.verify_asset
    def changed(*args):
        result=verify(*args)
        saved=prep.read(1);saved['snapshot']['output']['sha256']='f'*64;write(db,saved)
        return result
    monkeypatch.setattr(api,'verify_asset',changed)
    assert worker.tick() is False
    assert supplier.writes==['ingest']
    assert not prep.read(1).get('browser')


def test_owner_recheck_retains_the_original_unresolved_operation(ready,monkeypatch):
    db,_=ready
    saved=prep.read(1);saved.update(status='Needs review',api_artwork=dict(policy=api.POLICY,phase='ingest_intent',asset_id='pinned',source_sha256=saved['snapshot']['output']['sha256']))
    write(db,saved);monkeypatch.setattr(worker,'kick',lambda:False)
    worker.recheck({'id':'owner'},1)
    current=prep.read(1)
    assert current['status']=='API artwork waiting'
    assert {k:v for k,v in current['api_artwork'].items() if k!='retry_at'}==saved['api_artwork']


@pytest.mark.parametrize('blocked',[None,'hold','unknown_checkpoint','other_error','submission'])
def test_draft_only_preflight_failure_recovers_once_without_discarding_intents(ready,blocked):
    db,supplier=ready
    supplier.data.update(status='paused',allowedActions=['update','resume'])
    saved=prep.read(1)
    saved.update(status='Needs review',message='API artwork updates require an editable draft; existing supplier holds are preserved.',
        api_artwork=dict(recoveries=1,retry_at='2020-01-01T00:00:00+00:00'),
        last_failure=dict(code='api.artwork.ValueError'))
    if blocked=='hold':supplier.data['issues']=[{'code':'payment_required'}]
    if blocked=='unknown_checkpoint':saved['api_artwork']['asset_id']='unknown'
    if blocked=='other_error':saved['message']='Different safety block'
    if blocked=='submission':saved['submission']={'intent_at':'synthetic'}
    write(db,saved)
    assert worker.tick() is (blocked is None)
    current=prep.read(1)
    if blocked is None:
        assert current['api_artwork']['phase']=='verified'
        assert current['api_artwork']['edit_window_recovery_policy']=='shared-editable-order-v1'
        assert supplier.writes==['ingest','patch']
    else:assert supplier.writes==[]
    assert worker.tick() is False


def test_known_prepatch_original_mismatch_automatically_reads_the_same_asset(ready):
    db,supplier=ready;supplier.lost='ingest'
    assert worker.tick() is False
    saved=prep.read(1);saved.update(status='Needs review',message='Supplier artwork does not match the exact archived numbered JPG.')
    saved['api_artwork'].update(asset_id=supplier.original['id'],retry_at='2020-01-01T00:00:00+00:00')
    write(db,saved);supplier.lost=None
    assert worker.tick()
    assert supplier.writes==['ingest','patch'] and prep.read(1)['browser']['verified']
    assert prep.read(1)['api_artwork']['original_read_recovery_policy']=='same-asset-read-v1'


def test_restart_reclaims_expired_order_lease_and_reconciles_existing_ingestion(ready):
    db,supplier=ready;supplier.lost='ingest'
    assert worker.tick() is False
    saved=prep.read(1);saved['api_artwork']['retry_at']='2020-01-01T00:00:00+00:00';write(db,saved)
    with db() as conn,conn.cursor() as q:
        q.execute("INSERT INTO app_settings(key,value) VALUES('orders_api_artwork_lease:99',%s::jsonb)",
            (json.dumps(dict(owner='dead-worker',until='2999-01-01T00:00:00+00:00')),))
    assert worker.tick() is False and supplier.writes==['ingest']
    with db() as conn,conn.cursor() as q:
        q.execute("UPDATE app_settings SET value=jsonb_set(value,'{until}',%s::jsonb) WHERE key='orders_api_artwork_lease:99'",
            (json.dumps('2020-01-01T00:00:00+00:00'),))
    supplier.lost=None
    assert worker.tick() and prep.read(1)['browser']['verified']
    assert supplier.writes==['ingest','patch']


@pytest.mark.parametrize('stranded',[False,True,'missing','wrapped','reviewed'])
def test_rejected_import_save_confirmed_empty_reuses_one_original(ready,monkeypatch,stranded):
    import prodigi_browser as browser
    from test_prodigi_missing_save_recovery import ago,observe_twice
    from test_prodigi_browser import render_url
    db,supplier,old,options=claim_rejected(ready,monkeypatch,True,quoted=True)
    asset=old['library_asset_id']
    browser.permit(KEY,old['token'],old['sha256'],asset,held_order='99')
    item=supplier.data['items'][0]
    item.pop('unitPrice')
    item.pop('lineTotal')
    item['assets']=[]
    assert browser.finish(KEY,old['token'],'save')['status']=='Needs review'
    saved=prep.read(1)
    saved['browser']['save_permitted_at']=ago(120)
    supplier.original.update(dimensions=dict(widthPx=4200,heightPx=5940),sizeBytes=saved['snapshot']['output']['bytes'])
    write(db,saved)
    observe_twice(db)
    assert browser.recover_saved_uploads({'id':'owner'})==1
    saved=prep.read(1)
    assert saved['upload_recovery']['asset_id']==asset
    # A late supplier attachment, a different retained file, or missing
    # evidence must never grant a new Save, even with a matching error label.
    for section,field,bad in [
        ('upload_recovery','asset_id','other'),('upload_recovery','source_sha256','other'),
        ('missing_save_recovery','slots_hash','other'),('missing_save_recovery','attempts',2),
        ('missing_save_recovery','business_hash','other'),('reset_authorisation','generation','other'),
        ('api_artwork','target_assets',[]),('api_artwork','item_update_rejected',500)]:
        changed=deepcopy(saved)
        changed[section][field]=bad
        with pytest.raises(ValueError):
            api.fallback_original(changed,supplier,saved['snapshot'],supplier.data,item)
    late=dict(item,assets=[dict(url='https://fixture/late')])
    with pytest.raises(ValueError):
        api.fallback_original(saved,supplier,saved['snapshot'],dict(supplier.data,items=[late]),late)
    if stranded:
        saved.update(status='Needs review',message='Verified API original attachment changed; no Save was authorised.')
        if stranded in ('missing','wrapped','reviewed'):
            saved['message']=browser.EMPTY_HOLD_REVIEW
            supplier.data['issues']=[dict(code='fulfilment_issue',message='ValidationFailed : items[0].assets.value: MissingRequiredAssets.')]
            if stranded=='wrapped':
                saved['message']=browser.MISSING_HOLD_REVIEW
                supplier.data['issues'][0].update(field='order',message='Order submission failed. Detail: ValidationFailed : items[0].assets.value: MissingRequiredAssets.')
            if stranded=='reviewed':
                supplier.data['issues'][0]['message']+=' [abcdefghijklmnop]'
                saved['missing_slot_review']=dict(at=prep.now(),reason='items[0].assets.value: MissingRequiredAssets',
                    order_id='99',item_id='88',generation=saved['reset_generation'],asset_id=asset,source_sha256=old['sha256'])
                assert browser.reviewed_missing_slot(saved,supplier.data)
                for key in saved['missing_slot_review']:
                    changed=deepcopy(saved)
                    changed['missing_slot_review'][key]='other'
                    assert not browser.reviewed_missing_slot(changed,supplier.data)
        write(db,saved)
    plan=browser.claim(**options,upload_recovery_supported=True)
    assert plan,prep.read(1)['message']
    assert plan['fresh_empty_item'] and plan['library_asset_id']==asset and not plan.get('replace_artwork')
    assert plan['token']!=old['token']
    with pytest.raises(PermissionError):browser.permit(KEY,old['token'],old['sha256'],asset,held_order='99')
    with monkeypatch.context() as patch:
        patch.setattr('prodigi_retained_original.verify',lambda *_:'different-original')
        with pytest.raises(ValueError,match='selected original'):
            browser.permit(KEY,plan['token'],plan['sha256'],asset,held_order='99')
    if stranded in ('missing','wrapped','reviewed'):
        problem=supplier.data['issues']
        supplier.data['issues']=[dict(code='payment_required')]
        with pytest.raises(ValueError,match='payment_required'):
            browser.permit(KEY,plan['token'],plan['sha256'],asset,held_order='99')
        supplier.data['issues']=problem
    assert browser.permit(KEY,plan['token'],plan['sha256'],asset,held_order='99')=={'permitted':True}
    with pytest.raises(ValueError):browser.permit(KEY,plan['token'],plan['sha256'],asset,held_order='99')
    if stranded!='reviewed':
        supplier.data['issues']=[]
    else:
        receipt=prep.read(1)
        assert browser.held_save_receipt(receipt)
        receipt.update(status='Needs review',message='Unrecognised supplier validation format (validationfailed items 0 assets value missingrequiredassets word16, expected field).')
        for stage in ('save','readback'):
            receipt['browser']['last_stage']=stage
            assert browser.saved_readback_candidate(receipt)
        receipt['browser']['last_stage']='orientation'
        assert not browser.saved_readback_candidate(receipt)
        receipt['browser']['retained_asset_id']='other'
        assert not browser.held_save_receipt(receipt)
    supplier.data['items'][0]['assets']=[dict(printArea='default',url=render_url(image=supplier.original['url']))]
    browser.finish(KEY,plan['token'])
    result=prep.read(1)
    if stranded=='reviewed':
        assert result['status']=='Needs review' and not result['checks']['final_check']
        assert not result.get('dashboard_qa') and result['browser']['verified']
    assert result['api_artwork']['phase']=='verified',result['message']
    assert not result.get('submission') and supplier.writes==['ingest','rejected_patch']


@pytest.mark.parametrize('issue',[
    dict(code='payment_required',message='MissingRequiredAssets'),
    dict(code='fulfilment_issue',message='items[1].assets.value: MissingRequiredAssets.'),
    dict(code='fulfilment_issue',message='MissingRequiredAssets. Address invalid'),
    dict(code='fulfilment_issue',message='Payment failed. items[0].assets.value: MissingRequiredAssets.'),
    dict(code='asset_missing',field='items[1].assets'),dict(code='other'),None])
def test_only_exact_missing_artwork_can_be_repaired_under_hold(issue):
    from prodigi_browser import missing_asset_hold
    order=dict(status='on_hold',items=[{}],issues=[issue])
    assert not missing_asset_hold(order)
    order['issues']=[dict(code='asset_missing')]
    assert missing_asset_hold(order)
    order['issues'].append(issue)
    assert not missing_asset_hold(order)


@pytest.mark.parametrize('suffix',[' (400)','\n','\\n',' [422].','<br/>',' (error)'])
def test_missing_asset_validation_suffix(suffix):
    from prodigi_browser import missing_asset_hold
    detail='ValidationFailed : items[0].assets.value: MissingRequiredAssets.'
    order=dict(status='on_hold',items=[{}],issues=[dict(code='fulfilment_issue',message=detail+suffix)])
    assert missing_asset_hold(order)
    order['issues'][0]['message']=detail+' Payment'
    assert not missing_asset_hold(order)


@pytest.mark.parametrize('suffix,expected',[
    ('a12345c7d90123fe',True),('SubmissionFailed',True),('CardChargeFailed',False),('payment123456789',False),('address123456789',False),
    ('a12345c7d90123fe. Payment failed',False),('a12345c7d90123fe items[1]',False)])
def test_scoped_missing_image_reference(suffix,expected):
    from prodigi_browser import missing_asset_hold
    issue=dict(code='fulfilment_issue',message='ValidationFailed : items[0].assets.value: MissingRequiredAssets. '+suffix)
    order=dict(status='on_hold',items=[{}],issues=[issue])
    assert not missing_asset_hold(order)
    assert missing_asset_hold(order,reviewed=True) is expected
