from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import product_upload_package as packages
from product_upload_recovery import import_gallery, BASE_ROLES

@pytest.fixture
def fixture(monkeypatch):
    identity=dict(id='id:psd',rev='psd-r1',content_hash='psd-hash')
    target=dict(id='draft',actor_id='owner',mode='DRAFT',data=dict(source=identity))
    source=dict(id='export',actor_id='owner',mode='LIVE',data=dict(source=identity,mockups_context=dict(design_name='Cahill')))
    rows={'draft':target,'export':source}
    read=Mock(side_effect=lambda key,actor:deepcopy(rows.get(key)))
    provider=SimpleNamespace(metadata_if_present=Mock(return_value=identity.copy()))
    saved=dict(version='version-a',items=[dict(role=r,label=r,metadata=dict(id='id:'+r,rev='r1',content_hash=r,size=100)) for r in BASE_ROLES])
    monkeypatch.setattr(packages,'package',Mock(return_value=saved))
    monkeypatch.setattr(packages,'verify_folder',Mock())
    monkeypatch.setattr(packages,'verified',Mock())
    return SimpleNamespace(rows=rows,read=read,provider=provider,saved=saved,run=lambda **kwargs:import_gallery(read,provider,'owner','draft','export','Cahill',**kwargs))

def test_import_read_only_exact_and_idempotent(fixture):
    f=fixture; before=deepcopy(f.rows); result=f.run(); repeated=f.run(previous=result)
    assert result==repeated and f.rows==before
    assert len(result['items'])==5 and not result['generated'] and not result['saved']
    assert all('id=export' in x['original'] and 'version=version-a' in x['original'] for x in result['items'])
    assert all(c.args[1]=='owner' for c in f.read.call_args_list)
    assert packages.verified.call_count==10

@pytest.mark.parametrize('change',['missing','owner','live','linked','saved','psd','name','roles','duplicate'])
def test_refusals(fixture,change):
    f=fixture
    if change=='missing':del f.rows['export']
    elif change=='owner':f.rows['export']['actor_id']='other'
    elif change=='live':f.rows['draft']['mode']='LIVE'
    elif change=='linked':f.rows['draft']['data']['product_gid']='existing'
    elif change=='saved':f.rows['draft']['data']['mockups_exported']=True
    elif change=='psd':f.rows['export']['data']['source']={**f.rows['export']['data']['source'],'rev':'other'}
    elif change=='name':f.rows['export']['data']['mockups_context']['design_name']='other'
    elif change=='roles':f.saved['items'].pop()
    elif change=='duplicate':f.saved['items'][1]['metadata']['id']=f.saved['items'][0]['metadata']['id']
    with pytest.raises(ValueError):f.run()

@pytest.mark.parametrize('checker',['package','verify_folder','verified'])
def test_existing_package_guards_propagate(fixture,checker):
    getattr(packages,checker).side_effect=ValueError('changed or missing')
    with pytest.raises(ValueError):fixture.run()

def test_psd_changes_during_import(fixture):
    f=fixture; f.provider.metadata_if_present.side_effect=[f.rows['draft']['data']['source'],{'id':'changed'}]
    with pytest.raises(ValueError,match='during'):f.run()

def test_draft_changes_during_import(fixture):
    f=fixture
    def change(*args):f.rows['draft']['mode']='LIVE'
    packages.verify_folder.side_effect=change
    with pytest.raises(ValueError,match='Workflow changed'):f.run()

def test_different_existing_gallery_refused(fixture):
    old=fixture.run();old['export']='other'
    with pytest.raises(ValueError):fixture.run(previous=old)
