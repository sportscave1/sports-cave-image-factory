(() => {
  'use strict';
  const design = /^https:\/\/chatgpt\.com\/g\/g-p-6a1e449948e881919c1e345006d63654(?:-[a-z0-9-]+)?\//.test(location.href);
  const ad = /^https:\/\/chatgpt\.com\/g\/g-p-6a6bd98cd6f081918788b544dcdecfc2(?:-[a-z0-9-]+)?\//.test(location.href);
  const project = ad ? 'https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/project' : design ? 'https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/project' : 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/project';
  const conversation = ad ? /^https:\/\/chatgpt\.com\/g\/g-p-6a6bd98cd6f081918788b544dcdecfc2(?:-[a-z0-9-]+)?\/c\/[a-f0-9-]{36}$/ : design ? /^https:\/\/chatgpt\.com\/g\/g-p-6a1e449948e881919c1e345006d63654(?:-[a-z0-9-]+)?\/c\/[a-f0-9-]{36}$/ : /^https:\/\/chatgpt\.com\/g\/g-p-6a387a17627081918e1700ec2783a12b(?:-sc-mockups-uploads)?\/c\/[a-f0-9-]{36}$/;
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  // Block wrappers created by Edge can add a visual blank line to innerText.
  const normalize = text => text.replace(/\r\n?/g, '\n').replace(/\u00a0/g, ' ')
    .replace(/\n{3,}/g, '\n\n').trimEnd();
  // Work decorates pasted URLs with inline rich-link spans. innerText inserts
  // layout newlines around those spans even though the draft text is intact.
  // Read actual text nodes and explicit breaks; never accept a substring,
  // whitespace-stripped match, link label alone, or an abbreviated preview.
  function literalText(node) {
    if (!node?.childNodes) return node?.innerText || '';
    const read = part => {
      // ChatGPT renders a suggested follow-up as a non-editable widget.
      if (ad && part.matches?.('.ProseMirror-widget[contenteditable="false"][aria-hidden="true"], [contenteditable="false"][data-testid="composer-suggestion"]')) return '';
      if (!design && part.matches?.('.ProseMirror-widget[contenteditable="false"][aria-hidden="true"]')) return '';
      if (part.nodeType === 3) return part.textContent;
      if (part.nodeName === 'BR') return '\n';
      const text = Array.from(part.childNodes || [], read).join('');
      return /^(P|DIV)$/.test(part.nodeName) ? text + '\n\n' : text;
    };
    return Array.from(node.childNodes, read).join('');
  }
  // Only discard renderer-owned, non-editable suggestions. Ordinary text,
  // including pasted links, stays protected even if it resembles a prompt.
  const hasDraft = node => ad && node.childNodes ? literalText(node).trim() : node.querySelector?.('.ProseMirror-widget[contenteditable="false"][aria-hidden="true"]')
    ? literalText(node).trim() : node.innerText.trim();
  const exactText = (node, text) => normalize(node?.innerText || '') === normalize(text) ||
    normalize(literalText(node)) === normalize(text);
  let busy = false;
  let cancelled = false;
  const inProject = () => location.href === project;
  const workEditor = ad ? '[role="textbox"][contenteditable="true"][aria-label="New chat in Sports Cave Meta Ads"]' : design ? '[role="textbox"][contenteditable="true"][aria-label^="New chat in "]' : '[role="textbox"][contenteditable="true"][aria-label="New chat in SC Mockups/Uploads"]';
  const input = () => document.querySelector(workEditor) || document.querySelector('#prompt-textarea[contenteditable="true"]') ||
    (conversation.test(location.href) ? document.querySelector('[role="textbox"][contenteditable="true"]') : null);
  const formFor = node => node?.closest('form');
  const sendButton = form => {
    const buttons = Array.from(form?.querySelectorAll('button[data-testid="send-button"], button[aria-label="Send"]') || []);
    const visible = buttons.filter(button => button.isConnected &&
      (!button.getClientRects || button.getClientRects().length));
    return visible.find(button => !button.disabled && button.getAttribute('aria-disabled') !== 'true') || visible[0];
  };
  const existingTurn = () => document.querySelector('[data-message-author-role="user"], [data-message-author-role="assistant"], h4[data-conversation-role="user"], h4[data-conversation-role="assistant"]');
  // Work now labels image controls "Remove <filename>". Keep the search scoped
  // to this composer; referenceControl still verifies the expected filename.
  const attachments = form => {
    const controls = Array.from(form?.querySelectorAll('button[aria-label^="Remove "]') || []);
    // Attachment previews may also have an attachment test ID. Count the
    // removal controls, not both a preview and its removal control.
    return controls.length ? controls : Array.from(form?.querySelectorAll('button[data-testid*="attachment"]') || []);
  };
  const pastedText = 'Remove pasted text attachment';
  const pickerSelector = 'button[aria-label="Select ChatGPT model"]';
  const stepsFromMaximum = 1;
  async function waitFor(check, ms) {
    const end = Date.now() + ms;
    do {
      const value = check();
      if (value) return value;
      await delay(150);
    } while (Date.now() < end);
    return null;
  }
  const keyDown = (element, key) => element.dispatchEvent(
    new KeyboardEvent('keydown', {key, code:key, bubbles:true, cancelable:true}));
  function powerControl(trigger) {
    if (!trigger) return null;
    const controlled = trigger.getAttribute('aria-controls');
    if (trigger.getAttribute('aria-expanded') === 'false') return null;
    const menu = (controlled && document.getElementById(controlled)) ||
      document.querySelector('[role="menu"][aria-label="Select ChatGPT model"]');
    if (!menu?.matches('[role="menu"]')) return null;
    const power = Array.from(menu.querySelectorAll('[role="menuitem"]')).find(item =>
      /^Power(?:\s|$)/i.test(item.getAttribute('aria-label') || item.textContent.trim()));
    const steps = Array.from(menu.querySelectorAll('[role="status"], [aria-live]'))
      .map(status => status.textContent.match(/(?:^|\D)(\d+)\s+of\s+(\d+)\.?\s*$/i))
      .find(Boolean);
    if (!power || !steps) return null;
    const [, current, total] = steps.map(Number);
    if (current < 1 || current > total || total <= stepsFromMaximum) return null;
    return {power, current, total};
  }
  // Ads uses a portal menu labelled by its trigger, not always by aria-label.
  function adPickerOpen() {
    if (document.querySelector('button[aria-label="Select ChatGPT model"][aria-expanded="true"], [role="menu"][aria-label="Select ChatGPT model"]:not([data-state="closed"])')) return true;
    return Array.from(document.querySelectorAll('[role="menu"][aria-labelledby]')).some(menu => {
      const id = menu.getAttribute('aria-labelledby');
      return menu.getAttribute('data-state') !== 'closed' && id &&
        document.getElementById(id)?.matches?.(pickerSelector);
    });
  }

  async function setThinkingLevel(firstAd=false) {
    const currentTrigger = () => {
      if (cancelled || !inProject() || existingTurn()) return null;
      const inside = formFor(input())?.querySelector(pickerSelector);
      const pickers = document.querySelectorAll(pickerSelector);
      return inside || (pickers.length === 1 ? pickers[0] : null);
    };
    let trigger = await waitFor(currentTrigger, 10000);
    if (!trigger) return false;
    // The live Ads project reports "6.3 Astra Medium" as 5 of 6. Don't
    // open and toggle an already-correct picker on an empty project page.
    // Other labels and models must use the numeric control as before.
    const selected = button => button?.getAttribute('aria-expanded') === 'false' &&
      button.innerText?.trim() === '6.3 Astra Medium' && !adPickerOpen();
    if (firstAd && selected(trigger)) {
      await delay(250);
      trigger = currentTrigger();
      if (!trigger) return false;
      if (selected(trigger)) return true;
    }
    // Never retain the old trigger/menu across React updates.
    if (trigger.getAttribute('aria-expanded') !== 'true') {
      trigger.focus();
      keyDown(trigger, 'Enter');
      if (!await waitFor(() => currentTrigger()?.getAttribute('aria-expanded') === 'true', 1800)) {
        currentTrigger()?.click();
      }
    }
    try {
      let control = await waitFor(() => powerControl(currentTrigger()), 10000);
      if (!control) return false;
      const target = control.total - stepsFromMaximum;
      while (!cancelled && inProject() && control.current !== target) {
        const {power, current, total} = control;
        const direction = current < target ? 1 : -1;
        power.focus();
        keyDown(power, direction > 0 ? 'ArrowRight' : 'ArrowLeft');
        control = await waitFor(() => {
          const next = powerControl(currentTrigger());
          return next?.current === current + direction && next.total === total ? next : null;
        }, 5000);
        if (!control) return false;
      }
      if (cancelled || !inProject() || control.current !== target) return false;
    } finally {
      if (firstAd && currentTrigger()?.getAttribute('aria-expanded') === 'true') {
        // Escape and focus transfer can finish asynchronously. Never toggle
        // a picker again after focus or a React remount has already closed it.
        const closed = () => currentTrigger()?.getAttribute('aria-expanded') === 'false' && !adPickerOpen();
        const expanded = () => {
          const button = currentTrigger();
          return button?.getAttribute('aria-expanded') === 'true' ? button : null;
        };
        const button = expanded();
        if (button) keyDown(powerControl(button)?.power || button, 'Escape');
        if (!await waitFor(closed, 1800)) {
          expanded()?.focus();
          await delay(250);
          const open = expanded();
          if (open) keyDown(open, 'Enter');
          if (!await waitFor(closed, 1800)) {
            const remaining = expanded();
            if (remaining && typeof PointerEvent === 'function') {
              remaining.dispatchEvent(new PointerEvent('pointerdown',
                {button:0, pointerType:'mouse', bubbles:true, cancelable:true}));
              remaining.dispatchEvent(new PointerEvent('pointerup',
                {button:0, pointerType:'mouse', bubbles:true, cancelable:true}));
            } else remaining?.click();
            await waitFor(closed, 1800);
          }
        }
      } else if (currentTrigger()?.getAttribute('aria-expanded') === 'true') {
        keyDown(powerControl(currentTrigger())?.power || currentTrigger(), 'Escape');
        if (!await waitFor(() => currentTrigger()?.getAttribute('aria-expanded') !== 'true', 1800)) {
          // Some Work menus ignore synthetic Escape. Toggle the same picker
          // closed, then verify it actually closed before allowing Send.
          currentTrigger().focus();
          keyDown(currentTrigger(), 'Enter');
          if (!await waitFor(() => currentTrigger()?.getAttribute('aria-expanded') !== 'true', 1800)) {
            currentTrigger().click();
            await waitFor(() => currentTrigger()?.getAttribute('aria-expanded') !== 'true', 1800);
          }
        }
      }
    }
    const closed = !cancelled && currentTrigger()?.getAttribute('aria-expanded') === 'false';
    return closed;
  }
  const thinkingUnavailable = () => ({
    sent:false,
    reason:'Could not verify one step below maximum thinking level in the ChatGPT project composer.',
  });
  async function fill(node, form, prompt, reference, destination=inProject, continuation=false, shopifyFiles, shopifyStage=false) {
    const promptAttachments=()=>attachments(form).filter(file=>file!==referenceControl(form,reference)&&
      !(shopifyFiles&&shopifyControls(form,shopifyFiles).includes(file))&&
      !(shopifyStage&&file.getAttribute('aria-label')==='Remove app context attachment'));
    // Work turns long pastes into a text attachment, just like Ctrl+V.
    if (node.matches(workEditor) || continuation) {
      const data = new DataTransfer();
      data.setData('text/plain', prompt);
      node.dispatchEvent(new ClipboardEvent('paste', {clipboardData:data, bubbles:true, cancelable:true}));
      const pasted = await waitFor(() => hasDraft(node) || promptAttachments().length, 1200);
      if (pasted) return;
    }
    if (destination() && document.activeElement === node && !hasDraft(node) && !promptAttachments().length) {
      document.execCommand('insertText', false, prompt);
    }
  }

  const sentReference=(body,reference)=>!reference || Boolean(body &&
    (body.innerText?.includes(reference.name) || body.querySelector('img, [data-testid*="image-attachment"]')));
  function submittedPrompt(prompt, sentAsAttachment, reference, stage, shopifyFiles, chatUrl) {
    if (!inProject() && !conversation.test(location.href)) return false;
    if(stage){
      const state=roomState(stage.marker,undefined,stage.anchor,chatUrl);
      return state.owned && state.sent && sentReference(state.userBody,reference)&&(!shopifyFiles||
        state.userBody?.querySelectorAll('img').length>=shopifyFiles.length);
    }
    const workTurns = Array.from(document.querySelectorAll('h4[data-conversation-role="user"]'));
    if (sentAsAttachment) {
      return conversation.test(location.href) && workTurns.length === 1 &&
        !!workTurns[0].nextElementSibling?.querySelector('button[aria-label^="Pasted text("]') &&
        sentReference(workTurns[0].nextElementSibling,reference);
    }
    const bodies = [...workTurns.map(turn => turn.nextElementSibling),
      ...Array.from(document.querySelectorAll('[data-message-author-role="user"]'),
        turn => turn.querySelector('.whitespace-pre-wrap') || turn)];
    return bodies.some(body => body && (exactText(body, prompt) ||
      (reference && normalize(body.innerText).includes(normalize(prompt)))) && sentReference(body,reference));
  }
  // ChatGPT may rename an already verified file again as the text paste uploads.
  // Match only the exact name or one known duplicate suffix before .webp.
  function matchesWebP(name,expected){
    return name===expected || name.replace(/ ?\((?:\d+|\d{8}-\d{6})\)(?=\.webp$)/,'')===expected;
  }
  function referenceControl(form,reference){
    if(!reference)return null;
    const files=attachments(form).filter(file=>file.getAttribute('aria-label')!==pastedText);
    if(files.length!==1)return null;
    const file=files[0],label=file.getAttribute('aria-label')||'';
    const sameName = name => matchesWebP(name,reference.name);
    const displayed = label.replace(/^Remove (?:file |image )?/, '').trim();
    return sameName(displayed) || sameName(file.parentElement?.textContent?.trim() || '') ||
      label==='Remove image' || label==='Remove file' ? file : null;
  }
  async function attachReference(node,form,reference,destination=()=>inProject() && !existingTurn()){
    if(!reference)return true;
    if(reference.type!=='image/webp' || !reference.name?.endsWith('.webp') || /[/\\]/.test(reference.name) ||
       !Number.isInteger(reference.size) || reference.size<1 || reference.size>16*1024*1024 ||
       typeof reference.data!=='string' || reference.data.length>24*1024*1024)return false;
    const bytes=Uint8Array.from(atob(reference.data),c=>c.charCodeAt(0));
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
    if(bytes.length!==reference.size || hash!==reference.sha256)return false;
    const data=new DataTransfer();
    data.items.add(new File([bytes],reference.name,{type:'image/webp'}));
    const inputs=Array.from(form.querySelectorAll('input[type="file"]'));
    if(inputs.length===1){
      inputs[0].files=data.files;
      inputs[0].dispatchEvent(new Event('change',{bubbles:true}));
    }else{
      node.focus();
      node.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
    }
    return Boolean(await waitFor(()=>destination() && referenceControl(formFor(input()),reference),25000));
  }
  const shopifyAttachments=form=>attachments(form).filter(file=>file.getAttribute('aria-label')!=='Remove app context attachment');
  function shopifyControls(form,files){
    return shopifyAttachments(form).filter(control=>{
      const name=(control.getAttribute('aria-label')||'').replace(/^Remove (?:file |image )?/,'').trim();
      return files.some(file=>matchesWebP(name,file.name));
    });
  }
  async function attachShopifyFiles(node,form,files,destination){
    if(!Array.isArray(files)||files.length!==8||new Set(files.map(file=>file.name)).size!==8||
      files.reduce((size,file)=>size+file.size,0)>32*1024*1024)return false;
    const data=new DataTransfer();
    for(const file of files){
      if(file.type!=='image/webp'||!file.name?.endsWith('.webp')||/[/\\]/.test(file.name)||
          !Number.isInteger(file.size)||file.size<1||file.size>16*1024*1024||
          typeof file.data!=='string'||file.data.length>24*1024*1024)return false;
      const bytes=Uint8Array.from(atob(file.data),c=>c.charCodeAt(0));
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
      if(bytes.length!==file.size||hash!==file.sha256||!destination())return false;
      data.items.add(new File([bytes],file.name,{type:'image/webp'}));
    }
    const inputs=Array.from(form.querySelectorAll('input[type="file"]'));
    if(inputs.length===1){inputs[0].files=data.files;inputs[0].dispatchEvent(new Event('change',{bubbles:true}));}
    else{node.focus();node.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));}
    return Boolean(await waitFor(()=>destination()&&shopifyControls(formFor(input()),files).length===8,120000));
  }
  async function preserveRestoredDraft(id, node, form, freshUpload) {
    if (!hasDraft(node)) return true;
    if ((!design && !ad && !freshUpload) || existingTurn() || attachments(form).length) return false;
    const text=node.innerText;
    const saved=await chrome.runtime.sendMessage({type:'project:backup-draft',id,text});
    if (!saved?.ok || !inProject() || input()!==node || node.innerText!==text ||
        existingTurn() || attachments(form).length) return false;
    // Only the new tab owned by this upload is cleared. Keep a durable local
    // backup plus a selectable copy in that tab; never submit the restored draft.
    const note=document.createElement('details');
    note.id='sc-companion-preserved-draft';
    const title=document.createElement('summary');
    title.textContent='Previous unsent draft — saved locally';
    const body=document.createElement('pre');
    body.textContent=text;
    body.style.whiteSpace='pre-wrap';
    note.append(title,body);
    note.style.cssText='position:fixed;bottom:12px;right:12px;z-index:2147483000;max-width:420px;max-height:240px;overflow:auto;background:#fff;color:#222;border:1px solid #bbb;border-radius:8px;padding:8px;font:12px sans-serif';
    document.body.append(note);
    node.focus();
    if (document.activeElement!==node) return false;
    const range=document.createRange();
    range.selectNodeContents(node);
    const selection=window.getSelection();
    selection.removeAllRanges();selection.addRange(range);
    document.execCommand('insertText',false,'');
    return Boolean(await waitFor(()=>inProject() && !existingTurn() && input() &&
      !input().innerText.trim() && !attachments(formFor(input())).length,1500));
  }
  // A chat card is a recovery copy, never a verified export for posting.
  async function adCardCopy(message) {
    if(!ad || location.href!==message.chatUrl || !conversation.test(location.href) ||
       !/^[a-f0-9]{64}$/.test(message.id))return null;
    const headings=Array.from(document.querySelectorAll('h4[data-conversation-role]'));
    const turns=headings.length ? headings.map(h=>[h.getAttribute('data-conversation-role'),h.nextElementSibling]) :
      Array.from(document.querySelectorAll('[data-message-author-role]'),n=>[n.getAttribute('data-message-author-role'),n]);
    const line=(n,s)=>(n?.innerText||'').split('\n').some(l=>l.trim()===s);
    const users=turns.filter(([role,n])=>role==='user' && line(n,'SC_AD_STAGE: '+message.id));
    if(users.length!==1)return null;
    const start=turns.indexOf(users[0]),user=users[0][1];
    let receipt;
    for(const [role,n] of turns.slice(start+1)){
      if(role==='user')break;
      if(role==='assistant' && line(n,'SC_AD_GENERATED: '+message.id))receipt=n;
    }
    if(!receipt)return null;
    const cards=Array.from(document.querySelectorAll('img[alt^="Generated image" i]')).filter(img=>
      !user.contains(img) && (user.compareDocumentPosition(img)&Node.DOCUMENT_POSITION_FOLLOWING) &&
      (receipt.contains(img)||(receipt.compareDocumentPosition(img)&Node.DOCUMENT_POSITION_PRECEDING)));
    const card=cards.at(-1);
    if(!card || card.naturalWidth<1024 || card.naturalWidth!==card.naturalHeight ||
       !card.currentSrc.startsWith('blob:https://chatgpt.com/'))return null;
    const blob=await (await fetch(card.currentSrc,{signal:AbortSignal.timeout(4500)})).blob();
    if(blob.size>16000000 || !/^image\/(png|jpeg|webp)$/.test(blob.type))return null;
    const data=await new Promise((resolve,reject)=>{
      const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(blob);
    });
    return location.href===message.chatUrl ? {id:message.id,data} : null;
  }
  function separateRoomImage(userBody, receipt) {
    // ChatGPT can place the generated card outside both message bodies.
    // Bound it to this prompt and receipt so earlier rooms cannot count.
    if (!userBody || !receipt) return false;
    return Array.from(document.querySelectorAll('img[alt^="Generated image" i]')).some(image =>
      image.naturalWidth > 0 && !userBody.contains(image) &&
      (userBody.compareDocumentPosition(image) & Node.DOCUMENT_POSITION_FOLLOWING) &&
      (receipt.compareDocumentPosition(image) & Node.DOCUMENT_POSITION_PRECEDING));
  }

  // ChatGPT can unmount the latest turn while an earlier image is visible.
  // Reveal only a bound, idle background chat. Scrolling never supplies
  // evidence: the next poll must verify the exact turn, receipt and image.
  function revealRoomTurn(message, state) {
    const pattern=ad ? /^SC_AD_STAGE: [a-f0-9]{64}$/ : /^SC_UPLOAD_STAGE: [a-f0-9]{64}$/;
    const prefix=ad ? 'SC_AD_GENERATED: ' : 'SC_ROOM_GENERATED: ';
    if (design || message.chatUrl !== location.href || busy || cancelled ||
        state.complete || state.unavailable || state.generating || state.roomFailure || message.checkEditor ||
        !pattern.test(message.anchor || '') || !pattern.test(message.marker || '') ||
        message.complete !== prefix + message.marker.slice(-64) ||
        document.hasFocus?.()) return;
    const editor=input(), form=formFor(editor);
    if (!editor || !form || hasDraft(editor) || attachments(form).length ||
        document.querySelector('[data-testid="stop-button"], button[aria-label="Stop"], [aria-modal="true"]:not([data-state="closed"])')) return;
    const jump = document.querySelector('button[aria-label="Scroll to bottom"]');
    const canJump=Boolean(jump?.getClientRects().length && !jump.disabled);
    if (!ad && (document.querySelector('[role="dialog"]:not([data-state="closed"])') ||
        document.querySelector('button[aria-label="Stop generating"], button[aria-label="Stop streaming"], button[aria-label="Stop response"]'))) return;
    // A hidden Edge tab can have a zero-sized viewport. In that case even
    // scrolling leaves generated cards unmounted. This is a display hint only.
    if (!ad && message.probeRender && (document.hidden || document.documentElement?.clientWidth===0)) {
      const previous=message.probeRender.previous;
      const earlier=!state.owned && pattern.test(previous || '') && previous!==message.marker &&
        roomState(previous,prefix+previous.slice(-64),message.anchor,message.chatUrl);
      if (state.waitingForImage || ((earlier?.complete || earlier?.waitingForImage) &&
          (canJump || document.documentElement?.clientWidth===0))) state.wakeChat=true;
    }
    if (canJump) jump.click();
  }

  function roomState(marker,complete,anchor,chatUrl,detectRejection=true) {
    const pattern=ad ? /^SC_AD_STAGE: [a-f0-9]{64}$/ : /^SC_UPLOAD_STAGE: [a-f0-9]{64}$/;
    const handoff=ad && /^Sports Cave automatic ad job [a-f0-9-]{36}$/.test(marker||'');
    if(design || !conversation.test(location.href) || !pattern.test(anchor||'') ||
        !(pattern.test(marker||'') || handoff))return {owned:false};
    const work=Array.from(document.querySelectorAll('h4[data-conversation-role]'));
    const turns=work.length?work.map(node=>({role:node.getAttribute('data-conversation-role'),body:node.nextElementSibling})):
      Array.from(document.querySelectorAll('[data-message-author-role]'),
        node=>({role:node.getAttribute('data-message-author-role'),body:node}));
    const text=body=>(body?.innerText||'').replace(/[*`]/g,'');
    const hasLine=(body,line)=>text(body).split('\n').some(value=>value.trim()===line);
    let users=turns.filter(turn=>turn.role==='user');
    const auxiliary=ad && globalThis.adRoomBoundary?.(marker,users.map(turn=>turn.body));
    if(auxiliary) {
      turns.splice(turns.findIndex(turn=>turn.body===auxiliary));
      users=turns.filter(turn=>turn.role==='user');
    }
    const first=users.find(turn=>hasLine(turn.body,anchor));
    const current=users.filter(turn=>hasLine(turn.body,marker));
    const user=current[0];
    // Long chats unmount earlier turns. Only the already bound conversation
    // can substitute for a hidden first marker, never for the current turn.
    if (chatUrl && chatUrl!==location.href) return {owned:false};
    if (!first && !chatUrl) return {owned:false};
    if (current.length!==1 || users.at(-1)!==user ||
        (first && turns.indexOf(first)>turns.indexOf(user))) return {owned:false};
    const replies=turns.slice(turns.indexOf(user)+1).filter(turn=>turn.role==='assistant');
    const body=replies.at(-1)?.body;
    const generated=!ad && complete==='SC_ROOM_GENERATED: '+marker.slice('SC_UPLOAD_STAGE: '.length);
    const image=replies.some(turn=>generated ?
      turn.body?.querySelector('img[alt^="Generated image" i]')?.naturalWidth>0 :
      Boolean(turn.body?.querySelector('img'))) ||
      separateRoomImage(user.body,body);
    const generating=Boolean(document.querySelector('[data-testid="stop-button"], button[aria-label="Stop generating"], button[aria-label="Stop streaming"], button[aria-label="Stop response"], button[aria-label="Stop"]'));
    const id=marker.slice('SC_AD_STAGE: '.length);
    const eligible=ad && !handoff && !generating && complete==='SC_AD_GENERATED: '+id && !hasLine(body,complete);
    const answer=text(body).trim();
    const marked=answer.split('\n').at(-1).trim()==='SC_AD_UNAVAILABLE: '+id;
    // A returned draft with the exact final unavailable marker failed review.
    // The reviewer can describe the defect without saying "rejected". Without
    // a draft, require explicit refusal evidence, never just a missing file.
    const failedReview=marked && image;
    const refusal=[
      /^(?:SC_AD_BLOCKED:\s*)?(?:rejected|blocked|refused|content policy|moderation)[.!\s]*$/im,
      /\b(?:I|we) (?:had to )?(?:rejected|reject|declined) (?:this |the )?(?:cover|image|draft)\b/i,
      /\b(?:moderation_blocked|content_policy_violation|safety rejection|policy rejection|provider refusal)\b/i,
      /\b(?:image (?:tool|generation|provider|request|generator)|provider|image|cover|AI) (?:was |has been |is )?(?:blocked|refused|rejected|declined)\b/i,
      /\b(?:blocked|rejected|refused) by (?:the )?(?:image tool|image provider|provider|AI|moderation|safety filter)\b/i,
      /\b(?:violates?|violated|against) (?:our |the )?(?:content polic(?:y|ies)|safety guidelines)\b/i,
      /\b(?:couldn['’]t|cannot|can['’]t|unable to|could not) (?:create|generate) [^.!?\n]{0,140}(?:policy|policies|guidelines)\b/i,
    ];
    const providerRejected=detectRejection && eligible && (marked || !image || /^SC_AD_BLOCKED:/m.test(answer)) &&
      (marked || !/^SC_AD_(?:GENERATED|UNAVAILABLE):/m.test(answer)) &&
      (failedReview || refusal.some(pattern=>pattern.test(answer)));
    const unavailable=eligible && (marked || providerRejected);
    const roomFailure=!ad && detectRejection && !generating && !image &&
      complete==='SC_ROOM_GENERATED: '+marker.slice('SC_UPLOAD_STAGE: '.length) &&
      !hasLine(body,complete) && !/^SC_UPLOAD_BLOCKED:\s*(?:SHOPIFY|DROPBOX|APPROVAL|PSD|EDITION)/m.test(answer) &&
      (refusal.some(pattern=>pattern.test(answer)) ||
       /\b(?:the )?(?:safety system|safety filter|image safety system|moderation system) (?:has )?(?:blocked|rejected|refused) (?:the |this |your )?(?:input|request|image|prompt|generation)\b/i.test(answer) ||
       /\b(?:input|request|generation) (?:was |has been )?(?:blocked|rejected) by (?:the )?(?:safety system|safety filter|moderation system)\b/i.test(answer) ? 'refusal' :
       /^(?:The )?image (?:tool|generation|provider) (?:failed|timed out)(?: due to a (?:server error|timeout))?[.!]?$/i.test(answer) ? 'fault' : null);
    return {owned:true,sent:true,generating,
      ...(generated && !generating && !image && hasLine(body,complete)?{waitingForImage:true}:{}),
      ...(roomFailure?{roomFailure}:{}),
      ...(providerRejected?{providerRejected:true}:{}),
      ...(unavailable?{unavailable:true,reason:text(body).trim().split('\n').slice(0,-1).join('\n').trim().slice(-300)}:{}),
      complete:!generating &&
      (ad ? (image && complete==='SC_AD_GENERATED: '+marker.slice('SC_AD_STAGE: '.length)) :
       /^SC_ROOM_SAVED: [a-f0-9]{64}$/.test(complete||'')||complete==='SC_UPLOAD_BLOCKED: SHOPIFY'||
        (/^SC_ROOM_GENERATED: [a-f0-9]{64}$/.test(complete||'')&&image)) && hasLine(body,complete),
      image,responded:replies.length>0,chat_url:location.href,userBody:user.body};
  }
  // A stalled pre-permit Ads turn may already have a prepared composer. Do
  // not paste over it. Match the exact frozen assignment, the stage-specific
  // pasted brief preview and the reference, then use the normal Send boundary.
  function preparedAd(editor, form, stage, prompt, reference) {
    if(!editor || !form || !ad || ![1,2,3].includes(stage?.index) ||
        !prompt.startsWith(stage.marker+'\n') || adPickerOpen() ||
        Array.from(document.querySelectorAll('[role="dialog"], [aria-modal="true"]'))
          .some(dialog=>dialog.getClientRects().length && getComputedStyle(dialog).visibility!=='hidden'))return false;
    const original=referenceControl(form,reference);
    if(reference && (!original || !matchesWebP((original.getAttribute('aria-label')||'')
      .replace(/^Remove (?:file |image )?/, '').trim(),reference.name)))return false;
    const files=attachments(form).filter(f=>f!==original);
    if(!files.length)return exactText(editor,prompt);
    if(files.length!==1 || files[0].getAttribute('aria-label')!==pastedText)return false;
    const assignment=prompt.split('\n')[1];
    if(!assignment?.startsWith('Companion message '+(stage.index+1)+'/4.') || assignment.length>900)return false;
    const visible=stage.marker+'\nRead the attached brief. '+assignment;
    const preview=Array.from(form.querySelectorAll('button')).filter(button=>
      (button.getAttribute('aria-label')||button.innerText||'').trim().startsWith(stage.marker));
    return preview.length===1 && (exactText(editor,visible)||exactText(editor,visible.replace('\n','\n\n')));
  }
  async function send({id, prompt, freshUpload=false, reference, continuation=false, chatUrl, stage,shopifyFiles,preparedCheck=false}) {
    if(shopifyFiles&&(design||ad||!continuation||stage?.index!==3||reference))return {sent:false};
    const shopifyStage=!design&&continuation&&stage?.index===3;
    const controls=form=>shopifyStage?shopifyAttachments(form):attachments(form);
    const destination=()=>{
      if (!continuation) return inProject() && !existingTurn();
      if (design || location.href!==chatUrl) return false;
      const prior=roomState(stage?.previousMarker,stage?.previousComplete,stage?.anchor,chatUrl);
      if(!ad && stage?.recoveredFailure)
        return prior.roomFailure===stage.recoveredFailure && (stage.index===3 || prior.roomFailure==='fault');
      return ad && stage?.previousUnavailable ? prior.unavailable===true : prior.complete===true;
    };
    if (!destination() || busy || typeof prompt !== 'string') return {sent:false};
    busy = true;
    try {
      let node = await waitFor(() => destination() && input(), 7500);
      let form = formFor(node);
      if(preparedCheck) {
        if(!ad || !continuation || !stage || id!==stage.id || !node || !form || !destination())return {sent:false};
        // A reload can restore only our two-line marker and discard *both*
        // files. The marker is fully reproducible from the frozen journal.
        // Never clear a partial attachment set, an edited draft or user text.
        const assignment=prompt.split('\n')[1];
        const stub=stage.marker+'\nRead the attached brief. '+assignment;
        const orphan=()=>!cancelled && destination() && input()===node && formFor(node)===form &&
          !controls(form).length && !adPickerOpen() &&
          !Array.from(document.querySelectorAll('[role="dialog"], [aria-modal="true"]'))
            .some(dialog=>dialog.getClientRects().length && getComputedStyle(dialog).visibility!=='hidden') &&
          [1,2].includes(stage.index) && reference && stage.marker==='SC_AD_STAGE: '+id &&
          /^[a-f0-9]{64}$/.test(id) && prompt.startsWith(stage.marker+'\n') &&
          assignment?.startsWith('Companion message '+(stage.index+1)+'/4.') && assignment.length<=900 &&
          [stub,stub.replace('\n','\n\n')].includes(literalText(node).replace(/\r\n?/g,'\n').replace(/\n+$/,''));
        if(orphan()){
          node.focus();
          if(document.activeElement!==node || !orphan())return {sent:false};
          const range=document.createRange();
          range.selectNodeContents(node);
          const selection=window.getSelection();
          selection.removeAllRanges();selection.addRange(range);
          if(!orphan())return {sent:false};
          document.execCommand('insertText',false,'');
          if(!await waitFor(()=>destination() && input() && !hasDraft(input()) &&
              !controls(formFor(input())).length,1500))return {sent:false};
          node=input();form=formFor(node);
        }
        if(hasDraft(node) || controls(form).length) {
          const ready=()=>{
            const editor=input(), current=formFor(editor), button=sendButton(current);
            return !cancelled && destination() && button?.isConnected && !button.disabled &&
              button.getAttribute('aria-disabled')!=='true' &&
              preparedAd(editor,current,stage,prompt,reference) && button;
          };
          if(!await waitFor(ready,15000))return {sent:false,reason:'Prepared Ads draft could not be verified.'};
          const permission=await chrome.runtime.sendMessage({type:'project:permit',id});
          const button=permission?.ok && ready();
          if(!button)return {sent:false};
          button.click();
          return {sent:Boolean(await waitFor(()=>submittedPrompt(prompt,true,reference,stage,null,chatUrl),30000))};
        }
        // A refreshed page may have dropped the draft. In a proven empty
        // composer the usual verified-file upload and permit checks still apply.
      }
      if (!node || !form || !destination() || controls(form).length) return {sent:false,
        reason:'ChatGPT is not a new empty project chat; existing messages or attachments were left untouched.'};
      if (continuation ? hasDraft(node) : !await preserveRestoredDraft(id,node,form,freshUpload)) return {sent:false,
        reason:'The restored draft could not be saved safely. It was left untouched.'};
      const firstAd = ad && !continuation && stage?.index === 0;
      if (!continuation && !await setThinkingLevel(firstAd)) {
        // Preserve the staged Ads fallback for a project with no Power control.
        if (!firstAd || cancelled || !destination()) return thinkingUnavailable();
      }
      if (firstAd && adPickerOpen()) return {sent:false,
        reason:'ChatGPT model menu stayed open. No attachment or prompt was sent.'};
      node = input();
      form = formFor(node);
      if (!node || !form || !destination() || controls(form).length || hasDraft(node)) return {sent:false};

      if(shopifyFiles&&!await attachShopifyFiles(node,form,shopifyFiles,destination))return {sent:false,
        reason:'The eight saved WebPs could not be attached. No Shopify prompt was sent and no image was generated.'};

      if(!await attachReference(node,form,reference,destination))return {sent:false,
        reason:'ChatGPT could not attach the verified black-frame WebP. The prompt was not sent without its original.'};
      node=input();form=formFor(node);
      if(!node || !form || !destination())return {sent:false};

      node.focus();
      if (!destination() || document.activeElement !== node || hasDraft(node)) return {sent:false};
      await fill(node, form, prompt, reference,destination,continuation,shopifyFiles,shopifyStage);
      const promptText = normalize(prompt);
      // Work can turn long briefs into a file. Keep the server's concise
      // assignment visible beside it, with the receipt on its own line.
      const assignment=ad && stage && prompt.split('\n')[1];
      const visible=assignment && assignment.startsWith('Companion message '+(stage.index+1)+'/4.') &&
        assignment.length<=900 ? stage.marker+'\nRead the attached brief. '+assignment : stage?.marker;
      const isWork = node.matches(workEditor) || continuation;
      const sendWait = isWork ? 120000 : 4500;
      let waitingFor = 'prepared composer';
      const waiting = reason => {waitingFor = reason; return null;};
      const ready = () => {
        if (cancelled || !destination()) return waiting('unchanged owned-chat destination');
        if (firstAd && adPickerOpen()) return waiting('ChatGPT model menu to close');
        // Work can replace the composer while it uploads a pasted attachment.
        const editor = input();
        if (!editor || (!continuation && editor.matches(workEditor) !== isWork)) return waiting('project text editor');
        const composer = formFor(editor);
        const button = sendButton(composer);
        if (!button?.isConnected) return waiting('Send button inside the current composer');
        if (button.disabled || button.getAttribute('aria-disabled') === 'true') return waiting('enabled Send button');
        const images=shopifyFiles?shopifyControls(composer,shopifyFiles):[];
        if(shopifyFiles&&images.length!==8)return waiting('eight saved WebP attachments');
        const allFiles = controls(composer).filter(file=>!images.includes(file));
        const original=referenceControl(composer,reference);
        if(reference && !original)return waiting('verified reference image attachment');
        const files=allFiles.filter(file=>file!==original);
        // Long pastes can become a document after fill() has returned, replacing
        // or clearing the editor. Prepare the marker from the current composer
        // throughout readiness, including the recheck after the send permit.
        // Never paste the prompt again or overwrite nonempty user text.
        if(isWork && stage && files.length===1 && files[0].getAttribute('aria-label')===pastedText &&
            !hasDraft(editor)){
          editor.focus();
          if(!cancelled && destination() && input()===editor && document.activeElement===editor)
            document.execCommand('insertText',false,visible);
          return waiting('visible stage marker beside the pasted prompt attachment');
        }
        if (!files.length && exactText(editor, promptText)) return {button, asAttachment:false};
        if (!files.length && hasDraft(editor)) return waiting('exact queued prompt text (inline draft differs)');
        if (!isWork || (stage ? !exactText(editor,visible) &&
            !exactText(editor,visible.replace('\n','\n\n')) : hasDraft(editor)) || files.length !== 1 ||
          files[0].getAttribute('aria-label') !== pastedText) return waiting('one pasted prompt attachment and its exact stage marker');
        // This invocation started with an empty composer and pasted the exact
        // supplied prompt. The single pasted-text control is its upload receipt;
        // its abbreviated preview is presentation, not a second content gate.
        return {button, asAttachment:true};
      };
      // Long Work pastes upload before Send is enabled.
      if (!await waitFor(ready, sendWait)) {
        return {sent:false, reason:'ChatGPT did not make the pasted prompt ready to send: waiting for ' + waitingFor + '.'};
      }
      // Power was selected and verified before preparing the draft. Do not
      // reopen the model menu after upload: it can rerender this ready composer.
      const permission = await chrome.runtime.sendMessage({type:'project:permit', id});
      if (cancelled || !permission?.ok) return {sent:false,
        reason:'The companion could not reserve this submission. Check the upload status before retrying.'};
      const current = await waitFor(ready, 10000);
      if (cancelled || !current) return {sent:false,
        reason:'ChatGPT submission stopped after reserving Send: waiting for ' + waitingFor + '.'};
      const {button, asAttachment:sentAsAttachment} = current;
      button.click();
      const accepted = await waitFor(() => submittedPrompt(prompt, sentAsAttachment,reference,stage,shopifyFiles,chatUrl), 30000);
      if (accepted && prompt.includes('SC_UPLOAD_BLOCKED: REFERENCE')) watchStaffResponse();
      return {sent:Boolean(accepted)};
    } finally {
      busy = false;
    }
  }
  function projectProgress() {
    const turns = document.querySelectorAll('[data-message-author-role="assistant"], h4[data-conversation-role="assistant"]');
    const last = turns[turns.length - 1];
    const body = last?.matches('h4') ? last.nextElementSibling : last;
    const text = body?.innerText || '';
    const generating = Boolean(document.querySelector('[data-testid="stop-button"], button[aria-label="Stop generating"], button[aria-label="Stop streaming"], button[aria-label="Stop response"], button[aria-label="Stop"]'));
    const alert = !generating && [...document.querySelectorAll('[role="alert"]')].find(node =>
      node.getClientRects?.().length && /something went wrong|network error|failed to|unable to|error generating|conversation not found|try again/i.test(node.innerText || ''));
    const alertText = alert?.innerText || '';
    // A live question keeps the Stop button mounted. Only the visible question
    // controls count, never an old message, a quoted prompt or a selected answer.
    const question = !design && !ad && [...document.querySelectorAll('[role="radiogroup"]')].some(group => {
      if (!group.getClientRects?.().length || !group.querySelector?.('[role="radio"]')) return false;
      let box = group.parentElement;
      for (let depth=0; box && depth<5; depth++, box=box.parentElement) {
        if (box.matches?.('main,body,[data-message-author-role]')) break;
        const value = (box.innerText || '').trim();
        if (value.length>4096) break;
        if (!/^Question\s+/i.test(value) || !/\bShopify\b/i.test(value) ||
            !/\b(?:confirmation|approval|approve|confirm|may I)\b/i.test(value)) continue;
        const actions = [...box.querySelectorAll('button')].filter(b=>b.getClientRects().length)
          .map(b=>b.innerText.trim());
        if (actions.includes('Skip') && actions.includes('Send')) return true;
      }
      return false;
    });
    // Re-read the live DOM and visible alerts on every observation. Only the
    // unchanged text analysis/hash is reused, never a generation or ownership read.
    const memo = projectProgress.memo;
    if (memo && memo.question === question && memo.text === text && memo.generating === generating &&
        memo.alertText === alertText && memo.href === location.href) return {...memo.result};
    projectProgress.memo = null;
    const clean = text.replace(/[*`]/g, '');
    const marker = !generating && clean.match(ad ? /(?:^|\n)\s*SC_AD_BLOCKED:\s*([^\n]+)/ : design ? /(?:^|\n)\s*SC_DESIGN_BLOCKED:\s*([^\n]+)/ : /(?:^|\n)\s*SC_UPLOAD_BLOCKED:\s*([A-Z_]+)/);
    // A Shopify approval can be a plain-language reply without a status line.
    // Never infer consent or expose the contents of the conversation to the queue.
    const targetQuestion = /\b(?:product|listing|title|product ID) mismatch\b|\b(?:correct|different) product ID\b/i.test(clean) &&
      /(?:^|\n)\s*(?:please confirm|can you confirm|could you confirm|confirm whether)\b/i.test(clean);
    const approvalPending = !design && !ad && !generating && (marker
      ? marker[1] === 'APPROVAL'
      : /\bShopify\b/i.test(clean) &&
        (targetQuestion || /(?:^|\n)\s*(?:awaiting|waiting for|needs?|requires?) (?:your |Shopify )?(?:confirmation|approval)\b|\bShopify requires (?:your )?(?:confirmation|approval)\b|\bremain(?:s)? pending (?:your )?(?:approval|confirmation)\b/i.test(clean)) &&
        !/\b(?:approval|confirmation) (?:was |has been )?(?:received|granted|resolved)|\bhandoff (?:is )?(?:verified|complete)\b/i.test(clean));
    // A completed response can report a tool rejection without emitting our
    // status marker. Preserve that concrete blocker instead of an idle timeout.
    const moderationBlocked = !design && !ad && !generating &&
      /\bmoderation_blocked\b/i.test(clean) &&
      /\b(?:pending|unfinished|remain(?:s)? blocked|cannot complete)\b/i.test(clean);
    // Require both a concrete failure and unfinished delivery. Review concerns,
    // repaired failures and a still-streaming answer must not release the slot.
    const designIncomplete = /\b(?:replacement PSD|updated JSON|delivery|deliverables?|treatment|revision|handoff)\b[^.!?\n]{0,180}\b(?:still |remain(?:s)? )?(?:pending|unfinished|not (?:saved|delivered|completed))\b/i.test(clean) ||
      /\bbefore I could\b[^.!?\n]{0,160}\b(?:save|deliver|finish)\b/i.test(clean);
    const designFailure = /\b(?:image (?:service|tool)|generation)\b[^.!?\n]{0,100}\b(?:rejected|blocked|failed|cancelled|canceled)\b|\b(?:workspace|session)\b[^.!?\n]{0,80}\bdisconnected\b|\b(?:cannot|could not|unable to)\s+(?:complete|finish|deliver)\b/i.test(clean);
    const imageRejection = /\b(?:image_generation_blocked|image_gen_blocked)\b|\bimage (?:generation|service|tool)\b[^.!?\n]{0,60}\b(?:moderation_blocked|blocked|rejected|refused|denied)\b/i.test(clean);
    // Some completed design replies omit the marker. Require both the absent
    // source and a withheld export. Send only a fixed cause, never the reply.
    const photoMissing = design && !generating &&
      /\b(?:couldn['’]t|could not|unable to|cannot|failed to)\s+(?:obtain|verify|find|locate|access|source|download)\b[^.!?\n]{0,140}\b(?:photographs?|photos?|images?|originals?)\b/i.test(clean) &&
      /\b(?:no (?:review )?zip (?:was )?(?:created|exported|uploaded)|(?:companion |review )?export (?:was )?withheld)\b/i.test(clean) &&
      !/\b(?:SC_DESIGN_FILES|ready for review|successfully (?:exported|uploaded)|resolved|recovered)\b/i.test(clean);
    const designBlocked = design && !generating && ((designIncomplete && designFailure) ||
      (imageRejection && !/\b(?:delivered|saved|resolved|recovered|SC_DESIGN_FILES|publication)\b/i.test(clean)));
    const reason = marker ? (ad && /\bmoderation_blocked\b/i.test(clean)
      ? 'Image provider moderation_blocked. ' + marker[1]
      : design || ad ? marker[1] : 'ChatGPT reported an upload failure: ' + marker[1]) :
      photoMissing ? 'PHOTO_SOURCE_UNAVAILABLE' :
      designBlocked ? 'Design stopped before delivery: ' + clean.trim() :
      moderationBlocked ? 'ChatGPT reported an upload failure: MODERATION' :
      alert ? 'ChatGPT error: ' + alertText : '';
    let activity = 0;
    for (let i = 0; i < text.length; i++) activity = ((activity << 5) - activity + text.charCodeAt(i)) | 0;
    const result = {blocked:Boolean(reason), reason:reason.slice(0,1600), generating,
      finished:!generating && Boolean(text.trim()), activity:String(activity), chat_url:location.href};
    if (approvalPending && (!reason || marker)) {
      result.approvalPending = true;
      result.finished = false;
    }
    if (question && !reason) {
      result.approvalPending = true;
      result.generating = false;
      result.finished = false;
    }
    if(design && !generating) {
      const files=clean.match(/(?:^|\n)\s*SC_DESIGN_FILES:\s*([a-f0-9-]{36})\s*$/);
      if(files)result.files_ready=files[1];
    }
    // At most one response, bounded independently of conversation history.
    if (text.length <= 1024 * 1024 && alertText.length <= 1600)
      projectProgress.memo = {text, generating, question, alertText, href:location.href, result};
    return {...result};
  }
  function watchDesignResponse() {
    if (!design || typeof setInterval !== 'function') return;
    watchDesignResponse.stop?.();
    let previous = '', notified = '';
    let expiry;
    const stop = () => {
      clearInterval(timer);
      if (typeof clearTimeout === 'function') clearTimeout(expiry);
      globalThis.removeEventListener?.('pagehide', leave);
      if (watchDesignResponse.stop === stop) delete watchDesignResponse.stop;
    };
    const leave = event => {if (!event.persisted) {projectProgress.memo = null;stop();}};
    const timer = setInterval(() => {
      if (!conversation.test(location.href)) return;
      const progress = projectProgress();
      const signature = progress.blocked ? location.href + ':' + progress.activity : '';
      // Two matching observations avoid waking on a transient render between
      // tool calls. The worker re-reads progress from the owned tab itself.
      if (signature && signature === previous && signature !== notified) {
        try {
          const runtime = globalThis.chrome?.runtime;
          if (runtime?.id && typeof runtime.sendMessage === 'function') {
            notified = signature;
            Promise.resolve(runtime.sendMessage({type:'project:design-progress'})).then(result => {
              if (typeof result?.accepted === 'boolean') stop();
              if (!result?.accepted) notified = '';
            }, () => {notified = '';});
          } else stop();
        } catch { notified = ''; }
      }
      previous = signature;
    }, 1500);
    timer?.unref?.();
    expiry = setTimeout(stop, 2 * 60 * 60 * 1000);
    expiry?.unref?.();
    watchDesignResponse.stop = stop;
    globalThis.addEventListener?.('pagehide', leave);
  }
  function watchStaffResponse() {
    watchStaffResponse.stop?.();
    let expiry;
    const stop = () => {
      clearInterval(timer);
      if (typeof clearTimeout === 'function') clearTimeout(expiry);
      globalThis.removeEventListener?.('pagehide', leave);
      if (watchStaffResponse.stop === stop) delete watchStaffResponse.stop;
    };
    const leave = event => {if (!event.persisted) {projectProgress.memo = null;stop();}};
    const timer = setInterval(() => {
      if (!conversation.test(location.href)) return;
      const status = projectProgress().reason.match(/ChatGPT reported an upload failure: ([A-Z_]+)/);
      // Approval is reversible. Only a fresh observation should report it.
      if (!status || status[1] === 'APPROVAL') return;
      stop();
      void chrome.runtime.sendMessage({type:'project:blocked', code:status[1]}).catch(() => {});
    }, 3500);
    expiry = setTimeout(stop, 2 * 60 * 60 * 1000);
    expiry?.unref?.();
    watchStaffResponse.stop = stop;
    globalThis.addEventListener?.('pagehide', leave);
  }
  chrome.runtime.onMessage.addListener((message, sender, reply) => {
    if (sender.id !== chrome.runtime.id) return;
    if (message?.type==='project:design-links' && design) {
      const editor=input(),form=formFor(editor),id=message.output;
      const prompt='Recover saved links only for job '+id+'. Return the two existing private Library links in a table with exact filenames for the original .psd and matching .upload.json. Do not create, change, regenerate, upload, publish or share any files. If unavailable, report what is missing.';
      const ready=()=>{
        const last=[...document.querySelectorAll('[data-message-author-role="assistant"],h4[data-conversation-role="assistant"]')].pop();
        const text=(last?.matches('h4')?last.nextElementSibling:last)?.innerText||'';
        return !cancelled && !busy && conversation.test(location.href) && location.href===message.chat &&
          /^[a-f0-9-]{36}$/.test(id) && editor && form && input()===editor && !attachments(form).length &&
          !projectProgress().generating && text.includes(id) &&
          (text.includes('SC_DESIGN_FILES:') || (text.includes('.psd') && text.includes('.upload.json'))) &&
          !document.querySelector('[role="dialog"]');
      };
      if(!ready() || hasDraft(editor)){reply({sent:false});return;}
      editor.focus();
      if(!ready() || hasDraft(editor) || document.activeElement!==editor){reply({sent:false});return;}
      document.execCommand('insertText',false,prompt);
      waitFor(()=>{
        const button=sendButton(form);
        return ready() && exactText(editor,prompt) && button && !button.disabled &&
          button.getAttribute('aria-disabled')!=='true' && button;
      },2000).then(button=>{
        if(!button || !ready() || !exactText(editor,prompt)){reply({sent:false});return;}
        button.click();reply({sent:true});
      });
      return true;
    }
    if (message?.type === 'project:cancel' && (inProject() || conversation.test(location.href))) {
      cancelled = true;
      const stop = document.querySelector('[data-testid="stop-button"], button[aria-label="Stop generating"], button[aria-label="Stop streaming"], button[aria-label="Stop response"], button[aria-label="Stop"]');
      stop?.click();
      reply({stopped:true});
      return;
    }
    if (message?.type === 'project:progress' && conversation.test(location.href)) {
      reply(projectProgress());
      return;
    }
    if(message?.type==='project:ad-card-copy' && ad){
      adCardCopy(message).then(reply,()=>reply(null));
      return true;
    }
    if(message?.type==='project:room-state' && conversation.test(location.href)){
      const state=roomState(message.marker,message.complete,message.anchor,message.chatUrl,message.detectRejection);
      revealRoomTurn(message,state);
      if (ad && state.owned && message.checkEditor) {
        const clear=()=>{
          const editor=input(), form=editor && formFor(editor);
          return Boolean(editor && form && !busy && !cancelled && !hasDraft(editor) &&
            !attachments(form).length && !Array.from(document.querySelectorAll('[role="dialog"], [aria-modal="true"]'))
              .some(dialog=>dialog.getClientRects().length && getComputedStyle(dialog).visibility!=='hidden'));
        };
        state.editorClear=clear();
        state.preparedSupport=!busy && !cancelled;
      }
      const {userBody,...safe}=state;
      reply(safe);
      return;
    }
    if(message?.type==='project:shopify-ready'&&!design&&!ad&&conversation.test(location.href)){
      const stage=message.stage,node=input();
      // A pre-Send failure never creates a user turn. Resolve only a recorded,
      // completed predecessor in this exact conversation; leave drafts untouched.
      const markers=stage?.previousMarkers||[stage?.previousMarker];
      const marker=Array.isArray(markers)&&markers.length<=32&&markers.find(value=>
        roomState(value,'SC_UPLOAD_BLOCKED: SHOPIFY',stage?.anchor,message.chatUrl).complete);
      reply({ready:Boolean(!cancelled&&marker&&node&&!hasDraft(node)&&
        !shopifyAttachments(formFor(node)).length),marker});
      return;
    }
    if (message?.type === 'project:ready') {
      const signedOut = /\/auth\/(?:login|signin)(?:\/|\?|$)/.test(location.href) ||
        Boolean(document.querySelector('a[href="/auth/login"], button[data-testid="login-button"]'));
      const ready = Boolean(!signedOut && inProject() && input() && formFor(input()) && !existingTurn());
      reply({ready, state: signedOut ? 'signed-out' : ready ? 'ready' :
        existingTurn() ? 'existing-conversation' : 'loading'});
      return;
    }
    if (!inProject() && !(message?.continuation && conversation.test(location.href))) return;
    if (message?.type !== 'project:send') return;
    send(message).then(reply, error => reply({sent:false, reason:'Companion submission error: ' + String(error?.message || error).slice(0,240)}));
    return true;
  });
  watchDesignResponse();
})();
