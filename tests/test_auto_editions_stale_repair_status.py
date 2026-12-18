"""A completed preparation must not inherit an earlier failed repair warning."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime,timezone
from unittest.mock import MagicMock,patch
import pytest
import auto_editions_header as header
import auto_editions_repair as repair


READY=dict(status='Cloud Ready',preparation_hash='a'*64,checkpoint_at='2026-12-11T03:17:53+00:00',
           actions=['preview'],reset_allowed=True)
OLD=dict(state='Needs help',changed_at='2026-12-11T02:09:53+00:00',
         message='Earlier Companion diagnosis failed.',handoff_token='must-stay-private')


def header_job(view,detail,**changes):
    row=dict(product_gid='gid://shopify/Product/1',title='Synthetic edition',status=view['status'],
        preparation_hash=view['preparation_hash'],updated_at=datetime.fromisoformat(view['checkpoint_at']),
        repair_detail=detail,repair_state=detail['state'],priority=0,waiting=0,paused=False,online=True,
        **changes)
    cursor=MagicMock();cursor.__enter__.return_value=cursor;cursor.fetchall.return_value=[row]
    conn=MagicMock();conn.cursor.return_value=cursor
    @contextmanager
    def connection(_):yield conn
    with patch('companion_read_connection.read_connection',connection):
        result=header.snapshot(lambda:conn)
    assert not result.get('unavailable') and len(result['jobs'])==1
    return result['jobs'][0]


def test_later_cloud_ready_supersedes_old_diagnosis_in_header_and_detail_without_writes():
    view,detail=deepcopy(READY),deepcopy(OLD)
    assert repair.display(view,detail,writable=True)==READY
    job=header_job(view,detail)
    assert job['state']=='complete' and job['label']=='Cloud Ready' and job['percent']==100
    assert view==READY and detail==OLD and 'must-stay-private' not in str(job)


@pytest.mark.parametrize('detail',[
    {**OLD,'changed_at':'2026-12-11T03:20:00+00:00'},
    {**OLD,'changed_at':READY['checkpoint_at']},
    {**OLD,'changed_at':None},
    {**OLD,'changed_at':'invalid'},
    {**OLD,'jpg_preparation_hash':READY['preparation_hash'],'jpg_blocked':{'42':'Order JPG failed'}},
    {**OLD,'jpg_blocked':{'42':'Untagged legacy JPG failure'}},
])
def test_current_or_unproven_repair_failure_remains_visible(detail):
    assert repair.display(READY,detail)['status']=='Repair'
    expected = 'PSD verified \u00b7 order JPG needs review' if detail.get('jpg_blocked') else 'Repair needs attention'
    job = header_job(READY,detail)
    assert job['state']=='failed' and job['label']==expected


def test_old_master_jpg_failure_does_not_override_a_new_verified_master():
    detail={**OLD,'jpg_preparation_hash':'b'*64,'jpg_blocked':{'42':'Previous master failed'}}
    assert repair.display(READY,detail)['status']=='Cloud Ready'
    assert header_job(READY,detail)['label']=='Cloud Ready'


@pytest.mark.parametrize('state',['Queued','Diagnosing','Waiting','Codex queued','Codex repairing'])
def test_active_order_repair_still_reports_work_pending(state):
    detail={**OLD,'state':state}
    assert repair.display(READY,detail)['status']=='Repairing'
    job=header_job(READY,detail)
    assert job['state']=='waiting' and job['label']=='Preparation ready · order JPGs queued'


@pytest.mark.parametrize('changes,label',[
    ({'cancellation_stage':'Cancelling'},'Cancelling · waiting for safe stop'),
    ({'replacement_stage':'Discovering'},'Checking replacement source'),
    ({'replacement_stage':'Failed'},'Replacement needs attention'),
])
def test_new_cancellation_or_replacement_is_not_hidden_by_previous_cloud_ready(changes,label):
    assert header_job(READY,OLD,**changes)['label']==label


def test_failed_preparation_never_becomes_ready_from_timestamps():
    view={**READY,'status':'Repair'}
    assert repair.display(view,OLD)['status']=='Repair'
    assert header_job(view,OLD)['state']=='failed'
