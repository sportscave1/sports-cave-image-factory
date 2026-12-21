"""Reproduce product selection read failures entirely in memory."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

import orders_diagnostics as diagnostics
from orders_progress import apply_progress
from prodigi_client import ReadUnavailable
import prodigi_preparation as prep
import prodigi_product_browser as product
import prodigi_units
from recovery_signals import checkpoint


def report(monkeypatch, value):
    before = deepcopy(value)
    failure = value.get('last_failure', {})
    previous = (value.get('stage_durations') or [{}])[-1].get('stage')
    row = dict(unit='1', status=value['status'], precedence=2, verified=False,
               supplier=value.get('submission', {}).get('supplier_status'), signin=False,
               repair=None, lookup=None, lookup_message=None, updated_at=datetime.now(timezone.utc),
               stage=failure.get('stage'), failure_at=failure.get('at'),
               diagnostic=failure.get('code', '') + ' ' + value.get('message', ''),
               selection_previous=previous if failure.get('error_type') == 'ReadUnavailable'
               and 'submission' not in value and 'write_intent' not in value else None,
               product_claimed='product_browser' in value)
    cursor = MagicMock()
    cursor.fetchall.return_value = [row]
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(diagnostics, 'read_connection', lambda _: nullcontext(conn))
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    job, = diagnostics.feed(None, [])['jobs']
    header = dict(id='1', state=job['state'], percent=0, can_restart=False)
    apply_progress(header, dict(value=value), None, False)
    result = checkpoint('orders', job)
    assert value == before and not header['can_restart']
    assert not result['recoverable'] and not result['attempts'] and not result['dispatch']
    assert 'private-fixture' not in str((result, header))
    sql, _ = cursor.execute.call_args.args
    assert cursor.execute.call_count == 1 and sql.lstrip().startswith('SELECT')
    return result, header, sql


@pytest.mark.parametrize('status, percent', [(product.WAITING, 35), (product.ACTIVE, 40)])
def test_selection_in_progress(monkeypatch, status, percent):
    job, header, _ = report(monkeypatch, dict(status=status))
    assert job['state'] == 'running' and job['stage'] == status
    assert job['percent'] == header['percent'] == percent


@pytest.mark.parametrize('claimed', [False, True])
def test_unavailable_read_identifies_the_guard_without_replay(monkeypatch, claimed):
    value = dict(status=product.WAITING, browser_requested=True, order_id='2', item_id='3')
    prep.measure_stage(value)
    provider = MagicMock()
    provider.order.side_effect = ReadUnavailable('private-fixture')
    cursor = MagicMock()
    key = 'prodigi_prepare:1'
    cursor.fetchall.return_value = [dict(key=key, value=value)]
    monkeypatch.setattr(product.stages, 'edit', lambda _: nullcontext(cursor))
    monkeypatch.setattr(prodigi_units, 'pending_root', lambda *_: False)
    monkeypatch.setattr(prodigi_units, 'awaiting_units', lambda *_: False)
    monkeypatch.setattr(product.browser, 'context', lambda _: (provider, None, None, False))
    monkeypatch.setattr(product.browser, 'snapshot', lambda *_: {})
    monkeypatch.setattr(product.browser, 'save', lambda _, key, data: prep.measure_stage(data))
    if claimed:
        value.update(status=product.ACTIVE, product_browser=dict(started=True))
        prep.measure_stage(value)
        product.complete(cursor, key, value, 'product-readback')
        stage, percent = 'Product selection readback', 40
    else:
        assert product.claim() is None and 'product_browser' not in value
        stage, percent = 'Product selection check', 35
    provider.order.assert_called_once_with('2')
    assert value['status'] == 'Needs review'
    job, header, sql = report(monkeypatch, value)
    assert job['state'] == 'failed' and job['evidence'] == ['Supplier read unavailable']
    assert job['stage'] == stage and stage in header['detail']
    assert 'Supplier read unavailable' in header['detail']
    assert job['percent'] == header['percent'] == percent
    assert 'AS selection_previous' in sql and 'AS product_claimed' in sql
    assert "value#>>'{last_failure,error_type}'='ReadUnavailable'" in sql
    assert "AND NOT (value ? 'submission') AND NOT (value ? 'write_intent')" in sql


def test_selection_read_keeps_revision_guard():
    value = dict(status='Needs review', message='Mapping or Dropbox revision changed',
                 stage_durations=[dict(stage=product.WAITING)])
    prep.record_failure(value, 'product_selection', 'private-fixture', 'ReadUnavailable')
    header = dict(id='1', state='failed', can_restart=True)
    apply_progress(header, dict(value=value), None, False)
    assert not header['can_restart'] and header['label'] == 'PSD revision needs review'


@pytest.mark.parametrize('case', ['stale', 'unrelated', 'claimed', 'intent', 'submitted', 'message'])
def test_no_selection_checkpoint_from_ambiguous_evidence(monkeypatch, case):
    value = dict(status='Needs review', message='ReadUnavailable private-fixture',
                 stage_durations=[dict(stage=product.WAITING)])
    prep.record_failure(value, 'unknown' if case == 'unrelated' else 'product_selection',
                        value['message'], 'ValueError' if case == 'message' else 'ReadUnavailable')
    if case == 'stale':
        value['stage_durations'].append(dict(stage='Checking QA'))
    elif case == 'claimed':
        value['product_browser'] = dict(started=True)
    elif case == 'intent':
        value['write_intent'] = True
    elif case == 'submitted':
        value['submission'] = dict(supplier_status='failed')
    job, header, _ = report(monkeypatch, value)
    assert job['percent'] == header['percent'] == 0
    assert job['stage'] == 'Order checks'
    if case == 'submitted':
        assert 'Supplier reported failure' in job['evidence']
