from io import BytesIO
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image

import ads_companion_stages as stages
import ads_companion_transfer as receipts
import design_publish_ad as ads
import mockup_studio as studio
import os_accounts
import product_upload_staff_queue as staff
from test_ads_companion_stages import fixture
from test_product_upload_staff_queue import database, store


@pytest.mark.parametrize('size', [(1254, 1254), (1024, 1024), (1254, 1024), (512, 512)])
def test_ad_room_size(size):
    from ads_studio import _ad_room
    buf = BytesIO()
    Image.new('RGB', size, 'grey').save(buf, 'JPEG')
    data = buf.getvalue()
    if size[0] != size[1] or size[0] < 768:
        with pytest.raises(ValueError):
            _ad_room(data)
        return
    result = _ad_room(data)
    assert Image.open(BytesIO(result)).size == (1024, 1024)
    assert (result == data) == (size == (1024, 1024))


def test_rebuild_deferred_stages_from_the_original_new_ads_brief():
    import ads_studio
    import time
    value = fixture('USA')
    value.update(stage='generating', cover_index=0, resume_token='resume', last_chat_activity_at=time.time(),
                 product_gid='gid://shopify/Product/123', folder='/fixture', chat_url='original',
                 reference=dict(variant_id='456', variant_url='fixture', original_black_image_url='fixture-original'),
                 ad_studio=dict(id='a'*32, version='v', rooms=[{}], index=0, sent=True, marker='room', planned=True))
    del value['prompt']
    assert 'protocol' not in ads_studio.checkpoint(value, {})['studio_resume']
    route = ads_studio.checkpoint(value, {'restore_stages':True})['studio_resume']
    assert route['protocol']['stages'][0]['id'] == route['stage']
    assert 'fixture-original' in route['protocol']['stages'][1]['prompt']
    assert 'prompt' not in value
    value['source'] = 'creative_refresh'
    assert 'protocol' not in ads_studio.checkpoint(value, {'restore_stages':True})['studio_resume']


@pytest.mark.parametrize('planned', [False, True])
def test_retry_verified_room_transfer_only_twice(monkeypatch, planned):
    import ads_studio
    monkeypatch.setattr(studio, 'admin', lambda _: None)
    room = dict(id='room', content_hash='a'*64)
    job = dict(id='studio', version='first', rooms=[room], sent=True, planned=planned,
               index=2, name=list(ads.COVERS.values())[2])
    value = dict(stage='generating', upload='ad', ad_studio=job, cover_index=2,
                 artifacts={'collector-hallway.jpg': {'id':'kept'}})

    def pause():
        event = dict(action='pause', ad='ad', id=job['id'], version=job['version'], reason='transfer')
        assert ads_studio.transfer(value, {}, event, b'') == {}
        return event

    for attempt in (1, 2):
        stale = pause()
        assert value['stage'] == 'generating' and job['placement_retries'] == attempt
        assert not job['planned'] and job['rooms'] == [room] and job['sent']
        assert value['cover_index'] == 2 and value['artifacts']['collector-hallway.jpg']['id'] == 'kept'
        with pytest.raises(ValueError, match='already changed'):
            ads_studio.transfer(value, {}, dict(stale, action='output', slot=2), b'')
    pause()
    assert value['stage'] == 'failed' and job['placement_retries'] == 2


@pytest.mark.parametrize('case', ['no_room','review','review_opened','source'])
def test_no_automatic_retry_on_unverified_input_or_manual_review(monkeypatch, case):
    import ads_studio
    monkeypatch.setattr(studio, 'admin', lambda _: None)
    job = dict(id='s', version='v', rooms=[] if case == 'no_room' else [{}], sent=True,
               index=0, name=list(ads.COVERS.values())[0], planned=True,
               review=case == 'review', review_opened=case == 'review_opened')
    value = dict(stage='generating', upload='ad', ad_studio=job, cover_index=0)
    event = dict(action='pause', ad='ad', id='s', version='v', reason='source' if case == 'source' else 'transfer')
    assert ads_studio.transfer(value, {}, event, b'') == {}
    assert value['stage'] == 'failed' and 'placement_retries' not in job


@pytest.mark.parametrize('prior_rejection,refresh,exported', [
    (False, False, False), (True, False, False), (False, True, False), (False, True, True)])
def test_blocked_middle_cover_waits_for_verified_photoshop_receipt(store, monkeypatch, prior_rejection, refresh, exported):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    import dropbox_integration as dbx

    admin = dict(id='admin', role='admin')
    monkeypatch.setattr(ads, 'connect', store)
    monkeypatch.setattr(os_accounts.DEFAULT_STORE, 'get_user', lambda _: admin)
    monkeypatch.setattr(os_accounts, 'can_access_page', lambda *_: True)
    monkeypatch.setattr(ads, '_post_request', lambda _: None)
    token = staff.pair(admin)
    path = '/api/mockup-studio/tick'
    app = Starlette(routes=[Route(path, studio.route, methods=['POST'])])
    client = TestClient(app, headers={'Authorization': 'Bearer ' + token})
    source = dict(id='id:fixture', rev='v1', name='fixture.psd', size=123, content_hash='a'*64)
    pid = 'gid://shopify/Product/123'
    def master(_, product):
        assert product == pid
        return source
    monkeypatch.setattr(studio, '_master', master)
    monkeypatch.setattr(studio, '_portrait', lambda *_: False)
    files = {}

    def upload(data, dest, **kw):
        assert dest not in files
        files[dest] = dict(id='id:'+dest, rev='v1', name=dest.split('/')[-1],
                           path_display=dest, size=len(data), content_hash=receipts.content_hash(data))
        return files[dest]

    def temporary(fid):
        item = next(x for x in [source, *files.values()] if x['id'] == fid)
        return SimpleNamespace(link='https://dl.dropboxusercontent.com/fixture', metadata=item)

    remote = SimpleNamespace(files_upload=upload, files_get_temporary_link=temporary)
    monkeypatch.setattr(dbx, 'team_space_client', lambda _: remote)
    monkeypatch.setattr(dbx, 'ensure_folder_path', lambda *a, **kw: None)
    monkeypatch.setattr(dbx, 'get_metadata_if_exists', lambda _, dest, **kw: files.get(dest))
    monkeypatch.setattr(dbx, 'upload_file', lambda _, dest, data: upload(data, dest))
    monkeypatch.setattr('product_upload_services.Dropbox', lambda: SimpleNamespace(
        token='test', context={'root_path':'/Fixture'}, api=dbx, metadata_if_present=files.get))

    value = dict(fixture('Canada' if prior_rejection else 'Australia'), requester='admin', sport='MMA', country='Australia',
                 product_gid=pid, cover_index=0, folder='/Fixture/Ads')
    job = value['upload']
    if refresh:
        import ads_page
        context = dict(winning_headline='Winner', winning_primary_text='Original copy',
                       source_winner=dict(image_sha256='a'*64, creative_format='INSTANT_EXPERIENCE'))
        result = ads_page.build_ads_result_record('Fixture Edition', 'MMA', 'Australia',
            'Instant Experience', product_id='123', product_url='https://sportscave.com.au/products/fixture',
            variation_token='test', creative_refresh_context=context)
        value.update(source='creative_refresh', result=result)
    value['folder'] += ('/refresh-' if refresh else '/new-ads-') + job
    chat = ads.PROJECT.removesuffix('/project') + '/c/' + str(uuid4())
    with store() as conn, conn.cursor() as cur:
        cur.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)', (ads.PREFIX+job,json.dumps(value)))

    def poll(index, **proof):
        event = dict(id=job, state='submitted', chat_url=chat, finished=True, generating=False,
                     staged_ads=True, ad_outcomes=True,
                     cover_stage=dict(index=index, id=stages.stage_id(job,index), **proof))
        return ads.tick(token,event)['job']

    def send(step, action, data=b'', status=200, **kw):
        params = dict(ad=job, id=step['id'], version=step['version'], action=action, **kw)
        response = client.post(path, params=params, content=data)
        assert response.status_code == status, response.text
        return response.json()

    def image(colour):
        out = BytesIO()
        Image.new('RGB',(1024,1024),colour).save(out,'JPEG')
        return out.getvalue()

    if exported:
        import ads_companion_controls as controls
        monkeypatch.setattr(staff, 'can_control_queues', lambda _: True)
        monkeypatch.setattr(ads, '_post_request', lambda _: pytest.fail('Unexpected posting'))
        names = list(ads.COVERS.values())
        value.pop('prompt')
        missing = {str(i): f'Image {i+1} was rejected by the provider’s safety system (moderation_blocked). '
                           'No image was returned. No retry attempted.' for i in (1, 2)}
        value.update(stage='failed', chat_url=chat, cover_index=4, unavailable_covers=missing,
                     blocked_collection=dict(reason='Unavailable', excluded=names[1:], started_at=1,
                                             state='needs_download_review'))
        ads.write(ads.PREFIX+job, value)
        controls.action(admin, job, 'play')
        response = ads.tick(token, dict(id=job, state='blocked', transfer_failed=True))['job']
        assert response['missing'] == ['ad_copy.csv', names[0]] and response['preflight']
        assert response['export_recovery'] and not response.get('repair')

        def read():
            with store() as conn, conn.cursor() as cur:
                cur.execute('SELECT value FROM app_settings WHERE key=%s', (ads.PREFIX+job,))
                return cur.fetchone()['value']

        saved = read()
        assert saved['blocked_collection']['started_at'] > 1
        originals = {n:dict(id=n, rev='rev', size=12, hash=n) for n in response['missing']}
        ads.write(ads.PREFIX+job, dict(saved, artifacts=originals))
        for i, colour in [(1, 'blue'), (2, 'red')]:
            reply = ads.tick(token, dict(id=job, state='blocked'))['job']
            step = reply['export_studio']
            assert reply['missing'] == [] and f'_{i+1}_0 ' in step['prompt']
            assert not step['sent'] and step == ads.tick(token, {})['job']['export_studio']
            sent = send(step, 'send')
            send(step, 'send', status=409)
            room = send(sent, 'room', image('black'), marker=sent['marker'])
            assert send(room, 'plan')['ad_frame']
            assert send(room, 'output', image(colour), slot=2) == {}
            send(room, 'output', image(colour), slot=2, status=409)
            assert read()['cover_index'] == 4
        final = read()
        assert final['recovered_rejections'] == missing and final['recovered_set_ready']
        assert final['stage'] == 'failed' and 'review' in ads.public(final)['label']
        assert all(final['artifacts'][n] == receipt for n, receipt in originals.items())
        assert len(final['artifacts']) == 4 and 'posting_id' not in final and not ads.tick(token, {})
        return

    first = dict(image=True,complete=not prior_rejection,unavailable=prior_rejection,reviewFailed=prior_rejection)
    assert poll(0,**first)['cover_stage']['index'] == 1
    blocked = dict(unavailable=True, complete=False, image=False, providerRejected=True)
    if refresh:
        with pytest.raises(ValueError, match='reserved Photoshop'):
            receipts.receive(token, job, list(ads.COVERS.values())[1], chat, 'studio-forged', b'fake')
    step = poll(1,**blocked)['studio']
    if prior_rejection:
        assert '_1_0 ' in step['prompt'] and 'Room 1' in step['prompt']
        sent = send(step,'send')
        room = send(sent,'room',image('grey'),marker=sent['marker'])
        send(room,'plan')
        assert send(room,'output',image('blue'),slot=2) == {}
        send(room,'output',image('blue'),slot=2,status=409)
        assert poll(1)['cover_stage']['index'] == 1
        step = poll(1,**blocked)['studio']
        assert '_2_0 ' in step['prompt'] and 'Room 2' in step['prompt']
    assert 'solid deep black' in step['prompt'] and 'SC_STUDIO_' in step['prompt']
    if refresh:
        headlines = result['creative_refresh_context']['refresh_plan']['on_image_headlines']
        assert 'WINNER_IE' in step['prompt'] and 'CLAIM YOUR EDITION' in step['prompt']
        assert f'Line 1 exactly “{headlines[1]}”' in step['prompt']
        assert 'Original copy' not in step['prompt'] and 'Fixture Edition' not in step['prompt']
    else:
        visual = stages._standard(value['result']['master_prompt'])[1][1]
        for key in ('SCENE: ', 'HEADLINE: ', 'FOOTER SECOND LINE ('):
            line = next(x for x in visual.splitlines() if x.startswith(key))
            assert line.split(': ',1)[1].split(' GLAZING:')[0] in step['prompt']
    assert 'Verified original' not in step['prompt']
    assert poll(1,image=True,complete=True)['studio'] == step
    sent = send(step,'send')
    send(step,'send',status=409)
    assert poll(1,**blocked)['studio'] == sent
    send(sent,'room',image('black'),marker='wrong',status=409)
    room = send(sent,'room',image('black'),marker=sent['marker'])
    plan = send(room,'plan')
    assert plan['first'] == 2 and plan['rooms'][:2] == [None,None]
    assert plan['rooms'][2]['hash'] == receipts.content_hash(image('black'))
    assert plan['ad_frame'] is True
    resume = poll(1,**blocked)['studio_resume']
    assert resume == dict(receipt=ads._source_token(job),chat=chat,marker=sent['marker'],
                          stage=stages.stage_id(job,1),index=1)
    for reason in ('photoshop', 'host'):
        assert send(room,'pause',reason=reason) == {}
        send(room,'output',image('red'),slot=2,status=409)
        current = poll(1,**blocked)['studio']
        assert current['version'] != room['version'] and current['id'] == room['id']
        assert current['rooms'] == 1 and 'prompt' not in current
        room = current
        assert send(room,'plan') == plan
    review = send(room,'review')
    send(review,'output',image('black'),slot=2,status=409)
    send(review,'output',image('red'),slot=1,status=409)
    assert poll(1,**blocked)['studio'] == review
    assert send(review,'output',image('red'),slot=2) == {}
    send(review,'output',image('red'),slot=2,status=409)
    placed = ['0','1'] if prior_rejection else ['1']
    resumed = poll(1,**blocked)
    assert resumed['cover_stage'] == dict(version=2,index=2,placed=placed)
    assert resumed['recovery_chat'] == dict(url=chat, files={i:list(ads.COVERS.values())[int(i)] for i in placed})
    pending = ads.tick(token, dict(id=job, state='submitted', staged_ads=True, ad_outcomes=True))['job']
    assert pending['recovery_chat'] == resumed['recovery_chat']
    assert pending['cover_stage'] == resumed['cover_stage']
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT value FROM app_settings WHERE key=%s', (ads.PREFIX+job,))
        assert 'pending original Ads chat' in cur.fetchone()['value']['detail']
    assert poll(2,image=True,complete=True)['cover_stage']['index'] == 3
    names = list(ads.COVERS.values())
    assert poll(3,submitted=True)['missing'] == ['ad_copy.csv', *([] if prior_rejection else names[:1]), names[2]]
    assert len(files) == (4 if prior_rejection else 2) and value['folder']+'/'+names[1] in files


@pytest.mark.parametrize('country', ['USA', 'Canada', 'UK', 'Australia', 'New Zealand'])
def test_frozen_room_prompt_by_market(country):
    import mockup_studio_prompts as prompts
    for visual in stages._standard(fixture(country)['result']['master_prompt'])[1]:
        scene = prompts.ad_scene(visual, False)
        assert 'Clear premium glass with' in scene and 'Line 2 exactly' in scene
        room = prompts.room_prompt('fixture', scene, False)
        assert room.count('Clear premium glass with') == 1
        assert room.count('contact shadow') == 1
        assert 'peripheral window reflection' not in room and 'fading before faces' not in room
        assert 'Shopify' not in scene and 'GLAZING:' not in scene
        if 'glazing requirement using ' in visual:
            assert visual.split('glazing requirement using ')[1].split(', consistent with')[0] in scene


@pytest.mark.parametrize('sent', [True, False])
def test_unsent_permit_recovery_is_bounded_and_never_replays(monkeypatch, sent):
    from ads_studio import transfer
    monkeypatch.setattr(studio, 'admin', lambda _: None)
    job = dict(index=2, id='studio', version='v', name=list(ads.COVERS.values())[2],
               sent=sent, rooms=[], marker='original', prompt='unchanged')
    value = dict(stage='generating', upload='job', cover_index=2, ad_studio=job)
    event = dict(id='studio', version='v', ad='job', action='pause', reason='transfer')
    if not sent:
        for n in (1, 2):
            assert transfer(value, {}, event, b'') == {}
            assert job['permit_retries'] == n and value['stage'] == 'generating'
            assert job['prompt'] == 'unchanged' and job['marker'] == 'original'
            with pytest.raises(ValueError):
                transfer(value, {}, dict(event, action='send'), b'')
            event['version'] = job['version']
    assert transfer(value, {}, event, b'') == {}
    assert job['sent'] is sent and value['stage'] == 'failed'
    assert ('still unsent' in value['detail']) is (not sent)
    assert job.get('permit_retries', 0) == (0 if sent else 2)


@pytest.mark.parametrize('reason,reviewed,expected', [
    ('glass', False, 'Could not verify all four'),
    ('glass', True, 'Corner review closed'),
    ('photoshop', False, 'Photoshop could not verify'),
])
def test_pause_after_exhaustion_preserves_room(monkeypatch, reason, reviewed, expected):
    from ads_studio import transfer
    monkeypatch.setattr(studio, 'admin', lambda _: None)
    room = dict(id='room')
    job = dict(index=2, id='studio', version='v', name=list(ads.COVERS.values())[2],
               planned=True, rooms=[room], review_opened=reviewed, placement_retries=2)
    value = dict(stage='generating', upload='job', cover_index=2, ad_studio=job)
    event = dict(id='studio', version='v', ad='job', action='pause', reason=reason)
    assert transfer(value, {}, event, b'') == {}
    assert value['stage']=='failed' and expected in value['detail']
    assert job['rooms']==[room] and value['cover_index']==2
    if reason=='glass' and not reviewed:
        assert job['review'] is True
    with pytest.raises(ValueError):
        transfer(value, {}, event, b'')
