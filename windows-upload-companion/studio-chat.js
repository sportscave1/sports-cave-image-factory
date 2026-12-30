// Standalone rooms require empty chats. Ads require the exact owned project turn.
(() => {
  'use strict';
  const initial = new URL(location.href);
  const owner = initial.pathname === '/' && initial.searchParams.get('sc_studio');
  const project='/g/g-p-6a6bd98cd6f081918788b544dcdecfc2';
  const ad=initial.pathname.startsWith(project);
  const adChat=/^https:\/\/chatgpt\.com\/g\/g-p-6a6bd98cd6f081918788b544dcdecfc2(?:-[a-z0-9-]+)?\/c\/[a-f0-9-]{36}$/;
  if (!ad && !owner && !initial.pathname.startsWith('/c/')) return;
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const select = selector => document.querySelector(selector);
  const all = selector => Array.from(document.querySelectorAll(selector));
  const userSelector = 'h4[data-conversation-role="user"], [data-message-author-role="user"]';
  const clean = text => String(text || '').replace(/\s+/g, ' ').trim();
  const editor = () => select('#prompt-textarea[contenteditable="true"]') ||
    select('form [role="textbox"][contenteditable="true"]');
  function draft(node) {
    const copy = node.cloneNode(true);
    copy.querySelectorAll('.ProseMirror-widget[contenteditable="false"][aria-hidden="true"]').forEach(el => el.remove());
    copy.querySelectorAll('br, p, div').forEach(el => el.append(' '));
    return clean(copy.textContent);
  }
  const stagePattern=/^(?:SC_AD_STAGE: [a-f0-9]{64}|Sports Cave automatic ad job [a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/;
  const roomPattern=/^SC_STUDIO_[a-f0-9]{32}_[123]_\d+$/;
  let bindings=[];
  function users() {
    const headers=all('h4[data-conversation-role="user"]');
    return headers.length ? headers.map(el=>el.nextElementSibling) : all('[data-message-author-role="user"]');
  }
  // Exclude only the recorded auxiliary turns when evaluating the previous
  // cover. Never let an empty-frame image satisfy an ad image receipt.
  function boundary(stage, turns=users()) {
    // ChatGPT renders a pasted brief's file card above the stage line.
    // Match the same standalone line as composer.roomState, never a substring.
    const anchors=turns.filter(node=>(node?.innerText||'').replace(/[*`]/g,'')
      .split('\n').some(line=>line.trim()===stage));
    if(anchors.length!==1)return null;
    const tail=turns.slice(turns.indexOf(anchors[0])+1);
    const markers=bindings.filter(b=>b.stage===stage && b.chat===location.href).map(b=>b.marker);
    if(tail.length>markers.length || tail.some((node,i)=>!clean(node?.innerText).startsWith(markers[i]+' ')))return null;
    return {anchor:anchors[0],tail};
  }
  if(ad)globalThis.adRoomBoundary=(stage,turns)=>boundary(stage,turns)?.tail[0];
  const busy=()=>select('[data-testid="stop-button"],button[aria-label^="Stop generating"],button[aria-label="Stop streaming"],button[aria-label="Stop response"],button[aria-label="Stop"]');
  function ownedTurn(m) {
    if(!ad || !adChat.test(m.chat||'') || location.href!==m.chat || !stagePattern.test(m.stage||''))return null;
    const turns=boundary(m.stage);
    const turn=turns?.tail.at(-1);
    return turn && clean(turn.innerText).startsWith(m.marker+' ') ? turn : null;
  }
  function journalOwns(m,collecting=false){
    const prior=m.history||[], turns=users();
    if(prior.length===0 && !collecting)
      return owner===m.marker && location.pathname==='/' &&
        !select(userSelector+', [data-message-author-role="assistant"], h4[data-conversation-role="assistant"]');
    if(!/^\/c\/[a-f0-9-]+\/?$/.test(location.pathname) ||
       (prior.length && !m.chat) || (m.chat && location.href!==m.chat))return false;
    const markers=collecting?[...prior,m.marker]:prior;
    return turns.length===markers.length && turns.every((turn,i)=>
      (turn?.textContent||'').match(/SC_SEO_[a-f0-9]{32}_(?:copy|hero|plate)\b/)?.[0]===markers[i]);
  }
  function allowed(m,node,uploading=false) {
    if(!ad && m.type==='seo:journal') {
      const form=node?.closest('form');
      const files=form?.querySelectorAll('button[aria-label^="Remove "],button[data-testid*="attachment"]');
      return journalOwns(m) && node.isConnected && form && !busy() &&
        (m.marker.endsWith('_hero') && !uploading ? files.length===1 && journalAttachment(files[0]) : !files.length);
    }
    if(!ad)return emptyChat(m.marker,node);
    const form=node?.closest('form');
    return adChat.test(m.chat||'') && m.chat===location.href && stagePattern.test(m.stage||'') &&
      boundary(m.stage) && !users().some(el=>clean(el?.innerText).startsWith(m.marker+' ')) &&
      node.isConnected && form && !busy() && !form.querySelector('button[aria-label^="Remove "],button[data-testid*="attachment"]');
  }
  function emptyChat(marker, node) {
    const form = node?.closest('form');
    return owner === marker && location.pathname === '/' && node.isConnected && form &&
      !select(userSelector+', [data-message-author-role="assistant"], h4[data-conversation-role="assistant"]') &&
      !form.querySelector('button[aria-label^="Remove "],button[data-testid*="attachment"]');
  }
  const button = node => Array.from(node.closest('form').querySelectorAll(
    'button[data-testid="send-button"],button[aria-label="Send"],button[aria-label="Send prompt"]'))
    .find(el => el.getClientRects().length && !el.disabled && el.getAttribute('aria-disabled') !== 'true');
  const clicked=new Set();
  async function compose(m) {
    const {op,marker,prompt}=m;
    const node = editor();
    if (!node || clicked.has(marker) || !allowed(m,node)) return {state:'waiting'};
    if (op === 'prepare' && !draft(node)) {
      node.focus();
      const data = new DataTransfer();
      data.setData('text/plain', prompt);
      node.dispatchEvent(new ClipboardEvent('paste', {clipboardData:data, bubbles:true, cancelable:true}));
      await sleep(500);
      if (allowed(m,node) && !draft(node) && document.activeElement === node)
        document.execCommand('insertText', false, prompt);
      await sleep(450);
    }
    if (!allowed(m,node) || draft(node) !== clean(prompt) || !button(node))
      return {state:'waiting'};
    if (op === 'prepare') return {state:'prepared'};
    clicked.add(marker);
    button(node).click();
    return {state:'clicked'};
  }
  async function collect(m) {
    const turns=users();
    const seo=!ad && m.type==='seo:journal';
    const turn=ad ? ownedTurn(m) : seo ? turns.at(-1) : turns[0];
    if(!turn || (seo && !journalOwns(m,true)) || (!ad && !seo && (!/^\/c\/[a-f0-9-]+\/?$/.test(location.pathname) ||
        turns.length!==1 || !turn.textContent.includes(m.marker))))return {state:'waiting'};
    if(busy())return {state:'working'};
    const answer=all('[data-message-author-role="assistant"],h4[data-conversation-role="assistant"]')
      .filter(el=>turn.compareDocumentPosition(el)&Node.DOCUMENT_POSITION_FOLLOWING)
      .map(el=>(el.matches('h4')?el.nextElementSibling:el)?.textContent||'').join(' ');
    if(ad && /moderation_blocked|content_policy_violation|SC_AD_BLOCKED:|unable to generate|could(n’t|n't| not) generate|content polic|provider refusal|safety rejection/i.test(answer))
      return {state:'blocked'};
    const images = all('img[alt^="Generated image" i]').filter(img =>
      img.complete && img.naturalWidth >= 768 && img.naturalHeight >= 768 &&
      (turn.compareDocumentPosition(img) & Node.DOCUMENT_POSITION_FOLLOWING) && !turn.contains(img));
    const sources = [...new Set(images.map(el => el.currentSrc || el.src))];
    if(ad && m.op==='check')return {state:sources.length===1?'bound':'waiting'};
    if(ad && !sources.length)return {state:'working'};
    if(seo && !sources.length){
      const refused=/moderation_blocked|content_policy_violation|unable to generate|could(n’t|n't| not) (?:generate|create)|content polic|provider refusal|safety rejection|(?:can’t|can't|cannot) (?:help|generate|create|produce|comply)/i;
      return {state:refused.test(answer)?'refused':'working'};
    }
    if (!sources.length) {
      const response = all('[data-message-author-role="assistant"],h4[data-conversation-role="assistant"]')
        .map(el => (el.matches('h4') ? el.nextElementSibling : el)?.textContent || '').join(' ');
      return {state:/moderation_blocked|unable to generate|could(n’t|n't| not) generate|content polic/i.test(response)
        ? 'blocked' : 'working'};
    }
    if (sources.length !== 1) return {state:'blocked'};
    const url = new URL(sources[0]);
    if (!(url.origin === location.origin && ['https:', 'blob:'].includes(url.protocol)) &&
        !(url.protocol === 'https:' && url.hostname.endsWith('.oaiusercontent.com'))) return {state:'blocked'};
    const response = await fetch(url.href, {credentials:'same-origin', signal:AbortSignal.timeout(20000)});
    if (!response.ok) return {state:'working'};
    const blob = await response.blob();
    if (blob.size > 15*1024*1024 || !blob.size) return {state:'blocked'};
    const bytes = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(',')[1]);
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
    if(ad && (ownedTurn(m)!==turn || busy()))return {state:'waiting'};
    if(seo && (!journalOwns(m,true) || users().at(-1)!==turn || busy()))return {state:'waiting'};
    return {state:'image', bytes};
  }
  // Only standalone journal tabs can consume this adapter. Project tabs keep their own bindings.
  let attachment, attaching=false, attachmentEdited=false;
  function journalAttachment(control){
    if(!attachment || attachmentEdited)return false;
    if(control===attachment)return true;
    // ChatGPT replaces the temporary upload control with the completed file card.
    // Only accept that replacement in an untouched composer with our exact thumbnail.
    const displayed=(control.getAttribute('aria-label') || '').replace(/^Remove (?:file |image )?/, '');
    if(attachment.isConnected || !/^sports-cave-black-frame(?: ?\((?:\d+|\d{8}-\d{6})\))?\.webp$/.test(displayed))
      return false;
    const preview=control.parentElement?.querySelector('img[alt]');
    return Boolean(preview?.alt===displayed && preview.complete && preview.naturalWidth);
  }
  function guardJournalUpload(){
    const changed=e=>{
      if(!e.isTrusted)return;
      if(e.type==='paste' && !e.clipboardData?.files?.length)return;
      if(e.type==='change' && !e.target.matches?.('input[type="file"]'))return;
      if(e.type==='click' && !e.target.closest?.('button[aria-label^="Remove "],button[data-testid*="attachment"]'))return;
      attachmentEdited=true;
    };
    for(const name of ['paste','drop','change','click'])document.addEventListener(name,changed,true);
  }
  async function journal(m) {
    if(m.op==='collect'){
      if(!journalOwns(m,true))return {state:'waiting'};
      if(!m.marker.endsWith('_copy'))return collect(m);
      const turns=users();
      if(!/^\/c\/[a-f0-9-]+\/?$/.test(location.pathname) || turns.length!==1 ||
          !clean(turns[0]?.textContent).startsWith(m.marker+' ') || busy())return {state:'waiting'};
      const headings=all('h4[data-conversation-role="assistant"]');
      const answer=headings.length ? headings.at(-1).nextElementSibling :
        all('[data-message-author-role="assistant"]').at(-1);
      if(!answer || !(turns[0].compareDocumentPosition(answer)&Node.DOCUMENT_POSITION_FOLLOWING))
        return {state:'working'};
      const text=(answer.querySelector('pre code') || answer).innerText.trim();
      if(!text || text.length>10000 || !text.includes('}'))return {state:'working'};
      return {state:'copy',text};
    }
    if(!['prepare','send'].includes(m.op) || !m.prompt?.startsWith(m.marker+' ') || !journalOwns(m))
      return {state:'waiting'};
    if(m.op==='prepare' && m.marker.endsWith('_hero') && !attachment){
      const node=editor();
      if(!node || !allowed(m,node,true) || draft(node) || attaching)return {state:'waiting'};
      if(!m.ref)return {state:'reference'};
      attaching=true;
      const ref=m.ref, bytes=Uint8Array.from(atob(ref.data),c=>c.charCodeAt(0));
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
      if(hash!==ref.sha256 || bytes.length!==ref.size || ref.name!=='sports-cave-black-frame.webp' ||
          !allowed(m,node,true) || draft(node))return {state:'blocked'};
      const data=new DataTransfer();
      data.items.add(new File([bytes],ref.name,{type:'image/webp'}));
      guardJournalUpload();
      node.focus();
      node.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
      for(let n=0;n<60 && !attachment;n++){
        await sleep(250);
        const files=editor()?.closest('form')?.querySelectorAll('button[aria-label^="Remove "],button[data-testid*="attachment"]');
        if(files?.length===1 && /Remove (image|file|sports-cave-black-frame)/i.test(files[0].getAttribute('aria-label')))
          attachment=files[0];
      }
    }
    return compose(m);
  }
  chrome.runtime.onMessage.addListener((m, sender, respond) => {
    if(!ad && sender.id===chrome.runtime.id && m?.type==='seo:journal' &&
        /^SC_SEO_[a-f0-9]{32}_(copy|hero|plate)$/.test(m.marker)){
      journal(m).then(result=>respond(m.job && m.op==='collect'?{...result,chat:location.href}:result),
        ()=>respond({state:'waiting'}));
      return true;
    }
    if(sender.id===chrome.runtime.id && ad && m?.type==='studio:bind') {
      const entries=Object.values(m.rooms||{});
      const ok=adChat.test(m.chat||'') && m.chat===location.href && entries.length>0 && entries.length<=3 &&
        entries.every(b=>b.chat===m.chat && stagePattern.test(b.stage) && roomPattern.test(b.marker));
      bindings=ok?entries.sort((a,b)=>a.order-b.order):[];
      respond({ok});return;
    }
    if (sender.id !== chrome.runtime.id || m?.type !== 'studio:room' ||
        !/^SC_STUDIO_[a-f0-9]{32}_[123]_\d+$/.test(m.marker)) return;
    const operation = ['collect','check'].includes(m.op) ? collect(m) :
      ['prepare','send'].includes(m.op) && m.prompt?.startsWith(m.marker+' ') && compose(m);
    if (!operation) return;
    operation.then(respond, () => respond({state:'waiting'}));
    return true;
  });
})();
