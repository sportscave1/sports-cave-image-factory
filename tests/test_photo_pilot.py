from uuid import uuid4

import design_delivery_upload as delivery
import design_photo_prompt as photo
import morning_design_queue as queue
from home_morning_brief_actions import _prompt


def test_nfl_survives_claim_and_preserves_handoff():
    key = str(uuid4())
    title = "Supplied Title"
    brief = "Moment or hook: Throwing\n\nSport: NFL\nStudy"
    prompt = queue._job_prompt(key, title, brief, primary_market="USA", approved_display_title=title)
    job = dict(id=key, section="manual", title=title, prompt=prompt, stage=1)
    assert queue._waiting_prompt(job) == prompt
    assert prompt.count(photo.MAIN) == prompt.count(photo.SPORT_CHECKS["nfl"]) == 1
    assert f'exact supplied title "{title}"' in prompt
    assert "Primary market = USA" in prompt
    assert "ATHLETE_PHOTO" in prompt and "SOURCE_ALIGNED" in prompt
    legacy = queue._job_prompt(str(uuid4()), title, "Other sport", approved_display_title=title)
    assert legacy.partition("AUTOMATIC DESIGN QUEUE RECEIPT")[2].replace(
        legacy.split('morning_design_job_id = "')[1].split('"')[0], key
    ) == prompt.partition("AUTOMATIC DESIGN QUEUE RECEIPT")[2]
    handoff = delivery.instructions(dict(job, prompt=legacy))
    outbound = delivery.companion_prompt(dict(job, prompt=prompt + handoff))
    assert outbound.endswith(handoff)
    assert outbound.count(delivery.EXPORT_MARKER) == 1
    assert f'morning_design_job_id = "{key}"' in outbound


def test_no_unrelated_sports():
    for brief in ("NFL mentioned in passing", "Sport: Football", "Sport: Cricket", "Sport: "):
        assert photo.creative_prompt("Title", brief, "USA").endswith(photo.MAIN)


def test_other_jobs_still_use_original_prompt():
    title, brief = "Bryce Young", "Sport: Basketball"
    prompt = queue._job_prompt(str(uuid4()), title, brief, approved_display_title=title)
    assert prompt.split("\n\nAUTOMATIC DESIGN QUEUE RECEIPT")[0] == _prompt(title, brief, approved_display_title=title)
    assert photo.HEADING not in prompt


def test_nfl_recommendation_uses_sport_and_explores_titles():
    from unittest.mock import Mock
    cur = Mock()
    item = dict(title="The Drive", subject="Verified passer", recommendation="Last possession", sport="NFL", markets=["USA"])
    queue.insert_suggestion(cur, "2026-12-15", "design_recommendations", item)
    key, _, section, title, prompt = cur.execute.call_args.args[1]
    assert prompt.count("NFL collector background") == 1
    assert "Darken only the surroundings" in prompt
    assert "one subtle abstract motif" in prompt
    assert "the player must draw the eye first" in prompt
    assert "Leave the athlete pixels untouched" in prompt
    assert prompt.count("NFL limited-edition lettering and plaque") == 1
    assert 'exact supplied title' not in prompt
    assert "The Drive" in prompt and "Verified passer" in prompt
    assert prompt.count(photo.NEW_DESIGN_TITLE_GUIDANCE) == 1
    assert prompt.index(photo.NEW_DESIGN_TITLE_GUIDANCE) < prompt.index(photo.MAIN)
    assert "use the athlete's name" not in prompt
    assert "shared centre or edge" in prompt and "brushed-foil" in prompt
    assert "SC_EDITION_NUMBER" in prompt and "001 / 100" in prompt
    assert queue._waiting_prompt(dict(id=key, section=section, title=title, prompt=prompt)) == prompt


def test_freeform_nfl_and_unrelated_notes():
    brief = "**USER-REQUESTED NEW DESIGN**\nDesign a piece for a player\nLeague: nfl"
    prompt = queue._job_prompt(str(uuid4()), "Design a piece for a player", brief)
    assert prompt.startswith(photo.HEADING)
    assert 'exact supplied title "Design' not in prompt
    assert not photo.is_nfl(brief, "Ice Hockey")
    assert not photo.is_nfl("Sport: College Football")
    assert not photo.is_nfl("NFL mentioned in a comparison")


def test_new_design_outbound_title_and_photo_rules_and_legacy_retry():
    import re
    key = str(uuid4())
    brief = "Use an authorised portrait. His name is the enduring title. Check commercial rights. Keep the era."
    for sport in ("NFL", "NBA"):
        prompt = queue._job_prompt(key, "Example Player", brief, sport=sport)
        job = dict(id=key, section="manual", title="Example Player", stage=1, prompt=prompt)
        outbound = delivery.companion_prompt(job)
        assert not re.search("authori[sz]ed|commercial|name is the enduring title", outbound, re.I)
        assert "Keep the era." in outbound and "25–35%" in outbound
        assert "cinematic Sports Cave title" in outbound and "PHOTO_SOURCE_UNAVAILABLE" in outbound
        if sport == "NFL":
            assert "A shared photograph is optional" in outbound
            old = (photo.HEADING + "Queue label: Example Player\n**STORY-LED COLLECTOR TITLES**\n"
                   "Old rules\nPrimary market = USA\n" + brief +
                   "\n\nWork through this authorised job continuously.\nNFL collector background"
                   "\n\nAUTOMATIC DESIGN QUEUE RECEIPT\nQueue output receipt: " + key + "\n")
            updated = photo.upgrade_waiting(old)
            assert "25–35%" in updated and "Keep the era." in updated and "Old rules" not in updated
            assert updated.endswith(key + "\n") and photo.upgrade_waiting(updated) == updated
