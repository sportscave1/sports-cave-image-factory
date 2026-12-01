from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import pytest
import orders_execution as execution
import prodigi_preparation as prep
import prodigi_browser as browser
import prodigi_reset as reset
import prodigi_stage as stages
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_reset import draft, save

WORKER = '00000000-0000-4000-8000-000000000001'


@pytest.fixture
def plan(draft):
    provider, _ = draft
    provider.data['items'][0]['assets'] = []
    value = reset.reset_order({'id':'owner'}, 1)
    prep.run(value, provider, prep.resolve, None, save)
    return browser.claim(exact_item_supported=True, reset_supported=True, lease_supported=True)


def payload(plan, **changes):
    return dict(key=plan['key'],kind='artwork',token=plan['token'],action='accept',worker_id=WORKER,
                version='1.7.68',stage='received',**changes)


def expire():
    with prep.connect() as c,c.cursor() as q:
        q.execute("UPDATE app_settings SET value=jsonb_set(value,'{lease_until}',%s::jsonb) WHERE key='orders_execution:1:artwork'",
                  (json.dumps((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()),))


def test_acknowledgement_precedes_a_single_use_save_without_granting_it(plan):
    assert plan['lease_required'] is True
    before = deepcopy(prep.read(1))
    with pytest.raises(PermissionError):browser.permit(plan['key'],plan['token'],plan['sha256'])
    assert prep.read(1) == before
    assert execution.acknowledge(payload(plan))['status']=='accepted'
    assert prep.read(1) == before
    assert browser.permit(plan['key'],plan['token'],plan['sha256'])=={'permitted':True}
    with pytest.raises(ValueError):browser.permit(plan['key'],plan['token'],plan['sha256'])


def test_lease_renewal_is_scoped_and_cannot_resurrect_expired_execution(plan):
    data=payload(plan)
    assert execution.acknowledge(data)['status']=='accepted'
    assert execution.acknowledge({**data,'action':'renew','stage':'transfer'})['status']=='accepted'
    with pytest.raises(PermissionError):execution.acknowledge({**data,'worker_id':WORKER[:-1]+'2'})
    assert execution.acknowledge({**data,'token':'b'*43})=={'status':'retired'}
    expire()
    assert execution.acknowledge({**data,'action':'renew'})=={'status':'expired'}
    assert execution.acknowledge(data)=={'status':'expired'}
    with pytest.raises(PermissionError):browser.permit(plan['key'],plan['token'],plan['sha256'])


def test_final_commit_checks_latest_lease_without_observing_heartbeat_mutations(plan):
    data=payload(plan);execution.acknowledge(data)
    with pytest.raises(PermissionError):
        with stages.edit(browser.LOCK) as q:
            value=browser.read(q,plan['key'])
            execution.require(q,plan['key'],'artwork',plan['token'],value)
            value['browser']['started']=True
            browser.save(q,plan['key'],value)
            expire()
    assert prep.read(1)['browser']['started'] is False


def test_live_heartbeat_during_validation_does_not_invalidate_the_permit_commit(plan):
    data=payload(plan);execution.acknowledge(data)
    with stages.edit(browser.LOCK) as q:
        value=browser.read(q,plan['key'])
        execution.require(q,plan['key'],'artwork',plan['token'],value)
        value['browser']['started']=True;browser.save(q,plan['key'],value)
        assert execution.acknowledge({**data,'action':'renew'})['status']=='accepted'
    assert prep.read(1)['browser']['started'] is True


def test_active_lease_prevents_missing_telemetry_from_restarting_work(plan):
    value=prep.read(1)
    value['browser']['claimed_at']=(datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat();save(value)
    execution.acknowledge(payload(plan))
    assert browser.recover_selected_empty_editors({'id':'owner'},page_supported=True)==0
    expire()
    assert browser.recover_selected_empty_editors({'id':'owner'},page_supported=True)==1
    assert browser.finish(plan['key'],plan['token'])['status']=='Handoff unavailable'
    assert prep.read(1)['status']==browser.WAITING


@pytest.mark.parametrize('change',[{'kind':'qa'},{'stage':'private address'},{'worker_id':'wrong'},{'version':'script'}, {'action':'save'}])
def test_ack_rejects_unknown_scope_without_mutating_workflow(plan,change):
    before=prep.read(1)
    try:result=execution.acknowledge({**payload(plan),**change})
    except (ValueError,PermissionError):result={'status':'rejected'}
    assert result['status'] in ('retired','rejected') and prep.read(1)==before
