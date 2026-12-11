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
    assert len(prompt) < 75_000  # Complete per-role physical requirements; no unresolved tool placeholders.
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
    assert 'at most ONE corrected call' not in prompt
    assert 'exactly THREE image-generation requests' in prompt
    assert 'Request exactly ONE output image in each call' in prompt
    assert 'No automatic correction, variation, alternate, test render' in prompt
    assert 'Missing echoed metadata alone is not a generation failure' in prompt
    assert 'continue the next independent card' in prompt
    assert 'Native pixel dimensions alone are not a reason to regenerate' in prompt
    assert 'Never repeat an explicit moderation or safety rejection' in prompt


def test_each_tool_brief_is_self_contained_without_unresolved_shared_placeholders():
    from sports_cave_physical_realism import BLOCK
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, actual_pack())
    blocks = re.findall(r'BEGIN IMAGE TOOL BRIEF \d+.*?END IMAGE TOOL BRIEF \d+', prompt, re.S)
    for block in blocks:
        assert 'Create ONE standalone square' in block
        assert 'Apply the shared unchanged image-template requirements.' not in block
        assert 'Include the full shared physical scale and frame realism block here.' not in block
        assert 'Dropbox' not in block and 'Shopify' not in block
        assert len(BLOCK.findall(block)) <= 1


def test_every_attempt_generates_three_fresh_rooms_without_prior_inventory():
    from product_upload_scene_execution import IMAGE_BUDGET
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, actual_pack())
    assert 'For EVERY new upload attempt, including a restarted upload' in prompt
    assert 'Do not search previous chats, checkpoints, Dropbox folders or Shopify media before generating' in prompt
    assert 'Generate all three fresh cards first' in prompt
    for retired in ('FIRST — INVENTORY VERIFIED WORK', 'SAME OPERATION — RESUME',
                    'On resume, verify and reuse completed files',
                    'Before each image call, retain a compact local audit',
                    'generate only missing roles'):
        assert retired not in prompt
    assert prompt.count('BEGIN IMAGE TOOL BRIEF') == 3
    assert prompt.count(IMAGE_BUDGET) == 1


def test_pre_start_recovery_is_bounded_and_never_resets_a_started_generation():
    from product_upload_scene_execution import IMAGE_BUDGET
    for master in (lifestyle.INSTRUCTIONS, 'Saved master: preserve the commissioned office.'):
        prompt = lifestyle.compose(master, actual_pack())
        assert prompt.count(IMAGE_BUDGET) == 1
        assert 'Start at most ONE rendering job per role in this attempt' in prompt
        assert 'One narrowly bounded pre-start recovery is allowed per role only' in prompt
        assert 'actual tool result explicitly confirms generation has NOT STARTED' in prompt
        assert 'returns no generation/request ID and returns no image' in prompt
        assert 'Missing IDs or images alone are not evidence' in prompt
        assert 'never applies to a timeout, an uncertain response, a quality failure or a safety rejection' in prompt
        assert 'Preserve this retry count while this same attempt is running' in prompt


def test_saved_generation_retries_are_retired_without_losing_scene_or_physical_details():
    legacy = ('Selected room: commissioned office\nSelected camera angle: right\n'
              'Preserve the brass desk lamp and 92 cm frame width.\n'
              'Correct material errors by regenerating the complete card with the original reference before presenting it.\n'
              'If an output fails, correct the relevant issue before recommending it as final.\n'
              'Final result using the same exact design and frame as the previous image.')
    prompt = lifestyle.compose(legacy, [legacy] * 3)
    assert 'brass desk lamp and 92 cm frame width' in prompt
    assert 'Correct material errors by regenerating' not in prompt
    assert 'If an output fails, correct' not in prompt
    assert 'same exact design and frame as the previous image' not in prompt
    assert 'without another image-generation call' in prompt
    from product_upload_scene_execution import IMAGE_BUDGET
    assert prompt.count(IMAGE_BUDGET) == 1


def test_resolved_room_precedes_generic_visual_rules_in_each_call():
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, actual_pack())
    blocks = re.findall(r'BEGIN IMAGE TOOL BRIEF \d+.*?END IMAGE TOOL BRIEF \d+', prompt, re.S)
    for block in blocks:
        assert block.index('Selected room:') < block.index('Create ONE standalone square')


def test_saved_legacy_office_has_an_explicit_office_anchor_and_no_green_palette_conflict():
    from product_upload_scene_execution import visual_brief
    legacy = ('This version must place the framed artwork in a premium office setting.\n'
              'You may use off-white, warm grey, beige, matte olive-grey, charcoal, concrete, or soft plaster tones.\n'
              'Selected room: As specified in the editable prompt')
    migrated = lifestyle.individual_prompt(legacy)
    block = visual_brief(2, 'Office', migrated)
    assert 'Selected room: Office' in block
    assert 'functional desk/work surface' in block
    assert 'matte olive-grey' not in block
    # A real authored choice wins over the legacy office statement.
    bedroom = migrated.replace('As specified in the editable prompt', 'Minimal bedroom')
    assert 'a bed and restrained bedside furniture' in visual_brief(2, 'Office', bedroom)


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


def test_saved_bedroom_does_not_inherit_living_room_furniture():
    import mockup_product_prompts as scenes
    texts = actual_pack()
    selected = (f'{scenes.MARKER}\nSelected room: Minimal bedroom\n'
                'Selected camera angle: Gently elevated from the right\n'
                f'Selected wall colour: muted taupe plaster\n{scenes.END}')
    texts[2] = scenes.SCENE.sub(lambda _: selected, texts[2])
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, texts)
    block = re.search(r'BEGIN IMAGE TOOL BRIEF 3.*?END IMAGE TOOL BRIEF 3', prompt, re.S).group()
    assert 'a bed and restrained bedside furniture' in block
    assert 'upholstered seating' not in block
    assert 'domestic living/sitting room' not in block
    assert 'Delivery slot: Living Room\nSelected room: Minimal bedroom' in prompt
    assert 'Assigned room category: Living Room' not in prompt
    assert 'slot names and legacy default room examples do not override it' in prompt
    assert selected in block
    assert prompt == lifestyle.compose(lifestyle.INSTRUCTIONS, texts)


def test_authored_cross_slot_rooms_and_physical_settings_remain_authoritative():
    texts = ['Selected room: private music studio\nSelected camera angle: saved camera\nKeep the piano.',
             'Selected room: quiet reading alcove\nUse a chaise and the saved brass lamp.',
             'Selected room: commissioned bedroom\nKeep the saved bed and 92 cm physical width.']
    prompt = lifestyle.compose('Commissioned master: honour these exact settings.', texts)
    blocks = re.findall(r'BEGIN IMAGE TOOL BRIEF \d+.*?END IMAGE TOOL BRIEF \d+', prompt, re.S)
    for text, block in zip(texts, blocks):
        assert text in block
        assert 'Establish the authored room' in block
        assert not any(anchor in block for anchor in ('functional desk/work surface', 'upholstered seating', 'media furniture'))


def test_resolved_scene_wins_over_a_stale_selected_room_outside_its_block():
    import mockup_product_prompts as scenes
    from product_upload_scene_execution import visual_brief
    saved = (f'Selected room: Living Room\n{scenes.MARKER}\n'
             f'Selected room: Hotel-style bedroom suite\n{scenes.END}')
    block = visual_brief(3, 'Living Room', saved)
    assert 'a bed and restrained bedside furniture' in block
    assert 'upholstered seating' not in block
    assert lifestyle.selected_details(saved, 3).startswith('Selected room: Hotel-style bedroom suite;')


def test_legacy_authored_room_without_a_selection_gets_no_slot_furniture():
    from product_upload_scene_execution import visual_brief
    block = visual_brief(2, 'Office', 'Commissioned bedroom with a low oak bed.')
    assert 'Commissioned bedroom with a low oak bed.' in block
    assert 'functional desk/work surface' not in block


def test_saved_retired_inventory_is_removed_without_losing_custom_room():
    from product_upload_scene_execution import generation_rules
    saved = ('Authored room: oak study, blue walls.\n'
             'FIRST — INVENTORY VERIFIED WORK BEFORE ANY IMAGE CALL\n'
             'Read the old checkpoint before generating.\nEND VERIFIED WORK INVENTORY\n'
             'SAME OPERATION — RESUME THE EXISTING THREE-IMAGE BUDGET\n'
             'Do not render again.\nEND SAME OPERATION RECOVERY')
    migrated = generation_rules(saved)
    assert 'Authored room: oak study, blue walls.' in migrated
    assert 'old checkpoint' not in migrated and 'Do not render again' not in migrated


def test_creative_differences_are_advisory_and_do_not_reject_returned_images():
    from product_upload_scene_execution import CREATIVE_FEEDBACK, generation_rules
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, actual_pack())
    assert CREATIVE_FEEDBACK in prompt
    assert 'continue the complete upload workflow without a correction call or quality-approval gate' in prompt
    assert 'A wrong room, damaged product or unusable result leaves that role pending' not in prompt
    assert 'record it and leave that role pending' not in prompt
    assert 'flag oversized, bulky, floating, pasted-on or CGI construction for correction' not in prompt
    assert 'No automatic correction, variation, alternate, test render' in prompt
    assert 'actual tool result explicitly confirms generation has NOT STARTED' in prompt
    assert 'Never repeat an explicit moderation or safety rejection' in prompt
    old = ('Selected room: Office\nKeep my blue walls.\n'
           'If the output has a material issue, record it and leave that role pending without another '
           'image-generation call; preserve accepted cards and continue the next independent card.')
    migrated = generation_rules(old)
    assert 'Keep my blue walls.' in migrated and CREATIVE_FEEDBACK in migrated
    assert 'record it and leave that role pending' not in migrated


def test_each_call_has_an_explicit_nonempty_prompt_and_independent_original_reference():
    prompt = lifestyle.compose(lifestyle.INSTRUCTIONS, actual_pack())
    assert 'For EACH call, supply a non-empty explicit visual prompt' in prompt
    assert 'Never pass a null or empty prompt' in prompt
    assert 'a previous room image is never an editing target or reference' in prompt
    blocks = re.findall(r'BEGIN IMAGE TOOL BRIEF \d+.*?END IMAGE TOOL BRIEF \d+', prompt, re.S)
    assert len(blocks) == 3
    for block in blocks:
        assert 'Create a NEW independent room for this call, not a variation of any earlier room' in block
