"""Actual synthetic PostgreSQL inbox acceptance; requires reviewed isolated Docker."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import time
import uuid

DSN='postgresql://studio@127.0.0.1:55432/studio?sslmode=disable'
UID=str(uuid.UUID(int=1));SELLER=str(uuid.UUID(int=2));OTHER=str(uuid.UUID(int=3))

def isolated():
    assert Path('/opt/studio/entry.py').is_file()
    assert {p.name for p in Path('/sys/class/net').iterdir()}=={'lo'}

def baseline():
    spec=importlib.util.spec_from_file_location('inbox_baseline','/tmp/source/inbox_baseline.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def connect():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(DSN,row_factory=dict_row)

def fixture(count=100):
    isolated()
    from marketplace_store import PREFIX
    from psycopg.types.json import Jsonb
    values=[]
    for uid in (UID,SELLER,OTHER):
        values.append((PREFIX+'account:'+uid,Jsonb(dict(id=uid,status='active',email=uid+'@example.invalid'))))
    for i in range(count):
        key=str(uuid.UUID(int=100+i))
        thread=dict(id=key,buyer_id=UID,seller_id=SELLER,listing_id=str(uuid.UUID(int=1000+i)),
            item_title='Synthetic collector item '+str(i),buyer_name='Synthetic buyer',seller_name='Synthetic seller',
            seller_email_hash='synthetic',seq=1,created_at='2026-12-01T12:00:00+00:00',
            updated_at='2026-12-01T12:00:00+00:00',blocked_by=[],private_secret='private-synthetic-metadata')
        values.extend([(PREFIX+'thread:'+key,Jsonb(thread)),(PREFIX+'member-thread:'+UID+':'+key,Jsonb(dict(id=key))),
            (PREFIX+'message:'+key+':000000000001',Jsonb(dict(id=str(uuid.UUID(int=2000+i)),seq=1,sender='seller',kind='text',text='Synthetic reply '+str(i),created_at='2026-12-01T12:00:00+00:00')))])
    with connect() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS crm_runtime_state(key TEXT PRIMARY KEY,value JSONB,updated_at TIMESTAMPTZ DEFAULT now())')
        conn.execute('TRUNCATE crm_runtime_state')
        with conn.cursor() as cursor:cursor.executemany('INSERT INTO crm_runtime_state(key,value,updated_at) VALUES(%s,%s,now())',values)
        # Exact sort ties are avoided; production order remains updated_at DESC.
        conn.execute("UPDATE crm_runtime_state t SET updated_at='2026-12-01'::timestamptz + (s.n * interval '1 second') FROM (SELECT key,row_number() over (ORDER BY key) n FROM crm_runtime_state WHERE key LIKE %s) s WHERE t.key=s.key",(PREFIX+'member-thread:'+UID+':%',))
        conn.execute('ANALYZE crm_runtime_state')

class Counted:
    def __init__(self):self.count=0;self.sql_ms=0
    def __call__(self):
        owner=self;conn=connect()
        class Connection:
            def __enter__(self):conn.__enter__();return self
            def __exit__(self,*args):return conn.__exit__(*args)
            def execute(self,sql,args=()):
                assert sql.lstrip().startswith('SELECT'),sql
                before=time.perf_counter();result=conn.execute(sql,args)
                owner.count+=1;owner.sql_ms+=(time.perf_counter()-before)*1000
                return result
        return Connection()

def run():
    isolated();import marketplace_chat as candidate
    old=baseline();results={}
    for count in (0,1,10,100,125):
        fixture(count);expected=old.ChatStore(connect).inbox(UID)
        assert len(expected)==min(count,100)
        samples={n:[] for n in ('baseline','candidate')};queries={n:[] for n in samples};sql={n:[] for n in samples}
        for i in range(7):
            for name,m in [('baseline',old),('candidate',candidate)][::(-1 if i%2 else 1)]:
                db=Counted();store=m.ChatStore(db)
                start=time.perf_counter();actual=store.inbox(UID);samples[name].append((time.perf_counter()-start)*1000)
                assert actual==expected
                queries[name].append(db.count);sql[name].append(db.sql_ms)
        results[str(count)]=dict(samples_ms=samples,queries=queries,sql_ms=sql)
    fixture();expected=old.ChatStore(connect).inbox(UID)
    def session(i):
        for _ in range(30):assert candidate.ChatStore(connect).inbox(UID)==expected
        return True
    with ThreadPoolExecutor(max_workers=6) as pool:assert all(pool.map(session,range(12)))
    return dict(workloads=results,concurrency='12 independent sessions x30 loads;6 concurrent connections;360 full output comparisons')

def routes():
    """Actual customer route with local synthetic identity; provider access denied by kernel."""
    isolated();import marketplace_chat as candidate
    import marketplace_account_api as api
    import marketplace_account_views as views
    from marketplace_accounts import SignInRequired
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    old=baseline();fixture();result={}
    async def identity(request,store):
        if request.headers.get('x-synthetic-user')!='buyer':raise SignInRequired('Synthetic sign in required')
        return dict(id=UID,email=UID+'@example.invalid')
    original_factory,original_identity=api.ChatStore,api.identity
    api.identity=identity
    app=Starlette(routes=[Route(p,e,methods=list(m)) for p,e,m in api.ROUTES])
    try:
        with TestClient(app) as client:
            for name,module in [('baseline',old),('candidate',candidate)]:
                api.ChatStore=lambda m=module:m.ChatStore(connect)
                expected=module.ChatStore(connect).inbox(UID)
                public=views.inbox(expected,nonce='fixed-synthetic-nonce')
                assert 'private-synthetic-metadata' not in public
                samples=[];opens=[]
                for _ in range(7):
                    start=time.perf_counter();r=client.get('/marketplace/inbox',headers={'x-synthetic-user':'buyer'});samples.append((time.perf_counter()-start)*1000)
                    assert r.status_code==200 and r.text.count('class="thread-link"')==100
                    start=time.perf_counter();r=client.get('/marketplace/inbox/'+expected[-1]['id'],headers={'x-synthetic-user':'buyer'});opens.append((time.perf_counter()-start)*1000)
                    assert r.status_code==200 and 'Synthetic reply' in r.text and 'data-conversation=' in r.text
                    assert 'private-synthetic-metadata' not in r.text
                assert client.get('/marketplace/inbox',follow_redirects=False).status_code==303
                result[name]=dict(inbox_ms=samples,open_ms=opens,html=public)
        assert result['baseline'].pop('html')==result['candidate'].pop('html')
    finally:api.ChatStore=original_factory;api.identity=original_identity
    return result

def browser():
    isolated()
    from contextvars import ContextVar
    import threading
    import marketplace_chat as candidate
    import marketplace_api as public_api
    import marketplace_account_api as api
    from marketplace_accounts import SignInRequired
    from starlette.applications import Starlette
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.routing import Route
    import uvicorn
    from playwright.sync_api import sync_playwright
    from PIL import Image,ImageChops
    fixture();old=baseline();variant=ContextVar('synthetic_variant',default='baseline')
    class Variant(BaseHTTPMiddleware):
        async def dispatch(self,request,call_next):
            token=variant.set(request.headers.get('x-synthetic-variant','baseline'))
            try:return await call_next(request)
            finally:variant.reset(token)
    async def identity(request,store):
        if request.headers.get('x-synthetic-user')!='buyer':raise SignInRequired('Synthetic sign in required')
        return dict(id=UID,email=UID+'@example.invalid')
    original_factory,original_identity=api.ChatStore,api.identity
    api.ChatStore=lambda:(old if variant.get()=='baseline' else candidate).ChatStore(connect)
    api.identity=identity
    app=Starlette(routes=[Route(p,e,methods=list(m)) for p,e,m in public_api.ROUTES]);app.add_middleware(Variant)
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=8866,log_level='error',access_log=False))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    until=time.monotonic()+10
    while not server.started and time.monotonic()<until:time.sleep(.02)
    assert server.started
    out=Path('/tmp/inbox-speed-evidence');out.mkdir(exist_ok=True)
    result=dict(errors=[],local_http_failures=[],readiness_ms={},open_ms={},parity={})
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True,chromium_sandbox=True,args=['--disable-background-networking','--disable-component-update','--force-color-profile=srgb','--force-device-scale-factor=1'])
            for size,viewport in [('desktop',dict(width=1280,height=900)),('mobile',dict(width=390,height=844))]:
                texts={}
                for name in ('baseline','candidate'):
                    ready=[];opens=[]
                    for repeat in range(3):
                        context=browser.new_context(viewport=viewport,device_scale_factor=1,extra_http_headers={'x-synthetic-user':'buyer','x-synthetic-variant':name},reduced_motion='reduce')
                        page=context.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
                        page.on('response',lambda r:result['local_http_failures'].append(dict(url=r.url,status=r.status)) if r.url.startswith('http://127.0.0.1:8866/') and r.status>=400 else None)
                        start=time.perf_counter();page.goto('http://127.0.0.1:8866/marketplace/inbox',wait_until='networkidle')
                        assert page.locator('a.thread-link').count()==100
                        assert page.locator('img').evaluate_all('(images)=>images.every(i=>i.complete && i.naturalWidth>0)')
                        ready.append((time.perf_counter()-start)*1000)
                        last=page.locator('a.thread-link').last
                        start=time.perf_counter();last.click();page.locator('.message-log').wait_for()
                        assert page.locator('.message-log').inner_text().find('Synthetic reply')>=0
                        assert page.locator('a.thread-link').count()==100
                        opens.append((time.perf_counter()-start)*1000)
                        if repeat==2:
                            page.evaluate('document.activeElement.blur();window.scrollTo(0,0)')
                            page.screenshot(path=str(out/(size+'-'+name+'.png')),animations='disabled')
                            texts[name]=page.locator('main').inner_text()
                        context.close()
                    result['readiness_ms'][size+'-'+name]=ready;result['open_ms'][size+'-'+name]=opens
                assert texts['baseline']==texts['candidate'] and len(texts['candidate'])>1000
                with Image.open(out/(size+'-baseline.png')) as a,Image.open(out/(size+'-candidate.png')) as b:
                    diff=ImageChops.difference(a.convert('RGB'),b.convert('RGB'));pixels=sum(v!=(0,0,0) for v in diff.getdata());diff.save(out/(size+'-difference.png'))
                    assert pixels==0,(size,pixels)
                    result['parity'][size]=dict(changed_pixels=pixels,text_characters=len(texts['candidate']))
            browser.close()
        assert not result['errors'],result['errors']
        assert not result['local_http_failures'],result['local_http_failures']
    finally:
        server.should_exit=True;thread.join(timeout=10)
        api.ChatStore=original_factory;api.identity=original_identity
    return result
