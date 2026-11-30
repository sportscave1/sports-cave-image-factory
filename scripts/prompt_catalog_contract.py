"""Populated prompt catalogue diagnosis inside the reviewed Docker boundary."""
from pathlib import Path
import cProfile, io, json, pstats, sys, time, statistics
import dataclasses, hashlib, os, subprocess, tracemalloc, unittest, urllib.request
from concurrent.futures import ThreadPoolExecutor
assert Path('/opt/studio/entry.py').is_file()
assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}
sys.path.insert(0,'/tmp/source')
for name,source in {**MODULES,**TESTS}.items():
 p=Path('/tmp/source',name);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(source)
Path('/tmp/source/tests/__init__.py').touch()
import baseline_prompt_library as baseline
import prompt_library as candidate
result={}
def clear(module):
 if hasattr(module, '_catalog_entries'): module._catalog_entries.cache_clear()
def serial(rows):
 return [(p.path,p.symbol,p.category,p.text) for p in rows]
for label,module in [('baseline',baseline),('candidate',candidate)]:
 cold=[]
 for i in range(3):
  clear(module); start=time.perf_counter();module.catalog(Path('/tmp/source'));cold.append((time.perf_counter()-start)*1000)
 result[label+'_cold_samples_ms']=cold
 samples=[]; cpu=[]
 for i in range(5):
  start=time.perf_counter(); cs=time.process_time(); rows=module.catalog(Path('/tmp/source'));cpu.append((time.process_time()-cs)*1000); samples.append((time.perf_counter()-start)*1000)
 profile=cProfile.Profile();profile.runcall(module.catalog,Path('/tmp/source'));out=io.StringIO();pstats.Stats(profile,stream=out).sort_stats('cumulative').print_stats(15);print(label,out.getvalue(),flush=True)
 result[label+'_samples_ms']=samples;result[label+'_cpu_ms']=cpu
 result[label+'_rows']=len(rows);result[label+'_bytes']=sum(len(p.text.encode()) for p in rows)
assert serial(baseline.catalog(Path('/tmp/source')))==serial(candidate.catalog(Path('/tmp/source')))
result['output_sha256']=hashlib.sha256(json.dumps(serial(rows),ensure_ascii=False).encode()).hexdigest()
if DIAGNOSE:
 print('PROMPTS_SPEED_RESULT='+json.dumps(result),flush=True)
 raise SystemExit
assert statistics.median(result['candidate_samples_ms']) < .5 * statistics.median(result['baseline_samples_ms'])

suite=unittest.defaultTestLoader.loadTestsFromNames(['tests.test_prompt_catalog_speed','tests.test_prompt_library'])
tests=unittest.TextTestRunner(verbosity=1).run(suite)
assert tests.wasSuccessful() and not tests.skipped
result['tests']=[f'{tests.testsRun} focused contracts, zero skips: source freshness, stale activation, placeholders, concurrency, failure recovery']
# No customer inputs; use the actual versioned source catalogue (104 populated
# entries at the selected base), and only synthetic admin/session state.
expected=serial(baseline.catalog(Path('/tmp/source')))
clear(candidate)
with ThreadPoolExecutor(max_workers=3) as executor:
 assert all(value==expected for value in executor.map(lambda _:serial(candidate.catalog(Path('/tmp/source'))),range(9)))
result['tests'].append('Three concurrent full-catalogue readers,nine calls,identical104entry output from cold cache')
clear(candidate);tracemalloc.start();candidate.catalog(Path('/tmp/source'))
retained,peak=tracemalloc.get_traced_memory()
for _ in range(30): assert serial(candidate.catalog(Path('/tmp/source')))==expected
after,_=tracemalloc.get_traced_memory();tracemalloc.stop()
result['cache_memory_bytes']=dict(retained=retained,peak=peak,after30=after,entries=candidate._catalog_entries.cache_info().currsize)
assert after-retained < 200000 and after < 8000000
result['tests'].append('30 repeated full-catalogue reads preserve output; bounded retained cache below8MB and growth below200KB')

APP='''
import os,sys,types,importlib
sys.path.insert(0,'/tmp/source')
accounts=types.ModuleType('os_accounts')
accounts.is_admin=lambda user:user.get('role')=='admin'
accounts.account_is_active=lambda user:user.get('is_active',False)
sys.modules['os_accounts']=accounts
lib=importlib.import_module(os.environ['PROMPT_VARIANT'])
import prompt_library
prompt_library.catalog=lib.catalog
import prompts_page
prompts_page.catalog=lib.catalog
import streamlit as st
st.set_page_config(page_title='Synthetic Prompts',layout='wide')
user=dict(id='synthetic-admin',role='admin',is_active=True)
if st.query_params.get('denied'): user['role']='worker'
prompts_page.render_page(user)
'''
Path('/tmp/prompts-app.py').write_text(APP)
from playwright.sync_api import sync_playwright, expect
from PIL import Image, ImageChops
frames=Path('/tmp/prompts-speed-evidence');frames.mkdir()
browser_samples={};interaction_samples={};browser_checks=[]
with sync_playwright() as playwright:
 browser=playwright.chromium.launch(headless=True,chromium_sandbox=True,args=['--disable-background-networking','--disable-component-update','--num-raster-threads=1','--renderer-process-limit=2'])
 try:
  for label,variant in [('baseline','baseline_prompt_library'),('candidate','prompt_library')]:
   log=open('/tmp/prompts-'+label+'.log','w')
   process=subprocess.Popen([sys.executable,'-B','-m','streamlit','run','/tmp/prompts-app.py','--server.address=127.0.0.1','--server.port=8502','--server.headless=true','--server.fileWatcherType=none','--browser.gatherUsageStats=false'],cwd='/tmp/source',env=dict(os.environ,PROMPT_VARIANT=variant,PROMPTS_GITHUB_TOKEN='',RENDER_API_KEY=''),stdout=log,stderr=subprocess.STDOUT)
   contexts=[]
   try:
    for _ in range(100):
     try:
      if urllib.request.urlopen('http://127.0.0.1:8502/_stcore/health',timeout=1).status==200: break
     except OSError:
      assert process.poll() is None,Path(log.name).read_text()[-2000:]
      time.sleep(.1)
    browser_samples[label]=[];interaction_samples[label]=[]
    for index in range(3):
     context=browser.new_context(viewport=dict(width=1280,height=900));contexts.append(context)
     context.route('**/*',lambda route:route.continue_() if route.request.url.startswith('http://127.0.0.1:8502/') else route.abort())
     page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
     start=time.perf_counter();page.goto('http://127.0.0.1:8502',wait_until='domcontentloaded')
     textarea=page.locator('textarea');expect(textarea).to_have_count(1,timeout=45000)
     expect(page.get_by_role('button',name='Save draft',exact=True)).to_be_disabled()
     expect(page.get_by_role('button',name='Activate version',exact=True)).to_be_disabled()
     browser_samples[label].append((time.perf_counter()-start)*1000)
     # Populated category content is complete before claiming readiness.
     from prompt_bundle import combine
     category_rows=[p for p in baseline.catalog(Path('/tmp/source')) if p.category=='Design']
     assert textarea.input_value()==combine(category_rows)
     search=page.get_by_placeholder('Search design prompts…')
     start=time.perf_counter();search.fill('synthetic-does-not-exist');search.press('Enter')
     picker=page.get_by_role('combobox').first
     picker.click();expect(page.get_by_role('option')).to_have_count(1);page.keyboard.press('Escape')
     # Search reaches the true last entry despite the virtualised picker.
     search.fill(category_rows[-1].title);search.press('Enter');picker.click()
     page.get_by_role('option',name=category_rows[-1].title,exact=True).click()
     expect(page.get_by_role('heading',name=category_rows[-1].title,exact=True)).to_be_visible(timeout=15000)
     expect(textarea).to_have_count(1,timeout=15000)
     expect(textarea).to_have_value(category_rows[-1].text)
     interaction_samples[label].append((time.perf_counter()-start)*1000)
     # Editing retains unsaved content through reruns; no save/publish action.
     page.get_by_role('tab',name='Edit prompt',exact=True).click()
     original=textarea.input_value();textarea.fill(original+'\nSynthetic unsaved note');textarea.press('Tab')
     page.get_by_role('button',name='Compare versions',exact=True).click()
     expect(textarea).to_have_value(original+'\nSynthetic unsaved note')
     for category in ['Upload','Ads','Design']:
      page.get_by_role('tab',name=category,exact=True).click()
      expect(page.get_by_placeholder('Search '+category.lower()+' prompts…')).to_be_visible()
      expect(textarea).to_have_count(1)
     assert not errors,errors
     # Fresh deterministic entire view for pixel comparisons, no edited draft.
     if index==2:
      page.reload();expect(textarea).to_have_value(combine(category_rows),timeout=30000)
      for view,width,height in [('desktop',1280,900),('mobile',390,844)]:
       page.set_viewport_size(dict(width=width,height=height));page.mouse.move(0,0);page.evaluate('document.activeElement?.blur()');page.wait_for_timeout(800)
       page.screenshot(path=str(frames/f'{label}-{view}.png'),full_page=True,animations='disabled')
    denied=contexts[0].new_page();denied.goto('http://127.0.0.1:8502/?denied=1')
    expect(denied.get_by_text('Prompts is available to administrators only.',exact=True)).to_be_visible(timeout=30000)
    expect(denied.locator('textarea')).to_have_count(0)
    for context in contexts: context.close()
    browser_checks.append(label+':three retained sessions; fullDesign bundle104total catalogue entries; search empty/restore,lastprompt,edit retention,threecategories,reload/unmount,admin denial,zero page errors')
   except Exception:
    print('BROWSER_FAILURE',label,Path(log.name).read_text()[-3500:],flush=True)
    if contexts:
     print(contexts[-1].pages[0].locator('body').inner_text()[-2500:],flush=True)
    raise
   finally:
    for context in contexts: context.close()
    process.terminate();process.wait(timeout=15);log.close()
 finally: browser.close()
pixel_changes={}
for view in ['desktop','mobile']:
 before=Image.open(frames/f'baseline-{view}.png').convert('RGB');after=Image.open(frames/f'candidate-{view}.png').convert('RGB');assert before.size==after.size
 changed=sum(pixel!=(0,0,0) for pixel in ImageChops.difference(before,after).getdata());pixel_changes[view]=changed
 assert changed==0,(view,changed)
result.update(functional_checks_passed=True,behaviour_preserved=True,browser_samples_ms=browser_samples,interaction_samples_ms=interaction_samples,pixel_changes=pixel_changes)
result['tests']+=browser_checks
print('PROMPTS_SPEED_RESULT='+json.dumps(result),flush=True)
