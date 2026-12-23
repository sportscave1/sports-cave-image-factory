"""Title style belongs in the prompt, including when upgrading saved templates."""
import pytest

import product_title_rules as titles
from product_upload_prompt_core import apply_product_upload_prompt_updates, get_product_upload_prompt


@pytest.mark.parametrize("existing,mode", [(False, "LIVE"), (False, "DRAFT"), (True, "DRAFT")])
@pytest.mark.parametrize("candidate", ["Mark Scheifele Wall Art", "Michael Jordan — " + "Long descriptive words " * 4])
def test_export_keeps_title_and_guidance_without_validation(existing, mode, candidate):
    metadata = {"product_name": "Verified product", "customer_facing_title": candidate}
    options = dict(update_existing=existing, publication_mode=mode)
    text = get_product_upload_prompt(metadata, **options)
    assert text.count(titles.TITLE_GUIDANCE) == 1
    assert candidate in text and "Existing products are not automatically renamed" in text
    assert apply_product_upload_prompt_updates(text, metadata, **options) == text


def test_saved_title_gate_is_replaced_without_losing_unrelated_instructions():
    saved = f"""Preserve the approved custom instruction.
{titles.START}
MANDATORY GENERATED-TITLE ACCEPTANCE AND SHOPIFY GATE
If no distinct verified headline fits, stop for review.
{titles.END}"""
    updated = titles.apply_rules(saved)
    assert updated.startswith("Preserve the approved custom instruction.")
    assert "stop for review" not in updated and "SHOPIFY GATE" not in updated
    assert titles.TITLE_GUIDANCE in updated
    assert titles.apply_rules(updated) == updated
