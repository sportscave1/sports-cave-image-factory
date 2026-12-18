"""Lossless label repair for a verified Create master inside a staged Review edit."""
import gc
from hashlib import sha256
import re


def _signature(layer):
    return (sha256(layer._record.tobytes()).digest(), sha256(layer._channels.tobytes()).digest())


def _roles(original, edited):
    from psd_tools.constants import BlendMode, Tag
    from design_review_replace import _pixel_master

    if len(original) < 3 or len(edited) < 5 or original.size != edited.size:
        return
    badges = ['SC_EDITION_PLAQUE', 'SC_EDITION_NUMBER']
    for doc in (original, edited):
        if ([layer.name for layer in list(doc)[-2:]] != badges
                or sum(layer.name in badges for layer in doc.descendants()) != 2):
            return
    if [_signature(x) for x in list(original)[-2:]] != [_signature(x) for x in list(edited)[-2:]]:
        return
    archive, generation, base, *overlays = list(edited)[:-2]
    expected = _pixel_master(list(original)[:-2])
    if (not expected or archive.name != 'ORIGINAL REVIEW SOURCE' or not archive.is_group()
            or archive.visible or _pixel_master(archive) != expected):
        return
    canvas = (0, 0, edited.width, edited.height)
    if (not re.fullmatch(r'Generation 1\s*[-•|–]\s*original', generation.name, re.I)
            or generation.visible or not base.visible or not base.name.strip()):
        return
    for layer in (generation, base):
        if (layer.kind != 'pixel' or not layer.has_pixels() or layer.bbox != canvas
                or layer.opacity != 255 or layer.clipping or layer.has_mask()
                or layer.blend_mode != BlendMode.NORMAL or Tag.UNICODE_LAYER_NAME in layer.tagged_blocks):
            return
    # A second unmasked full-canvas image makes the final base ambiguous.
    if any(layer.kind != 'pixel' or not layer.visible or not layer.has_pixels()
           or (layer.bbox == canvas and not layer.has_mask()) for layer in overlays):
        return
    if any(layer.name.upper().startswith(('ORIGINAL EDITABLE ARTWORK', 'FINAL POLISHED ARTWORK',
                                          'ORIGINAL REVIEW SOURCE')) for layer in list(edited)[1:]):
        return
    return generation, base


def repair_labels(original, staged, destination):
    """Return the new SHA only if reversing the two labels restores every input byte."""
    from psd_tools import PSDImage
    from auto_editions import file_hash

    if original.stat().st_size + staged.stat().st_size > 192 * 1024**2:
        return
    source, doc = PSDImage.open(original), PSDImage.open(staged)
    roles = _roles(source, doc)
    if not roles:
        return
    old = tuple(layer.name for layer in roles)
    # Pascal names only. Do not render, rebuild the preview or change any layer data.
    roles[0]._record.name, roles[1]._record.name = 'ORIGINAL EDITABLE ARTWORK', 'FINAL POLISHED ARTWORK'
    with destination.open('xb') as stream:
        doc._record.write(stream)
    del roles, source, doc
    gc.collect()
    check = PSDImage.open(destination)
    check[1]._record.name, check[2]._record.name = old
    if sha256(check._record.tobytes()).hexdigest() != file_hash(staged):
        return
    return file_hash(destination)
