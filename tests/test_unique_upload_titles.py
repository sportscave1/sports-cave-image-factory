"""Exercise prompt-only title guidance without creating products or running a design job."""
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from design_collector_titles import NEW_DESIGN_TITLE_GUIDANCE
from design_delivery_upload import companion_prompt
from design_protected_handoff import product_title
from home_sports_morning_brief import DESIGN_LABELS
from morning_design_queue import _suggestion_prompt, _waiting_prompt
from product_title_rules import TITLE_GUIDANCE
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
def test_repeated_words_do_not_block_explicit_writes(title):
    for mode in ("SMART", "LIVE", "DRAFT", "UPDATE"):
        assert title in upload(mode, customer_facing_title=title)
    assert title in get_product_upload_prompt(dict(product_name="Cricket", customer_facing_title=title))


@pytest.mark.parametrize("mode", ["SMART", "LIVE", "DRAFT"])
def test_new_upload_uses_title_guidance_without_screening_source_or_seo(mode):
    for field in ("design_name", "product_name", "seo_title"):
        assert DUPLICATE in upload(mode, **{field: DUPLICATE})
    assert DUPLICATE in upload(mode, DUPLICATE + ".psd")
    for title, athletes in (("Mark Scheifele Wall Art", ["Mark Scheifele"]),
                            ("Messi vs Ronaldo", ["Lionel Messi", "Cristiano Ronaldo"]),
                            (VALID, ["Allan Border"])):
        prompt = build(mode, title + ".psd", automatic=True, companion_mapping=True,
                       metadata=dict(design_name=title, athletes=athletes),
                       load=lambda _, default, **kw: default)
        assert title in prompt and TITLE_GUIDANCE in prompt
        assert "use the verified subject followed by Wall Art" in prompt
        assert "stop for review" not in prompt and "Reject any repeated word" not in prompt


def test_protected_design_delivery_and_explicit_edit_do_not_require_a_distinct_title():
    assert product_title(SimpleNamespace(title="Captain Courageous", subject="Allan Border")) == VALID
    assert product_title(SimpleNamespace(title="Allan Border", subject="Allan Border")) == DUPLICATE
    assert VALID in upload("LIVE", design_name=DUPLICATE, customer_facing_title=VALID)
    assert TITLE_GUIDANCE in upload("UPDATE", customer_facing_title=VALID)
    assert "Preserve existing title" in upload("UPDATE", design_name=DUPLICATE)


def test_companion_accepts_a_repeated_shopify_title_for_the_right_publication():
    row = dict(id=str(uuid4()), data={})
    saved = dict(mode="LIVE", files=[], target=None, ready_tag="ready")
    product = dict(title=DUPLICATE, tags=[tag(row["id"]), "ready"], images=[],
                   shopify_product_id="gid://shopify/Product/123", status="ACTIVE",
                   online_store_url="https://example.test/fixture")
    shopify = Mock()
    shopify.fetch_catalog_page.return_value = dict(products=[product])
    assert published_product(row, saved, shopify) == product
    assert published_product(row, dict(saved, mode="UPDATE"), shopify) == product
    row["data"]["customer_facing_title"] = VALID
    assert published_product(row, dict(saved, mode="UPDATE"), shopify) == product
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
        assert "continue delivery" in outbound and "Keep the era." in outbound
        assert "Test [FILM TITLE]" not in outbound
        assert key in outbound


def test_waiting_nfl_rivalry_keeps_faceoff_and_upgrades_the_title_prompt_together():
    from design_rivalry_confrontation import RULES
    key = str(uuid4())
    prompt = _suggestion_prompt(key, dict(title="A vs B", subject="A vs B", sport="NFL",
                                          recommendation="Legendary rivalry", markets=["USA"]))
    legacy = prompt.replace(RULES + "\n\n" + NEW_DESIGN_TITLE_GUIDANCE,
                            "**STORY-LED COLLECTOR TITLES**\n\n" + RULES + "\n\nOld rules\n")
    assert "Old rules" in legacy
    job = dict(id=key, title="A vs B", section="design_recommendations", stage=1, prompt=legacy)
    updated = _waiting_prompt(job)
    assert updated == prompt
    assert updated.count(RULES) == updated.count(NEW_DESIGN_TITLE_GUIDANCE) == 1
