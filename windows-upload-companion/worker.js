'use strict';

const project = 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/project';
const osOrigin = 'https://sports-cave-image-factory.onrender.com';
const osComponentPath = '/component/product_upload_gallery.product_upload_gallery/index.html';
const suppliedReceipt = /^[a-f0-9]{64}$/;
const pending = new Map();
const latest = 'uploadCompanionLast';
let queue = Promise.resolve();
importScripts('message-deadline.js');
importScripts('staff-queue.js');
importScripts('upload-stages.js');
importScripts('upload-shopify.js');
importScripts('design-delivery.js');
importScripts('design-queue.js');
importScripts('ad-queue.js');
importScripts('companion-update.js');
importScripts('orders-queue.js');
importScripts('orders-progress.js');
importScripts('orders-execution.js');
importScripts('prodigi-browser.js');
importScripts('prodigi-signin.js');
importScripts('orders-wake.js');
importScripts('inbox-queue.js');
importScripts('studio-queue.js');
importScripts('seo-queue.js');
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
const keyFor = id => 'upload:' + id;

async function save(id, state, reason = '') {
  const record = {state, reason, time: Date.now()};
  await chrome.storage.local.set({[keyFor(id)]: record, [latest]: record});
}
function promptIsValid(prompt) {
  return typeof prompt === 'string' && prompt.length <= 1048576 &&
    prompt.startsWith('Run this Product Uploads workflow for ') &&
    prompt.includes('https://www.dropbox.com/home/') &&
    prompt.includes('STEP 5 — VERIFY EDITION OPS AND ATTACH THE ORIGINAL PSD');
}
async function run(id, prompt, job) {
  // A pending tabs.sendMessage Promise alone does not keep an MV3 worker alive.
  // Keep this bounded handoff alive while the page uploads; never run when idle.
  const keepAlive = setInterval(() => {
    void chrome.storage.local.get(keyFor(id)).catch(() => {});
  }, 20000);
  try {
    if (job.cancelled) return;
    const tab = await chrome.tabs.create({url: job.project || project, active: !job.adJob});
    job.tab = tab.id;
    if (!Number.isInteger(job.tab)) throw new Error();
    if (job.staffJob) await rememberChatTab(job.staffJob, job.tab);
    if (job.designJob) await rememberDesignTab(job.designJob, job.tab);
    if (job.adJob) await rememberAdTab(job.adJob, tab);
    const opened = Date.now(), deadline = opened + 90000;
    let ready, refreshed = false;
    do {
      try { ready = await companionMessage(job.tab, {type:'project:ready'}, {frameId:0}); }
      catch { /* Edge has not loaded the project content script yet. */ }
      if (job.cancelled) return;
      if (ready?.ready) break;
      if (['signed-out', 'existing-conversation'].includes(ready?.state)) break;
      // Only a proven pre-send, completed project page can be refreshed. Keep
      // the same owned tab; never reload a conversation or an uncertain send.
      if (!refreshed && !job.sending && Date.now() - opened >= 45000 && chrome.tabs.get) {
        refreshed = true;
        const owned = await chrome.tabs.get(job.tab).catch(() => null);
        if (owned?.url === (job.project || project) && owned.status === 'complete' &&
            !job.cancelled && !job.sending) await chrome.tabs.reload(job.tab);
      }
      await delay(300);
    } while (Date.now() < deadline);
    if (!ready?.ready) {
      const reason = ready?.state === 'signed-out' ? 'Sign in to ChatGPT in the paired Edge profile, then resume this upload.' :
        ready?.state === 'existing-conversation' ? 'The upload project opened an existing conversation. Review that tab before resuming; no prompt was sent.' :
        'ChatGPT project readiness timed out after 90 seconds. The same tab is retained; check loading or extension contact before resuming. No prompt was sent.';
      await save(id, 'failed', reason);
      return;
    }
    if (job.cancelled) return;
    const result = await companionMessage(job.tab, {type:'project:send', id, prompt,
      freshUpload:!job.designJob && !job.adJob, reference:job.reference, stage:job.roomStage}, {frameId:0});
    if (job.cancelled) return;
    if (result?.sent && job.sending) {
      await save(id, 'submitted');
    } else if (job.sending) {
      await save(id, 'uncertain', 'Check the new ChatGPT tab for the sent prompt before retrying.');
    } else {
      await save(id, 'failed', result?.reason || 'ChatGPT did not provide an empty project composer and a ready Send button.');
    }
    if (job.roomStage) await stageSent(job,Boolean(result?.sent && job.sending));
  } catch {
    if (job.cancelled) return;
    await save(id, job.sending ? 'uncertain' : 'failed', job.sending
      ? 'Check the new ChatGPT tab for the sent prompt before retrying.'
      : 'Edge could not complete the project handoff.');
    if (job.roomStage) await stageSent(job,false);
  } finally {
    clearInterval(keepAlive);
    pending.delete(id);
  }
}
async function start(message) {
  const {receipt, prompt, staffJob, reference, roomStages} = message;
  if (!suppliedReceipt.test(receipt || '') || !promptIsValid(prompt)) return {accepted:false};
  if(reference && !await verifiedReference(reference))return {accepted:false};
  if(roomStages && (!staffJob || !reference || !validUploadStages(roomStages)))return {accepted:false};
  if (staffJob && !await rememberStaffReceipt(staffJob, receipt, message.senderTab)) return {accepted:false};
  if (pending.has(receipt)) return {accepted:true};
  if (pending.size >= 4) return {accepted:true, busy:true};
  const job = {tab:null, sending:false, staffJob, reference};
  pending.set(receipt, job);
  try {
    const key = keyFor(receipt);
    const state = (await chrome.storage.local.get(key))[key];
    if (['submitted', 'uncertain', 'sending', 'cancelled'].includes(state?.state)) {
      pending.delete(receipt);
      return {accepted:true};
    }
    if(roomStages){
      const stage=roomStages.stages[0];
      job.receipt=receipt;
      job.roomStage={index:0,id:stage.id,marker:stage.marker,anchor:stage.marker};
      const stageKey=uploadStagesKey(receipt);
      // Do not replace the journal after a partial/uncertain earlier stage.
      const existing=(await chrome.storage.local.get(stageKey))[stageKey];
      if(existing){pending.delete(receipt);return {accepted:true};}
      await chrome.storage.local.set({[stageKey]:{job:staffJob,protocol:roomStages,reference,
        index:0,state:'opening',time:Date.now()}});
    }
    await save(receipt, 'opening');
    queue = queue.then(() => run(receipt, roomStages?roomStages.stages[0].prompt:prompt, job)).catch(() => {});
    return {accepted:true};
  } catch {
    pending.delete(receipt);
    return {accepted:false};
  }
}
async function verifiedReference(reference){
  if(reference.type!=='image/webp' || typeof reference.name!=='string' ||
     !reference.name.endsWith('.webp') || /[/\\]/.test(reference.name) ||
     !Number.isInteger(reference.size) || reference.size<1 || reference.size>16*1024*1024 ||
     typeof reference.data!=='string' || reference.data.length>24*1024*1024 ||
     !/^[A-Za-z0-9+/]*={0,2}$/.test(reference.data) || !suppliedReceipt.test(reference.sha256||''))return false;
  try{
    const bytes=Uint8Array.from(atob(reference.data),c=>c.charCodeAt(0));
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
    return bytes.length===reference.size && hash===reference.sha256;
  }catch{return false;}
}
async function uploadReceipt(receipt) {
  const exact = suppliedReceipt.test(receipt || '');
  const key = exact ? keyFor(receipt) : latest;
  const record = (await chrome.storage.local.get(key))[key] || {state:'ready'};
  const active = exact ? pending.has(receipt) : pending.size > 0;
  const version = chrome.runtime.getManifest().version;
  if (record.state === 'sending' && !active) return {
    state:'uncertain', reason:'Check the last ChatGPT tab for the sent prompt.', time:record.time, version,
  };
  if (record.state === 'opening' && !active) return {
    state:'failed', reason:'Edge closed before the prompt was sent. Retry from Product Uploads.', time:record.time, version,
  };
  return {...record, version};
}
async function health(receipt) {
  const record = await uploadReceipt(receipt);
  const ordersState = await chrome.storage.local.get([staffDeviceKey, 'ordersCompanionLast','ordersQueueDiagnostic','ordersProgressOutbox']);
  const orders = {paired: Boolean(ordersState[staffDeviceKey]), last: ordersState.ordersCompanionLast || null,
    diagnostic:ordersState.ordersQueueDiagnostic||null,pending_progress:Array.isArray(ordersState.ordersProgressOutbox)?ordersState.ordersProgressOutbox.length:0};
  const uploadState = await chrome.storage.local.get('staffQueueDiagnostic');
  return {...record, orders, uploads:{diagnostic:uploadState.staffQueueDiagnostic || null}};
}
async function permit(message, sender) {
  const job = pending.get(message.id);
  if (!job || job.cancelled || sender.frameId !== 0 || sender.tab?.id !== job.tab ||
      job.sending) {
    return {ok:false};
  }
  if ((job.roomStage || job.shopifyRecovery) && job.chatUrl) {
    // ChatGPT changes /project into /c/... without replacing the document.
    // MessageSender.url can still name that document's original project URL,
    // or the same conversation without its display slug. Authorise the exact
    // owned tab at its current conversation, rather than rejecting its next turn.
    const current=await chrome.tabs.get(job.tab).catch(()=>null);
    if(job.adJob) {
      const owner=await staffRead(adStorage);
      if(owner?.adRooms && (owner.id!==job.adJob || !adTabMatches(owner,current)))return {ok:false};
    }
    const allowedChat=job.adJob ? adChat : uploadChat;
    const sameConversation=allowedChat.test(sender.url||'') &&
      sender.url.split('/c/')[1]===job.chatUrl.split('/c/')[1];
    if (!allowedChat.test(job.chatUrl) || current?.url!==job.chatUrl ||
        (sender.url!==(job.project || project) && !sameConversation) || job.cancelled || job.sending)
      return {ok:false};
  } else if (sender.url !== (job.project || project)) return {ok:false};
  // Persist the send boundary before returning permission to click. No retry can
  // click again after an interrupted or unconfirmed send.
  if(job.roomStage && !await stagePermit(job))return {ok:false};
  if(job.shopifyRecovery && !await shopifyRecoveryPermit(job))return {ok:false};
  job.sending = true;
  await save(message.id, 'sending');
  return {ok:true};
}
async function backupDraft(message, sender) {
  const job=pending.get(message.id);
  if (!job || job.sending || sender.frameId!==0 || sender.tab?.id!==job.tab ||
      sender.url!==(job.project || project) || typeof message.text!=='string' || !message.text.trim() ||
      message.text.length>1048576) return {ok:false};
  await chrome.storage.local.set({['draft:'+message.id]:{text:message.text, time:Date.now(), project:job.project || project}});
  return {ok:true};
}
function isOsComponent(address) {
  try {
    const url = new URL(address);
    // Streamlit appends streamlitUrl to the component iframe URL.
    return url.origin === osOrigin && url.pathname === osComponentPath && !url.username && !url.password;
  } catch {
    return false;
  }
}
chrome.runtime.onMessage.addListener((message, sender, reply) => {
  let action;
  if(message?.type==='os:cancel-upload' && sender.frameId===0 &&
      sender.url && new URL(sender.url).origin===osOrigin) {
    action=cancelStaffQueueJob(message.id);
  } else
  if(message?.type==='os:wake-uploads' && sender.frameId===0 &&
      sender.url && new URL(sender.url).origin===osOrigin) {
    action=wakeStaffQueue(message.immediate === true).then(()=>({accepted:true}));
  } else
  if(message?.type==='os:wake-designs' && sender.frameId===0 &&
      sender.url && new URL(sender.url).origin===osOrigin) {
    action=designQueueTick().then(()=>({accepted:true}));
  } else
  if (message?.type === 'project:permit') {
    action = permit(message, sender);
  } else if (message?.type === 'project:backup-draft') {
    action = backupDraft(message, sender);
  } else if (message?.type === 'project:design-progress') {
    action = wakeDesignFromTab(sender);
  } else if (message?.type === 'project:blocked' && sender.frameId === 0) {
    action = recordChatBlock(sender, message.code);
  } else if (sender.frameId > 0 && sender.tab && isOsComponent(sender.url)) {
    if (message?.type === 'os:health') action = health(message.receipt);
    if (message?.type === 'os:start') action = start({...message, senderTab:sender.tab.id}).then(result => ({...result, version:chrome.runtime.getManifest().version}));
    if (message?.type === 'os:pair') action = pairStaffQueue(message.token);
    if (message?.type === 'os:wake') action = staffRead(staffDeviceKey).then(async token => {
      if (!token) return {paired:false};
      await ensureStaffAlarm();
      await ensureOrdersAlarm();
      void ordersQueueTick();
      void staffQueueTick();
      return {paired:true};
    });
  }
  if (!action) return;
  action.then(reply, () => reply({error:true}));
  return true;
});
