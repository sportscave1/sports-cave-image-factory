"""Synthetic winner -> real queue -> existing paused-Posting contracts."""
import base64
from copy import deepcopy
import hashlib
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

import ads_companion_queue as queue
import ads_page
import ads_refresh_companion as refresh
import design_publish_ad as companion
import meta_review_handoff as handoff
import meta_review_store
from test_ads_companion_queue import queued_store, store, database, no_provider_network, ROW, URL, USER, brief


@pytest.fixture
def winner(monkeypatch):
    output = BytesIO()
    Image.new('RGB', (48, 48), (45, 67, 89)).save(output, format='PNG')
    data = output.getvalue()
    digest = hashlib.sha256(data).hexdigest()
    package = dict(account_id='fixture-account', ad_id='winner-ad', creative_id='winner-creative',
        creative_format='INSTANT_EXPERIENCE', market='US', image_sha256=digest,
        product_mapping=dict(product_id='123', product_title=ROW['product_title'],
            product_url=URL, product_handle=ROW['product_handle'], category='Baseball', canonical_row=ROW),
        components={kind:dict(value=value, ad_id='winner-ad') for kind, value in (
            ('image', 'https://expired.fbcdn.net/selected-winning-banner.jpg'),
            ('primary_text', 'The selected winning copy.'), ('headline', 'The winning headline'))})
    monkeypatch.setattr(meta_review_store, 'load_media', lambda _: (data, 'image/png'))
    archives = []
    def archive(source, state, actor):
        archives.append((deepcopy(source), actor))
        state[handoff.PENDING] = deepcopy(package)
    monkeypatch.setattr(handoff, 'queue', archive)
    return package, data, archives


def read_job(connect, key):
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT value FROM app_settings WHERE key=%s', (companion.PREFIX + key,))
        return cur.fetchone()['value']


def test_review_submit_is_durable_and_deduplicates_across_sessions_and_report_updates(queued_store, winner):
    package, _, archives = winner
    first = refresh.enqueue_from_review(USER, package)
    package.update(metrics={'purchases': 99}, last_sale='later report', decision_id='new audit')
    assert refresh.enqueue_from_review(USER, package)['id'] == first['id']
    value = read_job(queued_store, first['id'])
    assert value['source'] == 'creative_refresh'
    assert value['result']['workflow_mode'] == 'creative_refresh'
    assert value['result']['creative_refresh_context']['source_winner']['image_sha256'] == package['image_sha256']
    assert value['result']['creative_refresh_context']['winning_primary_text'] == package['components']['primary_text']['value']
    assert len(archives) == 2
    assert companion.dashboard()['jobs'][0]['title'].startswith('Creative refresh · ')
    normal = queue.enqueue(USER, brief(), {'row': ROW})
    assert normal['id'] != first['id']
    assert len(companion.dashboard()['jobs']) == 2
    with queued_store() as conn, conn.cursor() as cur:
        cur.execute('SELECT count(*) AS n FROM product_upload_staff_jobs')
        assert cur.fetchone()['n'] == 0


def test_actual_winner_attachment_uses_archive_and_preserves_pixels(winner):
    package, original, _ = winner
    value = dict(result=dict(creative_refresh_context=dict(source_winner=package)))
    reference = refresh.opening_reference(value)
    payload = base64.b64decode(reference['data'])
    assert reference['name'].startswith('winner-') and reference['type'] == 'image/webp'
    assert reference['sha256'] == hashlib.sha256(payload).hexdigest()
    assert reference['size'] == len(payload)
    with Image.open(BytesIO(original)) as before, Image.open(BytesIO(payload)) as after:
        assert before.convert('RGB').tobytes() == after.convert('RGB').tobytes()
    package['image_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='archived winning banner'):
        refresh.opening_reference(value)


def test_refresh_single_pass_without_queue(winner, monkeypatch):
    import ads_companion_stages
    import os_accounts

    package, _, _ = winner
    monkeypatch.setattr(os_accounts, "can_access_page", lambda *_: True)
    monkeypatch.setattr(queue, "enqueue", lambda user, result, selection, **kwargs: result)
    result = refresh.enqueue_from_review(USER, package)
    prompt = companion.delivery_prompt(result, "Original", "/fixture", "fixture-job")
    plan = ads_companion_stages.build(dict(result=result, source="creative_refresh",
                                           prompt=prompt, upload="fixture-job"))
    for stage in plan["stages"][:3]:
        assert "Make one image call" in stage["prompt"]
        assert "If an image is returned" in stage["prompt"]
        for stale in ("focused correction", "material defect", "Regenerate a near-duplicate"):
            assert stale not in stage["prompt"]


def test_prepare_reuses_refresh_builder_with_actual_winner_and_independent_product(queued_store, winner, monkeypatch):
    import ads_product_catalog
    import product_upload_mapping
    import product_upload_services
    import shopify_sync
    import dropbox_integration
    package, _, _ = winner
    receipt = refresh.enqueue_from_review(USER, package)
    value = read_job(queued_store, receipt['id'])
    monkeypatch.setattr(product_upload_mapping, 'read_edition', lambda *_: {'id': 'fixture-edition'})
    monkeypatch.setattr(shopify_sync, 'fetch_product_by_shopify_id', lambda *_: dict(
        shopify_product_id='gid://shopify/Product/123', handle=ROW['product_handle'], status='ACTIVE', online_store_url=URL))
    black = dict(original_black_image_url='https://cdn.shopify.com/canonical.webp', variant_id='456', variant_url=URL+'?variant=456')
    monkeypatch.setattr(ads_product_catalog, 'verify_live_black_frame_variant', lambda *_: black)
    folders = []
    api = SimpleNamespace(**{name:getattr(dropbox_integration, name) for name in (
        'join_upload_path', 'normalize_dropbox_path', 'sanitize_path_component', 'path_is_within_root')},
        ensure_folder_path=lambda *a, **kw: folders.append(a[1]))
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: SimpleNamespace(context={'root_path':'/fixture'}, api=api, token='fixture'))
    prepared = queue.prepare(value)
    result = prepared['result']
    assert result['master_prompt'] in prepared['prompt']
    from ads_companion_stages import build
    plan = build({**value, **prepared})['stages']
    for i, stage in enumerate(plan[:3], 1):
        assert f"Refresh {i} headline:" in stage["prompt"]
        assert "request only the missing reference" not in stage["prompt"]
        assert "request only the intended winning reference" not in stage["prompt"]
        assert "Make one image call" in stage["prompt"]
        assert "focused correction" not in stage["prompt"] and "material defect" not in stage["prompt"]
        assert "Use the Baseline 2.0" not in stage["prompt"]
        assert "Continue all independent requested ads" not in stage["prompt"]
        assert "Continue automatically through ALL THREE" not in stage["prompt"]
        assert "For every racing sport" not in stage["prompt"]
        assert "WINNER_REFERENCE" in stage["prompt"] and "CANONICAL_PRODUCT" in stage["prompt"]
    from ads_studio import _refresh_scene
    for index, title in enumerate(result['creative_refresh_context']['refresh_plan']['on_image_headlines']):
        assert f'Line 1 exactly “{title}”' in _refresh_scene(result, index)
    with pytest.raises(ValueError, match='saved Creative Refresh'):
        _refresh_scene(dict(result, master_prompt='missing assignment'), 0)
    assert "refresh_executions" in plan[-1]["prompt"]
    assert 'existing Creative Refresh Instant Experience' in prepared['prompt']
    assert 'actual winning banner is attached as winner-' in prepared['prompt']
    assert black['original_black_image_url'] in prepared['prompt']
    assert 'supporting_line' in result['master_prompt']
    assert 'all three lines must be visible' not in prepared['prompt']
    assert all(name in prepared['prompt'] for name in ('ad_copy.csv', *companion.COVERS.values()))
    assert '/Creative Refresh/refresh-' in prepared['folder']
    assert len(folders) == 1
    canonical = result['creative_refresh_context']['canonical_reference']
    assert canonical['url'] == black['original_black_image_url']
    old_context = deepcopy(result['creative_refresh_context'])
    rebuilt = ads_page.build_ads_result_record(result['product_name'], result['category'], result['country'], result['campaign_type'],
        product_id=result['product_id'], product_url=result['product_url'], variation_token=result['variation_token'],
        product_metadata=result['product_metadata'], creative_refresh_context=old_context)
    assert rebuilt['master_prompt'] == result['master_prompt']


def test_refresh_uses_same_slot_pause_stop_and_single_posting_receipt(queued_store, winner, monkeypatch):
    import product_upload_staff_queue as uploads
    import meta_posting_jobs
    package, _, _ = winner
    first = refresh.enqueue_from_review(USER, package)
    normal = queue.enqueue(USER, brief(), {'row': ROW})
    token = uploads.pair({'id': 'desktop'})
    monkeypatch.setattr(queue, 'prepare', lambda value: dict(stage='opening', prompt='refresh-brief'))
    companion.settings(False)
    assert companion.tick(token, {}) == {}
    companion.settings(True)
    # An older extension must never open a prompt claiming a missing attachment.
    assert companion.tick(token, {}) == {'job': {}}
    assert 'companion update' in read_job(queued_store, first['id'])['detail']
    job = companion.tick(token, {'creative_refresh_reference': True})['job']
    assert job['id'] == first['id'] and job['workflow_mode'] == 'creative_refresh'
    assert job['reference']['name'].startswith('winner-')
    assert job['project'] == companion.PROJECT
    assert companion.tick(token, {'creative_refresh_reference': True})['job']['id'] == first['id']
    submits = []
    request = SimpleNamespace(submission_id=companion._posting_id(first['id']))
    monkeypatch.setattr(companion, '_post_request', lambda value: request)
    monkeypatch.setattr(meta_posting_jobs, 'JOBS', SimpleNamespace(
        submit=lambda req: submits.append(req) or req.submission_id,
        snapshot=lambda _: dict(status='COMPLETE')))
    monkeypatch.setattr(meta_posting_jobs, 'confirmed_ads', lambda _: (3, 3))
    companion.tick(token, {'id': first['id'], 'state':'submitted'})
    assert len(submits) == 1
    assert read_job(queued_store, first['id'])['stage'] == 'complete'
    assert not refresh.enqueue_from_review(USER, package)['active']
    assert len(submits) == 1
    assert read_job(queued_store, normal['id'])['stage'] == 'waiting'


def test_refresh_rejects_missing_archive_changed_product_copy_and_other_formats(queued_store, winner):
    package, _, _ = winner
    receipt = refresh.enqueue_from_review(USER, package)
    result = read_job(queued_store, receipt['id'])['result']
    for mutate in (
        lambda r: r['creative_refresh_context']['source_winner'].pop('image_sha256'),
        lambda r: r['creative_refresh_context']['source_winner']['product_mapping'].update(product_id='999'),
        lambda r: r['creative_refresh_context'].update(winning_primary_text='different ad'),
        lambda r: r['creative_refresh_context']['source_winner'].update(creative_format='SINGLE_IMAGE'),
    ):
        broken = deepcopy(result)
        mutate(broken)
        with pytest.raises(ValueError):
            queue.enqueue(USER, broken, {'row':ROW})


def test_meta_review_apply_enqueues_in_one_click_without_opening_another_form(queued_store, winner, monkeypatch):
    import ads_meta_review_page as page
    package, _, _ = winner
    ad = dict(ad_id='winner-ad', ad_name='Selected winning banner', benchmark={'country':'US'},
              winning_creative={'creative_format':'INSTANT_EXPERIENCE'})
    monkeypatch.setattr(page, 'resolve_selected', lambda *_: None)
    monkeypatch.setattr(page, 'ad_card', lambda *_args, **_kw: None)
    monkeypatch.setattr(page, 'render_creative_diagnostic', lambda *_args, **_kw: None)
    monkeypatch.setattr(page.analysis, 'choose_winner', lambda *_: ad)
    monkeypatch.setattr(page.analysis, 'component_candidates', lambda ads, kind, assets: [dict(package['components'][kind], key=kind)])
    monkeypatch.setattr(handoff, 'build_package', lambda *_: deepcopy(package))
    page._refresh_fixture_ad = ad
    app = AppTest.from_string('''import ads_meta_review_page as page
page.simple_winner([page._refresh_fixture_ad], {'assets':[], 'mapping':[], 'selections':[]}, {'campaign_id':'fixture'}, selected=page._refresh_fixture_ad)''')
    app.session_state['sports_cave_current_user'] = USER
    app.run()
    assert not app.exception
    next(button for button in app.button if button.label == 'APPLY TO CREATIVE REFRESH').click().run()
    assert not app.exception
    assert any('Creative refresh added to the Ads queue' in item.value for item in app.success)
    assert companion.dashboard()['jobs'][0]['stage'] == 'waiting'
    assert 'Submit' not in [button.label for button in app.button]


def test_refresh_csv_and_three_original_covers_build_the_existing_paused_meta_request(queued_store, winner, monkeypatch):
    import ads_direct_post
    import ads_posting_page as posting
    import product_upload_services
    from meta_posting_service import build_campaign_payload
    from tests.test_ads_posting_handoff import completed_ad
    package, _, _ = winner
    receipt = refresh.enqueue_from_review(USER, package)
    value = read_job(queued_store, receipt['id'])
    result = value['result']
    _, workflow = completed_ad('Instant Experience', 'creative_refresh')
    assets = {'ad_copy.csv': ads_page.build_instant_experience_copy_csv(result, workflow)}
    for index, name in enumerate(companion.COVERS.values(), 1):
        output = BytesIO()
        Image.new('RGB', (512, 512), (index * 40, 80, 150)).save(output, format='JPEG')
        assets[name] = output.getvalue()
    def metadata(path):
        name = path.rsplit('/', 1)[-1]
        data = assets.get(name)
        if data:
            return dict(name=name, id='id:'+name, rev='fixture-rev', size=len(data),
                        content_hash=hashlib.sha256(data).hexdigest(), path_display=path)
    def download(token, file_id, rev):
        name = file_id.removeprefix('id:')
        return metadata('/fixture/'+name), SimpleNamespace(iter_content=lambda **_: [assets[name]], close=lambda: None)
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: SimpleNamespace(token='fixture',
        metadata_if_present=metadata, api=SimpleNamespace(get_psd_file_response=download)))
    monkeypatch.setattr(ads_direct_post, 'references', lambda *a, **kw: dict(
        product_sets=[dict(id='20', name='Baseball Wall Art')], saved_audiences=[],
        catalog_resolution={'id':'25'}, dataset_resolution={'id':'26'}, page=True, instagram=True))
    monkeypatch.setattr(posting, 'MetaPostingClient', lambda: SimpleNamespace())
    value['folder'] = '/fixture'
    request = companion._post_request(value)
    assert request.submission_id == companion._posting_id(receipt['id'])
    assert request.ad_type == posting.AD_TYPE
    assert request.product_set_id == '20' and request.country == 'USA'
    assert tuple(creative.image_name for creative in request.creatives) == tuple(companion.COVERS.values())
    assert all(creative.primary_text and creative.headline for creative in request.creatives)
    assert build_campaign_payload(name='fixture refresh', catalog_id=request.catalog_id)['status'] == 'PAUSED'
    assets.pop('man-cave.jpg')
    assert companion._post_request(value) is None
