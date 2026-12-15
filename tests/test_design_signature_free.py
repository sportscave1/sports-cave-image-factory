"""Signature policy is consistent across the three active design handoffs."""
from design_collector_background import NEW_BACKGROUND_RESEARCH
from design_collector_titles import NEW_DESIGN_TITLE_GUIDANCE, REFRESH_TITLE_GUIDANCE
from home_design_refresh import _refresh_prompt
from home_morning_brief_actions import _prompt, _CREATE_DESIGN_TYPOGRAPHY, _CREATE_DESIGN_COLLECTOR_BACKGROUND


def test_all_design_handoffs_use_the_same_signature_free_composition():
    new = _prompt('Collector', 'Verified sporting story')
    edit = _prompt('Collector', 'Verified sporting story', edit={
        'source': {'id': 'id:original', 'rev': 'abc', 'path_display': '/Review/Collector.psd'},
        'metadata': {},
    })
    refresh = _refresh_prompt(dict(title='Collector', product_id='123', sessions=40,
                                   suggestion='Improve hierarchy'), 'https://example.com/product')
    assert 'USER-REQUESTED DESIGN CHANGES from the Edit text box' in edit
    for prompt in (new, refresh, edit):
        typography = _CREATE_DESIGN_TYPOGRAPHY
        if prompt == refresh:
            typography = typography.replace(
                'Revise a conventional headline merely filling an empty corner within this layout review.',
                'Refine a conventional headline placement within this layout review while preserving the exact existing wording.',
            )
        assert prompt.count(typography) == 1
        assert 'remove an existing signature only when requested' in prompt
        assert 'Preserve all other approved elements.' in prompt
        for obsolete in ('search both web and image results', 'verified signature assets',
                         'Keep verified signatures', 'Restore each verified signature',
                         'Preserve verified signatures', 'Place a verified signature',
                         'verified signature extraction and placement'):
            assert obsolete not in prompt
        assert 'SC_EDITION_NUMBER' in prompt
        assert 'SMART UPLOAD' in prompt or 'Smart Upload JSON' in prompt
        assert prompt.count(NEW_BACKGROUND_RESEARCH) == 1
        assert prompt.count(_CREATE_DESIGN_COLLECTOR_BACKGROUND) == 1
        if prompt == refresh:
            assert prompt.count(REFRESH_TITLE_GUIDANCE) == 1
            assert NEW_DESIGN_TITLE_GUIDANCE not in prompt
        else:
            assert prompt.count(NEW_DESIGN_TITLE_GUIDANCE) == 1
            assert 'Internally compare four distinct short candidates' in prompt
            assert 'one sentence explaining its connection' in prompt
            assert 'Never invent a commentary line, fan chant or nickname.' in prompt
            assert 'Honour explicit user locks on approved titles and artwork' in prompt
            assert 'Before generation and during final inspection' in prompt
        assert 'Consider a few short, cinematic headline options' not in prompt
        assert 'If in doubt, use the athlete' not in prompt
        assert 'Default to timeless player' not in prompt
        assert 'title first' not in prompt
        assert 'REVIEW THE REAL BADGE BEFORE GENERATION' in prompt
        assert 'on the photographic layout' in prompt
        assert 'non-destructive colour, shading, exposure and lighting adjustments' in prompt
        assert 'never change its edition text, rasterise it' in prompt
        assert 'original editable text layer with the same name' in prompt
        assert 'Check their paired position and proportional scale relative to the master canvas' in prompt
        assert 'Preserve the exact official badge asset' not in prompt
        assert 'continue with a clearly non-specific abstract environment' in prompt
        assert 'Do not add searches, approval pauses, generations' in prompt
        assert 'without fading the subject, defining gesture, hands' in prompt
        assert 'Record the source, verified location' in prompt
        assert 'repeated generic sweeps' in prompt
        assert 'Apply the treatment only to the background.' not in prompt
        assert 'Build a cohesive vintage background' not in prompt
    assert new.index(NEW_BACKGROUND_RESEARCH) < new.index('**Compose the complete collector artwork.**')
    assert refresh.index(NEW_BACKGROUND_RESEARCH) < refresh.index('**Compose the complete collector artwork.**')
