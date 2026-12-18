"""Unnumbered, single-scene Review drafts. Shared desktop / server checks."""
from hashlib import sha256
from pathlib import Path
import re

PLAQUE = "SC_EDITION_PLAQUE"
NUMBER = "SC_EDITION_NUMBER"
PLAQUE_HASH = "e102a2070480906226c69156328dfcf9e8cbacd8fe394279b16fdd7019c6cb96"
PLATE = "Companion | generated background"
SUBJECT = "Companion | original subject"


def studio_plate():
    raw = (Path(__file__).parent / "scripts/photoshop/studio_background.png").read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != "cab93431ded1c9df4bc303e23ad9cb87940510a2482878548a54ff3d50a38d34":
        raise ValueError("Changed studio background")
    return raw, digest


def embedded(layer):
    if layer.kind != "smartobject" or layer.smart_object.kind != "data":
        raise ValueError("Expected embedded artwork")
    return sha256(layer.smart_object.data).hexdigest()


def scene_source(doc):
    """Do not infer missing collectors from partial, hidden or legacy badges."""
    if not 1 <= len(doc) <= 24 or not 1.15 <= doc.width / doc.height <= 1.9:
        raise ValueError("Unsupported scene layout")
    scene = []
    archive = []
    for layer in doc:
        if (layer.kind not in ("smartobject", "type") or layer.layer_id < 0
                or re.search(r"plaque|edition|badge|serial|\d+\s*/\s*\d+", layer.name, re.I)
                or (layer.kind == "type" and re.search(r"\d+\s*/\s*\d+", layer.text))):
            raise ValueError("Unsupported or already numbered source")
        data = embedded(layer) if layer.kind == "smartobject" else layer.text
        archive.append((layer.layer_id, layer.kind, layer.name, layer.bbox, layer.visible, layer.opacity, data))
        if layer.visible and layer.kind == "smartobject" and layer.width > doc.width * .6:
            if (layer.bbox != (0, 0, *doc.size) or layer.has_mask() or layer.opacity != 255
                    or layer.clipping or layer.fill_opacity != 255):
                raise ValueError("Unsupported scene")
            scene.append((layer.name, data))
    if (len(scene) != 1 or len(set(item[0] for item in archive)) != len(archive)
            or len(set(item[2] for item in archive)) != len(archive)):
        raise ValueError("Ambiguous scene")
    return scene[0], archive


def verify_scene(doc, expected, digest):
    def one(parent, name, visible=True):
        hits = [l for l in parent if l.name == name]
        if len(hits) != 1 or hits[0].is_visible() != visible:
            raise ValueError("Missing or ambiguous scene layer " + name)
        return hits[0]

    archive = one(doc, "ORIGINAL REVIEW SOURCE", False)
    final = one(doc, "FINAL POLISHED ARTWORK")
    if not archive.is_group() or not final.is_group():
        raise ValueError("Missing editable source")
    # Group bounds differ from document bounds. Compare every original member.
    actual = [(l.layer_id, l.kind, l.name, l.bbox, l.visible, l.opacity,
               l.text if l.kind == "type" else embedded(l)) for l in archive]
    if actual != expected[1]:
        raise ValueError("Original scene changed")
    for _, kind, name, bounds, visible, _, data in actual:
        if visible and name != expected[0][0]:
            copy = one(final, name)
            if copy.kind != kind or (copy.text if kind == "type" else embedded(copy)) != data:
                raise ValueError("Missing title or overlay")
    subject = one(final, SUBJECT)
    plate = one(final, PLATE)
    if (embedded(subject) != expected[0][1] or not subject.has_mask()
            or subject.bbox != (0, 0, *doc.size) or subject.opacity != 255
            or embedded(plate) != digest or plate.has_mask() or plate.opacity != 255
            or plate.left > 1 or plate.top > 1 or plate.right < doc.width-1 or plate.bottom < doc.height-1
            or list(final).index(subject) <= list(final).index(plate)):
        raise ValueError("Incorrect scene placement")
    layers = list(doc.descendants())
    seal, number = one(layers, PLAQUE), one(layers, NUMBER)
    if (embedded(seal) != PLAQUE_HASH or number.kind != "type" or number.text != "001 / 100"
            or not (0 <= seal.left <= number.left < number.right <= seal.right <= doc.width
                    and 0 <= seal.top <= number.top < number.bottom <= seal.bottom <= doc.height)):
        raise ValueError("Invalid master badge")


def plate_bytes(exports, output, digest):
    from io import BytesIO
    from PIL import Image
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid background receipt")
    path = exports / (output + ".background.png")
    if path.is_symlink() or path.resolve().parent != exports.resolve():
        raise ValueError("Invalid background path")
    if not 1000 <= path.stat().st_size <= 24 * 1024 * 1024:
        raise ValueError("Invalid background size")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Wrong background")
    with Image.open(BytesIO(raw), formats=["PNG"]) as im:
        if (im.mode != "RGB" or im.n_frames != 1 or im.info.get("transparency") is not None
                or not 1024 <= im.width <= 4096 or not 720 <= im.height <= 3072
                or not 1.15 <= im.width/im.height <= 1.9):
            raise ValueError("Unsupported background")
        im.load()
    return raw


def render_scene(tmp, template, scene, plate, keep):
    from design_protected_handoff import MASTER
    from scripts.design_processor import run
    import json
    master = template.read_bytes()
    if sha256(master).hexdigest() != MASTER:
        raise ValueError("Master changed")
    (tmp / "template.psd").write_bytes(master)
    (tmp / "plate.png").write_bytes(plate)
    request = dict(source=str(tmp / "source.psd"), master=str(tmp / "template.psd"),
                   destination=str(tmp / "proof.psd"), scene=scene, plate=str(tmp / "plate.png"), keep=keep)
    script = Path(__file__).parent / "scripts/photoshop/design_scene.jsx"
    result = run("var SC_SCENE = " + json.dumps(request) + ";\n" + script.read_text(encoding="utf8"), review=True)
    if result != "saved":
        raise ValueError("Scene assembly " + result[:60])
