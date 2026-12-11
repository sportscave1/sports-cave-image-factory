"""November24 rollback: creative master and shared three-scene composition."""
import ast
import hashlib
from pathlib import Path
import product_upload_lifestyle as lifestyle
from product_upload_scene_execution import IMAGE_BUDGET, CREATIVE_FEEDBACK


def scenes():
    return ['Selected room: refined whiskey lounge\nSelected camera angle: left\nKeep the oak stool.',
            'Selected room: executive office\nSelected camera angle: straight on\nKeep the writing desk.',
            'Selected room: warm living room\nSelected camera angle: right\nKeep the cream sofa.']


def test_creative_master_literal_matches_november24_snapshot():
    tree = ast.parse(Path(lifestyle.__file__).read_text(encoding='utf-8'))
    node = next(n for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == 'INSTRUCTIONS' for t in n.targets))
    assert hashlib.sha256(node.value.args[0].value.encode()).hexdigest() == 'a47ed954f1141815e5d384e6c72fa2e8a1cc55f0907a97a28815159b103f4f98'


def test_full_november_master_shared_requirements_and_three_individual_scenes():
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, scenes())
    assert 'SHARED REQUIREMENTS FOR ALL THREE IMAGE GENERATION CALLS' in prompt
    assert '# 7. CARD 1 — MAN CAVE SCENE LIBRARY' in prompt
    assert 'Assigned room category: Man Cave' in prompt
    assert 'Assigned room category: Office' in prompt
    assert 'Assigned room category: Living Room' in prompt
    for saved in scenes():
        assert saved in prompt
    assert 'BEGIN IMAGE TOOL BRIEF' not in prompt  # December compiler was rolled back.
    assert 'SEPTEMBER 24 THREE-ROOM WORKFLOW' not in prompt


def test_current_three_image_original_reference_and_nonblocking_rules_remain():
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, scenes())
    assert prompt.count(IMAGE_BUDGET) == 1
    assert CREATIVE_FEEDBACK in prompt
    assert 'Never use a generated room as the reference' in prompt
    assert 'Do not pass null, an empty prompt' in prompt
    assert 'Every new upload attempt generates three fresh rooms' in prompt
    assert 'On resume, verify and reuse completed files' not in prompt
    assert 'A wrong room, damaged product or unusable result leaves that role pending' not in prompt
    assert 'record it and leave that role pending' not in prompt


def test_authored_master_and_physical_overrides_remain_in_the_restored_flow():
    custom = 'Authored master: preserve the commissioned brass desk lamp and 92 cm frame.'
    prompt = lifestyle.compose(custom, scenes())
    assert custom in prompt
    assert 'Keep the writing desk.' in prompt and 'Keep the cream sofa.' in prompt
