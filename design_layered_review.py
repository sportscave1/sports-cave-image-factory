"""Revision-bound Photoshop edits for existing, numbered Review artwork."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from uuid import UUID

from PIL import Image

BADGE = ("SC_EDITION_PLAQUE", "SC_EDITION_NUMBER")
PORTRAIT = "Companion | replacement portrait"


def portrait_bytes(exports, output, side, digest):
    if (str(UUID(output)) != output or side not in ("left", "right")
            or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)):
        raise ValueError("Invalid portrait receipt")
    path = exports / (output + ".portrait.jpg")
    if path.is_symlink() or path.resolve().parent != exports.resolve():
        raise ValueError("Invalid portrait path")
    if not 1000 <= path.stat().st_size <= 20 * 1024 * 1024:
        raise ValueError("Invalid portrait size")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Wrong portrait")
    with Image.open(BytesIO(raw), formats=["JPEG"]) as im:
        if im.mode != "RGB" or not (720 <= min(im.size) <= max(im.size) <= 6000
                                   and .48 <= im.width / im.height <= 1.1):
            raise ValueError("Unsupported portrait")
        im.load()
    return raw


def archive_state(parent):
    """Compare source layer identities, ordering, content and visibility within the archive."""
    def layer_state(layer):
        if layer.is_group():
            content = tuple(layer_state(child) for child in layer)
        else:
            pixels = layer.topil(apply_icc=False) if layer.has_pixels() else None
            content = (layer.bbox, sha256(pixels.tobytes()).digest() if pixels else None,
                       sha256(layer.smart_object.data).digest() if layer.kind == "smartobject" else None,
                       layer.text if layer.kind == "type" else None)
        return (layer.layer_id, layer.kind, layer.name, layer.visible, layer.opacity, content)
    return tuple(layer_state(layer) for layer in parent if layer.name not in BADGE)


def source_state(doc, portrait):
    for name in BADGE:
        hits = [layer for layer in doc.descendants() if layer.name == name]
        if len(hits) != 1 or hits[0].parent is not doc or not hits[0].visible:
            raise ValueError("Expected one top-level collector pair")
    if portrait and not 1.15 <= doc.width / doc.height <= 1.9:
        raise ValueError("Portrait placement requires landscape artwork")
    if not any(l.is_visible() and l.name not in BADGE for l in doc):
        raise ValueError("No visible source artwork")
    return archive_state(doc)


def verify(doc, original, digest):
    def one(parent, name, visible):
        hits = [layer for layer in parent if layer.name == name]
        if len(hits) != 1 or hits[0].is_visible() != visible:
            raise ValueError("Invalid layered Review structure")
        return hits[0]
    archive = one(doc, "ORIGINAL REVIEW SOURCE", False)
    if not archive.is_group() or archive_state(archive) != original:
        raise ValueError("Original editable layers changed")
    saved = one(doc, "ORIGINAL EDITABLE ARTWORK", False)
    final = one(doc, "FINAL POLISHED ARTWORK", True)
    base = one(final, "Companion | source composite", True)
    if (saved.kind != "pixel" or base.kind != "pixel" or not base.has_pixels()
            or saved.bbox != base.bbox or saved.topil(apply_icc=False).tobytes() != base.topil(apply_icc=False).tobytes()
            or not one(final, "Companion | contrast", True).opacity):
        raise ValueError("Invalid source composite")
    if digest:
        hero = one(final, PORTRAIT, True)
        if (hero.kind != "smartobject" or hero.smart_object.kind != "data" or not hero.has_mask()
                or hero.opacity != 255 or sha256(hero.smart_object.data).hexdigest() != digest):
            raise ValueError("Incorrect portrait placement")


def render(tmp, portrait, side):
    from scripts.design_processor import run
    photo = tmp / "portrait.jpg"
    if portrait:
        photo.write_bytes(portrait)
    request = dict(source=str(tmp / "source.psd"), destination=str(tmp / "proof.psd"),
                   photo=str(photo) if portrait else "", side=side)
    script = Path(__file__).parent / "scripts/photoshop/layered_review.jsx"
    result = run("var SC_LAYERED = " + json.dumps(request) + ";\n" +
                 script.read_text(encoding="utf8"), review=True)
    if result != "saved":
        raise ValueError("Layered Photoshop edit " + result[:60])
