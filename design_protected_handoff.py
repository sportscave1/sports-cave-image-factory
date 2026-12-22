"""Local Companion assembler. No network or production credentials.

The caller must obtain the approved hashes independently of Studio and scope them
to one output. A self-declared hash in a chat attachment is never that approval.
"""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import re

from PIL import Image, ImageChops
from psd_tools import PSDImage
from psd_tools.api.layers import PixelLayer, TypeLayer
from psd_tools.constants import Resource, Tag

from design_protected_photo import place_original, verify_original
from product_upload_lifecycle import filename

MASTER = "90587de290ac0b7bdc2e6e0021d922044a42112606af3e2dfb98033bd86cd749"
MASTER_LAYERS = ("SC_EDITION_MATTING", "grunge_overlay_2", "SC_EDITION_PLAQUE",
                 "SC_EDITION_NUMBER", "Cinematic-Overlay", "grunge_overlay_1")


@dataclass(frozen=True)
class ApprovedSource:
    output: str
    title: str
    subject: str
    source_ref: str
    rights_note: str
    template_hash: str
    original_hash: str


@dataclass(frozen=True)
class ApprovedAssets(ApprovedSource):
    """Validated returns after the separate creative step."""
    mask_hash: str
    plate_hash: str


def creative_prompt(job, queued):
    """Adapt an unsubmitted title-locked Home job only after asset negotiation."""
    from design_collector_titles import APPROVED_DISPLAY_TITLE
    from morning_design_queue import _output_key
    prompt = queued["prompt"]
    if (queued["stage"] != 1 or queued.get("kind", queued.get("section")) in (None, "edit", "refresh")
            or not all(v.strip() for v in (job.source_ref, job.rights_note, job.subject, job.title))
            or not prompt.startswith("Sports Cave event: " + job.title + "\n\n")
            or APPROVED_DISPLAY_TITLE + job.title + "\n\n" not in prompt
            or _output_key(queued) != job.output):
        raise ValueError("Expected a matching approved new design")
    _, start, tail = prompt.partition("**Source brief — research context, not artwork copy**\n\n")
    brief, end, _ = tail.partition("\n\n**1. Research the story, sources and master**")
    if not start or not end or not brief.strip():
        raise ValueError("Missing original brief")
    market = re.search(r' Include primary_market = "(AUS|USA|UK|CA|CAN|NZ)" in the design JSON for downstream ad targeting\.', prompt)
    return f"""Sports Cave new design · morning_design_job_id = "{job.output}"
Use the exact display title on the artwork
{job.title}

{brief}
Follow SPORTS-CAVE-LIMITED-EDITION-COLLECTOR-DESIGNS.txt. Keep the verified venue, sport-specific equipment, badge clearance and 3% inset. No signatures or invented markings. Retain the story, canonical sport, league, teams, athletes, and collections with the job.{market[0] if market else ''}
Verify the dated story, {job.subject}, and source {job.source_ref}. Work continuously under the existing collector and visual QA standards. Compose a print-ready background plate with the approved typography, safe border and space for the original photograph and plaque. Generate surroundings only. Never generate, repaint or substitute an athlete. Supply the plate and separate editable grayscale mask for the approved source. Stop on missing assets and preserve completed work.
Use the supplied 2835 × 2004 RGB PNG from the project with SHA-256 {job.original_hash}. Verify the digest before masking. Keep the source at its original position. Reserve x212–789, y1681–1869 for the plaque. Inspect a local composite at 100% and 250 px for likeness, pose, kit, contact, halos, text, hierarchy and clearance. Complete checks internally. Return only the file table and receipt on success.
Return private Library links in a filename/link table for {job.output}.mask.png (8-bit grayscale), {job.output}.plate.png (opaque RGB, no people) and {job.output}.upload.json. Include morning_design_job_id, upload_intent="new_product", design_story, sport, league, teams, athletes, intended_collections, mask_sha256 and plate_sha256 in JSON. Never invent IDs. If blocked, preserve work and report SC_DESIGN_BLOCKED: with the reason. Otherwise finish with
SC_DESIGN_FILES: {job.output}"""


def _template(doc, production=False):
    layers = {layer.name: layer for layer in doc}
    if production:
        if tuple(layer.name for layer in doc) != MASTER_LAYERS or doc.size != (2835, 2004):
            raise ValueError("Wrong design master")
    elif len(doc) != 2 or set(layers) != {"SC_EDITION_NUMBER", "SC_EDITION_PLAQUE"}:
        raise ValueError("Expected the exact collector pair")
    number, plaque = layers["SC_EDITION_NUMBER"], layers["SC_EDITION_PLAQUE"]
    if (not isinstance(number, TypeLayer) or not number.text.strip()
            or plaque.kind != ("smartobject" if production else "pixel")):
        raise ValueError("Expected editable edition text and original plaque")
    if not all(layer.is_visible() and layer.opacity == 255 for layer in (number, plaque)):
        raise ValueError("Hidden collector layer")
    if not (0 <= plaque.left <= number.left < number.right <= plaque.right <= doc.width and
            0 <= plaque.top <= number.top < number.bottom <= plaque.bottom <= doc.height):
        raise ValueError("Number outside plaque")
    return (doc.size, doc.depth, doc.color_mode, doc.image_resources.get_data(Resource.ICC_PROFILE),
            number.tagged_blocks[Tag.TYPE_TOOL_OBJECT_SETTING].tobytes(),
            tuple(doc.image_resources[key].tobytes() for key in
                  (Resource.RESOLUTION_INFO, Resource.GRID_AND_GUIDES_INFO) if key in doc.image_resources),
            tuple((layer.name, layer.kind, layer.bbox, layer.visible, layer.opacity,
                   sha256(layer.topil(apply_icc=False).tobytes()).digest()) for layer in doc))


def assemble(job, *, output, template, original, mask, plate):
    """One pre-positioned RGB source. Reject unsupported masters or layouts."""
    if output != job.output or not all(s.strip() for s in
            (output, job.title, job.subject, job.source_ref, job.rights_note)):
        raise ValueError("Missing job, source or rights evidence")
    for raw, digest in ((template, job.template_hash), (original, job.original_hash),
                        (mask, job.mask_hash), (plate, job.plate_hash)):
        if sha256(raw).hexdigest() != digest:
            raise ValueError("Asset differs from independent approval")
    doc = PSDImage.open(BytesIO(template))
    production = job.template_hash == MASTER
    if production:
        for layer in doc:
            if layer.name not in ("SC_EDITION_NUMBER", "SC_EDITION_PLAQUE"):
                layer.visible = False
    expected = _template(doc, production)
    photo, matte, background = (Image.open(BytesIO(raw)) for raw in (original, mask, plate))
    if doc.depth != 8 or doc.color_mode.name != "RGB" or background.mode != "RGB" or any(
            image.size != doc.size for image in (photo, matte, background)):
        raise ValueError("Incompatible plate, photo or template")
    if photo.mode != "RGB" or any("transparency" in image.info for image in (photo, matte, background)):
        raise ValueError("Expected opaque source and separate mask")
    if matte.mode != "L" or matte.getextrema() != (0, 255):
        raise ValueError("Missing silhouette")
    for layer in doc:
        if layer.visible and matte.crop(layer.bbox).getbbox():
            raise ValueError("Collector layers obscure athlete")
    base = PixelLayer.frompil(background, doc, name="Background")
    athlete = place_original(doc, photo, matte, "Verified original")
    doc.insert(0, base)
    doc.insert(1, athlete)
    saved = BytesIO()
    doc.save(saved)
    reopened = PSDImage.open(BytesIO(saved.getvalue()))
    if len(reopened) != len(doc) or reopened[1].name != athlete.name:
        raise ValueError("Unexpected layer stack")
    verify_original(reopened, photo, matte, athlete.name)
    rendered = reopened.composite(force=True, apply_icc=False).convert("RGB")
    expected_pixels = Image.composite(photo, background, matte)
    delta = ImageChops.difference(rendered, expected_pixels)
    if any(high > 1 for _, high in ImageChops.multiply(delta, matte.convert("RGB")).getextrema()):
        raise ValueError("Rendered athlete differs from approved composition")
    del reopened[0]
    del reopened[0]
    if _template(reopened, production) != expected:
        raise ValueError("Saved template changed")
    return saved.getvalue()


def product_title(job):
    from product_title_rules import title_state
    title = f"{job.title} – {job.subject} Wall Art"
    if not title_state(title, require_format=True)["valid"]:
        raise ValueError("Website title requires review")
    return title


def review_pair(job, bundle, metadata, occupied):
    """Plan a create-only pair. The transfer store must persist this allocation."""
    if (metadata.get("morning_design_job_id") != job.output or metadata.get("upload_intent") != "new_product"
            or metadata.get("existing_shopify_product_id") or metadata.get("design_origin") == "designs_to_refresh"):
        raise ValueError("Wrong Review target")
    title = product_title(job)
    stem = filename(title)[:-4]
    taken = {name.casefold() for name in occupied}
    for version in range(1, 1001):
        base = stem if version == 1 else f"{stem} - v{version}"
        names = (base + ".psd", base + ".upload.json")
        if taken.isdisjoint(name.casefold() for name in names):
            psd = assemble(job, output=metadata["morning_design_job_id"], **bundle)
            # The model supplies design facts only. Neither delivery nor signing approves publication.
            facts = {k: v for k, v in metadata.items() if k not in ("review_status", "review_notes", "rights_notes")}
            return names, psd, dict(facts, design_title=title, display_title=job.title,
                               source_reference=job.source_ref, source_photographs=[job.source_ref],
                               rights_note=job.rights_note, master_sha256=job.template_hash,
                               source_sha256=job.original_hash, psd_sha256=sha256(psd).hexdigest())
    raise ValueError("No free Review pair")
