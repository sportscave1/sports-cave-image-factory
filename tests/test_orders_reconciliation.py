from datetime import datetime, timedelta, timezone
import json
import pytest
import orders_reconciliation as jobs
import prodigi_preparation as prep
from test_auto_editions_jobs import database
from test_prodigi_preparation import store


@pytest.fixture
def scheduled(store,monkeypatch):
    monkeypatch.setattr(jobs,'_load_actor',lambda _: {'id':'fixture'})
    jobs.schedule({'id':'fixture'},{'x-sports-cave-orders-empty-editor':'1'},True)
    return store


def read(key):
    with prep.connect() as c,c.cursor() as q:
        q.execute('SELECT value FROM app_settings WHERE key=%s',(jobs.PREFIX+key,))
        return q.fetchone()['value']


def test_failure_is_backed_off_without_blocking_other_categories(scheduled,monkeypatch):
    seen=[]
    def execute(task,actor):
        seen.append(task['value']['kind'])
        if task['value']['kind']=='empty':raise TimeoutError('synthetic outage')
    monkeypatch.setattr(jobs,'execute',execute)
    assert jobs.run_pass()==len(jobs.KINDS)
    assert set(seen)==set(jobs.KINDS)
    failed=read('empty')
    assert failed['state']=='retry' and failed['failures']==1 and failed['last_error']['code']=='empty.TimeoutError'
    assert datetime.fromisoformat(failed['next_at'])>datetime.now(timezone.utc)
    assert read('prepare')['state']=='ready' and read('prepare')['failures']==0


def test_polling_preserves_leases_and_backoff_and_restart_reclaims_expired_work(scheduled):
    task=jobs.claim();kind=task['value']['kind']
    jobs.schedule({'id':'fixture'},{},False)
    assert read(kind)['lease_owner']==task['owner']
    assert jobs.renew(task)
    second=jobs.claim()
    assert second['key']!=task['key']
    with prep.connect() as c,c.cursor() as q:
        q.execute("UPDATE app_settings SET value=jsonb_set(value,'{lease_until}',%s::jsonb) WHERE key=%s",
                  (json.dumps((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()),task['key']))
    assert jobs.finish(task) is False
    reclaimed=jobs.claim()
    assert reclaimed['key']==task['key'] and reclaimed['owner']!=task['owner']
    assert jobs.renew(task) is False and jobs.finish(task) is False
    assert jobs.finish(reclaimed,TimeoutError())
    retry=read(kind)['next_at']
    jobs.schedule({'id':'fixture'},{},True)
    assert read(kind)['next_at']==retry


def test_release_wakes_only_idle_preparation_and_leaves_receipts_alone(scheduled):
    with prep.connect() as c,c.cursor() as q:
        q.execute("""UPDATE app_settings SET value=jsonb_set(value,'{next_at}',to_jsonb(now()+interval '2 minutes'))""")
    assert jobs.wake_preparation(prep.connect)
    task=jobs.claim()
    assert task['value']['kind']=='prepare'
    assert not jobs.wake_preparation(prep.connect)
    assert jobs.finish(task,TimeoutError())
    assert not jobs.wake_preparation(prep.connect)
    assert read('prepare')['state']=='retry'


def test_disabled_queue_does_not_claim_persisted_tasks(scheduled,monkeypatch):
    monkeypatch.setattr(prep,'enabled',lambda:False)
    assert jobs.claim() is None


def test_wrong_actor_defers_each_task_without_provider_execution(scheduled,monkeypatch):
    monkeypatch.setattr(jobs,'_load_actor',lambda _: (_ for _ in ()).throw(PermissionError('changed pairing')))
    monkeypatch.setattr(jobs,'execute',lambda *_:pytest.fail('No provider action may run'))
    assert jobs.run_pass()==len(jobs.KINDS)
    assert all(read(k)['last_error']['code'].endswith('.PermissionError') for k in jobs.KINDS)


def test_first_recovery_pass_is_due_even_if_application_clock_is_ahead(store,monkeypatch):
    ahead=(datetime.now(timezone.utc)+timedelta(seconds=30)).isoformat()
    monkeypatch.setattr(prep,'now',lambda:ahead)
    jobs.schedule({'id':'fixture'},{},False)
    assert jobs.claim() is not None
