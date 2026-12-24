"""Synthetic SEO review-history acceptance; only runs inside isolated preview."""

import copy

from concurrent.futures import ThreadPoolExecutor

import importlib.util

import json

from pathlib import Path

import statistics

import time



USER={'id':'synthetic-admin','role':'admin','is_active':True,'email':'synthetic@example.invalid','page_permissions':['seo']}

def isolated():

    assert Path('/opt/studio/entry.py').is_file()

    assert {p.name for p in Path('/sys/class/net').iterdir()}=={'lo'}

def baseline():

    spec=importlib.util.spec_from_file_location('review_baseline','/tmp/source/review_baseline.py')

    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def fixture(count=200,history=20):

    import seo_phase1 as m

    state={'blog_records':[],'blog_projects':[],'review_decisions':[],'plan_items':[],'workspace_events':[],'settings':{}}

    for i in range(count):

        row={'id':'draft-'+str(i),'title':'Synthetic draft '+str(i),'body':('Synthetic collector article %d. '%i)*400,'status':'Draft','owner_id':USER['id'],'article_draft':('Synthetic collector article %d. '%i)*400,'article_title':'Synthetic draft '+str(i)}

        state['blog_records'].append(row)

        digest=m.revision(row)

        for j in range(history):

            state['review_decisions'].append({'target':row['id'],'revision':digest if j%3 else 'stale','decision':'Approved' if i%2 else 'Needs review'})

    return state



def decisions(m,state):return [m.valid_decision(state,r) for r in state['blog_records']+state['blog_projects']]

def run(diagnose=False):

    isolated();import seo_phase1 as m

    old=baseline(); result={'workloads':{}}

    for count,history in [(0,0),(1,1),(10,2),(200,20)]:

        state=fixture(count,history);samples={'baseline':[],'candidate':[]}

        expected=decisions(old,state)

        for i in range(7):

            for name,mod in [('baseline',old),('candidate',m)][::(-1 if i%2 else 1)]:

                start=time.perf_counter();actual=decisions(mod,state);samples[name].append((time.perf_counter()-start)*1000);assert actual==expected

        result['workloads'][str(count)]={'drafts':count,'history_per_draft':history,'samples_ms':samples}

    if diagnose:
        from unittest.mock import patch
        state=fixture()
        with patch.object(old,'revision',wraps=old.revision) as calls:decisions(old,state);result['baseline_revision_calls']=calls.call_count
        return result

    from unittest.mock import patch
    state=fixture()
    result['revision_calls']={}
    for name,mod in [('baseline',old),('candidate',m)]:
        with patch.object(mod,'revision',wraps=mod.revision) as calls:decisions(mod,state);result['revision_calls'][name]=calls.call_count
    state=fixture(20,6);expected=decisions(old,state)

    with ThreadPoolExecutor(max_workers=6) as pool:

        assert all(x==expected for x in pool.map(lambda _:decisions(m,state),range(30)))

    for _ in range(40):assert decisions(m,state)==expected

    # Distinct calls must observe edits, historical invalidation and final history order.

    cases=0

    for i in range(60):

        state=fixture(i%12,i%8)

        if state['blog_records']:

            state['blog_records'][0]['body']+=' changed';state['review_decisions'].reverse()

        assert decisions(m,state)==decisions(old,state);cases+=1

    result.update(varied=cases,concurrent=30,soak=40)

    return result



APP="""
import sys
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import streamlit as st
import seo_blog_review as ui
import benchmark_seo_review as b
import seo_phase1
st.set_page_config(layout='wide',page_title='SEO Article Review')
variant=st.query_params.get('variant','baseline')
ui.model=b.baseline() if variant=='baseline' else seo_phase1
ui.model.local_mode=lambda:True
if 'synthetic-review-state' not in st.session_state:st.session_state['synthetic-review-state']=b.fixture()
state=st.session_state['synthetic-review-state']
class Store:
 def load(self):return state
ui.render_review(b.USER,Store(),requested='draft-199')
st.markdown('<span data-review-variant="'+variant+'"></span>',unsafe_allow_html=True)
"""
def streamlit_workflow():

    isolated()

    from streamlit.testing.v1 import AppTest

    result={}

    for name in ('baseline','candidate'):

        app=AppTest.from_string(APP);app.query_params['variant']=name;app.run(timeout=60)

        assert not app.exception,str(app.exception)

        samples=[]

        for _ in range(7):

            start=time.perf_counter();app.run(timeout=60);samples.append((time.perf_counter()-start)*1000)

            assert not app.exception,str(app.exception)

            assert any('Draft · Approved · 0 images · Internal review only' in x.value for x in app.caption)
            assert len(app.selectbox[0].options)==200 and app.selectbox[0].value==199

        result[name]=samples

    return result



def browser():

    isolated()

    import os,subprocess,urllib.request

    from playwright.sync_api import sync_playwright

    from PIL import Image,ImageChops

    out=Path('/tmp/review-speed-evidence');out.mkdir(exist_ok=True)

    appfile=Path('/tmp/review_speed_app.py');appfile.write_text(APP)

    proc=subprocess.Popen([os.sys.executable,'-m','streamlit','run',str(appfile),'--server.address=127.0.0.1','--server.port=8511','--server.headless=true','--browser.gatherUsageStats=false'],stdout=(out/'streamlit.log').open('w'),stderr=subprocess.STDOUT,env={**os.environ,'PYTHONPATH':'/tmp/source:/tmp/source/scripts'})

    result={'readiness_ms':{},'parity':{},'errors':[]}

    try:

        for _ in range(100):

            try:urllib.request.urlopen('http://127.0.0.1:8511/_stcore/health',timeout=1);break

            except OSError:time.sleep(.1)

        with sync_playwright() as pw:

            browser=pw.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--disable-partial-raster','--num-raster-threads=1','--disable-skia-runtime-opts','--disable-lcd-text','--font-render-hinting=none','--force-color-profile=srgb'])

            def ready(page,name):

                page.get_by_text('Draft · Approved · 0 images · Internal review only',exact=True).wait_for()

                page.locator('[data-review-variant="'+name+'"]').wait_for(state='attached')

                assert page.locator('[data-testid="stException"]').count()==0

                assert page.get_by_role('button',name='Approve draft',exact=True).is_disabled()

            for mode,width,height in [('desktop',1440,1080),('mobile',390,844)]:

                for name in ('baseline','candidate'):

                    samples=[]

                    for _ in range(3):

                        context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=1);page=context.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))

                        start=time.perf_counter();page.goto('http://127.0.0.1:8511/?variant='+name);ready(page,name);samples.append((time.perf_counter()-start)*1000);context.close()

                    result['readiness_ms'][mode+'-'+name]=samples

                context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=1);page=context.new_page();frames={}

                for name in ('baseline','candidate'):

                    if name=='baseline':page.goto('http://127.0.0.1:8511/?variant=baseline')

                    else:page.goto('http://127.0.0.1:8511/?variant=candidate')

                    ready(page,name);page.mouse.move(0,0);page.locator('[data-testid="stStatusWidget"]').wait_for(state='hidden');page.evaluate('document.fonts.ready');page.wait_for_timeout(2000)

                    page.evaluate("document.querySelector('[data-testid=stMain]').scrollTop=0");frame=out/(mode+'-'+name+'.png');page.screenshot(path=str(frame),animations='disabled',style='*,*::before,*::after {transition:none!important;animation:none!important;caret-color:transparent!important;}');frames[name]=(frame,page.locator('body').inner_text())

                a,b=(Image.open(frames[n][0]).convert('RGB') for n in ('baseline','candidate'));diff=ImageChops.difference(a,b);diff.save(out/(mode+'-difference.png'));changed=sum(px!=(0,0,0) for px in diff.getdata());assert changed==0,(mode,changed,diff.getbbox());assert frames['baseline'][1]==frames['candidate'][1] and len(frames['candidate'][1])>100

                result['parity'][mode]={'changed_pixels':changed,'text_length':len(frames['candidate'][1])};context.close()

            browser.close()

        assert not result['errors'];return result

    finally:proc.terminate();proc.wait(timeout=15)

