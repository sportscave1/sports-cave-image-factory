"""Exercise the queued worker against in-memory receipts only."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

import orders_api_artwork
import orders_diagnostics as diagnostics
from orders_progress import apply_progress
import prodigi_full_qa
import prodigi_preparation as prep
from recovery_signals import checkpoint


def stopped(monkeypatch, conflict):
    snapshot = dict(job_id='fixture')
    saved = dict(status='Preparing JPG', allocation_id=1, snapshot=snapshot,
                 order_id='', item_id='', history=[], fingerprint=prep.digest(snapshot))
    prep.measure_stage(saved)
    saved['status'] = 'Queued'
    prep.measure_stage(saved)
    cursor = MagicMock()
    cursor.fetchone.side_effect = [dict(acquired=True), dict(value=deepcopy(saved)), dict(occupied=True)]
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(prep, 'connect', lambda: nullcontext(conn))
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    monkeypatch.setattr(prep, 'read', lambda _: deepcopy(saved))
    monkeypatch.setattr(prep, 'resolve', lambda _: snapshot)
    monkeypatch.setattr(prep, 'Client', object)
    monkeypatch.setattr(prep, 'discover', lambda *a, **kw: ('2', '3'))
    monkeypatch.setattr(orders_api_artwork, 'routed', lambda _: True)
    monkeypatch.setattr(prodigi_full_qa, 'live_enabled', lambda: True)

    def validate(_):
        if not conflict:
            raise ValueError('private-fixture')

    def save(_, value, *, expected):
        assert expected == saved
        prep.measure_stage(value)
        return True

    monkeypatch.setattr(prodigi_full_qa, 'validate_current_artwork', validate)
    monkeypatch.setattr(prep, 'save', save)
    value = prep.tick(queued_only=True)
    assert value['status'] == 'Needs review' and not value.get('write_intent')
    if conflict:
        assert 'last_failure' not in value and not value['item_id']
        assert 'item_id' in cursor.execute.call_args.args[0]
    else:
        assert value['last_failure']['stage'] == 'source_identity'
    return value


def report(monkeypatch, value):
    before = deepcopy(value)
    failure = value.get('last_failure', {})
    row = dict(unit='1', status=value['status'], precedence=2, verified=False, supplier=None,
               signin=False, repair=None, lookup=None, lookup_message=None, lookup_id=None,
               stage=failure.get('stage'), failure_at=failure.get('at'),
               diagnostic=' '.join([failure.get('code', ''), value['message'], failure.get('message', '')]).strip(),
               was_queued=value['stage_durations'][-1]['stage'] == 'Queued' and 'submission' not in value,
               updated_at=datetime.now(timezone.utc))
    cursor = MagicMock()

    def project(sql, args):
        assert sql.lstrip().startswith('SELECT')
        assert "value->>'message'=%s AND NOT (value ? 'write_intent') AS allocation_conflict" in sql
        assert "value#>>'{stage_durations,-1,stage}'='Queued' AND NOT (value ? 'submission') AS was_queued" in sql
        assert len(args) == sql.count('%s') == 3
        row['allocation_conflict'] = value['message'] == args[0] and 'write_intent' not in value
        cursor.fetchall.return_value = [row]

    cursor.execute.side_effect = project
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(diagnostics, 'read_connection', lambda _: nullcontext(conn))
    job, = diagnostics.feed(None, [])['jobs']
    header = dict(id='1', state='failed', percent=0, can_restart=True)
    apply_progress(header, dict(value=value), None, False)
    assert cursor.execute.call_count == 1 and value == before
    result = checkpoint('orders', job)
    assert result['state'] == 'failed' and not result['recoverable']
    assert not result['attempts'] and not result['dispatch']
    assert 'private-fixture' not in str((result, header))
    return result, header


@pytest.mark.parametrize('conflict, stage, signal', [
    (True, 'Supplier item ownership', 'Supplier item reserved for another allocation'),
    (False, 'Artwork source check', 'Artwork source identity check failed'),
])
def test_queued_guard_identified_without_replay(monkeypatch, conflict, stage, signal):
    job, header = report(monkeypatch, stopped(monkeypatch, conflict))
    assert (job['stage'], job['evidence']) == (stage, [signal])
    assert job['percent'] == header['percent'] == 30
    assert stage in header['detail'] and signal in header['detail']
    if conflict:
        assert not header['can_restart']


def test_source_check_keeps_specific_evidence(monkeypatch):
    value = stopped(monkeypatch, False)
    prep.record_failure(value, 'source_identity', value['message'], 'MissingJPG')
    job, header = report(monkeypatch, value)
    assert job['stage'] == 'Artwork source check'
    assert job['evidence'] == ['Missing JPG'] and 'Missing JPG' in header['detail']


@pytest.mark.parametrize('case', ['suffix', 'other_stage', 'submitted', 'write_intent', 'stale'])
def test_no_conflict_inferred_from_ambiguous_receipts(monkeypatch, case):
    value = stopped(monkeypatch, True)
    if case == 'suffix':
        value['message'] += ' private-fixture'
    elif case == 'other_stage':
        prep.record_failure(value, 'request', 'private-fixture', 'ValueError')
    elif case == 'stale':
        value['stage_durations'].append(dict(stage='Checking QA'))
    elif case == 'submitted':
        value['submission'] = dict(confirmed=True)
    else:
        value['write_intent'] = True
    job, header = report(monkeypatch, value)
    assert job['evidence'] == ['Order check failed']
    assert 'ownership' not in str((job, header))
    assert job['percent'] == header['percent'] == 0
