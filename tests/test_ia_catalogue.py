"""Offline IA + Catalogue tests. No live ad accounts or files."""
import csv
import io
import json
from copy import deepcopy
from uuid import uuid4

import pytest

import ads_catalogue as catalogue
import ads_companion_quick_add as quick
import ads_companion_stages
import ads_companion_targeting
import ads_direct_post
import ads_page
import ads_preflight
import design_publish_ad as queue
import product_upload_staff_queue as uploads
from meta_ads_client import MetaAdsApiError, MetaAdsAmbiguousResultError
from meta_posting_jobs import confirmed_ads
from meta_posting_service import (MetaPostingService, PostingError, PostingAmbiguousError,
                                  PostingValidationError, _request_fingerprint, validate_posting_request)
from test_ads_companion_queue import ROW, USER, database, store, queued_store, no_provider_network
from test_ads_preflight import pack
from test_meta_posting import FakePostingClient, FakePostingStore, request_for

TEXT = 'From the opening face-off to overtime, bring the ice home. Explore our hockey collection.'


class CatalogueClient(FakePostingClient):
    def configured_adset(self, adset_id):
        return {**super().configured_adset(adset_id), 'promoted_object': self.adset_payload['promoted_object']}

    def product_sets(self, catalog_id):
        return ({**super().product_sets(catalog_id)[0], 'name': 'Ice Hockey Wall Art'},)

    def create_carousel_creative(self, payload):
        self.calls.append('catalogue_creative')
        self.catalogue = deepcopy(payload)
        self.copy_creatives['creative-four'] = dict(payload, id='creative-four')
        return 'creative-four'

    def create_paused_ad(self, *, ad_name, adset_id, creative_id):
        self.calls.append('catalogue_ad')
        self.copy_ads['ad-four'] = dict(id='ad-four', name=ad_name, adset_id=adset_id,
                                        creative=dict(id=creative_id), status='PAUSED', configured_status='PAUSED')
        if self.fail_at == 'ambiguous':
            raise MetaAdsAmbiguousResultError('No acknowledgement')
        return 'ad-four'

    def ad(self, ad_id):
        if ad_id == 'ad-four' and self.fail_at == 'read':
            raise MetaAdsApiError('Read interrupted')
        return super().ad(ad_id)


def post(client, ledger):
    return MetaPostingService(client=client, store=ledger).create_paused_campaign(
        request_for(catalogue_primary_text=TEXT))


def test_same_ia_payloads_and_one_product_template():
    client, ledger = CatalogueClient(), FakePostingStore()
    old = CatalogueClient()
    base = MetaPostingService(client=old, store=FakePostingStore()).create_paused_campaign(request_for())
    result = post(client, ledger)
    assert result['status'] == 'COMPLETE'
    assert confirmed_ads(result) == (4, 4)
    assert confirmed_ads(base) == (3, 3)
    assert client.creative_payloads == old.creative_payloads
    assert [a['ad_name'] for a in result['ad_results'][:3]] == [a['ad_name'] for a in base['ad_results']]
    assert len(client.canvas_names) == 3
    assert client.calls.count('campaign') == client.calls.count('adset') == 1
    assert client.calls.count('template_copy') == 3
    assert client.calls.count('ad_image') == 3
    assert client.catalogue['product_set_id'] == client.adset_payload['promoted_object']['product_set_id']
    story = client.catalogue['object_story_spec']
    assert story['page_id'] == client.page_id and story['instagram_user_id'] == client.instagram_user_id
    assert story['template_data'] == dict(link='https://www.sportscaveshop.com/', message=TEXT,
        name='{{product.name}}', call_to_action=dict(type='SHOP_NOW'), multi_share_end_card=False,
        format_option='carousel_images_multi_items')
    assert 'link_data' not in story and 'image_hash' not in client.catalogue
    assert client.copy_ads['ad-four']['name'] == 'ICE HOCKEY CATALOGUE'
    assert client.copy_ads['ad-four']['adset_id'] == result['adset_id']
    assert not result['ad_results'][3]['meta_instant_experience_id']
    assert confirmed_ads(dict(ad_results=result['ad_results'][:3])) == (3, 4)
    assert confirmed_ads(post(client, ledger)) == (4, 4)
    assert client.calls.count('catalogue_ad') == 1


def test_read_failure_resumes_existing_fourth():
    client, ledger = CatalogueClient(fail_at='read'), FakePostingStore()
    with pytest.raises(PostingError):
        post(client, ledger)
    assert confirmed_ads(ledger.record) == (3, 4)
    assert ledger.record['ad_results'][3]['meta_ad_id'] == 'ad-four'
    client.fail_at = ''
    assert confirmed_ads(post(client, ledger)) == (4, 4)
    assert client.calls.count('catalogue_ad') == client.calls.count('catalogue_creative') == 1
    assert client.calls.count('template_copy') == 3


def test_ambiguous_write_never_repeated():
    client, ledger = CatalogueClient(fail_at='ambiguous'), FakePostingStore()
    for _ in range(2):
        with pytest.raises(PostingAmbiguousError):
            post(client, ledger)
    assert client.calls.count('catalogue_ad') == 1
    assert ledger.record['status'] == 'AMBIGUOUS'


def test_wrong_set_stops_before_fourth_ad(monkeypatch):
    client, ledger = CatalogueClient(), FakePostingStore()
    original = client.creative
    monkeypatch.setattr(client, 'creative', lambda key: dict(original(key), product_set_id='wrong')
                        if key == 'creative-four' else original(key))
    with pytest.raises(PostingError):
        post(client, ledger)
    assert confirmed_ads(ledger.record) == (3, 4)
    assert 'catalogue_ad' not in client.calls


def test_content_is_part_of_retry_identity():
    def digest(text):
        return _request_fingerprint(validate_posting_request(request_for(catalogue_primary_text=text)))
    assert len({digest(None), digest(TEXT), digest(TEXT + ' Today.')}) == 3
    for bad in ('', '  ', 'X' * 301):
        with pytest.raises(PostingValidationError):
            digest(bad)


def test_quick_add_is_opt_in_and_deduplicated(queued_store, monkeypatch):
    monkeypatch.setattr(uploads, 'can_control_queues', lambda _: True)
    monkeypatch.setattr(ads_page, 'load_edition_ops_product_rows', lambda: [ROW])
    quick._RECORDS.invalidate()
    data = quick.catalog(USER)
    assert data['types'] == ['Instant Experience', 'IA + Catalogue']
    body = dict(product=data['products'][0]['id'], sport='Baseball', country='USA',
                type='IA + Catalogue', request_id=str(uuid4()))
    first = quick.enqueue(USER, body)
    assert quick.enqueue(USER, body)['id'] == first['id']
    with pytest.raises(ValueError, match='different selections'):
        quick.enqueue(USER, dict(body, type='Instant Experience'))
    with queued_store() as conn, conn.cursor() as cur:
        cur.execute('SELECT value FROM app_settings WHERE key=%s', (queue.PREFIX + first['id'],))
        value = cur.fetchone()['value']
    assert value['result']['include_catalogue']
    assert value['result']['campaign_type'] == 'Instant Experience'
    quick._RECORDS.invalidate()


def add_column(data, text):
    rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))
    out = io.StringIO()
    csv.writer(out).writerows([row + [extra] for row, extra in zip(rows, ['catalogue_primary_text', text, '', ''])])
    return out.getvalue().encode('utf-8-sig')


def test_prompt_and_verified_csv_to_request(pack, monkeypatch):
    value, dbx, originals = pack
    def plan(result):
        prompt = queue.delivery_prompt(result, 'Verified original', value['folder'], value['upload'])
        return ads_companion_stages.build(dict(value, result=result, prompt=prompt))['stages']
    base = value['result']
    combined = value['result'] = catalogue.with_catalogue(base)
    assert plan(base)[:3] == plan(combined)[:3]
    assert 'catalogue_primary_text' not in plan(base)[3]['prompt']
    assert 'primary_text,headline,cta,catalogue_primary_text' in plan(combined)[3]['prompt']
    assert 'entire Cricket collection' in plan(combined)[3]['prompt']
    text = 'From the first ball to the final wicket, explore the cricket collection.'
    for bad in (originals[0], add_column(originals[0], ''), add_column(originals[0], 'Collector Edition is back.')):
        with pytest.raises(ValueError):
            ads_preflight.copy_rows(bad, combined)
    originals[0] = add_column(originals[0], text)
    with pytest.raises(ValueError):
        ads_preflight.copy_rows(originals[0], base)
    parsed = ads_preflight.copy_rows(originals[0], combined)
    rebuilt = ads_page.build_instant_experience_copy_csv(combined, concept_notes=parsed)
    assert ads_preflight.copy_rows(rebuilt, combined) == parsed
    for name, data in zip(ads_preflight.FILES, originals):
        ads_preflight.save(value, name, 'reply', data)
    value.update(handle='verified')
    value['result']['product_id'] = '123'
    monkeypatch.setattr(ads_direct_post, 'references', lambda *a, **kw: dict(
        catalog_resolution=dict(id='catalog-1'), dataset_resolution=dict(id='pixel-1'),
        page=True, instagram=True))
    monkeypatch.setattr(ads_companion_targeting, 'select', lambda *a, **kw: dict(
        product_set_id='set-1', audience=dict(type='broad')))
    monkeypatch.setattr('ads_posting_page.MetaPostingClient', lambda: None)
    request = queue._post_request(value)
    assert len(request.creatives) == 3 and request.catalogue_primary_text == text
    assert request.product_set_id == 'set-1'
    assert queue._post_request(value) == request


def test_sport_copy_rejects_the_featured_players():
    for title, name in [('Kirill the Thrill – Kirill Kaprizov Wall Art', 'Kaprizov'),
                        ('The Immortals – Gretzky vs Lemieux Wall Art', 'Gretzky'),
                        ('Kirill the Thrill – Kirill Kaprizov Wall Art', 'Kirill Kaprizov')]:
        result = dict(product_name=title, category='Ice Hockey', country='Canada')
        rows = [dict(catalogue_primary_text=f'Celebrate {name} on the ice.', primary_text='original')]
        with pytest.raises(ValueError, match='sport'):
            catalogue.primary_text(rows, result)
        rows[0]['catalogue_primary_text'] = TEXT
        assert catalogue.primary_text(rows, result) == TEXT


def test_fourth_receipt_persists_and_completes_queue(store, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    import meta_posting_jobs
    from meta_posting_service import SupabasePostingStore
    root = Path(__file__).resolve().parents[1] / 'migrations'
    with store() as conn, conn.cursor() as cur:
        for migration in sorted(root.glob('*_meta_posting_*.sql')):
            cur.execute(migration.read_text(encoding='utf8'))
    monkeypatch.setattr(type(conn), 'commit', lambda self: None, raising=False)
    backend = SimpleNamespace(connect=store, ensure_ads_schema=lambda: None)
    ledger = SupabasePostingStore()
    monkeypatch.setattr(ledger, '_backend', lambda: backend)
    request = request_for(catalogue_primary_text=TEXT)
    assert ledger.reserve(request)
    post(CatalogueClient(), ledger)
    saved = ledger.get(request.submission_id)
    assert saved['status'] == 'COMPLETE' and confirmed_ads(saved) == (4, 4)
    assert not ledger.reserve(request, retry=True)
    assert saved['ad_results'][3]['catalogue'] is True
    assert saved['ad_results'][3]['meta_ad_id'] == 'ad-four'
    monkeypatch.setattr(meta_posting_jobs, 'JOBS', SimpleNamespace(snapshot=ledger.get))
    monkeypatch.setattr(queue, 'write', lambda *args: None)
    value = dict(stage='posting', posting_id=request.submission_id, result=dict(include_catalogue=True))
    queue._step('fixture', value, {}, {}, 0)
    assert value['stage'] == 'complete'


def test_real_graph_client_serializes_one_dynamic_creative_and_one_paused_ad(monkeypatch):
    import meta_ads_client
    calls = []

    def capture(path, *, data, config):
        calls.append((path, data))
        return {'id': 'creative' if path.endswith('/adcreatives') else 'ad'}

    monkeypatch.setattr(meta_ads_client, '_post', capture)
    client = meta_ads_client.MetaPostingClient(config={'ad_account_id': 'act_test'})
    name = catalogue.ad_name('Baseball Wall Art')
    payload = catalogue.creative_payload(name=name, page_id='page', instagram_user_id='ig',
        product_set_id='selected', primary_text='Explore our baseball collection.', url_tags='')
    creative_id = client.create_carousel_creative(payload)
    client.create_paused_ad(ad_name=name, adset_id='ia-adset', creative_id=creative_id)
    assert [path for path, _ in calls] == ['act_test/adcreatives', 'act_test/ads']
    assert calls[0][1]['product_set_id'] == 'selected'
    assert json.loads(calls[0][1]['object_story_spec']) == payload['object_story_spec']
    assert calls[1][1] == dict(name='BASEBALL CATALOGUE', adset_id='ia-adset',
                                creative=json.dumps({'creative_id': 'creative'}), status='PAUSED')


@pytest.mark.parametrize('change', ['expanded', 'wrong_set', 'duplicate_id', 'active'])
def test_unsafe_catalogue_readback_never_completes(change, monkeypatch):
    client, ledger = CatalogueClient(), FakePostingStore()
    read_set = client.configured_adset
    read_ad = client.ad
    if change in ('expanded', 'wrong_set'):
        def unsafe_set(key):
            data = deepcopy(read_set(key))
            data['promoted_object'].update({'product_set_id': 'other'} if change == 'wrong_set'
                                          else {'smart_pse_enabled': True})
            return data
        monkeypatch.setattr(client, 'configured_adset', unsafe_set)
    elif change == 'duplicate_id':
        monkeypatch.setattr(client, 'create_paused_ad', lambda **kw: ledger.record['ad_results'][0]['meta_ad_id'])
    else:
        monkeypatch.setattr(client, 'ad', lambda key: dict(read_ad(key), configured_status='ACTIVE')
                            if key == 'ad-four' else read_ad(key))
    with pytest.raises(PostingError):
        post(client, ledger)
    assert ledger.record['status'] != 'COMPLETE'
    if change in ('expanded', 'wrong_set'):
        assert 'catalogue_creative' not in client.calls
