/* Read only the final named originals from this server-bound design chat. */
(() => {
  'use strict';
  chrome.runtime.onMessage.addListener((m,sender,reply)=>{
    if(sender.id!==chrome.runtime.id || m?.type!=='project:design-artifacts')return;
    if(m.chat!==location.href || !/^https:\/\/chatgpt\.com\/g\/g-p-6a1e449948e881919c1e345006d63654(?:-[a-z0-9-]+)?\/c\/[a-f0-9-]{36}$/.test(m.chat) ||
      !/^[a-f0-9-]{36}$/.test(m.output||''))return;
    if(document.querySelector('[data-testid="stop-button"],button[aria-label="Stop"],button[aria-label="Stop generating"],button[aria-label="Stop streaming"],button[aria-label="Stop response"]')){reply({waiting:true,generating:true});return;}
    if(!document.body.textContent.includes(m.output)){reply({waiting:true});return;}
    const rows=new Map();
    const responses=[...document.querySelectorAll('[data-message-author-role="assistant"],h4[data-conversation-role="assistant"]')]
      .filter(n=>!n.matches('h4') || !n.closest('[data-message-author-role]'))
      .map(n=>n.matches('h4')?n.nextElementSibling:n).filter(Boolean);
    // Only accept named private originals. Ignore unrelated links and user prompts.
    // Work can also surface named outputs outside the message body.
    const links=new Set(responses.flatMap(response=>[...response.querySelectorAll('a[href]')]));
    if(responses.some(response=>response.textContent.includes(m.output))) {
      for(const link of document.querySelectorAll('aside a[href], [aria-label="Outputs"] a[href]')) {
        if(!link.closest('[data-message-author-role="user"]'))links.add(link);
      }
    }
    for(const link of links) {
      const cells=link.closest('tr')?.querySelectorAll('td');
      const names=[link.textContent,link.getAttribute('download'),link.getAttribute('title'),
        link.getAttribute('aria-label'),...(cells?[...cells].map(c=>c.textContent):[])];
      const line=link.closest('li,p');
      if(line && line.querySelectorAll('a[href]').length===1)
        names.push(line.textContent.replace(link.textContent,'').trim().replace(/\s*[:–—-]\s*$/,''));
      const matches=[...new Set(names.map(n=>n?.trim()).filter(n=>n && (m.protected ?
        ['mask.png','plate.png','upload.json'].some(end=>n===m.output+'.'+end) :
        /^[^\\/\r\n]+(?:\.psd|\.upload\.json)$/.test(n))))];
      if(!matches.length)continue;
      let url;
      try{url=new URL(link.href,location.origin);}catch{continue;}
      if(url.origin!=='https://chatgpt.com' || url.pathname!=='/library' || !/^libfile_[A-Za-z0-9_-]{8,200}$/.test(url.searchParams.get('file_id')||''))continue;
      if(matches.length!==1){reply({ambiguous:true});return;}
      const name=matches[0],old=rows.get(name);
      if(old && old.url!==url.href){reply({ambiguous:true});return;}
      rows.set(name,{name,url:url.href});
    }
    if(m.protected) {
      const [mask,plate,json]=['mask.png','plate.png','upload.json'].map(end=>rows.get(m.output+'.'+end));
      reply(mask && plate && json ? {mask,plate,json} : {waiting:true});return;
    }
    const psds=[...rows.values()].filter(r=>r.name.endsWith('.psd'));
    if(psds.length>1 || rows.size>2){reply({ambiguous:true});return;}
    if(!psds.length){reply({waiting:true});return;}
    const psd=psds[0],json=rows.get(psd.name.slice(0,-4)+'.upload.json');
    reply(json?{psd,json}:rows.size===2?{ambiguous:true}:{waiting:true});
  });
})();
