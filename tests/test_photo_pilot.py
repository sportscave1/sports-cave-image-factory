from uuid import uuid4

import design_delivery_upload as delivery
import design_photo_prompt as photo
import morning_design_queue as queue
from home_morning_brief_actions import _prompt


def test_pilot_survives_claim_and_preserves_handoff():
    title = "Supplied Title"
    brief = "Moment or hook: Throwing\n\nSport: NFL\nStudy"
    prompt = queue._job_prompt(photo.PILOT_ID, title, brief, primary_market="USA", approved_display_title=title)
    job = dict(id=photo.PILOT_ID, section="manual", title=title, prompt=prompt, stage=1)
    assert queue._waiting_prompt(job) == prompt
    assert prompt.count(photo.MAIN) == prompt.count(photo.SPORT_CHECKS["nfl"]) == 1
    assert f'exact supplied title "{title}"' in prompt
    assert "Primary market = USA" in prompt
    assert "ATHLETE_PHOTO" in prompt and "SOURCE_ALIGNED" in prompt
    legacy = queue._job_prompt(str(uuid4()), title, brief, approved_display_title=title)
    assert legacy.partition("AUTOMATIC DESIGN QUEUE RECEIPT")[2].replace(
        legacy.split('morning_design_job_id = "')[1].split('"')[0], photo.PILOT_ID
    ) == prompt.partition("AUTOMATIC DESIGN QUEUE RECEIPT")[2]
    handoff = delivery.instructions(dict(job, prompt=legacy))
    outbound = delivery.companion_prompt(dict(job, prompt=prompt + handoff))
    assert outbound.endswith(handoff)
    assert outbound.count(delivery.EXPORT_MARKER) == 1
    assert f'morning_design_job_id = "{photo.PILOT_ID}"' in outbound


def test_no_unrelated_sports():
    for brief in ("NFL mentioned in passing", "Sport: Football", "Sport: Cricket", "Sport: "):
        assert photo.creative_prompt("Title", brief, "USA").endswith(photo.MAIN)


def test_other_jobs_still_use_original_prompt():
    title, brief = "Bryce Young", "Sport: NFL"
    prompt = queue._job_prompt(str(uuid4()), title, brief, approved_display_title=title)
    assert prompt.split("\n\nAUTOMATIC DESIGN QUEUE RECEIPT")[0] == _prompt(title, brief, approved_display_title=title)
    assert photo.HEADING not in prompt
