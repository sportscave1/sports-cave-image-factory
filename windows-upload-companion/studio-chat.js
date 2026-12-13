// One empty ordinary chat per room. No project instructions, artwork or Dropbox links.
(() => {
  'use strict';
  const initial = new URL(location.href);
  const owner = initial.pathname === '/' && initial.searchParams.get('sc_studio');
  if (!owner && !initial.pathname.startsWith('/c/')) return;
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
  function emptyChat(marker, node) {
    const form = node?.closest('form');
    return owner === marker && location.pathname === '/' && node.isConnected && form &&
      !select(userSelector+', [data-message-author-role="assistant"], h4[data-conversation-role="assistant"]') &&
      !form.querySelector('button[aria-label^="Remove "],button[data-testid*="attachment"]');
  }
  const button = node => Array.from(node.closest('form').querySelectorAll(
    'button[data-testid="send-button"],button[aria-label="Send"],button[aria-label="Send prompt"]'))
    .find(el => el.getClientRects().length && !el.disabled && el.getAttribute('aria-disabled') !== 'true');
  let clicked = false;
  async function compose({op, marker, prompt}) {
    const node = editor();
    if (!node || clicked || !emptyChat(marker, node)) return {state:'waiting'};
    if (op === 'prepare' && !draft(node)) {
      node.focus();
      const data = new DataTransfer();
      data.setData('text/plain', prompt);
      node.dispatchEvent(new ClipboardEvent('paste', {clipboardData:data, bubbles:true, cancelable:true}));
      await sleep(500);
      if (emptyChat(marker, node) && !draft(node) && document.activeElement === node)
        document.execCommand('insertText', false, prompt);
      await sleep(450);
    }
    if (!emptyChat(marker, node) || draft(node) !== clean(prompt) || !button(node))
      return {state:'waiting'};
    if (op === 'prepare') return {state:'prepared'};
    clicked = true;
    button(node).click();
    return {state:'clicked'};
  }
  async function collect(marker) {
    if (!/^\/c\/[a-f0-9-]+\/?$/.test(location.pathname)) return {state:'waiting'};
    const headers = all('h4[data-conversation-role="user"]');
    const turns = headers.length ? headers.map(el => el.nextElementSibling) : all('[data-message-author-role="user"]');
    const turn = turns[0];
    if (turns.length !== 1 || !turn?.textContent.includes(marker)) return {state:'waiting'};
    if (select('button[data-testid="stop-button"],button[aria-label^="Stop generating"],button[aria-label="Stop"]')) return {state:'working'};
    const images = all('img[alt^="Generated image" i]').filter(img =>
      img.complete && img.naturalWidth >= 768 && img.naturalHeight >= 768 &&
      (turn.compareDocumentPosition(img) & Node.DOCUMENT_POSITION_FOLLOWING) && !turn.contains(img));
    const sources = [...new Set(images.map(el => el.currentSrc || el.src))];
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
    return {state:'image', bytes};
  }
  chrome.runtime.onMessage.addListener((m, sender, respond) => {
    if (sender.id !== chrome.runtime.id || m?.type !== 'studio:room' ||
        !/^SC_STUDIO_[a-f0-9]{32}_[123]_\d+$/.test(m.marker)) return;
    const operation = m.op === 'collect' ? collect(m.marker) :
      ['prepare','send'].includes(m.op) && m.prompt?.startsWith(m.marker+' ') && compose(m);
    if (!operation) return;
    operation.then(respond, () => respond({state:'waiting'}));
    return true;
  });
})();
