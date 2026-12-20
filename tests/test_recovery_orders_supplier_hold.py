"""Offline supplier holds. No queries to real orders, billing or browser sessions."""
import json
import time

import pytest

import orders_companion_header as header
import orders_diagnostics as diagnostics
import orders_prodigi_grid as grid
import prodigi_status_sync as sync
import recovery_companion as server
import recovery_signals as signals
from prodigi_download_guard import hold_reason, issue_label
from test_auto_editions_jobs import database
from test_orders_auto_jpg import tables
from test_prodigi_status_sync import submitted


def held():
    value, provider = submitted()
    value['api_artwork'] = dict(phase='verified')
    value['submission'].update(phase='posting', attempted_at='earlier', download_pending=True)
    provider.data.update(status='on_hold', issues=[{'code': 'unknown'}])
    provider.data['items'][0]['assets'][0]['status'] = 'NotYetDownloaded'
    return value, provider


@pytest.mark.parametrize('issues, expected', [
    ([{'code': 'order_already_exists'}], 'exists'),
    ([{'code': 'OrderAlreadyExists'}], 'exists'),
    ([{'type': 'submission_failed'}], 'submission'),
    (['HttpClient.Timeout of 100 seconds'], 'timeout'),
    ([{'detail': 'order already exists'}, {'message': 'Timed out'}], 'timeout_exists'),
    ([{'code': 'payment_required'}], 'payment'),
    ([None, {}, 5, 'private account'], 'unconfirmed'),
])
def test_fixed_labels_only_for_unconfirmed_attempts(issues, expected):
    receipt = dict(attempted_at='earlier', supplier_status='on_hold')
    assert hold_reason(issues, receipt, {}) == expected
    for other in [dict(confirmed=True),dict(attempted_at=None),dict(observed_external=True),
                  dict(supplier_status='paused'),dict(supplier_status='in_production')]:
        assert not hold_reason(issues, dict(receipt, **other), {})


def test_readbacks_preserve_spent_attempt_and_do_not_certify_a_vanishing_issue():
    value, provider = held()
    for issues in [['HttpClient.Timeout'], [{'detail': 'order already exists'}], ['unknown'], []]:
        provider.data['issues'] = issues
        sync.refresh(value, provider.data, lambda _: None)
        assert value['status'] == 'Needs review'
        assert not value.get('certificate_url') and 'certificate' not in value['message']
        assert value['submission']['attempted_at'] == 'earlier' and not provider.submits
    assert issue_label(value) == 'timeout, order exists'
    provider.data['items'][0]['assets'][0]['status'] = 'FailedToDownload'
    sync.refresh(value, provider.data, lambda _: None)
    assert issue_label(value) == 'download failed'
    assert not provider.submits


def test_database_hold_diagnoses_once_with_no_retry_or_raw_data(database, monkeypatch):
    jobs, sql = database
    tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    value, provider = held()
    provider.data['issues'] = ['private message with no specific cause']
    sync.refresh(value, provider.data, lambda _: None, invoices=lambda: {})
    assert issue_label(value) == 'check submission'
    assert 'private' not in value['message'] and 'certificate' not in value['message']
    assert 'download failure' not in value['message']
    def save():
        sql.execute("""INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1',%s::jsonb)
                       ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=now()""",
                    (json.dumps(value),))
    save()
    monkeypatch.setattr('orders_artwork_repair.batch', lambda *_: {})
    summary = grid.batch_status([1], summary=True, read_connection=jobs.connect)['1']
    assert issue_label(summary) == issue_label(value)
    job, = diagnostics.feed(jobs.connect, [])['jobs']
    observed = signals.checkpoint('orders', job)
    assert observed['stage'] == 'Supplier submission check'
    assert 'Billing unconfirmed' in observed['evidence']
    assert 'Supplier image download pending' in observed['evidence']
    assert 'private' not in str(observed) and not observed['recoverable']
    feeds = {lane:dict(jobs=[],enabled=True,online=True) for lane in signals.LANES}
    feeds['orders']['jobs'] = [observed]
    monkeypatch.setattr(server, 'snapshot', lambda *_: feeds)
    monkeypatch.setattr(server, 'resume', lambda *_: pytest.fail('unexpected retry'))
    now = int(time.time())
    def tick(n, **kw):
        return server.tick(jobs.connect, dict(ready=True, order_diagnostics=True, **kw), now+n, now+n)
    def status():
        item, = header.snapshot(jobs.connect)['jobs']
        assert not item['can_restart'] and item['state'] == 'failed' and item['percent'] == 65
        return item
    watch = tick(1)['dispatch']
    assert watch and status()['label'].endswith('Diagnosing')
    tick(2, result=dict(incident=watch['incident'], ok=False, retry=True))
    assert 'Codex diagnosis finished' in status()['detail']
    save()
    assert not tick(3)['dispatch']
    provider.data['issues'] = ['HttpClient.Timeout', {'detail': 'order already exists private!'}]
    sync.refresh(value, provider.data, lambda _: None, invoices=lambda: {})
    save()
    assert 'Codex diagnosis finished' not in status()['detail']
    job, = diagnostics.feed(jobs.connect, ['1'])['jobs']
    assert 'private' not in str(job) and 'existing order' in job['order_evidence'][0]
    feeds['orders']['jobs'] = [signals.checkpoint('orders', job)]
    changed = tick(4)['dispatch']
    assert changed and changed['incident'] != watch['incident']
    assert not tick(5)['dispatch']
    assert not provider.submits and not value.get('certificate_url')
