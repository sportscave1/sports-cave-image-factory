"""Photoshop layer operations for a source photograph and a separate subject mask."""
from PIL import ImageChops
from psd_tools.api.layers import PixelLayer
from psd_tools.constants import BlendMode, ProtectedFlags, Tag


def place_original(document, original, mask, name, *, left=0, top=0):
    """Insert unmodified RGB pixels; keep the silhouette editable in a user mask."""
    if original.mode != "RGB" or mask.mode != "L" or mask.size != original.size:
        raise ValueError("Expected a source RGB plate and a matching grayscale mask")
    if mask.getbbox() is None:
        raise ValueError("Empty subject mask")
    layer = PixelLayer.frompil(original, document, name=name, left=left, top=top)
    layer.create_mask(mask, left=left, top=top)
    layer.tagged_blocks.set_data(Tag.PROTECTED_SETTING, int(ProtectedFlags.COMPLETE))
    return layer


def verify_original(document, original, mask, name):
    """Compare the saved layer to independent source pixels and its authorised mask."""
    matches = [layer for layer in document.descendants() if layer.name == name]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous original layer")
    layer = matches[0]
    if (not isinstance(layer, PixelLayer) or not layer.is_visible() or layer.opacity != 255
            or layer.blend_mode != BlendMode.NORMAL or layer.clipping or layer.fill_opacity != 255):
        raise ValueError("Original layer is hidden, translucent or replaced")
    if not layer.locks or not layer.locks.complete or not layer.has_mask() or layer.mask.disabled:
        raise ValueError("Missing original protection or editable mask")
    if layer.mask.bbox != layer.bbox:
        raise ValueError("Misaligned source mask")
    pixels = layer.topil(apply_icc=False)
    if "A" in pixels.getbands() and pixels.getchannel("A").getextrema() != (255, 255):
        raise ValueError("Transparency must remain in the editable source mask")
    pixels = pixels.convert("RGB")
    matte = layer.mask.topil()
    if pixels.size != original.size or ImageChops.difference(pixels, original).getbbox():
        raise ValueError("Saved original pixels differ from the source")
    if matte.size != mask.size or ImageChops.difference(matte, mask).getbbox():
        raise ValueError("Saved mask differs from the authorised silhouette")
