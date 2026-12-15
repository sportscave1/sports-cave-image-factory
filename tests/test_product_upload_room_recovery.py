import hashlib
import json
from copy import deepcopy
from io import BytesIO
from unittest.mock import Mock

import pytest
from PIL import Image

from tests.test_product_upload_room_stages import database, env, setup_staged, ADMIN
from scripts.product_room_host import process, digest


@pytest.mark.parametrize('index,failure', [(0, 'refusal'), (1, 'fault'), (2, 'refusal')])
def test_real_queue_recovery(env, monkeypatch, index, failure):
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch)
    store, _, provider = env
    stages = result['room_stages']['stages']
    original = deepcopy(provider.files)
    def tick(i, **event):
        return queue.tick(token, dict(id=job, state='submitted', room_stage=dict(
            id=stages[i]['id'], index=i, **event)))['job']['room_stage']
    for i in range(index):
        assert tick(i, complete=True, image=True)['index'] == i+1
    failed = dict(failure=failure, image=False, complete=False)
    request = tick(index, **failed)['room_ticket']
    assert request['scene']['Selected camera angle'].startswith(('Front-on','Camera 20 degrees LEFT','Camera 20 degrees RIGHT')[index])
    assert request['scene']['Selected room'] == ('Whiskey lounge / gentleman’s retreat','Executive office','Minimal bedroom')[index]
    assert request['stage'] == stages[index]['id'] and request['job'] == job
    assert tick(index, complete=True, image=True)['room_ticket'] == request
    source = provider.files[request['psd']['id']]
    source['rev'] = 'different'
    changed = tick(index, **failed)
    assert changed['hold'] and 'room_ticket' not in changed
    source['rev'] = request['psd']['rev']
    webp = BytesIO()
    Image.new('RGB', (1024,1024), 'teal').save(webp, 'WEBP', lossless=True)
    data = webp.getvalue()
    sha = hashlib.sha256(hashlib.sha256(data).digest()).hexdigest()
    receipt = dict(ticket=request, content_hash=sha, qa=True, plate='b'*64)
    assert tick(index, receipt=receipt, **failed)['hold']
    path = request['folder']+'/'+request['filename']
    meta = dict(id='id:recovered', rev='123', name=request['filename'], path_display=path,
                content_hash=sha, size=len(data))
    provider.files[path] = meta
    provider.api.get_psd_file_response.return_value = meta, Mock(iter_content=lambda **kw: [data])
    for change in (dict(stage=stages[(index+1)%3]['id']),dict(job='wrong'),dict(psd={}),dict(nonce='wrong')):
        assert tick(index, receipt=dict(receipt,ticket=dict(request,**change)), **failed)['hold']
    assert tick(index, receipt=dict(receipt,qa=False), **failed)['hold']
    status = tick(index, receipt=receipt, **failed)
    assert status['index'] == index+1 and status['recovered'] == [request['stage']]
    assert tick(index, receipt=receipt, **failed)['index'] == index+1
    mapping = store.read(key,ADMIN['id'])['data']['staff_mapping']
    assert len(mapping['room_stages']['completed']) == index+1
    assert all(provider.files[k] == v for k,v in original.items())
    if index == 0:
        assert status['hold'] and tick(1,complete=True,image=True)['hold']
    else:
        if index == 1:
            status = tick(2,complete=True,image=True)
        prompt = status['recovery_finish']
        assert request['filename'] in prompt and sha in prompt
        assert prompt.split('STEP 4 —')[-1] == stages[3]['prompt'].split('STEP 4 —')[-1]
        meta['rev'] = 'changed'
        assert tick(3, submitted=True)['hold']
    verify.assert_not_called()


def test_native_fail_closed_and_no_duplicate_placement(tmp_path):
    from tests.test_product_upload_intake import psd
    root = tmp_path/('a'*32)
    root.mkdir()
    source = root/'source.psd'
    source.write_bytes(psd())
    ticket = dict(nonce=root.name,index=1,role='office',filename='office.webp',
                  psd=dict(content_hash=digest(source,True)),job='clean',stage='fixture',folder='/Fixture/WEBP')
    def fake(source, plate, native, render):
        Image.new('RGB',(1536,1536),'teal').save(native)
    placed = Mock(side_effect=fake)
    def run():
        return process(ticket,tmp_path,None,placement=placed)
    assert run() is None
    Image.new('RGB',(1536,1536),'black').save(root/'empty.png')
    approval = dict(ticket=ticket,plate=digest(root/'empty.png'),authorized=True,
                    content_permitted=True,use_permitted=True,processor_idle=True,
                    empty_black_frame=True,scene_angle_and_standard_export_verified=True)
    for field in ('authorized','content_permitted','use_permitted','empty_black_frame','processor_idle'):
        (root/'approval.json').write_text(json.dumps(dict(approval, **{field:False})))
        assert run() is None
    (root/'approval.json').write_text(json.dumps(approval))
    source.write_bytes(b'wrong')
    assert run() is None
    placed.assert_not_called()
    source.write_bytes(psd())
    assert run() is None
    receipt = json.loads((root/'placement/result.json').read_text())
    from scripts.review_product_room import deliver
    target = tmp_path/'Fixture'/'WEBP'
    target.mkdir(parents=True)
    (target/'black-frame.webp').write_bytes(b'hero')
    deliver(root,ticket,tmp_path)
    deliver(root,ticket,tmp_path)
    assert (target/'black-frame.webp').read_bytes() == b'hero'
    (target/'office.webp').write_bytes(b'conflict')
    with pytest.raises(ValueError,match='differs'):
        deliver(root,ticket,tmp_path)
    assert (target/'office.webp').read_bytes() == b'conflict'
    assert run() == run() == dict(receipt,qa=True)
    placed.assert_called_once()
    assert source.read_bytes() == psd()


def test_real_glass_detection_and_processor_fence(tmp_path, monkeypatch):
    pytest.importorskip('cv2')
    import sys
    from PIL import ImageDraw
    from scripts import mockup_corners
    from scripts.product_room_host import place, processor
    from tests.test_product_upload_intake import psd
    monkeypatch.setitem(sys.modules,'mockup_corners',mockup_corners)
    monkeypatch.setattr('pathlib.Path.home',classmethod(lambda cls:tmp_path))
    source = tmp_path/'input.psd'
    source.write_bytes(psd().replace((200).to_bytes(4,'big'), (140).to_bytes(4,'big')))
    room = Image.new('RGB',(1024,1024),'white')
    plate = tmp_path/'plate.png'
    room.save(plate)
    render = Mock()
    with pytest.raises(ValueError,match='geometry'):
        place(source,plate,None,render)
    draw = ImageDraw.Draw(room)
    for box,level in [((120,220,904,804),47),((157,256,867,768),0),((162,262,861,761),22)]:
        draw.rectangle(box,fill=(level,)*3)
    room.save(plate)
    with processor(tmp_path/'Documents'/'SportsCavePrintJobs'):
        with pytest.raises(FileExistsError):
            place(source,plate,None,render)
    render.assert_not_called()
    place(source,plate,None,render)
    render.assert_called_once()
    assert abs(render.call_args.args[3][0][0] - 162) < 2


def test_native_entrypoint_isolated_review_without_photoshop(tmp_path):
    import shutil
    import struct
    import subprocess
    import sys
    from scripts import mockup_host
    host = tmp_path/'MockupStudio'
    host.mkdir()
    for filename in ('mockup_host.py','product_room_host.py'):
        shutil.copyfile(mockup_host.HERE/filename,host/filename)
    ticket = dict(nonce='a'*32,index=2,role='living-room',filename='living-room.webp',
                  job='fixture',stage='synthetic',psd={'content_hash':'e'*64})
    body = json.dumps(dict(product_room=ticket)).encode()
    proc = subprocess.run([sys.executable,'-B',str(host/'mockup_host.py'),mockup_host.ORIGIN],
                          input=struct.pack('<I',len(body))+body, capture_output=True,check=True,timeout=15)
    assert json.loads(proc.stdout[4:]) == dict(type='product_room',receipt=None)
    directory = tmp_path/'ProductUploadRooms'/ticket['nonce']
    assert json.loads((directory/'request.json').read_text()) == ticket
    assert not (directory/'placement').exists()


def test_empty_only_continuation(env, monkeypatch):
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch)
    store, _, provider = env
    stages = result['room_stages']['stages']
    def tick(i, **event):
        return queue.tick(token, dict(id=job, state='submitted', room_stage=dict(
            id=stages[i]['id'], index=i, plate_client=1, **event)))['job']['room_stage']
    for i,color in enumerate(['red','green','blue']):
        failed = dict(failure='plate_only' if i else 'refusal', image=False, complete=False)
        status = tick(i, **failed)
        request = status['room_ticket']
        assert status['hold'] and request['index']==i and status['source_path'].endswith('.psd')
        assert tick(i,complete=True,image=True)['hold']
        buf=BytesIO()
        Image.new('RGB',(1024,1024),color).save(buf,'WEBP',lossless=True)
        data=buf.getvalue()
        sha=hashlib.sha256(hashlib.sha256(data).digest()).hexdigest()
        path=request['folder']+'/'+request['filename']
        meta=dict(id='id:'+color,rev='123',name=request['filename'],path_display=path,
                  content_hash=sha,size=len(data))
        provider.files[path]=meta
        provider.api.get_psd_file_response.return_value=meta,Mock(iter_content=lambda **kw:[data])
        receipt=dict(ticket=request,qa=True,empty_frame=True,content_hash=sha,plate=str(i)*64)
        status=tick(i,receipt=receipt,**failed)
        assert status['index']==i+1
        if i<2:
            assert status['hold'] and tick(i,receipt=receipt,**failed)['hold']
    assert len(status['recovered'])==3 and 'STEP 2 — Convert' not in status['recovery_finish']
    verify.assert_not_called()
