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
        calls.append(plate)
        Image.new('RGB',(1024,1024),'blue').save(output,'JPEG')
    monkeypatch.setattr(auto,'place',fake)
    monkeypatch.setattr(auto.Path,'home',lambda:tmp_path)
    saved=auto.run(plan,tmp_path,None)
    assert saved['receipt']['content_hash']==auto.digest(folder/name,True)
    assert auto.run(plan,tmp_path,None)==saved and len(calls)==1
    (folder/name).write_bytes(b'changed')
    with pytest.raises(ValueError):
        auto.run(plan,tmp_path,None)
    assert (folder/name).read_bytes()==b'changed'
