from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

import ads_page
import dropbox_integration as dbx
import mockup_studio as studio
import mockup_studio_prompts as prompts
import os_accounts
import product_upload_staff_queue as staff
import psd_directory
from ads_companion_transfer import content_hash
from test_product_upload_staff_queue import database, store

ADMIN = {'id': 'admin', 'role': 'admin'}
PID = 'gid://shopify/Product/123'
ROW = dict(shopify_product_id='123', product_title='Private Sample Title', product_handle='sample',
           collections=['Baseball Wall Art'], edition_limit=100)
MASTER = dict(id='id:sample', name='Sample.psd', rev='r1', size=42, content_hash='a'*64)


@pytest.mark.parametrize('mode', list(prompts.LABELS))
def test_prompts(mode):
    record, = ads_page.build_ads_product_selector_records([ROW])
    for seed in ('a'*32, 'b'*32, 'c'*32):
        texts = prompts.build(record, mode, seed)
        assert len(set(texts)) == 3
        assert texts == prompts.build(record, mode, seed)
        for i, text in enumerate(texts, 1):
            assert text.startswith(f'SC_STUDIO_{seed}_{i} ') and len(text) < 3300
            assert 'solid deep black behind clear glass' in text
            for token in ('supplied original', 'file_id', 'Private Sample', 'Shopify', 'Dropbox',
                          'SC_AD', 'SPORTS CAVE BASELINE', 'Generate three', 'original artwork', 'http'):
                assert token not in text
            if mode == prompts.ADS:
                assert '160 px' in text and text.count('Line 2 exactly') == 1
                assert 'GLAZING:' not in text and 'claim your edition' not in text.lower().split('line 2 exactly')[0]
            else:
                assert 'wall colour:' in text and 'camera angle:' in text
                assert 'or footer' in text


def test_admin_page_one_click_for_mapped_product(monkeypatch):
    assert os_accounts.can_access_page(ADMIN, 'Mockup Studio')
    assert not os_accounts.can_access_page({'role':'worker'}, 'Mockup Studio')
    monkeypatch.setattr(studio, 'current', lambda _: {})
    records = ads_page.build_ads_product_selector_records([ROW, dict(ROW, shopify_product_id='345', product_title='Unmapped')])
    monkeypatch.setattr('ads_companion_quick_add.records', lambda user: records)
    monkeypatch.setattr('psd_mapping_store.STORE.read', lambda: {
        PID: dict(verified=True, state='Linked', dropbox_file_id=MASTER['id'], path=psd_directory.ROOT+'/Sample.psd')})
    page = AppTest.from_string("from mockup_studio_page import render_page\nrender_page({'id':'admin','role':'admin'})")
    page.run()
    assert not page.exception and not page.warning and len(page.selectbox[0].options)==1
    assert len(page.selectbox) == len(page.button) == 1 and page.button[0].disabled
    assert not page.checkbox and not page.code and not page.expander
    starts = []
    monkeypatch.setattr(studio, 'start', lambda *args, **kw: starts.append((args, kw)))
    page.selectbox[0].set_value(PID).run()
    assert not page.exception and not page.warning and not starts
    assert page.button[0].label == 'Create 3 mockups'
    page.button[0].click().run()
    assert len(starts) == 1 and starts[0][0][1] == PID and starts[0][1]['expected_master'] == MASTER['id']


@pytest.mark.parametrize('width,height,portrait', [(870,620,False), (620,870,True), (0,0,None)])
def test_verified_header_only(monkeypatch, width, height, portrait):
    import struct
    header = b'8BPS\x00\x01' + bytes(8) + struct.pack('>II', height, width) + bytes(4)
    def chunks(chunk_size):
        assert chunk_size == 26
        yield header[:4]
        yield header[4:]
        pytest.fail('Read beyond PSD header')
    closed = []
    response = SimpleNamespace(iter_content=chunks, close=lambda: closed.append(True))
    monkeypatch.setattr(dbx, 'get_psd_file_response', lambda *args: (MASTER, response))
    store = SimpleNamespace(api=dbx, token='fixture')
    if portrait is None:
        with pytest.raises(ValueError):
            studio._portrait(store, MASTER)
    else:
        assert studio._portrait(store, MASTER) is portrait
    assert closed == [True]


def test_three_rooms_before_native_handoff_and_durable_receipts(monkeypatch, store):
    monkeypatch.setattr(studio, 'connect', store)
    monkeypatch.setattr(os_accounts.DEFAULT_STORE, 'get_user', lambda _: ADMIN)
    monkeypatch.setattr(studio, '_master', lambda *_: MASTER)
    saved = {}

    def upload(data, path, **options):
        assert path.startswith('/Fixture/Mockup Studio/Sample/Ads ') and path not in saved
        assert options['strict_conflict'] and not options['autorename']
        saved[path] = dict(id='id:'+str(len(saved)), rev='rev', size=len(data), name=path.split('/')[-1],
                           content_hash=content_hash(data))
        return saved[path]

    def temporary(fid):
        meta = next(m for m in [MASTER, *saved.values()] if m['id']==fid)
        return SimpleNamespace(link='https://dl.dropboxusercontent.com/fixture', metadata=meta)

    client = SimpleNamespace(files_upload=upload, files_get_temporary_link=temporary)
    monkeypatch.setattr(dbx, 'team_space_client', lambda token: client)
    monkeypatch.setattr(dbx, 'get_metadata_if_exists', lambda token, path, **kw: saved.get(path))
    monkeypatch.setattr(dbx, 'ensure_folder_path', lambda *a, **kw: None)
    monkeypatch.setattr('product_upload_services.Dropbox', lambda: SimpleNamespace(
        token='test', context={'root_path':'/Fixture'}, api=dbx))
    seed = uuid4().hex
    token = staff.pair(ADMIN)
    texts = [f'SC_STUDIO_{seed}_{i} test' for i in (1,2,3)]
    monkeypatch.setattr(studio, '_portrait', lambda *_: True)
    monkeypatch.setattr(prompts, 'build', lambda record, mode, key, portrait: texts if portrait else [])
    studio.start(ADMIN, PID, ROW, seed, None, expected_master=MASTER['id'])
    assert studio.current(ADMIN)['portrait'] and not studio.current(ADMIN)['review']
    with pytest.raises(PermissionError):
        studio.tick('unpaired', dict(action='poll'))

    def event(step, action, data=b'', **params):
        return studio.tick(token, dict(id=step['id'], version=step['version'], action=action, **params), data)

    def make(i, kind):
        buf = BytesIO()
        Image.new('RGB', (1024, 1024), (i*50, 3, 5)).save(buf, kind)
        return buf.getvalue()

    step = studio.tick(token, dict(action='poll'))
    for i in range(3):
        before = step
        step = event(step, 'send')
        with pytest.raises(ValueError):
            event(before, 'send')
        with pytest.raises(ValueError):
            event(step, 'plan')
        with pytest.raises(ValueError):
            event(step, 'room', make(i, 'PNG'), marker='wrong')
        if i == 1:
            studio.control(ADMIN, studio.current(ADMIN), 'pause')
            assert not studio.tick(token, dict(action='poll'))
            studio.control(ADMIN, studio.current(ADMIN), 'resume')
            step = studio.tick(token, dict(action='poll'))
            assert step['sent'] and step['rooms']==1
        if i == 2:
            studio.control(ADMIN, studio.current(ADMIN), 'pause')
            studio.attach_room(ADMIN, studio.current(ADMIN), make(i, 'PNG'))
            step = studio.tick(token, dict(action='poll'))
        else:
            step = event(step, 'room', make(i, 'PNG'), marker=step['marker'])
    assert step['rooms']==3 and step['outputs']==0
    plan = event(step, 'plan')
    assert len(plan['rooms'])==3 and plan['first']==0
    assert 'url' not in str(studio.current(ADMIN))
    with pytest.raises(ValueError):
        event(step, 'output', make(1,'JPEG'), slot=1)
    for i in range(3):
        assert event(step, 'plan')['first']==i
        step = event(step, 'output', make(i, 'JPEG'), slot=i)
    assert len(saved)==6 and not step and studio.current(ADMIN)['state']=='complete'
    with store() as conn, conn.cursor() as cur:
        cur.execute('SELECT count(*) AS n FROM product_upload_staff_jobs')
        assert cur.fetchone()['n']==0
        cur.execute("SELECT count(*) AS n FROM app_settings WHERE key LIKE 'design_publish_ad:%%'")
        assert cur.fetchone()['n']==0


def test_missing_room_does_not_unlock_photoshop():
    with pytest.raises(ValueError):
        studio._plan(dict(rooms=[{}, {}]))
    with pytest.raises(ValueError):
        studio.transition(dict(rooms=[{}], outputs=[]), dict(action='output', slot=0))
    with pytest.raises(PermissionError):
        studio.current(dict(role='worker'))


def test_detect_inner_bevel_and_reject_blank():
    cv = pytest.importorskip('cv2')
    import numpy as np
    from scripts.mockup_corners import detect, geometry
    gray = np.full((1024,1024), 192, dtype=np.uint8)
    assert detect(gray, 1.4) is None
    cv.rectangle(gray, (120,220), (904,804), 47, -1)
    cv.rectangle(gray, (157,256), (867,768), 0, -1)
    cv.rectangle(gray, (162,262), (861,761), 22, -1)
    expected = np.array([[162,262],[861,262],[861,761],[162,761]])
    points = detect(gray, 1.4)
    assert points is not None and np.max(abs(points-expected)) < 2
    # A narrow break in the top rail must not force a manual corner review.
    gray[:380, 500:502] = 195
    recovered = detect(gray, 1.4)
    assert recovered is not None and np.max(abs(recovered-expected)) < 2
    assert detect(gray, 1/1.4) is None
    assert not geometry(points[::-1], gray.shape, 1.4)
    assert not geometry(points, gray.shape, 1/1.4)


def test_dark_opening_with_missing_edges_and_narrow_rails(monkeypatch):
    cv = pytest.importorskip('cv2')
    import numpy as np
    from scripts.mockup_corners import detect
    monkeypatch.setattr(cv, 'Canny', lambda gray, *args, **kw: np.zeros_like(gray))
    gray = np.full((1024, 1024), 180, dtype=np.uint8)
    cv.rectangle(gray, (120, 175), (890, 735), 60, -1)
    cv.rectangle(gray, (130, 185), (880, 725), 2, -1)
    expected = np.array([[130, 185], [880, 185], [880, 725], [130, 725]])
    points = detect(gray, 1.4)
    assert points is not None and np.max(abs(points - expected)) < 2
    assert detect(gray, 1/1.4) is None
    gray[gray == 60] = 180
    assert detect(gray, 1.4) is None
