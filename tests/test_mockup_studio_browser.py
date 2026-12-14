"""Exercise the actual studio content script against offline, synthetic chat turns."""
from io import BytesIO
from pathlib import Path
import base64
import os

from PIL import Image
import pytest

pw = pytest.importorskip('playwright.sync_api')
ROOT = Path(__file__).resolve().parents[1]
MARKER = 'SC_STUDIO_'+'a'*32+'_1_0'


def test_guard_drafts_exact_single_send_and_bound_download():
    buf = BytesIO()
    Image.new('RGB', (1024, 1024), 'black').save(buf, 'PNG')
    html = """<form><div id="prompt-textarea" contenteditable="true"></div>
      <button type="button" aria-label="Send" onclick="window.sent++">Send</button></form>"""
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel=os.getenv('HOME_REFRESH_BROWSER_CHANNEL', 'msedge'), headless=True)
        page = browser.new_page()
        page.route('**/*', lambda r: r.fulfill(body=buf.getvalue(), content_type='image/png')
                   if r.request.url.endswith('/generated') else r.fulfill(body=html, content_type='text/html'))
        page.goto('https://chatgpt.com/?sc_studio='+MARKER)
        page.evaluate("""window.sent=0;window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listen=f}}};
          window.editor=document.getElementById('prompt-textarea');editor.textContent='personal draft'""")
        page.add_script_tag(content=(ROOT/'windows-upload-companion/studio-chat.js').read_text(encoding='utf8'))

        def call(op, marker=MARKER):
            return page.evaluate('m=>new Promise(r=>listen(m,{id:"fixture"},r))', dict(
                type='studio:room', op=op, marker=marker, prompt=marker+' (tracking only)\nOne frame\nGlass.'))

        assert call('prepare')['state']=='waiting' and page.evaluate('editor.innerText')=='personal draft'
        page.evaluate("""editor.innerHTML='<span class="ProseMirror-widget" contenteditable="false" aria-hidden="true">Suggestion</span>'""")
        assert call('prepare', MARKER+'2')['state']=='waiting'
        page.evaluate("""editor.addEventListener('paste',e=>{editor.innerText=e.clipboardData.getData('text/plain');e.preventDefault()})""")
        assert call('prepare')['state']=='prepared'
        assert call('send')['state']=='clicked' and call('send')['state']=='waiting'
        assert page.evaluate('sent')==1
        page.evaluate("""() => {history.pushState(null,'','/c/11111111-1111-4111-8111-111111111111');
          const turn=document.createElement('div');turn.dataset.messageAuthorRole='user';
          turn.textContent=editor.innerText;document.body.appendChild(turn);
          document.body.insertAdjacentHTML('beforeend','<img src="/generated" alt="Generated image"><button data-testid="stop-button">Stop</button>')}""")
        page.wait_for_function("document.querySelector('img').naturalWidth===1024")
        assert call('collect')['state']=='working'
        page.evaluate("document.querySelector('[data-testid=stop-button]').remove()")
        assert call('collect', MARKER+'2')['state']=='waiting'
        assert base64.b64decode(call('collect')['bytes'])==buf.getvalue()
        page.evaluate("document.body.insertAdjacentHTML('beforeend','<div data-message-author-role=\"user\">other</div>')")
        assert call('collect')['state']=='waiting'
        browser.close()


def test_ads_room_stays_after_its_rejected_turn_without_consuming_prior_images():
    stage = 'SC_AD_STAGE: ' + 'b'*64
    chat = 'https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/c/11111111-1111-4111-8111-111111111111'
    buf = BytesIO()
    Image.new('RGB', (1024, 1024), 'black').save(buf, 'PNG')
    html = f"""<div data-message-author-role="user">SC_AD_STAGE: {'a'*64}<br>Image one</div>
        <div data-message-author-role="assistant">SC_AD_GENERATED: {'a'*64}</div>
        <div data-message-author-role="user"><div>Pasted text(20261214-232452).txt<br>Document</div>
        <div>{stage}<br>Read the attached brief. Companion message 2/4.</div></div>
        <div data-message-author-role="assistant">Image 2 was blocked by the image provider’s safety system
        (moderation_blocked). No image was returned for review.<br>SC_AD_UNAVAILABLE: {'b'*64}</div>
        <form><div id="prompt-textarea" contenteditable="true"></div>
        <button type="button" aria-label="Send" onclick="sent++">Send</button></form>"""
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page()
        page.route('**/*', lambda r: r.fulfill(body=buf.getvalue(), content_type='image/png')
                   if r.request.url.endswith('/generated') else r.fulfill(body=html, content_type='text/html'))
        page.goto(chat)
        page.evaluate("""window.sent=0;window.listeners=[];window.chrome={runtime:{id:'fixture',
          onMessage:{addListener:f=>listeners.push(f)}}};
          window.editor=document.getElementById('prompt-textarea');
          editor.addEventListener('paste',e=>{editor.innerText=e.clipboardData.getData('text/plain');e.preventDefault()})""")
        for script in ('studio-chat.js','composer.js'):
            page.add_script_tag(content=(ROOT/'windows-upload-companion'/script).read_text(encoding='utf8'))

        def call(message):
            return page.evaluate('m=>new Promise(r=>listeners.forEach(fn=>fn(m,{id:"fixture"},r)))', message)

        prior=dict(type='project:room-state',chatUrl=chat,anchor='SC_AD_STAGE: '+'a'*64,
                   marker=stage,complete='SC_AD_GENERATED: '+'b'*64)
        assert call(prior)['providerRejected']
        from mockup_studio_prompts import room_prompt
        marker = MARKER.replace('_1_0', '_2_0')
        room = dict(type='studio:room', marker=marker, chat=chat, stage=stage,
                    prompt=room_prompt(marker, 'Collector hallway. Only 100 Will Ever Exist. CLAIM YOUR EDITION', False))
        assert call(dict(room, op='prepare', chat=chat+'x'))['state']=='waiting'
        assert call(dict(room, op='prepare'))['state']=='prepared'
        assert call(dict(room, op='send'))['state']=='clicked'
        assert call(dict(room, op='send'))['state']=='waiting'
        page.evaluate("""prompt=>{
          editor.textContent='';
          document.body.insertAdjacentHTML('afterbegin','<img src="/generated" alt="Generated image">');
          const turn=document.createElement('div');
          turn.setAttribute('data-message-author-role','user');
          turn.innerText=prompt;
          document.body.append(turn);
        }""", room['prompt'])
        assert call(dict(type='studio:bind',chat=chat,rooms={'one':room}))['ok']
        assert call(dict(room, op='collect'))['state']=='working'
        page.evaluate("""document.body.insertAdjacentHTML('beforeend',
          '<div data-message-author-role="assistant"><img src="/generated" alt="Generated image"></div>')""")
        page.wait_for_function("document.querySelectorAll('img')[1].naturalWidth===1024")
        assert base64.b64decode(call(dict(room,op='collect'))['bytes'])==buf.getvalue()
        proof=call(prior)
        assert proof['providerRejected'] and not proof['complete'] and not proof['image']
        page.evaluate("""document.querySelectorAll('[data-message-author-role=assistant]')[2].append('moderation_blocked')""")
        assert call(dict(room,op='collect'))['state']=='blocked'
        page.evaluate("""document.body.insertAdjacentHTML('beforeend','<div data-message-author-role="user">other</div>')""")
        assert call(dict(room,op='check'))['state']=='waiting'
        assert not call(prior)['owned']
        assert page.evaluate('sent')==1 and len(browser.contexts[0].pages)==1
        browser.close()
