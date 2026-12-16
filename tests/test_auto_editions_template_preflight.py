import json
from copy import deepcopy
from unittest.mock import Mock, patch
import pytest
from PIL import Image
from auto_editions_preflight import validate, verify_resize
from tests.test_auto_editions_onboarding import inspection


def test_photoshop_registration_uses_newest_installed_version_before_dispatch():
    from scripts.photoshop_dispatch import select_photoshop_registration, PhotoshopActivationUnavailable
    entries = [('Photoshop.Application.200', 'C:/Adobe/2026/Photoshop.exe /Automation'),
               ('Photoshop.Application.210', '"C:/Adobe/2027/Photoshop.exe" /Automation'),
               ('Photoshop.Application.999', 'C:/Removed/Photoshop.exe /Automation'),
               ('Photoshop.Application', 'C:/Adobe/2026/Photoshop.exe /Automation')]
    present = lambda path: 'Removed' not in path
    assert select_photoshop_registration(entries, present) == 'Photoshop.Application.210'
    assert select_photoshop_registration(entries[:1], present) == 'Photoshop.Application.200'
    with pytest.raises(PhotoshopActivationUnavailable):
        select_photoshop_registration(entries, lambda path: False)
    with pytest.raises(PhotoshopActivationUnavailable):
        select_photoshop_registration([('Photoshop.Application.210','C:/Adobe/other.exe')], lambda path: True)


def test_preflight_cleanup_cannot_release_a_later_uncertain_rpc(tmp_path):
    from scripts.prepare_auto_editions import native_dispatch,native_cleanup_uncertain
    (tmp_path/'photoshop-dispatch.json').write_text('{"started":true}')
    (tmp_path/'native-status.json').write_text('{"completed":true,"owned_document_closed":true}')
    def interrupted(script):
        assert not (tmp_path/'native-status.json').exists()
        raise RuntimeError('RPC disconnected after preflight')
    with pytest.raises(RuntimeError):native_dispatch(interrupted,'script',tmp_path)
    assert native_cleanup_uncertain(tmp_path)
    assert (tmp_path/'preflight-native-status.json').exists()


def test_busy_method_lookup_retries_without_invoking_a_script(monkeypatch):
    from scripts import photoshop_dispatch as dispatch

    attempts = Mock(side_effect=[-2147418111, -2147417846, 0])
    wait = Mock()
    monkeypatch.setattr(dispatch.time, 'sleep', wait)
    dispatch.resolve_script_method(attempts)
    assert attempts.call_count == 3
    assert wait.call_count == 2

    attempts = Mock(return_value=-2147352570)
    with pytest.raises(dispatch.PhotoshopMethodUnavailable, match='80020006'):
        dispatch.resolve_script_method(attempts)
    attempts.assert_called_once()


def test_photoshop_activation_retries_only_server_execution_failure(monkeypatch):
    from scripts import photoshop_dispatch as dispatch

    error = OSError('Server execution failed')
    error.winerror = -2146959355
    wait = Mock()
    monkeypatch.setattr(dispatch.time, 'sleep', wait)

    create = Mock(side_effect=[error, None])
    dispatch.activate_photoshop(create)
    assert create.call_count == 2

    wait.reset_mock()
    create = Mock(side_effect=error)
    with pytest.raises(dispatch.PhotoshopActivationUnavailable, match='0x80080005'):
        dispatch.activate_photoshop(create)
    assert create.call_count == 3
    assert [call.args for call in wait.call_args_list] == [(1,), (2,)]

    create = Mock(side_effect=OSError('Unrelated failure'))
    with pytest.raises(OSError, match='Unrelated failure'):
        dispatch.activate_photoshop(create)
    create.assert_called_once()


@pytest.mark.parametrize("prior_close", [None, True, False])
@pytest.mark.parametrize("activation_failure", [True, False])
def test_pre_dispatch_failure_preserves_prior_cleanup_evidence(tmp_path, prior_close, activation_failure):
    from scripts.photoshop_dispatch import PhotoshopActivationUnavailable, PhotoshopMethodUnavailable
    from scripts.prepare_auto_editions import native_cleanup_uncertain, native_dispatch

    (tmp_path/'photoshop-dispatch.json').write_text('{"started":true}')
    if prior_close is not None:
        (tmp_path/'native-status.json').write_text(json.dumps({"owned_document_closed": prior_close}))
    error = PhotoshopActivationUnavailable() if activation_failure else PhotoshopMethodUnavailable(0x80010001)
    failed_dispatch = Mock(side_effect=error)
    with pytest.raises(type(error)):
        native_dispatch(failed_dispatch, 'script', tmp_path)
    assert native_cleanup_uncertain(tmp_path) is (prior_close is False)


def test_invalid_source_identity_stops_before_native_processing(tmp_path):
    from scripts.prepare_auto_editions import prepare
    with patch('scripts.photoshop_dispatch.run') as native_run:
        with pytest.raises(ValueError,match='permanent ID'):
            prepare(tmp_path/'source.psd',tmp_path/'output',dict(product_gid='gid://shopify/Product/1',
                file_id='id:local-fixture',revision='not-a-dropbox-revision',content_hash='a'*64),
                number_layer='n',plaque_layer='p',total=100,reference_number=1)
        native_run.assert_not_called()
    assert not (tmp_path/'output').exists()


def native(tmp_path):
    data=inspection()
    data['layers'].append(dict(layer_id=46,path=[dict(name='Artwork')],kind='raster',
        visible=True,bounds_px=[0,0,2835,2004]))
    Image.new('RGB',(2835,2004),(31,72,111)).save(tmp_path/'preflight-original.png')
    Image.new('RGB',(2835,2004),(31,72,111)).save(tmp_path/'preflight-artwork.png')
    return dict(inspection=data,resize_background={'layer_id':46,'name':'Artwork'})


def check(tmp_path,report):
    return validate(tmp_path,report,{},100,'001 / 100','limited-edition-plaque',4)


def test_opaque_artwork_keeps_the_exact_pinned_background(tmp_path):
    report=native(tmp_path)
    assert check(tmp_path,report)==report['resize_background']


def test_integrated_full_canvas_plaque_uses_its_own_opaque_pixels(tmp_path):
    report=native(tmp_path)
    report['inspection']['layers'].pop()
    backing=report['inspection']['layers'][-1]
    backing.update(layer_id=46,bounds_px=[0,0,2835,2004])
    report['resize_background']['name']='limited-edition-plaque'
    assert check(tmp_path,report)==report['resize_background']
    Image.new('RGBA',(2835,2004),(31,72,111,222)).save(tmp_path/'preflight-artwork.png')
    assert check(tmp_path,report) is None


@pytest.mark.parametrize('fault',['wrong_id','wrong_name','number','higher_layer'])
def test_resize_candidate_cannot_select_an_unverified_or_editable_layer(tmp_path,fault):
    report=native(tmp_path)
    if fault=='wrong_id':report['resize_background']['layer_id']=99
    elif fault=='wrong_name':report['resize_background']['name']='Another artwork'
    elif fault=='number':report['inspection']['layers'][-1]['kind']='text'
    else:report['inspection']['layers'].append(dict(layer_id=47,path=[dict(name='Lower artwork')],kind='raster',visible=True))
    with pytest.raises(ValueError,match='exact visible bottom'):check(tmp_path,report)


def test_opaque_composite_resizes_without_promoting_partial_layer(tmp_path):
    report=native(tmp_path)
    candidate=Image.new('RGBA',(2835,2004),(31,72,111,255))
    candidate.putpixel((0,0),(0,0,0,0))
    candidate.save(tmp_path/'preflight-artwork.png')
    assert check(tmp_path,report) is None


@pytest.mark.parametrize('fault',['source_alpha','duplicate','nested','font','wrong_total'])
def test_preflight_rejects_incompatible_template_before_number_exports(tmp_path,fault):
    report=native(tmp_path)
    if fault.endswith('_alpha'):
        Image.new('RGBA',(2835,2004),(31,72,111,222)).save(tmp_path/'preflight-original.png')
    elif fault=='duplicate':report['inspection']['layers'].append(deepcopy(report['inspection']['layers'][0]))
    elif fault=='nested':report['inspection']['layers'][0]['path'].append({'name':'nested'})
    elif fault=='font':report['inspection']['layers'][0]['fonts'][0]['installed']=False
    else:report['inspection']['layers'][0]['text']='001 / 200'
    with pytest.raises(ValueError):check(tmp_path,report)



def test_resize_corner_rounding_preserves_rgb_samples_and_icc(tmp_path):
    from auto_editions_preflight import normalize_resize_corners
    Image.new('RGB', (7, 5)).save(tmp_path / 'preflight-original.png')
    path = tmp_path / 'master.png'
    with Image.new('RGBA', (14, 10), (31, 72, 111, 255)) as src:
        src.putpixel((0, 9), (10, 80, 140, 254))
        src.putpixel((1, 9), (15, 85, 145, 254))
        src.save(path, icc_profile=b'fixture profile')
        expected = src.convert('RGB').tobytes()
    assert normalize_resize_corners(tmp_path, [path.name], (14, 10)) == {path.name: 2}
    with Image.open(path) as saved:
        assert saved.mode == 'RGB'
        assert saved.tobytes() == expected
        assert saved.info['icc_profile'] == b'fixture profile'


@pytest.mark.parametrize('pixel,alpha', [((0, 9), 253), ((4, 5), 254), ((4, 9), 254)])
def test_resize_corner_rounding_rejects_other_transparency(tmp_path, pixel, alpha):
    from auto_editions_preflight import normalize_resize_corners, NonOpaqueArtwork
    Image.new('RGB', (7, 5)).save(tmp_path / 'preflight-original.png')
    path = tmp_path / 'master.png'
    with Image.new('RGBA', (14, 10), (31, 72, 111, 255)) as src:
        src.putpixel(pixel, (10, 80, 140, alpha))
        src.save(path)
    before = path.read_bytes()
    with pytest.raises(NonOpaqueArtwork):
        normalize_resize_corners(tmp_path, [path.name], (14, 10))
    assert path.read_bytes() == before


@pytest.mark.parametrize('level', [193, 222])
def test_matched_resize_edge_keeps_all_rgb_and_colour_profile(tmp_path, level):
    from auto_editions_preflight import normalize_resize_corners

    Image.new('RGB', (14, 10)).save(tmp_path / 'preflight-original.png')
    size = (56, 40)
    names = ['original.png', 'master.png', 'reference-1.png', 'reference-100.png']
    expected = {}
    for index, name in enumerate(names):
        with Image.new('RGBA', size, (31, 72 + index, 111, level)) as proof:
            proof.paste((15, 85, 145, 255), (2, 2, 54, 38))
            proof.save(tmp_path / name, icc_profile=b'fixture profile')
            expected[name] = proof.convert('RGB').tobytes()
    assert normalize_resize_corners(tmp_path, names, size, matched_edges=True) == dict.fromkeys(names, 368)
    for name in names:
        with Image.open(tmp_path / name) as proof:
            assert proof.mode == 'RGB'
            assert proof.tobytes() == expected[name]
            assert proof.info['icc_profile'] == b'fixture profile'


@pytest.mark.parametrize('fault', ['interior', 'different_proof', 'transparent_edge', 'transparent_source'])
def test_matched_resize_edge_rejects_unproven_alpha_before_writing(tmp_path, fault):
    from auto_editions_preflight import normalize_resize_corners, NonOpaqueArtwork

    native = Image.new('RGBA', (14, 10), (15, 85, 145, 255))
    if fault == 'transparent_source':
        native.putpixel((0, 0), (15, 85, 145, 254))
    native.save(tmp_path / 'preflight-original.png')
    size = (56, 40)
    names = ['original.png', 'master.png', 'reference-1.png']
    for name in names:
        proof = Image.new('RGBA', size, (31, 72, 111, 193))
        proof.paste((15, 85, 145, 255), (2, 2, 54, 38))
        if name == 'reference-1.png':
            if fault == 'interior':
                proof.putpixel((10, 10), (15, 85, 145, 254))
            elif fault == 'different_proof':
                proof.putpixel((0, 0), (15, 85, 145, 222))
            elif fault == 'transparent_edge':
                proof.putpixel((0, 0), (15, 85, 145, 0))
        proof.save(tmp_path / name)
    before = [(tmp_path / name).read_bytes() for name in names]
    with pytest.raises(NonOpaqueArtwork):
        normalize_resize_corners(tmp_path, names, size, matched_edges=True)
    assert [(tmp_path / name).read_bytes() for name in names] == before


def test_resize_proof_rejects_painting_and_the_demonstrated_222_alpha(tmp_path):
    native(tmp_path)
    for name in ('resize-original.png','original.png','master.png'):
        Image.new('RGB',(2835,2004),(31,72,111)).save(tmp_path/name)
    assert verify_resize(tmp_path)['native_pixels_exact']
    Image.new('RGBA',(2835,2004),(31,72,111,222)).save(tmp_path/'master.png')
    with pytest.raises(ValueError,match='222-222'):verify_resize(tmp_path)
    Image.new('RGB',(2835,2004),(31,72,112)).save(tmp_path/'resize-original.png')
    with pytest.raises(ValueError,match='native artwork pixels'):verify_resize(tmp_path)


@pytest.mark.parametrize('status,attempts,reconnects,waits',[(422,1,0,[]),(429,3,2,[1,2]),(503,3,2,[1,2])])
def test_only_transient_uploads_retry_with_bounded_backoff(tmp_path,status,attempts,reconnects,waits,monkeypatch):
    import requests
    from tests.test_auto_editions_preparation_host import local
    from companion_transfer import Controller
    controller=Controller();controller.configure({'mode':'Maximum speed'})
    monkeypatch.setattr(local,'transfer_controller',lambda:controller)
    archive=tmp_path/'prepared.zip';archive.write_bytes(b'verified intermediate')
    row=dict(folder=tmp_path,grant={'base_url':'https://sandbox.invalid','ticket':'test','secret':'test'},
             context={'automatic':True},status='Working')
    response=Mock(status_code=status)
    error=requests.HTTPError(f'HTTP {status}',response=response)
    with patch.object(local,'JOBS',{'job':row}),patch.object(local,'cancellation_check',return_value=False),\
         patch('requests.Session.send',side_effect=error) as post,patch.object(local,'reconnect',return_value=None) as reconnect,\
         patch.object(local.HOST_STOP,'wait',return_value=False) as wait,patch.object(local,'report_failure'),\
         patch.object(local,'release_verified_temporary_files') as cleanup:
        local.upload_prepared('job',archive)
    assert post.call_count==attempts and reconnect.call_count==reconnects
    assert [c.args[0] for c in wait.call_args_list]==waits
    assert row['status']==('Blocked' if status==422 else 'Recovering')
    assert archive.read_bytes()==b'verified intermediate'
    cleanup.assert_not_called()
    assert json.loads((tmp_path/'failure-detail.json').read_text())['stage']=='Uploading'


def test_upload_validation_reason_remains_actionable_and_scoped(tmp_path):
    import requests
    from tests.test_auto_editions_preparation_host import local
    response=Mock(status_code=422)
    response.json.return_value={'error':'Source revision changed: secret-capability-123'}
    error=requests.HTTPError('422 validation failed',response=response)
    row=dict(folder=tmp_path,grant={'secret':'secret-capability-123'},context={})
    detail=local.failure_detail(row,'Uploading',error)
    assert 'Source revision changed' in detail and 'capability-123' not in detail
    assert row['diagnostic']['code']=='SOURCE_CHANGED'


def test_stage_error_history_preserves_cause_and_redacts_capabilities(tmp_path):
    from tests.test_auto_editions_preparation_host import local
    row=dict(folder=tmp_path,grant={'secret':'secret-capability-123'},context={'lease_token':'lease-capability-123'})
    try:raise ValueError('non-opaque alpha (222-255) secret-capability-123 lease-capability-123')
    except ValueError as error:local.failure_detail(row,'Preparation',error)
    detail=json.loads((tmp_path/'failure-detail.json').read_text())
    assert 'ValueError' in detail['traceback'] and '222-255' in detail['message']
    assert 'capability-123' not in json.dumps(detail)
    assert row['diagnostic']['code']=='ARTWORK_ALPHA' and row['diagnostic']['stage']=='Preparing'
    assert len((tmp_path/'failure-history.jsonl').read_text().splitlines())==1


def test_group_background_requires_isolated_opacity_and_unchanged_composite(tmp_path):
    report=native(tmp_path)
    report['inspection']['layers'][-1]['kind']='group'
    assert check(tmp_path,report)==report['resize_background']
    Image.new('RGBA',(2835,2004),(31,72,111,240)).save(tmp_path/'preflight-artwork.png')
    assert check(tmp_path,report) is None
    Image.new('RGB',(2835,2004),(32,72,111)).save(tmp_path/'resize-original.png')
    with pytest.raises(ValueError,match='changed native artwork'):verify_resize(tmp_path)
