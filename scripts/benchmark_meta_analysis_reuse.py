"""Populated current live-range recommendation reuse acceptance in isolated preview."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import random
import statistics
import time


def isolated():
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}


def load(path):
    spec = importlib.util.spec_from_file_location('analysis_reuse_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(count=1000, *, campaign_size=10):
    h = dict(daily=[], ads=[], creatives=[], adsets=[], country_delivery=[], currency='AUD',
             assets=[], mapping=[], selections=[], observations=[], logs=[])
    h['adsets'] = [dict(adset_id='set', adset_name='Synthetic audience', raw={
        'targeting': {'geo_locations': {'countries': ['AU', 'US']}}})]
    for i in range(count):
        aid = str(i)
        h['ads'].append(dict(ad_id=aid, ad_name='Synthetic ad '+aid, campaign_id=str(i//campaign_size),
                             adset_id='set', status='PAUSED'))
        h['daily'].append(dict(ad_id=aid, date='RANGE', raw=dict(
            spend=str(50+i%100), impressions='1000', clicks='30', inline_link_clicks='20', reach='750', purchase_roas=[dict(action_type='omni_purchase',value=str(2+i%8))], actions=[dict(action_type='offsite_conversion.fb_pixel_purchase',value=str(i%12+1))], action_values=[dict(action_type='offsite_conversion.fb_pixel_purchase',value=str((i%12+1)*180))])))
        for country in ('AU', 'US', 'GB'):
            h['country_delivery'].append(dict(ad_id=aid, country=country, spend='20'))
    return h


def run(baseline):
    isolated()
    import ads_meta_review_page as candidate
    original = load(baseline)
    result = dict(timings={}, parity_cases=0, failures=[], concurrent=30, soak=40)
    def compare(h, campaign_id=None, market='All'):
        before = deepcopy(h)
        a = original.build_ads(h, campaign_id, market)
        b = candidate.build_ads(h, campaign_id, market)
        assert a == b and h == before
        assert original.analysis.choose_winner(a) == candidate.analysis.choose_winner(b)
        assert original.tables.va_ad_rows(a) == candidate.tables.va_ad_rows(b)
        result['parity_cases'] += 1
        return b
    for count in (0, 1, 10, 1000):
        h = fixture(count)
        times = dict(baseline=[], candidate=[])
        for i in range(7):
            outputs = {}
            for name, module in [('baseline', original), ('candidate', candidate)][::(-1 if i%2 else 1)]:
                start = time.perf_counter(); outputs[name] = module.build_ads(h)
                times[name].append((time.perf_counter()-start)*1000)
            assert outputs['baseline'] == outputs['candidate']
        result['timings'][str(count)] = times
    # Real one-campaign workload, not just many small independent campaigns.
    h = fixture(campaign_size=1000)
    times = dict(baseline=[], candidate=[])
    for i in range(7):
        outputs = {}
        for name, module in [('baseline', original), ('candidate', candidate)][::(-1 if i%2 else 1)]:
            start = time.perf_counter(); outputs[name] = module.build_ads(h, '0')
            times[name].append((time.perf_counter()-start)*1000)
        assert outputs['baseline'] == outputs['candidate']
    result['timings']['campaign1000'] = times
    rng = random.Random(1218)
    # Varied current live-range metrics must preserve every recommendation,
    # peer comparison, winner, row and input, including missing evidence.
    for _ in range(80):
        h=fixture(rng.randrange(1,35),campaign_size=40)
        for row in h['daily']:
            raw=row['raw']
            raw['spend']=rng.choice(['0','20','400',None,'invalid'])
            raw['actions']=rng.choice([[],None,[dict(action_type='offsite_conversion.fb_pixel_purchase',value=str(rng.randrange(12)))],raw['actions']])
            raw['purchase_roas']=rng.choice([[],raw['purchase_roas']])
        compare(h)
    for _ in range(80):
        h = fixture(rng.randrange(40))
        h['country_delivery'] += [dict(ad_id=None, country='AU', spend='12'),
                                  dict(ad_id=0, country='AU', spend='0'),
                                  dict(ad_id='missing', country='US', spend='10')]
        rng.shuffle(h['country_delivery'])
        for row in h['country_delivery']:
            row['spend'] = rng.choice(['', None, '0', '-1', 'bad', '25'])
            row['country'] = rng.choice(['au', 'AU', 'US', 'GB', None, ''])
        if h['ads']:
            h['ads'][0]['ad_id'] = 0  # integer/string matching is intentional
            h['ads'] += [deepcopy(h['ads'][0])]
        compare(h, rng.choice([None, '0', 1, 'absent']), rng.choice(['All', 'AU', 'GB']))
    for missing in (False, True):
        h = fixture(20)
        if missing: h.pop('country_delivery')
        else: h['country_delivery'] = []
        compare(h)
    h = fixture(12)
    for day in range(8):
        for row in deepcopy(h['daily'][:12]):
            row['date'] = '2026-12-'+str(day+1).zfill(2)
            row['raw'].update(actions=[{'action_type':'purchase','value':str(day+1)}],
                              action_values=[{'action_type':'purchase','value':'200'}])
            h['daily'].append(row)
    compare(h)
    for change in ('AU','US',None):
        h['country_delivery'][0].update(country=change, spend='100')
        compare(h)  # see edits immediately; no persistent cross-call state
    # No eligible ad must not evaluate malformed supplemental data.
    h = fixture(2); h['country_delivery'] = [None]
    compare(h, 'absent'); compare(h, market='GB')
    for bad in (None, [None], [dict(ad_id='0'), None]):
        h = fixture(2); h['country_delivery'] = bad
        errors = []
        for module in (original, candidate):
            before = deepcopy(h)
            try: module.build_ads(h)
            except Exception as error: errors.append((type(error).__name__, str(error)))
            assert h == before
        assert len(errors) == 2 and errors[0] == errors[1]
        result['failures'].append(errors[0])
    histories = [fixture(30) for _ in range(30)]
    for i,h in enumerate(histories):
        h['ads'][0]['ad_name'] = 'Account '+str(i)
        h['country_delivery'][0]['country'] = ('AU','US','GB')[i%3]
    expected = [original.build_ads(h) for h in histories]
    with ThreadPoolExecutor(max_workers=3) as pool:
        actual = list(pool.map(candidate.build_ads, histories))
    assert actual == expected
    for i in range(40):
        assert candidate.build_ads(histories[i%30]) == expected[i%30]
    assert statistics.median(result['timings']['1000']['candidate']) < .9*statistics.median(result['timings']['1000']['baseline'])
    for n in ('0','1','10'):
        assert statistics.median(result['timings'][n]['candidate']) <= statistics.median(result['timings'][n]['baseline'])+1
    return result


APP = '''import sys
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import streamlit as st
from unittest.mock import patch
import benchmark_meta_analysis_reuse as bench
import ads_meta_review_page as candidate
st.set_page_config(layout='wide')
if st.button('Reload campaign'): st.session_state['candidate']=True
variant='candidate' if st.session_state.get('candidate') else st.query_params.get('variant','candidate')
p=candidate if variant=='candidate' else bench.load('/tmp/source/analysis_reuse_baseline.py')
h=bench.fixture(campaign_size=1000)
config={'ad_account_id':'act_123','page_id':'123','configured':True}
campaign={'campaign_id':'0','campaign_name':'Synthetic populated campaign','status':'PAUSED','metrics':{},
          'benchmark':{'currency':'AUD','country':'MIXED'}}
with patch.object(p.live,'load_campaign',return_value=h), \\
     patch.object(p,'_load_preferences',return_value={'selections':[],'mapping':[]}), \\
     patch.object(p.recency,'load',return_value={'available':False}), \\
     patch.object(p.meta,'get_meta_config',return_value=config):
 p.render_campaign_details(config,campaign,'2026-11-17','2026-12-17')
st.caption('Loaded 1000 ads')
st.markdown('<span data-country-variant="'+variant+'"></span>',unsafe_allow_html=True)
'''


def workflow():
    isolated()
    from streamlit.testing.v1 import AppTest
    result = dict(render_ms={}, choices={}, table_rows={})
    outputs = {}
    for name in ('baseline','candidate'):
        app = AppTest.from_string(APP).run(timeout=60)
        app.query_params['variant'] = name
        app.run(timeout=60)
        assert not app.exception, str(app.exception)
        samples = []
        for _ in range(7):
            start = time.perf_counter(); app.run(timeout=60)
            samples.append((time.perf_counter()-start)*1000)
            assert not app.exception
        choices = next(v for v in app.selectbox if v.label=='Winner to use')
        assert len(choices.options) == 1001
        assert len(app.dataframe[1].value) == 1000
        # Populated commercial evidence selects an automatic winner; its
        # advanced metrics are the third table, in addition to summary/ads.
        assert len(app.dataframe) == 3
        outputs[name] = [df.value.to_json(orient='split') for df in app.dataframe]
        choices.select_index(1000).run(timeout=60)
        assert not app.exception
        assert next(v for v in app.selectbox if v.label=='Winner to use').value == '999'
        choices = next(v for v in app.selectbox if v.label=='Winner to use')
        choices.select_index(0).run(timeout=60)
        assert not app.exception
        result['render_ms'][name] = samples
        result['choices'][name] = len(choices.options)
        result['table_rows'][name] = len(app.dataframe[1].value)
    assert outputs['baseline'] == outputs['candidate']
    return result


def browser():
    isolated()
    import os, subprocess, urllib.request
    from playwright.sync_api import sync_playwright
    from PIL import Image, ImageChops
    out = Path('/tmp/analysis-speed-evidence'); out.mkdir(exist_ok=True)
    appfile = Path('/tmp/country_speed_app.py'); appfile.write_text(APP)
    process = subprocess.Popen([os.sys.executable,'-m','streamlit','run',str(appfile),
        '--server.address=127.0.0.1','--server.port=8511','--server.headless=true',
        '--browser.gatherUsageStats=false'],stdout=(out/'streamlit.log').open('w'),stderr=subprocess.STDOUT,
        env={**os.environ,'PYTHONPATH':'/tmp/source:/tmp/source/scripts'})
    result = dict(readiness_ms={}, parity={}, errors=[])
    try:
        for _ in range(100):
            try: urllib.request.urlopen('http://127.0.0.1:8511/_stcore/health',timeout=1); break
            except OSError: time.sleep(.1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True,timeout=30000,args=[
                '--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--disable-partial-raster',
                '--num-raster-threads=1',
                '--disable-skia-runtime-opts','--disable-lcd-text','--font-render-hinting=none',
                '--num-raster-threads=1','--force-color-profile=srgb'])
            def ready(page, name):
                page.get_by_text('Loaded 1000 ads',exact=True).wait_for()
                page.locator('[data-country-variant="'+name+'"]').wait_for(state='attached')
                page.get_by_label('Winner to use',exact=True).wait_for()
                assert page.locator('[data-testid="stDataFrame"]').count() == 3
                assert page.locator('[data-testid="stException"]').count() == 0
            for mode,width,height in [('desktop',1440,1080),('mobile',390,844)]:
                for name in ('baseline','candidate'):
                    samples = []
                    for _ in range(3):
                        context = browser.new_context(viewport=dict(width=width,height=height),device_scale_factor=1)
                        page = context.new_page(); page.on('pageerror',lambda e:result['errors'].append(str(e)))
                        start = time.perf_counter(); page.goto('http://127.0.0.1:8511/?variant='+name)
                        ready(page,name); samples.append((time.perf_counter()-start)*1000)
                        context.close()
                    result['readiness_ms'][mode+'-'+name] = samples
                context = browser.new_context(viewport=dict(width=width,height=height),device_scale_factor=1)
                page = context.new_page(); snapshots = {}
                for name in ('baseline','candidate'):
                    if name=='baseline': page.goto('http://127.0.0.1:8511/?variant=baseline')
                    else:
                        page.get_by_role('button',name='Reload campaign',exact=True).click()
                        page.mouse.move(0,0)
                    ready(page,name)
                    page.locator('[data-testid="stStatusWidget"]').wait_for(state='hidden')
                    page.evaluate('document.fonts.ready'); page.wait_for_timeout(2000)
                    # Redraw both initial and rerun dataframe canvases after the
                    # same viewport round trip, then capture at the requested size.
                    page.set_viewport_size(dict(width=width+1,height=height))
                    page.set_viewport_size(dict(width=width,height=height))
                    page.wait_for_timeout(500)
                    page.evaluate('window.scrollTo(0,0)')
                    frame = out/(mode+'-'+name+'.png')
                    page.screenshot(path=str(frame),animations='disabled',style=
                        '*,*::before,*::after {transition:none!important;animation:none!important;caret-color:transparent!important;}')
                    snapshots[name] = (frame,page.locator('body').inner_text())
                a,b = (Image.open(snapshots[n][0]).convert('RGB') for n in ('baseline','candidate'))
                diff = ImageChops.difference(a,b); diff.save(out/(mode+'-difference.png'))
                changed = sum(px!=(0,0,0) for px in diff.getdata())
                assert changed==0,(mode,changed,diff.getbbox())
                assert snapshots['baseline'][1] == snapshots['candidate'][1]
                result['parity'][mode] = dict(changed_pixels=changed,text_length=len(snapshots['candidate'][1]))
                context.close()
            browser.close()
        assert not result['errors']
        return result
    finally:
        process.terminate(); process.wait(timeout=15)
