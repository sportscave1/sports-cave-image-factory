"""Populated Reviews importer, run only in the reviewed isolated preview."""
from pathlib import Path
import csv
import io
import importlib.util
import time


def isolated():
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}


def fixture(count=10000):
    output=io.StringIO();writer=csv.writer(output)
    writer.writerow(['source_review_id','review_type','product_handle','reviewer_name','rating','title','body','review_date','status'])
    for i in range(count):
        writer.writerow([f'synthetic-{i}','product','synthetic-print','Synthetic collector',i%5+1,
                         'Synthetic review '+str(i),'Synthetic CSV only. '+('Detailed feedback, semicolon; Unicode é 🏀. '*12),
                         '2026-01-01','Published'])
    return output.getvalue().encode('utf-8-sig')


def baseline():
    spec=importlib.util.spec_from_file_location('reviews_csv_baseline','/tmp/source/reviews_csv_baseline.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


APP='''
import sys
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import streamlit as st
from unittest.mock import patch
import benchmark_reviews_csv as b
import reviews_page
st.set_page_config(layout='wide',page_title='Reviews')
variant=st.query_params.get('variant','baseline')
p=b.baseline() if variant=='baseline' else reviews_page
st.session_state['reviews-tabs']='Import reviews'
class Store:
 def q(self,*a,**kw):return []
 def imports(self):
  if 'synthetic-confirmation' not in st.session_state:return []
  assert st.session_state['synthetic-dispatches']==1
  source,name,total,invalid=st.session_state['synthetic-confirmation']
  return [dict(id='synthetic',label='Synthetic confirmed '+source+' '+str(total),status='COMPLETED',cursor=total,total=total,imported=total,duplicates=0,unresolved=0,invalid=invalid)]
 def match_products(self,hints):return [None for _ in hints]
 def enqueue_import(self,*args):
  st.session_state['synthetic-confirmation']=(args[1],args[2],len(args[3]),args[4])
  st.session_state['synthetic-payload']=args[3]
  st.session_state['synthetic-dispatches']=st.session_state.get('synthetic-dispatches',0)+1
store=Store()
user={'id':'synthetic-review-owner','role':'admin','is_active':True,'permissions':{}}
# Keep the synthetic datastore adapter installed for fragment-only reruns too.
# A context manager would restore asynchronous reads after the initial app run.
p.read=lambda state,key,fn,ttl=60:(fn(),'READY')
if st.query_params.get('synthetic_upload')=='1':
 class Upload:
  name='synthetic.csv'
  def getvalue(self):
   if 'synthetic-csv' not in st.session_state:st.session_state['synthetic-csv']=b.fixture()
   return st.session_state['synthetic-csv']
 with patch.object(st,'file_uploader',return_value=Upload()):p.render_page(user,store=store)
else:p.render_page(user,store=store)
st.markdown('<span data-csv-variant="'+variant+'"></span>',unsafe_allow_html=True)
'''


def streamlit_workflow():
    isolated()
    from streamlit.testing.v1 import AppTest
    from unittest.mock import patch
    result={};payloads=[]
    for name in ('baseline','candidate'):
        app=AppTest.from_string(APP);app.query_params.update(variant=name,synthetic_upload='1');app.run(timeout=60)
        assert not app.exception,str(app.exception)
        assert any(x.label=='Validate import' for x in app.button)
        samples=[]
        for i in range(7):
            # Real column-mapping widget rerun with all 10,000 rows still loaded.
            box=next(x for x in app.selectbox if x.label=='Title')
            start=time.perf_counter();box.set_value('title' if i%2 else 'body').run(timeout=60);samples.append((time.perf_counter()-start)*1000)
            assert not app.exception,str(app.exception)
            assert next(x for x in app.selectbox if x.label=='Title').value==('title' if i%2 else 'body')
            assert len(app.dataframe[0].value)==5
        result[name]=samples
        next(x for x in app.selectbox if x.label=='Title').set_value('title').run(timeout=60)
        next(x for x in app.button if x.label=='Validate import').click().run(timeout=60)
        assert not app.exception,str(app.exception)
        assert any('Ready: 10,000' in x.value for x in app.caption)
        # AppTest requests full reruns rather than fragment reruns. Capture the
        # unchanged fragment request here; real browser confirmation below runs it.
        with patch('streamlit.rerun') as rerun:
            next(x for x in app.button if x.label=='Confirm import').click().run(timeout=60)
        rerun.assert_called_once_with(scope='fragment')
        assert not app.exception,str(app.exception)
        assert app.session_state['synthetic-dispatches']==1
        assert app.session_state['synthetic-confirmation']==('csv','synthetic.csv',10000,0)
        assert 'preview_key' not in app.session_state['reviews_state']
        payloads.append(app.session_state['synthetic-payload'])
    assert payloads[0]==payloads[1]
    return result


def run(diagnose=False):
    isolated()
    import reviews_page as candidate
    from reviews_import import read_csv
    old=baseline();result={'workloads':{},'fixture_bytes':len(fixture())}
    for count in (0,10,10000):
        data=fixture(count);expected=read_csv(data);times={'baseline':[],'candidate':[],'cold_candidate':[]}
        state={}
        def cached():
            with __import__('unittest.mock',fromlist=['patch']).patch.object(candidate,'state',return_value=state):
                return candidate.import_csv(data) if hasattr(candidate,'import_csv') else read_csv(data)
        assert cached()==expected
        for i in range(7):
            for name,fn in [('baseline',lambda:read_csv(data)),('candidate',cached)][::(-1 if i%2 else 1)]:
                start=time.perf_counter();actual=fn();times[name].append((time.perf_counter()-start)*1000);assert actual==expected
            state.clear();start=time.perf_counter();assert cached()==expected;times['cold_candidate'].append((time.perf_counter()-start)*1000)
        result['workloads'][str(count)]=times
    import sys
    seen=set()
    def size(value):
        if id(value) in seen:return 0
        seen.add(id(value));total=sys.getsizeof(value)
        if isinstance(value,dict):total+=sum(size(k)+size(v) for k,v in value.items())
        elif isinstance(value,(tuple,list)):total+=sum(size(x) for x in value)
        return total
    result['retained_fixture_bytes']=size(state)
    return result


def browser():
    isolated()
    import os,subprocess,urllib.request
    from playwright.sync_api import sync_playwright
    from PIL import Image,ImageChops
    out=Path('/tmp/csv-speed-evidence');out.mkdir(exist_ok=True)
    appfile=Path('/tmp/csv_speed_app.py');appfile.write_text(APP)
    proc=subprocess.Popen([os.sys.executable,'-m','streamlit','run',str(appfile),'--server.address=127.0.0.1','--server.port=8511','--server.headless=true','--browser.gatherUsageStats=false'],stdout=(out/'streamlit.log').open('w'),stderr=subprocess.STDOUT,env={**os.environ,'PYTHONPATH':'/tmp/source:/tmp/source/scripts'})
    result={'readiness_ms':{},'mapping_ms':{},'parity':{},'errors':[]}
    try:
        for _ in range(100):
            try:urllib.request.urlopen('http://127.0.0.1:8511/_stcore/health',timeout=1);break
            except OSError:time.sleep(.1)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--disable-partial-raster','--num-raster-threads=1','--disable-skia-runtime-opts','--disable-lcd-text','--font-render-hinting=none','--force-color-profile=srgb'])
            def ready(page,name):
                page.locator('[data-csv-variant="'+name+'"]').wait_for(state='attached')
                page.get_by_role('button',name='Validate import',exact=True).wait_for()
                page.locator('[data-testid="stStatusWidget"]').wait_for(state='hidden')
                assert page.locator('[data-testid="stException"]').count()==0
            for mode,width,height in [('desktop',1440,1080),('mobile',390,844)]:
                for name in ('baseline','candidate'):
                    samples=[];mapping=[]
                    for _ in range(3):
                        context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=1);page=context.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
                        page.goto('http://127.0.0.1:8511/?variant='+name)
                        page.locator('input[type=file]').wait_for(state='attached')
                        start=time.perf_counter();page.locator('input[type=file]').set_input_files({'name':'synthetic.csv','mimeType':'text/csv','buffer':fixture()});ready(page,name);samples.append((time.perf_counter()-start)*1000)
                        # Real mapping change; wait for the server's completed rerun.
                        box=page.get_by_role('combobox',name='Title',exact=True)
                        start=time.perf_counter();box.fill('body');box.press('ArrowDown');box.press('Enter')
                        page.wait_for_timeout(100);page.locator('[data-testid="stStatusWidget"]').wait_for(state='hidden')
                        assert box.input_value()=='body'
                        mapping.append((time.perf_counter()-start)*1000)
                        context.close()
                    result['readiness_ms'][mode+'-'+name]=samples;result['mapping_ms'][mode+'-'+name]=mapping
                context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=1);page=context.new_page();frames={}
                for name in ('baseline','candidate'):
                    page.goto('http://127.0.0.1:8511/?variant='+name)
                    page.locator('input[type=file]').set_input_files({'name':'synthetic.csv','mimeType':'text/csv','buffer':fixture()});ready(page,name)
                    page.mouse.move(0,0);page.evaluate('document.fonts.ready');page.wait_for_timeout(2000)
                    page.evaluate("document.querySelector('[data-testid=stMain]').scrollTop=0")
                    frame=out/(mode+'-'+name+'.png');page.screenshot(path=str(frame),animations='disabled',style='*,*::before,*::after {transition:none!important;animation:none!important;caret-color:transparent!important;}');frames[name]=(frame,page.locator('body').inner_text())
                    # Execute the actual fragment confirmation with a synthetic
                    # store. Network isolation denies any production operation.
                    page.get_by_role('button',name='Validate import',exact=True).click()
                    page.get_by_text('Ready: 10,000',exact=False).wait_for()
                    page.get_by_role('button',name='Confirm import',exact=True).click()
                    page.get_by_text('Synthetic confirmed csv 10000',exact=False).wait_for()
                    assert page.locator('[data-testid="stException"]').count()==0
                a,b=(Image.open(frames[n][0]).convert('RGB') for n in ('baseline','candidate'));diff=ImageChops.difference(a,b);diff.save(out/(mode+'-difference.png'));changed=sum(px!=(0,0,0) for px in diff.getdata());assert changed==0,(mode,changed,diff.getbbox());assert frames['baseline'][1]==frames['candidate'][1]
                result['parity'][mode]={'changed_pixels':changed,'text_length':len(frames['candidate'][1])};context.close()
            browser.close()
        assert not result['errors'];return result
    except Exception:
        try:
            (out/'failure-dom.txt').write_text(page.content())
            print('SYNTHETIC_BROWSER_FAILURE='+page.locator('body').inner_text()[-8000:],flush=True)
        except Exception:pass
        raise
    finally:proc.terminate();proc.wait(timeout=15)
