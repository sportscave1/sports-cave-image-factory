"""Local-only Photoshop fallback. No image service, remote code or publishing."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from uuid import UUID

from psd_tools import PSDImage
from design_protected_contract import fingerprint
from design_protected_handoff import MASTER, product_title
from product_upload_lifecycle import filename

PHOTO = "Verified original"
SEAL = "SC_EDITION_PLAQUE"
NUMBER = "SC_EDITION_NUMBER"


def _hash(raw):
    digest = sha256()
    for start in range(0, len(raw), 4194304):
        digest.update(sha256(raw[start:start+4194304]).digest())
    return digest.hexdigest()


def _one(document, name, kind):
    layers = [layer for layer in document.descendants() if layer.name == name and layer.is_visible()]
    if len(layers) != 1 or layers[0].kind != kind:
        raise ValueError("Missing or ambiguous visible layer")
    return layers[0]


def _collector(document):
    seal = _one(document, SEAL, "smartobject")
    number = _one(document, NUMBER, "type")
    return (document.size, document.depth, document.color_mode, number.text,
            sha256(seal.smart_object.data).digest(),
            tuple((layer.layer_id, layer.bbox, layer.opacity,
                   sha256(layer.topil(apply_icc=False).tobytes()).digest()) for layer in (seal, number)))


def _photo(document, digest):
    layer = _one(document, PHOTO, "smartobject")
    if (not layer.locks or not layer.locks.complete or layer.opacity != 255 or layer.has_mask()
            or layer.fill_opacity != 255 or layer.clipping
            or layer.smart_object.kind != "data" or sha256(layer.smart_object.data).hexdigest() != digest
            or not (0 <= layer.left < layer.right <= document.width and
                    0 <= layer.top < layer.bottom <= document.height)):
        raise ValueError("Approved photo changed")
    return layer.bbox


def _review_source(source, folder):
    from psd_directory import REVIEW_FOLDER
    path = PurePosixPath(source["path_display"])
    if (str(path.parent) != REVIEW_FOLDER or not path.name.lower().endswith(".psd")
            or any(c in path.name for c in "\\:/") or not source["id"].startswith("id:")
            or not source["rev"] or not 26 <= source["size"] <= 512 * 1024 * 1024):
        raise ValueError("Invalid Review source")
    local = folder / path.name
    if local.resolve().parent != folder.resolve() or local.stat().st_size != source["size"]:
        raise ValueError("Review copy unavailable")
    raw = local.read_bytes()
    if _hash(raw) != source["content_hash"]:
        raise ValueError("Review revision changed")
    return raw


def _art(document):
    """Preserve visible non-background content, including embedded source bytes."""
    background = _one(document, "Background | charcoal", "pixel")
    if background.bbox != (0, 0, *document.size) or background.has_mask():
        raise ValueError("Unsupported background")
    pixels = background.topil(apply_icc=False).convert("RGBA")
    if pixels.getpixel((0, 0))[3] != 255 or any(lo != hi for lo, hi in pixels.getextrema()):
        raise ValueError("Background contains artwork")
    layers = []
    for layer in document.descendants():
        if (not layer.is_visible() or layer is background or layer.is_group()
                or layer.name in (SEAL, NUMBER)):
            continue
        pixels = layer.topil(apply_icc=False)
        layers.append((layer.kind, layer.name, layer.bbox, layer.opacity,
                       sha256(pixels.tobytes()).digest() if pixels else None,
                       sha256(layer.smart_object.data).digest() if layer.kind == "smartobject" else None))
    if not layers:
        raise ValueError("No visible artwork")
    return layers, sha256(background.topil(apply_icc=False).tobytes()).digest()


def _render(master, original, destination, title, subject, edit, alternate):
    from scripts.design_processor import run
    request = dict(master=str(master), photo=str(original) if original else "", destination=str(destination),
                   title=title, subject=subject, edit=edit, alternate=alternate)
    script = Path(__file__).parent / "scripts/photoshop/blocked_design.jsx"
    result = run("var SC_BLOCKED_DESIGN = " + json.dumps(request) + ";\n" +
                 script.read_text(encoding="utf8"), review=True)
    if result != "saved":
        raise ValueError("Photoshop did not save the fallback copy")


def prepare(output, request, home, template, exports):
    from design_protected_native import read_approval, png, inspect_review
    from scripts.design_processor import ProcessorBusy
    if (not isinstance(request, dict) or request.get("output") != output
            or str(UUID(output)) != output or type(request.get("edit")) is not bool):
        return None, {"failure": "identity"}
    title = request.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > 300 or not title.isprintable():
        return None, {"failure": "identity"}
    edit = request["edit"]
    original = source = approval = None
    try:
        candidate, approved = read_approval(home)
    except (OSError, KeyError, TypeError, ValueError):
        approved = None
    if approved and approved.output == output and approved.title == title:
        try:
            local = home / output
            if local.resolve().parent != home.resolve():
                raise ValueError("Wrong folder")
            original = (local / "original.png").read_bytes()
            if sha256(original).hexdigest() != approved.original_hash:
                raise ValueError("Source changed")
            png(original, "RGB")
            approval, source = candidate, approved
        except (OSError, ValueError):
            original = None  # Never place an unverified photo.
    try:
        # Keep a photo-free proof separate from the approval directory.
        folder = home / (output if source else "lettering-" + output)
        if folder.resolve().parent != home.resolve():
            raise ValueError("Unexpected cache root")
        folder.mkdir(exist_ok=True)
        if edit:
            master = _review_source(request["source"], exports.parent)
        else:
            master = template.read_bytes()
            if sha256(master).hexdigest() != MASTER:
                raise ValueError("Master changed")
        layered = portrait = None
        side, digest = request.get("portrait_side"), request.get("portrait_sha256")
        if digest is not None or side is not None:
            if not edit or source or request.get("unpublished") or request.get("plate_sha256"):
                raise ValueError("Conflicting portrait request")
            from design_layered_review import portrait_bytes
            try:
                portrait = portrait_bytes(exports, output, side, digest)
            except FileNotFoundError:
                return None, {"failure": "sync"}
        scene = plate = digest_plate = None
        keep = []
        if edit and not source:
            from design_scene import plate_bytes, render_scene, scene_source, verify_scene
            digest_plate = request.get("plate_sha256")
            if digest_plate:
                try:
                    plate = plate_bytes(exports, output, digest_plate)
                except FileNotFoundError:
                    return None, {"failure": "sync"}
            else:
                # A pre-upgrade held job can have an operator-staged local plate.
                # It is bound to the original bytes and output, never to a title.
                local = home / ("scene-" + output)
                key = request["source"]["content_hash"]
                if local.resolve().parent == home.resolve() and (local / (key + ".background.png")).is_file():
                    digest_plate = (local / (key + ".sha256")).read_text().strip()
                    plate = plate_bytes(local, key, digest_plate)
                    outline = local / (key + ".keep.json")
                    if outline.is_file():
                        if outline.is_symlink() or outline.stat().st_size > 4096:
                            raise ValueError("Invalid mask correction")
                        keep = json.loads(outline.read_text(encoding="utf8"))
                elif request.get("unpublished") is True:
                    from design_scene import studio_plate
                    plate, digest_plate = studio_plate()
        # A network retry reuses the same verified bytes. Photoshop saves include
        # timestamps, so a fresh save would conflict with an interrupted transfer.
        key = fingerprint([approval, request, "scene-v1", digest_plate, keep] if plate else
                          [approval, request, "photoshop-v1"])
        cache = folder / ("fallback-" + key)
        with TemporaryDirectory(prefix="sc-blocked-", dir=folder) as temp:
            tmp = Path(temp)
            copy, photo, result = tmp / "source.psd", tmp / "approved.png", tmp / "proof.psd"
            copy.write_bytes(master)
            del master
            if original:
                photo.write_bytes(original)
            before = PSDImage.open(copy)
            try:
                collector = _collector(before)
            except ValueError:
                if not plate:
                    raise
                scene = scene_source(before)
                if keep and (not isinstance(keep, list) or not 3 <= len(keep) <= 100 or any(
                        not isinstance(point, list) or len(point) != 2 or
                        any(type(v) is not int or not 0 <= v < limit for v, limit in zip(point, before.size))
                        for point in keep)):
                    raise ValueError("Invalid source mask bounds")
            if edit and not scene:
                if not source and (portrait or not any(l.name == "Background | charcoal"
                                                       for l in before.descendants())):
                    import design_layered_review as layers
                    layered = layers.source_state(before, bool(portrait))
                    key = fingerprint([request, "layered-v1"])
                    cache = folder / ("fallback-" + key)
                else:
                    art, old_background = _art(before)
                    if source:
                        bounds = _photo(before, source.original_hash)
                    alternate = _one(before, "Background | charcoal", "pixel").topil(
                        apply_icc=False).convert("RGB").getpixel((0, 0)) == (16, 32, 51)
            del before
            if scene or layered:
                import gc
                gc.collect()
            if cache.exists():
                if cache.is_symlink() or cache.resolve().parent != folder.resolve():
                    raise ValueError("Unexpected cache")
                raw = (cache / result.name).read_bytes()
                if sha256(raw).hexdigest() != (cache / "sha256").read_text():
                    raise ValueError("Cached proof changed")
                result.write_bytes(raw)
            else:
                if scene:
                    render_scene(tmp, template, scene[0][0], plate, keep)
                elif layered:
                    layers.render(tmp, portrait, side)
                else:
                    _render(copy, photo if original else None, result, title,
                            source.subject if source else "", edit, edit and alternate)
                raw = result.read_bytes()
            if len(raw) > 512 * 1024 * 1024:
                raise ValueError("Proof exceeds transfer limit")
            after = PSDImage.open(result)
            if source:
                placed = _photo(after, source.original_hash)
                if edit and placed != bounds:
                    raise ValueError("Photo moved")
            elif not edit:
                lines = [l.text for l in after.descendants() if l.is_visible()
                         and l.kind == "type" and l.name != NUMBER]
                if " ".join(lines).split() != title.split() or any(
                        l.is_visible() and l.kind == "smartobject" and l.name != SEAL
                        for l in after.descendants()):
                    raise ValueError("Unexpected typography proof")
            if scene:
                verify_scene(after, scene, digest_plate)
            elif layered:
                layers.verify(after, layered, digest)
            elif edit:
                preserved, background = _art(after)
                if preserved != art or background == old_background:
                    raise ValueError("Incorrect background edit")
            if not scene and _collector(after) != collector:
                raise ValueError("Original layers changed")
            del after
            inspection = inspect_review(result)
            digest = sha256(raw).hexdigest()
            if sha256(result.read_bytes()).hexdigest() != digest:
                raise ValueError("Inspection changed the file")
            if not cache.exists():
                saved = tmp / "verified"
                saved.mkdir()
                result.rename(saved / result.name)
                (saved / "sha256").write_text(digest)
                saved.rename(cache)
        review = dict(morning_design_job_id=output, upload_intent="new_product",
                      psd_sha256=digest, intended_collections=[])
        if scene:
            review.update(scene_background_sha256=digest_plate, review_status="needs_attention",
                          review_notes="Companion placed the original subject over a generated background. "
                                       "Subject and uniform are unchanged. Check the mask and outstanding edit before publication.")
        if layered:
            note = ("Replaced the portrait using a masked photograph. Verify image rights and mask before publication."
                    if portrait else "Preserved original artwork and applied a contrast adjustment. "
                    "No replacement photograph supplied. Check remaining edits before publication.")
            review.update(review_status="needs_attention", review_notes=note)
        if not edit:
            if source:
                title = product_title(source)
            review.update(design_title=title, athletes=[source.subject] if source else [],
                          source_photographs=[source.source_ref] if source else [],
                          review_notes=("Photoshop composition with approved photo." if source else
                                        "Typography-only Photoshop composition. No athlete photo used."))
            if source:
                review["source_sha256"] = source.original_hash
        return raw, dict(review=review, inspection=inspection,
                         descriptor=dict(name=filename(title[:190]), size=len(raw), content_hash=_hash(raw)))
    except ProcessorBusy:
        return None, {"failure": "photoshop"}
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
        try:
            reason = str(exc)[:120] if type(exc) is ValueError else type(exc).__name__
            (home / ("fallback-" + output + ".log")).write_text(reason, encoding="utf8")
        except OSError:
            pass
        return None, {"failure": "source_required"}
