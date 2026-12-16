/* Transfer originals from a server-bound design chat, without runtime networking. */
'use strict';
let designDeliveryRunning=false;
let designDeliveryCursor=0;
const designDeliverySessions=new Map();
const designChat=/^https:\/\/chatgpt\.com\/g\/g-p-6a1e449948e881919c1e345006d63654(?:-[a-z0-9-]+)?\/c\/[a-f0-9-]{36}$/;
async function designDeliveryCall(tab,message,ms=30000) {
  let timer;
  // A completed tab can precede document_idle. Retry only a missing receiver,
  // never a message whose transfer might already have started.
  async function send() {
    for(let i=0;;i++) {
      try{return await chrome.tabs.sendMessage(tab,message);}
      catch(error) {
        if(i>=12 || !/receiving end does not exist/i.test(error.message))throw error;
        await new Promise(resolve=>setTimeout(resolve,400));
      }
    }
  }
  try{return await Promise.race([send(),new Promise((_,reject)=>{
    timer=setTimeout(()=>reject(Error('Original transfer timed out; saved bytes are retained')),ms);
  })]);}finally{clearTimeout(timer);}
}
function designLibraryUrl(value) {
  try {
    const u=new URL(value);
    if(u.searchParams.getAll('file_id').length!==1 || u.searchParams.getAll('account_id').length>1 ||
      u.origin!=='https://chatgpt.com' || u.pathname!=='/library' || u.username || u.password || u.hash ||
      !/^libfile_[A-Za-z0-9_-]{8,200}$/.test(u.searchParams.get('file_id')||'') ||
      [...u.searchParams.keys()].some(k=>!['file_id','utm_source','account_id'].includes(k)) ||
      (u.searchParams.has('account_id') && u.searchParams.get('account_id')!=='personal'))return '';
    return 'https://chatgpt.com/library?file_id='+encodeURIComponent(u.searchParams.get('file_id'));
  }catch{return '';}
}
async function designDeliveryRequest(job,action,payload,extra={}) {
  const response=await fetch(osOrigin+'/api/morning-designs/delivery/'+action,{
    method:'POST',credentials:'omit',headers:{Authorization:'Bearer '+job.capability,
      ...(action==='chunk'?{}:{'Content-Type':'application/json'}),...extra},
    body:action==='chunk'?payload:JSON.stringify(payload||{}),signal:AbortSignal.timeout(120000)});
  const value=await response.json().catch(()=>({error:'Design delivery response unavailable'}));
  if(response.status===401 || response.status===403)throw Error('Delivery access denied');
  if(!response.ok)throw Error(String(value.error||'Design delivery HTTP '+response.status).slice(0,300));
  return value;
}
async function designDeliveryMessage(m,sender) {
  const session=designDeliverySessions.get(m.nonce);
  if(!session || sender.frameId!==0 || sender.tab?.id!==session.tab || sender.url!==session.url ||
      !['start','chunk','status'].includes(m.action))throw Error('Unbound original-file transfer');
  if(m.action==='start') {
    if(m.payload?.name!==session.name || !Number.isSafeInteger(m.payload?.size) ||
      m.payload.size<26 || m.payload.size>512*1024*1024 || !/^[a-f0-9]{64}$/.test(m.payload?.content_hash||''))
      throw Error('Invalid original PSD descriptor');
    session.descriptor=m.payload;
    return designDeliveryRequest(session.job,'start',m.payload);
  }
  if(m.action==='status')return designDeliveryRequest(session.job,'status');
  if(!session.descriptor || typeof m.data!=='string' || m.data.length>5592410 ||
    !Number.isSafeInteger(m.offset) || m.offset<0 || typeof m.final!=='boolean')throw Error('Invalid original PSD chunk');
  const binary=atob(m.data);
  if(!binary.length || binary.length>4194304)throw Error('Original chunk exceeds its bound');
  const bytes=Uint8Array.from(binary,c=>c.charCodeAt(0));
  return designDeliveryRequest(session.job,'chunk',bytes,{'X-Upload-Offset':String(m.offset),'X-Upload-Final':String(m.final)});
}
chrome.runtime.onMessage.addListener((m,sender,reply)=>{
  if(sender.id!==chrome.runtime.id || m?.type!=='design:transfer')return;
  designDeliveryMessage(m,sender).then(reply,e=>reply({error:e.message}));return true;
});
async function designDeliveryTab(url) {
  const tab=await chrome.tabs.create({url,active:false});
  try {
    for(let attempt=0;attempt<60;attempt++) {
      const current=await chrome.tabs.get(tab.id);
      if(current.url && current.url!=='about:blank' && current.url!==url)throw Error('Original Library destination changed');
      if(current.status==='complete' && current.url===url)return current;
      await new Promise(resolve=>setTimeout(resolve,500));
    }
    throw Error('Original Library page did not finish loading');
  }catch(e){await chrome.tabs.remove(tab.id).catch(()=>{});throw e;}
}
async function designDeliveryTick(jobs) {
  if(designDeliveryRunning || !Array.isArray(jobs) || !jobs.length)return;
  if(jobs.length>12)return;
  const job=jobs[designDeliveryCursor++%jobs.length];
  if(!queueId.test(job.id||'') || !queueId.test(job.output||'') || !designChat.test(job.chat||'') ||
      !/^[A-Za-z0-9_-]+\.[a-f0-9]{64}$/.test(job.capability||''))return;
  const key='designDelivered:'+job.output;
  designDeliveryRunning=true;
  const temporary=[];
  const keepAlive=setInterval(()=>{void chrome.storage.local.get(key).catch(()=>{});},15000);
  let nonce,checkpoint='chat';
  try {
    if(await staffRead(key) || await staffRead('designRecoveryReport'))return;
    // A staged export survives a closed chat, a restarted browser and a lost
    // receipt response. The host accepts only a UUID, never a remote path.
    if(job.export_pair && !job.protected) {
      checkpoint='host';
      const port=chrome.runtime.connectNative(designSourceHost),call=protectedPort(port);
      try {
        const result=await call({action:'review_export',output:job.output,
          ...(job.stage===5 && job.fallback?.output===job.output ? {fallback:job.fallback} : {})});
        if(result.waiting) {
          if(job.stage===2)return; // Creative work is still in progress.
          checkpoint='sync';
          throw Error('Waiting for Dropbox sync');
        }
        if(result.failure) {
          if(['sync','identity','photoshop','photo_required','source_required'].includes(result.failure))checkpoint=result.failure;
          throw Error('Export verification pending');
        }
        checkpoint='identity';
        const {descriptor,review,inspection}=result;
        if(!inspection?.startsWith('verified|') || !descriptor?.name?.endsWith('.psd') ||
           !Number.isSafeInteger(descriptor.size) || descriptor.size<26 || descriptor.size>512*1024*1024 ||
           !/^[a-f0-9]{64}$/.test(descriptor.content_hash) || !/^[a-f0-9]{64}$/.test(review?.psd_sha256) ||
           review.morning_design_job_id!==job.output || review.upload_intent!=='new_product' ||
           review.existing_shopify_product_id)throw Error('Mismatched Review export');
        checkpoint='network';
        const verified=await transferNativePair(job,call,descriptor,review);
        await staffWrite(key,{...verified,inspection});
      } finally {port.disconnect();}
      return;
    }
    const tabs=await chrome.tabs.query({url:'https://chatgpt.com/*'});
    let tab=tabs.find(t=>t.url===job.chat);
    const sourceKey='designSource:'+job.output;
    if(!tab) {
      const saved=await staffRead(sourceKey);
      if(saved)tab=await chrome.tabs.get(saved).catch(()=>null);
      if(tab && tab.url!==job.chat)throw Error('Open the saved design chat after signing in to ChatGPT.');
    }
    const restoring=!tab || tab.status==='loading';
    if(!tab){tab=await chrome.tabs.create({url:job.chat,active:false});await staffWrite(sourceKey,tab.id);}
    let found;
    try{
      const deadline=Date.now()+(restoring?45000:0);
      do {
        found=await designDeliveryCall(tab.id,{type:'project:design-artifacts',chat:job.chat,output:job.output,protected:!!job.protected});
        if(!restoring || !found?.waiting || found.generating || found.ambiguous)break;
        await new Promise(r=>setTimeout(r,750));
      } while(Date.now()<deadline);
    }
    catch {
      // A completed, saved chat may still have pre-update content scripts.
      if(job.stage===5 && !await staffRead('designReloaded:106:'+job.output)) {
        await staffWrite('designReloaded:106:'+job.output,true);await chrome.tabs.reload(tab.id);
      }
      throw Error('Saved chat not accessible');
    }
    if(found?.generating)return;
    if(found?.ambiguous)throw Error('Ambiguous original files');
    if(job.protected) {
      if(!found?.mask || !found?.plate || !found?.json) {
        if(job.stage!==5)return;
        throw Error('Missing Library links');
      }
      const verified=await deliverProtected(job,found,temporary);
      await staffWrite(key,verified);
      return;
    }
    if(!found?.psd || !found?.json) {
      if(job.stage!==5)return;
      const asked='designLinksRequested:'+job.output;
      if(job.request_links && !await staffRead(asked)) {
        // Reserve before sending. Never replay an uncertain send on browser restart.
        await staffWrite(asked,true);
        await chrome.tabs.sendMessage(tab.id,{type:'project:design-links',chat:job.chat,output:job.output});
      }
      throw Error('Missing Library links');
    }
    const psdUrl=designLibraryUrl(found.psd.url),jsonUrl=designLibraryUrl(found.json.url);
    if(!psdUrl || !jsonUrl || !found.psd.name.endsWith('.psd') || found.json.name!==found.psd.name.slice(0,-4)+'.upload.json' || psdUrl===jsonUrl)
      throw Error('Invalid original pair');
    checkpoint='viewer';
    const jsonTab=await designDeliveryTab(jsonUrl);temporary.push(jsonTab.id);
    checkpoint='library_json';
    const value=await designDeliveryCall(jsonTab.id,{type:'project:design-library-json',url:jsonUrl,name:found.json.name,output:job.output,viewerFirst:true},240000);
    if(!value)throw Error('Library JSON reader did not respond');
    if(value?.error)throw Error(value.error);
    if(!value?.json || value.json.morning_design_job_id!==job.output || value.json.upload_intent!=='new_product' || value.json.existing_shopify_product_id)
      throw Error('Library JSON does not match the original queued design');
    checkpoint='viewer';
    const psdTab=await designDeliveryTab(psdUrl);temporary.push(psdTab.id);
    checkpoint='library_psd';
    nonce=crypto.randomUUID();
    designDeliverySessions.set(nonce,{job,tab:psdTab.id,url:psdUrl,name:found.psd.name});
    const nativeDownload=await reviewDownloadAvailable();
    const requested=Date.now();
    const uploaded=await designDeliveryCall(psdTab.id,{type:'project:design-library-psd',url:psdUrl,name:found.psd.name,nonce,viewerFirst:true,nativeDownload},15*60000);
    if(nativeDownload && uploaded?.downloadStarted) {
      const started=uploaded.downloadStarted;
      if(!Number.isSafeInteger(started) || started<requested || started>Date.now())throw Error('Invalid download time');
      checkpoint='download';
      const item=await reviewDownloadItem(found.psd.name,psdUrl,started);
      if((await chrome.tabs.get(psdTab.id)).url!==psdUrl)throw Error('Original Library destination changed');
      checkpoint='photoshop';
      const port=chrome.runtime.connectNative(designSourceHost),call=protectedPort(port);
      try {
        const result=await call({action:'review_download',name:found.psd.name,filename:item.filename,
          size:item.size,output:job.output,started});
        if(!result.inspection?.startsWith('verified|') || result.descriptor?.name!==found.psd.name ||
           result.descriptor.size!==item.size || !/^[a-f0-9]{64}$/.test(result.descriptor.content_hash))
          throw Error('Invalid Photoshop inspection');
        checkpoint='network';
        const verified=await transferNativePair(job,call,result.descriptor,value.json);
        await staffWrite(key,{...verified,inspection:result.inspection});
      } finally {port.disconnect();}
      return;
    }
    if(uploaded?.error)throw Error(uploaded.error);
    if(!uploaded?.complete)throw Error('Original PSD transfer is not complete');
    checkpoint='receipt';
    const receipt=await designDeliveryRequest(job,'receipt',value.json);
    if(receipt.state!=='complete' || !receipt.metadata?.id || !receipt.metadata?.rev || !receipt.receipt?.id || !receipt.receipt?.rev)
      throw Error('Saved design delivery receipts are unavailable');
    await staffWrite(key,{file_id:receipt.metadata.id,revision:receipt.metadata.rev,receipt_id:receipt.receipt.id,time:Date.now()});
  } catch(e) {
    const message=String(e.message).slice(0,300);
    const code=/access denied|permission|unauthori[sz]ed|forbidden/i.test(message)?'permission':
      /ambiguous/i.test(message)?'ambiguous':
      /does not match|invalid original pair/i.test(message)?'identity':
      /differs|different transfer|conflict|not a PSD|exceeds|invalid|second file|not valid JSON/i.test(message)?'conflict':
      /missing Library links/i.test(message)?'links':
      /chat|signing in|destination changed/i.test(message)?'chat':
      /receipts/i.test(message)?'receipt':designDeliverySessions.get(nonce)?.descriptor?'network':checkpoint;
    await staffWrite('designRecoveryReport',{id:job.id,output:job.output,revision:job.revision||0,code});
    await staffWrite('designDeliveryError:'+job.output,{message,time:Date.now()});
    // In split mode the Design queue tab is the operator's diagnostic view.
    // Never show private URLs, capabilities or arbitrary response bodies.
    if(typeof document!=='undefined' && document.getElementById('state')) {
      const line=document.getElementById('design-last-error') || document.createElement('p');
      line.id='design-last-error';
      const reason=/^(Library JSON (reader did not respond|document incomplete|identity does not match)|Original Library (page changed|redirect unavailable|bytes unavailable|file is empty)|Library download unavailable|Library access denied|Original transfer timed out; saved bytes are retained)$/.test(message) ? message : code;
      line.textContent='Last delivery issue · '+new Date().toLocaleTimeString()+' · '+job.output.slice(0,8)+' · '+checkpoint+' · '+reason;
      document.body.append(line);
    }
  } finally {
    if(nonce)designDeliverySessions.delete(nonce);
    for(const id of temporary)await chrome.tabs.remove(id).catch(()=>{});
    clearInterval(keepAlive);designDeliveryRunning=false;
  }
}

const designSourceHost='au.com.sportscave.protected_design';
async function reviewDownloadAvailable() {
  if(!chrome.downloads?.search || !chrome.runtime.connectNative || !chrome.runtime.sendNativeMessage)return false;
  let timer;
  try {
    const response=await Promise.race([chrome.runtime.sendNativeMessage(designSourceHost,{action:'review_capabilities'}),
      new Promise(resolve=>{timer=setTimeout(()=>resolve(null),8000);})]);
    return response?.review_download===1;
  } catch {return false;} finally {clearTimeout(timer);}
}

async function reviewDownloadItem(name,url,started) {
  while(Date.now()-started<240000) {
    const items=await chrome.downloads.search({startedAfter:new Date(started-1).toISOString(),limit:50});
    const matches=items.filter(item=>{
      const file=item.filename?.split(/[\\/]/).pop()||'';
      if(file!==name && file.replace(/ \(\d+\)(?=\.psd$)/,'')!==name)return false;
      if(!(Date.parse(item.startTime)>=started) || item.byExtensionId)return false;
      if(item.referrer && item.referrer!=='https://chatgpt.com/' && designLibraryUrl(item.referrer)!==url)return false;
      try {
        const source=new URL(item.url);
        return source.origin==='https://chatgpt.com' ||
          (source.protocol==='https:' && source.hostname.endsWith('.oaiusercontent.com') && !!item.referrer);
      } catch {return false;}
    });
    if(matches.length>1)throw Error('Ambiguous original downloads');
    const item=matches[0];
    if(item?.state==='interrupted')throw Error('Review download interrupted');
    if(item?.state==='complete' && item.exists && item.danger==='safe' &&
        Number.isSafeInteger(item.fileSize) && item.fileSize>=26 && item.fileSize<=512*1024*1024)
      return {filename:item.filename.split(/[\\/]/).pop(),size:item.fileSize};
    await new Promise(resolve=>setTimeout(resolve,1000));
  }
  throw Error('Review download incomplete');
}
let nextSourceProbe=0;
async function designSourceOffer() {
  if(Date.now()<nextSourceProbe || !chrome.runtime.sendNativeMessage ||
      chrome.runtime.getManifest().version!=='1.7.114')return null;
  let timer;
  try {
    const offer=await Promise.race([chrome.runtime.sendNativeMessage(designSourceHost,{action:'offer'}),
      new Promise(resolve=>{timer=setTimeout(()=>resolve(null),3000);})]);
    if(offer?.value?.version==='1.7.114' && /^[a-f0-9]{128}$/.test(offer.signature))return offer;
  } catch {} finally {clearTimeout(timer);}
  nextSourceProbe=Date.now()+60000;
  return null;
}

function protectedPort(port) {
  let current=null;
  port.onMessage.addListener(value=>current?.(value));
  port.onDisconnect.addListener(()=>current?.({error:'Protected host disconnected'}));
  return params=>new Promise((resolve,reject)=>{
    if(current)return reject(Error('Overlapping native requests'));
    const timer=setTimeout(()=>current?.({error:'Protected host timed out'}),180000);
    current=value=>{
      current=null;clearTimeout(timer);
      if(!value || value.error)reject(Error('Native protected original check failed'));
      else resolve(value);
    };
    try{port.postMessage(params);}catch{current({error:true});}
  });
}

async function deliverProtected(job,files,temporary) {
  if(!/^[a-f0-9]{64}$/.test(job.protected))throw Error('Invalid protected binding');
  const seen=new Set();
  async function original(role,suffix) {
    const entry=files[role],url=designLibraryUrl(entry.url);
    if(!url || seen.has(url) || entry.name!==job.output+'.'+suffix)throw Error('Invalid protected asset');
    seen.add(url);
    const tab=await designDeliveryTab(url);temporary.push(tab.id);
    const value=await designDeliveryCall(tab.id,{type:'project:design-library-'+(role==='json'?'json':'png'),
      url,name:entry.name,output:job.output},150000);
    if(!value || value.error)throw Error('Protected Library read failed');
    return value;
  }
  const {json}=await original('json','upload.json');
  if(json?.morning_design_job_id!==job.output || json.upload_intent!=='new_product')
    throw Error('Protected JSON does not match the original job');
  const port=chrome.runtime.connectNative(designSourceHost),call=protectedPort(port);
  const bound={output:job.output,binding:job.protected};
  try {
    for(const role of ['mask','plate']) {
      const {data}=await original(role,role+'.png');
      if(!data || data.length>33554432 || (await call({...bound,action:role,data})).accepted!==role)
        throw Error('Invalid original asset response');
    }
    const {descriptor,review}=await call({...bound,action:'assemble',metadata:json});
    if(!descriptor || !Number.isSafeInteger(descriptor.size) || descriptor.size<26 ||
       descriptor.size>512*1024*1024 || review?.morning_design_job_id!==job.output ||
       (review.review_status!==undefined && review.review_status!=='needs_attention'))throw Error('Invalid protected assembly');
    return await transferNativePair(job,call,descriptor,review);
  } finally {port.disconnect();}
}

async function transferNativePair(job,call,descriptor,review) {
    let result=await designDeliveryRequest(job,'start',descriptor);
    while(result.state!=='complete') {
      let pos=result.offset;
      if(!Number.isSafeInteger(pos) || pos<0 || pos>=descriptor.size)throw Error('Invalid protected offset');
      const bytes=new Uint8Array(Math.min(descriptor.size-pos,4194304));
      let used=0;
      while(used<bytes.length) {
        const raw=await call({action:'read',offset:pos+used});
        if(raw.offset!==pos+used || !raw.data)throw Error('Incomplete native read');
        const part=Uint8Array.from(atob(raw.data),c=>c.charCodeAt(0));
        if(!part.length || part.length>bytes.length-used)throw Error('Invalid native chunk');
        bytes.set(part,used);used+=part.length;
      }
      result=await designDeliveryRequest(job,'chunk',bytes,{'X-Upload-Offset':String(pos),
        'X-Upload-Final':String(pos+used===descriptor.size)});
      if(result.offset!==pos+used)throw Error('Protected upload stalled');
    }
    const receipt=await designDeliveryRequest(job,'receipt',review);
    const psd=receipt.metadata,sidecar=receipt.receipt;
    if(receipt.state!=='complete' || !psd?.id || !psd.rev || !sidecar?.id || !sidecar.rev ||
       psd.content_hash!==descriptor.content_hash || psd.size!==descriptor.size ||
       !psd.name?.endsWith('.psd') || sidecar.name!==psd.name.slice(0,-4)+'.upload.json')
      throw Error('Protected pair receipts unavailable');
    return {file_id:psd.id,revision:psd.rev,receipt_id:sidecar.id,receipt_revision:sidecar.rev,time:Date.now()};
}
