"""Synthetic archive reads; run only inside the reviewed offline preview."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import csv
import importlib.util
import io
import json
from pathlib import Path
import statistics
import time
from types import SimpleNamespace

DSN = 'postgresql://studio@127.0.0.1:55432/studio?sslmode=disable'
USER = {'id': 'synthetic-admin', 'role': 'admin', 'is_active': True,
        'email': 'synthetic@example.invalid', 'page_permissions': ['reporting']}
IDENTITY = '00000000-0000-4000-8000-000000000024'


def isolated():
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}


def connect():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(DSN, row_factory=dict_row)


BACKEND = SimpleNamespace(connect=connect, is_configured=lambda: True)


def configure(module):
    isolated()
    import os
    os.environ['SPORTS_CAVE_REPORTING_OWNER_EMAIL'] = USER['email']
    module._backend = lambda: BACKEND
    return module


def baseline():
    spec = importlib.util.spec_from_file_location('archive_baseline', '/tmp/source/archive_baseline.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return configure(module)


def fixture(count=5000):
    isolated()
    activities = [dict(action='synthetic_action', item='Synthetic item '+str(i),
                       details='Synthetic completed staff activity '+str(i), status='success')
                  for i in range(count)]
    staff = [dict(id='synthetic-'+str(i), display_name='Synthetic staff '+str(i),
                  activities=activities[i::25]) for i in range(25)]
    html = '<h1>Synthetic staff report</h1>'+''.join(
        '<p>'+r['item']+' — '+r['details']+'</p>' for r in activities)
    out = io.StringIO(); writer = csv.writer(out)
    writer.writerow(['Action', 'Item', 'Details', 'Result'])
    writer.writerows([r['action'], r['item'], r['details'], r['status']] for r in activities)
    with connect() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS activity_report_deliveries(id uuid PRIMARY KEY)')
        conn.execute('''CREATE TABLE IF NOT EXISTS activity_report_archives(
            id uuid PRIMARY KEY, delivery_id uuid, report_date date, status text, subject text,
            staff_summaries jsonb, daily_execution_summary jsonb, report_summary jsonb,
            attention_items jsonb, html_snapshot text, text_snapshot text,
            csv_filename text, csv_content text)''')
        for column,definition in (('purpose',"text DEFAULT 'daily'"),('covered_start_at','timestamptz'),
                                  ('covered_end_at','timestamptz'),('report_timezone',"text DEFAULT 'Australia/Sydney'"),
                                  ('recipient',"text DEFAULT 'synthetic@example.invalid'"),('provider',"text DEFAULT 'resend'"),
                                  ('provider_message_id','text'),('is_test','boolean DEFAULT false'),
                                  ('created_at','timestamptz DEFAULT now()'),('sent_at','timestamptz')):
            conn.execute('ALTER TABLE activity_report_archives ADD COLUMN IF NOT EXISTS '+column+' '+definition)
        conn.execute('DELETE FROM activity_report_archives')
        conn.execute('''INSERT INTO activity_report_archives
            (id,delivery_id,report_date,status,subject,staff_summaries,daily_execution_summary,
             report_summary,attention_items,html_snapshot,text_snapshot,csv_filename,csv_content) VALUES
            (%s,%s,%s,'sent','Synthetic daily report',%s::jsonb,'{}','{}','[]',%s,%s,%s,%s)''',
            (IDENTITY, IDENTITY, date(2026,12,22), json.dumps(staff), html,
             '\n'.join(r['details'] for r in activities), 'synthetic-report.csv', out.getvalue()))
    return dict(activities=count,staff=25,html_bytes=len(html.encode()),csv_bytes=len(out.getvalue().encode()),
                staff_json_bytes=len(json.dumps(staff).encode()))


def workflow(module, identity=IDENTITY, user=USER):
    # Same existing page read-schema context. Each helper still authorises reads.
    with module.page_read_schema({'ready': True}):
        archive = module.get_archive(user, identity)
        download = module.archive_csv(user, identity)
    return archive, download


def run(diagnose=False):
    isolated()
    import reporting_store
    candidate = configure(reporting_store); original = baseline()
    result = dict(workloads={},concurrent=24,soak=30,diagnose=diagnose)
    for count in (0,10,5000):
        workload=fixture(count); samples={'baseline':[],'candidate':[]}
        for i in range(7):
            outputs={}
            for name,module in [('baseline',original),('candidate',candidate)][::(-1 if i%2 else 1)]:
                start=time.perf_counter(); outputs[name]=workflow(module)
                samples[name].append((time.perf_counter()-start)*1000)
            assert outputs['baseline']==outputs['candidate']
        with connect() as conn:
            wide=conn.execute('SELECT * FROM activity_report_archives WHERE id=%s',(IDENTITY,)).fetchone()
            narrow=conn.execute('SELECT csv_filename,csv_content FROM activity_report_archives WHERE id=%s',(IDENTITY,)).fetchone()
        workload.update(samples_ms=samples,wide_json_bytes=len(json.dumps(wide,default=str).encode()),
                        narrow_json_bytes=len(json.dumps(narrow,default=str).encode()))
        result['workloads'][str(count)]=workload
    expected=workflow(original)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(lambda _:workflow(candidate),range(24)))==[expected]*24
    for i in range(30):assert workflow(candidate)==expected
    # Independent full reads stay unchanged, including missing rows.
    missing='00000000-0000-4000-8000-000000009999'
    for module in (original,candidate):
        assert module.get_archive(USER,missing)=={}
        try:module.archive_csv(USER,missing)
        except module.ReportingStoreError as exc:assert str(exc)=='The archived report was not found.'
        else:raise AssertionError('Missing archive accepted')
        for helper in (module.get_archive,module.archive_csv):
            try:helper({'id':'denied','role':'staff','is_active':False},IDENTITY)
            except PermissionError:pass
            else:raise AssertionError('Access denial lost')
    if not diagnose:
        big=result['workloads']['5000']['samples_ms']
        assert statistics.median(big['candidate']) < .9*statistics.median(big['baseline']),big
    return result


APP = '''import sys
sys.path[:0]=['/tmp/source','/tmp/source/scripts']
import streamlit as st
import streamlit.components.v1 as components
import benchmark_reporting_archive as bench
import reporting_store
import reporting_page
st.set_page_config(layout='wide')
if st.button('Reload archive'):st.session_state['candidate']=True
variant='candidate' if st.session_state.get('candidate') else st.query_params.get('variant','candidate')
module=bench.configure(reporting_store) if variant=='candidate' else bench.baseline()
reporting_page.reporting_store=module
with module.page_read_schema({'ready':True}):
 reporting_page._render_sent_reports(bench.USER,True)
st.caption('Archive ready — 5000 synthetic activities')
st.markdown('<span data-country-variant="'+variant+'"></span>',unsafe_allow_html=True)
'''


def streamlit_workflow():
    isolated()
    from streamlit.testing.v1 import AppTest
    result={}
    for name in ('baseline','candidate'):
        app=AppTest.from_string(APP);app.query_params['variant']=name;app.run(timeout=60)
        samples=[]
        for _ in range(7):
            start=time.perf_counter();app.run(timeout=60);samples.append((time.perf_counter()-start)*1000)
            assert not app.exception,str(app.exception)
            assert app.selectbox[-1].options==['2026-12-22 | Sent | Synthetic daily report']
            assert app.caption[0].value=='Archive ready — 5000 synthetic activities'
        result[name]=samples
    return result


def browser():
    isolated()
    import os, subprocess, urllib.request
    from playwright.sync_api import sync_playwright
    from PIL import Image, ImageChops
    out = Path('/tmp/archive-speed-evidence'); out.mkdir(exist_ok=True)
    appfile = Path('/tmp/archive_speed_app.py'); appfile.write_text(APP)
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
                page.get_by_text('Archive ready — 5000 synthetic activities',exact=True).wait_for()
                page.locator('[data-country-variant="'+name+'"]').wait_for(state='attached')
                page.get_by_label('Open report',exact=True).wait_for()
                assert page.get_by_label('Open report',exact=True).count() == 1
                assert page.locator('[data-testid="stException"]').count() == 0
                page.frame_locator('iframe').get_by_text('Synthetic item 4999',exact=False).wait_for()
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
                        page.get_by_role('button',name='Reload archive',exact=True).click()
                        page.mouse.move(0,0)
                    ready(page,name)
                    with page.expect_download() as download_event:
                        page.get_by_role('button',name='Download CSV',exact=True).click()
                    download=download_event.value
                    download.save_as(str(out/(mode+'-'+name+'.csv')))
                    import reporting_store
                    expected=workflow(configure(reporting_store))[1]
                    assert (out/(mode+'-'+name+'.csv')).read_bytes()==expected['content']
                    assert download.suggested_filename==expected['filename']
                    page.mouse.move(0,0)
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
