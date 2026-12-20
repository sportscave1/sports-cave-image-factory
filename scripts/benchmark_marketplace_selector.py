"""Populated staff listing selector; execute only inside the reviewed preview."""
from copy import deepcopy
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import time


def isolated():
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}


def load(path):
    spec=importlib.util.spec_from_file_location('selector_baseline',path)
    p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p);return p


def fixture(count=600):
    return [dict(id=str(i),title='Synthetic listing '+str(i),price_cents=12345+i,
        shipping_cents=500,status='pending',category='cards',sport='Basketball',
        condition='Excellent',description='Synthetic collectible',seller_name='Synthetic seller',
        seller_type='collector',seller_email='synthetic@example.invalid',location='Synthetic city',
        submitted_at='2026-12-20T00:00:00Z',photo_count=0,revision=1) for i in range(count)]


class Store:
    def __init__(self,rows):self.rows=rows;self.reads=[];self.writes=[]
    def review_listing(self,key):
        self.reads.append(key);return next(r for r in self.rows if r['id']==key)
    def photo(self,*a,**kw):return None
    def moderate(self,*args):self.writes.append(args);raise AssertionError('Unexpected write')


class StopRender(Exception):pass


class Selector:
    def __init__(self,last=False):self.labels=[];self.last=last;self.status='pending'
    def selectbox(self,label,options,format_func):
        if label=='Show':return self.status
        self.labels=[format_func(k) for k in options]
        return options[-1 if self.last else 0]
    def columns(self,*args):raise StopRender()
    def info(self,*args):pass
    def error(self,*args):pass


def exercise(module,rows,last=False):
    st=Selector(last);store=Store(rows)
    try:module.render_listings(st,store,rows,{'id':'synthetic','role':'admin'})
    except StopRender:pass
    assert not store.writes
    return st.labels,store.reads


def run(baseline):
    isolated()
    import marketplace_page as candidate
    original=load(baseline)
    result=dict(timings={},parity_cases=0,concurrent=30,soak=40)
    def compare(rows):
        before=deepcopy(rows)
        for last in (False,True):assert exercise(original,rows,last)==exercise(candidate,rows,last)
        assert before==rows;result['parity_cases']+=1
    for count in (0,1,10,600):
        rows=fixture(count);times=dict(baseline=[],candidate=[])
        for i in range(7):
            outputs=[]
            for name,module in [('baseline',original),('candidate',candidate)][::(-1 if i%2 else 1)]:
                start=time.perf_counter();outputs.append(exercise(module,rows,True));times[name].append((time.perf_counter()-start)*1000)
            assert outputs[0]==outputs[1]
        result['timings'][str(count)]=times;compare(rows)
    for i in range(80):
        rows=fixture(i%31)
        for j,row in enumerate(rows):
            row.update(status=('pending','published','declined','withdrawn')[j%4],title='Title '+str(i),price_cents=i*100+j)
        if rows:rows.append(deepcopy(rows[0]))
        compare(rows)
    rows=fixture(12)
    for title in ('Edited title','Other title',''):
        rows[-1]['title']=title;compare(rows)
    histories=[fixture(i+1) for i in range(30)]
    with ThreadPoolExecutor(max_workers=3) as pool:actual=list(pool.map(lambda x:exercise(candidate,x,True),histories))
    assert actual==[exercise(original,x,True) for x in histories]
    for i in range(40):compare(histories[i%30])
    return result


APP='''import sys
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import streamlit as st
import marketplace_page as candidate
import benchmark_marketplace_selector as bench
st.set_page_config(layout='wide')
if st.button('Reload campaign'):st.session_state['candidate']=True
variant='candidate' if st.session_state.get('candidate') else st.query_params.get('variant','candidate')
p=candidate if variant=='candidate' else bench.load('/tmp/source/selector_baseline.py')
rows=bench.fixture()
p.render_listings(st,bench.Store(rows),rows,{'id':'synthetic','role':'admin'})
st.caption('Loaded 600 listings')
st.markdown('<span data-country-variant="'+variant+'"></span>',unsafe_allow_html=True)
'''


def workflow():
    isolated()
    from streamlit.testing.v1 import AppTest
    result=dict(render_ms={},choices={},open_last_ms={})
    outputs={}
    for name in ('baseline','candidate'):
        app=AppTest.from_string(APP).run(timeout=60);app.query_params['variant']=name;app.run(timeout=60)
        samples=[];opens=[]
        for _ in range(7):
            start=time.perf_counter();app.run(timeout=60);samples.append((time.perf_counter()-start)*1000)
            assert not app.exception,str(app.exception)
            selector=app.selectbox[1];assert len(selector.options)==600
            start=time.perf_counter();selector.select_index(599).run(timeout=60);opens.append((time.perf_counter()-start)*1000)
            assert not app.exception and app.subheader[0].value=='Synthetic listing 599'
            app.selectbox[1].select_index(0).run(timeout=60)
        outputs[name]=list(app.selectbox[1].options)
        app.selectbox[0].select('published').run(timeout=60)
        assert not app.exception and len(app.selectbox)==1
        app.selectbox[0].select('pending').run(timeout=60)
        assert not app.exception and len(app.selectbox[1].options)==600
        result['render_ms'][name]=samples;result['open_last_ms'][name]=opens;result['choices'][name]=600
    assert outputs['baseline']==outputs['candidate']
    return result


def browser():
    isolated()
    import os, subprocess, urllib.request
    from playwright.sync_api import sync_playwright
    from PIL import Image, ImageChops
    out = Path('/tmp/selector-speed-evidence'); out.mkdir(exist_ok=True)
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
                page.get_by_text('Loaded 600 listings',exact=True).wait_for()
                page.locator('[data-country-variant="'+name+'"]').wait_for(state='attached')
                page.get_by_label('Item',exact=True).wait_for()
                assert page.get_by_label('Item',exact=True).count() == 1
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
