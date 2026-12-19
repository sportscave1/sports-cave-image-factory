'use strict';
// Isolated content script. Only the paired worker's new tab can receive
// this single-use request. No order, checkout or channel settings edits.
(()=>{
  const url='https://dashboard.prodigi.com/sales-channels';
  const path='/sales-channels/9dc52ff6-5709-4b58-bcce-3bfd53a0f0ac';
  if(window.top!==window||location.href!==url)return;
  let spent=false;
  const visible=e=>e.getClientRects().length&&!e.disabled&&e.getAttribute('aria-disabled')!=='true';
  function one(root,selector,text){
    const nodes=Array.from(root.querySelectorAll(selector))
      .filter(e=>visible(e)&&(!text||e.innerText.trim()===text));
    if(nodes.length!==1)throw Error('Changed or ambiguous channel controls');
    return nodes[0];
  }
  async function ready(selector,expires){
    for(let i=0;i<80;i++){
      if(location.href!==url||Date.now()>=expires)throw Error('Stale channel request');
      if(document.querySelector(selector))return;
      await new Promise(resolve=>setTimeout(resolve,150));
    }
    throw Error('Unavailable');
  }
  async function sync(expires){
    const options='button[aria-label="Options for Sports Cave"]';
    await ready(options,expires);
    const trigger=one(document,options);
    const link=one(trigger.parentElement,'a[href="'+path+'"]','Sports Cave');
    if(!trigger.id||link.href!==location.origin+path)throw Error('Channel identity changed');
    trigger.click();
    await ready('[role="menu"]',expires);
    const menu=one(document,'[role="menu"]');
    if(menu.getAttribute('aria-labelledby')!==trigger.id)throw Error('Different menu');
    one(menu,'[role="menuitem"]','Sync settings').click();
    await ready('[role="dialog"] input',expires);
    const panel=one(document,'[role="dialog"]');
    if(one(panel,'input:not([type="hidden"]):not([type="radio"])').value!=='Sports Cave'||
       !panel.innerText.includes('Products & orders are synchronised automatically.')||
       !panel.innerText.includes('Manual syncs are limited to once per hour.')||
       location.href!==url||Date.now()>=expires)throw Error('Unexpected refresh scope');
    const button=one(panel,'button','Sync channel data');
    if(button.type!=='button')throw Error('Unexpected control');
    button.click();
    // This is a request only. Later exact API readback proves an import.
    return 'requested';
  }
  chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
    if(spent||sender.id!==chrome.runtime.id||sender.tab||msg?.type!=='ordersChannelRefresh'||
       typeof msg.nonce!=='string'||!/^[0-9a-f]{32}$/.test(msg.nonce)||
       !Number.isSafeInteger(msg.expires)||msg.expires*1000<=Date.now()||
       msg.expires*1000>Date.now()+60000)return;
    spent=true;
    sync(msg.expires*1000).then(reply,()=>reply('unavailable'));
    return true;
  });
})();
