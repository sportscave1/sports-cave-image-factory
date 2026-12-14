from io import BytesIO

import pytest
from PIL import Image, ImageDraw
from psd_tools import PSDImage
from psd_tools.api.layers import PixelLayer

from design_protected_photo import place_original, verify_original


@pytest.mark.parametrize("name,colour", [("Josh Allen NFL fixture", "navy"), ("Tennis fixture", "green")])
def test_protected_photographic_composite(name, colour):
    doc = PSDImage.new("RGB", (48, 48))
    PixelLayer.frompil(Image.new("RGB", doc.size, "gold"), doc, name="Atmosphere")
    source = Image.new("RGB", (24, 24), colour)
    ImageDraw.Draw(source).rectangle((7, 4, 12, 10), fill="white")
    matte = Image.new("L", source.size)
    ImageDraw.Draw(matte).ellipse((2, 1, 21, 23), fill=255)
    place_original(doc, source, matte, name, left=8, top=8)
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    saved = PSDImage.open(buf)
    verify_original(saved, source, matte, name)
    render = saved.composite(force=True).convert("RGB")
    assert render.getpixel((17, 15)) == (255, 255, 255)
    assert render.getpixel((8, 8)) == (255, 215, 0)
    painted = source.copy()
    painted.putpixel((9, 7), (255, 0, 0))
    with pytest.raises(ValueError, match="pixels"):
        verify_original(saved, painted, matte, name)
    saved[-1].visible = False
    with pytest.raises(ValueError, match="hidden"):
        verify_original(saved, source, matte, name)
