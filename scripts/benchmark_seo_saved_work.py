"""Populated saved-source reconciliation; requires the reviewed isolated preview."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import cProfile
import importlib.util
import io
import json
from pathlib import Path
import pstats
import random
import sys
import time
from unittest.mock import patch


def load(path):
    spec = importlib.util.spec_from_file_location('seo_saved_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(count=1000):
    import seo_phase1 as model
    import seo_workspace as workspace
    tasks = [dict(id=str(i), title='Synthetic task '+str(i), status='approved',
                  updated_at='2026-01-01', target_page='/products/'+str(i)) for i in range(count)]
    recommendations = [dict(id=str(i), recommended_action='Synthetic proposal '+str(i), status='draft',
                            updated_at='2026-01-01', recommended_page='/products/'+str(i)) for i in range(count)]
    state = workspace.default_state()
    model.import_saved_work(state, tasks=tasks, recommendations=recommendations)
    return state, tasks, recommendations


def run(baseline):
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}
    import seo_phase1 as candidate
    import seo_phase1_store as store
    import seo_workspace as workspace
    original = load(baseline)
    result = {'timings': {}, 'parity_cases': 0}
    state, tasks, recommendations = fixture()
    def reconcile(module, data, ts=tasks, rs=recommendations):
        with patch.object(store, 'model', module):
            store.sync_sources(data, tasks=ts, recommendations=rs)
        return data
    for count in (0, 1, 10, 1000):
        ts, rs = tasks[:count], recommendations[:count]
        source = deepcopy(state)
        source['plan_items'] = source['plan_items'][:count] + source['plan_items'][1000:1000+count]
        samples = {'baseline': [], 'candidate': []}
        for i in range(7):
            outputs = {}
            for name, module in [('baseline', original), ('candidate', candidate)][::(-1 if i%2 else 1)]:
                data = deepcopy(source)
                start = time.perf_counter(); outputs[name] = reconcile(module, data, ts, rs)
                samples[name].append((time.perf_counter()-start)*1000)
            assert outputs['baseline'] == outputs['candidate']
        result['timings'][str(count*2)] = samples
    # Both paths use exactly the same deterministic clock and event IDs so full
    # states (including newly-created events) can be compared without redaction.
    def compare(data, ts, rs):
        outputs = []
        for module in (original, candidate):
            sequence = iter('synthetic-event-'+str(i) for i in range(10000))
            with patch.object(workspace, 'utc_now', return_value='2026-01-01T00:00:00Z'), \
                 patch.object(workspace.uuid, 'uuid4', side_effect=lambda: next(sequence)):
                outputs.append(reconcile(module, deepcopy(data), ts, rs))
        assert outputs[0] == outputs[1]
    rng = random.Random(1217)
    for _ in range(70):
        data = deepcopy(state)
        data['plan_items'] = [r for r in data['plan_items'][:24] if rng.randrange(3)]
        for r in data['plan_items']:
            r['status'] = rng.choice(['Open', 'Done', 'Dismissed', 'Deferred'])
            if rng.randrange(3) == 0: r['source_ref'] = 'edited:'+r['id']
        data['blog_records'] = [dict(id='draft-1', article_title='Existing draft', status='Draft'),
                                dict(id='archived', archived_at='2026-01-01')]
        data['link_plans'] = [dict(id='links', source_blog='/blog')]
        compare(data, tasks[:24]+tasks[:3], recommendations[:12])
        result['parity_cases'] += 1
    compare(workspace.default_state(), tasks[:100], recommendations[:100])
    for invalid in ([{'title':'missing identity'}], [{'id': 'ok'}, {'title':'missing identity'}]):
        outputs=[]
        for module in (original,candidate):
            data=workspace.default_state();sequence=iter('synthetic-event-'+str(i) for i in range(100))
            with patch.object(workspace,'utc_now',return_value='2026-01-01T00:00:00Z'), \
                 patch.object(workspace.uuid,'uuid4',side_effect=lambda:next(sequence)):
                try:module.import_saved_work(data,tasks=invalid)
                except Exception as exc:outputs.append((type(exc).__name__,str(exc),data))
        assert len(outputs)==2 and outputs[0]==outputs[1]
    result['failure_parity_cases']=2
    # No global state/lookup survives a call or crosses separate workspace loads.
    expected = deepcopy(state)
    def independent(_):
        data = deepcopy(state)
        candidate.import_saved_work(data, tasks=tasks, recommendations=recommendations)
        return data == expected
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert all(pool.map(independent, range(30)))
    for _ in range(30): assert independent(0)
    result.update(concurrent_calls=30, soak_calls=30)
    for name, module in [('baseline', original), ('candidate', candidate)]:
        profile = cProfile.Profile(); data = deepcopy(state)
        profile.enable(); reconcile(module, data); profile.disable()
        stream = io.StringIO(); pstats.Stats(profile, stream=stream).sort_stats('cumulative').print_stats(10)
        result[name+'_profile'] = stream.getvalue()
    return result


def connect():
    assert Path('/opt/studio/entry.py').is_file()
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect('postgresql://studio@127.0.0.1:55432/studio?sslmode=disable', row_factory=dict_row)


def workflow(baseline):
    from types import SimpleNamespace
    import seo_phase1 as candidate
    import seo_phase1_store as shared
    from streamlit.testing.v1 import AppTest
    original = load(baseline)
    state, tasks, recommendations = fixture()
    # Only disposable PostgreSQL inside the proven network-isolated container.
    with connect() as db:
        db.execute('DELETE FROM seo_growth_tasks')
        db.execute('DELETE FROM seo_growth_recommendations')
        for task in tasks:
            db.execute("INSERT INTO seo_growth_tasks(id,workspace_key,status,title,target_page) VALUES(%s,'sports-cave',%s,%s,%s)",
                       (task['id'],task['status'],task['title'],task['target_page']))
        for item in recommendations:
            db.execute("INSERT INTO seo_growth_recommendations(id,workspace_key,status,recommended_action,current_page) VALUES(%s,'sports-cave',%s,%s,%s)",
                       (item['id'],item['status'],item['recommended_action'],item['recommended_page']))
        db.execute("UPDATE seo_workspace_state SET payload=%s::jsonb WHERE workspace_key='sports-cave'",(json.dumps(state),))
    backend = SimpleNamespace(connect=connect)
    result = {'load_timings': {'baseline': [], 'candidate': []}, 'ui_timings': {}}
    for i in range(7):
        outputs = {}
        for name,module in [('baseline',original),('candidate',candidate)][::(-1 if i%2 else 1)]:
            store = shared.SharedSEOStore(backend, user={'id':'seo-admin','role':'admin','is_active':True})
            with patch.object(shared,'model',module):
                start=time.perf_counter();outputs[name]=store.load()
                result['load_timings'][name].append((time.perf_counter()-start)*1000)
            assert not store.source_errors and len(outputs[name]['plan_items'])==2000
        assert outputs['baseline']==outputs['candidate']
    ui_code = '''import streamlit as st
from types import SimpleNamespace
import benchmark_seo_saved_work as bench
import seo_phase1_store as shared
import seo_phase1_ui as ui
st.set_page_config(layout='wide')
if st.button('Reload Plan'):
 st.session_state['use_candidate']=True
user={'id':'seo-admin','role':'admin','is_active':True}
store=shared.SharedSEOStore(SimpleNamespace(connect=bench.connect),user=user)
state=store.load()
st.caption('Loaded '+str(len(state['plan_items']))+' plan items')
ui.plan(user,state,store,None)
'''
    values = {}
    for name,module in [('baseline',original),('candidate',candidate)]:
        samples=[]
        with patch.object(shared,'model',module):
            app=AppTest.from_string(ui_code).run(timeout=30)
            assert not app.exception
            for _ in range(5):
                start=time.perf_counter();app.run(timeout=30);samples.append((time.perf_counter()-start)*1000)
                assert not app.exception and len(app.dataframe[0].value)==25
            choices=next(v for v in app.selectbox if v.label=='Task')
            assert len(choices.options)==2000
            choices.select_index(1999).run(timeout=30)
            assert not app.exception
            title=next(v.value for v in app.text_input if v.label=='Task title')
            values[name]=(app.dataframe[0].value.to_json(orient='split'),title)
            next(v for v in app.selectbox if v.label=='Status').select('Done').run(timeout=30)
            assert not app.exception and not app.dataframe
            next(v for v in app.selectbox if v.label=='Status').select('Active').run(timeout=30)
            assert not app.exception and len(app.dataframe[0].value)==25
        result['ui_timings'][name]=samples
    assert values['baseline']==values['candidate']
    Path('/tmp/seo-speed-ui.py').write_text(ui_code)
    return result


def browser():
    import subprocess
    from playwright.sync_api import sync_playwright
    from PIL import Image,ImageChops
    import urllib.request
    # Reuse the actual Plan renderer with the real synthetic SharedSEOStore.load.
    path=Path('/tmp/seo-speed-ui.py')
    source=path.read_text()
    source=source.replace('state=store.load()', '''from unittest.mock import patch
import seo_phase1 as candidate
module=bench.load('/tmp/source/seo_saved_baseline.py') if st.query_params.get('variant')=='baseline' and not st.session_state.get('use_candidate') else candidate
with patch.object(shared,'model',module):
 state=store.load()
st.html('<span data-seo-variant="'+('baseline' if module is not candidate else 'candidate')+'"></span>')''')
    path.write_text(source)
    out=Path('/tmp/seo-speed-evidence');out.mkdir(exist_ok=True)
    process=subprocess.Popen([sys.executable,'-B','-m','streamlit','run',str(path),
                              '--server.address=127.0.0.1','--server.port=8511',
                              '--browser.gatherUsageStats=false','--server.fileWatcherType=none'],
                             cwd='/tmp/source',stdout=(out/'server.log').open('w'),stderr=subprocess.STDOUT,
                             env={**__import__('os').environ,'PYTHONPATH':'/tmp/source:/tmp/source/scripts'})
    result={'readiness_ms':{},'parity':{},'errors':[]}
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen('http://127.0.0.1:8511/_stcore/health',timeout=1);break
            except OSError:time.sleep(.1)
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(headless=True,timeout=30000,
                args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu',
                      '--disable-partial-raster','--disable-skia-runtime-opts',
                      '--disable-lcd-text','--font-render-hinting=none',
                      '--num-raster-threads=1','--force-color-profile=srgb'])
            for mode,width,height in [('desktop',1440,1080),('mobile',390,844)]:
                snapshots={}
                for name in ('baseline','candidate'):
                    samples=[]
                    for i in range(3):
                        context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=1)
                        page=context.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
                        start=time.perf_counter();page.goto('http://127.0.0.1:8511/?variant='+name)
                        page.get_by_text('Loaded 2000 plan items',exact=True).wait_for()
                        page.locator('[data-seo-variant="'+name+'"]').wait_for(state='attached')
                        page.get_by_label('Task title',exact=True).wait_for()
                        page.locator('[data-testid="stDataFrame"]').wait_for()
                        samples.append((time.perf_counter()-start)*1000)
                        assert page.get_by_label('Task title',exact=True).input_value()
                        assert page.locator('[data-testid="stException"]').count()==0
                        context.close()
                    result['readiness_ms'][mode+'-'+name]=samples
                # Use the same page/compositor for visual comparison; independent
                # cold contexts above measure readiness without shared asset caches.
                context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=1)
                page=context.new_page()
                page.on('pageerror',lambda e:result['errors'].append(str(e)))
                for name in ('baseline','candidate'):
                    if name=='baseline':
                        page.goto('http://127.0.0.1:8511/?variant=baseline')
                    else:
                        page.get_by_role('button',name='Reload Plan',exact=True).click()
                        page.mouse.move(0,0)
                        page.wait_for_timeout(1000)
                    page.get_by_text('Loaded 2000 plan items',exact=True).wait_for()
                    page.locator('[data-seo-variant="'+name+'"]').wait_for(state='attached')
                    page.get_by_label('Task title',exact=True).wait_for()
                    page.locator('[data-testid="stDataFrame"]').wait_for()
                    page.locator('[data-testid="stStatusWidget"]').wait_for(state='hidden')
                    page.evaluate('document.fonts.ready');page.wait_for_timeout(2000)
                    page.evaluate('window.scrollTo(0,0)')
                    geometry=page.locator('input,select,button,[data-testid="stExpander"]').evaluate_all('''els=>els.map(e=>({
                        tag:e.tagName,label:e.getAttribute('aria-label'),rect:e.getBoundingClientRect().toJSON(),
                        opacity:getComputedStyle(e).opacity,
                        ancestors:[...function*(p){while(p){yield getComputedStyle(p).opacity;p=p.parentElement;}}(e.parentElement)]}))''')
                    (out/(mode+'-'+name+'-geometry.json')).write_text(json.dumps(geometry))
                    frame=out/(mode+'-'+name+'.png')
                    page.screenshot(path=str(frame),animations='disabled',
                                    style='*,*::before,*::after {transition:none!important;animation:none!important;caret-color:transparent!important;}')
                    snapshots[name]=(frame,page.locator('body').inner_text())
                context.close()
                a,b=(Image.open(snapshots[n][0]).convert('RGB') for n in ('baseline','candidate'))
                diff=ImageChops.difference(a,b)
                diff.save(out/(mode+'-difference.png'))
                changed=sum(pixel!=(0,0,0) for pixel in diff.getdata())
                assert changed==0,(mode,changed,diff.getbbox())
                assert snapshots['baseline'][1]==snapshots['candidate'][1]
                result['parity'][mode]={'changed_pixels':changed,'nonempty_text':len(snapshots['candidate'][1])}
            browser.close()
        assert not result['errors']
        return result
    finally:
        process.terminate();process.wait(timeout=15)
