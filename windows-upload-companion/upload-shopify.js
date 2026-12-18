'use strict';
// File transport only. ChatGPT remains the Shopify uploader and publisher.
const shopifyRoles=['black-frame','man-cave','office','living-room','size-guide','oak-frame','white-frame','unframed'];
const shopifyRecoveryKey=id=>'uploadShopifyRecovery:'+id;
async function savedShopifyFiles(job,stage) {
  const token=await staffRead(staffDeviceKey);
  if(!token)throw Error('Pair this Companion before reading saved files.');
  const read=async role=>{
    const response=await fetch(osOrigin+'/api/staff-product-uploads/shopify-file',{
      method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
      credentials:'omit',signal:AbortSignal.timeout(90000),body:JSON.stringify({id:job,stage,...(role?{role}:{})})});
    const value=await response.json();
    if(!response.ok)throw Error(value.error||'Could not read a saved Shopify attachment.');
    return value;
  };
  const keepAlive=setInterval(()=>{void chrome.storage.local.get(staffDeviceKey).catch(()=>{});},20000);
  try{
  const manifest=(await read()).files;
  if(!Array.isArray(manifest)||manifest.length!==8||manifest.some((item,index)=>item.role!==shopifyRoles[index])||
    new Set(manifest.map(item=>item.name)).size!==8||manifest.reduce((n,item)=>n+item.size,0)>32*1024*1024)
    throw Error('The saved eight-image manifest changed.');
  const files=[];
  for(const item of manifest){
    if(staffStops.has(job))throw Error('This upload was stopped.');
    const file=await read(item.role);
    if(file.name!==item.name||file.size!==item.size||!await verifiedReference(file))
      throw Error('A saved Shopify attachment failed its byte verification.');
    files.push(file);
  }
  return files;
  }finally{clearInterval(keepAlive);}
}
async function shopifyRecoveryPermit(job){
  const key=shopifyRecoveryKey(job.shopifyRecovery),record=(await chrome.storage.local.get(key))[key];
  if(!record||record.job!==job.staffJob||record.state!=='opening'||staffStops.has(job.staffJob))return false;
  await chrome.storage.local.set({[key]:{...record,state:'sending'}});
  return true;
}
async function shopifyRecoveryProgress(local,progress){
  if(!local?.shopifyResume)return progress;
  const state=await companionMessage(local.chatTab,{type:'project:room-state',marker:local.shopifyMarker,
    anchor:local.shopifyAnchor,chatUrl:local.chatUrl},{frameId:0}).catch(()=>null);
  // The old blocked assistant response remains visible until the new reply starts.
  return state?.owned&&state.responded?{...progress,shopifyStageSubmitted:state.sent===true}:undefined;
}
async function continueShopifyRecovery(job,local){
  const resume=job.shopify_resume;
  if(job.stage!==5||!resume||!suppliedReceipt.test(resume.id||'')||!uploadChat.test(resume.chat_url||'')||
      resume.marker!=='SC_UPLOAD_STAGE: '+resume.id||typeof resume.prompt!=='string'||
      !resume.prompt.startsWith(resume.marker+'\n')||resume.prompt.length>1048576)return;
  const key=shopifyRecoveryKey(resume.id),record=(await chrome.storage.local.get(key))[key];
  if(record&&['sending','submitted','uncertain','attention'].includes(record.state))return;
  if(local?.id===job.id&&local.shopifyResume===resume.id&&local.stopRequested)return;
  const token=await staffRead(staffDeviceKey);
  if(!token)return;
  const check=await fetch(osOrigin+'/api/staff-product-uploads/tick',{method:'POST',
    headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},credentials:'omit',
    signal:AbortSignal.timeout(10000),body:JSON.stringify({id:job.id,control:'cancel'})});
  if(!check.ok||(await check.json()).stop?.id===job.id)return;
  const tabs=await chrome.tabs.query({url:'https://chatgpt.com/*'});
  let tab=tabs.find(item=>item.url===resume.chat_url);
  if(!tab)tab=await chrome.tabs.create({url:resume.chat_url,active:true});
  const stage={index:3,id:resume.id,marker:resume.marker,anchor:resume.anchor,
    previousMarker:resume.previous_marker,previousMarkers:resume.previous_markers,
    previousComplete:'SC_UPLOAD_BLOCKED: SHOPIFY'};
  // Multiple tabs may share this URL. Prefer the one where the recovery
  // worker actually verified the image. An older tab can hold an unsent draft.
  if(resume.empty_finish && typeof groupSession!=='undefined'){
    const key='contactRoom:'+resume.room_incident+':tab';
    const saved=(await groupSession.get(key))[key];
    tab=tabs.find(t=>t.id===saved && t.url===resume.chat_url && !t.pendingUrl) || tab;
  }
  const ready=resume.empty_finish
    ? {ready:(await companionMessage(tab.id,{type:'project:empty-room',op:'check',
        marker:stage.previousMarker,anchor:stage.anchor,chatUrl:resume.chat_url},{frameId:0}).catch(()=>null))?.state==='bound'}
    : await companionMessage(tab.id,{type:'project:shopify-ready',stage,chatUrl:resume.chat_url},{frameId:0}).catch(()=>null);
  if(!ready?.ready){await staffDiagnostic('shopify-resume-refresh-existing-chat');return;}
  if(resume.empty_finish)stage.emptyFinish=true;
  if(ready.marker)stage.previousMarker=ready.marker;
  staffStops.delete(job.id); // Only this explicit server-approved recovery clears the old stop.
  const current={id:job.id,receipt:resume.id,chatTab:tab.id,chatUrl:resume.chat_url,
    shopifyResume:resume.id,shopifyMarker:resume.marker,shopifyAnchor:resume.anchor};
  await staffWrite(staffJobKey,current);
  await save(resume.id,'preparing');
  // Fetching saved bytes can retry; the Send reservation below cannot replay.
  const files=resume.text_only?undefined:await savedShopifyFiles(job.id,resume.id);
  if(staffStops.has(job.id))return;
  await chrome.storage.local.set({[key]:{job:job.id,state:'opening'}});
  await save(resume.id,'opening');
  const operation={tab:tab.id,staffJob:job.id,receipt:resume.id,chatUrl:resume.chat_url,
    shopifyRecovery:resume.id,sending:false};
  if(pending.has(resume.id))return;
  pending.set(resume.id,operation);
  const alive=setInterval(()=>{void chrome.storage.local.get(key).catch(()=>{});},20000);
  try{
    const result=await companionMessage(tab.id,{type:'project:send',id:resume.id,prompt:resume.prompt,
      continuation:true,chatUrl:resume.chat_url,stage,shopifyFiles:files,shopifyRecovery:true},{frameId:0});
    if(operation.cancelled||staffStops.has(job.id))return;
    const state=result?.sent&&operation.sending?'submitted':operation.sending?'uncertain':'attention';
    await chrome.storage.local.set({[key]:{job:job.id,state}});
    await save(resume.id,state==='attention'?'failed':state,result?.reason||'');
  }catch{
    if(!operation.cancelled&&!staffStops.has(job.id)){
      const state=operation.sending?'uncertain':'attention';
      await chrome.storage.local.set({[key]:{job:job.id,state}});
      await save(resume.id,state==='attention'?'failed':state,'Check the existing Shopify transfer chat.');
    }
  }finally{clearInterval(alive);pending.delete(resume.id);}
}
