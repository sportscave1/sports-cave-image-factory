"""Synthetic production readbacks must never create another upload/submit/PDF."""
from copy import deepcopy
import json
import pytest
import requests
import prodigi_preparation as prep
import prodigi_reset as reset
import prodigi_status_sync as sync
import prodigi_submission as submission
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_dashboard_qa import fixture


@pytest.fixture
def external(store,monkeypatch):
    monkeypatch.setattr(requests.sessions.Session,'request',lambda *a,**k:pytest.fail('Live network forbidden'))
    value,snap,provider,_=fixture()
    value.update(status='Needs review',message='Existing supplier artwork requires an explicit full Reset.')
    provider.data['status']='in_production'
    provider.data['shipments']=[{'id':'synthetic-shipment'}]
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(prep,'resolve',lambda _:deepcopy(snap))
    monkeypatch.setattr(prep,'Client',lambda:provider)
    monkeypatch.setattr('prodigi_full_qa.live_enabled',lambda:False)
    with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    return value,snap,provider


def test_reset_observes_production_instead_of_resetting_or_certifying(external):
    old,snap,p=external;before=deepcopy(p.data)
    value=reset.reset_order({'id':'owner'},1)
    assert value['status']=='Submitted' and value['submission']['observed_external']
    assert value['submission']['finalised'] and value['checks']=={}
    assert not value.get('reset_generation') and not value.get('certificate_url')
    assert not p.writes and p.data==before
    with prep.connect() as c,c.cursor() as q:
        q.execute("SELECT value FROM app_settings WHERE key LIKE 'prodigi_external_history:1:%%'")
        assert q.fetchone()['value']['status']=='Needs review'
        q.execute("SELECT value FROM app_settings WHERE key='prodigi_submit_order:99'")
        assert q.fetchone()['value']['observed_external']
    with pytest.raises(ValueError,match='submission intent'):reset.reset_order({'id':'owner'},1)
    # The editable-draft guard stays in force for every actual writer.
    with pytest.raises(ValueError,match='unpaid editable'):prep.validate_order(p.data,snap,'99','88')


def test_passive_read_discovers_external_production_without_owner_reset(external):
    _,_,p=external;reads=[]
    def read(oid):reads.append(oid);return p.data
    p.order=read
    sync.reconcile_external();sync.reconcile_external()
    value=prep.read(1)
    assert reads==['99'] and value['status']=='Submitted' and value['checks']=={}
    assert not p.writes and not value.get('certificate_url')


@pytest.mark.parametrize('state',['draft','paused','on_hold','cancelled','failed'])
def test_only_confirmed_production_can_retire_a_failed_draft(external,state):
    _,_,p=external;p.data['status']=state
    sync.reconcile_external()
    value=prep.read(1)
    assert value['status']=='Needs review' and not value.get('submission') and not p.writes


@pytest.mark.parametrize('change',[
    lambda p:p.data.update(id='other'),
    lambda p:p.data.update(merchantReference='other'),
    lambda p:p.data['items'][0].update(id='other'),
    lambda p:p.data['items'][0].update(merchantReference='other'),
    lambda p:p.data['items'][0].update(quantity=2),
    lambda p:p.data['items'][0].update(sku='WRONG'),
    lambda p:p.data['items'][0]['attributes'].update(color='Black'),
    lambda p:p.data['items'][0].update(assets=[]),
    lambda p:p.data['items'][0]['assets'][0].pop('url'),
    lambda p:p.data['items'].append(deepcopy(p.data['items'][0])),
])
def test_wrong_or_ambiguous_unit_is_never_adopted(external,change):
    _,_,p=external;change(p)
    with pytest.raises(ValueError):sync.reconcile_external()
    value=prep.read(1)
    assert value['status']=='Needs review' and not value.get('submission') and not p.writes


def test_reset_or_worker_advance_during_get_cannot_be_overwritten(external):
    _,_,p=external
    def read(_):
        value=prep.read(1);value.update(status='Queued',reset_generation='new-generation')
        with prep.connect() as c,c.cursor() as q:prep.save(q,value)
        return p.data
    p.order=read;sync.reconcile_external()
    value=prep.read(1)
    assert value['status']=='Queued' and value['reset_generation']=='new-generation' and not value.get('submission')


def test_existing_submission_fence_cannot_be_replaced(external):
    with prep.connect() as c,c.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
            ('prodigi_submit_order:99',json.dumps({'allocation_id':2,'intent_at':prep.now()})))
    sync.reconcile_external()
    assert prep.read(1)['status']=='Needs review' and not prep.read(1).get('submission')


def test_tracking_external_shipping_never_runs_submit_qa_or_certificate(external):
    _,_,p=external;sync.reconcile_external();value=prep.read(1)
    p.data['status']='completed'
    p.submit=lambda _:pytest.fail('Never repeat submission')
    result=submission.run(value,p,lambda _:pytest.fail('Never run QA'),lambda _:None,
        certificate=lambda _:pytest.fail('Never invent certificate authority'),may_post=True)
    assert result['status']=='Submitted' and result['submission']['supplier_status']=='completed'
    assert result['checks']=={} and not result.get('certificate_url') and not p.writes


def test_changed_external_artwork_cannot_silently_pass_tracking(external):
    _,_,p=external;sync.reconcile_external();value=prep.read(1)
    p.data['items'][0]['assets'][0]['url']='https://fixture/different'
    original=value['submission']['assets_hash']
    p.data['status']='on_hold'
    sync.refresh(value,p.data,lambda _:None)
    assert value['status']=='Needs review' and value['submission']['supplier_status']=='on_hold'
    assert value['supplier_sync']['artwork_issue']['active'] and value['submission']['assets_hash']==original
    assert not p.writes
    assert value['checks']=={} and not value.get('certificate_url')


@pytest.mark.parametrize('state',['on_hold','paused','cancelled','failed'])
def test_later_supplier_stop_is_observed_without_replaying_fulfilment(external,state):
    _,_,provider=external;sync.reconcile_external();value=prep.read(1)
    value.update(certificate_url='https://cdn.shopify.com/synthetic-cert.pdf',external_certificate={'state':'Complete'})
    provider.data['status']=state
    saved=[];sync.refresh(value,provider.data,lambda v:saved.append(deepcopy(v)))
    assert saved[-1]['submission']['supplier_status']==state
    assert value['supplier_sync']['status']==state and not value['supplier_sync'].get('delayed')
    assert value['certificate_url'].endswith('synthetic-cert.pdf') and value['checks']=={}
    assert not provider.writes and value['submission']['observed_external']
    if state in {'cancelled','failed'}:
        assert value['status']=='Needs review' and 'fulfilment will not repeat' in value['message']
    else:
        assert value['status']=='Submitted' and 'production confirmed' not in value['message'].lower()


@pytest.mark.parametrize('state',['draft','unknown'])
def test_external_regression_or_unknown_state_cannot_replace_last_confirmed_status(external,state):
    _,_,provider=external;sync.reconcile_external();value=prep.read(1);before=deepcopy(value)
    provider.data['status']=state
    with pytest.raises(ValueError):sync.refresh(value,provider.data,lambda _:pytest.fail('Do not persist an unconfirmed state'))
    assert value==before and not provider.writes


def test_passive_tracking_stops_after_external_cancellation(external,monkeypatch):
    _,_,provider=external;sync.reconcile_external();value=prep.read(1)
    value['submission']['lease_until']='2000-01-01T00:00:00+00:00'
    value['supplier_sync']['next_at']='2000-01-01T00:00:00+00:00'
    with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    provider.data['status']='cancelled';reads=[]
    def read(oid):reads.append(oid);return provider.data
    provider.order=read;monkeypatch.setattr(submission,'kick',lambda:None)
    sync.tick();sync.tick()
    value=prep.read(1)
    assert reads==['99'] and value['status']=='Needs review'
    assert value['submission']['supplier_status']=='cancelled' and not provider.writes


def test_corrupted_saved_source_cannot_be_adopted(external):
    value,_,_=external;value['snapshot']['number']=99
    with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    with pytest.raises(ValueError,match='source changed'):sync.reconcile_external()
    assert not prep.read(1).get('submission')


def test_network_outage_backs_off_without_clearing_failure(external):
    _,_,p=external;reads=[]
    def fail(oid):reads.append(oid);raise ValueError('Synthetic outage')
    p.order=fail;sync.reconcile_external();sync.reconcile_external()
    value=prep.read(1)
    assert reads==['99'] and value['status']=='Needs review' and not value.get('submission')


def test_normal_tracking_tick_also_reconciles_external_failures(external,monkeypatch):
    monkeypatch.setattr(submission,'kick',lambda:None)
    sync.tick()
    value=prep.read(1)
    assert value['status']=='Submitted' and value['submission']['observed_external']
    assert value['checks']=={} and not value.get('certificate_url')


@pytest.mark.parametrize('state',['paused','on_hold','submitted'])
def test_recent_held_save_tracks_manual_release_without_replay(external,state):
    value,_,p=external
    value.update(browser=dict(started=True,hold_verified_at=prep.now(),last_stage='readback',
                              save_permitted_at=prep.now()),saved_readback_retry_at=sync.after(600))
    with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    p.data['status']=state
    sync.reconcile_external()
    waiting=prep.read(1)
    assert waiting['status']=='Needs review' and not waiting.get('submission')
    assert sync.after(0)<waiting['supplier_sync']['next_at']<sync.after(65)
    waiting['supplier_sync']['next_at']=sync.after(-1)
    with prep.connect() as c,c.cursor() as q:prep.save(q,waiting)
    p.data['status']='in_production'
    sync.reconcile_external()
    tracked=prep.read(1)
    assert tracked['submission']['observed_external'] and tracked['checks']=={}
    assert 'saved_readback_retry_at' not in tracked and not p.writes


@pytest.mark.parametrize('change',[dict(started=False),dict(verified=True),dict(last_stage='orientation'),
    dict(hold_verified_at=None),dict(save_permitted_at='invalid'),dict(save_permitted_at=sync.after(-3700))])
def test_no_fast_tracking_for_other_failures(change):
    receipt=dict(started=True,hold_verified_at=prep.now(),last_stage='save',save_permitted_at=prep.now())
    assert not sync.recent_held_save(dict(browser={**receipt,**change}))


def test_external_download_progress_preserves_exact_asset_identity(external):
    _,_,p=external
    p.data['items'][0]['assets'][0]['status']='NotYetDownloaded'
    sync.reconcile_external()
    v=prep.read(1)
    p.data['items'][0]['assets'][0]['status']='FailedToDownload'
    p.data['status']='on_hold'
    sync.refresh(v,p.data,lambda _:None)
    assert v['status']=='Needs review' and v['supplier_sync']['artwork_issue']['active']
    p.data['items'][0]['assets'][0]['status']='Downloaded'
    p.data['status']='in_production'
    sync.refresh(v,p.data,lambda _:None)
    assert v['status']=='Submitted' and v['submission']['supplier_status']=='in_production'
    assert not p.writes


def test_acknowledged_external_replacement_only_matches_that_file(external):
    _,_,p=external
    sync.reconcile_external()
    v=prep.read(1)
    v.update(certificate_url='https://fixture/cert.pdf',external_certificate={'state':'Complete'})
    asset=p.data['items'][0]['assets'][0]
    asset.update(url='https://fixture/replacement',printArea='default',status='Success')
    for status,issues in [('FailedToDownload',[]),('NotYetDownloaded',[]),('Success',['problem'])]:
        asset['status']=status
        p.data['issues']=issues
        sync.refresh(v,p.data,lambda _:None)
        assert 'replacement_assets_hash' not in v['supplier_sync']['artwork_issue']
    p.data['issues']=[]
    sync.refresh(v,p.data,lambda _:None)
    assert v['status']=='Needs review'
    v['submission']['assets_hash']=v['supplier_sync']['artwork_issue']['replacement_assets_hash']
    sync.refresh(v,p.data,lambda _:None)
    assert v['status']=='Submitted' and not v['supplier_sync'].get('artwork_issue')
    assert v['certificate_url'].endswith('cert.pdf') and v['checks']=={}
    asset['url']='https://fixture/another'
    sync.refresh(v,p.data,lambda _:None)
    assert v['status']=='Needs review' and not p.writes
