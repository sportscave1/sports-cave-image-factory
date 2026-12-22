"""Exercise both standalone message layouts against synthetic offline turns."""
import pytest

def test_journal_turns():
    sync_playwright = pytest.importorskip('playwright.sync_api').sync_playwright
    import base64,hashlib
    from pathlib import Path
    with sync_playwright() as pw:
     b=pw.chromium.launch(channel='msedge',headless=True)
     for stage in ['copy','hero']:
        p=b.new_page()
        p.route('**/*',lambda r:r.fulfill(body='<form><div id="prompt-textarea" contenteditable="true"></div><button aria-label="Send" type="button" onclick="window.sent++">Send</button></form>',content_type='text/html'))
        marker='SC_SEO_'+'a'*32+'_'+stage
        p.goto('https://chatgpt.com/?sc_studio='+marker)
        p.evaluate("""window.sent=0;window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listen=f}}};
        window.editor=document.getElementById('prompt-textarea');
        editor.addEventListener('paste',e=>{
        if(e.clipboardData.files.length)editor.closest('form').insertAdjacentHTML('beforeend','<button aria-label="Remove image"></button>');
        else editor.innerText=e.clipboardData.getData('text/plain');e.preventDefault()})""")
        p.add_script_tag(content=Path('windows-upload-companion/studio-chat.js').read_text(encoding='utf8'))
        def call(op,ref=None):
            return p.evaluate('m=>new Promise(r=>listen(m,{id:"fixture"},r))',
                dict(type='seo:journal',op=op,marker=marker,prompt=marker+' test\nresolved',ref=ref))
        data=b'test'
        if stage=='hero':assert call('prepare')['state']=='reference'
        assert call('prepare',dict(name='sports-cave-black-frame.webp',data=base64.b64encode(data).decode(),size=len(data),sha256=hashlib.sha256(data).hexdigest()))['state']=='prepared'
        if stage=='hero':
            p.evaluate('''() => {
              const old = document.querySelector('button[aria-label="Remove image"]');
              old.setAttribute('aria-label','Remove different.webp');
              old.replaceWith(old.cloneNode());
            }''')
            assert call('prepare')['state']=='waiting'
            p.evaluate('''() => {
              document.querySelector('button[aria-label="Remove different.webp"]').setAttribute('aria-label','Remove sports-cave-black-frame(1).webp');
              const img = new Image();
              img.alt='sports-cave-black-frame(1).webp';
              img.src='data:image/gif;base64,R0lGODlhAQABAAD/ACwAAAAAAQABAAACADs=';
              document.querySelector('form').append(img);
              return img.decode();
            }''')
            assert call('prepare')['state']=='prepared'
        assert call('send')['state']=='clicked'
        assert call('send')['state']=='waiting' and p.evaluate('window.sent')==1
        if stage=='copy':
            p.evaluate("""marker=>{history.replaceState({},'','/c/aaaa-bbbb');document.body.innerHTML='<div data-message-author-role="user">'+marker+' test</div><div data-message-author-role="assistant"><pre><code>{"room":1}</code></pre></div>'}""",marker)
            assert call('collect')==dict(state='copy',text='{"room":1}')
            p.evaluate("""marker=>{document.body.innerHTML='<h4 data-conversation-role="user">You said:</h4><div>'+marker+' test</div><h4 data-conversation-role="assistant">ChatGPT said:</h4><div><p>{"room":2}</p></div>'}""",marker)
            assert call('collect')==dict(state='copy',text='{"room":2}')
            p.evaluate("""document.body.insertAdjacentHTML('beforeend','<h4 data-conversation-role="user">You said:</h4><div>another turn</div>')""")
            assert call('collect')['state']=='waiting'
     b.close()


def test_one_conversation_and_only_current_image():
    from pathlib import Path
    from hashlib import sha256
    sync_playwright = pytest.importorskip('playwright.sync_api').sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page()
        chat = 'https://chatgpt.com/c/aaaa-bbbb'
        copy, hero, plate = ['SC_SEO_'+'b'*32+'_'+s for s in ('copy', 'hero', 'plate')]
        page.route('**/*', lambda r: r.fulfill(content_type='text/html', body=f'''
          <div data-message-author-role="user">{copy} brief</div>
          <div data-message-author-role="assistant">copy</div>
          <form><div id="prompt-textarea" contenteditable="true"></div>
          <button type="button" aria-label="Send">Send</button></form>'''))
        page.goto(chat)
        page.evaluate("""window.chrome={runtime:{id:'fixture',onMessage:{addListener:f=>window.listen=f}}};
          window.editor=document.querySelector('#prompt-textarea');
          editor.addEventListener('paste',e=>{
            if(e.clipboardData.files.length)editor.closest('form').insertAdjacentHTML('beforeend','<button aria-label="Remove image"></button>');
            else editor.innerText=e.clipboardData.getData('text/plain');e.preventDefault()})""")
        page.add_script_tag(content=Path('windows-upload-companion/studio-chat.js').read_text(encoding='utf8'))
        def call(op, marker, history, url=chat, ref=None):
            return page.evaluate('m=>new Promise(r=>listen(m,{id:"fixture"},r))',
                dict(type='seo:journal', op=op, marker=marker, prompt=marker+' brief',
                     history=history, job='id', chat=url, ref=ref))['state']
        assert call('prepare', hero, [copy], chat+'a') == 'waiting'
        assert call('prepare', hero, [copy]) == 'reference'
        ref = dict(name='sports-cave-black-frame.webp', data='YQ==', size=1, sha256=sha256(b'a').hexdigest())
        assert call('prepare', hero, [copy], ref=ref) == 'prepared'
        assert call('send', hero, [copy]) == 'clicked'
        page.evaluate("""m=>{editor.innerText='';document.querySelector('[aria-label="Remove image"]').remove();
          document.querySelector('form').insertAdjacentHTML('beforebegin',
            '<div data-message-author-role="user">attachment '+m+' brief</div><div data-message-author-role="assistant">Unable to generate</div>')}""", hero)
        assert call('collect', hero, [copy]) == 'refused'
        assert call('prepare', plate, [copy, hero]) == 'prepared'
        assert call('send', plate, [copy, hero]) == 'clicked'
        page.evaluate("""m=>document.querySelector('form').insertAdjacentHTML('beforebegin',
          '<div data-message-author-role="user">'+m+' brief</div>')""", plate)
        assert call('collect', plate, [copy, hero]) == 'working'
        page.evaluate("""async()=>{let canvas=document.createElement('canvas');canvas.width=canvas.height=1024;
          const img=new Image();img.alt='Generated image';document.body.append(img);
          img.src=URL.createObjectURL(await new Promise(r=>canvas.toBlob(r)));await img.decode()}""")
        assert call('collect', plate, [copy, hero]) == 'image'
        page.evaluate("""document.body.insertAdjacentHTML('beforeend','<div data-message-author-role="user">other</div>')""")
        assert call('collect', plate, [copy, hero]) == 'waiting'
        browser.close()
