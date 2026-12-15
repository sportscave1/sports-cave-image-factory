import base64
import json
import struct
from io import BytesIO

import pytest
from PIL import Image
from scripts import automatic_product_room as auto


def test_authorized_source_and_no_repeat(tmp_path, monkeypatch):
    sync = tmp_path/'sync'
    team = sync/'Sportscave Team Folder'
    folder = team/'04_OUTPUT/product-images/test/WEBP'
    folder.mkdir(parents=True)
    source = team/'test.psd'
    source.write_bytes(b'8BPS\x00\x01'+bytes(8)+struct.pack('>IIHH',100,140,8,3))
    sha = auto.digest(source,True)
    name = 'test.webp'
    ticket = dict(nonce='a'*32,index=0,role='man-cave',filename=name,
                  folder='/'+folder.relative_to(sync).as_posix(),psd={'content_hash':sha})
    plan = dict(ticket=ticket,path='/Sportscave Team Folder/test.psd')
    config = tmp_path/'authorized.json'
    config.write_text(json.dumps(dict(sync=str(sync),sources=[])))
    assert auto.run(plan,tmp_path,None)['state']=='permission'
    config.write_text(json.dumps(dict(sync=str(sync),sources=[sha])))
    assert auto.run(plan,tmp_path,None)['width']==140
    with pytest.raises(ValueError):
        auto.run(dict(plan,path='/Sportscave Team Folder/../other.psd'),tmp_path,None)
    buf=BytesIO()
    Image.new('RGB',(1024,1024),'black').save(buf,'PNG')
    plan['bytes']=base64.b64encode(buf.getvalue()).decode()
    calls=[]
    def fake(master,plate,output,render):
        output.parent.mkdir()
        calls.append(plate)
        Image.new('RGB',(1024,1024),'blue').save(output,'JPEG')
    monkeypatch.setattr(auto,'place',fake)
    monkeypatch.setattr(auto.Path,'home',lambda:tmp_path)
    saved=auto.run(plan,tmp_path,lambda:None)
    assert saved['receipt']['content_hash']==auto.digest(folder/name,True)
    assert auto.run(plan,tmp_path,None)==saved and len(calls)==1
    (folder/name).write_bytes(b'changed')
    with pytest.raises(ValueError):
        auto.run(plan,tmp_path,None)
    assert (folder/name).read_bytes()==b'changed'
    with pytest.raises(ValueError):
        auto.run(dict(plan,receipt_only=True),tmp_path,None)


def test_thin_rail_needs_four_supported_edges():
    pytest.importorskip('cv2')
    import numpy as np
    from scripts import mockup_corners
    from scripts.empty_frame_geometry import thin_frame
    pane=np.full((1254,1254),140,dtype=np.uint8)
    pane[233:765,194:1056]=5
    assert thin_frame(pane,1.414,mockup_corners) is None
    pane[225:774,186:1065]=44
    pane[233:765,194:1056]=5
    fit=thin_frame(pane,1.414,mockup_corners)
    np.testing.assert_allclose(fit,[[194,233],[1055,233],[1055,764],[194,764]],atol=1)
    pane[225:233,:]=140
    assert thin_frame(pane,1.414,mockup_corners) is None


def test_room_scale_pane_in_wide_view():
    pytest.importorskip('cv2')
    import numpy as np
    from scripts import mockup_corners
    from scripts.empty_frame_geometry import locate
    room=np.full((1254,1254),155,dtype=np.uint8)
    room[282:594,405:845]=44
    room[290:586,413:837]=4
    fit=locate(room,1.414,mockup_corners)
    np.testing.assert_allclose(fit,[[413,290],[836,290],[836,585],[413,585]],atol=3)
    assert locate(np.full_like(room,155),1.414,mockup_corners) is None


def test_owner_queue_approval_is_scoped_to_complete_tickets(tmp_path):
    team = tmp_path/'Sportscave Team Folder'
    folder = team/'04_OUTPUT/product-images/test/WEBP'
    folder.mkdir(parents=True)
    source = team/'fresh.psd'
    source.write_bytes(b'8BPS\x00\x01'+bytes(8)+struct.pack('>IIHH',100,140,8,3))
    psd = dict(id='id:test_1',rev='abcd1234',content_hash=auto.digest(source,True))
    job = '12345678-aaaa-bbbb-cccc-123456789abc'
    ticket = dict(nonce='a'*32,index=0,role='man-cave',filename='test.webp',
                  folder='/'+folder.relative_to(tmp_path).as_posix(),psd=psd,
                  package='d'*64,stage='c'*64,failure='refusal',job=job,
                  scene={'Selected room':'Garage','Selected camera angle':'Front'})
    plan = dict(ticket=ticket,path='/Sportscave Team Folder/fresh.psd')
    config = tmp_path/'authorized.json'
    policy = dict(sync=str(tmp_path),sources=[],approve_queued_product_mockups=True)
    config.write_text(json.dumps(dict(policy,excluded_upload_jobs=[job],sources=[psd['content_hash']])))
    assert auto.run(plan,tmp_path,None)['state']=='permission'
    assert not (tmp_path/ticket['nonce']).exists()
    config.write_text(json.dumps(policy))
    for field in ('job','stage','package','scene','failure'):
        partial = ticket.copy()
        del partial[field]
        assert auto.run(dict(plan,ticket=partial),tmp_path,None)['state']=='permission'
    for field in ('id','rev'):
        partial = psd.copy()
        del partial[field]
        assert auto.run(dict(plan,ticket=dict(ticket,psd=partial)),tmp_path,None)['state']=='permission'
    assert auto.run(plan,tmp_path,None)==dict(state='ready',width=140,height=100)
    for i,role in enumerate(('office','living-room'),1):
        follow = dict(ticket,nonce=str(i)*32,index=i,role=role,failure='plate_only')
        assert auto.run(dict(plan,ticket=follow),tmp_path,None)['state']=='ready'
    source.write_bytes(source.read_bytes()+b'new revision')
    revised = dict(ticket,nonce='e'*32,failure='fault')
    with pytest.raises(ValueError,match='Changed source'):
        auto.run(dict(plan,ticket=revised),tmp_path,None)
    revised = dict(revised,nonce='f'*32,psd=dict(psd,rev='abcd1235',content_hash=auto.digest(source,True)))
    assert auto.run(dict(plan,ticket=revised),tmp_path,None)['state']=='ready'


def test_blank_frame_with_small_colour_shift_is_not_placed(tmp_path):
    pytest.importorskip('cv2')
    master, plate, output = [tmp_path/name for name in ('reference.png','plate.png','output.png')]
    image = Image.new('RGB',(140,100),'black')
    image.paste('yellow',(70,20,125,95))
    image.save(master)
    blank = Image.new('RGB',(400,400),'black')
    blank.save(plate)
    corners = [[100,120],[239,120],[239,219],[100,219]]
    shifted = Image.new('RGB',(400,400),(14,9,17))
    shifted.paste('white',(103,121,106,128))
    shifted.save(output)
    with pytest.raises(ValueError,match='Missing visible artwork'):
        auto.verify_placement(master,plate,output,corners)
    shifted.paste(image,(100,120))
    shifted.save(output)
    auto.verify_placement(master,plate,output,corners)


@pytest.mark.parametrize('scale',[.75,1.,1.5])
def test_inner_edges_preserve_the_full_print_on_a_receding_wall(scale):
    cv = pytest.importorskip('cv2')
    import numpy as np
    from scripts.empty_frame_geometry import inner_opening
    wall = np.full((int(850*scale),int(990*scale)),135,dtype=np.uint8)
    outer = np.rint(np.array([[90,100],[875,154],[876,663],[90,730]])*scale).astype('int32')
    inner = np.rint(np.array([[119,131],[852,178],[852,638],[119,699]])*scale).astype('int32')
    cv.fillConvexPoly(wall,outer,32)
    cv.fillConvexPoly(wall,inner,4)
    cv.line(wall,tuple(inner[0]),tuple(inner[1]),18,1)
    # A short reflection inside the pane is not a rail.
    cv.line(wall,tuple(inner[0]+[15,18]),tuple(inner[0]+[185,31]),150,4)
    refined = inner_opening(wall,outer)
    np.testing.assert_allclose(refined,inner,atol=2.5)
    np.testing.assert_allclose(inner_opening(wall,inner),inner,atol=.1)


def test_inner_fit_keeps_supported_edges_and_rejects_isolated_glints():
    cv = pytest.importorskip('cv2')
    import numpy as np
    from scripts.empty_frame_geometry import inner_opening
    wall = np.full((800,1100),100,dtype=np.uint8)
    wall[120:680,140:960]=33
    wall[148:652,168:932]=5
    wall[163:167,330:500]=155
    q = np.array([[140,148],[959,148],[959,679],[140,679]],float)
    np.testing.assert_allclose(inner_opening(wall,q),[[168,148],[931,148],[931,651],[168,651]],atol=2)
    np.testing.assert_array_equal(inner_opening(np.zeros_like(wall),q),q)
