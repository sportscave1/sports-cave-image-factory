"""Offline dashboard failures, diagnostic checkpoints and guarded QA retries."""
from contextlib import nullcontext
from copy import deepcopy
from time import time

import pytest

from orders_artwork_recovery import observations
import prodigi_dashboard_qa as qa
import prodigi_preparation as prep
from recovery_signals import candidate, observe
from test_prodigi_dashboard_qa import fixture
from test_recovery_orders_colour_readback import report


CLOSE = 'QA inserts: Saved inserts dialog did not close.'


@pytest.fixture
def draft(monkeypatch):
    value, source, supplier, _ = fixture()
    value['api_artwork'] = dict(phase='verified', asset_id='private-fixture')
    key = prep.PREFIX + str(value['allocation_id'])
    monkeypatch.setattr(qa.stages, 'edit', lambda lock: nullcontext(None))
    monkeypatch.setattr(qa.browser, 'context', lambda k: (supplier, lambda aid: source, None, False))
    monkeypatch.setattr(qa.browser, 'read', lambda cur, k: deepcopy(value))

    def save(cur, k, row):
        assert k == key
        value.clear()
        value.update(deepcopy(row))

    monkeypatch.setattr(qa.browser, 'save', save)

    def fail(message):
        value.update(status=qa.ACTIVE, dashboard_qa=dict(
            token_hash=prep.digest('fixture'), policy=qa.POLICY, claimed_at=prep.now(),
            started=False, before=deepcopy(supplier.data)))
        assert qa.finish(key, 'fixture', None, error=message)['status'] == 'Needs review'
        assert value['dashboard_qa']['verified'] is False
        assert value['last_failure']['error_type'] == 'ValueError'
        assert value['last_failure']['message'] == value['message'] == message
        return key

    return value, supplier, fail


@pytest.mark.parametrize('message, label', [
    ('QA inserts: Saved inserts button did not become ready.', 'Saved inserts button not ready'),
    ('QA inserts: Saved inserts dialog did not open after two attempts.', 'Saved inserts dialog open timeout'),
    ('QA inserts: Saved insert names did not finish loading.', 'Saved insert names load timeout'),
    (CLOSE, 'Saved inserts dialog close timeout'),
    ('QA inserts: A unique Cancel control is required.', 'Saved inserts cancel control missing or ambiguous'),
    ('QA inserts: The exact QA order changed.', 'Saved inserts order identity check'),
    ('QA inserts: The saved inserts control changed before inspection.', 'Saved inserts control changed'),
    ('QA inserts: The expected Prodigi control did not finish loading.', 'Saved inserts supplier control timeout'),
    ('QA inserts: The expected QA control did not finish loading.', 'Saved inserts QA control timeout'),
])
def test_current_insert_guard_reaches_checkpoint(draft, monkeypatch, message, label):
    value, supplier, fail = draft
    fail(message)
    job, sql = report(monkeypatch, value)
    assert "value#>>'{last_failure,message}'=value->>'message'" in sql.split('AS qa_failure')[0]
    assert job['state'] == 'failed' and job['stage'] == qa.ACTIVE and job['percent'] == 65
    assert job['evidence'] == ['Saved inserts check', label, 'Supplier original verified']
    value['message'] = 'private-fixture'
    assert label not in report(monkeypatch, value)[0]['evidence']
    assert not supplier.writes


def test_unknown_insert_failure_does_not_infer_close(draft, monkeypatch):
    value, _, fail = draft
    fail(CLOSE + ' private-fixture')
    assert report(monkeypatch, value)[0]['evidence'] == ['Saved inserts check', 'Supplier original verified']


def test_insert_review_neither_requests_artwork_repair_nor_blocks_next_order(draft, monkeypatch):
    value, _, fail = draft
    fail(CLOSE)
    job, _ = report(monkeypatch, value)
    now = int(time())
    state = dict(started=now)
    feed = dict(enabled=True, online=True, jobs=[job])
    observe(state, {'orders': feed}, now)
    watch = candidate(state, now)
    watch.update(status='Needs human review', sent=job, sent_at=now, diagnosis_checked=watch['incident'])
    assert observations(state, now) == []
    feed['jobs'].append(dict(job, id='2'))
    observe(state, {'orders': feed}, now + 1)
    assert candidate(state, now + 1)['latest']['id'] == '2'
    assert watch['status'] == 'Needs human review'


def test_close_timeout_requeues_only_qa_twice(draft):
    value, supplier, fail = draft
    original = deepcopy(value)
    for count in (1, 2):
        key = fail(CLOSE)
        assert qa._recover_item_qa(key)
        assert value['qa_prepermit_recoveries'] == count and value['status'] == qa.WAITING
        assert 'dashboard_qa' not in value and 'last_failure' not in value
        for field in ('browser', 'api_artwork', 'snapshot', 'url_hash', 'fingerprint'):
            assert value[field] == original[field]
    key = fail(CLOSE)
    assert not qa._recover_item_qa(key)
    assert value['status'] == 'Needs review' and not supplier.writes


@pytest.mark.parametrize('guard', ['started', 'submitted', 'changed'])
def test_close_timeout_cannot_override_guards(draft, guard):
    value, supplier, fail = draft
    key = fail(CLOSE)
    if guard == 'started':
        value['dashboard_qa']['started'] = True
    elif guard == 'submitted':
        value['submission'] = dict(confirmed=False)
    else:
        supplier.data['items'][0]['assets'][0]['url'] = 'changed'
    before = deepcopy(value)
    assert not qa._recover_item_qa(key)
    assert value == before and not supplier.writes
