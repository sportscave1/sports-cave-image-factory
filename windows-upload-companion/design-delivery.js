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
    const tabs=await chrome.tabs.query({url:'https://chatgpt.com/*'});
    let tab=tabs.find(t=>t.url===job.chat);
    const sourceKey='designSource:'+job.output;
    if(!tab) {
      const saved=await staffRead(sourceKey);
      if(saved)tab=await chrome.tabs.get(saved).catch(()=>null);
      if(tab && tab.url!==job.chat)throw Error('Open the saved design chat after signing in to ChatGPT.');
    }
    if(!tab){tab=await chrome.tabs.create({url:job.chat,active:false});await staffWrite(sourceKey,tab.id);await new Promise(r=>setTimeout(r,1500));}
    let found;
    try{found=await chrome.tabs.sendMessage(tab.id,{type:'project:design-artifacts',chat:job.chat,output:job.output});}
    catch {
      // A completed, saved chat may still have pre-update content scripts.
      if(job.stage===5 && !await staffRead('designReloaded:106:'+job.output)) {
        await staffWrite('designReloaded:106:'+job.output,true);await chrome.tabs.reload(tab.id);
      }
      throw Error('Saved chat not accessible');
    }
    if(found?.generating)return;
    if(found?.ambiguous)throw Error('Ambiguous original files');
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
    const value=await designDeliveryCall(jsonTab.id,{type:'project:design-library-json',url:jsonUrl,name:found.json.name},150000);
    if(value?.error)throw Error(value.error);
    if(!value?.json || value.json.morning_design_job_id!==job.output || value.json.upload_intent!=='new_product' || value.json.existing_shopify_product_id)
      throw Error('Library JSON does not match the original queued design');
    checkpoint='viewer';
    const psdTab=await designDeliveryTab(psdUrl);temporary.push(psdTab.id);
    checkpoint='library_psd';
    nonce=crypto.randomUUID();
    designDeliverySessions.set(nonce,{job,tab:psdTab.id,url:psdUrl,name:found.psd.name});
    const uploaded=await designDeliveryCall(psdTab.id,{type:'project:design-library-psd',url:psdUrl,name:found.psd.name,nonce},15*60000);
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
  } finally {
    if(nonce)designDeliverySessions.delete(nonce);
    for(const id of temporary)await chrome.tabs.remove(id).catch(()=>{});
    clearInterval(keepAlive);designDeliveryRunning=false;
  }
}
