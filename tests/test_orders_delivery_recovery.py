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
import prodigi_consolidation as merge
from test_prodigi_upload_recovery import waiting, write, KEY
from test_prodigi_browser import handoff
import orders_reconciliation as reconciliation


def exhausted_split(grouped):
    store, provider, _ = grouped
    key = units.admit()
    old = units.claim()
    assert not old['fresh_split_retry']
    saved = job(store, key)
    saved.update(delivery_recovery_policy=delivery.POLICY, unused_retries=3)
    save_job(store, key, saved)
    result = merge.finish(old['key'], old['token'], 'product-search',
                          error='The expected Prodigi control did not finish loading.')
    assert result['status'] == 'Needs review'
    assert job(store, key)['add']['failure'] == dict(step='product-search', timeout=True)
    assert not delivery.recover_units() and not provider.writes
    return key, old


def test_retry_split_requeues_both_copies_once_and_rejects_stale_ui(grouped, monkeypatch):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    import prodigi_preparation_api as api
    import files_upload_api as files
    import orders_prodigi_grid as grid
    import prodigi_reset
    store, provider, sources = grouped
    key, old = exhausted_split(grouped)
    monkeypatch.setattr(files, '_same_origin', lambda _: True)
    monkeypatch.setattr(files, '_request_user', lambda *a, **k: dict(id='owner'))
    monkeypatch.setattr(prodigi_reset, 'reset_order', lambda *_: pytest.fail('No individual Reset'))
    client = TestClient(Starlette(routes=[Route('/restart', api.restart_order, methods=['POST'])]))
    current = prep.read(2)
    row = grid.review(current, {'edition_order_id': 2}, '')
    assert not row['can_reset'] and 'product-search' in row['message']
    assert all(item['state'] == 'pending' for item in row['items'])
    assert not grid.review(dict(current, _inbox={'blocking': True}), {'edition_order_id': 2}, '')['split_failure_at']
    body = dict(allocation_id=2, split_failure_at=row['split_failure_at'])
    assert body['split_failure_at'] == current['last_failure']['at']
    def post(payload):
        return client.post('/restart', json=payload, headers={'Origin': 'https://fixture.invalid'})
    assert post(dict(body, split_failure_at='stale')).status_code == 409
    assert post(body).json() == {'status': units.PHASE}
    assert post(body).status_code == 409
    for aid in (1, 2):
        v = prep.read(aid)
        assert v['status'] == units.PHASE and v['snapshot'] == sources[aid]
        assert not v.get('last_failure') and v['unit_split'] == key
    fresh = units.claim()
    assert fresh['fresh_split_retry'] and fresh['token'] != old['token']
    with pytest.raises(PermissionError):
        merge.permit(old['key'], old['token'], old['sha256'])
    assert not provider.writes


@pytest.mark.parametrize('change', ['started', 'permit', 'edit', 'wrong_target', 'cloud', 'hold',
                                    'changed_unit', 'changed_order', 'missing_sibling', 'submission'])
def test_requested_split_retry_never_bypasses_draft_or_permit_checks(grouped, monkeypatch, change):
    store, provider, sources = grouped
    key, old = exhausted_split(grouped)
    saved = job(store, key)
    if change == 'started': saved['add']['started'] = True
    if change == 'permit': saved['add']['permitted_at'] = prep.now()
    if change == 'edit': saved['edit'] = dict(body={'quantity': 1})
    if change == 'wrong_target': saved['add']['allocation_id'] = 1
    if change == 'cloud': saved['cloud_since'] = prep.now()
    if change == 'hold':
        monkeypatch.setattr('inbox_companion.submission_guard', lambda _: (_ for _ in ()).throw(ValueError('hold')))
    if change == 'changed_unit': sources[2]['number'] += 1
    if change == 'changed_order': provider.data['items'][0]['quantity'] = 1
    if change == 'missing_sibling': monkeypatch.setattr(units, 'allocation_ids', lambda *_: [1])
    if change == 'submission':
        sibling = prep.read(2)
        sibling['submission'] = {'intent_at': prep.now()}
        put(store, sibling)
    save_job(store, key, saved)
    previous = job(store, key)
    assert not delivery.recover_units(requested=prep.read(1))
    assert job(store, key) == previous and not provider.writes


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
