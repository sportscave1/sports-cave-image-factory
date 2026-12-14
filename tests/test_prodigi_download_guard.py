"""Synthetic multi-print incidents. No supplier writes or live data."""
from copy import deepcopy

import pytest

import prodigi_preparation as prep
import prodigi_status_sync as sync
from prodigi_download_guard import check_group
from test_prodigi_dashboard_qa import fixture


def production():
    value, _, provider, _ = fixture()
    order = provider.data
    order['status'] = 'in_production'
    value.update(status='Submitted', submission=dict(
        observed_external=True, confirmed=True, finalised=False, supplier_status='on_hold',
        merchant_reference=str(order['merchantReference']),
        assets_hash=prep.digest(order['items'][0]['assets'])))
    return value, order


@pytest.mark.parametrize('position', range(5))
@pytest.mark.parametrize('state', ['NotYetDownloaded', 'FailedToDownload', 'Error', 'InProgress', None])
def test_every_slot_needs_download_confirmation(position, state):
    _, order = production()
    order['status'] = 'draft'
    order['items'] = [deepcopy(order['items'][0]) for _ in range(5)]
    for i, item in enumerate(order['items']):
        item.update(id=str(i), merchantReference=str(i))
        item['assets'][0]['url'] = f'https://fixture/print/{i}'
    check_group(order)
    order['items'][position]['assets'][0]['status'] = state
    with pytest.raises(ValueError, match='every numbered print'):
        check_group(order)


def test_group_issue_blocks_even_with_complete_previews():
    _, order = production()
    order['issues'] = ['supplier fault']
    with pytest.raises(ValueError, match='issue'):
        check_group(order)


@pytest.mark.parametrize('state,kind', [
    ('FailedToDownload', 'artwork_download'), ('download_failed', 'artwork_download'),
    ('Error', 'artwork_download'), ('NotYetDownloaded', 'artwork_unconfirmed'),
    ('InProgress', 'artwork_unconfirmed'), ('', 'artwork_unconfirmed'),
])
def test_failed_download_precedes_changed_attachment(state, kind):
    value, order = production()
    original = value['submission']['assets_hash']
    order['items'][0]['assets'][0].update(status=state, url='https://fixture/new')
    saved = []
    sync.refresh(value, order, saved.append)
    assert saved == [value] and value['status'] == 'Needs review'
    assert value['supplier_sync']['artwork_issue']['kind'] == kind
    assert value['submission']['assets_hash'] == original
    assert value['submission']['finalised'] and not value.get('certificate_url')
    assert not value['checks']


def test_hold_to_production_recovery_keeps_identity_and_existing_certificate():
    value, order = production()
    value['certificate_url'] = 'https://fixture/original.pdf'
    asset = order['items'][0]['assets'][0]
    asset.update(status='FailedToDownload')
    sync.refresh(value, order, lambda _: None)
    assert value['status'] == 'Needs review'
    asset.update(status='complete')
    sync.refresh(value, order, lambda _: None)
    assert value['status'] == 'Submitted' and value['submission']['finalised']
    assert value['certificate_url'] == 'https://fixture/original.pdf'
    assert not value['supplier_sync'].get('artwork_issue')


def test_no_promotion_on_wrong_receipt():
    value, order = production()
    value['submission']['merchant_reference'] = 'wrong'
    with pytest.raises(ValueError):
        sync.refresh(value, order, lambda _: pytest.fail('wrong order'))
    assert not value['submission']['finalised']


@pytest.mark.parametrize('url', ['https://', 'https:// bad', None, 'http://fixture/item'])
def test_malformed_url_does_not_authorise_group(url):
    _, order = production()
    order['items'][0]['assets'][0]['url'] = url
    with pytest.raises(ValueError):
        check_group(order)


def test_download_progress_does_not_change_attachment_identity():
    value, order = production()
    assets = order['items'][0]['assets']
    assets[0]['status'] = 'NotYetDownloaded'
    value['submission']['assets_hash'] = prep.digest(assets)
    sync.refresh(value, order, lambda _: None)
    assert value['status'] == 'Needs review'
    assets[0]['status'] = 'Downloaded'
    sync.refresh(value, order, lambda _: None)
    assert value['status'] == 'Submitted'
    assert not sync.external_assets_match(value['submission'], [{**assets[0], 'url': 'https://fixture/new'}])


@pytest.mark.parametrize('held', ['on_hold', 'paused', 'submitted'])
def test_held_download_failure_beats_stale_receipt_without_promoting(held):
    import orders_prodigi_grid as grid
    value, order = production()
    order['status'] = held
    order['items'][0]['assets'][0].update(status='FailedToDownload', url='https://fixture/other')
    sync.refresh(value, order, lambda _: None)
    assert not value['submission']['finalised']
    assert value['submission']['supplier_status'] == held
    for summary in (True, False):
        view = grid.review(value, {'edition_order_id':'1'}, '', summary=summary)
        assert view['artwork_warning'] == 'download failed'
        assert view['has_error'] and not view['can_restart']


def test_support_contact_does_not_accept_a_replacement_during_hold():
    value, order = production()
    value['production_review'] = {'support_contacted': True}
    order['status'] = 'on_hold'
    asset = order['items'][0]['assets'][0]
    asset.update(url='https://fixture/replacement', status='FailedToDownload')
    sync.refresh(value, order, lambda _: None)
    assert 'Support contacted' in value['message'] and 'Contact support' not in value['message']
    asset['status'] = 'Success'
    sync.refresh(value, order, lambda _: None)
    assert value['supplier_sync']['artwork_issue']['kind'] == 'awaiting_support_verification'
    assert value['status'] == 'Needs review'
    order['status'] = 'in_production'
    sync.refresh(value, order, lambda _: None)
    assert value['supplier_sync']['artwork_issue']['replacement_assets_hash']
    assert value['status'] == 'Needs review'
