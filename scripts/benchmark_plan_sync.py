"""Synthetic saved-work reconciliation; executable only in the isolated preview."""
import copy
import importlib.util
import json
from pathlib import Path
import time

USER = {'id': 'synthetic-admin', 'role': 'admin', 'is_active': True}


def isolated():
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}


def baseline():
    spec = importlib.util.spec_from_file_location('plan_baseline', '/tmp/source/plan_baseline.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(count=1000):
    import seo_workspace as w
    state = w.default_state()
    for i in range(count):
        identity = 'draft-' + str(i)
        state['blog_records'].append(dict(id=identity, article_title='Synthetic article '+str(i),
            status='Draft', created_at='2026-01-01', updated_at='2026-01-01',
            article_draft='Synthetic offline article. '*30))
        state['plan_items'].append(dict(id='task-'+str(i), source_ref='draft:'+identity,
            draft_id=identity, title='Synthetic task '+str(i), work_type='Content',
            priority='Medium', status='Open', created_at='2026-01-01', reason='Synthetic'))
    return state


def load(module, state):
    """Actual SharedSEOStore.load with synthetic DB reads, not a model substitute."""
    class Result:
        def fetchone(self): return {'payload': state}
        def fetchall(self): return []
    class Connection:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, sql, params):
            assert sql.startswith('SELECT '), sql
            return Result()
    class Backend:
        connect = staticmethod(Connection)
        read_connection = staticmethod(Connection)
    store = module.SharedSEOStore(Backend(), user=USER)
    return store.load()


APP = '''
import sys
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import streamlit as st
import benchmark_plan_sync as b
import seo_phase1_store as candidate
import seo_phase1_ui as ui
st.set_page_config(layout='wide',page_title='SEO Plan')
def switch_revision():
 st.session_state['benchmark-variant']='candidate' if st.session_state.get('benchmark-variant',st.query_params.get('variant','baseline'))=='baseline' else 'baseline'
st.button('Reload saved state',on_click=switch_revision)
variant=st.session_state.get('benchmark-variant',st.query_params.get('variant','baseline'))
module=b.baseline() if variant=='baseline' else candidate
if 'fixture' not in st.session_state:st.session_state['fixture']=b.fixture()
state=b.load(module,st.session_state['fixture'])
assert len(state['plan_items'])==1000
class Store:
 def save(self,*args,**kwargs):raise AssertionError('No writes in load/selection workload')
ui.plan(b.USER,state,Store(),None)
st.markdown('<span data-plan-ready="true" data-plan-variant="'+variant+'"></span>',unsafe_allow_html=True)
'''


def run():
    isolated()
    import seo_phase1_store as candidate
    old = baseline()
    result = {}
    for count in (0, 1, 10, 1000):
        source = fixture(count)
        samples = {name: [] for name in ('baseline', 'candidate')}
        expected = load(old, source)
        for i in range(7):
            for name, module in [('baseline', old), ('candidate', candidate)][::(-1 if i%2 else 1)]:
                start = time.perf_counter()
                actual = load(module, source)
                samples[name].append((time.perf_counter()-start)*1000)
                assert actual == expected
        result[str(count)] = samples
    return result


def workflow():
    isolated()
    from streamlit.testing.v1 import AppTest
    result = {}
    for variant in ('baseline', 'candidate'):
        app = AppTest.from_string(APP)
        app.query_params['variant'] = variant
        app.run(timeout=60)
        assert not app.exception, str(app.exception)
        samples = []
        for i in range(7):
            task = next(x for x in app.selectbox if x.label=='Task')
            start=time.perf_counter()
            task.set_value(999 if i%2 else 998).run(timeout=60)
            samples.append((time.perf_counter()-start)*1000)
            assert not app.exception, str(app.exception)
            assert next(x for x in app.selectbox if x.label=='Task').value==(999 if i%2 else 998)
            assert len(app.dataframe[0].value)==25
        result[variant]=samples
    return result


def browser():
    isolated()
    import os, subprocess
    from playwright.sync_api import sync_playwright
    from PIL import Image, ImageChops
    out=Path('/tmp/plan-speed-evidence');out.mkdir(exist_ok=True)
    source=Path('/tmp/plan-speed-app.py');source.write_text(APP)
    env=dict(os.environ, PYTHONPATH='/tmp/source:/tmp/source/scripts')
    proc=subprocess.Popen([sys.executable,'-B','-m','streamlit','run',str(source),
        '--server.address=127.0.0.1','--server.port=8511','--server.headless=true',
        '--browser.gatherUsageStats=false'],env=env,stdout=(out/'server.log').open('w'),stderr=subprocess.STDOUT)
    result={'errors':[], 'readiness_ms':{}, 'parity':{}}
    try:
        import urllib.request
        for _ in range(100):
            try:
                if urllib.request.urlopen('http://127.0.0.1:8511/_stcore/health',timeout=1).status==200:break
            except Exception:time.sleep(.1)
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage',
                '--num-raster-threads=1','--disable-gpu','--disable-lcd-text','--force-color-profile=srgb',
                '--deterministic-mode','--disable-skia-runtime-opts','--disable-threaded-compositing'])
            for mode,width,height in [('desktop',1440,1000),('mobile',390,844)]:
                for variant in ('baseline','candidate'):
                    samples=[]
                    for _ in range(3):
                        context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=1)
                        page=context.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
                        start=time.perf_counter();page.goto('http://127.0.0.1:8511/?variant='+variant)
                        page.locator('[data-plan-ready]').wait_for(state='attached')
                        page.get_by_role('combobox',name='Task',exact=True).wait_for(state='visible')
                        samples.append((time.perf_counter()-start)*1000)
                        assert page.get_by_role('combobox',name='Task',exact=True).count()==1
                        assert page.locator('[data-testid=stException]').count()==0
                        context.close()
                    result['readiness_ms'][mode+'-'+variant]=samples
                context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=1)
                page=context.new_page();frames={}
                for variant in ('baseline','candidate'):
                    if variant=='baseline':page.goto('http://127.0.0.1:8511/?variant=baseline')
                    else:page.get_by_role('button',name='Reload saved state',exact=True).click()
                    page.locator('[data-plan-variant="'+variant+'"]').wait_for(state='attached')
                    page.get_by_role('combobox',name='Task',exact=True).wait_for(state='visible')
                    page.mouse.move(0,0);page.evaluate('document.activeElement.blur()')
                    page.evaluate('document.fonts.ready');page.wait_for_timeout(2000)
                    page.evaluate("document.querySelector('[data-testid=stMain]').scrollTop=0")
                    frame=out/(mode+'-'+variant+'.png');page.screenshot(path=str(frame),animations='disabled')
                    frames[variant]=(frame,page.locator('body').inner_text())
                a,b=(Image.open(frames[n][0]).convert('RGB') for n in ('baseline','candidate'))
                diff=ImageChops.difference(a,b);diff.save(out/(mode+'-difference.png'))
                changed=sum(px!=(0,0,0) for px in diff.getdata());assert changed==0,(mode,changed,diff.getbbox())
                assert frames['baseline'][1]==frames['candidate'][1]
                result['parity'][mode]=dict(changed_pixels=changed,text_length=len(frames['candidate'][1]));context.close()
            browser.close()
        assert not result['errors'];return result
    finally:
        proc.terminate();proc.wait(timeout=15)


import sys
