'use strict';
// The signed installer publishes the manifest last. The browser reports
// its loaded manifest, never the requested version or a value read off disk.
function companionBuild(){
  const m=chrome.runtime.getManifest();
  return m.version_name?.startsWith(m.version+'+sc.') &&
    /^[0-9a-f]{32}$/.test(m.version_name.slice(m.version.length+4)) ? m.version_name : m.version;
}

function companionLocalBusy(){
  return !!((typeof pending!=='undefined' && pending.size) ||
    (typeof staffCancelChecks!=='undefined' && staffCancelChecks.size) ||
    (typeof staffTickRunning!=='undefined' && staffTickRunning) ||
    (typeof staffWakeRunning!=='undefined' && staffWakeRunning) ||
    (typeof adTickRunning!=='undefined' && adTickRunning) ||
    (typeof adHeartbeatRunning!=='undefined' && adHeartbeatRunning) ||
    (typeof designTickRunning!=='undefined' && designTickRunning) ||
    (typeof designDeliveryRunning!=='undefined' && designDeliveryRunning) ||
    (typeof designDeliverySessions!=='undefined' && designDeliverySessions.size) ||
    (typeof placingRooms!=='undefined' && placingRooms.size) ||
    (typeof inboxTickRunning!=='undefined' && inboxTickRunning) ||
    (typeof inboxActive!=='undefined' && inboxActive) ||
    (typeof prodigiBrowserTransfer!=='undefined' && prodigiBrowserTransfer) ||
    (typeof ordersContinuationTimer!=='undefined' && ordersContinuationTimer!==null) ||
    globalThis.companionSeoBusy?.() || globalThis.companionStudioBusy?.());
}

// Allow one slow poll to finish. The background decision must expire
// before any worker can resume, even if one reply is delayed.
const drainWaitMs=18000,decisionMs=21000,releaseMs=26000;
// Split workers acknowledge only their own role. A failed or interrupted
// coordination automatically releases the temporary pause without persisting it.
if(typeof groupRole!=='undefined'){
  chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
    if(msg?.type!=='companion:drain'||msg.role!==groupRole||
       sender.id!==chrome.runtime.id||sender.tab)return;
    if(!groupReady||groupReload){reply(false);return;}
    // Pause admission first. Short staggered polls rarely all finish in
    // the same instant. Never vote yes while a transfer is still running.
    const previous=groupPaused,deadline=Date.now()+drainWaitMs;
    groupReload=groupPaused=true;
    let released=false;
    function release(){
      if(released)return;
      released=true;
      groupReload=false;groupPaused=previous;
      if(typeof pulseGroup==='function')void pulseGroup();
    }
    if(typeof pulseGroup==='function')void pulseGroup();
    setTimeout(release,releaseMs);
    function vote(){
      if(released||Date.now()>=deadline||!groupReady||!groupReload||!groupPaused){
        release();reply(false);return;
      }
      if(!groupBusy()){reply(true);return;}
      setTimeout(vote,150);
    }
    vote();
    return true;
  });
}

async function companionApplyUpdate(ticket){
  const current=companionBuild(),target=ticket?.target;
  const fresh=()=>Number.isSafeInteger(ticket.expires)&&ticket.expires*1000>Date.now()&&
    ticket.expires*1000<=Date.now()+90000;
  if(!ticket||ticket.current!==current||typeof target!=='string'||target===current||
      !/^1\.\d{1,3}\.\d{1,3}(?:\+sc\.[0-9a-f]{32})?$/.test(target)||!fresh())return;
  const rank=s=>s.split('+')[0].split('.').reduce((n,p)=>1000*n+Number(p),0);
  if(rank(target)<rank(current)||(rank(target)===rank(current)&&!target.includes('+sc.')))return;
  const local=chrome.storage.local;
  const state=await local.get(['ordersBrowserPending','inboxBrowserPending','companionReload']);
  if(state.ordersBrowserPending||state.inboxBrowserPending||companionLocalBusy()||
      state.companionReload?.target===target||Date.now()-state.companionReload?.at<120000)return;

  // The split queues have their own event loops. Freeze admission before
  // the last local check. Never act on stale cached "idle" pulses.
  const started=Date.now();
  if(chrome.runtime.getManifest().background?.service_worker==='split-background.js'){
    const votes=await Promise.all(['ads','uploads','design'].map(role=>
      chrome.runtime.sendMessage({type:'companion:drain',role})));
    if(!votes.every(v=>v===true))return;
  }
  const safe=()=>fresh()&&Date.now()-started<decisionMs&&!companionLocalBusy();
  if(!safe())return;
  // A background receipt can arrive while the split polls finish.
  const pendingNow=await local.get(['ordersBrowserPending','inboxBrowserPending','companionReload']);
  if(!safe()||pendingNow.ordersBrowserPending||pendingNow.inboxBrowserPending||
     pendingNow.companionReload?.target===target||Date.now()-pendingNow.companionReload?.at<120000)return;
  // Spend this target before invoking reload. A lost acknowledgement,
  // thrown exception or service worker restart cannot create a reload loop.
  await local.set({companionReload:{current,target,at:Date.now()}});
  if(!safe()){
    await local.remove('companionReload');
    return;
  }
  chrome.runtime.reload();
}
