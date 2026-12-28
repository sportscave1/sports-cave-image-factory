from copy import deepcopy
import shutil
import pytest
from PIL import Image
import auto_editions as ae
import auto_editions_cloud as cloud
import auto_editions_final_export as export
from test_auto_editions_cloud import prepared


def test_legacy_a1_export_is_proportional_bounded_and_does_not_claim_native_detail():
    result=export.plan([7016,4961],'Black / XL')
    assert result['dimensions']==[11340,8018]
    assert result['native_detail_added'] is False and result['prepared_dimensions']==[7016,4961]
    assert all(p*25.4/mm>=300 for p,mm in zip(result['dimensions'],result['physical_mm']))
    assert export.plan([11340,8018],'Black / XL') is None
    # Source admission keeps the existing 110-million-pixel ceiling.
    with pytest.raises(ValueError, match='Unsupported canvas dimensions'):
        export.plan([14032,9922],'Black / XL')
    assert export.plan([7016,4961],'Unmapped') is None


def test_unframed_a2_uses_catalogue_area_without_changing_other_variants():
    for dims in ([7016,4961],[4961,7016]):
        result=export.plan(dims,'Unframed / L - 45 cm')
        assert result==export.plan(dims,sku='GLOBAL-FAP-A2')
        assert min(p*25.4/mm for p,mm in zip(result['dimensions'],result['physical_mm']))>=300
        assert max(result['dimensions'])>=7020
        assert export.plan(result['dimensions'],'Unframed / L') is None
    assert export.plan([11340,8016],'Unframed / L') is None
    assert export.plan([7016,4961],'Oak / L',sku='GLOBAL-FAP-A2') is None


def test_final_export_has_a_new_immutable_identity_without_changing_master_or_edition(tmp_path,monkeypatch):
    monkeypatch.setattr('auto_editions_resolution.supplier_reference',lambda *a:dict(sku='TEST-SKU',printable_mm=[20,10],recommended_ppi=300))
    monkeypatch.setattr('auto_editions_preparation_geometry.quality_references',lambda:{})
    job=cloud.confirmed_job(*prepared(tmp_path));before=deepcopy(job)
    bound=export.bind(job,{'variant_title':'Black / XL'})
    assert job==before and bound['manifest']==job['manifest']
    assert bound['id']!=job['id'] and bound['preparation_hash']==job['preparation_hash']
    assert bound['number']==job['number'] and export.validate(bound)==bound['final_export']
    bound['final_export']['dimensions']=[9000,9000]
    with pytest.raises(ValueError):export.validate(bound)


def test_proportional_export_preserves_prepared_pixels_profiles_and_numbered_composition(tmp_path):
    job=cloud.confirmed_job(*prepared(tmp_path));master=ae.file_hash(tmp_path/'master.png')
    path=tmp_path/'large.jpg'
    result=ae.render_jpg(job['manifest'],tmp_path,2,path,output_dimensions=[400,200])
    with Image.open(path) as image:
        assert image.size==(400,200) and image.info['dpi']==(300,300)
        assert image.getpixel((150,130))[0]>240
        assert image.getpixel((10,10))[2]>100
    assert result['dimensions']==[400,200] and result['edition_number']==2
    assert ae.file_hash(tmp_path/'master.png')==master


@pytest.mark.parametrize('size',[[400,300],[100,50],[100000,50000]])
def test_final_export_rejects_crop_downsize_or_unbounded_canvas(tmp_path,size):
    job=cloud.confirmed_job(*prepared(tmp_path))
    with pytest.raises(ValueError):ae.render_jpg(job['manifest'],tmp_path,2,tmp_path/'bad.jpg',output_dimensions=size)


def test_cloud_worker_executes_the_pinned_export_and_retains_original_master(tmp_path,monkeypatch):
    monkeypatch.setattr('auto_editions_resolution.supplier_reference',lambda *a:dict(sku='TEST-SKU',printable_mm=[30,15],recommended_ppi=300))
    monkeypatch.setattr('auto_editions_preparation_geometry.quality_references',lambda:{})
    job=export.bind(cloud.confirmed_job(*prepared(tmp_path)),{'variant_title':'Black / XL'})
    target=job['final_export']['dimensions'];source=ae.file_hash(tmp_path/'master.png')
    class Storage:
        def fetch(self,digest,asset,destination):shutil.copyfile(tmp_path/asset['name'],destination)
        def publish_output(self,job,path):
            with Image.open(path) as image:assert list(image.size)==target
            return dict(sha256=ae.file_hash(path))
    result=cloud.execute(job,Storage())
    assert result['dimensions']==target and result['print_spec']['output_dimensions']==target
    assert result['print_spec']['prepared_dimensions']==[200,100]
    assert result['final_export']['native_detail_added'] is False and result['print_ready'] is False
    assert ae.file_hash(tmp_path/'master.png')==source


def test_certified_export_is_not_resized_or_reidentified(tmp_path):
    job=cloud.confirmed_job(*prepared(tmp_path));job['production']={'certified':'synthetic'}
    assert export.bind(job,{'variant_title':'Black / XL'}) is job
