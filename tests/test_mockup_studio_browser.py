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
