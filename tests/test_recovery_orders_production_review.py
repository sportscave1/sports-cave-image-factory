"""Synthetic production readbacks, with no supplier or database connection."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

import orders_diagnostics as diagnostics
import prodigi_preparation as prep
import prodigi_status_sync as sync
from orders_progress import apply_progress
from recovery_signals import checkpoint


def production_failure(download):
    asset = dict(url='https://fixture.invalid/print', printArea='default', status='Complete')
    order = dict(id='1', merchantReference='fixture', status='in_production',
                 items=[dict(id='2', assets=[asset])])
    value = dict(status='Complete', order_id='1', item_id='2', url_hash=prep.digest(asset['url']),
                 dashboard_qa=dict(before=deepcopy(order)), api_artwork=dict(phase='verified'),
                 submission=dict(confirmed=True, finalised=True), certificate_url='private-fixture')
    if download:
        asset['status'] = 'FailedToDownload'
    else:
        order['issues'] = ['private-fixture']
    saved = []
    sync.refresh(value, order, saved.append)
    assert saved == [value] and value['status'] == 'Needs review'
    assert 'last_failure' not in value and 'certificate' in value['message']
    return value


def report(monkeypatch, value):
    before = deepcopy(value)
    receipt = value['submission']
    issue = value['supplier_sync']['artwork_issue']
    failure = value.get('last_failure', {})
    row = dict(unit='1', status=value['status'], supplier=receipt['supplier_status'],
               verified=value.get('api_artwork', {}).get('phase') == 'verified',
               confirmed=receipt.get('confirmed'), issue_kind=issue['kind'] if issue['active'] else None,
               diagnostic=value['message'], stage=failure.get('stage'), failure_at=None,
               lookup=None, lookup_message=None, repair=None, signin=False,
               updated_at=datetime.now(timezone.utc))
    cursor = MagicMock()
    cursor.fetchall.return_value = [row]
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(diagnostics, 'read_connection', lambda _: nullcontext(conn))
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    job, = diagnostics.feed(None, [])['jobs']
    header = dict(id='1', state='failed', percent=0, can_restart=False)
    apply_progress(header, dict(value=value), None, False)
    assert value == before
    sql, _ = cursor.execute.call_args.args
    assert cursor.execute.call_count == 1 and sql.lstrip().startswith('SELECT')
    result = checkpoint('orders', job)
    assert 'private-fixture' not in str(result)
    assert result['state'] == 'failed' and not result['recoverable']
    assert not result['attempts'] and not result['dispatch'] and not header['can_restart']
    return result, header, sql


@pytest.mark.parametrize('download, label', [
    (True, 'Supplier artwork download failed'),
    (False, 'Supplier reported a production issue'),
])
def test_retained_certificate_is_not_the_failed_guard(monkeypatch, download, label):
    result, header, sql = report(monkeypatch, production_failure(download))
    assert result['evidence'] == [label, 'Supplier original verified']
    assert result['stage'] == 'Supplier production check'
    assert result['percent'] == header['percent'] == 90
    assert '{supplier_sync,artwork_issue,active}' in sql and '{supplier_sync,artwork_issue,kind}' in sql
    assert 'AS issue_kind' in sql
    assert '{submission,confirmed}' in sql and 'AS confirmed' in sql


@pytest.mark.parametrize('verified, percent', [(True, 65), (False, 0)])
def test_only_recorded_milestones_count(monkeypatch, verified, percent):
    value = production_failure(True)
    value['submission'] = dict(supplier_status='submitted')
    if not verified:
        value.pop('api_artwork')
    result, header, _ = report(monkeypatch, value)
    assert result['percent'] == header['percent'] == percent


def test_production_guard_keeps_independent_signals(monkeypatch):
    value = production_failure(False)
    value['message'] += ' Payment check required.'
    value['submission']['confirmed'] = 'false'
    result, header, _ = report(monkeypatch, value)
    assert result['evidence'] == ['Supplier reported a production issue', 'Payment check',
                                  'Supplier original verified']
    assert result['percent'] == header['percent'] == 65


@pytest.mark.parametrize('case', ['inactive', 'unknown', 'failed', 'uncertain', 'certificate', 'explicit'])
def test_other_guards_are_not_reclassified(monkeypatch, case):
    value = production_failure(True)
    issue = value['supplier_sync']['artwork_issue']
    if case == 'inactive':
        issue['active'] = False
    elif case == 'unknown':
        issue['kind'] = 'private-fixture'
    elif case == 'failed':
        value['submission']['supplier_status'] = 'failed'
    elif case == 'uncertain':
        value['status'] = 'Submission uncertain'
    elif case == 'explicit':
        prep.record_failure(value, 'submit', 'private-fixture')
    else:
        value.update(status='Certificate pending', message='Certificate upload failed')
        prep.record_failure(value, 'certificate_after_submission', value['message'])
    result, _, _ = report(monkeypatch, value)
    assert result['stage'] != 'Supplier production check'
    if case == 'failed':
        assert 'Supplier reported failure' in result['evidence']
    if case == 'uncertain':
        assert 'Submission uncertain' in result['evidence']
    if case == 'explicit':
        assert result['stage'] == 'Submission'
    if case == 'certificate':
        assert result['stage'] == 'Certificate upload' and 'Certificate check' in result['evidence']
