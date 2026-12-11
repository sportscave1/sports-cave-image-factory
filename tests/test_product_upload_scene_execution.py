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


def test_one_render_per_role_with_only_explicit_prestart_recovery():
    assert 'exactly THREE image-generation requests' in IMAGE_BUDGET
    assert 'No automatic correction, variation, alternate, test render' in IMAGE_BUDGET
    assert 'actual tool result explicitly confirms generation has NOT STARTED' in IMAGE_BUDGET
    assert 'never applies to a timeout, an uncertain response, a quality failure or a safety rejection' in IMAGE_BUDGET
    assert 'Actual tool safety decisions and required approvals still apply' in IMAGE_BUDGET
