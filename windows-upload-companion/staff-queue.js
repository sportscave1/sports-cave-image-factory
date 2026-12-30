'use strict';

const staffAlarm = 'sports-cave-staff-queue';
const staffDeviceKey = 'staffQueueCredential';
const staffJobKey = 'staffQueueJob';
const queueId = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
const blockedReasons = {
  REFERENCE:'ChatGPT could not retrieve the original black-frame WebP.',
  GENERATION:'ChatGPT could not generate or convert all three lifestyle mockups.',
  MODERATION:'Image generation reported moderation_blocked. Preserve completed files and resume the same conversation only when approved missing outputs are available; publication and PSD mapping are not complete.',
  DROPBOX:'ChatGPT could not confirm the complete eight-WebP Dropbox package.',
  SHOPIFY:'ChatGPT could not verify the live Shopify listing.',
  EDITION_SYNC:'ChatGPT could not find the exact listing in Edition Ops.',
  PSD_MOVE:'ChatGPT could not move the original PSD from Review to Live.',
  PSD_MAPPING:'ChatGPT could not confirm the original PSD mapping in Edition Ops.',
  APPROVAL:'ChatGPT paused for an approval. Open the upload conversation to review the requested action.',
};
const staffRead = async key => (await chrome.storage.local.get(key))[key];
const staffWrite = (key, value) => {
  if (key === staffJobKey && value?.id && staffStops.has(value.id) && !value.stopRequested) return Promise.resolve();
  return chrome.storage.local.set({[key]:value});
};
let staffTickRunning = false;
let staffWakeRunning = false;
let staffWakeAt = 0;
let staffFastTimer = null;
let staffTickAgain = false;
let staffTransportRetries = 0;
const staffStops = new Set();
const staffCancelChecks = new Map();

// Every trusted OS page can repair a missing alarm. Never reset a job, receipt,
// or send permit to recover connectivity. Coalesce hints from multiple tabs.
async function wakeStaffQueue(immediate = false) {
  if (staffWakeRunning || (!immediate && staffWakeAt && Date.now() - staffWakeAt < 15000)) return;
  staffWakeRunning = true;
  try {
    if (!await staffRead(staffDeviceKey)) return;
    await ensureStaffAlarm();
    staffWakeAt = Date.now();
    if (immediate && staffTickRunning) staffTickAgain = true;
    void staffQueueTick();
  } finally { staffWakeRunning = false; }
}

async function staffDiagnostic(state, extra = {}) {
  // Store categories only: never credentials, prompts, provider URLs or errors.
  await staffWrite('staffQueueDiagnostic', {state, time:Date.now(), ...extra});
}

function staffRetryDelay(response) {
  staffTransportRetries=Math.min(staffTransportRetries+1,5);
  const hint=Number(response?.headers?.get?.('Retry-After'));
  const backoff=Math.min(15000,1000*2**(staffTransportRetries-1));
  return hint>0 && Number.isFinite(hint) ? Math.max(backoff,Math.min(60000,hint*1000)) : backoff;
}

async function pairStaffQueue(token) {
  if (typeof token !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(token)) return {paired:false};
  if(await staffRead(staffDeviceKey)!==token)await staffWrite('ordersNotificationCursor','');
  await staffWrite(staffDeviceKey, token);
  await ensureStaffAlarm();
  await ensureOrdersAlarm();
  void ordersQueueTick();
  void staffQueueTick();
  return {paired:true};
}

async function ensureStaffAlarm() {
  if (await staffRead(staffDeviceKey) && !await chrome.alarms.get(staffAlarm)) {
    await chrome.alarms.create(staffAlarm, {periodInMinutes:0.5});
  }
}

async function rememberStaffReceipt(id, receipt, tab) {
  const job = await staffRead(staffJobKey);
  if (!queueId.test(id) || job?.id !== id || job.tab !== tab || job.stopRequested || staffStops.has(id)) return false;
  await staffWrite(staffJobKey, {...job, receipt});
  return true;
}

async function rememberChatTab(id, chatTab) {
  const job = await staffRead(staffJobKey);
  if (job?.id !== id || job.stopRequested || staffStops.has(id)) return;
  await staffWrite(staffJobKey, {...job, chatTab});
  // This tab was just created by the upload worker. Keep its content script
  // alive across background image generation, without taking focus.
  const tabs=typeof groupTabs==='undefined' ? chrome.tabs : groupTabs;
  if (tabs.update) await tabs.update(chatTab,{autoDiscardable:false}).catch(()=>{});
  if (chrome.windows?.create && chrome.storage.session && job.receipt && typeof uploadStagesKey==='function') {
    const record=await staffRead(uploadStagesKey(job.receipt));
    if (record?.job===id && record.state==='opening' && record.index===0 && record.protocol?.version===2)
      await isolateUploadTab(job,chatTab,tabs).catch(()=>staffDiagnostic('room-window-unavailable'));
  }
}

// Keep the project rendered when other queues open tabs. Move only the newly
// created project, before the first Send binds the conversation and window.
async function isolateUploadTab(job,id,tabs) {
  const session=chrome.storage.session, key='uploadDisplayWindow';
  const previous=(await session.get(key))[key];
  const win=Number.isInteger(previous?.windowId) &&
    await chrome.windows.get(previous.windowId,{populate:true}).catch(()=>null);
  const tab=await tabs.get(id), current=await staffRead(staffJobKey);
  if (current?.id!==job.id || current.chatTab!==id || current.receipt!==job.receipt ||
      current.stopRequested || staffStops.has(job.id) || tab.id!==id ||
      (tab.pendingUrl || tab.url)!==project || tab.discarded || tab.incognito) return;
  const reusable=win && win.type==='normal' && win.state!=='minimized' && !win.focused &&
    win.tabs?.some(t=>t.id===previous.tabId && t.active && !t.pendingUrl && uploadChat.test(t.url));
  let windowId;
  if (win && tab.windowId===win.id && tab.active && win.state!=='minimized') {
    windowId=win.id;
  } else if (reusable) {
    const moved=await chrome.tabs.move(id,{windowId:win.id,index:-1});
    if (moved?.id!==id || moved.windowId!==win.id) return;
    await tabs.update(id,{active:true,autoDiscardable:false});
    windowId=win.id;
  } else {
    const created=await chrome.windows.create({tabId:id,type:'normal',focused:false});
    windowId=created?.id;
  }
  if (Number.isInteger(windowId)) await session.set({[key]:{windowId,tabId:id}});
}

async function recordChatBlock(sender, code) {
  const job = await staffRead(staffJobKey);
  const scopedChat = /^https:\/\/chatgpt\.com\/g\/g-p-6a387a17627081918e1700ec2783a12b(?:-sc-mockups-uploads)?\/c\/[a-f0-9-]{36}$/;
  if (!job?.chatTab || sender.tab?.id !== job.chatTab || !scopedChat.test(sender.url || '') ||
      !Object.hasOwn(blockedReasons, code)) return;
  await staffWrite(staffJobKey, {...job, blocked:blockedReasons[code]});
}

async function stopStaffJob(local) {
  if (!local?.id) return;
  staffStops.add(local.id);
  if (staffStops.size > 32) staffStops.delete(staffStops.values().next().value);
  const operation = local.receipt ? pending.get(local.receipt) : null;
  if (operation) operation.cancelled = true;
  for(const active of pending.values())if(active.staffJob===local.id)active.cancelled=true;
  // Persist before messaging ChatGPT so a stalled or reloaded page cannot
  // revive the send permit or forget the user's confirmed cancellation.
  const currentJob = await staffRead(staffJobKey);
  if (currentJob?.id === local.id) await staffWrite(staffJobKey, {...currentJob, stopRequested:true});
  if (local.receipt) await save(local.receipt, 'cancelled', 'This job was stopped. Restart explicitly from Sports Cave OS.');
  // Stop only the conversation and workflow tab owned by this exact job.
  const chat = local.chatTab || operation?.tab;
  if (chat) {
    const tab = await chrome.tabs.get(chat).catch(() => null);
    const address = tab?.url || '';
    const owned = address === project || /^https:\/\/chatgpt\.com\/g\/g-p-6a387a17627081918e1700ec2783a12b(?:-sc-mockups-uploads)?\/c\/[a-f0-9-]{36}$/.test(address);
    if (tab && owned && (!local.chatUrl || local.chatUrl === address)) {
      const result = await companionMessage(chat, {type:'project:cancel'}, {frameId:0}).catch(() => null);
      if (!result?.stopped) {
        // Existing conversations may still have the previous content script.
        // Reload only this job's exact chat, then retry Stop on the next tick.
        if (!local.stopReloaded) await chrome.tabs.reload(chat).catch(() => {});
        const current = await staffRead(staffJobKey);
        if (current?.id === local.id) await staffWrite(staffJobKey, {...current, stopReloaded:true, stopRequested:true});
        return false;
      }
    }
  }
  if (local.tab) {
    const tab = await chrome.tabs.get(local.tab).catch(() => null);
    try {
      const address = new URL(tab?.url || '');
      if (address.origin === osOrigin && address.searchParams.get('staff_upload_job') === local.id) {
        await chrome.tabs.remove(local.tab);
      }
    } catch {}
  }
  const current = await staffRead(staffJobKey);
  if (current?.id === local.id) {
    await retireUploadStages(local);
    await staffWrite(staffJobKey, null);
  }
  return true;
}

async function cancelStaffQueueJob(id) {
  if (!queueId.test(id || '')) return {stopped:false};
  if (staffCancelChecks.has(id)) return staffCancelChecks.get(id);
  const check = (async () => {
    const local = await staffRead(staffJobKey);
    const token = await staffRead(staffDeviceKey);
    if (!token || local?.id !== id) return {stopped:false};
    // Page events are hints. Only the paired server may authorise stopping an
    // exact attempt; this request never claims or verifies another upload.
    const response = await fetch(osOrigin + '/api/staff-product-uploads/tick', {
      method:'POST', headers:{Authorization:'Bearer '+token, 'Content-Type':'application/json'},
      body:JSON.stringify({id, control:'cancel'}), credentials:'omit', signal:AbortSignal.timeout(8000),
    });
    if (!response.ok || (await response.json()).stop?.id !== id) return {stopped:false};
    const current = await staffRead(staffJobKey);
    if (current?.id !== id) return {stopped:false};
    const stopped = await stopStaffJob(current);
    if (!stopped) {
      const retry = setTimeout(() => {void cancelStaffQueueJob(id).catch(() => {});}, 500);
      retry?.unref?.();
    } else if (staffTickRunning) { staffTickAgain = true; }
    else { void staffQueueTick(); }
    return {stopped};
  })();
  staffCancelChecks.set(id, check);
  try { return await check; }
  finally { staffCancelChecks.delete(id); }
}

async function recoverStaffTab(local, job, address) {
  // Preparation and an unregistered handoff can reload their source-bound page.
  // A ChatGPT handoff/receipt, even an uncertain one, must never be replayed.
  if (job.stage < 1 || job.stage > 4 || local.receipt || local.chatTab ||
      typeof job.checkpoint !== 'string' || !Number.isFinite(Date.parse(job.checkpoint))) return;
  try {
    const url = new URL(address);
    if (url.origin !== osOrigin || url.pathname !== '/' ||
        url.searchParams.get('page') !== 'product_uploads' ||
        url.searchParams.get('staff_upload_job') !== job.id) return;
  } catch { return; }
  const now = Date.now();
  const previous = local.recovery;
  const recovery = previous?.checkpoint === job.checkpoint ? previous :
    {checkpoint:job.checkpoint, since:now, attempts:0};
  const retry = recovery.attempts < 3 && now - recovery.since >= 120000 * 2 ** recovery.attempts;
  // Re-read after async tab/server reads: a new receipt or a new assignment
  // supersedes the recovery snapshot. Persist before reload across MV3 restarts.
  const current = await staffRead(staffJobKey);
  if (current?.id !== job.id || current.tab !== local.tab || current.receipt || current.chatTab) return;
  if (retry) {
    await staffWrite(staffJobKey, {...current, recovery:{...recovery, since:now, attempts:recovery.attempts+1}});
    const latest = await staffRead(staffJobKey);
    if (latest?.id !== job.id || latest.tab !== local.tab || latest.receipt || latest.chatTab) return;
    await chrome.tabs.reload(local.tab);
    await staffDiagnostic('preparation-recovery', {attempt:recovery.attempts+1});
  } else if (previous?.checkpoint !== job.checkpoint) {
    await staffWrite(staffJobKey, {...current, recovery});
  }
}

async function staffQueueTick() {
  if (staffTickRunning) return;
  if (staffFastTimer !== null) {clearTimeout(staffFastTimer); staffFastTimer = null;}
  staffTickRunning = true;
  let phase = 'checkpoint';
  let retryDelay = null;
  try {
    const token = await staffRead(staffDeviceKey);
    if (!token) return;
    const local = await staffRead(staffJobKey);
    if (local?.stopRequested || staffStops.has(local?.id)) {
      if (!await stopStaffJob(local)) return;
    }
    // Upload polling must not depend on health checks for the Orders queue.
    const report = local?.receipt ? await uploadReceipt(local.receipt) : {};
    let progress;
    const observing = ['submitted', 'uncertain'].includes(report.state);
    if (local?.chatTab && observing && !staffStops.has(local.id)) {
      const tab = await chrome.tabs.get(local.chatTab).catch(() => null);
      progress = tab ? await companionMessage(local.chatTab, {type:'project:progress'}, {frameId:0}).catch(() => null) :
        null; // Missing browser contact is not a confirmed workflow failure.
      if (staffStops.has(local.id)) return;
      if (progress?.finished && !progress.blocked) {
        const idleSince = local.progressKey === progress.activity ? (local.idleSince || Date.now()) : Date.now();
        await staffWrite(staffJobKey, {...local, idleSince, progressKey:progress.activity, chatUrl:progress.chat_url || local.chatUrl});
      } else if (local.idleSince) {
        await staffWrite(staffJobKey, {...local, idleSince:null});
      }
    }
    // Send can succeed while its receipt times out (notably pasted-text files).
    // Keep observing that exact owned chat; never resend an uncertain prompt.
    if(local?.shopifyResume)progress=await shopifyRecoveryProgress(local,progress);
    const failure = progress?.blocked ? progress.reason : local?.shopifyResume ? undefined : local?.blocked;
    const observedResponse = progress?.finished || progress?.generating;
    if (report.state === 'uncertain' && observedResponse && !failure) {
      await save(local.receipt, 'submitted');
      report.state = 'submitted';
    }
    const event = failure && !progress?.generating && observing
      ? {id:local.id, state:'blocked', reason:failure}
      : {id:local?.id, state:report.state, reason:report.reason};
    event.chat_url = progress?.chat_url || local?.chatUrl;
    // Studio pins the shared extension version. Report this controller separately.
    if(typeof receiveProductRoom==='function')event.room_recovery=1;
    if(local?.shopifyResume)event.shopify_resume=local.shopifyResume;
    const roomCheckpoint=observing ? await observeUploadStage(local) : null;
    if((roomCheckpoint?.settling || roomCheckpoint?.failure) &&
       (!failure || failure==='ChatGPT reported an upload failure: MODERATION')){
      event.state='submitted';
      delete event.reason;
    }
    if(roomCheckpoint)event.room_stage=roomCheckpoint;
    else if(observing&&local?.shopifyResume&&progress?.shopifyStageSubmitted)
      event.room_stage={id:local.shopifyResume,index:3,submitted:true};
    // A pause is not a failed send. Keep verifying this attempt even when
    // a manual reply makes the stage marker cease to be the latest user turn.
    if (progress?.approvalPending && event.room_stage?.index===3 && event.room_stage.submitted &&
        !progress.generating && uploadChat.test(progress.chat_url||'') &&
        (!local.chatUrl || progress.chat_url===local.chatUrl)) {
      event.approval_pending=true;
      event.state='submitted';
      delete event.reason;
    } else if (observing && progress?.generating && progress.chat_url && progress.chat_url===local.chatUrl) {
      event.approval_pending=false;
    }
    phase = 'transport';
    const response = await fetch(osOrigin + '/api/staff-product-uploads/tick', {
      method:'POST', headers:{Authorization:'Bearer '+token, 'Content-Type':'application/json'},
      body:JSON.stringify(event), credentials:'omit', signal:AbortSignal.timeout(20000),
    });
    if (!response.ok) {
      if(response.status===408 || response.status===429 || response.status>=500)retryDelay=staffRetryDelay(response);
      else staffTransportRetries=0;
      await staffDiagnostic(response.status === 401 || response.status === 403 ? 'pairing-required' : 'server-retry',
        {status:response.status,...(retryDelay!==null?{retry_in_ms:retryDelay}:{})});
      return;
    }
    staffTransportRetries=0;
    phase = 'response';
    const {job, stop} = await response.json();
    await staffDiagnostic('connected');
    if(job?.shopify_resume&&job.stage===5){await continueShopifyRecovery(job,local);return;}
    if (job?.id && staffStops.has(job.id)) return;
    if (stop?.id && stop.id === local?.id && !await stopStaffJob(local)) return;
    if(job?.id && local?.id && job.id!==local.id)await retireUploadStages(local);
    if(job?.id && job.id===local?.id && job.stage===5 && job.room_stage)
      await continueUploadStages(local,job.room_stage);
    if (!job || !queueId.test(job.id) || job.stage >= 5) return;
    const url = new URL('/', osOrigin);
    url.searchParams.set('page', 'product_uploads');
    url.searchParams.set('staff_upload_job', job.id);
    if (local?.id === job.id) {
      const existing = await chrome.tabs.get(local.tab).catch(() => null);
      const address = existing?.pendingUrl || existing?.url;
      if (address && new URL(address).origin === osOrigin &&
          new URL(address).searchParams.get('staff_upload_job') === job.id) {
        await recoverStaffTab(local, job, address);
        return;
      }
      if (local.receipt && ['sending', 'submitted', 'uncertain'].includes(report.state)) return;
    }
    const tab = await chrome.tabs.create({url:url.href, active:false});
    await staffWrite(staffJobKey, {id:job.id, tab:tab.id});
  } catch {
    // Browser startup and connectivity failures are retried by the next alarm.
    if(phase==='transport')retryDelay=staffRetryDelay();
    await staffDiagnostic(phase + '-retry',retryDelay!==null?{retry_in_ms:retryDelay}:{}).catch(() => {});
  } finally {
    staffTickRunning = false;
    // Advance active preparation without waiting for the 30-second MV3 alarm.
    // Idle workers still sleep; the durable alarm survives worker suspension.
    const current = await staffRead(staffJobKey).catch(() => null);
    // A queued item may not have a local job yet. Retry temporary transport
    // failures promptly even while idle; keep the same job, receipt and permits.
    if ((current?.id || staffTickAgain || retryDelay!==null) && staffFastTimer === null) {
      const wait = staffTickAgain ? 0 : current?.stopRequested ? 500 : retryDelay ?? 5000;
      staffTickAgain = false;
      staffFastTimer = setTimeout(() => {staffFastTimer = null; void staffQueueTick();}, wait);
      staffFastTimer?.unref?.();
    }
  }
}

chrome.alarms.onAlarm.addListener(alarm => {if (alarm.name === staffAlarm) void staffQueueTick();});
chrome.runtime.onStartup.addListener(() => {void ensureStaffAlarm().then(staffQueueTick);});
chrome.runtime.onInstalled.addListener(() => {void ensureStaffAlarm().then(staffQueueTick);});
// MV3 restarts and unpacked reloads need not emit startup/install events.
// Recreate the timer without starting or resetting any upload here.
void ensureStaffAlarm().catch(() => {});
