"""Exercise the read-only recovery feed with synthetic dashboard receipts."""
from contextlib import nullcontext
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

import orders_diagnostics as diagnostics
from orders_import_status import ORDER_WAIT
from orders_progress import apply_progress
import prodigi_preparation as prep
from recovery_signals import candidate, checkpoint, observe


def report(monkeypatch, message='', *, status='Needs review', verified=True,
           stage='dashboard_qa', supplier=None, lookup=None):
    value = dict(status=status, message=message)
    if verified:
        value['api_artwork'] = dict(phase='verified')
    if lookup:
        value['preflight_retry'] = lookup
    elif message:
        prep.record_failure(value, stage, message, 'ValueError')
    failure = value.get('last_failure', {})
    row = dict(unit='1', status=status, verified=verified, supplier=supplier, signin=False,
               lookup=lookup, lookup_message=message if lookup else None, lookup_id=None,
               repair=None, updated_at=datetime.now(timezone.utc),
               stage=failure.get('stage'), failure_at=failure.get('at'),
               qa_failure=failure.get('message') if stage == 'dashboard_qa' else None,
               diagnostic=' '.join([failure.get('code', ''), message, failure.get('message', '')]))
    cursor = MagicMock()
    cursor.fetchall.return_value = [row]
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(diagnostics, 'read_connection', lambda _: nullcontext(conn))
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    job, = diagnostics.feed(None, [])['jobs']
    sql, _ = cursor.execute.call_args.args
    assert sql.lstrip().startswith('SELECT') and cursor.execute.call_count == 1
    assert 'AS qa_failure' in sql
    header = dict(id='1', state=job['state'])
    apply_progress(header, dict(value=value), None, False)
    return checkpoint('orders', job), header


@pytest.mark.parametrize('message, label', [
    ('QA open: private-text', 'Dashboard page check'),
    ('QA product-row-abc-123: private-text', 'Product row check'),
    ('QA inserts: Saved insert names did not finish loading.', 'Saved inserts check'),
    ('QA tax-declaration: private-text', 'Tax declaration check'),
    ('The sales-tax-collected declaration was not confirmed; recheck this draft.', 'Tax declaration check'),
    ('Dashboard QA evidence is incomplete.', 'Incomplete dashboard QA evidence'),
    ('Grouped QA item IDs differ from the pinned order.', 'Grouped item identity check'),
    ('private-text QA inserts: unrecognized', 'Order check failed'),
])
def test_failure_retains_verified_milestone_and_only_fixed_evidence(monkeypatch, message, label):
    job, header = report(monkeypatch, message)
    assert job['state'] == 'failed' and job['stage'] == 'Checking dashboard QA'
    assert job['evidence'] == [label, 'Supplier original verified']
    assert job['percent'] == header['percent'] == 65
    assert not job['recoverable'] and not job['attempts'] and not job['dispatch']
    assert 'private-text' not in str(job) and 'abc-123' not in str(job)


@pytest.mark.parametrize('status, percent', [('Awaiting dashboard QA', 65), ('Checking dashboard QA', 75)])
def test_active_qa_does_not_claim_completion(monkeypatch, status, percent):
    job, header = report(monkeypatch, status=status)
    assert job['state'] == 'running' and job['stage'] == status
    assert job['percent'] == header['percent'] == percent


def test_no_inferred_verification_or_overriding_other_guards(monkeypatch):
    job, _ = report(monkeypatch, 'QA inserts: private-text', verified=False)
    assert job['percent'] == 0 and job['evidence'] == ['Saved inserts check']
    job, _ = report(monkeypatch, 'QA inserts: private-text', stage='submit', supplier='failed')
    assert job['stage'] == 'Submission' and job['state'] == 'failed'
    assert job['evidence'] == ['Supplier reported failure', 'Supplier original verified']
    job, _ = report(monkeypatch, 'Mapping or Dropbox revision changed; prepare and approve again.')
    assert job['evidence'] == ['Dropbox revision changed', 'Supplier original verified']


def test_repeated_qa_failure_preserves_review_even_with_new_timestamp(monkeypatch):
    now = int(datetime.now(timezone.utc).timestamp())
    state = dict(started=now)
    job, _ = report(monkeypatch, 'QA inserts: Timeout')
    assert job['evidence'] == ['Timeout', 'Saved inserts check', 'Supplier original verified']
    feed = dict(enabled=True, online=True, jobs=[job])
    observe(state, {'orders': feed}, now)
    watch = candidate(state, now)
    watch.update(status='Needs human review', sent=job)
    feed['jobs'] = [dict(job, updated=datetime.fromtimestamp(now+35, timezone.utc).isoformat())]
    observe(state, {'orders': feed}, now+35)
    assert candidate(state, now+35) is None
    assert not state['history'] and len(watch['trail']) == 1


def test_import_wait_and_uncertain_submission_remain_distinct(monkeypatch):
    job, header = report(monkeypatch, ORDER_WAIT, status='Queued', verified=False,
                         lookup=dict(failures=4, stage='supplier_match'))
    assert job['stage'] == 'Prodigi import missing' and job['attempts'] == 4
    assert job['percent'] == header['percent'] == 30 and not header['can_restart']
    assert 'Automatic retry scheduled' in job['evidence']
    job, _ = report(monkeypatch, 'QA inserts: private-text', status='Submission uncertain', stage='submit')
    assert 'Submission uncertain' in job['evidence'] and 'Saved inserts check' not in job['evidence']
    assert job['state'] == 'failed' and not job['recoverable']
