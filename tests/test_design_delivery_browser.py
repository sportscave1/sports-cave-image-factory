"""Synthetic browser originals and package dependency closure; no live accounts."""
from io import BytesIO
from pathlib import Path
import hashlib
import json
import os
import re
from zipfile import ZipFile

import pytest
pw=pytest.importorskip('playwright.sync_api')
ROOT=Path(__file__).resolve().parents[1]
OUTPUT='11111111-1111-4111-8111-111111111111'
CHAT='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654-sports-cave-designs/c/'+OUTPUT
LIB='https://chatgpt.com/library?file_id=libfile_fde3_f-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa_ef0689175b1081919579853be9ff5a21'


def test_companion_package_contains_every_runtime_dependency():
    from upload_companion_page import extension_package
    with ZipFile(BytesIO(extension_package())) as package:
        manifest=json.loads(package.read('manifest.json'))
        assert manifest == json.loads((ROOT/'windows-upload-companion/manifest.json').read_text())
        assert tuple(map(int,manifest['version'].split('.')))>=(1,7,81)
        assert set(manifest['permissions'])=={'storage','alarms','downloads','nativeMessaging'}
        scripts={manifest['background']['service_worker']}
        scripts.update(js for group in manifest['content_scripts'] for js in group['js'])
        scripts.update(re.findall(r"importScripts\('([^']+)'\)",package.read('worker.js').decode()))
        assert scripts.issubset(package.namelist())


def test_artifacts_are_exact_assistant_originals_in_the_bound_finished_chat():
    row=lambda name,url:f'<tr><td>{name}</td><td><a href="{url}">Library</a></td></tr>'
    table='<table>'+row('Original.psd',LIB)+row('Original.upload.json',LIB.replace('aaaaaaaa','bbbbbbbb'))+'</table>'
    html='<div data-message-author-role="user"><table>'+row('Unrelated.psd',LIB)+'</table></div><div data-message-author-role="assistant">SC_DESIGN_FILES: '+OUTPUT+table+'</div>'
    with pw.sync_playwright() as p:
        browser=p.chromium.launch(channel=os.getenv('HOME_REFRESH_BROWSER_CHANNEL','msedge'),headless=True)
        page=browser.new_page()
        page.route('**/*',lambda r:r.fulfill(content_type='text/html',body=html))
        page.goto(CHAT)
        page.evaluate("window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listener=f}}}")
        page.add_script_tag(content=(ROOT/'windows-upload-companion/design-artifacts.js').read_text(encoding='utf8'))
        def request(**extra):
            return page.evaluate('m=>new Promise(r=>listener(m,{id:"fixture"},r))',dict(type='project:design-artifacts',chat=CHAT,output=OUTPUT,**extra))
        result=request()
        assert result['psd']['name']=='Original.psd' and result['json']['name']=='Original.upload.json'
        assert page.evaluate('m=>listener(m,{id:"fixture"},()=>{})',dict(type='project:design-artifacts',chat=CHAT+'x',output=OUTPUT)) is None
        assert request(protected=True)["waiting"]
        table = ''.join(row(OUTPUT+'.'+suffix, LIB.replace('aaaaaaaa', letter*8))
                        for suffix, letter in [('plate.png','c'), ('mask.png','d'), ('upload.json','e')])
        page.evaluate("s=>document.querySelector('[data-message-author-role=assistant]').innerHTML=s",
                      'SC_DESIGN_FILES: '+OUTPUT+'<table>'+table+'</table>')
        assert set(request(protected=True)) == {"mask", "plate", "json"}
        assert request()["waiting"]
        page.evaluate("s=>document.querySelector('[data-message-author-role=assistant] table').insertAdjacentHTML('beforeend',s)",
                      row(OUTPUT+'.mask.png',LIB))
        assert request(protected=True)["ambiguous"]
        page.evaluate("document.body.insertAdjacentHTML('beforeend','<button aria-label=\"Stop\">Stop</button>')")
        assert request()['waiting']
        browser.close()


def test_library_download_uses_authenticated_original_and_its_exact_hash():
    raw=b'8BPS\x00\x01'+b'original-composite'*500
    with pw.sync_playwright() as p:
        browser=p.chromium.launch(channel=os.getenv('HOME_REFRESH_BROWSER_CHANNEL','msedge'),headless=True)
        context=browser.new_context()
        content_path='/api/library/files/'+LIB.split('file_id=')[1]+'/content'
        observed=[]
        def route(r):
            if r.request.url.endswith(content_path):
                observed.append(r.request.url);r.fulfill(content_type='application/octet-stream',body=raw)
            else:r.fulfill(content_type='text/html',body='<html><body>Original PSD</body></html>')
        context.route('**/*',route)
        page=context.new_page();page.goto(LIB)
        page.evaluate('''() => {window.calls=[];window.chrome={runtime:{id:'fixture',
          onMessage:{addListener:f=>window.listener=f},sendMessage:async m=>{
            calls.push(m);return m.action==='start'?{state:'ready',offset:0}:{state:'complete',offset:atob(m.data).length};
          }}};}''')
        page.add_script_tag(content=(ROOT/'windows-upload-companion/design-library.js').read_text(encoding='utf8'))
        result=page.evaluate('m=>new Promise(r=>listener(m,{id:"fixture"},r))',dict(type='project:design-library-psd',url=LIB,name='Original.psd',nonce=OUTPUT))
        assert result.get('complete'),result
        calls=page.evaluate('calls')
        assert [c['action'] for c in calls]==['start','chunk']
        assert calls[0]['payload']['content_hash']==hashlib.sha256(hashlib.sha256(raw).digest()).hexdigest()
        assert calls[0]['payload']['size']==len(raw) and calls[1]['final']
        assert observed==['https://chatgpt.com'+content_path]
        import base64
        raw=b'\x89PNG\r\n\x1a\n' + b'fixture'
        for role in ('mask', 'plate'):
            result=page.evaluate('m=>new Promise(r=>listener(m,{id:"fixture"},r))',
                                 dict(type='project:design-library-png', url=LIB, name=OUTPUT+'.'+role+'.png'))
            assert base64.b64decode(result["data"]) == raw
        browser.close()


def test_poatan_blocked_table_and_named_alternatives():
    key='6c584470-90dc-5a12-b87f-973863cc0bfa'
    title='Poatan – Alex Pereira Wall Art'
    links=[(title+'.psd',LIB),(title+'.upload.json',LIB.replace('aaaaaaaa','bbbbbbbb'))]
    with pw.sync_playwright() as p:
        browser=p.chromium.launch(channel=os.getenv('HOME_REFRESH_BROWSER_CHANNEL','msedge'),headless=True)
        page=browser.new_page()
        page.route('**/*',lambda r:r.fulfill(content_type='text/html',body='<body></body>'))
        page.goto(CHAT)
        page.evaluate("window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listener=f}}}")
        page.add_script_tag(content=(ROOT/'windows-upload-companion/design-artifacts.js').read_text(encoding='utf8'))
        def read(markup):
            page.evaluate('html=>document.body.innerHTML=html',f'<div data-message-author-role="assistant">{markup} Original job ID {key} retained. SC_DESIGN_BLOCKED: Direct Review transfer rejected</div>')
            return page.evaluate('m=>new Promise(r=>listener(m,{id:"fixture"},r))',dict(type='project:design-artifacts',chat=CHAT,output=key))
        table='<table>'+''.join(f'<tr><td>{n}</td><td><a href="{url}">Open file</a></td></tr>' for n,url in links)+'</table>'
        named=''.join(f'<p><a href="{url}">{n}</a></p>' for n,url in links)
        assert read(table)==read(named)==dict(psd=dict(name=links[0][0],url=LIB),json=dict(name=links[1][0],url=links[1][1]))
        assert read('<aside aria-label="Outputs">'+named+'</aside>')['psd']['url']==LIB
        assert read(named+f'<a href="{LIB}">Other.psd</a>')['ambiguous']
        assert read(named.replace('chatgpt.com','example.com'))['waiting']
        browser.close()


def test_link_recovery_preserves_drafts_and_only_requests_existing_files():
    with pw.sync_playwright() as p:
        browser=p.chromium.launch(channel=os.getenv('HOME_REFRESH_BROWSER_CHANNEL','msedge'),headless=True)
        page=browser.new_page()
        html=f"""<div data-message-author-role="assistant">SC_DESIGN_FILES: {OUTPUT}</div>
        <form><div contenteditable="true" id="prompt-textarea">Keep my draft</div>
        <button type="button" aria-label="Send" onclick="window.sent.push(document.querySelector('form div').innerText)">Send</button></form>"""
        page.route('**/*',lambda r:r.fulfill(content_type='text/html',body=html))
        page.goto(CHAT)
        page.evaluate("window.sent=[];window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listener=f}}}")
        page.add_script_tag(content=(ROOT/'windows-upload-companion/composer.js').read_text(encoding='utf8'))
        def request():
            return page.evaluate('m=>new Promise(r=>listener(m,{id:"fixture"},r))',dict(type='project:design-links',chat=CHAT,output=OUTPUT))
        assert not request()['sent'] and page.locator('#prompt-textarea').inner_text()=='Keep my draft'
        page.locator('#prompt-textarea').fill('')
        assert request()['sent']
        assert 'Do not create, change, regenerate' in page.evaluate('window.sent[0]')
        browser.close()


@pytest.mark.parametrize("detached", [False, True])
def test_library_download_fallback_matches_exact_named_original(detached):
    with pw.sync_playwright() as p:
        browser=p.chromium.launch(channel=os.getenv('HOME_REFRESH_BROWSER_CHANNEL','msedge'),headless=True)
        page=browser.new_page()
        html="""<h2>Original.upload.json</h2><button aria-label="Download">Download</button>
        <script>document.querySelector('button').onclick=()=>{
          const a=document.createElement('a')
          a.href=URL.createObjectURL(new Blob([JSON.stringify({saved:true})]))
          a.download='Original.upload.json'
          document.body.appendChild(a)
          a.click()
          URL.revokeObjectURL(a.href)
        }</script>"""
        if detached:
            html=html.replace("document.body.appendChild(a)", "")
        page.add_init_script(path=ROOT/'windows-upload-companion/design-download.js')
        page.route('**/*',lambda r:r.fulfill(status=404) if '/api/' in r.request.url else r.fulfill(content_type='text/html',body=html))
        page.goto(LIB)
        page.evaluate("window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listener=f}}}")
        page.add_script_tag(content=(ROOT/'windows-upload-companion/design-library.js').read_text(encoding='utf8'))
        result=page.evaluate('m=>new Promise(r=>listener(m,{id:"fixture"},r))',dict(type='project:design-library-json',url=LIB,name='Original.upload.json'))
        assert result==dict(json=dict(saved=True))
        assert not page.evaluate("Object.hasOwn(HTMLAnchorElement.prototype,'click')")
        if detached:
            assert page.locator('a').count()==0
        browser.close()


@pytest.fixture(scope='module')
def library_browser():
    with pw.sync_playwright() as p:
        browser=p.chromium.launch(channel=os.getenv('HOME_REFRESH_BROWSER_CHANNEL','msedge'), headless=True)
        yield browser
        browser.close()


def test_large_psd_waits_for_named_viewer_and_detached_download(library_browser):
    page = library_browser.new_page()
    page.add_init_script(path=ROOT/'windows-upload-companion/design-download.js')
    page.route('**/*', lambda route: route.fulfill(content_type='text/html',body='<main>Loading</main>'))
    page.goto(LIB)
    page.evaluate("""() => {
      window.sent=[];
      window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listener=f},
        sendMessage:async m=>{sent.push(m.action);return m.action==='start'?{state:'ready',offset:0}:{state:'complete'}}}};
      setTimeout(()=>{
        document.querySelector('main').innerHTML='<h2>Original(1).psd</h2><button aria-label="Download">Download</button>';
        document.querySelector('button').onclick=()=>{
          const a=document.createElement('a');
          a.href=URL.createObjectURL(new Blob([new Uint8Array([56,66,80,83,0,1]),new Uint8Array(100)]));
          a.download='Original(1).psd'; a.click(); URL.revokeObjectURL(a.href);
        };
      },600);
    }""")
    page.add_script_tag(path=ROOT/'windows-upload-companion/design-library.js')
    result=page.evaluate('m=>new Promise(r=>listener(m,{id:"fixture"},r))',
        dict(type='project:design-library-psd',url=LIB,name='Original(1).psd',nonce=OUTPUT,viewerFirst=True))
    assert result == {'complete':True}
    assert page.evaluate('sent') == ['start','chunk']
    page.close()


@pytest.mark.parametrize('mode', ['missing', 'html', 'loading', 'duplicate-id', 'denied', 'redirect', 'wrong-id', 'wrong-name', 'editable', 'ambiguous', 'truncated', 'oversize', 'late-editor', 'partial-editor'])
def test_private_library_readonly_json_viewer(mode, library_browser):
    """Isolated Library layout with an extensionless header and named JSON editor."""
    name='Fixture – Test Wall Art.upload.json'
    title=name.removesuffix('.upload.json')
    value=dict(morning_design_job_id=OUTPUT, design_title=title, review_status='needs_attention',
               upload_intent='new_product', review_notes='Fixture')
    page=library_browser.new_page()
    def serve(route):
        if route.request.url==LIB:
            return route.fulfill(content_type='text/html',body="""<section><button aria-label="Download" onclick="window.clicked=true">Download</button>
            <div role="textbox" aria-readonly="true" contenteditable="false"></div>
            <div role="textbox" aria-label="Ask about this file" contenteditable="true"></div></section>""")
        if mode=='redirect' and '/api/' in route.request.url:
            return route.fulfill(status=302,headers={'Location':'/unrelated'})
        return route.fulfill(status={'denied':403,'html':200,'redirect':200}.get(mode,404),
                             content_type='text/html',body='<!doctype html><title>Library</title>')
    page.route('**/*',serve)
    page.goto(LIB)
    if mode=='duplicate-id':
        page.evaluate("history.replaceState(null,'',location.href+'&file_id=libfile_other1234')")
    page.evaluate("""({name,value,mode})=>{
      window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listener=f}}};
      const el=document.querySelector('[aria-readonly]');
      el.ariaLabel=mode==='wrong-name'?'Other.upload.json':name;
      if(mode==='editable')el.contentEditable='true';
      if(mode==='wrong-id')value.morning_design_job_id='different';
      if(mode==='oversize')value.review_notes='x'.repeat(33000);
      el.innerText=JSON.stringify(value,null,2)+(mode==='truncated'?'...':'');
      if(mode==='loading'){
        const text=el.innerText;el.innerText='';setTimeout(()=>el.innerText=text,400);
      }
      if(mode==='ambiguous')el.after(el.cloneNode(true));
      if(mode==='late-editor'){
        const parent=el.parentNode;el.remove();setTimeout(()=>parent.append(el),2100);
      }
      if(mode==='partial-editor'){
        const text=el.innerText;el.innerText='{';setTimeout(()=>el.innerText=text,600);
      }
    }""",dict(name=name,value=value,mode=mode))
    page.add_script_tag(content=(ROOT/'windows-upload-companion/design-library.js').read_text(encoding='utf8'))
    result=page.evaluate('m=>new Promise(r=>listener(m,{id:"fixture"},r))',
        dict(type='project:design-library-json',url=page.url,name=name,output=OUTPUT,viewerFirst=mode.endswith('-editor')))
    assert not page.evaluate('Boolean(window.clicked)')
    if mode in ('missing','html','loading','late-editor','partial-editor'):
        assert result=={'json':value}
    else:
        assert 'error' in result
    page.close()
