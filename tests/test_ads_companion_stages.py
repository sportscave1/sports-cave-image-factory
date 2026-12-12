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
    opening = step(staged_ads=True)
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
