"""Populated report creation in the reviewed network-isolated preview."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import cProfile,importlib.util,io,json,pstats,statistics,sys,time
from pathlib import Path


def isolated():
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()}=={'lo'}


def load(path='/tmp/source/csv_baseline.py'):
    spec=importlib.util.spec_from_file_location('csv_baseline',path)
    m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m);return m


def fixture(count=5000):
    isolated()
    import daily_activity_reporting as r
    from tests.test_daily_activity_reporting import account,activity
    now=datetime(2026,12,28,6,tzinfo=timezone.utc)
    accounts=[account(str(i),'Synthetic staff '+str(i),email=str(i)+'@example.invalid',role='admin' if i==0 else 'worker') for i in range(25)]
    rows=[activity(str(i),now-timedelta(seconds=i),'files_uploaded',str(i%25),'Synthetic staff '+str(i%25),message='Synthetic completed file '+str(i),metadata={'item':'Synthetic item '+str(i)}) for i in range(count)]
    return dict(period=r.build_report_period(now),accounts=accounts,activity_rows=rows,owner_email='0@example.invalid',recipient='0@example.invalid')


def profile():
    import daily_activity_reporting as r
    args=fixture();pr=cProfile.Profile();pr.enable();result=r.build_report_snapshot(**args);pr.disable();s=io.StringIO();pstats.Stats(pr,stream=s).sort_stats('cumtime').print_stats(22);print(s.getvalue())
    samples=[];csv_samples=[]
    for _ in range(3):
        t=time.perf_counter();r.build_report_snapshot(**args);samples.append((time.perf_counter()-t)*1000)
        t=time.perf_counter();r.render_report_csv(result);csv_samples.append((time.perf_counter()-t)*1000)
    print(json.dumps(dict(build_ms=samples,csv_ms=csv_samples,actions=result['summary']['total_actions'],csv_bytes=len(result['csv_content'].encode()))))

def run():
    isolated();import daily_activity_reporting as candidate
    old=load();result=dict(timings={},csv_ms={},parity_cases=0,concurrent=24,soak=40)
    for count in (0,1,10,5000):
        args=fixture(count);expected=old.build_report_snapshot(**args)
        times={n:[] for n in ('baseline','candidate')};csv_times={n:[] for n in times}
        for i in range(7):
            for name,module in [('baseline',old),('candidate',candidate)][::(-1 if i%2 else 1)]:
                t=time.perf_counter();actual=module.build_report_snapshot(**args);times[name].append((time.perf_counter()-t)*1000)
                assert actual==expected
                t=time.perf_counter();text=module.render_report_csv(expected);csv_times[name].append((time.perf_counter()-t)*1000)
                assert text==expected['csv_content']
        result['timings'][str(count)]=times;result['csv_ms'][str(count)]=csv_times
    # Varied valid, malicious and fallback cells must retain exact CSV bytes.
    import random,tracemalloc
    rng=random.Random(1229)
    values=['',' ordinary ','=SUM(A1)','+1','-3','@value','quote,"comma\nnew line',
            'api_key=synthetic-value','Traceback (most recent call last): private', 'x'*2500,None,0,42]
    snapshot=old.build_report_snapshot(**fixture(100))
    for _ in range(100):
        s=deepcopy(snapshot)
        for row in s['activities']:
            for key in ('action','page','item','details','status'):row[key]=rng.choice(values)
        assert candidate.render_report_csv(s)==old.render_report_csv(s)
        result['parity_cases']+=1
    # Diverse strings saturate the bound; large strings/custom objects are not retained.
    s=deepcopy(snapshot)
    for i,row in enumerate(s['activities']):
        row['details']='Different '+str(i);row['item']='Distinct '+str(i);row['action']='Action '+str(i)
    s['staff'][0]['timezone']='Invalid/Zone'
    assert candidate.render_report_csv(s)==old.render_report_csv(s)
    # Immediate edits and independent exports/sessions see the current values.
    s['staff'][0]['display_name']='Edited =name'
    assert candidate.render_report_csv(s)==old.render_report_csv(s)
    expected=[old.render_report_csv(s),old.render_report_csv(snapshot)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        actual=list(pool.map(lambda i:candidate.render_report_csv([s,snapshot][i%2]),range(24)))
    assert actual==[expected[i%2] for i in range(24)]
    for i in range(40):assert candidate.render_report_csv([s,snapshot][i%2])==expected[i%2]
    large=old.build_report_snapshot(**fixture())
    peaks={}
    for name,module in [('baseline',old),('candidate',candidate)]:
        tracemalloc.start();module.render_report_csv(large);_,peaks[name]=tracemalloc.get_traced_memory();tracemalloc.stop()
    result['peak_bytes']=peaks;assert peaks['candidate']<peaks['baseline']+1200000
    for count in ('0','1','10'):
        assert statistics.median(result['timings'][count]['candidate'])<=statistics.median(result['timings'][count]['baseline'])+1
    assert statistics.median(result['timings']['5000']['candidate'])<.95*statistics.median(result['timings']['5000']['baseline'])
    return result

APP='''import sys
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import streamlit as st
from unittest.mock import patch
from types import SimpleNamespace
import benchmark_reporting_csv as bench
import daily_activity_reporting as candidate
import reporting_page as page
st.set_page_config(layout='wide')
if st.button('Reload report'):st.session_state['candidate']=True
variant='candidate' if st.session_state.get('candidate') else st.query_params.get('variant','candidate')
p=candidate if variant=='candidate' else bench.load()
args=bench.fixture()
with patch.object(page,'_load_today_snapshot',side_effect=lambda *a:p.build_report_snapshot(**args)):
 snapshot=page._render_today({},args['period'].end_utc,SimpleNamespace(timezone_name='Australia/Sydney',send_hour=17),SimpleNamespace(recipient='0@example.invalid'),False)
 page._render_staff_summary(snapshot)
st.caption('Loaded 5000 activities across 25 staff')
st.download_button('Download report CSV',snapshot['csv_content'],file_name=snapshot['csv_filename'])
st.markdown('<span data-country-variant="'+variant+'"></span>',unsafe_allow_html=True)
'''


def workflow():
    isolated();from streamlit.testing.v1 import AppTest
    apps={};result=dict(render_ms={n:[] for n in ('baseline','candidate')},rows={})
    for name in ('baseline','candidate'):
        app=AppTest.from_string(APP);app.query_params['variant']=name;app.run(timeout=60)
        assert not app.exception,str(app.exception)
        assert any(v.value=='5000' for v in app.metric)
        assert len(app.dataframe[0].value)==25
        apps[name]=app
    for i in range(7):
        for name in ['baseline','candidate'][::(-1 if i%2 else 1)]:
            t=time.perf_counter();apps[name].run(timeout=60);result['render_ms'][name].append((time.perf_counter()-t)*1000)
            assert not apps[name].exception
    assert apps['baseline'].dataframe[0].value.equals(apps['candidate'].dataframe[0].value)
    assert [(v.label,v.value) for v in apps['baseline'].metric]==[(v.label,v.value) for v in apps['candidate'].metric]
    result['rows']={'baseline':25,'candidate':25}
    return result


def browser():
    isolated()
    import os, subprocess, urllib.request
    from playwright.sync_api import sync_playwright
    from PIL import Image, ImageChops
    out = Path('/tmp/reporting-csv-speed-evidence'); out.mkdir(exist_ok=True)
    appfile = Path('/tmp/reporting_csv_app.py'); appfile.write_text(APP)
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
                page.get_by_text('Loaded 5000 activities across 25 staff',exact=True).wait_for()
                page.locator('[data-country-variant="'+name+'"]').wait_for(state='attached')
                page.get_by_role('button',name='Download report CSV',exact=True).wait_for()
                assert page.locator('[data-testid="stDataFrame"]').count() == 1
                assert page.locator('[data-testid="stException"]').count() == 0
            for mode,width,height in [('desktop',1440,1080),('mobile',390,844)]:
                for name in ('baseline','candidate'):
                    samples = []
                    for _ in range(3):
                        context = browser.new_context(viewport=dict(width=width,height=height),device_scale_factor=2)
                        page = context.new_page(); page.on('pageerror',lambda e:result['errors'].append(str(e)))
                        start = time.perf_counter(); page.goto('http://127.0.0.1:8511/?variant='+name)
                        ready(page,name); samples.append((time.perf_counter()-start)*1000)
                        context.close()
                    result['readiness_ms'][mode+'-'+name] = samples
                context = browser.new_context(viewport=dict(width=width,height=height),device_scale_factor=2)
                page = context.new_page(); snapshots = {}
                for name in ('baseline','candidate'):
                    if name=='baseline': page.goto('http://127.0.0.1:8511/?variant=baseline')
                    else:
                        page.get_by_role('button',name='Reload report',exact=True).click()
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
