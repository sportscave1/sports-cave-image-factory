/* Read only the final named originals from this server-bound design chat. */
(() => {
  'use strict';
  chrome.runtime.onMessage.addListener((m,sender,reply)=>{
    if(sender.id!==chrome.runtime.id || m?.type!=='project:design-artifacts')return;
    if(m.chat!==location.href || !/^https:\/\/chatgpt\.com\/g\/g-p-6a1e449948e881919c1e345006d63654(?:-[a-z0-9-]+)?\/c\/[a-f0-9-]{36}$/.test(m.chat) ||
      !/^[a-f0-9-]{36}$/.test(m.output||''))return;
    if(document.querySelector('[data-testid="stop-button"],button[aria-label="Stop"],button[aria-label="Stop generating"],button[aria-label="Stop streaming"]')){reply({waiting:true});return;}
    if(!document.body.textContent.includes(m.output)){reply({waiting:true});return;}
    const rows=new Map();
    const responses=[...document.querySelectorAll('[data-message-author-role="assistant"],h4[data-conversation-role="assistant"]')]
      .filter(n=>!n.matches('h4') || !n.closest('[data-message-author-role]'))
      .map(n=>n.matches('h4')?n.nextElementSibling:n).filter(Boolean);
    for(const response of responses)for(const table of response.querySelectorAll('table'))for(const row of table.querySelectorAll('tr')) {
      const cells=row.querySelectorAll('td');if(cells.length!==2)continue;
      const name=cells[0].textContent.trim();if(!name.endsWith('.psd') && !name.endsWith('.upload.json'))continue;
      const links=cells[1].querySelectorAll('a[href]');if(links.length!==1)continue;
      const url=new URL(links[0].href,location.origin);
      if(url.origin!=='https://chatgpt.com' || url.pathname!=='/library' || !/^libfile_[A-Za-z0-9_-]{8,200}$/.test(url.searchParams.get('file_id')||''))continue;
      const old=rows.get(name);if(old && old.url!==url.href){reply({ambiguous:true});return;}
      rows.set(name,{name,url:url.href});
    }
    const psds=[...rows.values()].filter(r=>r.name.endsWith('.psd'));
    if(psds.length!==1){reply({waiting:true});return;}
    const psd=psds[0],json=rows.get(psd.name.slice(0,-4)+'.upload.json');
    reply(json?{psd,json}:{waiting:true});
  });
})();
