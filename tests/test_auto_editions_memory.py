"""Pixel-verification memory bounds without weakening any independent proof."""
from PIL import Image, ImageChops
import pytest
import auto_editions as ae
from test_auto_editions import package
from test_auto_editions_package import archive


def tall_package(root):
    manifest=package(root)
    Image.new('RGB',(200,401),'navy').save(root/'master.png')
    manifest.update(dimensions=[200,401],source_dimensions=[200,401],number_region=[70,252,90,262])
    manifest['master']['sha256']=ae.file_hash(root/'master.png')
    return manifest


def test_reference_checks_last_strip_without_full_canvas_scratch(tmp_path,monkeypatch):
    manifest=tall_package(tmp_path)
    with ae.compose(manifest,tmp_path,2) as reference:reference.save(tmp_path/'reference.png')
    difference=ImageChops.difference;strips=[]
    def bounded(left,right):
        strips.append(left.size)
        assert left.height<=128 and right.height<=128
        return difference(left,right)
    monkeypatch.setattr(ImageChops,'difference',bounded)
    assert ae.compare_reference(manifest,tmp_path,2,tmp_path/'reference.png')['pixel_exact']
    assert strips[-1]==(200,17)
    with Image.open(tmp_path/'reference.png') as reference:
        reference.putpixel((199,400),(1,2,3));reference.save(tmp_path/'changed.png')
    with pytest.raises(ValueError,match='differs'):
        ae.compare_reference(manifest,tmp_path,2,tmp_path/'changed.png')


def test_original_proof_excludes_only_number_rectangle_across_strip_boundary(tmp_path):
    manifest=tall_package(tmp_path)
    with Image.open(tmp_path/'master.png') as original:
        original.putpixel((70,256),(1,2,3));original.save(tmp_path/'original.png')
    assert ae.compare_original_outside_number(manifest,tmp_path,2,tmp_path/'original.png')['outside_number_exact']
    with Image.open(tmp_path/'original.png') as original:
        original.putpixel((69,256),(1,2,3));original.save(tmp_path/'changed.png')
    with pytest.raises(ValueError,match='outside'):
        ae.compare_original_outside_number(manifest,tmp_path,2,tmp_path/'changed.png')


def test_package_verifies_all_references_with_one_master_and_no_full_frame_copy(tmp_path,monkeypatch):
    from auto_editions_package import unpack
    path,destination,manifest=archive(tmp_path)
    compose=ae.compose;calls=[];copy=Image.Image.copy
    def tracked(*args,**kwargs):
        calls.append(args[2]);return compose(*args,**kwargs)
    def bounded(image,*args,**kwargs):
        assert list(image.size)!=manifest['dimensions'],'A full decoded master was duplicated'
        return copy(image,*args,**kwargs)
    monkeypatch.setattr(ae,'compose',tracked)
    monkeypatch.setattr(Image.Image,'copy',bounded)
    _,proofs=unpack(path,destination,manifest['source'],2,2)
    assert calls==[1]
    assert [p['number'] for p in proofs[:-1]]==[1,2] and proofs[-1]['outside_number_exact']
