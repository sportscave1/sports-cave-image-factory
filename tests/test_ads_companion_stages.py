import re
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
        frozen = original.split(f"GROUP {i} ")[1].split("\nAD COPY\n")[0].strip()
        for line in frozen.splitlines():
            if line.startswith("Camera:"):
                assert line.split(": ", 2)[1] == prompt.split("Camera: ")[1].split(":")[0]
            elif line.startswith("SCENE:"):
                assert line.split(" GLAZING:")[0] in prompt
            else:
                assert line in prompt
        assert prompt.count("META HEADLINE — copy/display/CSV only") == (3 if i == 1 else 0)
    final = plan[-1]["prompt"]
    assert plan[-1]["text_only"] and "IMAGE GENERATION PROMPT" not in final
    assert "SC_AD_READY: " + value["upload"] in final
    for name in [*ads.COVERS.values(), "ad_copy.csv"]:
        assert ": " + name in final
    assert "/fixture/" not in final
    assert original.split("Exact column order:")[1].split("INSTANT EXPERIENCE SETUP")[0] in final
    assert value["result"]["master_prompt"] == original


@pytest.mark.parametrize("country", ["Australia", "USA", "Canada", "UK", "New Zealand"])
def test_pane_and_shadow_are_resolved_once_per_cover(country):
    value = fixture(country)
    plan = stages.build(value)
    assert stages.build(value) == plan
    shots = [s["prompt"] for s in plan["stages"][:3]]
    treatments = set()
    for i, shot in enumerate(shots, 1):
        assert shot.count("GLAZING: Clear premium glass with") == shot.count("contact shadow") == 1
        assert "translucent" in shot and "main light" in shot and "seal" in shot
        assert shot.count("clearly visible at thumbnail size") == 1
        assert "a fifth of the pane, even head-on" in shot and "luminous edge" in shot
        assert "translucent and peripheral" not in shot
        assert "peripheral window reflection" not in shot and "VISIBLE PREMIUM GLASS" not in shot
        assert "Keep it small" not in shot and "GLAZING CHECK" not in shot
        assert ("life-size" in shot) == (i == 3)
        assert ("145 cm" in shot) == ("pool cues" in shot)
        choices = [r for r in stages._REFLECTIONS if r in shot]
        assert len(choices) == 1
        treatments.update(choices)
    assert len(treatments) == 3
    assert "Camera: FRONT: camera centred" in shots[1]
    angles = re.findall(r"Camera: (LEFT|RIGHT): view from (\d+)°", "\n".join(shots))
    assert len(angles) == 2 and angles[0][0] != angles[1][0] and angles[0][1] != angles[1][1]
    assert "GLAZING:" not in plan["stages"][3]["prompt"]
    assert "private ChatGPT Library" in plan["stages"][3]["prompt"]


def test_legacy_cue_rack_stays_full_length_and_unglazed_products_stay_unglazed():
    room = "SCENE: Room 3 — PERIPHERAL CUE: peripheral cue rack secured to a background wall."
    shot = stages._photograph(room + " GLAZING: previous treatment. Keep it small.", 3, "daylight", 14)
    assert "145 cm" in shot and "Keep it small" not in shot and "Crop it" in shot
    bare = stages._photograph(room + " GLAZING: Verified unframed or unglazed: no added glazing.", 3, "daylight", 14)
    assert "without adding a pane" in bare and "Clear premium glass" not in bare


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
@pytest.mark.parametrize("approved", [(1, 2), (1,), ()])
@pytest.mark.parametrize("source", ["new_ads", "creative_refresh"])
def test_staged_handoff_requires_full_new_ads_pack(monkeypatch, returned, approved, source):
    from types import SimpleNamespace
    import ads_companion_controls
    import ads_attachment_repair
    import ads_partial_delivery
    import meta_posting_jobs
    value = fixture("Canada")
    url = ads.PROJECT.removesuffix("/project") + "/c/" + str(uuid4())
    value.update(source=source, chat_url=url, cover_index=0, stage="generating", last_chat_activity_at=10**10, folder="/fixture")
    monkeypatch.setattr(ads, "write", lambda *_: None)
    monkeypatch.setattr(ads, "_post_request", lambda *_: pytest.fail("no incomplete posting"))
    monkeypatch.setattr(ads_companion_controls, "stopped", lambda *_: False)
    monkeypatch.setattr(ads_attachment_repair, "advance", lambda *_: pytest.fail("do not regenerate"))
    def run(index, **proof):
        event = dict(state="submitted", ad_outcomes=True, chat_url=url, generating=False, finished=True,
                     cover_stage=dict(id=stages.stage_id(value["upload"], index), index=index, **proof))
        return ads._step("fixture", value, {"stage": 6}, event, 0)
    assert run(0, unavailable=True, image=True, complete=False)["cover_stage"]["index"] == 0
    assert run(0, unavailable=True, image=returned, reviewFailed=returned, complete=False)["cover_stage"]["index"] == 1
    assert run(0, image=True, complete=True)["cover_stage"]["index"] == 1
    for i in (1, 2):
        assert run(i, image=i in approved, complete=i in approved, unavailable=i not in approved)["cover_stage"]["index"] == i+1
    delivery = run(3, submitted=True)
    names = [list(ads.COVERS.values())[i] for i in approved]
    assert set(delivery["missing"]) == {"ad_copy.csv", *names}
    assert delivery['repair'] is None
    assert run(3, submitted=True)['missing'] == delivery['missing']
    value["artifacts"] = {name:dict(id=name, rev="1", hash=name, size=1) for name in delivery["missing"]}
    posted = []
    if approved:
        def build(current):
            assert [name for route,name in ads_partial_delivery.posting_routes(current)] == names
            return SimpleNamespace(submission_id=ads._posting_id(current['upload']))
        monkeypatch.setattr(ads, "_post_request", build)
        results = [dict(index=i+1, expected_ad_count=len(approved), meta_ad_id=str(i+1),
                        meta_ad_configured_status='PAUSED') for i in range(len(approved))]
        monkeypatch.setattr(meta_posting_jobs, "JOBS", SimpleNamespace(
            submit=lambda req: posted.append(req.submission_id) or req.submission_id,
            snapshot=lambda _: dict(status='COMPLETE', ad_type='Instant Experience', ad_results=results)))
    assert run(3, submitted=True) == {}
    assert value["blocked_collection"]["state"] == "saved"
    if not approved or source == "new_ads":
        assert value['stage'] == 'failed' and not value.get("partial_posting") and not posted
    else:
        assert value['stage'] == 'complete' and value['partial_posting']
        assert posted == [ads._posting_id(value['upload'])]
        assert ads.public(value)['label'].startswith('1 Meta ad created' if len(approved)==1 else '2 Meta ads created')


def test_project_and_messages_share_the_same_single_pass_and_export_sequence():
    from pathlib import Path

    project = (Path(__file__).resolve().parents[1] / "docs/meta_ads_project/PROJECT_INSTRUCTIONS.txt").read_text(encoding="utf8")
    assert "Make one image call" in project
    assert "correction allowance" not in project and "Never pass a changed product" not in project
    assert "Companion sends the next message" in project
    assert "End each image turn with exactly one matching status line" in project
    assert "only when a non-staged brief explicitly supplies them" in project
    assert "Generate three separate covers in order" not in project
    assert "4/4. Export only." in project
    assert "Use supplied player and team names naturally" in project

    value = fixture("Canada")
    stages_sent = stages.build(value)["stages"]
    for index, turn in enumerate(stages_sent[:3], 1):
        prompt = turn["prompt"]
        assert f"Generate ONLY image {index} in this turn." in prompt.splitlines()[1]
        assert "Generate once." in prompt.splitlines()[1]
        assert "If an image is returned" in prompt
        for stale in ("Review this cover", "Review the returned draft", "focused correction",
                      "material defect", "inspect again", "estimated pixel difference"):
            assert stale not in prompt
        assert "Never retry a provider refusal" in prompt
        assert "Make one image call" in prompt
        assert prompt.count("SC_AD_UNAVAILABLE: " + turn["id"]) == 1
        assert prompt.splitlines()[-1] == turn["complete"]
        assert ("include the three copy records" in prompt) == (index == 1)
        assert "Reserve A" not in prompt and "Reserve B" not in prompt
    handoff = stages_sent[3]["prompt"]
    assert "Generate no images" in handoff
    assert "never examples in user prompts" in handoff
    assert "Keep all three copy rows" in handoff
    assert "Check each available cover" not in handoff and "rejected drafts" not in handoff
    assert "Leave Dropbox and Meta to Companion" in handoff
    assert "Filename | Download | Original Library link" in handoff
    assert "populated ad_copy.csv individually to your private ChatGPT Library" in handoff
    assert "default location without a folder" in handoff
    assert "Omit the folder field entirely" in handoff and "only the unsaved originals" in handoff
    assert "including ad_copy.csv, when available" not in handoff
    assert "clickable Library link" in handoff
    assert "INSTANT EXPERIENCE SETUP" not in handoff
    assert handoff.splitlines()[-1] == "SC_AD_READY: " + value["upload"]


def test_selected_line_and_physical_evidence_survive_splitting():
    kinds = set()
    for market in ("Canada", "Australia", "UK", "New Zealand", "USA"):
        value = fixture(market)
        master = value["result"]["master_prompt"]
        evidence, = [line for line in master.splitlines() if line.startswith("PHYSICAL PRODUCT EVIDENCE")]
        plan = stages.build(value)["stages"]
        for turn, row in zip(plan[:3], value["result"]["product_metadata"]["instant_experience_footer_selections"], strict=True):
            prompt = turn["prompt"]
            kind = row["footer_second_line_kind"]
            kinds.add(kind)
            assert evidence in prompt
            assert row["footer_second_line"] in prompt.splitlines()[1]
            assert "If kind is" not in prompt
            assert ("CTA type:" in prompt) == (kind == "CTA")
            assert ("Supporting type:" in prompt) == (kind == "FOMO")
            assert "exactly 160 px high" in prompt and "y=864" in prompt
    assert kinds == {"CTA", "FOMO"}


def test_blocked_draft_reports_exact_stage_and_clears_on_progress(monkeypatch):
    monkeypatch.setattr(ads, 'write', lambda *_: None)
    url = ads.PROJECT.removesuffix('/project') + '/c/' + str(uuid4())
    value = dict(fixture(), stage='generating', chat_url=url, cover_index=2,
                 last_chat_activity_at=ads.time.time())
    proof = dict(index=2, id=stages.stage_id(value['upload'], 2), state='attention',
                 blocked='draft_before_send', age=179, complete=False)
    def poll(chat):
        return ads._step('fixture', value, {'stage': 6}, dict(state='submitted', chat_url=chat,
                         finished=True, generating=False, cover_stage=proof), 0)
    poll(url+'x')
    assert not value.get('draft_blocked')
    assert poll(url)['cover_stage']['index'] == 2
    assert ads.public(value)['label'] == 'Draft detected before sending'
    proof['age'] = 180
    poll(url)
    assert 'stalled' in ads.public(value)['label']
    assert 'not sent' in ads.public(value)['detail']
    proof.update(state='uncertain')
    poll(url)
    assert not value.get('draft_blocked')
    proof.clear()
    proof.update(index=2, id=stages.stage_id(value['upload'], 2), image=True, complete=True)
    assert poll(url)['cover_stage']['index'] == 3
    assert not value.get('cover_alert') and not value.get('draft_blocked')


def test_prepared_check_requires_stalled_prepermit_proof(monkeypatch):
    import recovery_companion
    monkeypatch.setattr(ads, 'write', lambda *_: None)
    monkeypatch.setattr(recovery_companion, 'ad_check', lambda *_: 'inspection')
    url = ads.PROJECT.removesuffix('/project') + '/c/' + str(uuid4())
    value = dict(fixture(), stage='generating', chat_url=url, cover_index=1,
                 last_chat_activity_at=ads.time.time())
    proof = dict(index=1, id=stages.stage_id(value['upload'], 1), state='attention',
                 prepared_check=True, age=180, complete=False)
    def poll(**changes):
        event = dict(state='submitted', chat_url=url, finished=True, generating=False,
                     cover_stage=dict(proof, **changes))
        return ads._step('fixture', value, {'stage': 6}, event, 0)['cover_stage'].get('prepared_check')
    assert not poll(age=179)
    assert not poll(id='f'*64)
    assert not poll(blocked='draft_before_send')
    assert not poll(state='uncertain')
    assert not poll(prepared_check=False)
    assert poll() == 'inspection'
    value['posting_id'] = str(uuid4())
    assert not poll()
