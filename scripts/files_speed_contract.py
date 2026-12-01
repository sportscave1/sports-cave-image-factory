"""Private populated Files API workload; executed only by verify_files_speed."""
from pathlib import Path
import asyncio
import cProfile
import io
import json
import os
import pstats
import statistics
import sys
import time
from unittest.mock import patch

if not Path('/opt/studio/entry.py').is_file() or {p.name for p in Path('/sys/class/net').iterdir()} != {'lo'}:
    raise RuntimeError('Reviewed network-none preview required')
sys.path.insert(0, '/tmp/source')
for name, source in MODULES.items():
    Path('/tmp/source', name).write_text(source)
for name, source in TESTS.items():
    path = Path('/tmp/source', name)
    path.parent.mkdir(exist_ok=True)
    path.write_text(source)
Path('/tmp/source/tests/__init__.py').touch()
import importlib
importlib.invalidate_caches()
import baseline_files
import files_upload_api as candidate
ROOT = '/Synthetic Team/Artwork'
USER = dict(id='files-synthetic', role='worker', is_active=True,
            account_status='active', timezone='Australia/Sydney', page_permissions=['files'])
ENTRIES = [dict(name=f'Artwork {n:04d}.jpg', path_display=f'{ROOT}/Artwork {n:04d}.jpg',
                **{'.tag': 'file'}, id=f'id:synthetic{n}', rev=f'rev{n}', size=1234567+n,
                server_modified='2026-11-29T01:02:03Z', dimensions=dict(width=1600, height=1200))
           for n in range(2000)]
CONTEXT = dict(access_token='synthetic-only', root_path=ROOT)

def request(module):
    return module.Request(dict(type='http', method='GET', path='/api/files-list',
        query_string=b'', headers=[], scheme='http', server=('127.0.0.1', 8502)))

def run(module):
    with patch.object(module, '_request_user', return_value=USER), \
         patch.object(module, '_dropbox_context', return_value=CONTEXT), \
         patch.object(module, '_directory_entries', return_value=ENTRIES):
        response = asyncio.run(module.list_files(request(module)))
    assert response.status_code == 200, response.body[:1000]
    value = json.loads(response.body)
    assert len(value['items']) == 2000
    return response.body

reference = run(baseline_files)
results = {}
for label, module in [('baseline', baseline_files), ('candidate', candidate)]:
    samples = []
    cpu = []
    for _ in range(5):
        started = time.perf_counter(); processor = time.process_time()
        assert run(module) == reference
        cpu.append((time.process_time()-processor)*1000)
        samples.append((time.perf_counter()-started)*1000)
    results[label] = dict(samples_ms=samples, cpu_ms=cpu, response_bytes=len(reference))
profiler = cProfile.Profile(); profiler.runcall(run, baseline_files)
stream = io.StringIO(); pstats.Stats(profiler, stream=stream).sort_stats('cumtime').print_stats(32)
print(stream.getvalue(), flush=True)
evidence = dict(measurements=results,
    baseline_samples_ms=results['baseline']['samples_ms'],
    candidate_samples_ms=results['candidate']['samples_ms'], functional_checks_passed=False)
if DIAGNOSE:
    print('FILES_SPEED_RESULT='+json.dumps(evidence), flush=True)
    raise SystemExit(0)

# Cross-product compares the old implementation, including Unicode/case, legacy
# malformed dates, folder activity, daylight-saving folds and missing metadata.
checks = []
from datetime import datetime, timezone
extensions = ['JPG','jpeg','png','WEBP','gif','pdf','PSB','PSD','txt','docx','xlsx','csv',
              'zip','mov','ai','indd','eps','unknown','','\u0130','\u00df','\u03c2']
dates = ['', None, 'invalid', '2026-11-29T01:02:03Z', '2026-04-04T15:30:00Z',
         '2026-04-04T16:30:00Z', datetime(2026, 1, 1, tzinfo=timezone.utc)]
count = 0
for extension in extensions:
    for date in dates:
        for zone in ['UTC','Asia/Manila','Australia/Sydney','America/New_York','invalid-zone','']:
            for tag in ['file','folder']:
                name = 'Synthetic.'+extension
                entry = dict(name=name, path_display=ROOT+'/'+name, **{'.tag':tag},
                    server_modified=date, latest_activity=date, size=1234, rev='one')
                assert candidate._public_file_item(entry, ROOT, timezone_name=zone) == baseline_files._public_file_item(entry, ROOT, timezone_name=zone)
                count += 1
checks.append(f'{count} complete row dictionaries identical across file/folder/Unicode/DST/invalid-date cases')
from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(max_workers=3) as executor:
    values = list(executor.map(lambda _: [candidate._public_file_item(row,ROOT,timezone_name='Australia/Sydney') for row in ENTRIES], range(9)))
assert all(value == json.loads(reference)['items'] for value in values)
for _ in range(20):
    assert run(candidate) == reference
checks.append('Nine populated row preparations on3threads and20full API read soak preserve exact output; no new cache/shared mutable state')
import unittest
suite = unittest.defaultTestLoader.loadTestsFromNames(['tests.test_files_metadata_speed',
    'tests.test_files_performance_v2'])
# Installer packaging and host source/config assertions need files intentionally
# absent from the preview export. Run those in the normal offline release suite;
# keep all remaining real Files API tests in this isolated acceptance.
def cases(suite):
    for case in suite:
        if isinstance(case, unittest.TestSuite):
            yield from cases(case)
        else:
            yield case
for name in ['tests.test_files_window.FilesWindowApiTests',
             'tests.test_files_upload_api.DropboxChunkUploadManagerTests']:
    for case in cases(unittest.defaultTestLoader.loadTestsFromName(name)):
        if case._testMethodName not in {
            'test_helper_package_selects_real_windows_and_macos_installers',
            'test_desktop_helper_package_is_an_explicit_authenticated_download'}:
            suite.addTest(case)
test_result = unittest.TextTestRunner(verbosity=1).run(suite)
assert test_result.wasSuccessful() and not test_result.skipped
checks.append(f'{test_result.testsRun}focused Files unittest contracts passed,zero skips,inside network-none boundary')

# Real standalone Files HTML and real read routes. Only Dropbox transport and
# synthetic account lookup are replaced; auth/path checks and pagination stay real.
SERVER = '''
import sys,os,importlib,io,json
sys.path.insert(0,'/tmp/source')
from pathlib import Path
from PIL import Image
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.responses import Response
api=importlib.import_module(os.environ['FILES_VARIANT'])
fixture=json.loads(Path('/tmp/files-fixture.json').read_text())
user=fixture['user']; rows=fixture['rows']; root=fixture['root']
api.os_accounts.DEFAULT_STORE.get_user=lambda uid:user if uid==user['id'] else {}
api._dropbox_context=lambda **kw:dict(access_token='synthetic-only',root_path=root)
def folder_page(token,path,*,cursor='',limit=500,**kw):
    start=int(cursor or 0); end=min(start+limit,len(rows))
    return dict(entries=rows[start:end],has_more=end<len(rows),cursor=str(end))
api.dropbox_integration.list_folder_page=folder_page
api.dropbox_integration.list_folder=lambda *a,**kw:rows
image=io.BytesIO();Image.new('RGB',(128,96),'#395268').save(image,'JPEG')
api.dropbox_integration.get_thumbnail_bytes=lambda *a,**kw:image.getvalue()
allowed={'/files-window','/files-original-actions.js','/api/files-list','/api/files-thumbnail'}
routes=[Route(path,endpoint,methods=list(methods)) for path,endpoint,methods in api.FILES_UPLOAD_ROUTES if path in allowed]
app=Starlette(routes=routes)
import uvicorn
uvicorn.run(app,host='127.0.0.1',port=8502,log_level='warning')
'''
Path('/tmp/files-speed-server.py').write_text(SERVER)
Path('/tmp/files-fixture.json').write_text(json.dumps(dict(user=USER, rows=ENTRIES, root=ROOT)))
import subprocess
import urllib.request
import hashlib
from playwright.sync_api import sync_playwright, expect
from PIL import Image, ImageChops
frames = Path('/tmp/files-speed-evidence'); frames.mkdir()
browser_samples = {}; interaction_samples = {}; browser_checks = []; api_samples = {}
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, chromium_sandbox=True,
        args=['--disable-background-networking','--disable-component-update','--num-raster-threads=1','--renderer-process-limit=2'])
    try:
        for label, variant in [('baseline','baseline_files'), ('candidate','files_upload_api')]:
            log = open('/tmp/files-browser-'+label+'.log','w')
            process = subprocess.Popen([sys.executable,'-B','/tmp/files-speed-server.py'],
                env=dict(os.environ,FILES_VARIANT=variant),stdout=log,stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    try:
                        urllib.request.urlopen('http://127.0.0.1:8502/files-window',timeout=1)
                    except urllib.error.HTTPError:
                        break  # Unauthenticated endpoint correctly rejects.
                    except OSError:
                        assert process.poll() is None, Path(log.name).read_text()[-2000:]
                        time.sleep(.1)
                    else:
                        raise AssertionError('Anonymous Files page unexpectedly allowed')
                browser_samples[label]=[]; interaction_samples[label]=[]; api_samples[label]=[]
                contexts=[]
                for index in range(3):
                    context=browser.new_context(viewport=dict(width=1280,height=900))
                    contexts.append(context)
                    token=candidate.sc_auth.create_user_auth_token(USER['id'],password=candidate.sc_auth.DEFAULT_APP_PASSWORD)
                    context.add_cookies([dict(name=candidate.sc_auth.AUTH_COOKIE_NAME,value=token,url='http://127.0.0.1:8502')])
                    context.route('**/*',lambda route:route.continue_() if route.request.url.startswith('http://127.0.0.1:8502/') and route.request.method=='GET' else route.abort())
                    page=context.new_page(); errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
                    start=time.perf_counter()
                    page.goto('http://127.0.0.1:8502/files-window',wait_until='domcontentloaded')
                    page.wait_for_function("document.querySelector('#itemCount')?.textContent === '2000 items'",timeout=30000)
                    browser_samples[label].append((time.perf_counter()-start)*1000)
                    start=time.perf_counter()
                    page.locator('#searchInput').fill('Artwork 1999')
                    row=page.locator('.file-item').filter(has_text='Artwork 1999.jpg')
                    expect(row).to_have_count(1)
                    row.click(button='right')
                    page.locator('#menu').get_by_text('Properties',exact=True).click()
                    expect(page.locator('#modal')).to_contain_text('Artwork 1999.jpg')
                    expect(page.locator('#modal')).to_contain_text('JPEG image')
                    interaction_samples[label].append((time.perf_counter()-start)*1000)
                    page.locator('#modal').get_by_role('button',name='OK',exact=True).click()
                    if index==2:
                        for view,width,height in [('desktop',1280,900),('mobile',390,844)]:
                            page.set_viewport_size(dict(width=width,height=height))
                            page.wait_for_function("[...document.images].every(i=>i.complete)")
                            page.mouse.move(0,0); page.evaluate('document.activeElement?.blur()')
                            page.wait_for_timeout(400)
                            page.screenshot(path=str(frames/f'{label}-{view}.png'),full_page=True,animations='disabled')
                    page.locator('#searchInput').fill('absent synthetic')
                    page.wait_for_function("document.querySelectorAll('.file-item').length===0")
                    page.locator('#searchInput').fill('Artwork 0000')
                    expect(page.locator('.file-item')).to_have_count(1)
                    assert not errors, errors
                    # Each tab remains mounted while the following sessions load.
                for context in contexts:
                    page=context.pages[0];page.locator('#searchInput').fill('')
                    page.wait_for_function("document.querySelector('#itemCount')?.textContent === '2000 items'")
                    page.reload(wait_until='domcontentloaded')
                    # Files deliberately restores the saved folder search. Clear
                    # it explicitly before asserting the unfiltered row count.
                    page.locator('#searchInput').fill('')
                    page.wait_for_function("document.querySelector('#itemCount')?.textContent === '2000 items'")
                    context.close()
                browser_checks.append(label+':3authenticated tabs full2000item readiness,last-item search/properties,empty/restored filter,reload/unmount; no browser exceptions')
            finally:
                process.terminate(); process.wait(timeout=15); log.close()
    finally:
        browser.close()
pixel_changes={}
for view in ['desktop','mobile']:
    before=Image.open(frames/f'baseline-{view}.png').convert('RGB')
    after=Image.open(frames/f'candidate-{view}.png').convert('RGB')
    assert before.size==after.size
    changed=sum(pixel!=(0,0,0) for pixel in ImageChops.difference(before,after).getdata())
    pixel_changes[view]=changed
    assert changed==0, (view,changed)
evidence.update(functional_checks_passed=True,behaviour_preserved=True,
    tests=checks+browser_checks,browser_samples_ms=browser_samples,
    interaction_samples_ms=interaction_samples,pixel_changes=pixel_changes)
print('FILES_SPEED_RESULT='+json.dumps(evidence),flush=True)
