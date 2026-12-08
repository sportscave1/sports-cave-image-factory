"""SC3690: transient execution admission must not strand an unused artwork Save."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import asyncio

import pytest
import orders_execution as execution
import prodigi_browser as browser
import prodigi_preparation as prep
import prodigi_upload_recovery as recovery
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_browser import handoff, offline
from test_prodigi_upload_recovery import waiting, write, KEY

ACK_ERROR = 'Execution acknowledgement returned HTTP 503.'
WORKER = '00000000-0000-4000-8000-000000000001'


def incident(waiting):
    store, provider, plan, resolver = waiting
    value = prep.read(1)
    value.update(status='Needs review')
    value['browser'].update(lease_required=True, started=False, last_stage='download',
                            client_error=ACK_ERROR, readback_changed_fields=[])
    value['last_failure'] = dict(stage='artwork.download', error_type='ValueError',
        message='Supplier order changed or Save was not permitted. Review this exact draft. '
                'Browser stage: download. '+ACK_ERROR)
    provider.assets = lambda: []  # Acknowledgement failed before file transfer.
    write(store, value)
    return store, provider, plan, resolver


def test_legacy_sc3690_failure_recovers_same_item_and_fences_the_old_token(waiting):
    _, provider, old, _ = incident(waiting)
    assert recovery.recover({'id': 'owner'}) == 1
    saved = prep.read(1)
    assert saved['status'] == browser.WAITING and not saved.get('last_failure')
    assert not saved.get('browser') and saved['upload_recovery']['asset_id'] is None
    assert browser.finish(KEY, old['token'])['status'] == 'Handoff unavailable'
    with pytest.raises(PermissionError):
        browser.permit(KEY, old['token'], old['sha256'])
    plan = browser.claim(exact_item_supported=True, upload_recovery_supported=True, lease_supported=True)
    assert (plan['order_id'], plan['item_id'], plan['sha256']) == (old['order_id'], old['item_id'], old['sha256'])
    assert plan['token'] != old['token']
    with pytest.raises(PermissionError):
        browser.permit(KEY, plan['token'], plan['sha256'])
    assert execution.acknowledge(dict(key=KEY, kind='artwork', token=plan['token'], action='accept',
        worker_id=WORKER, version='1.7.71', stage='received'))['status'] == 'accepted'
    assert browser.permit(KEY, plan['token'], plan['sha256']) == {'permitted': True}
    with pytest.raises(ValueError):
        browser.permit(KEY, plan['token'], plan['sha256'])
    assert not provider.writes


@pytest.mark.parametrize('coded', [False, True])
def test_new_ack_failure_is_classified_as_temporary_with_pending_safe_recovery(waiting, coded):
    store, provider, plan, _ = incident(waiting)
    value = prep.read(1); value['status'] = 'Browser uploading'; write(store, value)
    browser.finish(KEY, plan['token'], 'download', error='Different human-readable copy' if coded else ACK_ERROR,
                   **({'error_code': 'EXECUTION_UNAVAILABLE'} if coded else {}))
    saved = prep.read(1)
    assert saved['upload_retry_pending'] is True
    assert saved['last_failure']['code'] == 'execution.artwork.AcknowledgementUnavailable'
    assert 'temporarily unavailable' in saved['message']
    assert 'Supplier order changed' not in saved['message']
    assert saved['browser']['started'] is False and not provider.writes
    if coded:
        assert saved['browser']['client_error_code'] == 'EXECUTION_UNAVAILABLE'
        assert recovery.recover({'id': 'owner'}) == 1


@pytest.mark.parametrize('change', ['address', 'quantity', 'shipping', 'source', 'artwork',
    'save', 'submission', 'intent', 'hidden', 'unleased', 'late_stage', 'permanent_http', 'unknown'])
def test_ack_error_never_bypasses_existing_identity_or_write_fences(waiting, change):
    store, provider, _, _ = incident(waiting)
    value = prep.read(1)
    if change == 'address': provider.data['recipient'] = {'name': 'Changed synthetic recipient'}
    if change == 'quantity': provider.data['items'][0]['quantity'] = 2
    if change == 'shipping': provider.data['shippingMethod'] = 'Express'
    if change == 'source': value['snapshot']['output']['sha256'] = 'f'*64
    if change == 'artwork': provider.data['items'][0]['assets'] = [{'url': 'unexpected.jpg'}]
    if change == 'save': value['browser']['started'] = True
    if change == 'submission': value['submission'] = {'intent_at': prep.now()}
    if change == 'intent': value['write_intent'] = True
    if change == 'hidden': value['hidden'] = True
    if change == 'unleased': value['browser'].pop('lease_required')
    if change == 'late_stage': value['browser']['last_stage'] = 'save'
    if change == 'permanent_http': value['browser']['client_error'] = 'Execution acknowledgement returned HTTP 403.'
    if change == 'unknown': value['browser']['client_error'] = 'Unknown execution failure'
    write(store, value)
    assert recovery.recover({'id': 'owner'}) == 0
    assert prep.read(1).get('browser') and not provider.writes


def test_lost_accept_response_waits_for_live_lease_before_retiring_the_claim(waiting):
    store, provider, plan, _ = incident(waiting)
    lease = dict(policy=execution.POLICY, kind='artwork', claim=prep.digest(plan['token']),
        worker_id=WORKER, accepted_at=prep.now(), lease_until=(datetime.now(timezone.utc)+timedelta(seconds=90)).isoformat())
    with store() as conn, conn.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                  ('orders_execution:1:artwork', json.dumps(lease)))
    before = deepcopy(prep.read(1))
    assert recovery.recover({'id': 'owner'}) == 0
    assert recovery.recover_one(KEY) is False
    assert prep.read(1) == before and not provider.writes
    lease['lease_until'] = (datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
    with store() as conn, conn.cursor() as q:
        q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',
                  (json.dumps(lease), 'orders_execution:1:artwork'))
    assert recovery.recover({'id': 'owner'}) == 1


def test_reconciliation_capacity_does_not_reject_an_execution_ack(waiting):
    store, _, plan, _ = incident(waiting)
    value = prep.read(1); value['status'] = 'Browser uploading'; write(store, value)
    recovery_slot = getattr(execution, 'RECOVERY_SLOTS', execution.SLOTS)
    assert recovery_slot.acquire(blocking=False)
    try:
        assert execution.acknowledge(dict(key=KEY, kind='artwork', token=plan['token'], action='accept',
            worker_id=WORKER, version='1.7.71', stage='received'))['status'] == 'accepted'
    finally:
        recovery_slot.release()


@pytest.mark.parametrize('phase', ['authenticate', 'acknowledge'])
def test_busy_execution_endpoint_returns_retry_hint_and_logs_cause_without_tokens(monkeypatch, caplog, phase):
    from types import SimpleNamespace
    import prodigi_preparation_api as api
    from companion_poll_transaction import PollBusy
    from orders_execution_errors import ACK_UNAVAILABLE

    def busy(*args, **kwargs):
        raise PollBusy('synthetic capacity pressure')

    monkeypatch.setattr(api, 'desktop', busy if phase == 'authenticate' else lambda *a, **k: None)
    monkeypatch.setattr(execution, 'acknowledge', busy)

    async def stream():
        yield b'{}'

    response = asyncio.run(execution.endpoint(SimpleNamespace(
        headers={'authorization': 'Bearer '+'a'*43}, stream=stream)))
    assert response.status_code == 503 and response.headers['retry-after'] == '1'
    assert json.loads(response.body) == dict(error=ACK_UNAVAILABLE, code='EXECUTION_UNAVAILABLE', retryable=True)
    assert f'operation={phase} kind=PollBusy' in caplog.text
    assert 'a'*43 not in caplog.text and 'synthetic capacity pressure' not in response.body.decode()


@pytest.mark.parametrize('change', [None, 'stage', 'kind', 'code', 'unknown_field'])
def test_finish_api_accepts_only_the_scoped_structured_execution_failure(monkeypatch, change):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    import prodigi_preparation_api as api
    monkeypatch.setattr(api, 'desktop', lambda *a, **k: None)
    calls = []
    monkeypatch.setattr(browser, 'finish', lambda *a, **k: calls.append((a,k)) or {'status': 'Needs review'})
    body = dict(key=KEY, token='a'*43, stage='download', error='Service busy', error_code='EXECUTION_UNAVAILABLE')
    if change == 'stage': body['stage'] = 'save'
    if change == 'kind': body['key'] = 'product:'+KEY
    if change == 'code': body['error_code'] = 'ASSUME_SAVE'
    if change == 'unknown_field': body['grant_save'] = 'true'
    with TestClient(Starlette(routes=[Route('/browser/finish',api.browser_action,methods=['POST'])])) as client:
        response = client.post('/browser/finish', json=body, headers={'Authorization': 'Bearer '+'x'*43})
    assert response.status_code == (200 if change is None else 409)
    if change is None:
        assert calls == [((KEY,'a'*43,'download'),dict(error='Service busy',error_code='EXECUTION_UNAVAILABLE'))]
    else:
        assert not calls
