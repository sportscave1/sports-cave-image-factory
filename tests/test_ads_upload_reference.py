"""Exact original transport and capability negotiation without provider writes."""
import base64
from copy import deepcopy
import hashlib
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image

import ads_upload_reference as reference
from ads_companion_transfer import content_hash
import design_publish_ad as ads
import product_upload_services
import product_upload_staff_queue as uploads
from test_product_upload_staff_queue import database, store


@pytest.fixture
def original(monkeypatch):
    output = BytesIO()
    Image.new('RGB', (48, 48), (40, 80, 120)).save(output, format='WEBP', lossless=True)
    payload = output.getvalue()
    saved = dict(filename='original-black.webp', path='/fixture/WEBP/original-black.webp',
        file_id='id:original-black', revision='original-revision', size_bytes=len(payload), content_hash=content_hash(payload))
    current = dict(id=saved['file_id'], name=saved['filename'], rev=saved['revision'], size=len(payload),
                   content_hash=saved['content_hash'], path_display=saved['path'])
    reads, closes = [], []
    def download(token, file_id, revision):
        reads.append((file_id, revision))
        return deepcopy(current), SimpleNamespace(iter_content=lambda **kw: [payload], close=lambda: closes.append(True))
    provider = SimpleNamespace(token='fixture', context={'root_path': '/fixture'},
        metadata_if_present=lambda path: current,
        api=SimpleNamespace(get_psd_file_response=download,
                            path_is_within_root=lambda path, root: path.startswith(root + '/')))
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: provider)
    return dict(upload_reference=saved), current, provider, payload, reads, closes


def test_attachment_preserves_exact_verified_original_bytes(original):
    value, current, provider, payload, reads, closes = original
    result = reference.opening_reference(value)
    assert base64.b64decode(result['data']) == payload
    assert result['name'] == 'original-black.webp' and result['type'] == 'image/webp'
    assert result['sha256'] == hashlib.sha256(payload).hexdigest() and result['size'] == len(payload)
    assert reads == [('id:original-black', 'original-revision')] and closes == [True]
    assert 'url' not in result


@pytest.mark.parametrize('fault', ['id', 'rev', 'size', 'content_hash', 'path_display', 'outside_root', 'filename'])
def test_changed_or_unrelated_reference_is_rejected_before_download(original, fault):
    value, current, provider, payload, reads, closes = original
    if fault == 'outside_root': value['upload_reference']['path'] = '/outside/WEBP/original-black.webp'
    elif fault == 'filename': value['upload_reference']['filename'] = '../original-black.webp'
    else: current[fault] = 'changed'
    with pytest.raises(ValueError): reference.opening_reference(value)
    assert not reads and not closes


@pytest.mark.parametrize('fault', ['body_hash', 'short_body', 'oversize', 'format'])
def test_body_is_bounded_hashed_and_decoded_before_attachment(original, fault):
    value, current, provider, payload, reads, closes = original
    if fault == 'body_hash': data = bytes([payload[0] ^ 1]) + payload[1:]
    elif fault == 'short_body': data = payload[:-1]
    elif fault == 'format':
        output = BytesIO(); Image.new('RGB', (48, 48)).save(output, format='PNG'); data = output.getvalue()
        current.update(size=len(data), content_hash=content_hash(data))
        value['upload_reference'].update(size_bytes=len(data), content_hash=content_hash(data))
    else:
        data = payload
        current['size'] = value['upload_reference']['size_bytes'] = 17 * 1024**2
    provider.api.get_psd_file_response = lambda *args: (deepcopy(current), SimpleNamespace(
        iter_content=lambda **kw: [data], close=lambda: closes.append(True)))
    with pytest.raises((ValueError, RuntimeError)): reference.opening_reference(value)
    assert bool(closes) == (fault != 'oversize')


def test_paired_capability_prevents_an_unattached_prompt_and_keeps_existing_send(store, monkeypatch, original):
    import os_accounts
    monkeypatch.setattr(ads, 'connect', store)
    monkeypatch.setattr(os_accounts, 'can_access_page', lambda *args: True)
    monkeypatch.setattr(os_accounts.DEFAULT_STORE, 'get_user', lambda key: {'id': key})
    upload = uploads.enqueue({'id': 'owner'}, {'id': 'id:master', 'rev': 'r1'}, 'Synthetic design', 'IndyCar', ad_country='USA')
    token = uploads.pair({'id': 'desktop'})
    uploads.desktop_tick(token)
    uploads.advance(upload, 'desktop', 6, allowed=[1], storefront='https://example.test/products/fixture')
    monkeypatch.setattr(ads, '_prepare', lambda *args: dict(stage='opening', folder='/fixture/ads',
        prompt='Sports Cave automatic ad job ' + str(upload) + '\nApproved brief', upload_reference=original[0]['upload_reference']))
    monkeypatch.setattr(ads, '_post_request', lambda *args: None)
    assert ads.tick(token, {}) == {'job': {}}
    row = next(row for row in ads.dashboard()['jobs'] if row['id'] == str(upload))
    assert row['label'] == 'Companion update needed for product reference'
    # A capability is transport support, so it also survives an unrelated/empty local job report.
    opening = ads.tick(token, {'product_upload_reference': True})['job']
    assert opening['workflow_mode'] == 'publish_upload'
    assert base64.b64decode(opening['reference']['data']) == original[3]
    again = ads.tick(token, {'id': str(uuid4()), 'product_upload_reference': True})['job']
    assert again['receipt'] == opening['receipt'] and again['id'] == opening['id']
    chat = ads.PROJECT.removesuffix('/project') + '/c/' + str(uuid4())
    delivered = ads.tick(token, {'id': str(upload), 'state': 'submitted', 'chat_url': chat})['job']
    assert delivered['stage'] == 'generating' and 'reference' not in delivered and 'prompt' not in delivered
