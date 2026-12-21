"""Offline, synthetic order checkpoints. No supplier or desktop calls."""
import time
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

import orders_diagnostics as diagnostics
from orders_progress import apply_progress
from prodigi_client import ReadUnavailable
import prodigi_preparation as prep
import prodigi_product_browser as product
import recovery_companion as server
import recovery_signals as signals
from test_auto_editions_jobs import database
from test_prodigi_product_browser import blank, saved, store


def unavailable(code=500):
    return ReadUnavailable(f'Prodigi returned HTTP {code}; no replacement order was created.')


def save(store, value):
    with store() as conn, conn.cursor() as cur:
        prep.save(cur, value)


def test_temporary_preclaim_errors_back_off_then_diagnose_once(blank, store, monkeypatch):
    now = int(time.time())
    clock = Mock()
    clock.now.side_effect = lambda _: datetime.fromtimestamp(now, timezone.utc)
    monkeypatch.setattr(product, 'datetime', clock)
    read = Mock(side_effect=unavailable())
    monkeypatch.setattr(blank, 'order', read)
    for attempt, delay in enumerate((30, 120, 300), 1):
        assert product.claim() is None
        v = saved()
        assert v['selection_read_retry'] == dict(attempts=attempt, due=now + delay)
        assert v['status'] == product.WAITING and 'product_browser' not in v
        now += delay - 1
        assert product.claim() is None and read.call_count == attempt
        now += 1
    assert product.claim() is None and read.call_count == 4
    v = saved()
    assert 'selection_read_retry' not in v and v['status'] == 'Needs review'
    assert 'product_browser' not in v and not blank.writes
    job, = diagnostics.feed(store, [])['jobs']
    observed = signals.checkpoint('orders', job)
    label = 'Prodigi HTTP 500 before product selection'
    assert observed['evidence'][0] == label and not observed['recoverable']
    header = dict(id='1', state='failed')
    diagnosis = dict(stage=observed['stage'], signal=label)
    assert apply_progress(header, dict(value=v, diagnosis=diagnosis), None, False)
    diagnosis['signal'] = 'Supplier read unavailable'
    assert not apply_progress(header, dict(value=v, diagnosis=diagnosis), None, False)
    assert label in header['detail']
    feeds = {lane:dict(jobs=[], enabled=True, online=True) for lane in signals.LANES}
    feeds['orders']['jobs'] = [dict(observed, evidence=['Supplier read unavailable'])]
    monkeypatch.setattr(server, 'snapshot', lambda *_: feeds)
    monkeypatch.setattr(server, 'resume', lambda *_: pytest.fail('unexpected replay'))
    now = int(time.time())
    def tick(n, **kw):
        return server.tick(store, dict(ready=True, order_diagnostics=True, order_release=True, **kw), now+n, now+n)
    old = tick(1)['dispatch']
    tick(2, result=dict(incident=old['incident'], ok=False))
    feeds['orders']['jobs'] = [observed]
    new = tick(3)['dispatch']
    assert new['incident'] != old['incident'] and not new['order_release']
    assert label in new['sent']['evidence']
    tick(4, result=dict(incident=new['incident'], ok=False, retry=True))
    observed['updated'] = datetime.now(timezone.utc).isoformat()
    assert not tick(5)['dispatch']
    assert product.claim() is None and read.call_count == 4 and saved() == v


def test_preclaim_read_recovers_only_after_rechecking_draft(blank, store, monkeypatch):
    read = Mock(side_effect=[unavailable(503), blank.order('99')])
    monkeypatch.setattr(blank, 'order', read)
    assert product.claim() is None
    v = saved()
    v['selection_read_retry']['due'] = 0
    save(store, v)
    assert product.claim()['kind'] == 'product'
    assert 'selection_read_retry' not in saved()
    assert product.claim() is None and read.call_count == 2 and not blank.writes


@pytest.mark.parametrize('status', ['Needs attention', 'Status unavailable'])
def test_attention_is_an_error_not_a_permit(blank, store, status):
    v = saved()
    v.update(status=status, message='private-fixture')
    save(store, v)
    job, = diagnostics.feed(store, [])['jobs']
    observed = signals.checkpoint('orders', job)
    assert observed['state'] == 'failed' and status in observed['evidence']
    assert 'private-fixture' not in str(observed)
    assert not observed['recoverable'] and product.claim() is None and not blank.writes
    now = int(time.time())
    state = dict(started=now)
    signals.observe(state, dict(orders=dict(jobs=[observed], enabled=True, online=True)), now)
    assert signals.candidate(state, now)['reason'] == 'Failed'


def test_review_during_backoff_blocks_the_next_supplier_read(blank, store, monkeypatch):
    read = Mock(side_effect=unavailable(502))
    monkeypatch.setattr(blank, 'order', read)
    assert product.claim() is None
    v = saved()
    v['selection_read_retry']['due'] = 0
    v['status'] = 'Needs review'
    save(store, v)
    assert product.claim() is None and read.call_count == 1
    assert saved()['status'] == 'Needs review' and not blank.writes
