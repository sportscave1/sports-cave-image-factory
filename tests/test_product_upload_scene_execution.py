"""Execution briefs retain authored requirements without competing room libraries."""
import re

import image_factory
import product_upload_lifestyle as lifestyle
from product_upload_scene_execution import CALL_ISOLATION, DEFAULT_MASTER


def actual_pack():
    items = lifestyle.individual_prompt_items(
        image_factory.build_lifestyle_prompt_items('Synthetic edition', 'Motorsport', local_only=True))
    return lifestyle.scene_texts({'run_dir': 'synthetic', 'final_prompt_items': items},
                                lambda name, default: default, lambda name, default: default)


def test_actual_default_handoff_retires_room_libraries_and_retains_selected_scenes():
    texts = actual_pack()
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, texts)
    assert DEFAULT_MASTER in prompt and CALL_ISOLATION in prompt
    assert '# 7. CARD 1 — MAN CAVE SCENE LIBRARY' not in prompt
    assert 'Before creating Card 1, output three complete standalone prompts.' not in prompt
    assert prompt.count('BEGIN IMAGE TOOL BRIEF') == 3
    assert prompt.count(lifestyle.AUTOMATIC_START) == 1
    assert prompt.count(lifestyle.FINISHED_MOCKUPS) == 1
    for index, text in enumerate(texts, 1):
        assert lifestyle.selected_details(text, index) in prompt
    assert len(prompt) < 65_000  # Previous actual default exceeded 95,000 characters.
    assert prompt == lifestyle.compose(lifestyle.INSTRUCTIONS, texts)


def test_each_image_call_is_scoped_to_its_own_room_and_original_reference():
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, actual_pack())
    blocks = re.findall(r'BEGIN IMAGE TOOL BRIEF \d+.*?END IMAGE TOOL BRIEF \d+', prompt, re.S)
    assert len(blocks) == 3
    assert 'functional desk/work surface' in blocks[1]
    assert 'upholstered seating' in blocks[2]
    assert 'industrial converted garage lounge' not in blocks[1]
    assert 'implicit latest-image selection' in prompt
    assert 'ONLY image reference' in prompt
    assert 'at most ONE corrected call' in prompt
    assert 'continue the next independent card' in prompt
    assert 'Native pixel dimensions alone are not a reason to regenerate' in prompt
    assert 'Never repeat an explicit moderation or safety rejection' in prompt


def test_custom_master_and_distinct_per_card_requirements_are_retained():
    custom = lifestyle.INSTRUCTIONS + '\nAuthored master: retain the commissioned brass desk lamp.'
    texts = [f'Selected room: saved room {i}\nSelected camera angle: custom camera {i}\n'
             f'Authored physical specification for card {i}: preserve this exact value.' for i in range(3)]
    prompt = lifestyle.compose(custom, texts)
    assert 'Authored master: retain the commissioned brass desk lamp.' in prompt
    for text in texts:
        assert text in prompt
    master = 'Entirely authored master: retain special low light and the tool approval requirement.'
    assert master in lifestyle.compose(master, texts)


def test_nonidentical_shared_template_customisation_is_never_deduplicated():
    from sports_cave_prompt_blocks import SPORTS_CAVE_GLOBAL_PHOTOGRAPHIC_REALISM_BLOCK as block
    custom = block.replace('GLOBAL PHOTOGRAPHIC REALISM RULES', 'AUTHORED OFFICE PHOTOGRAPHIC RULES')
    texts = [f'Saved room {i}\n' + (custom if i == 1 else block) for i in range(3)]
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, texts)
    assert 'AUTHORED OFFICE PHOTOGRAPHIC RULES' in prompt
    assert prompt.count('GLOBAL PHOTOGRAPHIC REALISM RULES - MANDATORY') == 2
