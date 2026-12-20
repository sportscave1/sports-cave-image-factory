"""Synthetic tests for the cached order header and read-only failure feed."""
import json

from test_auto_editions_jobs import database
from test_orders_auto_jpg import tables
from orders_progress import apply_progress
from orders_diagnostics import feed
from orders_companion_header import snapshot


def test_order_header_links_current_repair_without_replaying_qa(database):
    jobs, sql = database
    tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    failure = dict(allocation_id=1, active=True, status='Needs review',
                   last_failure=dict(stage='request', code='request.PreparationBlocked'))
    artwork = dict(allocation_id=1, status='Repairing', order_reference='#TEST1', title='Synthetic')
    for key, payload in [('prodigi_prepare_failure:1',failure), ('orders_auto_jpg:1',artwork)]:
        sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(key,json.dumps(payload)))
    active = dict(id='p',state='running',label='Verifying preparation',updated_at='now')
    job, = snapshot(jobs.connect, editions={'jobs':[active]})['jobs']
    assert (job['title'],job['label'],job['percent']) == ('#TEST1 · Synthetic','Verifying preparation',10)
    assert job['state']=='running' and not job['can_restart']
    job, = snapshot(jobs.connect, editions={'jobs':[dict(active,id='other')]})['jobs']
    assert job['state']=='failed' and not job['can_restart']
    sql.execute("SELECT value FROM app_settings WHERE key='prodigi_prepare_failure:1'")
    assert sql.fetchone()['value']==failure


def test_supplier_qa_conflict_is_specific_and_does_not_offer_blind_restart():
    value = dict(status='Needs review',message='Mapping or Dropbox revision changed; prepare and approve again.',
                 last_failure=dict(stage='dashboard_qa'),api_artwork=dict(phase='verified'))
    job = dict(id='1',state='failed',can_restart=True)
    apply_progress(job, {'value':value}, {'state':'complete'}, False)
    assert job['label']=='PSD revision needs review' and not job['can_restart']
    assert 'dashboard QA' in job['detail'] and job['percent']==65


def test_api_checkpoints_only_use_recorded_progress():
    for receipt,expected in [({},50),({'original_read_mismatch':{'observations':1}},55),
                             ({'phase':'patch_intent'},60)]:
        value = dict(status='API artwork uploading',api_artwork=receipt)
        job = dict(id='1',state='running')
        apply_progress(job, {'value':value}, None, False)
        assert job['percent']==expected


def test_diagnosis_contains_only_fixed_terms_and_tracks_closure(database):
    jobs, sql = database
    tables(sql)
    message = 'Mapping or Dropbox revision changed; customer details secret@example.test'
    value = dict(allocation_id=1,status='Needs review',message=message,
                 last_failure=dict(stage='dashboard_qa',code='dashboard_qa.VerificationError'),
                 api_artwork=dict(phase='verified'))
    sql.execute("INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1',%s::jsonb)",(json.dumps(value),))
    job, = feed(jobs.connect, [])['jobs']
    assert job['order_evidence']==['Dropbox revision changed','Verification failed','Supplier original verified']
    assert 'secret' not in str(job) and job['state']=='failed'
    value.update(status='Submitted')
    sql.execute("UPDATE app_settings SET value=%s::jsonb",(json.dumps(value),))
    assert not feed(jobs.connect, [])['jobs']
    assert feed(jobs.connect, ['1'])['jobs'][0]['state']=='complete'


def test_jpg_failure_is_diagnosed_only_before_supplier_handoff(database):
    jobs, sql = database
    tables(sql)
    value = dict(allocation_id=1, status='Repair', error_code='source_changed')
    sql.execute("INSERT INTO app_settings(key,value) VALUES('orders_auto_jpg:1',%s::jsonb)", (json.dumps(value),))
    job, = feed(jobs.connect, [])['jobs']
    assert job['stage']=='Numbered JPG' and job['order_evidence']==['Source changed']
    sql.execute("INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1',%s::jsonb)",
                (json.dumps(dict(allocation_id=1,status='Submitted')),))
    assert not feed(jobs.connect, [])['jobs']


def test_retry_tracks_activity_without_turning_readback_delay_into_incident(database):
    jobs, sql = database
    tables(sql)
    value = dict(allocation_id=1, status='API artwork waiting', message='Supplier original bytes are settling',
                 api_artwork=dict(phase='ingest_intent', original_read_mismatch=dict(observations=1)))
    sql.execute("INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1',%s::jsonb)", (json.dumps(value),))
    activity, = feed(jobs.connect, [])['jobs']
    assert activity['state']=='running' and activity['order_evidence']==[]
    header = dict(id='1',state='waiting')
    apply_progress(header,dict(value=value),None,False)
    assert header['percent']==55 and header['label']=='Rechecking supplier original'
    value.update(status='Submitted',submission=dict(supplier_status='failed'))
    sql.execute("UPDATE app_settings SET value=%s::jsonb",(json.dumps(value),))
    failed, = feed(jobs.connect, [])['jobs']
    assert failed['state']=='failed' and 'Supplier reported failure' in failed['order_evidence']


def test_supplier_hold_does_not_imply_final_production_or_offer_a_second_submission():
    value = dict(status='Submitted', submission=dict(supplier_status='on_hold'))
    header = dict(id='1',state='complete',label='On hold',percent=100)
    apply_progress(header,dict(value=value),None,False)
    assert header['label']=='On hold' and header['percent']==90 and not header['can_restart']


def test_certificate_retry_alert_never_allows_restarting_a_submitted_order(database):
    jobs, sql = database
    tables(sql)
    value = dict(allocation_id=1,status='Certificate pending',submission=dict(confirmed=True),
                 last_failure=dict(stage='certificate_after_submission',message='Certificate upload failed'))
    sql.execute("INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1',%s::jsonb)", (json.dumps(value),))
    diagnostic, = feed(jobs.connect, [])['jobs']
    assert diagnostic['state']=='failed' and diagnostic['stage']=='Certificate upload'
    header = dict(id='1',state='running')
    apply_progress(header,dict(value=value),None,False)
    assert header['percent']==95 and not header['can_restart']
