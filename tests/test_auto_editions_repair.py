"""Repair queue contracts on disposable Postgres; no provider or Codex calls."""
import json
import uuid
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import pytest
import auto_editions_repair as repair
from tests.test_auto_editions_discovery import database,store,pglite_database,PID,register,tick,asset,rows

@pytest.fixture
def broken(store):
    d,sql=store
    sql.execute("ALTER TABLE auto_edition_onboarding ADD COLUMN IF NOT EXISTS replacement jsonb; ALTER TABLE auto_edition_onboarding ADD COLUMN IF NOT EXISTS reset_cancellation jsonb")
    sql.execute(Path('supabase/migrations/20261017001547_auto_editions_technical_completion.sql').read_text())
    sql.execute("CREATE TABLE IF NOT EXISTS app_settings(key text primary key,value jsonb)")
    register(store);tick(store,[asset()])
    sql.execute("CREATE TABLE edition_orders(id int,shopify_product_gid text,status text,allocation_valid boolean,identity_enforced boolean,invalidated_at timestamptz)")
    sql.execute("UPDATE auto_edition_onboarding SET status='Needs PSD Repair',reason='Exactly one visible, editable edition-number layer is required.' WHERE product_gid=%s",(PID,))
    return d,sql

def test_blocked_handoff_rearms_same_record_only_after_new_matching_review(broken,monkeypatch,tmp_path):
    import auto_editions as ae
    import auto_editions_role_evidence as roles
    d,sql=broken
    source=ae.source_identity(PID,asset())
    sql.execute("UPDATE auto_edition_onboarding SET priority=2,source=%s::jsonb WHERE product_gid=%s RETURNING updated_at",
                (json.dumps(source),PID))
    at=sql.fetchone()['updated_at'].isoformat()
    req=repair.request(d.connect,PID,'auto-editions-repair',str(uuid.uuid4()))
    with d.connect() as conn,conn.cursor() as cur:record=repair.latest(cur,PID)
    repair.checkpoint(d.connect,record,'Codex queued')
    handoff=repair.claim(d.connect)
    repair.returned(d.connect,PID,req['request_id'],handoff['handoff_token'],False,'Blocked')
    registry=tmp_path/'roles.json'
    monkeypatch.setattr(roles,'REGISTRY',registry)
    def proof(checkpoint):
        registry.write_text(json.dumps(dict(resolutions=[dict(source=source,exact_role_ids=True,recovery_checkpoint=checkpoint)])))
    with patch('auto_editions_recovery.native_runtime'),patch('auto_editions_recovery.resize_fix_available') as ready:
        ready.return_value=True
        proof('2020-01-01T00:00:00+00:00')
        assert not repair._resume_reviewed_handoff(sql)
        proof(at)
        ready.return_value=False
        assert not repair._resume_reviewed_handoff(sql)
        ready.return_value=True
        assert repair._resume_reviewed_handoff(sql)==1
        assert not repair._resume_reviewed_handoff(sql)
        current=repair.latest(sql,PID)
        assert current['id']==record['id'] and current['detail']['state']=='Queued'


def test_request_duplicate_is_durable_and_preserves_all_artwork_and_ledger(broken):
    d,sql=broken
    protected={t:deepcopy(rows(sql,t)) for t in ('edition_products','product_psd_mappings','auto_edition_onboarding','auto_edition_preparations','auto_edition_layouts')}
    first=repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    second=repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    assert second['duplicate'] and second['request_id']==first['request_id']
    assert len([r for r in rows(sql,'auto_edition_onboarding_audit') if r['event']==repair.EVENT])==1
    for t,before in protected.items():assert rows(sql,t)==before


@pytest.mark.parametrize('owner_requested',[True,False])
def test_unimported_packet_reprocess_requires_owner_repair_and_fresh_metadata(broken,owner_requested):
    from auto_editions_reset import UNIMPORTED_PACKET_FAILURE
    from types import SimpleNamespace
    import auto_editions as ae
    d,sql=broken
    source=ae.source_identity(PID,asset())
    sql.execute("UPDATE auto_edition_onboarding SET status='Blocked',reason=%s,source=%s::jsonb WHERE product_gid=%s",(UNIMPORTED_PACKET_FAILURE,json.dumps(source),PID))
    repair.request(d.connect,PID,'admin' if owner_requested else 'auto-editions-repair',str(uuid.uuid4()))
    reads=[]
    def metadata(*args,**kwargs):reads.append(args);return asset()
    assets=SimpleNamespace(token='synthetic',integration=SimpleNamespace(psd_open_metadata=metadata))
    with patch('auto_editions_runtime.storage',return_value=assets),patch('auto_editions_reset.Reset.request',return_value='Discovering') as reset,patch('worker_health_queue.submit'):
        assert repair.run_one(d.connect)
    assert len(reads)==1
    if owner_requested:
        assert reset.call_args.kwargs['expected_source']==source
        assert reset.call_args.kwargs['expected_checkpoint'][0] is None
        assert reset.call_args.kwargs['unimported'] is True
    else:reset.assert_not_called()

def test_request_refuses_wrong_mapping_and_anonymous_actor(broken):
    d,sql=broken
    with pytest.raises(PermissionError):repair.request(d.connect,PID,'',str(uuid.uuid4()))
    sql.execute("UPDATE product_psd_mappings SET dropbox_file_id='id:different'")
    with pytest.raises(ValueError,match='mapping'):repair.request(d.connect,PID,'admin',str(uuid.uuid4()))


@pytest.mark.parametrize('replacement',[None,{'stage':'Complete'}])
def test_completed_layout_conflict_rechecks_retained_package_once_without_native_export(broken,replacement):
    d,sql=broken
    repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    row=repair.snapshot(d.connect,PID)
    row.update(status='Blocked',technical_state='Failed',preparation_hash='a'*64,
        technical_reason='Conflicting retained layout. Use explicit reset/repair; no layout was replaced.',
        replacement=replacement)
    with patch.object(repair,'snapshot',return_value=row),patch('auto_editions_technical.Technical.retry',return_value=True) as retry,patch.object(repair,'handoff') as handoff:
        assert repair.run_one(d.connect)
        retry.assert_called_once_with(PID,'admin');handoff.assert_not_called()
        saved=[a for a in rows(sql,'auto_edition_onboarding_audit') if a['event']==repair.EVENT][0]
        assert saved['detail']['layout_retry_hash']=='a'*64 and saved['detail']['state']=='Waiting'
        sql.execute("UPDATE auto_edition_onboarding_audit SET detail=detail-'next_check' WHERE event=%s",(repair.EVENT,))
        with patch('auto_editions_role_evidence.resolution',return_value=None):assert repair.run_one(d.connect)
        retry.assert_called_once();handoff.assert_called_once()

def test_automatic_refresh_retries_once_with_matching_source_audit(broken):
    from auto_editions_onboarding_store import Queue
    d,sql=broken
    row=repair.snapshot(d.connect,PID)
    source=dict(product_gid=PID,file_id=row['file_id'],revision='rev',content_hash='b'*64)
    sql.execute("UPDATE auto_edition_onboarding SET source=%s::jsonb",(json.dumps(source),))
    repair.request(d.connect,PID,'auto-editions-repair',str(uuid.uuid4()))
    Queue.audit(sql,PID,'admin','refresh_upload_queued',dict(source=source,operation='op'))
    row.update(source=source,status='Blocked',technical_state='Failed',preparation_hash='a'*64,
        technical_reason='Retained layout is restricted or its technical evidence changed; explicit review is required.')
    with patch.object(repair,'snapshot',return_value=row),patch('auto_editions_technical.Technical.retry') as retry,patch.object(repair,'handoff'):
        assert repair.run_one(d.connect)
        sql.execute("UPDATE auto_edition_onboarding_audit SET detail=detail-'next_check' WHERE event=%s",(repair.EVENT,))
        with patch('auto_editions_role_evidence.resolution',return_value=None):assert repair.run_one(d.connect)
        retry.assert_called_once_with(PID,'auto-editions-repair')


@pytest.mark.parametrize('legacy', [True, False])
def test_structural_failure_handoff_is_claimed_once_and_fenced(broken, legacy):
    d,sql=broken;requested=repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    metadata=asset()
    from types import SimpleNamespace
    assets=SimpleNamespace(token='synthetic',integration=SimpleNamespace(psd_open_metadata=lambda *a,**k:metadata))
    with patch('auto_editions_runtime.storage',return_value=assets):assert repair.run_one(d.connect)
    if legacy:
        sql.execute("""UPDATE auto_edition_onboarding_audit SET detail=detail || '{"prompt":"<edition_repair_data>private"}'::jsonb
                       WHERE event=%s""",(repair.EVENT,))
    claimed=repair.claim(d.connect)
    assert claimed['request_id']==requested['request_id'] and repair.claim(d.connect) is None
    assert claimed['prompt'].startswith('AUTO EDITIONS ')
    assert 'Exactly one visible, editable edition-number layer is required.' in claimed['prompt']
    assert f"Job ID: {requested['request_id']}\n\nDiagnose the exact root cause" in claimed['prompt']
    assert '<edition_repair_data>' not in claimed['prompt'] and claimed['handoff_token'] not in claimed['prompt']
    with pytest.raises(ValueError,match='ownership'):repair.returned(d.connect,PID,claimed['request_id'],'wrong',True)
    repair.returned(d.connect,PID,claimed['request_id'],claimed['handoff_token'],False)
    with d.connect() as c,c.cursor() as cur:assert repair.latest(cur,PID)['detail']['state']=='Needs help'

def test_status_never_infers_success_and_hides_handoff_capability():
    view=dict(status='Failed',reason='bad source',actions=['retry'])
    result=repair.display(view,dict(state='Codex repairing',handoff_token='private'),writable=True)
    assert result['status']=='Repairing' and result['actions']==[] and 'handoff_token' not in result['repair']
    assert repair.display(view,None,writable=False)['actions']==[]
    assert repair.display(view,None,writable=True)['actions']==['repair']
    assert repair.display(dict(status='Cloud Ready'),dict(state='Complete'))['status']=='Cloud Ready'

def test_changed_mapping_stops_cloud_worker_without_retry(broken):
    d,sql=broken;repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    sql.execute("UPDATE product_psd_mappings SET dropbox_file_id='id:changed'")
    with patch('worker_health_queue.submit') as submit:
        repair.run_one(d.connect);submit.assert_not_called()
    assert repair.claim(d.connect) is None
    with d.connect() as c,c.cursor() as cur:assert repair.latest(cur,PID)['detail']['state']=='Needs help'

def test_queue_request_identity_cannot_cross_products_or_actors(broken):
    d,sql=broken;key=str(uuid.uuid4());repair.request(d.connect,PID,'admin',key)
    with pytest.raises(ValueError,match='another selection'):repair.request(d.connect,PID,'another-admin',key)

def test_repair_receipt_cannot_reopen_completed_request(broken):
    d,sql=broken;repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    with d.connect() as c,c.cursor() as cur:record=repair.latest(cur,PID)
    repair.checkpoint(d.connect,record,'Codex queued',prompt='scoped synthetic request')
    claim=repair.claim(d.connect)
    with d.connect() as c,c.cursor() as cur:record=repair.latest(cur,PID)
    repair.checkpoint(d.connect,record,'Complete','Real JPG verified')
    repair.returned(d.connect,PID,claim['request_id'],claim['handoff_token'],True)
    with d.connect() as c,c.cursor() as cur:assert repair.latest(cur,PID)['detail']['state']=='Complete'

def test_order_links_use_repair_and_repairing_without_enqueuing():
    import auto_editions_runtime as runtime
    from auto_editions_store import LayoutIndex
    from types import SimpleNamespace
    index=LayoutIndex();index.reasons[PID]='Needs PSD Repair'
    registry=SimpleNamespace(index=lambda **k:index)
    order=dict(id=42,shopify_product_gid=PID,shopify_variant_id='1')
    with patch.object(runtime,'enabled',return_value=True),patch.object(runtime,'stores',return_value=(registry,None)):
        url=runtime.download_links([order])['42']
        assert 'repair=1' in url and url.endswith('#Repair')
        index.reasons[PID]='Repairing'
        url=runtime.download_links([order])['42']
        assert 'repair=1' not in url and url.endswith('#Repairing')

def test_ready_jpg_is_required_before_repair_completion(broken):
    d,sql=broken;repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    sql.execute("UPDATE auto_edition_onboarding SET status='Cloud Ready'")
    with d.connect() as c,c.cursor() as cur:
        record=repair.latest(cur,PID)
    repair.checkpoint(d.connect,record,'Waiting',allocation_id=42)
    from types import SimpleNamespace
    jobs=SimpleNamespace(connect=d.connect,enqueue=lambda *a:dict(status='Queued'))
    with patch('auto_editions_runtime.job_for',return_value=(dict(identity=dict(source=dict(product_gid=PID))),None)),patch('auto_editions_runtime.stores',return_value=(None,jobs)),patch('auto_editions_runtime.start_worker'):
        repair.run_one(d.connect)
    with d.connect() as c,c.cursor() as cur:assert repair.latest(cur,PID)['detail']['state']=='Waiting'

def test_newly_uploaded_package_waits_for_technical_seed_instead_of_codex(broken):
    d,sql=broken;repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    with d.connect() as c,c.cursor() as cur:record=repair.latest(cur,PID)
    repair.checkpoint(d.connect,record,'Waiting','Native preparation running')
    row=dict(product_gid=PID,dropbox_file_id='id:original',status='Blocked',priority=10,
        preparation_hash='b'*64,technical_state=None,replacement=None)
    with patch.object(repair,'snapshot',return_value=row),patch('auto_editions_technical.Technical.seed') as seed:
        repair.run_one(d.connect);seed.assert_called_once()
    assert repair.claim(d.connect) is None
    with d.connect() as c,c.cursor() as cur:assert repair.latest(cur,PID)['detail']['state']=='Waiting'
    # Invalid/stale evidence must not be kept waiting forever by repeated seeds.
    sql.execute("UPDATE auto_edition_onboarding_audit SET detail=detail-'next_check' WHERE event=%s",(repair.EVENT,))
    with patch.object(repair,'snapshot',return_value=row),patch('auto_editions_technical.Technical.seed') as seed:
        repair.run_one(d.connect);seed.assert_not_called()
    assert repair.claim(d.connect) is not None


def test_automatic_admission_does_not_duplicate_pending_reviewed_handoff(broken):
    d,sql=broken
    sql.execute("UPDATE auto_edition_onboarding SET priority=10,lease_until=now()-interval '1 minute'")
    with patch('auto_editions_role_evidence.reviewed_checkpoint',return_value=True):
        assert repair.admit(d.connect)==0
    assert not any(r['event']==repair.EVENT for r in rows(sql,'auto_edition_onboarding_audit'))


def test_backlog_admission_is_bounded_idempotent_and_respects_leases(broken):
    d,sql=broken
    sql.execute("UPDATE auto_edition_onboarding SET priority=10,lease_until=now()-interval '1 minute'")
    assert repair.admit(d.connect)==1
    assert repair.admit(d.connect)==0
    assert len([r for r in rows(sql,'auto_edition_onboarding_audit') if r['event']==repair.EVENT])==1


@pytest.mark.parametrize('active',[[15],[14,15]])
def test_product_refresh_prioritises_new_order_units_before_history(broken,active):
    from types import SimpleNamespace
    d,sql=broken
    sql.execute("INSERT INTO edition_orders SELECT n,%s,'assigned',true,true,NULL FROM generate_series(1,15) n",(PID,))
    repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    for aid in active:
        sql.execute("INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)",('prodigi_prepare_failure:'+str(aid),json.dumps(dict(active=True,allocation_id=aid))))
    sql.execute("UPDATE auto_edition_onboarding SET status='Cloud Ready'")
    calls=[]
    def resolver(i):
        calls.append(i)
        return dict(identity=dict(source=dict(product_gid=PID))),None
    jobs=SimpleNamespace(enqueue=lambda *_:dict(status='Ready'))
    with patch('auto_editions_runtime.job_for',side_effect=resolver),patch('auto_editions_runtime.stores',return_value=(None,jobs)),patch('auto_editions_runtime.start_worker'):
        assert repair.run_one(d.connect)
    assert calls[:len(active)]==active and len(calls)==10


def test_repair_enqueues_all_valid_orders_and_isolates_blocked_unit(broken):
    from types import SimpleNamespace
    d,sql=broken
    sql.execute("INSERT INTO edition_orders SELECT n,%s,'assigned',true,true,NULL FROM generate_series(1,3) n",(PID,))
    repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    sql.execute("UPDATE auto_edition_onboarding SET status='Cloud Ready'")
    with d.connect() as c,c.cursor() as cur:record=repair.latest(cur,PID)
    repair.checkpoint(d.connect,record,'Waiting',jpg_ready=[1,3],jpg_preparation_hash='old-package')
    calls=[]
    def resolver(i):
        if i==2:raise ValueError('Variant needs review')
        return dict(id=str(i),identity=dict(source=dict(product_gid=PID))),None
    def enqueue(job,actor):
        calls.append(job['id']);return dict(status='Ready')
    with patch('auto_editions_runtime.job_for',side_effect=resolver),patch('auto_editions_runtime.stores',return_value=(None,SimpleNamespace(enqueue=enqueue))):
        repair.run_one(d.connect)
    assert calls==['1','3']
    with d.connect() as c,c.cursor() as cur:detail=repair.latest(cur,PID)['detail']
    assert detail['state']=='Needs help' and detail['jpg_ready']==[1,3] and '2' in detail['jpg_blocked']


def test_preparing_product_is_never_claimed_for_codex(broken):
    d,sql=broken;repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    with d.connect() as c,c.cursor() as cur:record=repair.latest(cur,PID)
    repair.checkpoint(d.connect,record,'Codex queued',prompt='scoped source repair')
    sql.execute("UPDATE auto_edition_onboarding SET status='Awaiting preparation',reason='Approved colour interpretation'")
    assert repair.claim(d.connect) is None
    repair.run_one(d.connect)
    with d.connect() as c,c.cursor() as cur:assert repair.latest(cur,PID)['detail']['state']=='Waiting'


def test_failed_handoff_cannot_stop_a_resumed_native_queue(broken):
    d,sql=broken;repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    with d.connect() as c,c.cursor() as cur:record=repair.latest(cur,PID)
    repair.checkpoint(d.connect,record,'Codex queued',prompt='scoped source repair')
    receipt=repair.claim(d.connect)
    sql.execute("UPDATE auto_edition_onboarding SET status='Awaiting preparation'")
    repair.returned(d.connect,PID,receipt['request_id'],receipt['handoff_token'],False)
    with d.connect() as c,c.cursor() as cur:assert repair.latest(cur,PID)['detail']['state']=='Waiting'


def test_ready_preparation_reaches_order_jpgs_before_older_passive_repairs(broken):
    d,sql=broken
    # A full catalogue of older repair monitors must not delay a newly ready PSD.
    sql.execute("""INSERT INTO auto_edition_onboarding_audit(product_gid,actor_id,event,detail,created_at)
      SELECT 'gid://shopify/Product/'||n,'fixture','edition_repair_request',
        jsonb_build_object('state','Codex queued','product_gid','gid://shopify/Product/'||n,
          'file_id','id:old','request_id','old-'||n),now()-interval '1 hour'
      FROM generate_series(1,60) n""")
    requested=repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    sql.execute("UPDATE auto_edition_onboarding SET status='Cloud Ready' WHERE product_gid=%s",(PID,))
    with patch.object(repair,'order_jpgs') as generate:
        assert repair.run_one(d.connect)
    assert generate.call_count==1
    assert generate.call_args.args[1]['detail']['request_id']==requested['request_id']
    assert generate.call_args.args[2]==PID


def test_compatible_worker_claims_held_repair_once_and_leaves_native_retry_to_scanner(broken):
    d,sql=broken
    sql.execute("UPDATE auto_edition_onboarding SET status='Blocked',reason='original.png: resized artwork contains unverified transparency.'")
    repair.request(d.connect,PID,'admin',str(uuid.uuid4()))
    sql.execute("UPDATE auto_edition_onboarding_audit SET detail=detail||jsonb_build_object('next_check','infinity','requires_fix','future') WHERE event=%s",(repair.EVENT,))
    assert not repair.run_one(d.connect)
    sql.execute("UPDATE auto_edition_onboarding_audit SET detail=detail||jsonb_build_object('requires_fix','refresh-layout-opaque-group-v1') WHERE event=%s",(repair.EVENT,))
    assert repair.run_one(d.connect)
    assert not repair.run_one(d.connect)
    with d.connect() as c,c.cursor() as cur:
        request=repair.latest(cur,PID)['detail']
        assert request['state']=='Waiting' and request['awaiting_resize']
    sql.execute("UPDATE auto_edition_onboarding SET updated_at=updated_at+interval '1 minute'")
    sql.execute("UPDATE auto_edition_onboarding_audit SET detail=detail-'next_check' WHERE event=%s",(repair.EVENT,))
    assert repair.run_one(d.connect)
    with d.connect() as c,c.cursor() as cur:assert repair.latest(cur,PID)['detail']['state']=='Needs help'
