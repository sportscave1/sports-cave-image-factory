"""Real disposable SQL verifies heartbeat freshness and bounded read-only output."""
from unittest.mock import Mock

import pytest
import auto_editions_header as header
from tests.test_auto_editions_discovery import database, store as discovery_store, pglite_database, PID


@pytest.fixture
def store(discovery_store):
    _,sql=discovery_store
    sql.execute("CREATE TABLE auto_edition_technical_checks(product_gid text,preparation_hash text,checkpoint_at timestamptz,state text)")
    return discovery_store


def test_retry_and_failure_belong_to_exact_checkpoint(store):
    from companion_status_payload import payload
    queue, sql = store
    sql.execute("ALTER TABLE auto_edition_technical_checks ADD attempts int, ADD updated_at timestamptz")
    sql.execute("INSERT INTO auto_edition_preparations(hash,manifest,proofs,receipts,created_by) VALUES(%s,'{}','[]','{}','fixture')", ('a'*64,))
    sql.execute("""INSERT INTO auto_edition_onboarding(product_gid,file_id,status,reason,preparation_hash,priority)
        VALUES(%s,'id:fixture','Blocked','Technical verification pending.',%s,1)""", (PID, 'a'*64))
    sql.execute("""INSERT INTO auto_edition_technical_checks
        SELECT product_gid,preparation_hash,updated_at,'Pending',1,now() FROM auto_edition_onboarding""")

    def current():
        result = payload(dict(queues=dict(editions=header.snapshot(queue.connect))))
        return result['queues']['editions']['jobs'][0]

    assert current()['verification_retry'] == 1 and 'scheduled' in current()['label']
    sql.execute("UPDATE auto_edition_technical_checks SET state='Processing',attempts=2")
    assert current()['verification_retry'] == 1 and current()['label'].startswith('Retrying')
    sql.execute("UPDATE auto_edition_technical_checks SET state='Failed'")
    assert current()['state'] == 'failed' and current()['notice_at']
    assert current()['label'] == 'Cloud verification failed' and 'verification_retry' not in current()
    sql.execute("UPDATE auto_edition_technical_checks SET checkpoint_at=checkpoint_at-interval '1 hour'")
    assert current()['state'] == 'running' and 'notice_at' not in current()


def test_empty_queue_fresh_stale_expired_and_revoked_hosts(store):
    queue, sql = store
    value = header.snapshot(queue.connect)
    assert value == dict(enabled=True, online=False, waiting=0, jobs=[])
    sql.execute("INSERT INTO auto_edition_preparation_hosts(token_hash,actor_id,session_version,last_seen_at) VALUES('synthetic','fixture','1',now())")
    assert header.snapshot(queue.connect)['online']
    sql.execute("UPDATE auto_edition_preparation_hosts SET last_seen_at=now()-interval '151 seconds'")
    assert not header.snapshot(queue.connect)['online']
    sql.execute("UPDATE auto_edition_preparation_hosts SET last_seen_at=now(),expires_at=now()-interval '1 second'")
    assert not header.snapshot(queue.connect)['online']
    sql.execute("UPDATE auto_edition_preparation_hosts SET expires_at=now()+interval '1 day',revoked_at=now()")
    assert not header.snapshot(queue.connect)['online']


def test_current_checkpoint_prioritised_bounded_and_no_mutation(store):
    queue, sql = store
    sql.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status,priority) SELECT 'gid://shopify/Product/'||n,'id:fixture','Awaiting preparation',1 FROM generate_series(1,20) n")
    sql.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status,reason,lease_until) VALUES(%s,'id:fixture','Preparing','Photoshop',now()+interval '1 minute')",(PID,))
    sql.execute('SELECT * FROM auto_edition_onboarding ORDER BY product_gid')
    before = sql.fetchall()
    value = header.snapshot(queue.connect)
    assert value['waiting'] == 20 and len(value['jobs']) == 10
    current = value['jobs'][0]
    assert current['id'] == PID and current['title'] == 'New Art'
    assert current['label'] == 'Photoshop' and current['state'] == 'running'
    assert current['percent'] == 0 and not current['estimated']
    sql.execute('SELECT * FROM auto_edition_onboarding ORDER BY product_gid')
    assert sql.fetchall() == before
    sql.execute("UPDATE auto_edition_onboarding SET reason='secret fixture credential',lease_until=now()-interval '1 second' WHERE product_gid=%s",(PID,))
    current = header.snapshot(queue.connect)['jobs'][0]
    assert current['label'] == 'Recovering · preparation lease expired'
    assert 'secret' not in str(current)


def test_completed_checkpoint_and_deferred_are_not_running(store):
    queue, sql = store
    sql.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status) VALUES(%s,'id:fixture','Cloud Ready')",(PID,))
    value = header.snapshot(queue.connect)
    assert value['jobs'][0]['label'] == 'Cloud Ready'
    assert value['jobs'][0]['state'] == 'complete'
    sql.execute("UPDATE auto_edition_onboarding SET status='Awaiting preparation',priority=0")
    value = header.snapshot(queue.connect)
    assert value['jobs'][0]['state'] == 'pending' and value['waiting'] == 0
    sql.execute("UPDATE auto_edition_onboarding SET status='Blocked',reason='private database error'")
    value = header.snapshot(queue.connect)
    assert value['jobs'][0]['state'] == 'failed'
    assert 'private' not in str(value)


def test_failure_is_isolated_and_does_not_expose_error():
    value = header.snapshot(Mock(side_effect=RuntimeError('private database error')))
    assert value['unavailable'] and not value['online'] and value['jobs'] == []
    assert 'private' not in str(value)


def test_pause_replacement_and_cancellation_override_previous_success(store):
    queue, sql = store
    sql.execute("ALTER TABLE auto_edition_onboarding ADD COLUMN replacement jsonb, ADD COLUMN reset_cancellation jsonb")
    sql.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status,replacement) VALUES(%s,'id:fixture','Cloud Ready','{\"stage\":\"Queued\"}')",(PID,))
    value = header.snapshot(queue.connect)
    assert value['waiting'] == 1 and value['jobs'][0]['state'] == 'waiting'
    sql.execute("INSERT INTO auto_edition_onboarding_audit(product_gid,actor_id,event,detail) VALUES('auto-editions-worker-control','fixture','worker_paused','{\"paused\":true}')")
    assert not header.snapshot(queue.connect)['enabled']
    sql.execute("UPDATE auto_edition_onboarding SET replacement='{\"stage\":\"Discovering\"}'")
    assert header.snapshot(queue.connect)['jobs'][0]['label'] == 'Checking replacement source'
    sql.execute("UPDATE auto_edition_onboarding SET replacement='{\"stage\":\"Failed\"}'")
    assert header.snapshot(queue.connect)['jobs'][0]['state'] == 'failed'
    sql.execute("UPDATE auto_edition_onboarding SET reset_cancellation='{\"stage\":\"Cancelling\"}'")
    assert header.snapshot(queue.connect)['jobs'][0]['label'].startswith('Cancelling')


def test_active_repair_overrides_failed_preparation_and_counts_waiting(store):
    queue,sql=store
    sql.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status,priority) VALUES(%s,'id:fixture','Blocked',10)",(PID,))
    sql.execute("INSERT INTO auto_edition_onboarding_audit(product_gid,actor_id,event,detail) VALUES(%s,'fixture','edition_repair_request','{\"state\":\"Codex queued\"}')",(PID,))
    value=header.snapshot(queue.connect)
    assert value['waiting']==1 and value['jobs'][0]['state']=='waiting'
    assert value['jobs'][0]['label']=='Queued for Companion repair'


def test_import_stages_and_order_handoff_do_not_claim_jpg_completion(store):
    queue,sql=store
    sql.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status,reason,lease_until) VALUES(%s,'id:fixture','Preparing','Uploading',now()+interval '1 minute')",(PID,))
    for stage,label in [('Uploading','Transferring package'),('Validating','Validating package'),('Publishing','Publishing prepared assets')]:
        sql.execute('UPDATE auto_edition_onboarding SET reason=%s',(stage,))
        assert header.snapshot(queue.connect)['jobs'][0]['label']==label
    sql.execute("INSERT INTO auto_edition_onboarding_audit(product_gid,actor_id,event,detail) VALUES(%s,'fixture','edition_repair_request','{\"state\":\"Waiting\"}')",(PID,))
    sql.execute("UPDATE auto_edition_onboarding SET status='Blocked',reason='Technical verification pending.'")
    assert header.snapshot(queue.connect)['jobs'][0]['label']=='Verifying preparation'
    sql.execute("INSERT INTO auto_edition_preparations(hash,manifest,proofs,receipts,created_by) VALUES(%s,'{}','[]','{}','fixture')",('a'*64,))
    sql.execute("UPDATE auto_edition_onboarding SET preparation_hash=%s",('a'*64,))
    sql.execute("INSERT INTO auto_edition_technical_checks SELECT product_gid,preparation_hash,updated_at,'Failed' FROM auto_edition_onboarding")
    sql.execute("UPDATE auto_edition_onboarding_audit SET detail=jsonb_build_object('state','Needs help') WHERE event='edition_repair_request'")
    assert header.snapshot(queue.connect)['jobs'][0]['label']=='Repair needs attention'
    sql.execute("UPDATE auto_edition_onboarding_audit SET detail=jsonb_build_object('state','Waiting') WHERE event='edition_repair_request'")
    sql.execute("UPDATE auto_edition_onboarding SET status='Cloud Ready',preparation_hash=%s",('a'*64,))
    job=header.snapshot(queue.connect)['jobs'][0]
    assert job['label']=='Preparation ready · order JPGs queued' and job['state']!='complete'
    assert job['updated_at']
    sql.execute("UPDATE auto_edition_onboarding_audit SET detail=detail||jsonb_build_object('jpg_preparation_hash',%s::text) WHERE event='edition_repair_request'",('a'*64,))
    assert header.snapshot(queue.connect)['jobs'][0]['label']=='Generating order JPGs'


def test_latest_repair_uses_id_and_null_does_not_revive_old_state(store):
    queue, sql = store
    sql.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status) VALUES(%s,'id:fixture','Cloud Ready')", (PID,))
    sql.execute("INSERT INTO auto_edition_onboarding_audit(product_gid,actor_id,event,detail,created_at) VALUES(%s,'fixture','edition_repair_request','{\"state\":\"Queued\"}',now())", (PID,))
    assert header.snapshot(queue.connect)['waiting'] == 1
    # The latest ID wins even when its timestamp is older and state is absent.
    sql.execute("INSERT INTO auto_edition_onboarding_audit(product_gid,actor_id,event,detail,created_at) VALUES(%s,'fixture','edition_repair_request','{}',now()-interval '1 day')", (PID,))
    value = header.snapshot(queue.connect)
    assert value['waiting'] == 0
    assert value['jobs'][0]['label'] == 'Cloud Ready'


def test_preparing_shows_time_since_claim_even_when_heartbeat_refreshes(store):
    queue,sql=store
    sql.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status,reason,lease_until) VALUES(%s,'id:fixture','Preparing','Preparing',now()+interval '1 minute')",(PID,))
    sql.execute("INSERT INTO auto_edition_onboarding_audit(product_gid,actor_id,event,created_at) VALUES(%s,'worker','claimed',now()-interval '5 minutes')",(PID,))
    sql.execute("UPDATE auto_edition_onboarding SET updated_at=now()")
    assert header.snapshot(queue.connect)['jobs'][0]['label']=='Preparing edition artwork · 5 min elapsed'
    sql.execute("UPDATE auto_edition_onboarding SET lease_until=now()-interval '1 minute'")
    assert 'expired' in header.snapshot(queue.connect)['jobs'][0]['label']
