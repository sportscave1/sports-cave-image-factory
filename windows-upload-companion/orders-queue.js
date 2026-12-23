'use strict';

// Independent Orders scheduler. Native actions follow exact server handoffs;
// Prodigi credentials, payments and submission fences remain in Sports Cave OS.
const ordersAlarm = 'sports-cave-orders-queue';
let ordersTickRunning = false;
let ordersContinuationTimer=null;
function continueOrdersSoon(delay=100){
  if(ordersContinuationTimer!==null||typeof setTimeout!=='function')return;
  ordersContinuationTimer=setTimeout(()=>{ordersContinuationTimer=null;if(ordersTickRunning)continueOrdersSoon(1000);else void ordersQueueTick();},delay);
}
async function ordersRefreshChannel(ticket){
  const url='https://dashboard.prodigi.com/sales-channels';
  if(typeof ticket?.nonce!=='string'||!/^[0-9a-f]{32}$/.test(ticket.nonce)||
      !Number.isSafeInteger(ticket.expires)||ticket.expires*1000<=Date.now()||
      ticket.expires*1000>Date.now()+60000)return;
  const {ordersChannelAttempt:prior}=await chrome.storage.local.get('ordersChannelAttempt');
  if(prior&&(prior.nonce===ticket.nonce||prior.at>Date.now()-3600000))return;
  const record={nonce:ticket.nonce,at:Date.now(),status:'uncertain'};
  await chrome.storage.local.set({ordersChannelAttempt:record});
  let tab;
  try{
    tab=await chrome.tabs.create({url,active:false});
    for(let i=0;i<60&&Date.now()<ticket.expires*1000;i++){
      const live=await chrome.tabs.get(tab.id);
      if(live.active||live.incognito||(live.pendingUrl||live.url)!==url)break;
      if(live.status==='complete'&&live.url===url&&!live.pendingUrl){
        const result=await chrome.tabs.sendMessage(tab.id,{type:'ordersChannelRefresh',
          nonce:ticket.nonce,expires:ticket.expires},{frameId:0});
        if(result==='requested'||result==='unavailable')record.status=result;
        break;
      }
      await new Promise(resolve=>setTimeout(resolve,250));
    }
  }catch{} // Never send a second message after an uncertain response.
  finally{
    await chrome.storage.local.set({ordersChannelAttempt:record});
    if(tab?.id){
      if(record.status==='requested')await new Promise(resolve=>setTimeout(resolve,5000));
      const live=await chrome.tabs.get(tab.id).catch(()=>null);
      if(live&&!live.active&&!live.pendingUrl&&live.url===url)await chrome.tabs.remove(tab.id).catch(()=>{});
    }
  }
}
async function ordersQueueTick() {
  if (ordersTickRunning) return false;
  ordersTickRunning = true;
  let continueReady=false;
  const keepAlive = setInterval(() => {
    void chrome.storage.local.get('staffQueueCredential').catch(() => {});
  }, 20000);
  try {
    const token = (await chrome.storage.local.get('staffQueueCredential')).staffQueueCredential;
    if (!token) return false;
    if(typeof ordersProgressFlush==='function')await ordersProgressFlush();
    const interrupted=(await chrome.storage.local.get('ordersBrowserPending')).ordersBrowserPending;
    if(interrupted && typeof prodigiReceipt==='function') {
      if(interrupted.ordersSignInDetected&&typeof prodigiPauseForSignin==='function')await prodigiPauseForSignin(interrupted);
      else if(typeof prodigiResumeCompletion==='function')await prodigiResumeCompletion(interrupted);
      else await prodigiReceipt(interrupted,'finish');
      await chrome.storage.local.remove('ordersBrowserPending');
    }
    let signinWaiting=false;
    if(typeof prodigiSigninRecover==='function'){
      try{signinWaiting=(await prodigiSigninRecover())?.waiting===true;}catch{} // Other work can continue.
    }
    // Drain a bounded chain without a 30-second alarm gap between stages.
    // The existing running guard and durable server permits still serialize it.
    for(let step=0;step<6;step++) {
    continueReady=false;
    const preferred=(await chrome.storage.local.get('ordersContinuationOrder')).ordersContinuationOrder;
    const response = await fetch(osOrigin + '/api/orders-companion/tick', {
      method:'POST', headers:{Authorization:'Bearer '+token, 'Content-Type':'application/json',
        'X-Sports-Cave-Orders-Version':typeof ordersRuntimeVersion==='function'?ordersRuntimeVersion():'1.7.48',
        ...(typeof companionBuild==='function'?{'X-Sports-Cave-Companion-Build':companionBuild()}:{}),
        'X-Sports-Cave-Orders-Upload-Recovery':'1',
        'X-Sports-Cave-Orders-Preserve-Editor':'1',
        'X-Sports-Cave-Orders-Retained-Original':'1',
        'X-Sports-Cave-Orders-API-Original-Fallback':'1',
        'X-Sports-Cave-Orders-Artwork-Hold':'1',
        'X-Sports-Cave-Orders-API-Quality':'1',
        'X-Sports-Cave-Orders-Lease':'1',
        'X-Sports-Cave-Orders-Insert-Visibility':'1',
        ...(!step&&!signinWaiting?{'X-Sports-Cave-Orders-Channel-Sync':'1'}:{}),
        ...(signinWaiting?{'X-Sports-Cave-Orders-Signin-Waiting':'1'}:{}),
        ...(typeof preferred==='string'&&/^[A-Za-z0-9-]{1,100}$/.test(preferred)?{'X-Sports-Cave-Orders-Continue':preferred}:{}),
        'X-Sports-Cave-Orders-Browser':'1','X-Sports-Cave-Orders-QA':'1','X-Sports-Cave-Orders-Tax':'1','X-Sports-Cave-Orders-Products':'1','X-Sports-Cave-Orders-QA-Batch':'1','X-Sports-Cave-Orders-Reset':'1','X-Sports-Cave-Orders-Merge':'1','X-Sports-Cave-Orders-Sequential':'1','X-Sports-Cave-Orders-Upload-Ready':'1','X-Sports-Cave-Orders-Fresh-Page':'1','X-Sports-Cave-Orders-Insert-Close':'1','X-Sports-Cave-Orders-Insert-Wake':'1','X-Sports-Cave-Orders-Page-Ready':'1','X-Sports-Cave-Orders-Empty-Editor':'1','X-Sports-Cave-Orders-Item-QA':'1'},
      body:'{}', credentials:'omit', signal:AbortSignal.timeout(25000),
    });
    if (!response.ok) {
      await chrome.storage.local.set({ordersQueueDiagnostic:{code:'POLL_HTTP_'+response.status,at:Date.now(),retry_at:Date.now()+30000}});
      return false;
    }
    const result = await response.json();
    if(!step&&!signinWaiting&&result.enabled===true&&!result.browser&&result.channel_refresh)
      await ordersRefreshChannel(result.channel_refresh);
    if(result.browser && typeof prodigiBrowserRun==='function')
      result.job={...result.job,...await prodigiBrowserRun(result.browser)};
    await chrome.storage.local.set({ordersCompanionLast:{time:Date.now(), ...result}});
    if(!step&&!signinWaiting&&result.enabled===true&&!result.browser&&!result.job&&!result.channel_refresh&&
       result.companion_update&&typeof companionApplyUpdate==='function'){
      await companionApplyUpdate(result.companion_update).catch(()=>{});
    }
    if(!result.browser||!result.job){continueReady=false;break;}
    const stopped=['Needs review','Needs QA','Submission uncertain','Handoff unavailable','Stopped','Waiting for Prodigi sign-in'].includes(result.job.status);
    await chrome.storage.local.set({ordersContinuationOrder:!stopped?result.browser.order_id||'':''});
    continueReady=true;
    if(stopped)break; // Yield this order; another ready order can still progress.
    }
    return true;
  } catch {
    // Reconnection reads the same durable upload intent; it never resends blindly.
    await chrome.storage.local.set({ordersQueueDiagnostic:{code:'POLL_INTERRUPTED',at:Date.now(),retry_at:Date.now()+30000}}).catch(()=>{});
    return false;
  } finally { clearInterval(keepAlive); ordersTickRunning = false;if(continueReady)continueOrdersSoon(); }
}
async function ensureOrdersAlarm() {
  if (!(await chrome.storage.local.get('staffQueueCredential')).staffQueueCredential) return;
  if (!await chrome.alarms.get(ordersAlarm)) await chrome.alarms.create(ordersAlarm, {periodInMinutes:0.5});
  if(typeof ensureOrdersNotifications==='function')void ensureOrdersNotifications();
}
chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === ordersAlarm) void ordersQueueTick(); });
chrome.runtime.onStartup.addListener(() => { void ensureOrdersAlarm().then(ordersQueueTick); });
chrome.runtime.onInstalled.addListener(() => { void ensureOrdersAlarm().then(ordersQueueTick); });
// Unpacked-extension reloads and MV3 worker recovery do not consistently emit
// installation/startup events. Restore only the alarm here, with no supplier call.
void ensureOrdersAlarm();
