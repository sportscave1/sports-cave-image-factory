import hashlib
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import pytest
from PIL import Image
import image_factory as factory
from product_upload_recovery import materialize, validate_materialized, BASE_ROLES

@pytest.fixture
def recovery(tmp_path):
    b=BytesIO();Image.new('RGB',(4,4)).save(b,format='WEBP');raw=b.getvalue()
    digest=hashlib.sha256(hashlib.sha256(raw).digest()).hexdigest()
    gallery=dict(target='draft',export='export',version='v1',name='Cahill',source={'id':'id:psd','rev':'r1','content_hash':'psd'},items=[dict(role=r,label=r,metadata=dict(id='id:'+r,rev='1',size=len(raw),content_hash=digest)) for r in BASE_ROLES])
    return gallery,raw,tmp_path

def load(f,**overrides):
    g,raw,root=f
    args=dict(gallery=g,choice={'id':'category','sport':'Football'},actor='actor',fetch=lambda m:raw,revalidate=lambda:deepcopy(g),root=root,finalize=lambda r:r)
    args.update(overrides);return materialize(**args)

def test_five_base_then_eight_slot_attachment_contract(recovery):
    result=load(recovery); validate_materialized(result)
    manifest=factory.build_product_image_manifest(result['assets'])
    assert factory.product_image_readiness(manifest)['ready_count']==5
    assert not factory.product_image_readiness(manifest)['complete']
    # Existing lifestyle asset keys feed the same production manifest, no generator.
    for spec in factory.PRODUCT_IMAGE_SLOT_SPECS:
        if spec['slot_id'] in ('man-cave','office','living-room'):
            path=Path(result['run_dir'])/(spec['slot_id']+'.webp');path.write_bytes(recovery[1])
            result['assets'].append(factory.build_asset_record(key=spec['asset_key'],label=spec['display_label'],webp_path=path,asset_group='lifestyle',prompt_filename=spec['prompt_filename']))
    manifest=factory.build_product_image_manifest(result['assets'])
    factory.require_complete_product_image_manifest(manifest)
    assert factory.product_image_readiness(manifest)['ready_count']==8
    validate_materialized(result)
    assert result['recovery_provenance']['export']=='export'
    assert 'product_upload_save_receipt' not in result

@pytest.mark.parametrize('failure',['bytes','source','finalizer'])
def test_failed_import_cleans_only_new_run(recovery,failure):
    sentinel=recovery[2]/'keep';sentinel.write_text('untouched')
    args={}
    if failure=='bytes':args['fetch']=lambda m:b'wrong'
    elif failure=='source':args['revalidate']=lambda:dict(recovery[0],version='changed')
    else:
        def fail(r):raise ValueError('finalizer failed')
        args['finalize']=fail
    with pytest.raises(ValueError):load(recovery,**args)
    assert list(recovery[2].iterdir())==[sentinel]

@pytest.mark.parametrize('change',['bytes','reference','draft'])
def test_changed_recovered_result_refused(recovery,change):
    result=load(recovery)
    if change=='bytes':Path(result['assets'][0]['webp_path']).write_bytes(b'changed')
    elif change=='reference':result['assets'][0]['webp_path']=result['assets'][1]['webp_path']
    else:result['_product_upload_intake']='other'
    with pytest.raises(ValueError):validate_materialized(result)

@pytest.mark.parametrize('change',['live','actor','linked','psd'])
def test_target_save_guard(recovery,change):
    from product_upload_recovery import validate_target
    result=load(recovery)
    row=dict(id='draft',actor_id='actor',mode='DRAFT',data=dict(source={'id':'id:psd','rev':'r1','content_hash':'psd'}))
    validate_target(result,row,'actor')
    if change=='live':row['mode']='LIVE'
    elif change=='actor':row['actor_id']='other'
    elif change=='linked':row['data']['product_gid']='product'
    else:row['data']['source']['content_hash']='changed'
    with pytest.raises(ValueError):validate_target(result,row,'actor')

def test_save_all_refuses_changed_base_before_provider_access(recovery):
    from product_upload_export import transfer
    result=load(recovery)
    Path(result['assets'][0]['webp_path']).write_bytes(b'changed')
    with pytest.raises(ValueError):transfer(None,result,[],None,None,None,None,None,None)

def test_real_attachment_processing_and_save_manifest_offline(recovery,monkeypatch):
    import socket
    def deny(*args,**kwargs):raise AssertionError('Network forbidden in isolated test')
    monkeypatch.setattr(socket.socket,'connect',deny)
    import app
    monkeypatch.setattr(app,'record_activity_log',lambda *a,**k:None)
    monkeypatch.setattr(factory,'generate_product_images',deny)
    result=load(recovery,finalize=app.normalize_generation_result)
    from product_upload_lifestyle import FILENAMES
    for filename in FILENAMES:
        prompt=Path(result['run_dir'])/filename;prompt.write_text('Offline attachment slot')
        result=app.save_uploaded_lifestyle_result(result,prompt,BytesIO(recovery[1]))
    validate_materialized(result)
    assert result['product_image_readiness']['complete']
    manifest=app._mockup_dropbox_manifest(result,(app.ASSET_CATEGORY_CORE,app.ASSET_CATEGORY_PRODUCT,app.ASSET_CATEGORY_SOCIAL))
    webp=[x for x in manifest if x['archive_name'].startswith('WEBP/')]
    assert len(webp)==8 and all(Path(x['path']).is_file() for x in webp)
    assert result['recovery_provenance']['export']=='export'
    assert 'product_upload_save_receipt' not in result
    # Real transfer worker with in-memory provider/checkpoint boundaries only.
    from types import SimpleNamespace
    from unittest.mock import Mock
    import product_upload_mockups as saves
    from product_upload_export import transfer
    from tests.fixtures.product_upload_outputs_provider import Outputs
    api=Outputs(); provider=SimpleNamespace(api=api,token='offline')
    checkpoint={}
    def isolated_save(connect,actor,value,entries,provider,parent,folder,conflict,perform,**kwargs):
        target=parent+'/'+folder
        receipt=perform(target,deepcopy(checkpoint),lambda **values:checkpoint.update(values))
        receipt['webp_folder']={'path':target+'/WEBP','id':'id:offline-folder'}
        return receipt
    monkeypatch.setattr(saves,'save',isolated_save)
    bind=Mock();monkeypatch.setattr(saves,'bind_export',bind)
    receipt=transfer(provider,result,manifest,api.root,api.base+'/Baseball','Recovered offline',None,'actor',lambda *a:None)
    assert len(receipt['successes'])==8 and not receipt['failures']
    uploaded=len([x for x in api.calls if x[0]=='upload']);assert uploaded==8
    transfer(provider,result,manifest,api.root,api.base+'/Baseball','Recovered offline',None,'actor',lambda *a:None)
    assert len([x for x in api.calls if x[0]=='upload'])==uploaded
    assert bind.call_count==2
