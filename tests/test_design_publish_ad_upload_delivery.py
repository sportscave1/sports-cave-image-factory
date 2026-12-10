"""Prepare an ad from the exact verified retry, retaining its logical identity."""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

import ads_page
import ads_auto_post
import design_publish_ad as ads
import product_upload_intake
import product_upload_services
import product_upload_mapping
import shopify_sync


@pytest.fixture
def package(monkeypatch):
    logical, dispatch = str(uuid4()), str(uuid4())
    source = dict(id='id:original', rev='original-revision')
    black = dict(filename='exact-black.webp', file_id='id:black', revision='black-revision',
                 size_bytes=123, content_hash='a' * 64)
    saved = dict(verified=True, job=dispatch, source=deepcopy(source), mode='LIVE',
                 folder='/fixture/WEBP', originals={'black-frame': black})
    intake = dict(mode='LIVE', data=dict(source=source, staff_mapping=saved,
                                       product_gid='gid://shopify/Product/100', metadata={}))
    value = dict(upload=logical, sport='IndyCar', country='USA')
    job = dict(dispatch_id=dispatch, intake_id=str(uuid4()), worker_actor='owner',
               storefront='https://example.test/products/exact-product')
    monkeypatch.setattr(product_upload_intake.Intakes, 'read', lambda *args: intake)
    monkeypatch.setattr(product_upload_mapping, 'read_edition', lambda *args: True)
    product = dict(shopify_product_id=intake['data']['product_gid'], status='ACTIVE',
                   title='Synthetic original', online_store_url=job['storefront'], handle='exact-product')
    monkeypatch.setattr(shopify_sync, 'fetch_product_by_shopify_id', lambda *args: product)
    current = dict(id=black['file_id'], rev=black['revision'], size=black['size_bytes'],
                   content_hash=black['content_hash'])
    writes = []
    provider = SimpleNamespace(context={'root_path': '/fixture'}, token='fixture',
        metadata_if_present=lambda path: current,
        api=SimpleNamespace(ensure_folder_path=lambda *args, **kw: writes.append((args, kw))))
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: provider)
    monkeypatch.setattr(ads_auto_post, 'destination', lambda *args: '/fixture/ads')
    monkeypatch.setattr(ads_page, 'build_ads_result_record', lambda *args, **kw: dict(master_prompt='Approved synthetic brief'))
    return value, job, intake, current, writes


@pytest.mark.parametrize('retried', [True, False])
def test_verified_current_delivery_prepares_same_logical_ad(package, retried):
    value, job, intake, current, writes = package
    if not retried:
        job['dispatch_id'] = None
        intake['data']['staff_mapping']['job'] = value['upload']
    result = ads._prepare(value, job)
    assert result['stage'] == 'opening'
    assert result['folder'] == '/fixture/ads/publish-' + value['upload']
    assert 'Sports Cave automatic ad job ' + value['upload'] in result['prompt']
    assert 'id:black' in result['prompt'] and '/fixture/WEBP/exact-black.webp' in result['prompt']
    assert len(writes) == 1


@pytest.mark.parametrize('fault', ['old_delivery', 'logical_instead_of_retry', 'unverified', 'source', 'mode', 'black_file'])
def test_unrelated_or_changed_receipt_cannot_prepare_an_ad(package, fault):
    value, job, intake, current, writes = package
    saved = intake['data']['staff_mapping']
    if fault == 'old_delivery': saved['job'] = str(uuid4())
    if fault == 'logical_instead_of_retry': saved['job'] = value['upload']
    if fault == 'unverified': saved['verified'] = False
    if fault == 'source': intake['data']['source']['rev'] = 'changed'
    if fault == 'mode': intake['mode'] = 'UPDATE'
    if fault == 'black_file': current['content_hash'] = 'changed'
    with pytest.raises(ValueError):
        ads._prepare(value, job)
    assert not writes
