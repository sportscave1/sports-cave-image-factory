"""Guard whole-label matching and stable ambiguity rules across shared readers."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import sports_categories as sports


def test_longest_labels_ambiguity_and_unicode():
    cases = {
        'American Football / NFL': 'NFL',
        'Australian Rules Football / AFL': 'AFL',
        'NBA and NFL': '',
        'Rugby': '',
        'Rugby League': 'Rugby League',
        'Formula One / Motorsport': 'Formula One',
        'NBAjersey': '',
        '🏀 ＮＢＡ — NBA / artwork': 'NBA',
        'Straße unknown': '',
        'Soccer/Football': 'Football',
        'Isle of Man TT': 'Road Racing',
        'Other': '',
    }
    for text, expected in cases.items():
        assert sports.detect_sport_in_text(text) == expected
    assert sports.detect_sport_in_text('NBA and NFL', 'choose') == 'choose'
    assert sports.detect_sport_in_text(None, 'choose') == 'choose'


def test_parallel_readers_do_not_change_taxonomy_or_results():
    inputs = tuple(sports.SPORT_CATEGORY_ALIASES)
    registry = dict(sports.SPORT_CATEGORY_ALIASES)
    expected = [sports.detect_sport_in_text(value) for value in inputs]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: [sports.detect_sport_in_text(v) for v in inputs], range(20)))
    assert all(result == expected for result in results)
    assert sports.SPORT_CATEGORY_ALIASES == registry


def test_repeated_classification_does_not_sort_again():
    # The taxonomy is fixed at module load. Per-design reads should only match.
    with patch('builtins.sorted', side_effect=AssertionError('Unexpected repeated sort')):
        assert sports.detect_sport_in_text('American Football / NFL') == 'NFL'
        assert sports.detect_sport_in_text('NBA and NFL', 'choose') == 'choose'
