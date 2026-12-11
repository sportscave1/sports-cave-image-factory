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
        assert set(manifest['permissions'])=={'storage','alarms','downloads'}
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
        browser.close()
