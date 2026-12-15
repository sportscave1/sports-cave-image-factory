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
        render()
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
