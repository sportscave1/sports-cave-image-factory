"""First-import replacement, exact Save fences and owner-authority revocation."""
from copy import deepcopy
import pytest
import requests

import prodigi_browser as browser
import prodigi_initial_artwork as initial
import prodigi_preparation as prep
from test_auto_editions_jobs import database
from test_prodigi_preparation import store, snapshot, Provider

OWNER = {'id': 'owner'}


@pytest.fixture
def imported(store, monkeypatch):
    monkeypatch.setattr(requests.sessions.Session, 'request', lambda *a, **k: pytest.fail('Live network forbidden'))
    monkeypatch.setattr(prep, 'require_user', lambda _: None)
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    monkeypatch.setattr('prodigi_full_qa.live_enabled', lambda: False)
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED', 'true')
    source = snapshot()
    authorisation = dict(enabled=True, actor='owner', changed_at=prep.now())
    monkeypatch.setattr('prodigi_submission.setting', lambda: deepcopy(authorisation))
    monkeypatch.setattr(prep, 'resolve', lambda _: deepcopy(source))
    provider = Provider()
    provider.mode = 'live'
    provider.data['items'][0]['assets'] = [dict(id='imported-image', printArea='default',
        url='https://fixture.invalid/shopify-import', status='Complete')]
    monkeypatch.setattr(browser, 'context', lambda _: (provider, prep.resolve,
        lambda _: ('https://fixture.invalid/numbered.jpg', None), False))
    return source, provider, authorisation


def persist(value):
    with prep.connect() as connection, connection.cursor() as cursor:
        prep.save(cursor, value)


def prepare(imported):
    source, provider, _ = imported
    value = prep.request(OWNER, 1, '99', '88')
    prep.run(value, provider, prep.resolve, None, persist)
    return prep.read(1)


def test_first_import_uses_one_exact_replacement_permit_without_supplier_write(imported):
    source, provider, _ = imported
    before = deepcopy(provider.data)
    value = prepare(imported)
    proof = value['reset_authorisation']
    assert value['status'] == browser.WAITING
    assert proof['policy'] == initial.POLICY and proof['assets'] == before['items'][0]['assets']
    assert proof['before'] == browser.business(before, '88') and not proof.get('used_at')
    assert value['history'][-1]['event'] == 'initial_import_artwork_authorised'
    assert browser.claim(exact_item_supported=True) is None  # Old desktop cannot replace.
    plan = browser.claim(exact_item_supported=True, reset_supported=True)
    assert plan['replace_artwork'] is True and plan['order_id'] == '99' and plan['item_id'] == '88'
    assert browser.permit(plan['key'], plan['token'], source['output']['sha256']) == {'permitted': True}
    assert prep.read(1)['reset_authorisation']['used_at']
    with pytest.raises(ValueError, match='already'):
        browser.permit(plan['key'], plan['token'], source['output']['sha256'])
    assert not provider.writes and provider.data == before
    assert not prep.read(1).get('submission')


def test_discovered_shopify_import_gets_the_same_exact_scope(imported):
    _, provider, _ = imported
    value = prep.request(OWNER, 1)
    prep.run(value, provider, prep.resolve, None, persist)
    saved = prep.read(1)
    assert (saved['order_id'], saved['item_id']) == ('99', '88')
    assert [event['event'] for event in saved['history']] == [
        'requested', 'existing_item_matched', 'initial_import_artwork_authorised']
    plan = browser.claim(exact_item_supported=True, reset_supported=True)
    assert plan['replace_artwork'] and not provider.writes


def test_empty_import_keeps_the_normal_nonreplacement_upload(imported):
    _, provider, _ = imported
    provider.data['items'][0]['assets'] = []
    assert not prepare(imported).get('reset_authorisation')
    plan = browser.claim(exact_item_supported=True, reset_supported=True)
    assert 'replace_artwork' not in plan and not provider.writes


def test_old_failed_request_cannot_acquire_scope_from_later_owner_enablement(imported):
    _, provider, current = imported
    current['enabled'] = False
    prepare(imported)
    assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    current['enabled'] = True
    value = prep.request(OWNER, 1, '99', '88')
    prep.run(value, provider, prep.resolve, None, persist)
    assert not prep.read(1).get('initial_artwork_permission')
    assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    assert not provider.writes


@pytest.mark.parametrize('stage', ['before_claim', 'before_save'])
def test_new_customer_hold_revokes_initial_replacement_before_any_save(imported, monkeypatch, stage):
    _, provider, _ = imported
    prepare(imported)
    if stage == 'before_save':
        plan = browser.claim(exact_item_supported=True, reset_supported=True)
    def held(_): raise ValueError('Paused customer request')
    monkeypatch.setattr('inbox_companion.submission_guard', held)
    if stage == 'before_save':
        with pytest.raises(ValueError, match='Paused customer request'):
            browser.permit(plan['key'], plan['token'], plan['sha256'])
        assert prep.read(1)['browser']['started'] is False
    else:
        assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    assert not provider.writes


@pytest.mark.parametrize('case', ['disabled', 'different_owner', 'missing_timestamp'])
def test_no_new_scope_without_enabled_identified_owner(imported, case):
    _, provider, current = imported
    if case == 'disabled': current['enabled'] = False
    if case == 'different_owner': current['actor'] = 'another-owner'
    if case == 'missing_timestamp': current.pop('changed_at')
    value = prepare(imported)
    assert not value.get('initial_artwork_permission') and not value.get('reset_authorisation')
    assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    assert prep.read(1)['message'] == 'Existing supplier artwork requires an explicit full Reset.'
    assert not provider.writes


@pytest.mark.parametrize('stage', ['before_prepare', 'before_claim', 'before_save'])
@pytest.mark.parametrize('change', ['disabled', 'different_owner', 'renewed_authorisation'])
def test_revoked_or_replaced_owner_authority_never_reaches_save(imported, stage, change):
    source, provider, current = imported
    value = prep.request(OWNER, 1, '99', '88')
    if stage != 'before_prepare':
        prep.run(value, provider, prep.resolve, None, persist)
    if stage == 'before_save':
        plan = browser.claim(exact_item_supported=True, reset_supported=True)
    if change == 'disabled': current['enabled'] = False
    if change == 'different_owner': current['actor'] = 'other'
    if change == 'renewed_authorisation': current['changed_at'] = 'a-new-owner-decision'
    if stage == 'before_prepare':
        prep.run(value, provider, prep.resolve, None, persist)
    if stage == 'before_save':
        with pytest.raises(ValueError, match='authorisation changed'):
            browser.permit(plan['key'], plan['token'], source['output']['sha256'])
        assert prep.read(1)['browser']['started'] is False
    else:
        assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    assert not (prep.read(1).get('reset_authorisation') or {}).get('used_at') and not provider.writes


@pytest.mark.parametrize('change', ['asset', 'address', 'quantity', 'sku', 'source'])
@pytest.mark.parametrize('stage', ['before_claim', 'before_save'])
def test_changed_source_or_supplier_draft_cannot_use_initial_scope(imported, change, stage):
    source, provider, _ = imported
    prepare(imported)
    if stage == 'before_save':
        plan = browser.claim(exact_item_supported=True, reset_supported=True)
    if change == 'asset': provider.data['items'][0]['assets'][0]['url'] = 'https://fixture.invalid/changed'
    if change == 'address': provider.data['recipient'] = {'name': 'Changed synthetic recipient'}
    if change == 'quantity': provider.data['items'][0]['quantity'] = 2
    if change == 'sku': provider.data['items'][0]['sku'] = 'OTHER-SKU'
    if change == 'source': source['output']['sha256'] = 'b' * 64
    if stage == 'before_claim':
        assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    else:
        with pytest.raises(ValueError): browser.permit(plan['key'], plan['token'], source['output']['sha256'])
        assert prep.read(1)['browser']['started'] is False
    assert not provider.writes


@pytest.mark.parametrize('case', ['grouped', 'paid', 'production_history', 'prior_product',
    'prior_upload', 'document_intent', 'submission', 'legacy', 'rechecked', 'missing_asset_url'])
def test_initial_scope_does_not_reset_other_work_or_unproven_imports(imported, case):
    source, provider, _ = imported
    value = prep.request(OWNER, 1, '99', '88')
    if case == 'grouped': provider.data['items'].append({**deepcopy(provider.data['items'][0]), 'id': 'sibling'})
    if case == 'paid': provider.data['charges'] = [{'id': 'paid'}]
    if case == 'production_history': provider.data['statusHistory'] = [{'fromStatus': 'in_production'}]
    if case == 'prior_product': value['product_browser'] = {'verified': True}
    if case == 'prior_upload': value['browser'] = {'started': True}
    if case == 'document_intent': value['document_write_intent'] = True
    if case == 'submission': value['submission'] = {'intent_at': prep.now()}
    if case == 'legacy': value.pop('initial_artwork_permission')
    if case == 'rechecked': value['history'].append({'event': 'untouched_preflight_rechecked'})
    if case == 'missing_asset_url': provider.data['items'][0]['assets'][0].pop('url')
    before = deepcopy(value)
    assert initial.authorise(value, source, provider.data, provider.data['items'][0]) is False
    assert value == before and not provider.writes


def test_failed_preflight_retry_keeps_original_pins_and_never_reauthorises_changed_artwork(imported):
    _, provider, _ = imported
    original = prepare(imported)
    provider.data['items'][0]['assets'][0]['url'] = 'https://fixture.invalid/manual-edit'
    assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    retried = prep.request(OWNER, 1, '99', '88')
    prep.run(retried, provider, prep.resolve, None, persist)
    assert prep.read(1)['reset_authorisation'] == original['reset_authorisation']
    assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    assert not provider.writes


def test_replacement_retry_cannot_change_the_pinned_numbered_source(imported):
    source, provider, _ = imported
    original = prepare(imported)
    provider.data['items'][0]['assets'][0]['url'] = 'https://fixture.invalid/changed'
    assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    source['output']['sha256'] = 'b' * 64
    with pytest.raises(ValueError, match='replacement source changed'):
        prep.request(OWNER, 1, '99', '88')
    assert prep.read(1)['reset_authorisation'] == original['reset_authorisation']
    assert not provider.writes


def test_explicit_full_reset_is_independent_of_automatic_owner_scope(imported, monkeypatch):
    import prodigi_reset as reset
    _, provider, current = imported
    prepare(imported)
    current['enabled'] = False
    monkeypatch.setattr(prep, 'Client', lambda: provider)
    value = reset.reset_order(OWNER, 1)
    # This untouched first generation is idempotent while still queued; make a
    # failed claim first so explicit Reset can issue a genuinely new generation.
    assert browser.claim(exact_item_supported=True, reset_supported=True) is None
    value = reset.reset_order(OWNER, 1)
    assert 'initial_artwork_permission' not in value
    prep.run(value, provider, prep.resolve, None, persist)
    plan = browser.claim(exact_item_supported=True, reset_supported=True)
    assert plan['replace_artwork'] and browser.permit(plan['key'], plan['token'], plan['sha256'])['permitted']
    assert not provider.writes
