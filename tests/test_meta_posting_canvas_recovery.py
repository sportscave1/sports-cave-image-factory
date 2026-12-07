"""Lost-ack recovery proves original inputs before changing a saved intent."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4
import json

import pytest

import meta_posting_canvas_recovery as recovery
from meta_posting_recovery import KEY, requires_reconciliation
from test_auto_editions_jobs import database


@pytest.fixture
def incident(monkeypatch):
    now = datetime.now(timezone.utc)
    name = 'Synthetic edition IA 2 | Storefront'
    elements = ['photo-element', 'product-element', 'footer-element']
    operation_key = recovery._hash([2, 'create_canvas', [], {'name':name, 'body_element_ids':elements}])
    row = dict(submission_id=str(uuid4()), status='PAGE_PHOTO_CREATED',
               request_fingerprint='immutable-fingerprint', campaign_id='campaign', adset_id='adset',
               lease_expires_at=now-timedelta(hours=1), updated_at=now-timedelta(hours=1),
               ad_results=[dict(index=1,expected_ad_count=2,meta_ad_id='existing-ad',
                   **{KEY:{operation_key:dict(route=2,operation='create_canvas',state='pending')}}),
                   dict(index=2,expected_ad_count=2,meta_ad_id='',meta_instant_experience_id='',
                        ad_name='Synthetic edition IA 2',instant_experience_name=name,
                        meta_canvas_photo_element_id=elements[0],meta_canvas_product_element_id=elements[1],
                        meta_canvas_footer_element_id=elements[2],meta_canvas_button_element_id='button-element')])
    client = Mock(spec=['ad','find_canvases_by_name','instant_experience'])
    client.ad.return_value = dict(id='existing-ad', configured_status='PAUSED', adset_id='adset')
    client.find_canvases_by_name.return_value = [dict(id='existing-canvas',name=name)]
    client.instant_experience.return_value = dict(id='existing-canvas',name=name,is_published=True,
        body_elements={'data':[dict(id=i) for i in elements]})
    parents = Mock()
    monkeypatch.setattr(recovery,'verify_resume_objects',parents)
    return row,client,parents


def test_preview_proves_exact_original_inputs_without_mutating_receipts(incident):
    row,client,parents = incident
    before = deepcopy(row)
    plan = recovery.plan_recovery(row,client)
    assert plan['canvas_id'] == 'existing-canvas'
    assert plan['existing_paused_ad_ids'] == ['existing-ad']
    parents.assert_called_once_with(client,row)
    assert row == before and requires_reconciliation(row)
    assert set(call[0] for call in client.method_calls) == {'ad','find_canvases_by_name','instant_experience'}


@pytest.mark.parametrize('change', ['active_lease','wrong_digest','unknown_operation','extra_pending','legacy_count','existing_canvas'])
def test_unsafe_intents_are_refused_before_any_meta_read(incident,change):
    row,client,_ = incident
    key = next(iter(row['ad_results'][0][KEY]))
    if change == 'active_lease': row['lease_expires_at'] = datetime.now(timezone.utc)+timedelta(minutes=2)
    elif change == 'wrong_digest': row['ad_results'][1]['meta_canvas_photo_element_id'] = 'changed'
    elif change == 'unknown_operation': row['ad_results'][0][KEY][key]['operation'] = 'copy_paused_ad_from_template'
    elif change == 'extra_pending': row['ad_results'][0][KEY]['unknown'] = dict(state='pending')
    elif change == 'legacy_count': row['ad_results'][0].pop('expected_ad_count')
    elif change == 'existing_canvas': row['ad_results'][1]['meta_instant_experience_id'] = 'already-saved'
    with pytest.raises(recovery.CanvasRecoveryRefused): recovery.plan_recovery(row,client)
    assert not client.method_calls


@pytest.mark.parametrize('change', ['missing','duplicates','wrong_body','missing_body','paged_body','unpublished','wrong_name','wrong_id','active_ad','wrong_adset'])
def test_ambiguous_or_mismatching_meta_evidence_cannot_recover(incident,change):
    row,client,_ = incident
    canvas = client.instant_experience.return_value
    if change == 'missing': client.find_canvases_by_name.return_value = []
    elif change == 'duplicates':
        client.find_canvases_by_name.return_value.append(dict(id='second-canvas'))
        client.instant_experience.side_effect = lambda identity: {**canvas,'id':identity}
    elif change == 'wrong_body': canvas['body_elements']['data'].reverse()
    elif change == 'missing_body': canvas.pop('body_elements')
    elif change == 'paged_body': canvas['body_elements']['paging'] = {'next':'more'}
    elif change == 'unpublished': canvas['is_published'] = False
    elif change == 'wrong_name': canvas['name'] = 'another edition'
    elif change == 'wrong_id': canvas['id'] = 'another-canvas'
    elif change == 'active_ad': client.ad.return_value['configured_status'] = 'ACTIVE'
    elif change == 'wrong_adset': client.ad.return_value['adset_id'] = 'another-adset'
    with pytest.raises(recovery.CanvasRecoveryRefused): recovery.plan_recovery(row,client)


def test_duplicate_historical_names_are_resolved_only_by_exact_original_body_ids(incident):
    row,client,_ = incident
    canvas = deepcopy(client.instant_experience.return_value)
    client.find_canvases_by_name.return_value.append(dict(id='historical-canvas'))
    client.instant_experience.side_effect = lambda identity: canvas if identity=='existing-canvas' else {
        **canvas,'id':identity,'body_elements':{'data':[{'id':'old-photo'},{'id':'old-products'},{'id':'old-footer'}]}}
    assert recovery.plan_recovery(row,client)['canvas_id'] == 'existing-canvas'


def test_stale_or_tampered_plan_cannot_open_a_database_write(incident):
    row,client,_ = incident
    plan = recovery.plan_recovery(row,client)
    connect = Mock()
    with pytest.raises(recovery.CanvasRecoveryRefused):
        recovery.apply_recovery(connect,plan,expected_plan='different-preview')
    plan['canvas_id'] = 'changed'
    with pytest.raises(recovery.CanvasRecoveryRefused):
        recovery.apply_recovery(connect,plan,expected_plan=plan['plan_hash'])
    connect.assert_not_called()


@pytest.fixture
def ledger(database, incident):
    jobs,sql = database
    row,client,_ = incident
    sql.execute('''CREATE TABLE product_upload_desktop(singleton boolean PRIMARY KEY,actor_id text);
        INSERT INTO product_upload_desktop VALUES(true,'synthetic-admin');
        CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now());
        CREATE TABLE meta_posting_submissions(submission_id uuid PRIMARY KEY,request_fingerprint text,status text,
            campaign_id text,adset_id text,lease_token uuid,lease_expires_at timestamptz,updated_at timestamptz,
            ad_results jsonb,safe_error text)''')
    sql.execute('''INSERT INTO meta_posting_submissions(submission_id,request_fingerprint,status,campaign_id,
        adset_id,lease_expires_at,updated_at,ad_results) VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb)''',
        tuple(row[k] for k in ('submission_id','request_fingerprint','status','campaign_id','adset_id','lease_expires_at','updated_at'))
        +(json.dumps(row['ad_results']),))
    sql.execute('SELECT * FROM meta_posting_submissions')
    saved = sql.fetchone()
    return jobs.connect,sql,recovery.plan_recovery(saved,client)


def test_guarded_apply_preserves_completed_ids_and_original_request_with_before_image(ledger):
    connect,sql,plan = ledger
    result = recovery.apply_recovery(connect,plan,expected_plan=plan['plan_hash'])
    assert result['ready_to_resume'] and result['meta_writes'] == 0
    sql.execute('SELECT * FROM meta_posting_submissions')
    row = sql.fetchone()
    assert row['request_fingerprint'] == 'immutable-fingerprint'
    assert row['campaign_id'] == 'campaign' and row['adset_id'] == 'adset'
    assert row['ad_results'][0]['meta_ad_id'] == 'existing-ad'
    assert row['ad_results'][1]['meta_instant_experience_id'] == ''
    assert row['ad_results'][0][KEY][plan['operation_key']]['result'] == 'existing-canvas'
    assert row['status'] == 'FAILED' and not requires_reconciliation(row)
    sql.execute('SELECT value FROM app_settings')
    audit = sql.fetchone()['value']
    assert audit['before']['ad_results'][0][KEY][plan['operation_key']]['state'] == 'pending'
    with pytest.raises(recovery.CanvasRecoveryRefused):
        recovery.apply_recovery(connect,plan,expected_plan=plan['plan_hash'])


@pytest.mark.parametrize('change',['checkpoint','companion_lease','posting_lease','existing_receipt'])
def test_changed_or_busy_state_refuses_apply_without_partial_ledger_changes(ledger,change):
    connect,sql,plan = ledger
    if change == 'checkpoint': sql.execute("UPDATE meta_posting_submissions SET updated_at=now()")
    elif change == 'companion_lease': sql.execute("INSERT INTO app_settings VALUES('design_publish_ad:lease','true',now())")
    elif change == 'posting_lease': sql.execute("UPDATE meta_posting_submissions SET lease_expires_at=now()+interval '2 minutes'")
    elif change == 'existing_receipt':
        sql.execute("INSERT INTO app_settings(key,value) VALUES(%s,'{}')",('meta_posting_canvas_recovery:'+plan['submission_id']+':'+plan['operation_key'],))
    with pytest.raises(recovery.CanvasRecoveryRefused):
        recovery.apply_recovery(connect,plan,expected_plan=plan['plan_hash'])
    sql.execute('SELECT * FROM meta_posting_submissions')
    assert requires_reconciliation(sql.fetchone())
