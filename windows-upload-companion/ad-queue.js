'use strict';

const adProject = 'https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/project';
const adStorage = 'publishAdJob';
let adTickRunning = false;
let studioContact;
let adHeartbeatRunning = false;
let adFollowupTimer = null;
function followUpAdTransfer(outcome) {
  // One prompt-free fast check after progress, with the durable alarm as fallback.
  const delay={'download-started':1000,received:250,'cover-settling':1700,'library-opened':2500,'download-pending':3000}[outcome];
  if (!Number.isFinite(delay) || adFollowupTimer !== null) return;
  adFollowupTimer = setTimeout(() => {adFollowupTimer=null;return adQueueTick();}, delay);
}
function pendingAdDownload(job,started) {
  // One extra receipt check for a slow browser download. Never repeat the click.
  const age=Date.now()-Date.parse(started);
  if(job.preflight && age>=0 && age<3000)return 'download-pending';
}
const adChat = /^https:\/\/chatgpt\.com\/g\/g-p-6a6bd98cd6f081918788b544dcdecfc2(?:-[a-z0-9-]+)?\/c\/[a-f0-9-]{36}$/;
const adLibrary=/^https:\/\/chatgpt\.com\/library\?file_id=libfile_(?:[a-f0-9]+|[a-f0-9]{4}_f-[a-f0-9]{32}_[a-f0-9]{32})$/;

async function repairAd(job,tab,token,local) {
  const repair=job.repair;
  local={...local,chat_url:job.chat_url};
  await staffWrite(adStorage,{...local,repair});
  const message={job:job.id,repair:repair.id,chat:job.chat_url,names:repair.names,mode:repair.mode};
  const status=await companionMessage(tab.id,{type:'project:ad-repair-status',...message},{frameId:0}).catch(()=>null);
  if(!status && local.repairReload!==repair.id) {
    await staffWrite(adStorage,{...local,repair,repairReload:repair.id});
    await chrome.tabs.reload(tab.id);return;
  }
  if(status?.found)return;
  // Continue only our exact journalled, unclicked draft. Never reissue a Send
  // after a click or infer non-submission from virtualized/absent chat history.
  if(repair.state==='sending' && status?.staged) {
    await companionMessage(tab.id,{type:'project:ad-repair-send',...message,resume:true},{frameId:0});return;
  }
  if(!status?.ready || repair.state!=='ready')return;
  // The server's job lease serializes claims across tabs/restarts. A lost
  // response consumes the permit: reconcile the marker, never repeat Send.
  const response=await fetch(osOrigin+'/api/staff-product-uploads/ad-tick',{
    method:'POST',credentials:'omit',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
    body:JSON.stringify({id:job.id,repair_claim:repair.id}),signal:AbortSignal.timeout(25000)});
  if(!response.ok)return;
  const claimed=(await response.json()).job;
  if(!claimed?.repair_send || claimed.id!==job.id || claimed.chat_url!==job.chat_url || claimed.repair?.id!==repair.id)return;
  await staffWrite(adStorage,{...local,repair:claimed.repair});
  await companionMessage(tab.id,{type:'project:ad-repair-send',...message,names:claimed.repair.names,permit:true},{frameId:0});
}

const adFiles=['ad_copy.csv','collector-hallway.jpg','architectural-wall.jpg','man-cave.jpg'];
const nextAdFile=(job,deferred=[])=>adFiles.find(name=>job.missing?.includes(name) && !deferred.includes(name));
const repairDetail='Attachment download failed after three attempts; requesting automatic repair in the saved chat.';

async function failedAdDownload(job,local,tab,reason) {
  if(job.preflight) {
    const t=local.transfer;
    reason=t.name+': '+reason;
    if(t.library && !t.libraryTab && !t.restore) {
      await staffWrite(adStorage,{...local,transfer:{...t,restore:true},transferError:reason});
      return;
    }
  }
  const failures=(local.downloadFailures||0)+1;
  const failed=failures>=3;
  // Preserve readable originals before asking for repair. The server derives
  // repair names from missing file receipts, never from the browser's list.
  const deferred=[...(local.deferredDownloads||[])];
  if(failed)deferred.push(local.transfer.name);
  const more=failed && Boolean(nextAdFile(job,deferred));
  await staffWrite(adStorage,{...local,transfer:null,deferredDownloads:deferred,
    downloadFailures:more?0:failures,transferFailed:failed && !more,
    transferError:job.preflight ? reason : more ? 'Collecting remaining files before repairing '+deferred.join(', ') :
      failed ? repairDetail : reason+'. Refreshing the saved chat and retrying the same attachment.'});
  if(!failed)await chrome.tabs.reload(tab.id);
}

async function collectAd(job, token) {
  if(!adChat.test(job.chat_url||'') || !queueId.test(job.id) || !suppliedReceipt.test(job.receipt))return;
  let local=await staffRead(adStorage);
  if(local?.id!==job.id)local={id:job.id,receipt:job.receipt};
  const pinned=await staffRead('adOwner:'+job.receipt);
  if(pinned && (pinned.id!==job.id || local.tab!==pinned.tab || local.windowId!==pinned.windowId ||
      job.chat_url!==pinned.chat_url || !local.adRooms))return;
  let tab=local.tab ? await chrome.tabs.get(local.tab).catch(()=>null) : null;
  // Staged ads must never adopt a duplicate chat or open a replacement tab.
  if((local.staged || local.adRooms) && (!adTabMatches(local,tab) || job.chat_url!==local.chat_url))return;
  if(tab?.url!==job.chat_url) {
    tab=(await chrome.tabs.query({url:'https://chatgpt.com/*'})).find(item=>item.url===job.chat_url);
    if(!tab)tab=await chrome.tabs.create({url:job.chat_url,active:false});
    local={...local,tab:tab.id};await staffWrite(adStorage,local);return;
  }
  await chrome.tabs.update(tab.id,{autoDiscardable:false});
  if(job.repair && ['ready','sending'].includes(job.repair.state))return repairAd(job,tab,token,local);
  if(job.repair?.state==='submitted' && (local.repair?.id!==job.repair.id || local.repair?.state!=='submitted')) {
    local={...local,repair:job.repair,transfer:null,transferError:'',downloadFailures:0,transferFailed:false,deferredDownloads:[]};
    await staffWrite(adStorage,local);
  }
  if(job.resume_token && local.resume_token!==job.resume_token) {
    await chrome.tabs.reload(tab.id);
    await staffWrite(adStorage,{...local,resume_token:job.resume_token,transfer:null,transferError:'',downloadFailures:0,transferFailed:false,deferredDownloads:[]});return;
  }
  if(local.transferFailed)return;
  const name=nextAdFile(job,local.deferredDownloads);
  if(!name) {
    if(nextAdFile(job))await staffWrite(adStorage,{...local,transfer:null,transferFailed:true,transferError:repairDetail});
    return;
  }
  const maxBytes=(name.endsWith('.csv')?2:20)*1024*1024;
  let transfer=local.transfer;
  if(transfer?.name!==name)transfer=null;
  if(job.preflight && transfer && (transfer.chat!==job.chat_url || transfer.repair!==job.repair?.id ||
      (job.response_ids?.[name] && job.response_ids[name]!==transfer.response)))transfer=null;
  if(!transfer && job.preflight) {
    const saved=local.originals?.[name];
    if(saved?.job===job.id && saved.chat===job.chat_url && saved.repair===job.repair?.id &&
        adLibrary.test(saved.library) && (!job.response_ids?.[name] || job.response_ids[name]===saved.response)) {
      transfer={...saved,restore:true,started:new Date().toISOString()};
      local={...local,transfer};
      await staffWrite(adStorage,local);
    }
  }
  if(!transfer) {
    const started=new Date().toISOString();
    const result=await companionMessage(tab.id,{type:'project:ad-artifact',job:job.id,name,response:job.response_ids?.[name],recover:job.recover,strict:job.preflight,repair:job.repair?.id,chat:job.chat_url},{frameId:0});
    if(job.preflight && (result?.clicked || result?.restore) &&
        (result.chat!==job.chat_url || !/^[A-Za-z0-9_-]{1,160}$/.test(result.response||'') ||
        (job.response_ids?.[name] && job.response_ids[name]!==result.response)))throw Error(name+': Wrong conversation or response');
    if(!result?.clicked && !(job.preflight && result?.restore && adLibrary.test(result.library))) {
      const reason=result?.reason||'Waiting for downloadable attachments';
      if(job.preflight) {
        const waiting=local.waiting?.name===name && local.waiting.repair===job.repair?.id
          ? local.waiting : {name,repair:job.repair?.id,since:Date.now()};
        if(!/still generating/i.test(reason) && Date.now()-waiting.since>120000) {
          return failedAdDownload(job,{...local,waiting:null,transfer:{name}},tab,reason);
        }
        await staffWrite(adStorage,{...local,waiting,transfer:null,transferError:name+': '+reason});return;
      }
      await staffWrite(adStorage,{...local,transfer:null,transferError:reason});return;
    }
    transfer={name,started,chat:job.chat_url,repair:job.repair?.id,restore:!!result.restore,response:result.response,library:adLibrary.test(result.library||'')?result.library:undefined};
    if(job.preflight && transfer.library) {
      local={...local,originals:{...local.originals,[name]:{...transfer,job:job.id}}};
    }
    await staffWrite(adStorage,{...local,waiting:null,transfer,transferError:''});return 'download-started';
  }
  const downloads=await chrome.downloads.search({startedAfter:transfer.started,limit:30});
  // Cross-origin downloads may reduce the native referrer to the ChatGPT origin.
  // Require a unique named download after our recorded click in either case.
  const candidates=transfer.restore && !transfer.librarySent ? [] : downloads.filter(item=>[job.chat_url,'https://chatgpt.com/',...(transfer.libraryTab?[transfer.library]:[])].includes(item.referrer) &&
    item.filename.replaceAll('\\','/').split('/').pop().replace(/ \(\d+\)(?=\.[^.]+$)/,'')
      .replace(transfer.libraryTab?/\(\d{8}-\d{6}\)(?=\.[^.]+$)/:/$^/,'')===name);
  if(candidates.length!==1) {
    const status=await companionMessage(tab.id,{type:'project:ad-download-status',job:job.id,name,
      response:transfer.response,chat:job.chat_url},{frameId:0}).catch(()=>null);
    if((transfer.restore && !transfer.librarySent) || ((!job.preflight || !transfer.librarySent) && status?.error) || Date.now()-Date.parse(transfer.started)>120000) {
      if(adLibrary.test(transfer.library||'') && !transfer.librarySent) {
        if(job.preflight)transfer={...transfer,restore:true};
        // A Library viewer can load without a usable Download button.
        // Bound that wait so this branch also spends its retry budget.
        if(transfer.libraryTab && Date.now()-Date.parse(transfer.libraryOpenedAt||transfer.started)>120000) {
          await failedAdDownload(job,local,tab,'Library original did not become downloadable');return;
        }
        let original=transfer.libraryTab?await chrome.tabs.get(transfer.libraryTab).catch(()=>null):null;
        if(local.adRooms) {
          return failedAdDownload(job,local,tab,'Library viewer requires another tab; keep the original chat');
        }
        if(!original) {
          original=await chrome.tabs.create({url:transfer.library,active:false});
          await staffWrite(adStorage,{...local,transfer:{...transfer,libraryTab:original.id,libraryOpenedAt:new Date().toISOString()}});
          return job.preflight ? 'library-opened' : undefined;
        }
        if(job.preflight && original.status==='loading' && original.pendingUrl===transfer.library)
          return pendingAdDownload(job,transfer.libraryOpenedAt);
        if(original.url!==transfer.library){await failedAdDownload(job,local,tab,'Library original changed');return;}
        // Record before clicking: a fast native download can start before the
        // content-script reply. Recording after it loses that exact receipt.
        const libraryStarted=new Date().toISOString();
        const restored=await companionMessage(original.id,{type:'project:ad-library',job:job.id,name,url:transfer.library},{frameId:0}).catch(()=>null);
        if(restored?.data) {
          if(restored.data.length>Math.ceil(maxBytes/3)*4)throw Error('Ad file exceeds transfer limit');
          const bytes=Uint8Array.from(atob(restored.data),char=>char.charCodeAt(0));
          if(bytes.length>maxBytes)throw Error('Ad file exceeds transfer limit');
          return receiveAdFile(job,token,local,name,transfer.response,bytes);
        }
        if(restored?.clicked) {
          await staffWrite(adStorage,{...local,transfer:{...transfer,started:libraryStarted,librarySent:true}});return 'download-started';
        }
        return pendingAdDownload(job,transfer.libraryOpenedAt);
      }
      await failedAdDownload(job,local,tab,status?.error||'No browser download receipt');return;
    }
    return candidates.length===0 ? pendingAdDownload(job,transfer.started) : undefined;
  }
  const item=candidates[0];
  if(item.state==='interrupted'){await failedAdDownload(job,local,tab,'Attachment download interrupted');return;}
  if(item.state!=='complete') {
    if(Date.now()-Date.parse(transfer.started)>120000)await failedAdDownload(job,local,tab,'Attachment download did not finish');
    return pendingAdDownload(job,transfer.started);
  }
  const url=new URL(item.finalUrl||item.url);
  let data;
  if(url.protocol==='blob:' && url.origin==='https://chatgpt.com') {
    const result=transfer.librarySent
      ? await companionMessage(transfer.libraryTab,{type:'project:ad-library-blob',job:job.id,name,url:transfer.library,blob:url.href},{frameId:0})
      : await companionMessage(tab.id,{type:'project:ad-blob',job:job.id,name,response:transfer.response,recover:job.recover,strict:job.preflight,repair:job.repair?.id,chat:job.chat_url,url:url.href},{frameId:0});
    if(!result?.data) {
      await failedAdDownload(job,local,tab,result?.error||'Original download expired');return;
    }
    if(result.data.length>Math.ceil(maxBytes/3)*4)throw Error('Ad file exceeds transfer limit');
    data=Uint8Array.from(atob(result.data),char=>char.charCodeAt(0));
    if(data.length>maxBytes)throw Error('Ad file exceeds transfer limit');
  } else {
    if(url.protocol!=='https:' || url.username || url.password ||
      !(url.hostname==='chatgpt.com'||url.hostname.endsWith('.oaiusercontent.com'))){
      if(job.preflight)return failedAdDownload(job,local,tab,'Unapproved artifact download host');
      throw Error('Unapproved artifact download host');
    }
    const response=await fetch(url.href,{credentials:'include',signal:AbortSignal.timeout(25000)})
      .catch(error=>{if(!job.preflight)throw error;return {ok:false};});
    if(!response.ok){
      await failedAdDownload(job,local,tab,'Download link expired');
      return;
    }
    const finalURL=new URL(response.url||url.href);
    if(finalURL.protocol!=='https:' || !(finalURL.hostname==='chatgpt.com'||finalURL.hostname.endsWith('.oaiusercontent.com'))){
      if(job.preflight)return failedAdDownload(job,local,tab,'Unapproved artifact redirect');
      throw Error('Unapproved artifact redirect');
    }
    const reader=response.body.getReader(),chunks=[];let size=0;
    while(true){const {done,value}=await reader.read();if(done)break;size+=value.length;
      if(size>maxBytes){await reader.cancel();throw Error('Ad file exceeds transfer limit');}chunks.push(value);}
    data=new Uint8Array(size);let offset=0;for(const chunk of chunks){data.set(chunk,offset);offset+=chunk.length;}
  }
  return receiveAdFile(job,token,local,name,transfer.response,data);
}

async function receiveAdFile(job,token,local,name,responseId,data) {
  const query=new URLSearchParams({job:job.id,name,chat:job.chat_url,response:responseId});
  const response=await fetch(osOrigin+'/api/staff-product-uploads/ad-file?'+query,{
    method:'POST',credentials:'omit',headers:{Authorization:'Bearer '+token,'Content-Type':'application/octet-stream'},
    body:data,signal:AbortSignal.timeout(60000)});
  const receipt=await response.json();
  if(job.preflight && response.status===409 && !/busy|retry|cancel|changed/i.test(receipt.error||'')) {
    return failedAdDownload(job,local,{id:local.tab},receipt.error||'Invalid original');
  }
  if(!response.ok)throw Error(receipt.error||'Ad file receipt was not confirmed');
  if(receipt.received!==name)throw Error('Ad file receipt mismatch');
  await staffWrite(adStorage,{...local,transfer:null,transferError:'',downloadFailures:0,transferFailed:false});
  return 'received';
}

async function rememberAdTab(id, tab) {
  const job = await staffRead(adStorage);
  if (job?.id === id && !job.tab) await staffWrite(adStorage, {...job,tab:tab.id,windowId:tab.windowId});
}

function validAdStages(protocol,id) {
  const stages=protocol?.stages;
  return protocol?.version===2 && Array.isArray(stages) && stages.length===4 &&
    new Set(stages.map(stage=>stage.id)).size===4 &&
    stages.every((stage,index)=>suppliedReceipt.test(stage.id||'') &&
      typeof stage.prompt==='string' && stage.prompt.startsWith(stage.marker+'\n') &&
      (index<3 ? stage.marker==='SC_AD_STAGE: '+stage.id && stage.complete==='SC_AD_GENERATED: '+stage.id :
        stage.text_only===true && stage.marker==='Sports Cave automatic ad job '+id)) &&
    stages.reduce((n,stage)=>n+stage.prompt.length,0)<=1048576;
}
async function startAd(job) {
  const protocol=job.cover_stages;
  if (!queueId.test(job.id) || !suppliedReceipt.test(job.receipt) || job.project !== adProject ||
      (protocol ? !validAdStages(protocol,job.id) : typeof job.prompt !== 'string' || job.prompt.length > 1048576 ||
      !job.prompt.startsWith('Sports Cave automatic ad job ' + job.id + '\n'))) return;
  if (pending.has(job.receipt)) return;
  const previous = await staffRead(keyFor(job.receipt));
  const local = await staffRead(adStorage);
  if (local?.id !== job.id) await staffWrite(adStorage, {id:job.id, receipt:job.receipt, staged:Boolean(protocol)});
  if (previous) return;
  const operation = {tab:null, sending:false, project:adProject, adJob:job.id};
  if (['creative_refresh','publish_upload'].includes(job.workflow_mode)) {
    if (!job.reference || !await verifiedReference(job.reference)) return;
    operation.reference = job.reference;
  }
  if(protocol){
    const key=uploadStagesKey(job.receipt),stage=protocol.stages[0];
    if(await staffRead(key))return;
    operation.receipt=job.receipt;
    operation.roomStage={index:0,id:stage.id,marker:stage.marker,anchor:stage.marker};
    await staffWrite(key,{job:job.id,protocol,refresh:job.workflow_mode==='creative_refresh',reference:operation.reference,index:0,state:'opening',time:Date.now()});
  }
  await save(job.receipt, 'opening');
  pending.set(job.receipt, operation);
  queue = queue.then(() => run(job.receipt, protocol ? protocol.stages[0].prompt : job.prompt, operation)).catch(() => {});
}

async function pollAdCheckpoint(token, event) {
  // Server backpressure is transient. Retry this same observation after other
  // queues release their slots; Send/repair permits are never retried here.
  const body=JSON.stringify(event);
  for(let attempt=0;attempt<3;attempt++) {
    const response=await fetch(osOrigin+'/api/staff-product-uploads/ad-tick',{
      method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
      body,credentials:'omit',signal:AbortSignal.timeout(25000)});
    if(response.status!==503 || attempt===2)return response;
    await delay(2000*(attempt+1)+Math.floor(Math.random()*500));
  }
}

async function adHeartbeat() {
  if(adHeartbeatRunning)return;
  adHeartbeatRunning=true;
  try {
    const token=await staffRead(staffDeviceKey);
    if(token)await fetch(osOrigin+'/api/staff-product-uploads/ad-tick',{
      method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
      body:JSON.stringify({heartbeat_only:true}),credentials:'omit',signal:AbortSignal.timeout(8000)});
  } catch { /* The next durable alarm reports contact again. */ }
  finally {adHeartbeatRunning=false;}
}

// Keep local recovery copies outside the verified posting path. Backfill already
// confirmed stages after an update, with one durable download per stage.
async function saveAdCards(local,journal,count,placed=[]){
  if(!chrome.downloads?.download || !journal || journal.retired || journal.job!==local.id ||
      journal.chatUrl!==local.chat_url || !queueId.test(local.id))return;
  for(let i=0;i<Math.min(count,3);i++){
    if(placed.includes(String(i)))continue; // A refused draft is never a backup of the Photoshop output.
    const id=journal.protocol.stages[i]?.id;
    if(!suppliedReceipt.test(id))continue;
    const key='adCard:'+id, saved=await staffRead(key);
    if(saved?.download){
      const [item]=await chrome.downloads.search({id:saved.download});
      if(item?.state!=='interrupted')continue;
    }
    if(saved?.attempts>=3)continue;
    const card=await companionMessage(local.chatTab,{type:'project:ad-card-copy',id,chatUrl:journal.chatUrl},{frameId:0});
    const match=card?.data?.match(/^data:image\/(png|jpeg|webp);base64,(iVBORw0KGgo|\/9j\/|UklGR)/);
    if(card?.id!==id || !match || card.data.length>22000000)continue;
    const ext={iVBORw0KGgo:'png','/9j/':'jpeg',UklGR:'webp'}[match[2]];
    if(match[1]!==ext)continue;
    const filename='Sports Cave/Ad recovery/'+local.id+'/cover-'+(i+1)+'.'+ext;
    const download=await chrome.downloads.download({url:card.data,filename,saveAs:false,conflictAction:'uniquify'});
    await staffWrite(key,{download,attempts:(saved?.attempts||0)+1});
  }
}
// Bind to the tab created for the initial Ads turn. A duplicate URL is not ownership.
function adTabMatches(owner,tab) {
  return Number.isInteger(owner.windowId) && owner.windowId>=0 && tab?.id===owner.tab &&
    tab.windowId===owner.windowId && !tab.pendingUrl && adChat.test(owner.chat_url||'') &&
    tab.url===owner.chat_url;
}

async function ownedAdTab(owner) {
  const fresh=await staffRead(adStorage);
  if(!fresh || fresh.id!==owner.id || fresh.receipt!==owner.receipt || fresh.tab!==owner.tab ||
     fresh.windowId!==owner.windowId || fresh.chat_url!==owner.chat_url || fresh.stopRequested)return false;
  return adTabMatches(owner,await chrome.tabs.get(owner.tab).catch(()=>null));
}

// A browser extension restart drops session ownership. Reclaim only the
// pinned tab after the exact chat, stage and room all answer a read-only probe.
async function reconnectStudioTab(pin, messages) {
  if(typeof groupSession==='undefined' || groupRole!=='ads' || groupPaused)return false;
  const key='groupTab:'+pin.tab;
  return navigator.locks.request(key,async()=>{
    const exact=async()=>{
      const matches=await chrome.tabs.query({url:pin.chat_url});
      return matches.length===1 && adTabMatches(pin,matches[0]) &&
        !matches[0].discarded && matches[0].status==='complete';
    };
    if((await groupSession.get(key))[key] || !await exact())return false;
    for(const message of messages) {
      let timer;
      const result=await Promise.race([
        chrome.tabs.sendMessage(pin.tab,message,{frameId:0}).catch(()=>null),
        new Promise(resolve=>{timer=setTimeout(()=>resolve(null),8000);})
      ]).finally(()=>clearTimeout(timer));
      if(message.type==='studio:bind' ? !result?.ok : result?.state!=='bound')return false;
    }
    if(groupPaused || !await exact() || (await groupSession.get(key))[key])return false;
    await groupSession.set({[key]:groupRole});
    return true;
  });
}

// Recover a saved placement after a later ad took the current-job slot.
// No new tab, prompt, or Send permit. The next tick rechecks ownership.
async function restoreAdStudio(job, local) {
  const route=job.studio_resume, step=job.studio;
  if(!route || !step || step.rooms!==1 || step.ad!==job.id || !queueId.test(job.id) ||
      !suppliedReceipt.test(route.receipt) || !adChat.test(route.chat) ||
      !/^[a-f0-9]{32}$/.test(step.id) || ![0,1,2].includes(route.index) ||
      !route.marker?.startsWith('SC_STUDIO_'+step.id+'_') ||
      !/^SC_STUDIO_[a-f0-9]{32}_[123]_\d+$/.test(route.marker) ||
      local?.stopRequested || local?.transfer || local?.repair || pending.size)return false;
  const {receipt,chat,marker,index}=route;
  const waiting=reason=>{
    studioContact={id:job.id,reason};
    if(typeof adNote==='function')adNote('Reconnecting saved Photoshop room · '+reason);
  };
  waiting('journal');
  const pin=await staffRead('adOwner:'+receipt);
  const key=uploadStagesKey(receipt);
  const record=await staffRead(key);
  if(!pin || pin.id!==job.id || pin.chat_url!==chat || !record || record.job!==job.id ||
      record.state!=='submitted' || record.index!==index ||
      (await staffRead(keyFor(receipt)))?.state!=='submitted')return false;
  if(typeof groupTabs!=='undefined' && await staffRead('receiptOwner:'+receipt)!=='ads')return false;
  let journal=record;
  if(record.retired) {
    // Only restore legacy deferred submissions. Never revive a final export,
    // an uncertain send or a job which has already started its next turn.
    if(record.protocol || !validAdStages(route.protocol,job.id) ||
       await staffRead(keyFor(route.protocol.stages[index+1].id)))return false;
    journal={...record,retired:false,protocol:route.protocol,chatUrl:chat};
  }
  if(journal.chatUrl!==chat || journal.protocol?.version!==2 ||
      journal.protocol.stages[index]?.id!==route.stage ||
      journal.protocol.stages[index]?.marker!=='SC_AD_STAGE: '+route.stage)return false;
  const stage=journal.protocol.stages[index].marker;
  const adRooms={[step.id]:{stage,marker,chat,order:0}};
  const messages=[{type:'studio:bind',chat,rooms:adRooms},{type:'studio:room',op:'check',chat,stage,marker}];
  const tabs=typeof groupTabs==='undefined' ? chrome.tabs : groupTabs;
  waiting('tab');
  let tab=await tabs.get(pin.tab).catch(()=>null);
  if(!tab && await reconnectStudioTab(pin,messages))tab=await tabs.get(pin.tab).catch(()=>null);
  if(!adTabMatches(pin,tab) || tab.discarded || tab.status!=='complete')return false;
  waiting('room');
  const probe=message=>companionMessage(pin.tab,message,{frameId:0}).catch(()=>null);
  if(!(await probe(messages[0]))?.ok || (await probe(messages[1]))?.state!=='bound')return false;
  if(record.retired || !journal.providerRejected) {
    waiting('stage');
    const proof=await probe({type:'project:room-state',chatUrl:chat,marker:stage,
      complete:journal.protocol.stages[index].complete,anchor:journal.protocol.stages[0].marker});
    if(!proof?.owned || !proof.sent || proof.chat_url!==chat || proof.generating || proof.complete ||
       !proof.providerRejected || !proof.unavailable)return false;
    journal={...journal,providerRejected:true,unavailable:true};
  }
  const fresh=await staffRead(adStorage), current=await staffRead(key);
  if(fresh?.id!==local?.id || fresh?.receipt!==local?.receipt || fresh?.stopRequested ||
      fresh?.transfer || fresh?.repair || pending.size || !current || current.retired!==record.retired ||
      current.state!=='submitted' || current.job!==job.id || current.index!==index || current.time!==record.time ||
      !adTabMatches(pin,await tabs.get(pin.tab).catch(()=>null)))return false;
  studioContact=undefined;
  if(journal!==record)await staffWrite(key,journal);
  await staffWrite(adStorage,{id:job.id,receipt,tab:pin.tab,windowId:pin.windowId,chat_url:chat,staged:true,adRooms});
  return true;
}

async function originalAdRoute(local,job,matched) {
  const route=job.recovery_chat, url=route?.url;
  const record=await staffRead(uploadStagesKey(local.receipt));
  const key='adReturn:'+local.receipt;
  const audit=await staffRead(key);
  if(!adChat.test(url||'') || local.chat_url!==url || record?.chatUrl!==url ||
      record.job!==job.id || record.retired || job.id!==local.id ||
      !job.cover_stage.placed.every(i=>/^[012]$/.test(i) && /^[a-z0-9-]+\.jpg$/.test(route.files?.[i]||''))) {
    await staffWrite(key,{job:job.id,state:'pending-original',time:Date.now()});
    return false;
  }
  const entry={job:job.id,chat:url.split('/').pop(),index:job.cover_stage.index};
  if(matched && await ownedAdTab(local)) {
    if(audit?.state!=='bound' || audit.index!==entry.index)
      await staffWrite(key,{...entry,state:'bound',time:Date.now()});
    return true;
  }
  if(audit?.state!=='pending-original')
    await staffWrite(key,{...entry,state:'pending-original',time:Date.now()});
  return false;
}

// A confirmed rejection can predate the refresh Studio rollout. Never reopen
// its retired stage journal or replay the four original prompts.
async function recoverAdExport(job,token,local) {
  const {id,receipt,chat_url:chat,export_studio:step}=job;
  if(!job.resume_token || !queueId.test(id) || !adChat.test(chat) || !suppliedReceipt.test(receipt) ||
     pending.size || local?.stopRequested || local?.repair || (step && step.ad!==id))return;
  const journal=await staffRead(uploadStagesKey(receipt));
  if(journal?.job!==id || !journal.retired || journal.index!==3 || journal.state!=='submitted' ||
     (await staffRead(keyFor(receipt)))?.state!=='submitted')return;
  const tabs=typeof groupTabs==='undefined'?chrome.tabs:groupTabs;
  if(typeof groupTabs!=='undefined' && await staffRead('receiptOwner:'+receipt)!=='ads')return;
  const pin=await staffRead('adOwner:'+receipt);
  if(!local?.exportRecovery || local.id!==id) {
    if(pin?.exportRecovery && pin.id===id && pin.chat_url===chat && step && !local?.transfer &&
       adTabMatches(pin,await tabs.get(pin.tab).catch(()=>null))) {
      await staffWrite(adStorage,{...pin,receipt,resume_token:job.resume_token});
      return followUpAdTransfer('cover-settling');
    }
    if(pin || local?.transfer || step?.sent || step?.rooms)return;
    // A fresh owned view of the exact saved export leaves any user draft alone.
    const tab=await tabs.create({url:chat,active:false});
    // In a minimized queue window ChatGPT can mount only the latest turn
    // at 0 x 0, hiding both the export marker and the generated image.
    // Isolate this new tab before pinning it. Never move a resumed user tab.
    let windowId=tab.windowId;
    if(chrome.windows?.create && !tab.incognito && (tab.pendingUrl||tab.url)===chat) {
      const display=await chrome.windows.create({tabId:tab.id,type:'normal',focused:false}).catch(()=>null);
      if(Number.isInteger(display?.id))windowId=display.id;
    }
    if(tabs.update)await tabs.update(tab.id,{autoDiscardable:false}).catch(()=>{});
    await staffWrite(adStorage,{id,receipt,chat_url:chat,tab:tab.id,windowId,
      resume_token:job.resume_token,exportRecovery:true});
    return followUpAdTransfer('cover-settling');
  }
  if(local.receipt!==receipt || local.chat_url!==chat || !await ownedAdTab(local) ||
     (pin && (pin.id!==id || pin.tab!==local.tab || pin.windowId!==local.windowId || pin.chat_url!==chat)))return;
  if(!step)return followUpAdTransfer(await collectAd(job,token));
  if(job.missing?.length!==0 || local.transfer || (step.sent && !local.adRooms?.[step.id]))return;
  await runAdStudio(token,{...step,exportRecovery:true},local,journal);
}

async function adQueueTick() {
  // Collection and composer handoffs can exceed the online window. Report
  // contact on their alarm without starting another claim or touching a send.
  if (adTickRunning) return adHeartbeat();
  adTickRunning = true;
  const keepAlive=setInterval(()=>{void chrome.storage.local.get(adStorage).catch(()=>{});},20000);
  try {
    const token = await staffRead(staffDeviceKey);
    if (!token) return;
    const local = await staffRead(adStorage);
    const report = local?.receipt ? await health(local.receipt) : {};
    // A missed send receipt is not a failed generation. Reconcile only the
    // exact tab created for this job; never resend or adopt an unrelated chat.
    const observing = ['submitted','uncertain','sending'].includes(report.state);
    const tab = local?.tab && observing ? await chrome.tabs.get(local.tab).catch(()=>null) : null;
    // Keep polling for cancellation even when the original tab is unavailable.
    let routePending=false;
    if(local?.adRooms) {
      const bound=adTabMatches(local,tab) && await companionMessage(tab.id,
        {type:'studio:bind',chat:local.chat_url,rooms:local.adRooms},{frameId:0}).catch(()=>null);
      routePending=!bound?.ok;
      if(routePending)await staffWrite('adReturn:'+local.receipt,{job:local.id,state:'pending-original',time:Date.now()});
    }
    const repairStatus=!routePending && local?.repair && local.repair.state!=='submitted' && local.tab
      ? await companionMessage(local.tab,{type:'project:ad-repair-status',job:local.id,repair:local.repair.id,
          chat:local.chat_url,names:local.repair.names},{frameId:0}).catch(()=>null) : null;
    const progress = !routePending && tab && adChat.test(tab.url||'')
      ? await companionMessage(local.tab, {type:'project:progress'}, {frameId:0}).catch(() => null) : null;
    const staged=local?.staged ? {...local,adJob:local.id,chatTab:local.tab} : null;
    const observedAt=Date.now();
    const proof=staged && progress ? await observeUploadStage(staged) : null;
    const journal=staged && progress ? await staffRead(uploadStagesKey(local.receipt)) : null;
    const matched = (!staged || journal?.retired || journal?.chatUrl===tab?.url) && progress && progress.chat_url === tab?.url && adChat.test(progress.chat_url||'') &&
      (!local.chat_url || local.chat_url === progress.chat_url);
    if (matched && (progress.generating || progress.finished) && report.state !== 'submitted') {
      await save(local.receipt,'submitted');
      report.state='submitted';report.reason='';
    }
    if(matched && local.chat_url!==progress.chat_url)
      await staffWrite(adStorage,{...local,chat_url:progress.chat_url});
    const response = await pollAdCheckpoint(token, {
                          resume_token:local?.resume_token,
                          staged_ads:true, ad_outcomes:true, cover_stage:proof, restore_stages:!journal || !!journal.retired, studio_contact:studioContact,
                          id:local?.id, creative_refresh_reference:true, product_upload_reference:true,
                          state:matched && progress.blocked && !journal?.providerRejected ? 'blocked' : report.state,
                          reason:matched && progress.reason || report.reason, chat_url:matched ? progress.chat_url : undefined,
                          generating:matched ? progress.generating : undefined,
                          finished:matched ? progress.finished : undefined, activity:matched ? progress.activity : undefined,
                          transfer_detail:local?.transferError,transfer_failed:local?.transferFailed===true,
                          repair_id:local?.repair?.id,repair_seen:repairStatus?.found?local.repair.id:undefined,
    });
    if (!response.ok) return;
    const {job, busy, stop, defer} = await response.json();
    if(defer && local && defer.id===local.id && !pending.size && !local.stopRequested) {
      await chrome.storage.local.remove(adStorage);
      return;
    }
    if(!busy && job?.studio_resume && (job.id!==local?.id || routePending || !matched ||
        !journal?.providerRejected || journal.retired || !local.adRooms?.[job.studio.id])) {
      if(await restoreAdStudio(job,local))followUpAdTransfer('cover-settling');
      return;
    }
    if(stop?.id===local?.id && local) {
      const operation=pending.get(local.receipt);if(operation)operation.cancelled=true;
      if(!routePending && local.tab)await companionMessage(local.tab,{type:'project:cancel'},{frameId:0}).catch(()=>null);
      if(staged)await retireUploadStages(staged);
      await chrome.storage.local.remove(adStorage);return;
    }
    if (busy || (routePending && job?.id===local?.id)) return;
    if (!job) {
      // An interrupted dependency or deferred tick can also return no job.
      // Keep the bound chat and journal until explicit cancellation or handoff.
      if(staged && !(await staffRead(uploadStagesKey(staged.receipt)))?.retired)return;
      await chrome.storage.local.remove(adStorage);
    }
    else if (job.stage === 'opening') await startAd(job);
    else if (job.export_recovery) await recoverAdExport(job,token,local);
    else if (job.studio) {
      if(staged && matched && job.id===local.id && job.studio.ad===local.id &&
          journal?.job===local.id && !journal.retired && journal.providerRejected && !progress.generating)
        await runAdStudio(token,job.studio,staged,journal);
    }
    else if (job.cover_stage) {
      if(staged && job.id===local.id && job.cover_stage.placed?.length) {
        if(!await originalAdRoute(staged,job,matched))return;
        job.cover_stage.recovery=job.recovery_chat;
      }
      if(staged && matched && job.id===local.id){
        await saveAdCards(staged,journal,job.cover_stage.index,job.cover_stage.placed).catch(()=>{});
        await continueUploadStages(staged,job.cover_stage);
        // Re-observe a freshly completed cover after the normal 1.5s settling window.
        // Only the next verified checkpoint can advance the stage.
        if(!proof && journal?.job===local.id && !journal.retired && journal.index===job.cover_stage.index &&
           journal.index<3 && journal.completeSince && journal.completeSince>=observedAt &&
           !journal.unavailable && !progress.generating && !progress.blocked)
          followUpAdTransfer('cover-settling');
      }
    } else if (job.stage === 'generating') {
      if(staged && job.id===local.id)await retireUploadStages(staged);
      followUpAdTransfer(await collectAd(job,token));
    }
  } catch(error) {
    const local=await staffRead(adStorage);
    if(local)await staffWrite(adStorage,{...local,transferError:String(error.message||'Ad transfer interrupted').slice(0,300)});
    // The durable server checkpoint and local send journal survive an interrupted poll.
  } finally {
    clearInterval(keepAlive);
    adTickRunning = false;
  }
}

chrome.alarms.onAlarm.addListener(alarm => {if (alarm.name === staffAlarm) void adQueueTick();});
chrome.runtime.onStartup.addListener(() => {void adQueueTick();});
chrome.runtime.onInstalled.addListener(async () => {
  // Existing tabs still hold the previous content scripts after an update.
  const local=await staffRead(adStorage);
  const tab=local?.tab ? await chrome.tabs.get(local.tab).catch(()=>null) : null;
  if(tab && adChat.test(tab.url||''))await chrome.tabs.reload(tab.id);
  void adQueueTick();
});
