'use strict';
// Shared durable controller. Ads use their own project, receipt and queue identity.
const stageStopped = local => !local.adJob && staffStops.has(local.id);
const stageChat = local => local.adJob ? adChat : uploadChat;
const uploadStagesKey = receipt => 'uploadStages:' + receipt;
const uploadChat = /^https:\/\/chatgpt\.com\/g\/g-p-6a387a17627081918e1700ec2783a12b(?:-sc-mockups-uploads)?\/c\/[a-f0-9-]{36}$/;
function validUploadStages(protocol) {
  return [1,2].includes(protocol?.version) && Array.isArray(protocol.stages) && protocol.stages.length === 4 &&
    new Set(protocol.stages.map(stage=>stage.id)).size === 4 &&
    protocol.stages.every((stage,index)=>suppliedReceipt.test(stage.id||'') &&
      stage.role === ['man-cave','office','living-room','shopify'][index] &&
      stage.marker === 'SC_UPLOAD_STAGE: '+stage.id &&
      typeof stage.prompt === 'string' && stage.prompt.startsWith(stage.marker+'\n') &&
      stage.prompt.length <= 1048576 && (index === 3 ?
        (protocol.version===1 || (stage.text_only===true && !stage.shopify_files)) :
        (stage.complete === (protocol.version===2?'SC_ROOM_GENERATED: ':'SC_ROOM_SAVED: ')+stage.id && typeof stage.filename === 'string' &&
         stage.filename.endsWith('.webp') && !/[/\\]/.test(stage.filename)))) &&
    protocol.stages.reduce((total,stage)=>total+stage.prompt.length,0)<=1048576;
}
async function stagePermit(job) {
  if (!job.roomStage) return true;
  const key = uploadStagesKey(job.receipt);
  const record = (await chrome.storage.local.get(key))[key];
  if (!record || record.job !== (job.adJob || job.staffJob) || record.index !== job.roomStage.index ||
      record.protocol.stages[record.index].id !== job.roomStage.id ||
      record.state !== 'opening' || (!job.adJob && staffStops.has(job.staffJob))) return false;
  if(!job.adJob && record.protocol.version===2 && (record.index===0 || record.roomReceipt)){
    const tab=await chrome.tabs.get(job.tab).catch(()=>null);
    if(record.index===0) record.roomOrigin={tab:job.tab,window:tab?.windowId};
    else if(!sameRoomOrigin(record,job.tab,tab))return false;
  }
  await chrome.storage.local.set({[key]:{...record,state:'sending',time:Date.now()}});
  return true;
}
async function stageSent(job, sent) {
  if (!job.roomStage || job.cancelled) return;
  const key=uploadStagesKey(job.receipt), record=(await chrome.storage.local.get(key))[key];
  if (!record || record.index!==job.roomStage.index || (!job.adJob && staffStops.has(job.staffJob))) return;
  const state=sent?'submitted':job.sending?'uncertain':'attention';
  if(job.adJob && record.handoffs) {
    for(const note of Object.values(record.handoffs)) {
      if(note.stage===job.roomStage.id)note.state=state;
    }
  }
  await chrome.storage.local.set({[key]:{...record,state,
    time:Date.now()}});
}
const adDraftReason='The restored draft could not be saved safely. It was left untouched.';
function checkAdDraftLater(){
  // A new tick observes the server's current job and stop flag before any send.
  // The ordinary alarm remains the fallback across worker suspension.
  for(const delay of [5000,15000,30000,60000])
    setTimeout(()=>{if(!adTickRunning)void adQueueTick();},delay);
}
async function observeUploadStage(local) {
  if (!local?.receipt || !local.chatTab || stageStopped(local) || local.stopRequested) return null;
  const key=uploadStagesKey(local.receipt), record=(await chrome.storage.local.get(key))[key];
  if (!record || record.retired || record.job!==local.id) return null;
  const tab=await chrome.tabs.get(local.chatTab).catch(()=>null);
  if (!stageChat(local).test(tab?.url||'') || (record.chatUrl && record.chatUrl!==tab.url)) return null;
  const stage=record.protocol.stages[record.index];
  const result=await companionMessage(local.chatTab,{type:'project:room-state',chatUrl:record.chatUrl,
    detectRejection:true,marker:stage.marker,complete:stage.complete,anchor:record.protocol.stages[0].marker},{frameId:0}).catch(()=>null);
  if (!result?.owned || result.chat_url!==tab.url || stageStopped(local)) {
    if(local.adJob && record.state==='attention' && record.index>0){
      const failed=await staffRead(keyFor(stage.id));
      if(failed?.state==='failed' && failed.reason===adDraftReason)
        return {id:stage.id,index:record.index,state:'attention',complete:false,blocked:'draft_before_send',
          age:Math.max(0,Math.floor((Date.now()-(record.draftSince||record.time))/1000))};
      if(failed?.state==='failed') {
        const reason=failed.reason||'';
        const cause=/enabled Send button/.test(reason)?'send_disabled':
          /could not reserve/.test(reason)?'permit_declined':
          /attachment|attach the verified/.test(reason)?'attachment':
          /destination/.test(reason)?'destination':'before_permit';
        return {id:stage.id,index:record.index,state:'attention',complete:false,cause,
          prepared_check:!record.checkedIncident,inspected:Boolean(record.checkedIncident)};
      }
    }
    return ['attention','uncertain','sending'].includes(record.state) && (local.adJob || record.index<3) ?
      {id:stage.id,index:record.index,state:record.state,complete:false} : null;
  }
  const current=(await chrome.storage.local.get(key))[key];
  if (current?.index!==record.index || current.job!==local.id) return null;
  const unavailable=Boolean(local.adJob && record.index<3 && result.unavailable && !result.complete);
  const failure=!local.adJob && record.protocol.version===2 && record.index<3 && !result.image &&
    !result.complete && ['refusal','fault'].includes(result.roomFailure) ? result.roomFailure : null;
  if((failure || (!local.adJob && record.roomReceipt)) &&
     !sameRoomOrigin({...record,chatUrl:tab.url},local.chatTab,await chrome.tabs.get(local.chatTab).catch(()=>null)))return null;
  const settled=(result.complete || unavailable || failure) && !result.generating;
  const rejected=unavailable && result.providerRejected===true;
  const since=settled ? (Boolean(record.unavailable)===unavailable &&
    Boolean(record.providerRejected)===rejected && (record.roomFailure||null)===failure && record.completeSince || Date.now()) : null;
  await chrome.storage.local.set({[key]:{...current,chatUrl:tab.url,
    state:result.sent?'submitted':current.state,completeSince:since,unavailable,providerRejected:rejected,
    ...(!local.adJob?{roomFailure:failure}:{})}});
  if(failure && settled)
    return {id:stage.id,index:record.index,complete:false,image:false,
      ...(Date.now()-since>=1500?{failure,receipt:current.roomReceipt}:{settling:true})};
  if(record.protocol.version===2&&record.index===3&&result.sent)
    return {id:stage.id,index:3,submitted:true};
  if(unavailable && settled && Date.now()-since>=1500)
    return {id:stage.id,index:record.index,complete:false,image:Boolean(result.image),
      ...(result.providerRejected?{providerRejected:true}:{}),
      unavailable:true,reviewFailed:Boolean(result.image),reason:result.reason};
  // Wait for the owned response to settle. V2 requires an actual returned image;
  // legacy V1 markers still follow their Dropbox saves.
  return settled && Date.now()-since>=1500 && record.index<3 ?
    {id:stage.id,index:record.index,complete:true,...(record.protocol.version===2?{image:result.image===true}:{})} : null;
}
const placingRooms=new Set();
function sameRoomOrigin(record,id,tab){
  return Number.isInteger(record.roomOrigin?.window) && record.roomOrigin.tab===id &&
    tab?.id===id && tab.windowId===record.roomOrigin.window && !tab.pendingUrl && !tab.discarded &&
    uploadChat.test(record.chatUrl) && tab.url===record.chatUrl;
}
async function ownedRoomFailure(local,record,key){
  const stage=record.protocol.stages[record.index];
  const active=await staffRead(staffJobKey);
  if(active?.id!==local.id || active.stopRequested || active.receipt!==local.receipt ||
     active.chatTab!==local.chatTab || (active.chatUrl && active.chatUrl!==record.chatUrl) ||
     !sameRoomOrigin(record,local.chatTab,await chrome.tabs.get(local.chatTab).catch(()=>null)))return;
  const view=await companionMessage(local.chatTab,{type:'project:room-state',chatUrl:record.chatUrl,
    marker:stage.marker,complete:stage.complete,anchor:record.protocol.stages[0].marker},{frameId:0}).catch(()=>null);
  const current=await staffRead(key);
  if(view?.owned && view.sent && !view.generating && !view.complete && !view.image &&
     view.chat_url===record.chatUrl && view.roomFailure===record.roomFailure &&
     current?.job===local.id && current.index===record.index && current.state==='submitted' &&
     current.roomFailure===record.roomFailure && current.chatUrl===record.chatUrl &&
     !current.retired && !stageStopped(local) &&
     sameRoomOrigin(current,local.chatTab,await chrome.tabs.get(local.chatTab).catch(()=>null)))return current;
}
async function receiveProductRoom(local,record,key,ticket) {
  const stage=record.protocol.stages[record.index];
  if(record.protocol.version!==2 || record.index>=3 || ticket.job!==local.id || ticket.index!==record.index ||
     ticket.stage!==stage.id || ticket.filename!==stage.filename || ticket.role!==stage.role ||
     ticket.failure!==record.roomFailure || record.state!=='submitted' || placingRooms.has(ticket.nonce) ||
     record.roomReceipt?.ticket?.nonce===ticket.nonce)return;
  placingRooms.add(ticket.nonce);
  try {
    if(!await ownedRoomFailure(local,record,key))return;
    const result=await chrome.runtime.sendNativeMessage('au.com.sportscave.mockup_studio',{product_room:ticket});
    if(result?.type!=='product_room' || result.receipt?.ticket?.nonce!==ticket.nonce)return;
    const current=await ownedRoomFailure(local,record,key);
    if(current)
      await chrome.storage.local.set({[key]:{...current,roomReceipt:result.receipt}});
  } catch { await staffDiagnostic('room-native-review-required',{room:record.index}); }
  finally { placingRooms.delete(ticket.nonce); }
}
// Bounded display-only recovery. Never focus a window, navigate,
// reload, issue a permit or treat a wake as proof that an image was returned.
async function wakeRoomDisplay(local, record, key) {
  const stage=record.protocol.stages[record.index];
  const tabs=typeof groupTabs==='undefined' ? chrome.tabs : groupTabs;
  const prior=record.renderWake?.id===stage.id ? record.renderWake : null;
  if (local.shopifyResume || record.roomReceipt || record.roomFailure || record.plate ||
      (prior && (prior.count>=2 || Date.now()-prior.at<90000)) ||
      !Number.isFinite(record.time) || Date.now()-record.time<60000 || !chrome.windows?.get) return;
  const background=async()=>{
    const tab=await tabs.get(local.chatTab);
    if (!sameRoomOrigin(record,local.chatTab,tab) || tab.active!==false) return false;
    const win=await chrome.windows.get(tab.windowId);
    return win.focused===false && win.type==='normal' && win.state!=='minimized';
  };
  if (!await background()) return;
  const view=await companionMessage(local.chatTab,{type:'project:room-state',chatUrl:record.chatUrl,
    marker:stage.marker,complete:stage.complete,anchor:record.protocol.stages[0].marker,
    probeRender:{previous:record.protocol.stages[record.index-1]?.marker}},{frameId:0});
  if (view?.wakeChat!==true || view.generating || view.complete || view.roomFailure || view.image ||
      (view.chat_url && view.chat_url!==record.chatUrl)) return;
  const fresh=await staffRead(staffJobKey), current=await staffRead(key);
  if (fresh?.id!==local.id || fresh.stopRequested || fresh.shopifyResume || fresh.receipt!==local.receipt ||
      fresh.chatTab!==local.chatTab || (fresh.chatUrl && fresh.chatUrl!==record.chatUrl) ||
      current?.job!==local.id || current.retired || current.state!=='submitted' ||
      current.index!==record.index || current.time!==record.time || current.chatUrl!==record.chatUrl ||
      current.protocol?.stages[current.index]?.id!==stage.id || current.roomFailure || current.roomReceipt ||
      current.plate || current.renderWake?.at!==record.renderWake?.at ||
      current.roomOrigin?.tab!==record.roomOrigin.tab || current.roomOrigin?.window!==record.roomOrigin.window ||
      stageStopped(local)) return;
  await staffWrite(key,{...current,renderWake:{id:stage.id,at:Date.now(),count:(prior?.count||0)+1}});
  if (await background() && !stageStopped(local))
    await tabs.update(local.chatTab,{active:true,autoDiscardable:false});
}
async function continueUploadStages(local, status) {
  if (!local?.receipt || local.stopRequested || stageStopped(local) || ![1,2].includes(status?.version) ||
      !Number.isInteger(status.index) || status.index<0 || status.index>3) return;
  const key=uploadStagesKey(local.receipt), record=(await chrome.storage.local.get(key))[key];
  if (!record || record.protocol?.version!==status.version || record.retired || record.job!==local.id ||
      !record.chatUrl) return;
  if(!local.adJob && status.hold){
    if(status.room_ticket && status.index===record.index)await receiveProductRoom(local,record,key,status.room_ticket);
    return;
  }
  if (!local.adJob && status.version===2 && status.index<3 &&
      status.index===record.index && record.state==='submitted')
    return wakeRoomDisplay(local,record,key).catch(()=>staffDiagnostic('room-display-unavailable',{room:record.index}));
  if(status.index===0)return;
  const advancing = record.state==='submitted' && status.index===record.index+1;
  // A legacy Ads draft check counted a non-editable suggestion as user text.
  // For Ads keep observing until the exact predecessor and empty editor are
  // confirmed together. Never replay uncertain sends or unrelated errors.
  const draftChecked=local.adJob ? record.suggestionChecked : record.retriedBeforeSend;
  const retry = record.state==='attention' && status.index===record.index && (!draftChecked || Boolean(local.adJob));
  if (!advancing && !retry) return;
  const preparedCheck = Boolean(retry && local.adJob && status.version===2 && !record.checkedIncident &&
    !record.previousUnavailable && !record.providerRejected && !status.placed?.length &&
    /^[a-f0-9-]{36}$/.test(status.prepared_check||''));
  let retryReference=false;
  if (retry) {
    // A missing acknowledgement or a reserved Send must never be replayed.
    const failed = await staffRead(keyFor(record.protocol.stages[status.index].id));
    if (failed?.state!=='failed') return;
    // A verified attachment timeout happens before the prompt or Send permit.
    // Re-enter the normal composer once, with its empty-editor and SHA checks.
    retryReference=!local.adJob && status.version===2 && status.index<3 &&
      Boolean(record.reference) && !record.roomReceipt && !status.recovered?.length &&
      failed.reason==='ChatGPT could not attach the verified black-frame WebP. The prompt was not sent without its original.';
    if (preparedCheck && (failed.reason===adDraftReason || /refusal|moderation|policy|uncertain/i.test(failed.reason||'')))return;
    if (!preparedCheck && !retryReference && failed.reason!==adDraftReason) return;
    if (retryReference && Date.now()-record.time<30000) return;
  }
  const fresh=await staffRead(local.adJob ? adStorage : staffJobKey);
  if (fresh?.id!==local.id || fresh.stopRequested || (local.adJob ? fresh.tab : fresh.chatTab)!==local.chatTab) return;
  const tab=await chrome.tabs.get(local.chatTab).catch(()=>null);
  if (tab?.url!==record.chatUrl || !stageChat(local).test(tab.url)) return;
  if(retryReference && (!sameRoomOrigin(record,local.chatTab,tab) || fresh.receipt!==local.receipt))return;
  if(!local.adJob && (record.roomReceipt || status.recovered?.length) &&
     (!record.roomReceipt || !sameRoomOrigin(record,local.chatTab,tab)))return;
  // Recheck that the user has not added a turn or started another response since
  // the checkpoint. Never paste into somebody's draft or a different chat.
  const prior=record.protocol.stages[status.index-1];
  const observed=await companionMessage(local.chatTab,{type:'project:room-state',chatUrl:record.chatUrl,
    detectRejection:true,checkEditor:Boolean(local.adJob && retry),marker:prior.marker,complete:prior.complete,anchor:record.protocol.stages[0].marker},{frameId:0}).catch(()=>null);
  if(retryReference && (observed?.chat_url!==record.chatUrl || !observed.image || !observed.complete))return;
  if (preparedCheck && (observed?.preparedSupport!==true || observed?.chat_url!==record.chatUrl || !observed?.image || !observed?.complete ||
      fresh.receipt!==local.receipt || fresh.chat_url!==record.chatUrl || !observed.owned || tab.pendingUrl ||
      (fresh.windowId!=null && fresh.windowId!==tab.windowId)))return;
  if (local.adJob && retry && !preparedCheck && (observed?.editorClear!==true || observed.chat_url!==record.chatUrl)) return;
  const previousUnavailable=Boolean(local.adJob && (retry ? record.previousUnavailable : record.unavailable));
  const recoveredFailure=!local.adJob && status.recovered?.includes(prior.id) && observed?.roomFailure;
  if(recoveredFailure && (observed.chat_url!==record.chatUrl ||
      (status.index!==3 && recoveredFailure!=='fault')))return;
  if(!local.adJob && status.index===3 && status.recovered?.length &&
      !status.recovery_finish?.startsWith(record.protocol.stages[3].marker+'\n'))return;
  if (!observed?.owned || observed.generating ||
      !(previousUnavailable ? observed.unavailable && !observed.complete : recoveredFailure || observed.complete)) return;
  const index=status.index, stage=record.protocol.stages[index];
  // Carry the receipt on the next already-authorized turn. No additional
  // Send, attachment, retry, new conversation or change to the refusal.
  const handoffs={...record.handoffs};
  const notes=[];
  if(local.adJob && status.recovery) {
    if(status.recovery.url!==record.chatUrl || observed.chat_url!==record.chatUrl)return;
    for(const slot of new Set(status.placed)) {
      const file=status.recovery.files[slot];
      if(Number(slot)>=index || (handoffs[slot] && handoffs[slot].stage!==stage.id))continue;
      handoffs[slot]={stage:stage.id,chat:record.chatUrl.split('/').pop(),file,time:Date.now(),state:'pending'};
      notes.push('Image '+(Number(slot)+1)+' saved locally by Photoshop as '+file+'.');
    }
  }
  // Saved files are fetched before changing the stage journal. A transient read
  // can retry without replaying any image generation or uncertain Send.
  const shopifyFiles=record.protocol.version===1&&index===3&&stage.shopify_files?await savedShopifyFiles(local.id,stage.id):undefined;
  const roomStage={index,id:stage.id,marker:stage.marker,anchor:record.protocol.stages[0].marker,
    previousMarker:prior.marker,previousComplete:prior.complete,previousUnavailable,
    ...(recoveredFailure?{recoveredFailure}:{})};
  const operation={tab:local.chatTab,...(local.adJob ? {adJob:local.id,project:adProject} : {staffJob:local.id}),receipt:local.receipt,reference:record.reference,
    roomStage,chatUrl:record.chatUrl,sending:false};
  if (pending.has(stage.id) || stageStopped(local)) return;
  const latestRecord=await staffRead(key);
  if(!latestRecord || latestRecord.retired || latestRecord.job!==local.id || latestRecord.index!==record.index ||
      latestRecord.state!==record.state || latestRecord.time!==record.time || pending.has(stage.id))return;
  const draftSince=retry ? record.draftSince||record.time : null;
  if(preparedCheck && (latestRecord.checkedIncident || (await staffRead(keyFor(stage.id)))?.state!=='failed'))return;
  await chrome.storage.local.set({[key]:{...record,checkedIncident:preparedCheck?status.prepared_check:undefined,...(notes.length?{handoffs}:{}),index,draftSince,state:'opening',previousUnavailable,unavailable:false,providerRejected:false,retriedBeforeSend:retry,suggestionChecked:retry,completeSince:null,time:Date.now()}});
  pending.set(stage.id,operation);
  const keepAlive=setInterval(()=>{void chrome.storage.local.get(key).catch(()=>{});},20000);
  try {
    if (stageStopped(local)) return;
    let prompt=!local.adJob && index===3 && status.recovered?.length ? status.recovery_finish : stage.prompt;
    if(local.adJob && index===3 && status.placed?.length){
      // Refresh has a different CSV heading. Keep its template and leave the
      // verified Photoshop slots out of every export instruction.
      const placed=new Set(status.placed);
      const slots=[...placed].map(i=>Number(i)+1).join(', ');
      const remaining=['collector-hallway.jpg','architectural-wall.jpg','man-cave.jpg'].filter((_,i)=>!placed.has(String(i)));
      const files=[...remaining,'ad_copy.csv'].join(', ');
      prompt=prompt.replace(/Export the (?:approved|available) JPEGs and the three-row ad_copy\.csv\./,
        'The Companion already saved image slot(s) '+slots+' in Photoshop. Export only '+files+', including all three rows of ad_copy.csv. Never regenerate or attach locally saved images.')
        .replace(/Export each cover as [\s\S]*?(?=Exact column order:|EXACT CSV TEMPLATE — POPULATE ALL THREE ADS)/,
          remaining.length?'Export only these 1024 × 1024 sRGB JPEGs from the original successful slots: '+remaining.join(', ')+'\n\n':'')
        .replace(/Label JPEG links [^\n]+\n*/, '')
        .replace('Save the three JPEGs and populated ad_copy.csv','Save only '+files)
        .replace('Attach the same four files together','Attach only '+files)
        .replace('all three verified JPEGs and the verified CSV','all requested files ('+files+')');
    }
    if(notes.length) {
      const lines=prompt.split('\n');
      lines[1]+=' '+notes.join(' ')+' Prior rejection unchanged. Do not retry or attach those files.';
      prompt=lines.join('\n');
    }
    const result=await companionMessage(local.chatTab,{type:'project:send',id:stage.id,prompt,
      continuation:true,chatUrl:record.chatUrl,stage:roomStage,preparedCheck,
      reference:index<3?record.reference:undefined,shopifyFiles},{frameId:0});
    if(!operation.cancelled && !stageStopped(local))
      await save(stage.id,result?.sent && operation.sending?'submitted':operation.sending?'uncertain':'failed',
        result?.sent?'':result?.reason||'Check this stage in the existing ChatGPT conversation.');
    await stageSent(operation,Boolean(result?.sent && operation.sending));
    if(local.adJob && !operation.sending && result?.reason===adDraftReason && !retry)checkAdDraftLater();
    if (!result?.sent && !local.adJob) await staffDiagnostic('room-submission-needs-attention',{room:index});
  } catch {
    if(!operation.cancelled && !stageStopped(local))
      await save(stage.id,operation.sending?'uncertain':'failed','Check this stage in the existing ChatGPT conversation.');
    await stageSent(operation,false);
    if(!local.adJob)await staffDiagnostic('room-submission-needs-attention',{room:index});
  } finally { clearInterval(keepAlive); pending.delete(stage.id); }
}
async function retireUploadStages(local) {
  if(!local?.receipt)return;
  const key=uploadStagesKey(local.receipt),record=(await chrome.storage.local.get(key))[key];
  if(record?.job===local.id && !record.retired) {
    await chrome.storage.local.set({[key]:{job:record.job,index:record.index,state:record.state,
      ...(record.handoffs?{handoffs:record.handoffs}:{}),retired:true,time:Date.now()}});
    if (!local.adJob && local.chatTab && record.roomOrigin?.tab===local.chatTab && uploadChat.test(record.chatUrl)) {
      const tabs=typeof groupTabs==='undefined' ? chrome.tabs : groupTabs;
      const tab=await tabs.get(local.chatTab).catch(()=>null);
      if (tab?.url===record.chatUrl && !tab.pendingUrl && tabs.update)
        await tabs.update(local.chatTab,{autoDiscardable:true}).catch(()=>{});
    }
  }
}
