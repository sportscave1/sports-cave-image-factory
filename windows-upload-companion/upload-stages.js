'use strict';
// One durable controller per upload receipt. Existing designs/ads/legacy uploads
// never enter this protocol. Original bytes are retained for each room attachment.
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
  if (!record || record.job !== job.staffJob || record.index !== job.roomStage.index ||
      record.protocol.stages[record.index].id !== job.roomStage.id ||
      record.state !== 'opening' || staffStops.has(job.staffJob)) return false;
  await chrome.storage.local.set({[key]:{...record,state:'sending',time:Date.now()}});
  return true;
}
async function stageSent(job, sent) {
  if (!job.roomStage || job.cancelled) return;
  const key=uploadStagesKey(job.receipt), record=(await chrome.storage.local.get(key))[key];
  if (!record || record.index!==job.roomStage.index || staffStops.has(job.staffJob)) return;
  await chrome.storage.local.set({[key]:{...record,state:sent?'submitted':job.sending?'uncertain':'attention',
    time:Date.now()}});
}
async function observeUploadStage(local) {
  if (!local?.receipt || !local.chatTab || staffStops.has(local.id) || local.stopRequested) return null;
  const key=uploadStagesKey(local.receipt), record=(await chrome.storage.local.get(key))[key];
  if (!record || record.retired || record.job!==local.id) return null;
  const tab=await chrome.tabs.get(local.chatTab).catch(()=>null);
  if (!uploadChat.test(tab?.url||'') || (record.chatUrl && record.chatUrl!==tab.url)) return null;
  const stage=record.protocol.stages[record.index];
  const result=await companionMessage(local.chatTab,{type:'project:room-state',chatUrl:record.chatUrl,
    marker:stage.marker,complete:stage.complete,anchor:record.protocol.stages[0].marker},{frameId:0}).catch(()=>null);
  if (!result?.owned || result.chat_url!==tab.url || staffStops.has(local.id)) {
    return ['attention','uncertain','sending'].includes(record.state) && record.index<3 ?
      {id:stage.id,index:record.index,state:record.state,complete:false} : null;
  }
  const current=(await chrome.storage.local.get(key))[key];
  if (current?.index!==record.index || current.job!==local.id) return null;
  const settled=result.complete && !result.generating;
  const since=settled ? (record.completeSince||Date.now()) : null;
  await chrome.storage.local.set({[key]:{...current,chatUrl:tab.url,
    state:result.sent?'submitted':current.state,completeSince:since}});
  if(record.protocol.version===2&&record.index===3&&result.sent)
    return {id:stage.id,index:3,submitted:true};
  // Wait for the owned response to settle. V2 requires an actual returned image;
  // legacy V1 markers still follow their Dropbox saves.
  return settled && Date.now()-since>=1500 && record.index<3 ?
    {id:stage.id,index:record.index,complete:true,...(record.protocol.version===2?{image:result.image===true}:{})} : null;
}
async function continueUploadStages(local, status) {
  if (!local?.receipt || local.stopRequested || staffStops.has(local.id) || ![1,2].includes(status?.version) ||
      !Number.isInteger(status.index) || status.index<0 || status.index>3) return;
  const key=uploadStagesKey(local.receipt), record=(await chrome.storage.local.get(key))[key];
  if (!record || record.protocol?.version!==status.version || record.retired || record.job!==local.id ||
      !record.chatUrl || status.index===0) return;
  const advancing = record.state==='submitted' && status.index===record.index+1;
  const retry = record.state==='attention' && status.index===record.index && !record.retriedBeforeSend;
  if (!advancing && !retry) return;
  if (retry) {
    // A missing acknowledgement or a reserved Send must never be replayed.
    const failed = await staffRead(keyFor(record.protocol.stages[status.index].id));
    if (failed?.state!=='failed' || failed.reason!=='The restored draft could not be saved safely. It was left untouched.') return;
  }
  const fresh=await staffRead(staffJobKey);
  if (fresh?.id!==local.id || fresh.stopRequested || fresh.chatTab!==local.chatTab) return;
  const tab=await chrome.tabs.get(local.chatTab).catch(()=>null);
  if (tab?.url!==record.chatUrl || !uploadChat.test(tab.url)) return;
  // Recheck that the user has not added a turn or started another response since
  // the checkpoint. Never paste into somebody's draft or a different chat.
  const prior=record.protocol.stages[status.index-1];
  const observed=await companionMessage(local.chatTab,{type:'project:room-state',chatUrl:record.chatUrl,
    marker:prior.marker,complete:prior.complete,anchor:record.protocol.stages[0].marker},{frameId:0}).catch(()=>null);
  if (!observed?.owned || !observed.complete || observed.generating) return;
  const index=status.index, stage=record.protocol.stages[index];
  // Saved files are fetched before changing the stage journal. A transient read
  // can retry without replaying any image generation or uncertain Send.
  const shopifyFiles=record.protocol.version===1&&index===3&&stage.shopify_files?await savedShopifyFiles(local.id,stage.id):undefined;
  const roomStage={index,id:stage.id,marker:stage.marker,anchor:record.protocol.stages[0].marker,
    previousMarker:prior.marker,previousComplete:prior.complete};
  const operation={tab:local.chatTab,staffJob:local.id,receipt:local.receipt,reference:record.reference,
    roomStage,chatUrl:record.chatUrl,sending:false};
  if (pending.has(stage.id) || staffStops.has(local.id)) return;
  await chrome.storage.local.set({[key]:{...record,index,state:'opening',retriedBeforeSend:retry,completeSince:null,time:Date.now()}});
  pending.set(stage.id,operation);
  const keepAlive=setInterval(()=>{void chrome.storage.local.get(key).catch(()=>{});},20000);
  try {
    if (staffStops.has(local.id)) return;
    const result=await companionMessage(local.chatTab,{type:'project:send',id:stage.id,prompt:stage.prompt,
      continuation:true,chatUrl:record.chatUrl,stage:roomStage,
      reference:index<3?record.reference:undefined,shopifyFiles},{frameId:0});
    if(!operation.cancelled && !staffStops.has(local.id))
      await save(stage.id,result?.sent && operation.sending?'submitted':operation.sending?'uncertain':'failed',
        result?.sent?'':result?.reason||'Check this stage in the existing ChatGPT conversation.');
    await stageSent(operation,Boolean(result?.sent && operation.sending));
    if (!result?.sent) await staffDiagnostic('room-submission-needs-attention',{room:index});
  } catch {
    if(!operation.cancelled && !staffStops.has(local.id))
      await save(stage.id,operation.sending?'uncertain':'failed','Check this stage in the existing ChatGPT conversation.');
    await stageSent(operation,false);
    await staffDiagnostic('room-submission-needs-attention',{room:index});
  } finally { clearInterval(keepAlive); pending.delete(stage.id); }
}
async function retireUploadStages(local) {
  if(!local?.receipt)return;
  const key=uploadStagesKey(local.receipt),record=(await chrome.storage.local.get(key))[key];
  if(record?.job===local.id && !record.retired)
    await chrome.storage.local.set({[key]:{job:record.job,index:record.index,state:record.state,
      retired:true,time:Date.now()}});
}
