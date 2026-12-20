"""Offline fixtures for the Home-to-Design-Studio queue handoff."""
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest

from design_collector_titles import APPROVED_DISPLAY_TITLE, NEW_DESIGN_TITLE_GUIDANCE
from home_design_refresh import _refresh_prompt
from home_morning_brief_actions import _prompt
from morning_design_queue import _waiting_prompt, insert_suggestion


@pytest.mark.parametrize(("section", "selected", "expected"), [
    ("design_recommendations", "At the Buzzer!", "At the Buzzer!"),
    ("manual", "Josh Allen", "Josh Allen"),
    ("design_recommendations", "  ", "Verified Rivals"),
    ("design_recommendations", None, "Verified Rivals"),
])
def test_home_label_does_not_lock_the_artwork(section, selected, expected):
    item = {"subject": "Verified Rivals", "recommendation": "A dated research hook.",
            "markets": ["USA"]}
    if selected is not None:
        item["title"] = selected
    cur = Mock()
    insert_suggestion(cur, "2026-12-14", section, item)
    key, _, _, title, prompt = cur.execute.call_args.args[1]
    assert title == expected
    assert APPROVED_DISPLAY_TITLE not in prompt
    assert item["recommendation"] in prompt
    assert "Verified Rivals" in prompt
    assert prompt.count(NEW_DESIGN_TITLE_GUIDANCE) == 1
    assert prompt.index(NEW_DESIGN_TITLE_GUIDANCE) < prompt.index("**2.")
    assert "Make the collector title the largest lettering" in prompt
    assert "one group at 250 px" in prompt
    assert "continue without pausing for approval" in prompt
    assert _waiting_prompt(dict(id=key, section=section, title=title, prompt=prompt)) == prompt


def test_edit_and_refresh_keep_their_existing_wording_locks():
    edit = _prompt("Existing edition", "Keep the title exactly as printed.", edit={
        "source": {"id": "id:fixture", "rev": "abc", "path_display": "/Review/Fixture.psd"},
        "metadata": {}}, approved_display_title="Unrelated suggestion")
    refresh = _refresh_prompt(dict(title="Existing edition", product_id="123", sessions=40,
                                   suggestion="Improve lighting"), "https://example.test/product")
    assert "Keep the title exactly as printed." in edit
    assert "preserve every unrequested visible element" in edit
    assert "headline wording, spelling and punctuation verbatim" in refresh
    assert APPROVED_DISPLAY_TITLE not in edit and APPROVED_DISPLAY_TITLE not in refresh

@pytest.mark.parametrize("manual", [True, False])
def test_home_selection_preserves_label_and_explores_titles(monkeypatch, manual):
    import home_manual_designs
    import morning_design_queue as queue

    key = str(uuid4())
    title = "Josh Allen" if manual else "At the Buzzer!"
    connection = MagicMock()
    cur = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = {"value": []} if manual else None
    monkeypatch.setattr(queue, "connect", lambda: connection)
    if manual:
        draft = dict(id=key, revision=1, title=title, hook="Dated fixture",
                     market="USA", details="Verified athlete.")
        monkeypatch.setattr(home_manual_designs, "_rows", lambda *a, **kw: [draft])
        monkeypatch.setattr(home_manual_designs, "_receipt",
                            Mock(side_effect=[None, {"job_id": key, "stage": "Pending"}]))
        assert home_manual_designs.change("enqueue", {"id": key, "revision": 1})["added"]
    else:
        item = dict(title=title, subject="Verified athlete", recommendation="Dated fixture")
        section = "design_recommendations"
        day = "2026-12-14"
        key = queue.identity(day, section, item)
        monkeypatch.setattr(queue, "current_suggestions",
                            lambda: [dict(id=key, section=section, date=day, item=item)])
        assert queue.enqueue_selected(key)
    inserted, = [call.args[1] for call in cur.execute.call_args_list
                 if "INSERT INTO morning_design_jobs" in call.args[0]]
    assert inserted[0] == key and inserted[3] == title
    assert NEW_DESIGN_TITLE_GUIDANCE in inserted[4]
    assert APPROVED_DISPLAY_TITLE not in inserted[4]


def test_explicit_approval_skips_selection_and_survives_claim():
    cur = Mock()
    item = dict(title="Walter Payton", subject="Walter Payton", approved_display_title="Sweetness",
                recommendation="Bears tribute", markets=["USA"])
    insert_suggestion(cur, "2026-12-14", "manual", item)
    key, _, section, title, prompt = cur.execute.call_args.args[1]
    assert APPROVED_DISPLAY_TITLE + "Sweetness\n\n" in prompt
    assert NEW_DESIGN_TITLE_GUIDANCE not in prompt
    from design_new_composition import COMPLEMENTARY_IMAGES
    stale = prompt.replace(COMPLEMENTARY_IMAGES, "Old sources")
    upgraded = _waiting_prompt(dict(id=key, section=section, title=title, prompt=stale))
    assert APPROVED_DISPLAY_TITLE + "Sweetness\n\n" in upgraded
    assert _waiting_prompt(dict(id=key, section=section, title=title, prompt=prompt)) == prompt
