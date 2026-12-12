"""Synthetic search acceptance; run only inside the reviewed Docker preview.

Provide meta_review_search.py exported from the exact baseline Git object.
No provider reads, customer records or credentials are required.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import cProfile
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import pstats
import random
import statistics
import sys
import time
from unittest.mock import patch


def catalogue(count=1000):
    return [{'campaign_id': str(i), 'campaign_name':
             f"{261001+i%30} {('AUS','USA','UK')[i%3]} "
             f"{('Motorsport','Tennis','Basketball','Baseball')[i%4]} "
             f"{('Peter Brock Tribute','Roger Federer Legends','Michael Jordan Classic','Derek Jeter Rivalry')[i%4]} "
             f"Limited Edition Wall Art Campaign {i//12}",
             'status': ('ACTIVE', 'PAUSED')[i%2], 'metrics': {'spend': float(i)}}
            for i in range(count)]


def load(path):
    spec = importlib.util.spec_from_file_location('search_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def run(baseline):
    assert Path('/opt/studio/entry.py').is_file(), 'Use the reviewed isolation boundary'
    assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}
    import meta_review_search as candidate
    original = load(baseline)
    rows = catalogue()
    before = deepcopy(rows)
    result = {'workload': len(rows), 'timings': {}, 'parity_cases': 0}
    queries = ['petr brok', 'feder nad', 'jeter rivalry', 'zzzzz', 'Peter Brock', '']
    for cold in (True, False):
        for query in queries:
            samples = {'baseline': [], 'candidate': []}
            for index in range(7):
                outputs = {}
                variants = [('baseline', original), ('candidate', candidate)]
                if index % 2:
                    variants.reverse()
                for name, module in variants:
                    if cold:
                        module.normalized.cache_clear()
                    started = time.perf_counter()
                    outputs[name] = module.search_campaigns(rows, query)
                    samples[name].append((time.perf_counter()-started)*1000)
                assert outputs['baseline'] == outputs['candidate']
                assert all(any(item is row for row in rows) for item in outputs['candidate'])
            result['timings'][('cold:' if cold else 'warm:')+query] = samples
    assert rows == before
    rng = random.Random(431)
    words = ['Élan', 'Peter', 'BROCK', 'racing', '日本', 'ＡＵＳ', 'a', 'aa', 'abaa', '', 'Café', '🏀', '___', 'a\u0301']
    for _ in range(80):
        records = [{'campaign_id': str(i), 'campaign_name': ' '.join(rng.choices(words, k=rng.randrange(0,9)))}
                   for i in range(rng.randrange(0,90))]
        records += [{'campaign_id': 'fallback'}, {'campaign_id': '', 'campaign_name': None}]
        query = ' '.join(rng.choices(words, k=rng.randrange(0,5)))
        assert original.search_campaigns(records, query) == candidate.search_campaigns(records, query)
        result['parity_cases'] += 1
    # Every call must see edits and a distinct account; no stale/global result reuse.
    for value in ('Peter Brock', 'changed completely', '', 'federer'):
        changed = deepcopy(rows[:20]); changed[0]['campaign_name'] = value
        for query in queries:
            assert original.search_campaigns(changed, query) == candidate.search_campaigns(changed, query)
            result['parity_cases'] += 1
    for count in (0, 1, 10, 1000):
        # Exceed cache capacity with almost entirely unique words as well.
        records = [{'campaign_id': str(i), 'campaign_name': f'{i:x}x {i:x}y {i:x}z {i:x}w'} for i in range(count)]
        samples = {'baseline': [], 'candidate': []}
        for index in range(7):
            out = []
            for name, module in [('baseline', original), ('candidate', candidate)][::(-1 if index%2 else 1)]:
                started = time.perf_counter(); out.append(module.search_campaigns(records, 'xy zw'))
                samples[name].append((time.perf_counter()-started)*1000)
            assert out[0] == out[1]
        result['timings'][f'unique:{count}'] = samples
    expected = [original.search_campaigns(rows, q) for q in queries]
    with ThreadPoolExecutor(max_workers=3) as pool:
        actual = list(pool.map(lambda i: candidate.search_campaigns(rows, queries[i%len(queries)]), range(30)))
    assert actual == [expected[i%len(queries)] for i in range(30)]
    for _ in range(20):
        assert candidate.search_campaigns(rows, 'petr brok') == expected[0]
    result['concurrency_comparisons'] = 30
    result['soak_calls'] = 20
    for name, module in [('baseline', original), ('candidate', candidate)]:
        profiler = cProfile.Profile(); profiler.enable(); module.search_campaigns(rows, 'petr brok'); profiler.disable()
        text = io.StringIO(); pstats.Stats(profiler, stream=text).sort_stats('cumulative').print_stats(15)
        result[name+'_profile'] = text.getvalue()
    result['ui'] = ui(original, candidate, rows)
    return result


def ui(original, candidate, rows):
    from streamlit.testing.v1 import AppTest
    import ads_meta_review_page as page
    config = {'configured': True, 'ad_account_id': 'act_123', 'api_version': 'v26.0', 'access_token': 'synthetic-only'}
    data = {'account': {'name': 'Synthetic account', 'currency': 'AUD'}, 'campaigns': deepcopy(rows)}
    result = {}
    snapshots = {}
    for name, module in [('baseline', original), ('candidate', candidate)]:
        samples = []
        with patch.object(page, 'campaign_search', module), \
             patch.object(page.meta, 'get_meta_config', return_value=config), \
             patch.object(page.live, 'load_overview', return_value=deepcopy(data)) as reads, \
             patch.object(page.recency, 'load', return_value={'available': False}), \
             patch.object(page.meta, '_post', side_effect=AssertionError('Provider write denied')), \
             patch.object(page, 'campaign_popup') as popup:
            app = AppTest.from_string('import ads_meta_review_page as p\np.render_page()').run()
            assert not app.exception and len(app.dataframe[0].value) == len(rows)
            outputs = []
            for _ in range(5):
                app.text_input[0].set_value('').run()
                started = time.perf_counter()
                app.text_input[0].set_value('petr brok').run()
                samples.append((time.perf_counter()-started)*1000)
                assert not app.exception and len(app.dataframe[0].value) == 5
                outputs.append(app.dataframe[0].value.to_json(orient='split'))
            app.text_input[0].set_value('zzzzz').run()
            assert not app.dataframe and any(i.value == 'No matching campaigns.' for i in app.info)
            app.text_input[0].set_value('').run()
            assert len(app.dataframe[0].value) == len(rows)
            app.selectbox[0].select('Spend').run()
            assert reads.call_count == 1
            popup.assert_not_called()
            app.button[0].click().run()
            assert reads.call_count == 2 and not app.exception
            snapshots[name] = outputs
            result[name] = samples
    assert snapshots['baseline'] == snapshots['candidate']
    result['output_digest'] = digest(snapshots['candidate'])
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True)
    args = parser.parse_args()
    print('SEARCH_RESULT='+json.dumps(run(args.baseline)))
