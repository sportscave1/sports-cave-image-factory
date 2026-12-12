"""Offline scope and workflow preservation for the prompt-only language update."""
import copy
import pytest
from unittest.mock import patch
import ads_page as ads
import ads_prompt_language as language
import ads_ie_copy as writing
from tests.test_ads_copy_optimisation import completed_ad, payload


@pytest.mark.parametrize("market", ["Australia", "USA"])
def test_refresh_keeps_header_and_exact_csv_at_end(market):
    kwargs = dict(product_name="Synthetic Sporting Edition", category="NBA", country=market,
        campaign_type="Instant Experience", variation_token="language-refresh",
        creative_refresh_context={"winning_primary_text":"Synthetic winning collector text",
                                  "winning_headline":"Synthetic winning headline"})
    result = ads.build_ads_result_record(**kwargs)
    prompt = result["master_prompt"]
    assert "NAME-FREE" not in prompt
    assert prompt.startswith(ads.ads_refresh_generation.plan.distinct.VERSION)
    import csv, io
    rows = list(csv.DictReader(io.StringIO(prompt.split("DO NOT RETURN A BLANK TEMPLATE\n")[1])))
    assert len(rows) == 3
    assert tuple(rows[0]) == ads.INSTANT_EXPERIENCE_COPY_CSV_HEADERS


def test_copy_optimisation_is_scoped_and_keeps_saved_data_and_csv():
    for market in ("Australia", "USA"):
        result, workflow = completed_ad("Instant Experience")
        result["country"] = market
        before = copy.deepcopy((result, workflow))
        with patch.object(ads.st, "session_state", {}):
            prompt = ads.build_final_ad_review_copy_prompt(result, workflow)
            _, data = payload(prompt)
            assert data == ads.build_instant_experience_copy_csv(result, copy.deepcopy(workflow))
        assert "NAME-FREE" not in prompt
        assert (result, workflow) == before


def test_google_gets_continuity_without_australian_ie_copy_rule():
    prompt = ads.google_ads.build_google_prompt("Synthetic Edition", "NBA", "Australia", "https://example.com/products/test")
    assert language.CONTINUITY in prompt
    assert "NAME-FREE" not in prompt


def test_rules_leave_prompt_body_and_csv_untouched_and_are_idempotent():
    original = "VERSION\noriginal image workflow\nCSV\na,b\n1,2\n"
    updated = language.apply(original, "Australia", "Instant Experience")
    assert updated.startswith("VERSION\n")
    assert updated.endswith(original.split("\n", 1)[1])
    assert language.apply(updated, "Australia", "Instant Experience") == updated


@pytest.mark.parametrize("market", ["Australia", "AU", "USA", "Canada", "UK", "New Zealand"])
def test_shared_names_and_templates(market):
    product = "The Mentality Legacy Edition – Jordan vs Bryant Wall Art"
    context = ads.resolve_instant_experience_description_context(product, "NBA", country=market)
    assert context["ATHLETE_NAMES"] == ["Jordan", "Bryant"]
    assert context["PRODUCT_NAME"] == product
    prompt = ads.build_ads_prompt(product, "NBA", market, "Instant Experience", variation_token="shared")
    assert prompt.count(language.CONTINUITY) == 1
    assert "NAME-FREE" not in prompt and "USA SUPPORTING WORDING" not in prompt
    assert "Use athlete/team identity internally only" not in prompt
    for slot in ("[SUBJECT / ATHLETE / TEAM]", "[ATHLETE / TEAM / MOMENT]", "[PRODUCT / SUBJECT / MOMENT]"):
        assert slot in prompt
    assert "Empty ATHLETE_NAMES does not erase a name" in prompt
