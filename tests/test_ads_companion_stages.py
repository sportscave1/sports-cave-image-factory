from uuid import uuid4

import pytest

import ads_page
import ads_companion_stages as stages
import design_publish_ad as ads


def fixture(country="Australia"):
    job = str(uuid4())
    result = ads_page.build_ads_result_record("Fixture Edition", "MMA", country,
        "Instant Experience", product_metadata={"edition_limit": 100}, variation_token="test")
    return dict(upload=job, result=result, source="new_ads", stage="opening",
                prompt=ads.delivery_prompt(result, "Verified original", "/fixture", job))


@pytest.mark.parametrize("country", ["Australia", "USA"])
def test_frozen_brief(country):
    value = fixture(country)
    original = value["result"]["master_prompt"]
    plan = stages.build(value)["stages"]
    assert len({s["id"] for s in plan}) == 4
    for i, stage in enumerate(plan[:3], 1):
        prompt = stage["prompt"]
        assert prompt.startswith(stage["marker"]) and prompt.endswith(stage["complete"])
        assert len(prompt) < len(original)
        assert "Verified original" in prompt
        assert "Immediately generate Image" not in prompt and "COMPLETED DOWNLOADABLE CSV" not in prompt
        assert prompt.count("IMAGE GENERATION PROMPT") == 1
        assert original.split(f"GROUP {i} ")[1].split("\nAD COPY\n")[0].strip() in prompt
        assert prompt.count("META HEADLINE — copy/display/CSV only") == (3 if i == 1 else 0)
    final = plan[-1]["prompt"]
    assert plan[-1]["text_only"] and "IMAGE GENERATION PROMPT" not in final
    assert "SC_AD_READY: " + value["upload"] in final
    for name in [*ads.COVERS.values(), "ad_copy.csv"]:
        assert "/fixture/" + name in final
    assert original.split("Exact column order:")[1].split("INSTANT EXPERIENCE SETUP")[0] in final
    assert value["result"]["master_prompt"] == original


def test_queue_requires_ordered_evidence_before_collection(monkeypatch):
    value = fixture()
    monkeypatch.setattr(ads, "write", lambda *_: None)
    monkeypatch.setattr(ads, "_prepare", lambda *_: dict(stage="opening"))
    monkeypatch.setattr(ads, "_post_request", lambda *_: None)
    value["stage"] = "preparing"

    def step(**event):
        return ads._step("fixture", value, {"stage": 6}, event, 0)

    assert step() == {}
    assert step(staged_ads=True) == {}
    opening = step(staged_ads=True, ad_outcomes=True)
    assert "prompt" not in opening
    plan = opening["cover_stages"]["stages"]
    url = ads.PROJECT.removesuffix("/project") + "/c/" + str(uuid4())
    for i, stage in enumerate(plan):
        event = dict(state="submitted", chat_url=url, finished=True, generating=False)
        proof = dict(index=i, id=stage["id"], complete=True)
        assert step(**event, cover_stage=proof)["cover_stage"]["index"] == i
        proof.update(image=True, submitted=True)
        assert step(**dict(event, chat_url=url+"x"), cover_stage=proof)["cover_stage"]["index"] == i
        response = step(**event, cover_stage=proof)
        if i < 3:
            assert response["cover_stage"]["index"] == i+1 and "missing" not in response
            assert step(**event, cover_stage=proof) == response
    assert len(response["missing"]) == 4

@pytest.mark.parametrize("market", ["USA", "Australia", "Canada", "UK", "New Zealand"])
@pytest.mark.parametrize("sport", ["NBA", "Formula One"])
def test_only_the_assigned_visual_and_applicable_copy_rules(market, sport):
    value = fixture(market)
    result = ads_page.build_ads_result_record("Legacy Edition – Jordan vs Bryant Wall Art", sport,
        market, "Instant Experience", variation_token="brief")
    master = result["master_prompt"]
    value.update(result=result, prompt=ads.delivery_prompt(result, "Original", "/fixture", value["upload"]))
    plan = stages.build(value)["stages"]
    for number, stage in enumerate(plan[:3], 1):
        prompt = stage["prompt"]
        assert len(prompt) < len(master) * .4
        for stale in ("OUTPUT REVIEW AND DELIVERY", "Return exactly three final covers",
                      "regenerating an image", "SC_AD_BLOCKED", "USA SUPPORTING WORDING",
                      "NAME-FREE", "RESERVE ROOMS", "ad_copy.csv", "CREATIVE_VARIATION_TOKEN"):
            assert stale not in prompt
        assert prompt.count("SCENE: Room") == 1
        assert f"SCENE: Room {number}" in prompt
        summary = prompt.splitlines()[1]
        assert ("First print all three" in summary) == (number == 1)
        assert "Line 1:" in summary and "Line 2:" in summary and len(summary) <= 900
        assert "Use the Baseline 2.0" in prompt
        assert ("race-entry" in prompt) == (number == 1 and sport == "Formula One")
        assert ("[SUBJECT / ATHLETE / TEAM]" in prompt) == (number == 1)
    final = plan[3]["prompt"]
    assert "CONTINUE WITH SUPPORTED CONTENT" not in final
    assert "Upload the three completed covers" not in final
    assert "Exact column order:" in final


@pytest.mark.parametrize("returned", [False, True])
def test_unavailable_slot_never_counts_as_a_cover_or_authorises_incomplete_posting(monkeypatch, returned):
    value = fixture("Canada")
    url = ads.PROJECT.removesuffix("/project") + "/c/" + str(uuid4())
    value.update(chat_url=url, cover_index=0, stage="generating", last_chat_activity_at=10**10, folder="/fixture")
    monkeypatch.setattr(ads, "write", lambda *_: None)
    monkeypatch.setattr(ads, "_post_request", lambda *_: pytest.fail("no incomplete posting"))
    def run(index, **proof):
        event = dict(state="submitted", ad_outcomes=True, chat_url=url, generating=False, finished=True,
                     cover_stage=dict(id=stages.stage_id(value["upload"], index), index=index, **proof))
        return ads._step("fixture", value, {"stage": 6}, event, 0)
    assert run(0, unavailable=True, image=True, complete=False)["cover_stage"]["index"] == 0
    assert run(0, unavailable=True, image=returned, reviewFailed=returned, complete=False)["cover_stage"]["index"] == 1
    assert run(0, image=True, complete=True)["cover_stage"]["index"] == 1
    for i in (1, 2):
        assert run(i, image=True, complete=True)["cover_stage"]["index"] == i+1
    delivery = run(3, submitted=True)
    assert set(delivery["missing"]) == {"ad_copy.csv", *list(ads.COVERS.values())[1:]}
    value["artifacts"] = {name:dict(id=name, rev="1", hash=name, size=1) for name in delivery["missing"]}
    assert run(3, submitted=True) == {}
    assert value["blocked_collection"]["state"] == "saved"
    assert not value.get("partial_posting")
