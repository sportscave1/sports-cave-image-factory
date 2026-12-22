"""Synthetic API readback receipts. No supplier, database or browser session."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

import orders_diagnostics as diagnostics
from orders_progress import apply_progress
import prodigi_api_artwork as api
from prodigi_browser import OriginalMismatch
import prodigi_preparation as prep
from recovery_signals import checkpoint


def report(monkeypatch, value):
    before = deepcopy(value)
    receipt = value['api_artwork']
    failure = value.get('last_failure', {})
    message = value.get('message', '')
    previous = (value.get('stage_durations') or [{}])[-1].get('stage')
    row = dict(unit='1', status=value['status'], precedence=2, signin=False, repair=None,
               supplier=None, verified=receipt.get('phase') == 'verified', lookup=None,
               lookup_message=None, updated_at=datetime.now(timezone.utc),
               stage=failure.get('stage'), failure_at=failure.get('at'),
               diagnostic=' '.join([failure.get('code', ''), message, failure.get('message', '')]),
               api_phase=receipt.get('phase'),
               original_reads=receipt.get('original_read_mismatch', {}).get('observations'),
               saved_reads=receipt.get('saved_read_mismatch', {}).get('observations'),
               api_failure=message if previous == 'API artwork uploading'
               and failure.get('stage') == 'api.artwork'
               and failure.get('error_type') == 'ValueError' and failure.get('message') == message
               and 'submission' not in value and 'write_intent' not in value else None)
    cursor = MagicMock()
    cursor.fetchall.return_value = [row]
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(diagnostics, 'read_connection', lambda _: nullcontext(conn))
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    job, = diagnostics.feed(None, [])['jobs']
    result = checkpoint('orders', job)
    header = dict(id='1', state=job['state'], percent=0, can_restart=job['state'] == 'failed')
    apply_progress(header, dict(value=value), None, False)
    assert before == value and 'private-fixture' not in str((result, header))
    assert not result['recoverable'] and not result['attempts'] and not result['dispatch']
    sql, _ = cursor.execute.call_args.args
    assert cursor.execute.call_count == 1 and sql.lstrip().startswith('SELECT')
    return result, header, sql


@pytest.mark.parametrize('kind, phase, expected, stage, signal', [
    ('original', 'ingest_intent', 55, 'Checking supplier original', 'Supplier original mismatch'),
    # A restart checks the original again even after an attachment attempt.
    ('original', 'patch_intent', 60, 'Checking supplier original', 'Supplier original mismatch'),
    ('saved', 'patch_intent', 60, 'Checking saved artwork', 'Saved artwork mismatch'),
])
def test_active_waiting_and_stopped_readback(monkeypatch, kind, phase, expected, stage, signal):
    receipt = dict(phase=phase, asset_id='private-fixture', attempts=int(phase == 'patch_intent'))
    value = dict(status='API artwork uploading', api_artwork=receipt)
    prep.measure_stage(value)
    active, header, _ = report(monkeypatch, value)

    def differ():
        raise OriginalMismatch('private-fixture', reason='different_bytes')

    for _ in range(2):
        with pytest.raises(api.ReadUnavailable):
            api.stable_read(value, kind, differ, lambda _: None)
    value['status'] = 'API artwork waiting'
    prep.measure_stage(value)
    waiting, waiting_header, _ = report(monkeypatch, value)
    value['status'] = 'API artwork uploading'
    prep.measure_stage(value)
    receipt[kind + '_read_mismatch']['first_at'] = '2020-01-01T00:00:00+00:00'
    with pytest.raises(ValueError, match='automatic writes stopped') as stop:
        api.stable_read(value, kind, differ, lambda _: None)
    value.update(status='Needs review', message=str(stop.value))
    prep.record_failure(value, 'api.artwork', value['message'], type(stop.value).__name__)
    prep.measure_stage(value)
    failed, stopped, sql = report(monkeypatch, value)
    assert failed['state'] == 'failed' and failed['evidence'] == [signal]
    assert failed['stage'] == stage and stage in stopped['detail'] and signal in stopped['detail']
    assert failed['percent'] == stopped['percent'] == expected and not stopped['can_restart']
    assert active['state'] == waiting['state'] == 'running' and not waiting['evidence']
    assert active['percent'] == header['percent'] == (50 if phase == 'ingest_intent' else 60)
    assert waiting['percent'] == waiting_header['percent'] == expected
    for field in ('api_phase', 'original_reads', 'saved_reads', 'api_failure'):
        assert 'AS ' + field in sql


@pytest.mark.parametrize('case', ['stale', 'missing', 'other', 'intent', 'submitted', 'text',
                                  'early', 'malformed', 'wrong_phase', 'untyped'])
def test_unproven_readback_does_not_infer_progress(monkeypatch, case):
    message = 'Supplier original repeatedly differs from the archived JPG; automatic writes stopped.'
    value = dict(status='Needs review', message=message,
                 stage_durations=[dict(stage='API artwork uploading')],
                 api_artwork=dict(phase='ingest_intent', original_read_mismatch=dict(observations=3)))
    prep.record_failure(value, 'api.artwork', message, 'ValueError')
    if case == 'stale':
        value['stage_durations'].append(dict(stage='Queued'))
    elif case == 'missing':
        del value['api_artwork']['original_read_mismatch']
    elif case == 'other':
        value['last_failure']['stage'] = 'qa'
    elif case == 'intent':
        value['write_intent'] = True
    elif case == 'submitted':
        value['submission'] = dict(confirmed=True)
    elif case == 'early':
        value['api_artwork']['original_read_mismatch']['observations'] = 2
    elif case == 'malformed':
        value['api_artwork']['original_read_mismatch']['observations'] = '3'
    elif case == 'wrong_phase':
        value['api_artwork']['phase'] = 'prepared'
    elif case == 'untyped':
        del value['last_failure']['error_type']
    else:
        value['message'] = 'private-fixture'
    job, header, _ = report(monkeypatch, value)
    assert job['state'] == 'failed' and job['percent'] == header['percent'] == 0
    assert job['stage'] != 'Checking supplier original'
