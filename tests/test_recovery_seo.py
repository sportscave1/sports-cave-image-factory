"""Synthetic saved SEO failures, no external services or publication."""
import time
import pytest
from test_orders_api_intake import database, store
import seo_recovery as seo
import seo_sales_queue as queue
import recovery_signals as signals
import recovery_companion as server
from scripts.studio.repair_prompt import monitor_prompt


@pytest.fixture
def failed(store,monkeypatch):
    monkeypatch.setattr(queue,'connect',store)
    monkeypatch.setattr(signals,'LANES',{'seo':'SEO'})
    monkeypatch.setattr(seo,'authorize',lambda j:None)
    job=dict(id='a'*32,idea=dict(title='Fixture'),owner='fixture')
    queue.transition(job,'prepare')
    job['error']=seo.PREPARE_FAILURE
    with queue.locked() as (cur,state):
        queue.put(cur,state,job)
        assert not state['pending']
    return job


def test_removed_job_gets_one_signed_prompt_and_one_original_preflight(store,failed):
    now=int(time.time())
    def tick(i,**body):
        return server.tick(store,dict(ready=True,prompt_version=1,**body),now+i,now+i)['dispatch']
    assert not tick(1)
    watch=tick(2,seo_diagnostics=True)
    assert watch['sent']['recoverable'] and watch['sent']['id']==failed['id']
    assert seo.PREPARE_FAILURE in monitor_prompt(watch)
    assert not tick(3,result=dict(incident=watch['incident'],ok=True,retry=True))
    with queue.locked() as (cur,state):
        assert [j['id'] for j in state['pending']]==[failed['id']]
        current=seo._setting(cur,seo.PREFIX+failed['id'])
        assert current['marker']==failed['marker'] and current['recovery_used']
    with pytest.raises(seo.Review):
        seo.resume_preflight(failed['id'],failed['updated_at'])


@pytest.mark.parametrize('change', [dict(sent=True),dict(lease='x'),dict(step='save'),dict(recovery_used=True),
                                     dict(error='Uncertain'),dict(url='stored'),dict(copy={'saved':True})])
def test_no_replay_after_send_or_changed_checkpoint(failed,change):
    failed.update(change)
    with queue.locked() as (cur,state):
        queue.put(cur,state,failed)
    with pytest.raises(seo.Review):
        seo.resume_preflight(failed['id'],failed['updated_at'])
