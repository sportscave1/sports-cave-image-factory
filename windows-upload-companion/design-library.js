/* Authenticated original Library bytes; no generation or public download links. */
(() => {
  'use strict';
  let busy=false;
  const blockSize=4194304,maxBytes=512*1024*1024;
  const hex=buffer=>Array.from(new Uint8Array(buffer),b=>b.toString(16).padStart(2,'0')).join('');
  async function original(url,limit) {
    if(location.href!==url || location.origin!=='https://chatgpt.com' || location.pathname!=='/library')throw Error('Original Library page changed');
    const ids=new URL(url).searchParams.getAll('file_id');
    if(ids.length!==1)throw Error('Invalid saved Library identity');
    const [id]=ids;
    if(!/^libfile_[A-Za-z0-9_-]{8,200}$/.test(id||''))throw Error('Invalid saved Library identity');
    const path='/api/library/files/'+id+'/content';
    const response=await fetch(path,{credentials:'same-origin',signal:AbortSignal.timeout(120000)});
    if(response.status===401 || response.status===403)throw Error('Library access denied');
    const actual=new URL(response.url);
    if(response.redirected || actual.origin!==location.origin || actual.pathname!==path || actual.search)
      throw Error('Original Library redirect unavailable');
    if(!response.ok || /^text\/html\b/i.test(response.headers?.get('content-type')||''))throw Error('Original Library bytes unavailable');
    const chunks=[],reader=response.body.getReader();let size=0;
    for(;;){const {value,done}=await reader.read();if(done)break;size+=value.length;
      if(size>limit){await reader.cancel();throw Error('Original Library file exceeds its bound');}chunks.push(value);}
    if(!size)throw Error('Original Library file is empty');
    return new Blob(chunks);
  }
  // Library renders the saved JSON document in a named, read-only editor.
  // Never consume a chat response, editable composer or a partial code view.
  function savedJson(m,limit) {
    if(m.type!=='project:design-library-json' || !/^[a-f0-9-]{36}$/.test(m.output||'') ||
       !/^[^\\/\r\n]+\.upload\.json$/.test(m.name))return;
    const editors=[...document.querySelectorAll('section [role="textbox"][aria-label$=".upload.json"]')]
      .filter(e=>e.getClientRects().length);
    if(!editors.length)return;
    const [editor]=editors;
    if(editors.length!==1 || editor.getAttribute('aria-label')!==m.name ||
       editor.getAttribute('aria-readonly')!=='true' || editor.getAttribute('contenteditable')!=='false' ||
       editor.isContentEditable)throw Error('Library JSON identity does not match');
    const text=editor.innerText;
    if(!text.trim())return null;
    const body=new Blob([text]);
    if(body.size>limit)throw Error('Original Library file exceeds its bound');
    let value;
    try{value=JSON.parse(text);}catch{throw Error('Library JSON document incomplete');}
    if(value?.morning_design_job_id!==m.output || value.upload_intent!=='new_product' ||
       value.existing_shopify_product_id || value.review_edit_job_id)
      throw Error('Library JSON does not match the original job');
    return body;
  }
  async function readOriginal(m,limit) {
    // The tab's load event precedes the private Library editor. Read the
    // identified viewer first. Do not require an undocumented content route
    // for a document that is already open and readable in this account.
    if(typeof document!=='undefined' && m.viewerFirst && m.type==='project:design-library-json' && m.output && m.name) {
      const target=new URL(m.url);
      if(target.origin!=='https://chatgpt.com' || target.pathname!=='/library' ||
         target.searchParams.getAll('file_id').length!==1 ||
         !/^libfile_[A-Za-z0-9_-]{8,200}$/.test(target.searchParams.get('file_id')||''))
        throw Error('Invalid saved Library identity');
      const deadline=Date.now()+45000;
      let partial=false;
      do {
        if(location.href!==m.url)throw Error('Original Library page changed');
        try {
          const saved=savedJson(m,limit);
          if(saved)return saved;
        } catch(error) {
          if(error.message!=='Library JSON document incomplete')throw error;
          partial=true;
        }
        await new Promise(resolve=>setTimeout(resolve,300));
      } while(Date.now()<deadline);
      if(partial)throw Error('Library JSON document incomplete');
    }
    if(m.viewerFirst && m.type==='project:design-library-psd' && typeof document!=='undefined') {
      const target=new URL(m.url);
      if(target.origin!=='https://chatgpt.com' || target.pathname!=='/library' ||
         target.searchParams.getAll('file_id').length!==1 ||
         !/^libfile_[A-Za-z0-9_-]{8,200}$/.test(target.searchParams.get('file_id')||'') ||
         !/^[^\\/\r\n]+\.psd$/.test(m.name))throw Error('Invalid saved Library identity');
      const visible=await viewerOriginal(m,limit,45000);
      if(visible)return visible;
    }
    try{
      const body=await original(m.url,limit);
      if(m.type==='project:design-library-json' && m.output) {
        try{JSON.parse(await body.text());}catch{throw Error('Original Library bytes unavailable');}
      }
      return body;
    }
    catch(error) {
      if(!m.name || typeof document==='undefined' || !/bytes unavailable|failed to fetch|file is empty/i.test(error.message))throw error;
      return await viewerOriginal(m,limit,10000) || Promise.reject(error);
    }
  }
  async function viewerOriginal(m,limit,wait) {
      // Use only the exact Library viewer opened by this job, never a preview.
      const deadline=Date.now()+wait;
      do {
        if(location.href!==m.url)throw Error('Original Library page changed');
        const saved=savedJson(m,limit);
        if(saved)return saved;
        if(saved===null){await new Promise(resolve=>setTimeout(resolve,250));continue;}
        const visible=b=>!b.disabled && b.getClientRects().length;
        const controls=[...document.querySelectorAll('button[aria-label="Download"]')].filter(visible);
        const names=[...document.querySelectorAll('h2,[role="textbox"][aria-label]')].filter(visible).map(n=>n.getAttribute('aria-label')||n.textContent.trim());
        if(controls.length===1 && names.includes(m.name)) {
          // On the paired Photoshop desktop let Edge complete its normal
          // download. An attachment response may never create a blob anchor.
          if(m.nativeDownload && m.type==='project:design-library-psd') {
            const started=Date.now();
            controls[0].click();
            return {downloadStarted:started};
          }
          return new Promise((resolve,reject)=>{
            const done=()=>{clearTimeout(timer);document.removeEventListener('click',capture,true);document.dispatchEvent(new CustomEvent('sc-design-original'));};
            const timer=setTimeout(()=>{done();reject(Error('Library download unavailable'));},m.name.endsWith('.psd')?180000:45000);
            function capture(event) {
              const a=event.target.closest?.('a[download]');
              if(location.href!==m.url || a?.download!==m.name || !a.href.startsWith('blob:https://chatgpt.com/'))return;
              done();
              const request=fetch(a.href);
              event.preventDefault();
              request.then(r=>r.blob()).then(blob=>{
                if(!blob.size || blob.size>limit)throw Error('Original Library file exceeds its bound');
                resolve(blob);
              }).catch(reject);
            }
            document.addEventListener('click',capture,true);
            document.dispatchEvent(new CustomEvent('sc-design-original',{detail:m.name}));
            try{controls[0].click();}catch(e){done();reject(e);}
          });
        }
        await new Promise(resolve=>setTimeout(resolve,250));
      } while(Date.now()<deadline);
  }
  async function transfer(m) {
    const blob=await readOriginal(m,maxBytes);
    if(blob?.downloadStarted)return blob;
    const head=new Uint8Array(await blob.slice(0,6).arrayBuffer());
    if(String.fromCharCode(...head)!=='8BPS\x00\x01')throw Error('Library original is not a PSD');
    const hashes=[];
    for(let offset=0;offset<blob.size;offset+=blockSize)hashes.push(new Uint8Array(await crypto.subtle.digest('SHA-256',await blob.slice(offset,offset+blockSize).arrayBuffer())));
    const combined=new Uint8Array(hashes.length*32);hashes.forEach((h,i)=>combined.set(h,i*32));
    const descriptor={name:m.name,size:blob.size,content_hash:hex(await crypto.subtle.digest('SHA-256',combined))};
    const request=async(action,extra={})=>{
      const result=await chrome.runtime.sendMessage({type:'design:transfer',nonce:m.nonce,action,...extra});
      if(!result || result.error)throw Error(result?.error||'Companion transfer unavailable');return result;
    };
    let result=await request('start',{payload:descriptor}),restarts=0;
    while(result.state!=='complete') {
      const offset=result.offset;
      if(!Number.isSafeInteger(offset) || offset<0 || offset>=blob.size)throw Error('Invalid acknowledged original offset');
      const bytes=new Uint8Array(await blob.slice(offset,offset+blockSize).arrayBuffer());
      let binary='';for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
      try{result=await request('chunk',{data:btoa(binary),offset,final:offset+bytes.length===blob.size});}
      catch(error) {
        if(/access denied|conflict|differs|invalid/i.test(error.message))throw error;
        try{result=await request('status');}
        catch{if(++restarts>1)throw Error('Original transfer interrupted; saved bytes preserved');result=await request('start',{payload:descriptor});}
        if(result.offset===offset && ++restarts>2)throw Error('Original transfer stalled; saved bytes preserved');
      }
    }
    return {complete:true};
  }
  chrome.runtime.onMessage.addListener((m,sender,reply)=>{
    if(sender.id!==chrome.runtime.id || !['project:design-library-json','project:design-library-psd','project:design-library-png'].includes(m?.type))return;
    if(busy){reply({error:'Original Library transfer already running'});return;}
    busy=true;
    (async()=>{
      if(m.type==='project:design-library-json')return {json:JSON.parse(await (await readOriginal(m,32768)).text())};
      if(m.type==='project:design-library-png') {
        if(!/^[a-f0-9-]{36}\.(plate|mask)\.png$/.test(m.name))throw Error('Invalid protected filename');
        const bytes=new Uint8Array(await (await readOriginal(m,24*1024*1024)).arrayBuffer());
        let binary='';
        for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
        return {data:btoa(binary)};
      }
      if(!/^[a-f0-9-]{36}$/.test(m.nonce||'') || typeof m.name!=='string' || !m.name.endsWith('.psd'))throw Error('Invalid original PSD transfer');
      return transfer(m);
    })().then(reply,e=>reply({error:String(e.message).slice(0,300)})).finally(()=>{busy=false;});return true;
  });
})();
