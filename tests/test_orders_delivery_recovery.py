from copy import deepcopy
from datetime import datetime, timedelta, timezone
import pytest
import orders_delivery_recovery as delivery
import prodigi_preparation as prep
import prodigi_browser as browser
import prodigi_units as units
import prodigi_upload_recovery as upload
from test_auto_editions_jobs import database
from test_prodigi_preparation import store, offline
from test_prodigi_units import grouped, job, save_job, put
from test_prodigi_upload_recovery import waiting, write, KEY
from test_prodigi_browser import handoff
import orders_reconciliation as reconciliation


@pytest.mark.parametrize('change', ['none', 'consumed', 'source', 'recipient', 'quantity', 'paid', 'edit', 'other_error'])
def test_numbered_copy_recovery_preserves_consumed_adds_and_all_source_business_fences(grouped, change):
    store, provider, sources = grouped
    key = units.admit()
    old = units.claim()
    value = job(store, key)
    value.update(phase='Needs review', message=delivery.SPLIT_ERROR, unused_retries=3)
    if change == 'consumed': value['add']['started'] = True
    if change == 'edit': value['edit'] = {'intent': 'uncertain'}
    if change == 'other_error': value['message'] = 'Source changed'
    save_job(store, key, value)
    for aid in value['unit_ids']:
        v = prep.read(aid); v.update(status='Needs review', last_failure={'stage': 'unit_split'})
        put(store, v)
    if change == 'source': sources[1]['number'] += 1
    if change == 'recipient': provider.data['recipient'] = {'name': 'Changed synthetic recipient'}
    if change == 'quantity': provider.data['items'][0]['quantity'] = 1
    if change == 'paid': provider.data['charges'] = [{'id': 'paid'}]
    assert delivery.recover_units() == (change == 'none')
    current = job(store, key)
    if change == 'none':
        assert current['phase'] == units.PHASE and not current.get('add')
        assert current['unit_ids'] == value['unit_ids'] and current['before'] == value['before']
        assert delivery.recover_units() is False
        fresh = units.claim()
        assert fresh and fresh['token'] != old['token']
        with pytest.raises(PermissionError): units.handoff(old['key'], old['token'], sha256=old['sha256'])
    else:
        assert current['phase'] == 'Needs review' and current['add'] == value['add']
    assert not provider.writes


def test_current_desktop_durable_upload_task_restores_the_retired_unused_artwork(waiting):
    store, provider, _, _ = waiting
    assert upload.recover({'id': 'owner'}) == 1
    old = browser.claim(exact_item_supported=True, upload_recovery_supported=True, lease_supported=True)
    value = prep.read(1)
    value['browser']['claimed_at'] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    value['unacknowledged_handoff_recoveries'] = 3
    write(store, value)
    assert browser._recover_ready_editor({'id': 'owner'}, KEY, page_supported=True)
    stopped = prep.read(1)
    assert stopped['last_failure']['code'] == 'execution.artwork.RetryExhausted'
    reconciliation.execute(dict(config=dict(capabilities={}), value=dict(kind='upload')), {'id': 'owner'})
    assert prep.read(1)['status'] == 'Needs review'
    reconciliation.execute(dict(config=dict(capabilities={'x-sports-cave-orders-upload-recovery': '1'}),
                                value=dict(kind='upload')), {'id': 'owner'})
    current = prep.read(1)
    assert current['status'] == browser.WAITING
    assert current['delivery_recovery_policy'] == delivery.POLICY
    assert current['snapshot'] == stopped['snapshot']
    assert browser.finish(KEY, old['token'])['status'] == 'Handoff unavailable'
    assert not provider.writes


def test_current_desktop_durable_merge_task_restores_stopped_unconsumed_copies(grouped):
    store, provider, _ = grouped
    key = units.admit()
    old = units.claim()
    value = job(store, key)
    value.update(phase='Needs review', message=delivery.SPLIT_ERROR, unused_retries=3)
    save_job(store, key, value)
    for aid in value['unit_ids']:
        unit = prep.read(aid)
        unit.update(status='Needs review', last_failure={'stage': 'unit_split'})
        put(store, unit)
    reconciliation.execute(dict(config=dict(capabilities={}), value=dict(kind='merge')), {'id': 'owner'})
    assert job(store, key)['phase'] == 'Needs review'
    reconciliation.execute(dict(config=dict(capabilities={'x-sports-cave-orders-merge': '1'}),
                                value=dict(kind='merge')), {'id': 'owner'})
    current = job(store, key)
    assert current['phase'] == units.PHASE
    assert current['delivery_recovery_policy'] == delivery.POLICY
    assert not current.get('add') and current['unit_ids'] == value['unit_ids']
    assert not provider.writes
    with pytest.raises(PermissionError): units.handoff(old['key'], old['token'], sha256=old['sha256'])


@pytest.mark.parametrize('change', ['none', 'source', 'recipient', 'artwork', 'write', 'submission', 'reset', 'hidden', 'signin'])
def test_rearm_only_a_proved_empty_retired_unused_artwork_handoff(waiting, monkeypatch, change):
    store, provider, _, resolver = waiting
    assert upload.recover({'id': 'owner'}) == 1
    old = browser.claim(exact_item_supported=True, upload_recovery_supported=True, lease_supported=True)
    value = prep.read(1)
    value['browser']['claimed_at'] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    value['unacknowledged_handoff_recoveries'] = 3
    write(store, value)
    assert browser._recover_ready_editor({'id': 'owner'}, KEY, page_supported=True)
    value = prep.read(1)
    assert value['last_failure']['code'] == 'execution.artwork.RetryExhausted' and not value.get('browser')
    if change == 'recipient': provider.data['recipient'] = {'name': 'Changed synthetic recipient'}
    if change == 'artwork': provider.data['items'][0]['assets'] = [{'url': 'https://fixture.invalid/unexpected'}]
    if change == 'source':
        source = resolver(1); source['output']['sha256'] = 'e' * 64
        monkeypatch.setattr(browser, 'context', lambda _: (provider, lambda _: deepcopy(source), None, False))
    if change == 'write': value['write_intent'] = {'uncertain': True}
    if change == 'submission': value['submission'] = {'uncertain': True}
    if change == 'reset': value['reset_authorisation'] = {'uncertain': True}
    if change == 'hidden': value['hidden'] = True
    if change == 'signin': value['signin_wait'] = {'state': 'waiting'}
    write(store, value)
    assert delivery.recover_artwork({'id': 'owner'}) == (change == 'none')
    current = prep.read(1)
    if change == 'none':
        assert current['status'] == browser.WAITING and current['snapshot'] == value['snapshot']
        assert current['delivery_recovery_previous']['unacknowledged_handoff_recoveries'] == 4
        assert current['unacknowledged_handoff_recoveries'] == 0
        assert delivery.recover_artwork({'id': 'owner'}) is False
        assert browser.finish(KEY, old['token'])['status'] == 'Handoff unavailable'
    else:
        assert current['status'] == 'Needs review' and current.get('last_failure')
    assert not provider.writes
