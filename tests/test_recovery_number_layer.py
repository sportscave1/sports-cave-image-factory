"""Synthetic Photoshop role checks and the two independent repair entry points."""
from copy import deepcopy
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

import auto_editions_recovery as recovery
import auto_editions_repair as repair
import recovery_signals as signals
from auto_editions_onboarding import NeedsRepair
from auto_editions_print_overlay import automatic_roles
from tests.test_auto_editions_discovery import asset
from tests.test_auto_editions_onboarding import inspection
from tests.test_recovery_f707f396 import PID, STAMP, project
from worker_diagnostics import operator_details


FAILURE = 'Exactly one visible, editable edition-number layer is required.'
SOURCE = dict(product_gid=PID, file_id='id:original', revision='a1', content_hash='a'*64)
ROW = dict(product_gid=PID, file_id=SOURCE['file_id'], source=SOURCE, priority=2,
           status='Needs PSD Repair', updated_at=STAMP, reason=FAILURE,
           preparation_hash=None, technical_state=None, repair_state=None)


@pytest.mark.parametrize('count', [0, 2])
def test_ambiguous_count_stays_with_psd_repair_across_monitor_polls(count):
    data = inspection()
    number = data['layers'].pop(0)
    data['layers'].extend(deepcopy(number) for _ in range(count))
    original = deepcopy(data)
    with pytest.raises(NeedsRepair) as error:
        automatic_roles(data, 100, SOURCE, None)
    assert data == original and str(error.value) == FAILURE
    diagnosis = operator_details(str(error.value), 'Photoshop')
    assert diagnosis['manual_repair'] and not diagnosis['retry_may_help']

    now = int(STAMP.timestamp())
    state = dict(started=now-1)
    for offset, changes in [
        (-1, dict(status='Preparing', reason='Photoshop', lease_valid=True)),
        (0, {}), (60, {}), (3600, {}),
    ]:
        job, point = project(**dict(ROW, **changes))
        signals.observe(state, dict(editions=dict(enabled=True, online=True, jobs=[point])), now+offset)
        assert signals.candidate(state, now+offset) is None
    assert job['state'] == 'failed' and job['failure'] == FAILURE
    assert job['label'] == 'Edition number needs PSD review'
    assert point['state'] == 'review' and point['evidence'] == ['NUMBER_LAYER']
    assert state['watches']['editions:'+PID]['held']
    assert SOURCE['file_id'] not in str(point)


@pytest.mark.parametrize('prior', [None, dict(detail=dict(state='Needs help', request_id=str(uuid4())))])
def test_late_generic_recovery_cannot_add_a_second_repair(prior):
    connect = MagicMock()
    cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = [dict(edition_total=100)]
    mapping = dict(dropbox_file_id=SOURCE['file_id'])
    with patch('auto_editions_onboarding_store.Queue.audit') as audit:
        cursor.fetchone.side_effect = [None, mapping, ROW, None, prior]
        with pytest.raises(ValueError, match='number'):
            repair.request(connect, PID, 'auto-editions-repair', str(uuid4()), recovery_at=STAMP.isoformat())
        audit.assert_not_called()
        # Dedicated PSD intake still owns its normal deduplicated request.
        cursor.fetchone.side_effect = [None, mapping, ROW, None]
        queued = repair.request(connect, PID, 'auto-editions-repair', str(uuid4()))
        cursor.fetchone.side_effect = [None, mapping, ROW, dict(detail=queued)]
        repeated = repair.request(connect, PID, 'auto-editions-repair', str(uuid4()))
        assert repeated['duplicate'] and repeated['request_id'] == queued['request_id']
        audit.assert_called_once()


def test_same_psd_handoff_stays_on_review_but_an_independent_failure_remains_visible():
    detail = dict(product_gid=PID, file_id=SOURCE['file_id'], source=SOURCE,
                  handoff_started=STAMP.isoformat(), changed_at=STAMP.isoformat(),
                  handoff_message='No verified role', message='No verified role')
    row = dict(ROW, repair_state='Needs help', repair_detail=detail)
    job, point = project(**row)
    assert job['failure'] == FAILURE and point['state'] == 'review'
    detail['message'] = 'Repair service unavailable'
    job, point = project(**row)
    assert job['failure'] == detail['message'] and point['state'] == 'failed'


def test_verified_role_request_still_requires_current_proof_and_idle_companion():
    connect = MagicMock()
    cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = [dict(edition_total=100)]
    def request():
        cursor.fetchone.side_effect = [None, dict(dropbox_file_id=SOURCE['file_id']), ROW, None, None]
        return repair.request(connect, PID, 'auto-editions-repair', str(uuid4()),
                              recovery_at=STAMP.isoformat(), reviewed_roles=True)

    with patch('auto_editions_onboarding_store.Queue.audit') as audit, \
            patch('auto_editions_role_evidence.resolution', return_value=None) as roles, \
            patch.object(recovery, 'native_runtime'), patch.object(recovery, 'resize_fix_available') as idle:
        with pytest.raises(ValueError, match='Reviewed source'):
            request()
        roles.return_value = dict(exact_role_ids=True, recovery_checkpoint=STAMP.isoformat())
        idle.return_value = False
        with pytest.raises(ValueError, match='Companion'):
            request()
        audit.assert_not_called()
        idle.return_value = True
        assert request()['state'] == 'Queued'
        audit.assert_called_once()


def test_only_changed_artwork_allows_fresh_inspection_without_reviewed_roles():
    row = dict(ROW, dropbox_file_id=SOURCE['file_id'])
    assert recovery.classify(row, {})['action'] is None
    assert recovery.classify(dict(row, inventory_metadata=asset(rev='a2')), {})['action'] is None
    changed = dict(row, inventory_metadata=asset(rev='a2', content_hash='b'*64))
    assert recovery.classify(changed, {})['action'] == 'retry_source'
    assert recovery.classify(dict(changed, priority=0), {})['action'] is None
    assert recovery.classify(dict(changed, reset_cancellation=dict(stage='Confirmed')), {})['action'] is None
    assert automatic_roles(inspection(), 100, SOURCE, None)[0]['reference_number'] == 1


@pytest.mark.parametrize('changes, state', [
    (dict(repair_state='Codex repairing'), 'running'),
    (dict(repair_state='Queued'), 'waiting'),
    (dict(cancellation_stage='Cancelling'), 'pending'),
    (dict(reason='Download interrupted'), 'failed'),
    (dict(replacement_stage='Failed'), 'failed'),
    (dict(status='Blocked', preparation_hash='b'*64, technical_state='Failed'), 'failed'),
    (dict(status='Cloud Ready', preparation_hash='b'*64), 'complete'),
])
def test_newer_work_and_independent_failures_keep_their_own_state(changes, state):
    _, point = project(**dict(ROW, **changes))
    assert point['state'] == state
