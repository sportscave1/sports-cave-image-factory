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


def _render(master, original, destination, source, edit):
    from scripts.design_processor import run
    request = dict(master=str(master), photo=str(original), destination=str(destination),
                   title=source.title, subject=source.subject, edit=edit)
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
    folder = home / output
    try:
        approval, source = read_approval(home)
        if source.output != output or source.title != request.get("title") or folder.resolve().parent != home.resolve():
            raise ValueError("Wrong job")
        original = (folder / "original.png").read_bytes()
        if sha256(original).hexdigest() != source.original_hash:
            raise ValueError("Source changed")
        png(original, "RGB")
    except (OSError, KeyError, TypeError, ValueError):
        return None, {"failure": "photo_required"}

    edit = request["edit"]
    try:
        if edit:
            master = _review_source(request["source"], exports.parent)
        else:
            master = template.read_bytes()
            if sha256(master).hexdigest() != MASTER:
                raise ValueError("Master changed")
        # A network retry reuses the same verified bytes. Photoshop saves include
        # timestamps, so a fresh save would conflict with an interrupted transfer.
        key = fingerprint([approval, request, "photoshop-v1"])
        cache = folder / ("fallback-" + key)
        with TemporaryDirectory(prefix="sc-blocked-", dir=folder) as temp:
            tmp = Path(temp)
            copy, photo, result = tmp / "source.psd", tmp / "approved.png", tmp / "proof.psd"
            copy.write_bytes(master)
            del master
            photo.write_bytes(original)
            before = PSDImage.open(copy)
            collector = _collector(before)
            if edit:
                bounds = _photo(before, source.original_hash)
                _one(before, "Background | charcoal", "pixel")
            del before
            if cache.exists():
                if cache.is_symlink() or cache.resolve().parent != folder.resolve():
                    raise ValueError("Unexpected cache")
                raw = (cache / result.name).read_bytes()
                if sha256(raw).hexdigest() != (cache / "sha256").read_text():
                    raise ValueError("Cached proof changed")
                result.write_bytes(raw)
            else:
                _render(copy, photo, result, source, edit)
                raw = result.read_bytes()
            after = PSDImage.open(result)
            placed = _photo(after, source.original_hash)
            if _collector(after) != collector or (edit and placed != bounds):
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
        title = source.title if edit else product_title(source)
        review = dict(morning_design_job_id=output, upload_intent="new_product",
                      design_title=title, athletes=[source.subject], source_photographs=[source.source_ref],
                      source_sha256=source.original_hash, psd_sha256=digest,
                      review_status="needs_attention", intended_collections=[],
                      review_notes="Photoshop fallback after blocked image generation. Check composition and metadata before publishing.")
        if edit:
            review.pop("design_title")  # Keep the exact title in the selected handoff.
        return raw, dict(review=review, inspection=inspection,
                         descriptor=dict(name=filename(title), size=len(raw), content_hash=_hash(raw)))
    except ProcessorBusy:
        return None, {"failure": "photoshop"}
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return None, {"failure": "source_required"}
