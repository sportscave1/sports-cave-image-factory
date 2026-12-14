"""Synthetic certificate-only recovery; no live network or supplier writes."""
from types import SimpleNamespace
import sys
import pytest
import prodigi_preparation as prep
import prodigi_submission as submission
import prodigi_status_sync as sync
import orders_external_certificates as recovery
from test_prodigi_external_status import external
from test_prodigi_preparation import store
from test_auto_editions_jobs import database


@pytest.fixture
def job(external,monkeypatch):
    _,_,provider=external
    sync.reconcile_external()
    # Production polls run on a later cycle. Make that expiry explicit so the
    # test is independent of submillisecond Python/disposable-Postgres clocks.
    value=prep.read(1);value['submission']['lease_until']='2000-01-01T00:00:00+00:00'
    with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    monkeypatch.setattr('orders_automatic.owner',lambda:{'id':'synthetic-admin'})
    monkeypatch.setattr(recovery,'validate_allocation',lambda _:None)
    return provider


def test_certificate_only_completion_is_idempotent_and_preserves_unconfirmed_qa(job,monkeypatch):
    calls=[]
    def upload(value,**kw):
        assert kw=={'record_qa':False} and value['checks']=={}
        calls.append(value['allocation_id']);return 'https://cdn.shopify.com/cert.pdf'
    monkeypatch.setattr(submission,'complete_certificate',upload)
    recovery.tick();recovery.tick()
    value=prep.read(1)
    assert calls==[1] and value['status']=='Submitted'
    assert value['external_certificate']['state']=='Complete' and value['checks']=={}
    assert value['certificate_url'].endswith('cert.pdf') and not job.writes
    sync.refresh(value,job.data,lambda _:None)
    assert 'certificate uploaded' in value['message'] and 'QA remains unconfirmed' in value['message']


def test_failure_backs_off_and_retries_without_repeating_fulfilment(job,monkeypatch):
    calls=[]
    def fail(*a,**kw):calls.append('attempt');raise TimeoutError('synthetic')
    monkeypatch.setattr(submission,'complete_certificate',fail)
    recovery.tick();recovery.tick()
    assert calls==['attempt'] and prep.read(1)['external_certificate']['state']=='Retry pending'
    with prep.connect() as c,c.cursor() as q:
        q.execute("UPDATE app_settings SET value=jsonb_set(value,'{external_certificate,next_at}',to_jsonb('2000-01-01T00:00:00+00:00'::text)) WHERE key='prodigi_prepare:1'")
    monkeypatch.setattr(submission,'complete_certificate',lambda *a,**kw:'https://cdn.shopify.com/retried.pdf')
    recovery.tick()
    assert prep.read(1)['external_certificate']['attempts']==2 and not job.writes


@pytest.mark.parametrize('fault',['assets','allocation'])
def test_changed_identity_cannot_generate_a_certificate(job,monkeypatch,fault):
    if fault=='assets':job.data['items'][0]['assets'][0]['url']='https://fixture/changed'
    else:
        def changed(_):raise ValueError('Allocation changed')
        monkeypatch.setattr(recovery,'validate_allocation',changed)
    monkeypatch.setattr(submission,'complete_certificate',lambda *a,**kw:pytest.fail('No certificate authority'))
    recovery.tick()
    assert prep.read(1)['external_certificate']['state']=='Retry pending'
    assert not prep.read(1).get('certificate_url') and not job.writes


def test_a_concurrent_advance_cannot_be_overwritten(job,monkeypatch):
    def upload(*a,**kw):
        value=prep.read(1);value['new_generation']='preserve'
        with prep.connect() as c,c.cursor() as q:prep.save(q,value)
        return 'https://cdn.shopify.com/cert.pdf'
    monkeypatch.setattr(submission,'complete_certificate',upload)
    recovery.tick()
    saved=prep.read(1)
    assert saved.get('new_generation')=='preserve' and not saved.get('certificate_url'),saved.get('external_certificate')


def test_a_tracking_lease_defers_certificate_recovery(job,monkeypatch):
    value=prep.read(1);value['submission']['lease_until']=recovery.after(300)
    with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    monkeypatch.setattr(submission,'complete_certificate',lambda *a,**kw:pytest.fail('Tracker owns lease'))
    recovery.tick()
    assert not prep.read(1).get('external_certificate')


def test_existing_url_is_confirmed_once_by_the_independent_certificate_flow(job,monkeypatch):
    value=prep.read(1);value['certificate_url']='https://cdn.shopify.com/existing.pdf'
    with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    calls=[]
    monkeypatch.setattr(submission,'complete_certificate',lambda *a,**kw:(calls.append(kw) or value['certificate_url']))
    recovery.tick();recovery.tick()
    assert calls==[{'record_qa':False}] and prep.read(1)['external_certificate']['state']=='Complete'


def test_owner_authority_is_required(job,monkeypatch):
    monkeypatch.setattr('orders_automatic.owner',lambda:None)
    recovery.tick()
    assert not prep.read(1).get('external_certificate')


def test_interrupted_upload_claim_is_recovered_after_lease_expiry(job,monkeypatch):
    value=prep.read(1)
    value['submission']['lease_until']='2000-01-01T00:00:00+00:00'
    value['external_certificate']=dict(state='Uploading',token='old',attempts=1,next_at='2000-01-01T00:00:00+00:00')
    with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    monkeypatch.setattr(submission,'complete_certificate',lambda *a,**kw:'https://cdn.shopify.com/cert.pdf')
    recovery.tick()
    saved=prep.read(1)
    assert saved['external_certificate']['state']=='Complete' and saved['external_certificate']['attempts']==2
    assert saved['external_certificate']['token']!='old' and not job.writes


@pytest.mark.parametrize('fault',[None,'number','line','variant','cancelled','invalid'])
def test_certificate_identity_is_checked_against_current_ledger(monkeypatch,fault):
    from auto_editions_store import Preparations
    unit=dict(id=1,allocation_valid=True,identity_enforced=True,status='assigned',allocation_index=1,
        shopify_order_id='123',shopify_line_item_id='456',shopify_variant_id='9',
        shopify_product_gid='gid://shopify/Product/7',edition_number=34,edition_total=100)
    value=dict(allocation_id=1,snapshot={'identity':dict(allocation_id=1,ordinal=1,order_id='123',
        line_id='456',variant_id='9',number=34,total=100,source={'product_gid':'gid://shopify/Product/7'})})
    if fault=='number':unit['edition_number']=35
    if fault=='line':unit['shopify_line_item_id']='other'
    if fault=='variant':unit['shopify_variant_id']='other'
    if fault=='cancelled':unit['cancelled_at']='2026-01-01'
    if fault=='invalid':unit['allocation_valid']=False
    monkeypatch.setattr(Preparations,'unit',lambda *a:(unit,None))
    if fault:
        with pytest.raises(ValueError,match='identity changed'):recovery.validate_allocation(value)
    else:assert recovery.validate_allocation(value)==unit


def test_certificate_complete_renders_without_claiming_fulfilment_or_qa_complete():
    import orders_prodigi_grid as grid
    saved=dict(status='Submitted',certificate_url='https://cdn.shopify.com/cert.pdf',checks={},
        external_certificate={'state':'Complete'},submission={'observed_external':True,'supplier_status':'in_production'})
    row=grid.payload_rows([{'edition_order_id':1,'prodigi':'Pending'}],[{'prodigi':'Pending'}],{'1':saved},allowed=False)[0]
    assert row['certificate_complete'] and row['certificate'].endswith('allocation_id=1')
    assert row['cells']['prodigi']=='Pending' and saved['checks']=={}


@pytest.mark.parametrize('synced',[True,False,None])
def test_external_certificate_upload_never_writes_qa_dispatch(monkeypatch,synced):
    unit=dict(shopify_order_id='123',shopify_line_item_id='456',edition_number=12,edition_total=100)
    row=dict(unit,edition_order_id=1)
    monkeypatch.setattr(recovery,'validate_allocation',lambda _:unit)
    monkeypatch.setitem(sys.modules,'os_pages',SimpleNamespace(
        prodigi_find_order_rows_from_cache=lambda _ :([row],None),
        bump_supabase_cache_version=lambda *a:None))
    monkeypatch.setitem(sys.modules,'certificate_job',SimpleNamespace(
        run_certificate_job_with_timeout=lambda *a,**kw:dict(ok=True,metafields_synced=synced,record={'certificate_pdf_url':'https://cdn.shopify.com/cert.pdf'})))
    monkeypatch.setitem(sys.modules,'supabase_backend',SimpleNamespace())
    value={'allocation_id':1,'snapshot':{'order_reference':'#SC123'}}
    if synced is True:assert submission.complete_certificate(value,record_qa=False).endswith('cert.pdf')
    else:
        with pytest.raises(ValueError,match='not confirmed'):submission.complete_certificate(value,record_qa=False)
    row['edition_number']=13
    with pytest.raises(ValueError,match='differs'):submission.complete_certificate({'allocation_id':1,'snapshot':{'order_reference':'#SC123'}},record_qa=False)


def test_download_failure_at_certificate_readback_preserves_warning(job, monkeypatch):
    job.data['items'][0]['assets'][0]['status'] = 'FailedToDownload'
    monkeypatch.setattr(submission, 'complete_certificate', lambda *a, **kw: pytest.fail('unsafe upload'))
    recovery.tick()
    value = prep.read(1)
    assert value['status'] == 'Needs review' and 'failed to download' in value['message']
    assert not job.writes and not value.get('certificate_url')


def test_first_observation_of_failed_asset_does_not_authorise_certificate(external):
    _, _, provider = external
    provider.data['items'][0]['assets'][0]['status'] = 'FailedToDownload'
    sync.reconcile_external()
    value = prep.read(1)
    assert value['submission']['finalised'] and value['status'] == 'Needs review'
    assert value['supplier_sync']['artwork_issue']['kind'] == 'artwork_download'
    assert not provider.writes


def test_first_external_read_cannot_pin_a_manual_replacement(external):
    _,_,provider=external
    provider.data['items'][0]['assets'][0]['url']='https://fixture/different'
    sync.reconcile_external()
    value=prep.read(1)
    assert value['status']=='Needs review' and not value['submission']['artwork_checkpoint']['matched']
    assert value['supplier_sync']['artwork_issue']['kind']=='external_artwork_changed'
    assert not value.get('certificate_url') and not provider.writes


def test_stale_certificate_claim_stops_before_upload(job,monkeypatch):
    def change(_):
        saved=prep.read(1)
        saved['new_generation']=True
        with prep.connect() as c,c.cursor() as q:prep.save(q,saved)
    monkeypatch.setattr(recovery,'validate_allocation',change)
    monkeypatch.setattr(submission,'complete_certificate',lambda *a,**kw:pytest.fail('lease lost'))
    recovery.tick()
    assert prep.read(1)['new_generation'] and not job.writes


def test_sibling_download_failure_defers_certificate_without_replay(job,monkeypatch):
    from copy import deepcopy
    sibling=deepcopy(job.data['items'][0])
    sibling.update(id='different',merchantReference='other')
    sibling['assets'][0]['status']='error'
    job.data['items'].append(sibling)
    monkeypatch.setattr(submission,'complete_certificate',lambda *a,**kw:pytest.fail('unresolved sibling'))
    recovery.tick()
    assert not prep.read(1).get('certificate_url') and not job.writes
