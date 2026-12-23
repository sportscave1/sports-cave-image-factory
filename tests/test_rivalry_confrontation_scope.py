from uuid import uuid4

import design_studio_styles as styles
import design_studio_page as page
import morning_design_queue as queue
from design_rivalry_confrontation import MARKER, RULES

DETAILS = {"sport": "NFL", "principal_subject_one": "Patrick Mahomes",
           "principal_subject_two": "Tom Brady"}

def test_new_rivalry_keeps_sources_and_allows_only_scoped_refinement():
    assets = [{"file_path": "mahomes.jpg", "role": "rival_one_photo", "subject_name": "Patrick Mahomes"},
              {"file_path": "brady.jpg", "role": "rival_two_photo", "subject_name": "Tom Brady"}]
    prompt = styles.build_generation_prompt("rivalry_faceoff", "Overtime at Arrowhead", DETAILS, assets)
    assert prompt.count(MARKER) == 1
    assert "near nose-to-nose tension" in prompt and "mahomes.jpg" in prompt and "brady.jpg" in prompt
    assert "exact likeness" in prompt and "single generation" in prompt
    assert styles.finalize_generation_handoff(prompt, include_motorsport=False) == prompt
    assert MARKER in styles.build_harsh_review_prompt("rivalry_faceoff", "Overtime at Arrowhead", DETAILS, assets)
    assert MARKER not in styles.build_generation_prompt("minimalist_hero", "Mahomes solo tribute", DETAILS)
    assert MARKER not in styles.build_generation_prompt("update_existing", "Edit the title", DETAILS)
    assert MARKER in page.build_design_generation_prompt("Mahomes vs Brady face-off")
    assert MARKER not in page.build_design_generation_prompt("Mahomes solo tribute")

def test_automatic_queue_preserves_receipt_and_does_not_change_solo_jobs():
    for sport in ("NFL", "NBA"):
        key=str(uuid4())
        title="Overtime at Arrowhead - Patrick Mahomes vs Tom Brady"
        brief="Create a rivalry face-off collector artwork."
        prompt=queue._job_prompt(key, title, brief, sport=sport, approved_display_title="Overtime at Arrowhead")
        assert prompt.count(MARKER)==1 and key in prompt
        job=dict(id=key, title=title, section="manual", stage=1, prompt=prompt)
        assert queue._waiting_prompt(job)==prompt
        solo=queue._job_prompt(key, "Solo athlete", "A signature moment.", sport=sport)
        assert MARKER not in solo
