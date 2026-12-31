"""Populated quiz CPU/output acceptance; only run in the isolated Studio container."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import cProfile
import importlib.util
import io
import json
from pathlib import Path
import pstats
import random
import time
import tracemalloc
from unittest.mock import patch


def catalogue(count=500):
    return [dict(shopify_product_id=str(i+1),
        title='Michael Jordan vs Kobe Bryant Championship Legacy Limited Edition Wall Art '+str(i),
        status='ACTIVE',handle='edition-'+str(i),online_store_url='https://example.test/products/edition-'+str(i),
        tags='SC_SPORT_BASKETBALL, SC_ATHLETE_MICHAEL_JORDAN, moment: Legacy',
        edition={'next_number':i%99+1,'total':100}) for i in range(count)]


def modules(baseline):
    import product_quiz_publish as publisher
    spec=importlib.util.spec_from_file_location('quiz_baseline',baseline)
    original=importlib.util.module_from_spec(spec);spec.loader.exec_module(original)
    spec=importlib.util.spec_from_file_location('quiz_publish_baseline',str(Path(baseline).with_name('quiz_publish_baseline.py')))
    original_publisher=importlib.util.module_from_spec(spec);spec.loader.exec_module(original_publisher)
    original_publisher.classify=original.classify
    return original_publisher,publisher


def run(baseline):
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()} == {'lo'}
    import product_quiz as candidate
    import product_quiz_publish as publisher
    spec=importlib.util.spec_from_file_location('quiz_baseline',baseline)
    original=importlib.util.module_from_spec(spec);spec.loader.exec_module(original)
    original_publisher,publisher=modules(baseline)
    rows=catalogue();unchanged=deepcopy(rows)
    result={'timings':{},'parity_cases':0}
    def compile(module, data, overrides=None, aliases=None):
        target=original_publisher if module is original else publisher
        return target.compile_catalogue(data,overrides or {},aliases or {})
    for count in (0,1,10,500):
        data=rows[:count];samples={'baseline':[],'candidate':[]}
        for i in range(7):
            outputs={}
            for name,module in [('baseline',original),('candidate',candidate)][::(-1 if i%2 else 1)]:
                start=time.perf_counter();outputs[name]=compile(module,data)
                samples[name].append((time.perf_counter()-start)*1000)
            assert outputs['baseline']==outputs['candidate']
        result['timings'][str(count)]=samples
    assert rows==unchanged
    rng=random.Random(1215)
    titles=['Michael Jordan','Kobe Bryant','Lewis Hamilton vs Max Verstappen','Shane Warne','Élan 日本 🏀',
        'MICHAEL---JORDAN','Michael Jordanian','jordan michael','Ｍｉｃｈａｅｌ Ｊｏｒｄａｎ',
        'Michae\u0301l Jordan','',None,'A completely unknown athlete']
    for i in range(90):
        row=deepcopy(rows[i]);row['title']=rng.choice(titles)
        row['status']=rng.choice(['ACTIVE','DRAFT','ARCHIVED'])
        row['edition']=rng.choice([{}, {'blocked':True},{'closed':True},{'exhausted':True},{'deleted':True}])
        row['raw']={'quiz_facts':{'athletes':['MJ']},'tags':['moment: Legacy'],'collections':[]}
        aliases={'MJ':'Michael Jordan'} if i%2 else {}
        override={'subjects':['MJ'],'sports':['Basketball']} if i%3==0 else {}
        assert original.classify(row,override,aliases)==candidate.classify(row,override,aliases)
        assert compile(original,[row],{'gid://shopify/Product/'+str(i+1):override},aliases)==compile(candidate,[row],{'gid://shopify/Product/'+str(i+1):override},aliases)
        result['parity_cases']+=1
    for title in titles:
        edited=deepcopy(rows[0]);edited['title']=title
        assert original.classify(edited)==candidate.classify(edited)
    for row in ({'id':'invalid'}, {'shopify_product_id':'1','raw_json':'{broken'}):
        errors=[]
        for module in (original,candidate):
            try:module.classify(row)
            except Exception as exc:errors.append((type(exc).__name__,str(exc)))
        assert len(errors)==2 and errors[0]==errors[1]
    work=rows[:30];expected=[original.classify(row) for row in work]
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(candidate.classify,work))==expected
    for _ in range(20):assert [candidate.classify(row) for row in work]==expected
    assert compile(original,rows)==compile(candidate,rows)
    result['concurrent_calls']=30;result['soak_calls']=600
    expected_compile=compile(original,work)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert all(value==expected_compile for value in pool.map(lambda _:compile(candidate,work),range(24)))
    for _ in range(20):assert compile(candidate,work)==expected_compile
    result['concurrent_compilations']=24;result['soak_compilations']=20
    for name,module in [('baseline',original),('candidate',candidate)]:
        tracemalloc.start();compile(module,rows);_,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        result[name+'_peak_bytes']=peak
    for name,module in [('baseline',original),('candidate',candidate)]:
        profiler=cProfile.Profile();profiler.enable();compile(module,rows);profiler.disable()
        stream=io.StringIO();pstats.Stats(profiler,stream=stream).sort_stats('cumulative').print_stats(12)
        result[name+'_profile']=stream.getvalue()
        result[name+'_normalization_calls']=sum(e.callcount for e in profiler.getstats() if hasattr(e.code,'co_name') and e.code.co_name==('key' if name=='baseline' else '_key') and e.code.co_filename.endswith(('quiz_baseline.py','product_quiz.py')))
    result['products']=compile(candidate,rows)[0]
    return result


def browser(original_products,candidate_products):
    from playwright.sync_api import sync_playwright
    import product_quiz as q
    from copy import deepcopy
    from PIL import Image,ImageChops
    import hashlib
    runtime=Path('/tmp/source/static/product-quiz/runtime.js').read_text()
    products=deepcopy(candidate_products)
    # Identical full classification output is checked before removing images for
    # deterministic offline display; no storefront/provider requests are allowed.
    assert original_products==candidate_products
    for p in products:p['image']=''
    config=deepcopy(q.DEFAULT)
    data={'config':config,'manifest':{'version':'a'*24},'preview':{'products':products,
          'catalogue':{'sports':{'Basketball':'fixture'},'sport_options':q.sport_options(['Basketball'])}}}
    html='<html><head><meta charset="utf-8"></head><body style="margin:0;background:#101011"><div id="inline"></div><script>'+runtime+'</script><script>const host=document.getElementById("inline"),shadow=host.attachShadow({mode:"open"}),launcher=document.createElement("button");shadow.append(launcher);SportsCaveQuizRuntime.mount({host,shadow,launcher,mode:"inline",base:"",...'+json.dumps(data)+'});</script></body></html>'
    result={};folder=Path('/tmp/quiz-evidence');folder.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
        try:
            for mode,width,height in [('desktop',1440,1080),('mobile',390,844)]:
                frames=[];texts=[];timings=[]
                for variant in ('baseline','candidate')*3:
                    context=b.new_context(viewport={'width':width,'height':height},device_scale_factor=1)
                    page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    page.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body=html) if route.request.url=='https://quiz.test/' else route.abort())
                    page.goto('https://quiz.test/')
                    scope=page.locator('#inline')
                    scope.get_by_role('combobox').fill('nba')
                    scope.get_by_role('option',name='Basketball (NBA)',exact=True).click()
                    scope.get_by_role('button',name='No',exact=True).click()
                    scope.get_by_role('combobox').fill('Michael Jordan')
                    scope.get_by_role('combobox').press('Enter')
                    started=time.perf_counter();scope.get_by_role('button',name='Legacy',exact=True).click()
                    scope.get_by_role('heading',name='We have found your edition',exact=True).wait_for()
                    timings.append((time.perf_counter()-started)*1000)
                    assert scope.locator('article').count()==1
                    page.evaluate('document.fonts.ready');page.wait_for_timeout(300)
                    text=scope.locator('article').inner_text()
                    assert 'Jordan' in text and 'Kobe' in text
                    texts.append(text);frame=page.screenshot(animations='disabled')
                    (folder/(variant+'-'+mode+'.png')).write_bytes(frame);frames.append(Image.open(io.BytesIO(frame)).convert('RGB'))
                    scope.get_by_role('button',name='Start again',exact=True).click()
                    scope.get_by_role('combobox').wait_for();assert not errors
                    context.close()
                assert all(text==texts[0] for text in texts)
                for i in range(0,len(frames),2):
                    assert ImageChops.difference(frames[i],frames[i+1]).getbbox() is None
                result[mode]={'changed_pixels':0,'cold_contexts':len(frames),'text_sha256':hashlib.sha256(texts[0].encode()).hexdigest(),'result_ready_ms':timings}
        finally:b.close()
    return result
