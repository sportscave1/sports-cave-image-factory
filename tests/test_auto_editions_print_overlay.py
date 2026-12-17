import pytest
from auto_editions_onboarding import NeedsRepair
from auto_editions_print_overlay import automatic_roles, stage_template
from tests.test_auto_editions_onboarding import inspection


def legacy():
    return dict(document=dict(width_px=7016,height_px=4961,resolution=300,profile='sRGB IEC61966-2.1',
                              profile_state='tagged',mode='DocumentMode.RGB',bits_per_channel='BitsPerChannelType.EIGHT'),
                layers=[dict(path=[dict(name='Title')],kind='text',text='Title',visible=True,bounds_px=[300,10,1500,900])])


def test_native_first_and_existing_format_remains_authoritative():
    data=legacy()
    data['layers'].extend(inspection()['layers'])
    roles,side=automatic_roles(data,100,None,None)
    assert side is None and roles['number_layer']=='001 / 100'
    data['layers'][1]['locked']=True
    with pytest.raises(NeedsRepair):
        automatic_roles(data,100,None,None)


def test_protect_both_corners():
    data=legacy()
    assert automatic_roles(data,100,None,None)[1]=='right'
    data['layers'][0]['bounds_px']=[4700,4200,6900,4700]
    assert automatic_roles(data,100,None,None)[1]=='left'
    data['layers'].append(dict(path=[dict(name='Signature')],visible=True,bounds_px=[300,4100,1300,4800]))
    with pytest.raises(NeedsRepair):
        automatic_roles(data,100,None,None)


@pytest.mark.parametrize('mark',['collector','001 / 100','002 of 100','Limited Edition','SC_EDITION_PLAQUE','badge','serial'])
def test_hidden_or_partial_roles_block_overlay(mark):
    data=legacy()
    data['layers'].append(dict(path=[dict(name=mark)],visible=False))
    with pytest.raises(NeedsRepair):
        automatic_roles(data,100,None,None)


def test_unsupported_inputs():
    for change,total in [({},50),({'width_px':9000},100),({'resolution':72},100),({'profile':'Adobe RGB'},100)]:
        data=legacy()
        data['document'].update(change)
        with pytest.raises(NeedsRepair):
            automatic_roles(data,total,None,None)


def test_template_pinned(tmp_path,monkeypatch):
    asset=tmp_path/'official.psd'
    asset.write_bytes(b'unverified')
    monkeypatch.setattr('auto_editions_print_overlay.TEMPLATE',asset)
    with pytest.raises(NeedsRepair):
        stage_template(tmp_path,'right')


def test_print_proof_allows_only_number_layer_reflow(tmp_path):
    from auto_editions_print_overlay import verify_base
    from PIL import Image
    proof=Image.new('RGB',(100,50))
    proof.save(tmp_path/'preflight-original.png')
    proof.putpixel((10,5),(255,255,255))
    proof.save(tmp_path/'print-proof.png')
    verify_base(tmp_path,[5,5,20,20])
    with pytest.raises(NeedsRepair):
        verify_base(tmp_path,[5,5,10,20])


def test_alpha_only_matching_faint_top_bottom_bleed():
    from auto_editions_print_overlay import check_bleed
    from PIL import Image
    a=Image.new('L',(40,20),255)
    a.putpixel((0,2),238)
    check_bleed(a,a.copy())
    for point,value in [((0,2),237),((1,3),254),((39,15),254)]:
        b=a.copy()
        b.putpixel(point,value)
        with pytest.raises(NeedsRepair):
            check_bleed(b,b.copy())
    with pytest.raises(NeedsRepair):
        check_bleed(a,Image.new('L',(40,20),255))


def test_gold_number_requires_exact_reviewed_revision_and_colour_policy():
    from auto_editions_print_overlay import CRICHTON, EMBEDDED
    data=legacy()
    data['layers'][0].update(text='CRICHTON',bounds_px=[918,4195,6104,4933])
    data['document'].update(profile=None,profile_state='untagged')
    policy=dict(icc_sha256='2b3aa1645779a9e634744faf9b01e9102b0c9b88fd6deced7934df86b949af7e',
                pixels_converted=False)
    assert automatic_roles(data,100,CRICHTON,policy)[1]==EMBEDDED
    for key in CRICHTON:
        with pytest.raises(NeedsRepair):
            automatic_roles(data,100,{**CRICHTON,key:'other'},policy)
    for change in [dict(icc_sha256='0'*64),dict(pixels_converted=True)]:
        with pytest.raises(NeedsRepair):
            automatic_roles(data,100,CRICHTON,{**policy,**change})
    with pytest.raises(NeedsRepair):
        automatic_roles(data,50,CRICHTON,policy)
    data['layers'][0]['text']='Changed'
    with pytest.raises(NeedsRepair):
        automatic_roles(data,100,CRICHTON,policy)
