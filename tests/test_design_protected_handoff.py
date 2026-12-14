from dataclasses import replace
from hashlib import sha256
from io import BytesIO

import pytest
from PIL import Image, ImageDraw
from psd_tools import PSDImage
from psd_tools.api.layers import PixelLayer
from psd_tools.constants import Tag
from psd_tools.psd.descriptor import DescriptorBlock, String

from design_protected_handoff import ApprovedAssets, assemble, creative_prompt, review_pair


def data(image, *args):
    stream = BytesIO()
    image.save(stream, *args)
    return stream.getvalue()


def assets(sport, editable=True):
    doc = PSDImage.new("RGB", (64, 64))
    PixelLayer.frompil(Image.new("RGB", (20, 10), "black"), doc,
                       name="SC_EDITION_PLAQUE", left=40, top=50)
    text = PixelLayer.frompil(Image.new("RGB", (6, 4), "white"), doc,
                              name="SC_EDITION_NUMBER", left=45, top=52)
    if editable:
        desc = DescriptorBlock()
        desc[b"Txt "] = String("1/100")
        text.tagged_blocks.set_data(Tag.TYPE_TOOL_OBJECT_SETTING, text_data=desc, text_version=50,
                                    transform=(1., 0., 0., 1., 45., 52.))
    photo = Image.new("RGB", doc.size, "navy" if sport == "NFL" else "green")
    ImageDraw.Draw(photo).rectangle((15, 12, 19, 21), fill="white")
    mask = Image.new("L", doc.size)
    ImageDraw.Draw(mask).ellipse((5, 5, 32, 38), fill=255)
    bundle = dict(template=data(doc), original=data(photo, "PNG"), mask=data(mask, "PNG"),
                  plate=data(Image.new("RGB", doc.size, "gold"), "PNG"))
    return ApprovedAssets("fixture", "One!", sport, "fixture://photo", "Test only",
                          *(sha256(raw).hexdigest() for raw in bundle.values())), bundle


@pytest.mark.parametrize("sport", ["NFL", "Tennis"])
def test_assembly_and_review(sport):
    job, bundle = assets(sport)
    from morning_design_queue import _job_prompt
    from design_delivery_upload import companion_prompt
    queued = dict(stage=1, id=job.output, kind="manual", section="manual",
                  prompt=_job_prompt(job.output, job.title, "Fixture story", primary_market="USA",
                                     approved_display_title=job.title))
    queued["prompt"] = companion_prompt(queued)
    brief = creative_prompt(job, queued)
    assert "Fixture story" in brief and "Generate the subject" not in brief
    assert "COMPANION REVIEW HANDOFF" in queued["prompt"]
    assert "COMPANION REVIEW HANDOFF" not in brief
    with pytest.raises(ValueError):
        creative_prompt(job, dict(queued, kind="edit"))
    with pytest.raises(ValueError):
        creative_prompt(job, dict(queued, stage=2))
    with pytest.raises(ValueError):
        creative_prompt(job, dict(queued, id="other"))
    assert 'primary_market = "USA"' in brief and "One!" in brief and len(brief) < 2700
    assert len(brief) < len(queued["prompt"]) // 10
    raw = assemble(job, output="fixture", **bundle)
    doc = PSDImage.open(BytesIO(raw))
    assert doc[-1].text == "1/100"
    assert doc.composite(force=True).getpixel((16, 16))[:3] == (255, 255, 255)
    metadata = dict(morning_design_job_id="fixture", upload_intent="new_product",
                    review_status="ready_for_review", findings=["check identity"])
    names, _, value = review_pair(job, bundle, metadata, [f"One! – {sport} Wall Art.upload.json"])
    assert names == (f"One! – {sport} Wall Art - v2.psd", f"One! – {sport} Wall Art - v2.upload.json")
    assert value["review_status"] == "needs_attention" and value["findings"] == metadata["findings"]
    with pytest.raises(ValueError, match="target"):
        review_pair(job, bundle, dict(metadata, morning_design_job_id="other"), [])


@pytest.mark.parametrize("role", ["template", "original", "mask", "plate"])
def test_substitution(role):
    job, bundle = assets("NFL")
    bundle[role] += b"x"
    with pytest.raises(ValueError, match="approval"):
        assemble(job, output="fixture", **bundle)


def test_wrong_template_receipt_or_rights():
    job, bundle = assets("Tennis", editable=False)
    with pytest.raises(ValueError, match="editable"):
        assemble(job, output="fixture", **bundle)
    for invalid in [replace(job, output="other"), replace(job, rights_note="")]:
        with pytest.raises(ValueError, match="evidence"):
            assemble(invalid, output="fixture", **bundle)
