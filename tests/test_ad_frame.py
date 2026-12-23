"""Offline Ads-only reflected panes, rejected placements and anchor checks."""
import pytest

cv = pytest.importorskip('cv2')
import numpy as np
from PIL import Image
from scripts import ad_frame, mockup_corners


def room(reverse=False):
    gray = np.full((1024,1024), 180, np.uint8)
    outer = np.int32([[130,155],[816,50],[816,717],[130,660]])
    q = np.int32([[149,170],[795,75],[795,693],[149,640]])
    cv.fillConvexPoly(gray, outer, 46)
    cv.fillConvexPoly(gray, q, 4)
    cv.fillConvexPoly(gray, np.int32([[150,171],[228,160],[228,645],[150,638]]), 211)
    gray[864:] = 0
    if reverse:
        gray = np.ascontiguousarray(gray[:,::-1])
        q = q[[1,0,3,2]]
        q[:,0] = 1023-q[:,0]
    return gray, q


@pytest.mark.parametrize('reverse', [False, True])
def test_reflected_pane_needs_supported_rails_at_multiple_scales(reverse):
    gray, expected = room(reverse)
    q = ad_frame.reflected_pane(gray, 1.4, mockup_corners)
    assert q is not None
    np.testing.assert_allclose(q, expected, atol=3)
    assert ad_frame.reflected_pane(gray, 1/1.4, mockup_corners) is None
    gray[gray==46] = 180
    assert ad_frame.reflected_pane(gray, 1.4, mockup_corners) is None


def test_no_blind_placement_or_overwrite_of_print():
    gray, _ = room()
    gray[300:550,300:700] = 175
    assert ad_frame.reflected_pane(gray, 1.4, mockup_corners) is None
    assert ad_frame.locate(np.zeros_like(gray), 1.4, mockup_corners) is None


def test_competing_or_single_fit_never_wins(monkeypatch):
    gray, q = room()
    for fits in ([[q],[],[]], [[q,q+44],[],[]], [[q],[(q+30)*.9],[]]):
        options = iter(fits)
        monkeypatch.setattr(ad_frame, '_panes', lambda *_: next(options))
        assert ad_frame.reflected_pane(gray, 1.4, mockup_corners) is None


def test_jpeg_noise_and_overwriting_footer_rejected(tmp_path):
    gray, q = room()
    original, output = tmp_path/'room.png', tmp_path/'out.jpg'
    Image.fromarray(gray).save(original)
    def export():
        Image.fromarray(gray).convert('RGB').save(output, quality=97)
        ad_frame.verify_output(original, output, q)
    with pytest.raises(ValueError):
        export()
    gray[330:450,420:610] = 179
    export()
    gray[904:975,220:720] = 178
    with pytest.raises(ValueError):
        export()


@pytest.mark.parametrize('blank', [False, True])
def test_native_ad_placement_never_waits_for_hidden_review(tmp_path, monkeypatch, blank):
    import struct
    import sys
    from scripts import mockup_host
    monkeypatch.setitem(sys.modules, 'mockup_corners', mockup_corners)
    monkeypatch.setitem(sys.modules, 'ad_frame', ad_frame)
    gray, q = room()
    if blank:
        gray.fill(180)
    def download(item, path, limit):
        if item=='master':
            path.write_bytes(b'8BPS\x00\x01'+bytes(8)+struct.pack('>IIHH',500,700,8,3))
        else:
            Image.fromarray(gray).save(path,'PNG')
    messages = []
    reads = iter([{'next':2},{'done':True}])
    monkeypatch.setattr(mockup_host,'download',download)
    monkeypatch.setattr(mockup_host,'read',lambda: next(reads))
    monkeypatch.setattr(mockup_host,'send',lambda **m: messages.append(m))
    monkeypatch.setattr(mockup_corners,'adjust',lambda *_: pytest.fail('unexpected dialog'))
    monkeypatch.setattr(mockup_corners,'detect',lambda *_: None)
    def render(master, plate, output, points):
        np.testing.assert_allclose(points, q, atol=3)
        result=gray.copy()
        result[330:450,420:610]=179
        Image.fromarray(result).convert('RGB').save(output,quality=97)
    monkeypatch.setattr(mockup_host,'render',render)
    mockup_host.process(dict(source='master', rooms=[None,None,'room'], first=2, ad_frame=True,
                             review=False, portrait=False),tmp_path)
    if blank:
        assert messages==[dict(type='error', reason='glass')]
    else:
        assert messages[-1]==dict(type='ready',slot=2) and messages[0]['type']=='chunk'
