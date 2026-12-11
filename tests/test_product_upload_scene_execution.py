"""Execution overlays retain the owner's newer three-slot/advisory rules."""
from product_upload_scene_execution import generation_rules, CREATIVE_FEEDBACK, IMAGE_BUDGET


def test_old_quality_rejection_becomes_advisory_without_losing_authored_requirements():
    saved = ('Selected room: oak study\nKeep the blue walls and 92 cm width.\n'
             'If the output has a material issue, record it and leave that role pending without another '
             'image-generation call; preserve accepted cards and continue the next independent card.')
    text = generation_rules(saved)
    assert 'Keep the blue walls and 92 cm width.' in text
    assert CREATIVE_FEEDBACK in text
    assert 'record it and leave that role pending' not in text


def test_retired_old_attempt_inventory_is_not_restored():
    text = generation_rules('Authored scene.\nFIRST — INVENTORY VERIFIED WORK BEFORE ANY IMAGE CALL\n'
                            'Read old files.\nEND VERIFIED WORK INVENTORY\n'
                            'SAME OPERATION — RESUME THE EXISTING THREE-IMAGE BUDGET\n'
                            'Stop.\nEND SAME OPERATION RECOVERY')
    assert 'Authored scene.' in text and 'Read old files.' not in text and 'Stop.' not in text


def test_one_call_per_role_in_order_without_render_retries():
    assert 'exactly THREE image-generation requests in sequence' in IMAGE_BUDGET
    positions = [IMAGE_BUDGET.index(f'{n}. {role}: request ONE standalone image and wait for the result.')
                 for n, role in enumerate(('Man Cave', 'Office', 'Living Room'), 1)]
    assert positions == sorted(positions)
    assert 'Do not batch the calls, generate variations, retry image generation' in IMAGE_BUDGET
    assert 'explicitly attach ONLY the ORIGINAL supplied framed artwork' in IMAGE_BUDGET
    assert 'Do not send the other room briefs or the upload workflow to the image tool' in IMAGE_BUDGET
    assert 'Actual tool safety decisions and required approvals still apply' in IMAGE_BUDGET


def test_cached_budget_is_replaced_instead_of_keeping_conflicting_retry_rules():
    saved = ('Saved room: ivory library.\nIMAGE GENERATION LIMIT — OLD\n'
             'One pre-start retry allowed.\nEND IMAGE GENERATION LIMIT\nKeep the brass lamp.')
    migrated = generation_rules(saved)
    assert migrated.count(IMAGE_BUDGET) == 1
    assert 'pre-start retry allowed' not in migrated
    assert 'Saved room: ivory library.' in migrated and 'Keep the brass lamp.' in migrated
    assert generation_rules(migrated) == migrated
