"""Offline projection of the import checkpoint into the Editions recovery feed."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from auto_editions_header import snapshot
from recovery_signals import checkpoint, observe


STAMP = datetime(2026, 1, 2, tzinfo=timezone.utc)
OLD = (STAMP - timedelta(minutes=5)).isoformat()
PID = 'gid://shopify/Product/1'


def project(changed_at=OLD, jpg_blocked=None, repair_state='Needs help', **changes):
    repair = dict(state=repair_state, changed_at=changed_at, jpg_blocked=jpg_blocked)
    row = dict(product_gid=PID, status='Blocked', reason='Technical verification pending.',
               updated_at=STAMP, priority=10, preparation_hash='a' * 64,
               technical_state='Processing', repair_detail=repair, repair_state=repair['state'],
               paused=False, online=True, waiting=0)
    row.update(changes)
    connect = MagicMock()
    cursor = connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = [row]
    feed = snapshot(connect, recovery_ids=[PID])
    job, = feed['jobs']
    return job, checkpoint('editions', job)


@pytest.mark.parametrize('technical', ['Pending', 'Processing'])
def test_new_import_verification_does_not_inherit_previous_repair_failure(technical):
    now = int(STAMP.timestamp())
    monitor = dict(started=now - 300)
    for reason, offset in [('Preparing', -248), ('Validating', -83), ('Publishing', -50)]:
        _, signal = project(status='Preparing', reason=reason, lease_valid=True,
                            updated_at=STAMP + timedelta(seconds=offset), technical_state=None)
        assert signal['state'] == 'running' and reason.lower() in signal['terms']
        observe(monitor, {'editions': dict(enabled=True, online=True, jobs=[signal])}, now + offset)
    job, signal = project(technical_state=technical)
    assert job['label'] == 'Verifying preparation' and job['repair'] is None
    assert signal['state'] == 'running' and not signal['error']
    assert signal['evidence'] == ['Technical verification pending']
    assert signal['percent'] == 0 and not signal['recoverable']
    observe(monitor, {'editions': dict(enabled=True, online=True, jobs=[signal])}, now + 15)
    assert 'incident' not in monitor['watches']['editions:' + PID]


def test_previous_order_warning_only_superseded_for_proven_replacement():
    detail = dict(jpg_blocked={'1': 'review'}, changed_at=OLD, jpg_preparation_hash='b'*64)
    options = dict(repair_detail=detail, replacement_stage='Complete', previous_hash='b'*64)
    job, signal = project(**options)
    assert job['state'] == 'running' and signal['state'] == 'running'
    for changes in [dict(previous_hash=None), dict(previous_hash='c'*64),
                    dict(preparation_hash='b'*64), dict(replacement_stage='Failed')]:
        _, signal = project(**{**options, **changes})
        assert signal['state'] == 'review'


def test_retry_only_opens_incident_when_progress_stops():
    monitor = {}
    job, signal = project(technical_state='Processing', verification_attempts=2)
    assert job['verification_retry'] == 1 and not signal['error']
    feed = {'editions': dict(enabled=True, online=True, jobs=[signal])}
    now = STAMP.timestamp()
    observe(monitor, feed, now)
    assert 'incident' not in monitor['watches']['editions:' + PID]
    observe(monitor, feed, now + 1801)
    assert monitor['watches']['editions:' + PID]['incident']


def test_exact_verification_failure_does_not_report_pending():
    job, signal = project(technical_state='Failed')
    assert job['label'] == 'Repair needs attention' and signal['state'] == 'failed'
    assert 'failed' in signal['terms'] and 'Technical verification pending' not in signal['evidence']
    assert not signal['recoverable']


def test_active_repair_after_failed_check_does_not_trigger_a_second_error():
    _, signal = project(technical_state='Failed', repair_state='Waiting')
    assert signal['state'] == 'waiting' and not signal['error']


@pytest.mark.parametrize('changes', [
    dict(changed_at=STAMP.isoformat()), dict(changed_at=(STAMP + timedelta(seconds=1)).isoformat()),
    dict(changed_at=None), dict(changed_at='invalid'), dict(changed_at='2026-01-01'),
    dict(technical_state=None), dict(technical_state='Superseded'), dict(preparation_hash=None),
    dict(priority=0), dict(paused=True), dict(replacement_stage='Failed'),
    dict(replacement_stage='Queued'), dict(replacement_stage='Discovering'),
    dict(replacement_manual=True), dict(reason='Source changed.'),
])
def test_unproven_or_protected_checkpoint_keeps_repair_visible(changes):
    job, signal = project(**changes)
    assert job['label'] == 'Repair needs attention'
    assert signal['state'] == 'failed' and not signal['recoverable']


def test_cancellation_and_manual_jpg_review_keep_precedence():
    for stage in ('Cancelling', 'Confirmed'):
        job, signal = project(cancellation_stage=stage)
        assert job['label'].startswith('Cancelling') and signal['state'] == 'pending'
    job, signal = project(jpg_blocked={'1': 'review'})
    assert job['manual'] and signal['state'] == 'review' and not signal['recoverable']
