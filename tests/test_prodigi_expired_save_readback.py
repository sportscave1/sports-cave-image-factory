"""An expired Save acknowledgement remains eligible for read-only verification."""
from datetime import datetime, timezone, timedelta
import pytest
import prodigi_browser as browser
import prodigi_preparation as prep
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_browser import handoff, offline, render_url
from test_prodigi_upload_recovery import waiting, write, KEY

MESSAGE = 'Execution lease expired after Save permission; verifying the saved artwork.'


@pytest.fixture
def expired_saved(waiting):
    store, provider, plan, resolver = waiting
    value = prep.read(1)
    value.update(status='Browser uploading')
    write(store, value)
    browser.permit(KEY, plan['token'], plan['sha256'])
    provider.artwork('99', '88', render_url(), 'a' * 32)
    provider.data['items'][0].update(unitPrice={'amount': '52.00', 'currency': 'USD'})
    value = prep.read(1)
    value.update(status='Needs review', message=MESSAGE)
    value.pop('last_failure', None)
    value['browser'].update(lease_required=True)
    value['browser'].pop('last_stage', None)
    value['browser'].pop('client_error', None)
    write(store, value)
    return store, provider, plan, resolver


def test_current_recovery_entry_rechecks_a_saved_item_after_the_first_result_was_lost(expired_saved, monkeypatch):
    _, provider, plan, _ = expired_saved
    finish = browser._finish
    monkeypatch.setattr(browser, '_finish', lambda *args, **kw: {'status': 'Handoff unavailable'})
    assert browser.recover_selected_empty_editors({'id': 'owner'}, page_supported=True) == 0
    assert prep.read(1)['status'] == 'Needs review'
    monkeypatch.setattr(browser, '_finish', finish)
    assert browser.recover_selected_empty_editors({'id': 'owner'}, page_supported=True) == 1
    assert prep.read(1)['browser']['verified'] is True
    assert len(provider.writes) == 1
    assert browser.claim(exact_item_supported=True) is None
    with pytest.raises((ValueError, PermissionError)):
        browser.permit(KEY, plan['token'], plan['sha256'])


@pytest.mark.parametrize('change', ['lease', 'started', 'claim', 'verified', 'hidden',
    'submission', 'failure', 'message', 'cooldown'])
def test_readback_retry_never_changes_authority_or_clears_real_failures(expired_saved, change):
    store, provider, _, _ = expired_saved
    value = prep.read(1)
    if change == 'lease': value['browser']['lease_required'] = False
    if change == 'started': value['browser']['started'] = False
    if change == 'claim': value['browser'].pop('token_hash')
    if change == 'verified': value['browser']['verified'] = True
    if change == 'hidden': value['hidden'] = True
    if change == 'submission': value['submission'] = {'intent_at': prep.now()}
    if change == 'failure': value['last_failure'] = {'code': 'artwork.readback.ChangedDraft'}
    if change == 'message': value['message'] = 'A different saved-state failure requires review.'
    if change == 'cooldown': value['saved_readback_retry_at'] = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    write(store, value)
    assert browser.recover_saved_uploads({'id': 'owner'}) == 0
    assert prep.read(1)['browser'] == value['browser']
    assert len(provider.writes) == 1
