"""Explicit partial completion, preserving missing-route evidence and idempotency."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4
import pytest

import design_publish_ad as ads
import ads_partial_delivery as partial
from meta_posting_service import MetaPostingService, PostingError, PostingValidationError, validate_posting_request, posting_ad_results
from meta_posting_jobs import confirmed_ads
from tests.test_meta_posting import FakePostingClient, FakePostingStore, request_for
from test_ads_companion_transfer import batch, send
from test_product_upload_staff_queue import database, store


def test_partial_pack_is_explicit_and_legacy_default_stays_three():
    request = request_for()
    two = replace(request, creatives=(request.creatives[0],request.creatives[2]))
    with pytest.raises(PostingValidationError):
        validate_posting_request(two)
    assert len(validate_posting_request(replace(two,partial_pack=True))['creatives']) == 2
    one = replace(two, creatives=two.creatives[:1])
    with pytest.raises(PostingValidationError):
        validate_posting_request(one)
    assert len(validate_posting_request(replace(one, partial_pack=True))['creatives']) == 1
    for creatives in ((), request.creatives):
        with pytest.raises(PostingValidationError):
            validate_posting_request(replace(request, creatives=creatives, partial_pack=True))
    assert len(posting_ad_results([{'index':1}])) == 3
    assert len(posting_ad_results([{'index':1, 'expected_ad_count':2}])) == 3
    assert len(posting_ad_results([{'index':1, 'expected_ad_count':True}])) == 3
    assert len(posting_ad_results(posting_ad_results([], expected_count=1))) == 1
    assert len(posting_ad_results([{'index':1},{'index':2}])) == 3
    marked = posting_ad_results([], expected_count=2)
    assert len(posting_ad_results(marked)) == 2


@pytest.mark.parametrize('slots', [(1,), (0, 2)])
def test_real_posting_service_creates_only_approved_paused_ads_and_reuses_receipt(slots):
    request = request_for()
    request = replace(request, creatives=tuple(request.creatives[i] for i in slots),partial_pack=True)
    client, ledger = FakePostingClient(), FakePostingStore()
    service = MetaPostingService(client=client,store=ledger)
    first = service.create_paused_campaign(request)
    assert confirmed_ads(first) == (len(slots), len(slots))
    assert len(client.copy_ads) == len(slots)
    ids = [row['meta_ad_id'] for row in first['ad_results']]
    again = service.create_paused_campaign(request)
    assert [row['meta_ad_id'] for row in again['ad_results']] == ids
    assert len(client.copy_ads) == len(slots)


@pytest.mark.parametrize('reason', ['moderation_blocked: architectural-wall.jpg missing',
                                  'architectural-wall.jpg missing after reserve technical failure'])
def test_partial_collection_freezes_only_original_successes_and_completes(batch, monkeypatch, reason):
    import ads_companion_controls
    import ads_attachment_repair
    import meta_posting_jobs
    monkeypatch.setattr(ads_companion_controls, 'stopped', lambda _:False)
    monkeypatch.setattr(ads_attachment_repair,'advance',lambda *_:pytest.fail('No generation or repair Send allowed'))
    value = batch.read()
    assert partial.begin(value, reason)
    ads.write(ads.PREFIX+batch.job,value)
    for name in ('ad_copy.csv','collector-hallway.jpg','man-cave.jpg'):
        send(batch,name)
    value = batch.read()
    assert partial.advance(value,{}) is None
    assert [name for _,name in partial.posting_routes(value)] == ['collector-hallway.jpg','man-cave.jpg']
    saved = deepcopy(value['artifacts'])
    request = SimpleNamespace(submission_id=ads._posting_id(batch.job))
    monkeypatch.setattr(ads,'_post_request', lambda _:request)
    posted = []
    monkeypatch.setattr(meta_posting_jobs,'JOBS',SimpleNamespace(submit=lambda r:posted.append(r.submission_id) or r.submission_id,
        snapshot=lambda _:dict(status='COMPLETE',ad_type='Instant Experience',ad_results=[
            {'index':i,'expected_ad_count':2,'meta_ad_id':str(i),'meta_ad_configured_status':'PAUSED'} for i in (1,2)])))
    ads._step(ads.PREFIX+batch.job,value,{}, {},0)
    assert value['stage'] == 'complete' and posted == [ads._posting_id(batch.job)]
    assert value['artifacts'] == saved
    assert ads.public(value)['label'] == '2 Meta ads created · paused for review'
    assert 'Two Meta ads created paused' in ads.public(value)['detail']


def test_rejected_or_duplicate_routes_cannot_fill_the_pack():
    value = dict(partial_posting=True,partial_routes=list(ads.COVERS)[:2],
                 blocked_collection={'state':'saved','excluded':['architectural-wall.jpg']})
    with pytest.raises(ValueError):
        partial.posting_routes(value)
    value['partial_routes'] = [list(ads.COVERS)[0]]*2
    with pytest.raises(ValueError):
        partial.posting_routes(value)


def test_review_label_for_historical_failures_does_not_reactivate_them():
    value = dict(stage='failed',detail='moderation_blocked',artifacts={name:{} for name in list(ads.COVERS.values())[:2]})
    frozen = deepcopy(value)
    assert ads.public(value)['label'] == 'Needs provider review · 2/3 covers saved'
    assert value == frozen and not ads.public(value)['active']


def test_only_explicit_play_continues_the_same_saved_middle_cover(batch, monkeypatch):
    import ads_companion_controls
    import ads_attachment_repair
    import meta_posting_jobs
    value = batch.read()
    value.update(cover_index=4, unavailable_covers={'0':'review failed','2':'not returned'},
                 blocked_collection=dict(state='saved', review_only=True, reason='Unavailable: image 1 and 3',
                                         excluded=['collector-hallway.jpg','man-cave.jpg']))
    ads.write(ads.PREFIX+batch.job, value)
    for name in ('ad_copy.csv','architectural-wall.jpg'):
        send(batch,name)
    value = batch.read()
    assert partial.advance(value, {}) == {}
    assert value['stage'] == 'failed' and not value.get('partial_posting')
    ads_companion_controls.action({'id':'admin'}, batch.job, 'play')
    resumed = batch.read()
    assert resumed['collect_only'] and resumed['stage'] == 'generating'
    assert resumed['artifacts'] == value['artifacts'] and resumed['chat_url'] == batch.chat
    monkeypatch.setattr(ads_attachment_repair, 'advance', lambda *_: pytest.fail('repair not expected'))
    calls = []
    def request(job):
        assert partial.posting_routes(job) == [list(ads.COVERS.items())[1]]
        return SimpleNamespace(submission_id=ads._posting_id(job['upload']))
    monkeypatch.setattr(ads, '_post_request', request)
    monkeypatch.setattr(meta_posting_jobs, 'JOBS', SimpleNamespace(
        submit=lambda r: calls.append(r.submission_id) or r.submission_id,
        snapshot=lambda _: dict(status='CREATING')))
    for _ in range(2):
        ads._step(ads.PREFIX+batch.job, batch.read(), {}, {}, 0)
    assert calls == [ads._posting_id(batch.job)]
    assert ads.public(batch.read())['label'] == 'Creating 1 Meta ad'


def test_missing_or_inconsistent_approval_evidence_cannot_shrink_the_run():
    value = dict(cover_index=4, unavailable_covers={'0':'rejected'},
                 blocked_collection=dict(state='saved', excluded=['collector-hallway.jpg']),
                 artifacts={n:dict(id=n,rev='1',hash=n,size=100) for n in ['architectural-wall.jpg','ad_copy.csv']})
    assert not partial.prepare_available(value)  # man-cave.jpg has no receipt
    value['blocked_collection']['excluded'].append('man-cave.jpg')
    assert not partial.prepare_available(value)  # third slot was not rejected
    value['unavailable_covers']['2'] = 'unavailable'
    assert partial.prepare_available(value)
    value['artifacts'].pop('ad_copy.csv')
    with pytest.raises(ValueError):
        partial.posting_routes(value)


def test_meta_reconciliation_is_visible_instead_of_masked_by_missing_cover():
    value = dict(stage='waiting',posting_id=str(uuid4()),partial_posting=True,
        blocked_collection={'reason':'moderation_blocked: collector-hallway.jpg missing'},
        artifacts={name:{} for name in list(ads.COVERS.values())[1:]},
        auto_recovery={'code':'reconciliation','state':'scheduled'},detail='Checking existing Meta submission')
    assert ads.public(value)['label'] == 'Meta Posting needs review · 2 covers saved'
    assert ads.public(value)['detail'] == value['detail']
    value.update(stage='posting',auto_recovery={})
    assert ads.public(value)['label'] == 'Creating 2 Meta ads'


def test_two_ad_retry_preserves_first_ad_and_campaign():
    request = request_for()
    request = replace(request, creatives=request.creatives[:2], partial_pack=True)
    client, ledger = FakePostingClient(fail_at='ad_2'), FakePostingStore()
    service = MetaPostingService(client=client,store=ledger)
    with pytest.raises(PostingError) as error:
        service.create_paused_campaign(request)
    first = error.value.result['ad_results'][0]['meta_ad_id']
    client.fail_at = ''
    completed = service.create_paused_campaign(request)
    assert confirmed_ads(completed) == (2,2)
    assert completed['ad_results'][0]['meta_ad_id'] == first
    assert client.calls.count('campaign') == client.calls.count('adset') == 1


@pytest.mark.parametrize('slots', [(0,), (1,), (2,), (0,1), (0,2), (1,2)])
def test_actual_post_request_uses_matching_copy_for_successful_original_routes(batch,monkeypatch,slots):
    import ads_direct_post
    import ads_companion_targeting
    import ads_page
    import ads_posting_page
    value = batch.read()
    names = list(ads.COVERS.values())
    unavailable = {str(i): 'unavailable' for i in range(3) if i not in slots}
    value.update(cover_index=4, unavailable_covers=unavailable)
    assert partial.begin(value, 'Unavailable: ' + ', '.join(names[int(i)] for i in unavailable))
    ads.write(ads.PREFIX+batch.job,value)
    for name in ['ad_copy.csv', *(names[i] for i in slots)]:
        send(batch,name)
    value = batch.read()
    assert partial.advance(value,{}) is None
    value['handle'] = 'synthetic-product'
    monkeypatch.setattr(ads,'_download',lambda dbx,meta,limit:batch.files[meta['path_display'].rsplit('/',1)[-1]])
    monkeypatch.setattr(ads_direct_post,'references',lambda *a,**kw:dict(catalog_resolution={'id':'25'},dataset_resolution={'id':'26'},page=True,instagram=True))
    monkeypatch.setattr(ads_companion_targeting,'select',lambda *a,**kw:dict(product_set_id='20',audience={'type':'broad'}))
    monkeypatch.setattr(ads_posting_page,'MetaPostingClient',lambda:object())
    request = ads._post_request(value)
    assert request.partial_pack and len(request.creatives) == len(slots)
    assert [c.image_name for c in request.creatives] == [names[i] for i in slots]
    copy = ads_page.parse_instant_experience_copy_csv(batch.files['ad_copy.csv'],value['result'])
    for creative,(route,name) in zip(request.creatives,partial.posting_routes(value)):
        assert creative.image_name == name and creative.image_bytes == batch.files[name]
        assert creative.headline == copy[route][0]['headline']
        assert creative.primary_text == copy[route][0]['primary_text']
