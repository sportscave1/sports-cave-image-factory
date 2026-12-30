"""Offline Ads export checkpoints, from the dashboard through incident detection."""
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from PIL import Image

import ads_companion_transfer
import ads_partial_delivery
import ads_studio
import design_publish_ad as ads
import mockup_studio
import recovery_signals as signals


@pytest.fixture
def placement(monkeypatch):
    names = list(ads.COVERS.values())
    value = dict(upload=str(uuid4()), country='Australia', sport='fixture', source='creative_refresh',
                 stage='failed', cover_index=4, folder='/fixture',
                 chat_url=ads.PROJECT.removesuffix('/project') + '/c/' + str(uuid4()),
                 unavailable_covers={'1': "Image 2 was rejected by the provider's safety system "
                                          "(moderation_blocked). No image was returned."},
                 blocked_collection=dict(excluded=[names[1]], state='saved'),
                 artifacts={n: dict(id=n, rev='1', hash=n, size=10)
                            for n in ('ad_copy.csv', names[0], names[2])})
    ads_partial_delivery.resume_saved_stages(value, play=True)
    value.update(stage='generating', resume_token='resume', last_chat_activity_at=ads.time.time(),
                 ad_studio=dict(id='studio', version='v', index=1, held_index=4, name=names[1],
                                pid='fixture', source=dict(id='master', rev='1'),
                                sent=True, rooms=[dict(id='room', content_hash='original')]))
    step = ads_studio.recover_export(value, {})['export_studio']
    monkeypatch.setattr(mockup_studio, 'admin', lambda _: None)
    monkeypatch.setattr(mockup_studio, '_plan', lambda job, single: {})
    ads_studio.transfer(value, {}, dict(step, action='plan'), b'')
    return value


def fake_cursor(monkeypatch):
    connect = MagicMock()
    monkeypatch.setattr(ads, 'connect', connect)
    return connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value


def checkpoint(monkeypatch, value):
    cursor = fake_cursor(monkeypatch)
    cursor.fetchone.side_effect = [None, dict(online=True)]
    cursor.fetchall.return_value = [dict(value=value, updated_at=datetime.now(timezone.utc),
                                        control=None, title='fixture', upload_stage=6, include_catalogue=False)]
    row, = ads.dashboard(recovery_ids=[])['jobs']
    state = 'running' if row['stage'] == 'generating' else row['stage']
    return signals.checkpoint('ads', dict(row, state=state))


def test_active_placement_does_not_raise_blocked_but_still_times_out(monkeypatch, placement):
    before = deepcopy(placement)
    job = checkpoint(monkeypatch, placement)
    assert job['step'] == 4 and job['terms'] == ['photoshop']
    state = dict(started=0)
    feeds = dict(ads=dict(enabled=True, online=True, jobs=[job]))
    for now in (0, 74):
        signals.observe(state, feeds, now)
    assert signals.candidate(state, 74) is None
    assert not job['error'] and placement == before
    signals.observe(state, feeds, 1200)
    assert signals.candidate(state, 1200)['reason'] == 'No progress'


@pytest.mark.parametrize('change', [
    dict(stage='failed'), dict(ad_studio=None), dict(resume_token=None), dict(chat_url=None),
    dict(draft_blocked=True), dict(blocked_collection=dict(excluded=['other'])),
    dict(posting_id='already-posting'), dict(unavailable_covers={}),
    dict(blocked_collection=None, recovered_set_ready=True, stage='failed'),
])
def test_other_blocks_remain_visible(monkeypatch, placement, change):
    assert checkpoint(monkeypatch, dict(placement, **change))['error']


@pytest.mark.parametrize('change', [dict(index=0), dict(name='other'), dict(held_index=1), dict(review=True),
                                    dict(review_opened=True), dict(sent=False)])
def test_unconfirmed_or_review_placement_remains_blocked(monkeypatch, placement, change):
    placement['ad_studio'].update(change)
    assert checkpoint(monkeypatch, placement)['error']


def test_existing_output_is_reconciled_once_and_stops_for_review(monkeypatch, placement):
    studio = placement['ad_studio']
    originals = deepcopy(placement['artifacts'])
    buffer = BytesIO()
    Image.new('RGB', (1024, 1024), 'blue').save(buffer, 'JPEG')
    data = buffer.getvalue()
    path = placement['folder'] + '/' + studio['name']
    store = MagicMock()
    store.context = dict(root_path='/fixture')
    store.metadata_if_present.return_value = dict(
        id='existing', rev='1', path_display=path, size=len(data),
        content_hash=ads_companion_transfer.content_hash(data))
    monkeypatch.setattr('product_upload_services.Dropbox', lambda: store)
    monkeypatch.setattr(mockup_studio, '_master', lambda *_: studio['source'])
    event = dict(ad=placement['upload'], id=studio['id'], version=studio['version'], action='output', slot=2)
    assert not checkpoint(monkeypatch, placement)['error']
    assert ads_studio.transfer(placement, {}, event, data) == {}
    assert placement['artifacts'][studio['name']]['id'] == 'existing'
    assert all(placement['artifacts'][name] == receipt for name, receipt in originals.items())
    assert placement['stage'] == 'failed' and placement['recovered_set_ready']
    assert checkpoint(monkeypatch, placement)['error'] and not placement.get('posting_id')
    assert 'ad_studio' not in placement

    # A late duplicate selected the old job before the first output committed.
    # The lease holder must re-read the completed placement before transferring.
    monkeypatch.setattr('ads_companion_liveness.heartbeat', lambda *_: None)
    cursor = fake_cursor(monkeypatch)
    cursor.fetchone.side_effect = [None, None, dict(key=ads.PREFIX + placement['upload']),
                                   dict(key='lease'), dict(value=placement, age=0)]
    assert ads.tick('fixture', dict(id=placement['upload']), studio_event=(event, data)) == {}
    store.metadata_if_present.assert_called_once_with(path)
    store.api.upload_file.assert_not_called()
