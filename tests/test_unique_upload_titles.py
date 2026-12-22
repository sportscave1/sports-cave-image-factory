"""Exercise title checks without creating products or running a design job."""
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from design_collector_titles import NEW_DESIGN_TITLE_GUIDANCE
from design_delivery_upload import companion_prompt
from design_protected_handoff import product_title
from home_sports_morning_brief import DESIGN_LABELS
from morning_design_queue import _suggestion_prompt, _waiting_prompt
from product_title_rules import NO_REPEAT, TitleError, naming_valid, title_state
from product_upload_identity import tag
from product_upload_prompt_core import get_product_upload_prompt
from product_upload_prompts import build
from product_upload_staff_mapping import published_product


DUPLICATE = "Allan Border – Allan Border Wall Art"
VALID = "Captain Courageous – Allan Border Wall Art"


def upload(mode, filename="", **metadata):
    return build(mode, filename, metadata=metadata, load=lambda _, default, **kw: default)


@pytest.mark.parametrize("title", [
    DUPLICATE, "BORDER! – Allan Border Wall Art", "The The Captain – Allan Border Wall Art",
    "The Rivalry – Allan vs Allan Wall Art", "The Wall – Allan Border Wall Art",
    "Iron Will – Allan Border Wall Art Wall Art", "José – JOSE Silva Wall Art",
    "O’Neal – Shaquille O'Neal Wall Art", "Allan-Border – Allan Border Wall Art",
    "Never Again – Never Give Up Wall Art",
])
def test_duplicate_anywhere_blocks_explicit_writes(title):
    assert not naming_valid(title)
    assert title_state(title)["severity"] == "error"
    for mode in ("SMART", "LIVE", "DRAFT", "UPDATE"):
        with pytest.raises(TitleError, match="repeats"):
            upload(mode, customer_facing_title=title)
    with pytest.raises(TitleError, match="repeats"):
        get_product_upload_prompt(dict(product_name="Cricket", customer_facing_title=title))


@pytest.mark.parametrize("mode", ["SMART", "LIVE", "DRAFT"])
def test_new_upload_validates_review_metadata_and_filename(mode):
    for field in ("design_name", "product_name", "seo_title"):
        with pytest.raises(TitleError, match="repeats"):
            upload(mode, **{field: DUPLICATE})
    with pytest.raises(TitleError, match="repeats"):
        upload(mode, DUPLICATE + ".psd")
    with pytest.raises(TitleError, match="only subject names"):
        upload(mode, design_name="Allan Border", athletes=["Allan Border"])
    with pytest.raises(TitleError, match="only subject names"):
        upload(mode, design_name="Messi vs Ronaldo", athletes=["Lionel Messi", "Cristiano Ronaldo"])
    prompt = upload(mode, design_name=VALID, athletes=["Allan Border"])
    assert "reuse the complete supplied title once" in prompt and NO_REPEAT in prompt
    assert NO_REPEAT in upload(mode, "Cricket.psd")


def test_distinct_words_and_explicit_correction_are_allowed():
    assert naming_valid("Borderlands – Allan Border Wall Art")
    assert product_title(SimpleNamespace(title="Captain Courageous", subject="Allan Border")) == VALID
    with pytest.raises(ValueError, match="requires review"):
        product_title(SimpleNamespace(title="Allan Border", subject="Allan Border"))
    assert VALID in upload("LIVE", design_name=DUPLICATE, customer_facing_title=VALID)
    assert NO_REPEAT in upload("UPDATE", customer_facing_title=VALID)
    assert "Preserve existing title" in upload("UPDATE", design_name=DUPLICATE)


def test_companion_cannot_accept_a_repeated_shopify_title_for_new_uploads():
    row = dict(id=str(uuid4()), data={})
    saved = dict(mode="LIVE", files=[], target=None, ready_tag="ready")
    product = dict(title=DUPLICATE, tags=[tag(row["id"]), "ready"], images=[],
                   shopify_product_id="gid://shopify/Product/123", status="ACTIVE",
                   online_store_url="https://example.test/fixture")
    shopify = Mock()
    shopify.fetch_catalog_page.return_value = dict(products=[product])
    with pytest.raises(TitleError, match="Saved Shopify title"):
        published_product(row, saved, shopify)
    assert published_product(row, dict(saved, mode="UPDATE"), shopify) == product
    row["data"]["customer_facing_title"] = VALID
    with pytest.raises(TitleError, match="Saved Shopify title"):
        published_product(row, dict(saved, mode="UPDATE"), shopify)
    product["title"] = VALID
    assert published_product(row, saved, shopify) == product


@pytest.mark.parametrize("sport", ["Cricket", "NFL"])
@pytest.mark.parametrize("label", DESIGN_LABELS)
def test_new_and_waiting_designs_keep_movie_title_through_delivery(label, sport):
    key = str(uuid4())
    subject = "A vs B" if label == "Legendary rivalry" else "Allan Border"
    brief = label + " — His name is the enduring title. Keep the era."
    prompt = _suggestion_prompt(key, dict(title=subject, subject=subject, sport=sport,
                                          recommendation=brief, markets=["USA"]))
    job = dict(id=key, title=subject, section="design_recommendations", stage=1,
               prompt=prompt.replace(NEW_DESIGN_TITLE_GUIDANCE, "**STORY-LED COLLECTOR TITLES**\nOld rules\n"))
    for current in (prompt, _waiting_prompt(job)):
        outbound = companion_prompt(dict(job, prompt=current))
        assert label + " — " in NEW_DESIGN_TITLE_GUIDANCE
        assert outbound.count(NEW_DESIGN_TITLE_GUIDANCE) == 1
        assert "His name is the enduring title" not in outbound
        assert "no repeated words" in outbound and "25–35%" in outbound
        assert "film title is missing" in outbound and "Keep the era." in outbound
        assert key in outbound
