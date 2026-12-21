"""Synthetic supplier guards and read-only recovery checkpoints."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import orders_diagnostics as diagnostics
from orders_import_status import LINE_WAIT, ORDER_WAIT
from orders_progress import apply_progress
from prodigi_client import ReadUnavailable
import prodigi_preparation as prep
from recovery_signals import checkpoint


def report(monkeypatch, value):
    before = deepcopy(value)
    failure = value.get('last_failure', {})
    durations = value.get('stage_durations') or []
    retry = value.get('preflight_retry')
    matching = failure.get('stage') == 'supplier_match' and 'submission' not in value
    row = dict(unit='1', status=value['status'], precedence=2, verified=False,
               supplier=value.get('submission', {}).get('supplier_status'), signin=False,
               repair=None, updated_at=datetime.now(timezone.utc),
               stage=failure.get('stage'), failure_at=failure.get('at'),
               match_failure=failure.get('message') if matching else None,
               was_queued=bool('submission' not in value and durations and durations[-1]['stage'] == 'Queued'),
               lookup=retry, lookup_message=value.get('message') if retry else None, lookup_id=None,
               diagnostic=' '.join((failure.get('code', ''), value.get('message', ''), failure.get('message', ''))))
    cursor = MagicMock()
    cursor.fetchall.return_value = [row]
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(diagnostics, 'read_connection', lambda _: nullcontext(conn))
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    job, = diagnostics.feed(None, [])['jobs']
    header = dict(id='1', state=job['state'], percent=0, can_restart=False)
    apply_progress(header, dict(value=value), None, False)
    assert value == before
    sql, _ = cursor.execute.call_args.args
    assert cursor.execute.call_count == 1 and sql.lstrip().startswith('SELECT')
    return checkpoint('orders', job), header, sql


def fixture_order():
    snapshot = dict(identity=dict(order_id='1', line_id='2'), order_reference='#1',
                    mapping=dict(prodigi_code='print', frame='Unframed'))
    item = dict(id='4', merchantReference='2', quantity=1, sku='print')
    order = dict(id='3', merchantReference='#1', status='draft', allowedActions=['update'], items=[item])
    return snapshot, order


@pytest.mark.parametrize('case, label', [
    ('orders', 'No unique supplier order match'),
    ('lines', 'No unique supplier line match'),
    ('quantity', 'Numbered item quantity check'),
    ('product', 'Supplier SKU mismatch'),
    ('editable', 'Supplier draft is not editable'),
    ('identifier', 'Invalid supplier order or item ID'),
])
def test_matching_guard_retains_last_queued_milestone(monkeypatch, case, label):
    snapshot, order = fixture_order()
    orders = [order]
    if case == 'orders':
        orders.append(dict(order, id='5'))
    elif case == 'lines':
        order['items'].append(dict(order['items'][0], id='6'))
    elif case == 'quantity':
        order['items'][0]['quantity'] = 2
    elif case == 'product':
        order['items'][0]['sku'] = 'private-fixture'
    elif case == 'identifier':
        order['items'][0]['id'] = 'invalid id'
    else:
        order['status'] = 'private-fixture'
    provider = SimpleNamespace(find=lambda _: orders, order=lambda _: order)
    with pytest.raises(ValueError) as caught:
        ids = prep.discover(snapshot, provider, wait_for_import=True)
        prep.validate_order(order, snapshot, *ids)
    assert not isinstance(caught.value, ReadUnavailable)
    value = dict(status='Preparing JPG', snapshot=snapshot)
    prep.measure_stage(value)
    value.update(status='Queued')
    prep.measure_stage(value)
    value.update(status='Needs review', message=str(caught.value))
    prep.record_failure(value, 'supplier_match', value['message'], type(caught.value).__name__)
    prep.measure_stage(value)
    job, header, sql = report(monkeypatch, value)
    assert job['stage'] == 'Matching supplier item' and job['state'] == 'failed'
    assert job['evidence'] == [label] and label in header['detail']
    assert job['percent'] == header['percent'] == 30
    assert not job['attempts'] and not job['recoverable'] and not job['dispatch']
    assert 'private-fixture' not in str((job, header))
    assert 'AS match_failure' in sql and '{stage_durations,-1,stage}' in sql


@pytest.mark.parametrize('status, percent', [('Preparing JPG', 15), ('Queued', 30)])
def test_active_preparation_milestones(monkeypatch, status, percent):
    job, header, _ = report(monkeypatch, dict(status=status, snapshot=dict(job_id='fixture')))
    assert job['state'] == 'running' and job['stage'] == status
    assert job['percent'] == header['percent'] == percent


def test_no_guess_from_current_message_or_stale_queue(monkeypatch):
    value = dict(status='Needs review', message='The exact Prodigi item is missing or ambiguous.',
                 stage_durations=[dict(stage='Queued'), dict(stage='Checking QA')])
    prep.record_failure(value, 'supplier_match', 'private-fixture', 'ValueError')
    job, header, _ = report(monkeypatch, value)
    assert job['evidence'] == ['Order check failed'] and 'private-fixture' not in str((job, header))
    assert job['percent'] == header['percent'] == 0


@pytest.mark.parametrize('submitted', [False, True])
def test_other_failure_cannot_inherit_a_match_guard(monkeypatch, submitted):
    value = dict(status='Needs review', stage_durations=[dict(stage='Queued')])
    if submitted:
        value['submission'] = dict(supplier_status='failed')
    prep.record_failure(value, 'supplier_match' if submitted else 'request',
                        'The exact Prodigi item is missing or ambiguous.', 'ValueError')
    job, header, _ = report(monkeypatch, value)
    assert job['evidence'] == (['Supplier reported failure'] if submitted else ['Order check failed'])
    assert 'No unique supplier item match' not in header.get('detail', '')
    assert job['percent'] == header['percent'] == 0


@pytest.mark.parametrize('missing, message, label', [
    ('order', ORDER_WAIT, 'Prodigi import missing'), ('line', LINE_WAIT, 'Prodigi line missing'),
])
def test_empty_import_stays_on_automatic_worker_path(monkeypatch, missing, message, label):
    snapshot, order = fixture_order()
    order['items'] = []
    provider = SimpleNamespace(find=lambda _: [] if missing == 'order' else [order], order=lambda _: order)
    with pytest.raises(ReadUnavailable) as caught:
        prep.discover(snapshot, provider, wait_for_import=True)
    assert str(caught.value) == message
    value = dict(status='Queued', message=message, preflight_retry=dict(stage='supplier_match', failures=4))
    job, header, _ = report(monkeypatch, value)
    assert job['stage'] == header['label'] == label and job['attempts'] == 4
    assert 'Automatic retry scheduled' in job['evidence'] and not header['can_restart']
