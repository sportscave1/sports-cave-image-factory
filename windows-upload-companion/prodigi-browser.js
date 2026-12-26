'use strict';

// Only server-issued exact drafts. No API key, supplier requests or Submit click.
let prodigiBrowserTransfer = null;
const ordersDelay = ms => new Promise(resolve => setTimeout(resolve,ms));
async function prodigiReadFetch(url,options,phase='readback') {
  const deadline=Date.now()+150000;
  for(let attempt=0;attempt<3;attempt++){
    const remaining=deadline-Date.now();if(remaining<=0)throw Error('Saved-state verification deadline exceeded.');
    try{
      const response=await fetch(url,{...options,signal:AbortSignal.timeout(remaining)});
      if(response.ok||![429,502,503,504].includes(response.status)||attempt===2)return response;
    }catch(error){if(attempt===2)throw error;}
    if(typeof ordersProgressRetry==='function')ordersProgressRetry(attempt+1,1000*2**attempt);
    else if(typeof ordersProgressStage==='function')ordersProgressStage('retrying');
    await chrome.storage.local.set({ordersRetry:{stage:phase,attempt:attempt+1,next_at:Date.now()+1000*2**attempt}});
    await ordersDelay(1000*2**attempt);
    if(typeof ordersProgressStage==='function')ordersProgressStage(phase);
  }
}
function prodigiOrderAddress(address,expected) {
  try {
    const actual=new URL(address),pinned=new URL(expected);
    return actual.origin===pinned.origin && actual.pathname===pinned.pathname && !actual.hash &&
      !actual.username&&!actual.password&&Array.from(actual.searchParams.keys()).every(
        key=>['imageLibraryType','imageLibraryFileType'].includes(key));
  } catch {return false;}
}
function prodigiLoginAddress(address,expected) {
  try {
    const actual=new URL(address),pinned=new URL(expected);
    const redirects=actual.searchParams.getAll('redirect');
    return actual.origin===pinned.origin && !actual.username && !actual.password && !actual.hash &&
      actual.pathname==='/login' && redirects.length===1 &&
      Array.from(actual.searchParams.keys()).every(key=>key==='redirect') &&
      redirects[0]===pinned.pathname;
  } catch {return false;}
}
function prodigiSignInRequired() {
  return Object.assign(Error('Prodigi sign-in expired. Sign into Prodigi in Edge, then recheck this same order to resume. No supplier action was repeated.'),
    {code:'PRODIGI_SIGNIN_REQUIRED',prodigiStage:'signin'});
}
async function prodigiOpenTab(url,active) {
  try{return await chrome.tabs.create({url,active});}
  catch(error){
    // A background Edge worker can be alive without a current browser window.
    // Create just the pinned page, never adopt a tab from a different window.
    if(!/^No current window\.?$/i.test(error.message||'')||!chrome.windows?.create)throw error;
    let created;
    try{created=await chrome.windows.create({url,type:'normal',focused:false,incognito:false});}
    catch{throw Error('Prodigi worker window unavailable.');}
    const tab=created?.tabs?.[0];
    if(!Number.isInteger(created?.id)||created.id<0||created.incognito||created.tabs?.length!==1||
       !Number.isInteger(tab?.id)||tab.id<0||tab.windowId!==created.id||tab.incognito||
       !prodigiOrderAddress(tab.pendingUrl||tab.url,url))
      throw Error('Could not verify the new Prodigi worker tab.');
    return tab;
  }
}
async function prodigiWorkerTab(plan,replaceStale=false,expectedTabId,preserveNavigated=false) {
  // Reuse only tabs this worker created. Never navigate or claim a user's tab.
  const saved=(await chrome.storage.local.get('ordersWorkerTabs')).ordersWorkerTabs||{};
  const id=saved[plan.order_url];
  if(Number.isInteger(id)) {
    try {const tab=await chrome.tabs.get(id);
      if(prodigiLoginAddress(tab.url,plan.order_url))throw prodigiSignInRequired();
      if(replaceStale&&id!==expectedTabId)throw Error('The worker order tab ownership changed before fresh-page recovery.');
      if(replaceStale&&!preserveNavigated&&!prodigiOrderAddress(tab.url,plan.order_url))throw Error('The worker order tab changed before fresh-page recovery.');
      if(!replaceStale&&prodigiOrderAddress(tab.url,plan.order_url))return {...tab,ordersReused:true};
    } catch(error) {if(replaceStale||error.code==='PRODIGI_SIGNIN_REQUIRED')throw error;}
  }
  if(replaceStale&&!Number.isInteger(id))throw Error('The owned worker tab is unavailable for fresh-page recovery.');
  const tab=await prodigiOpenTab(plan.order_url,replaceStale);
  const latest=(await chrome.storage.local.get('ordersWorkerTabs')).ordersWorkerTabs||{};
  if(replaceStale&&latest[plan.order_url]!==expectedTabId)
    throw Error('The worker order tab ownership changed while opening recovery.');
  const entries=Object.entries(latest).filter(([url])=>url!==plan.order_url).slice(-19);
  await chrome.storage.local.set({ordersWorkerTabs:Object.fromEntries([...entries,[plan.order_url,tab.id]])});
  return {...tab,ordersReused:false};
}
async function prodigiReadyProbe(id,timeout=1500) {
  let timer;
  try{return await Promise.race([chrome.tabs.sendMessage(id,{type:'prodigi:ready'}),
    new Promise((_,reject)=>{timer=setTimeout(()=>reject(Object.assign(Error('Worker page is sleeping or unavailable.'),{code:'PRODIGI_READY_TIMEOUT'})),timeout);})]);}
  finally{clearTimeout(timer);}
}
async function prodigiRestoreOwnedWindow(tab,orderUrl) {
  if(!chrome.windows?.get||!chrome.windows?.update)return;
  const current=await chrome.tabs.get(tab.id);
  const saved=(await chrome.storage.local.get('ordersWorkerTabs')).ordersWorkerTabs||{};
  if(saved[orderUrl]===tab.id&&prodigiLoginAddress(current.url,orderUrl))throw prodigiSignInRequired();
  if(!orderUrl||saved[orderUrl]!==tab.id||!prodigiOrderAddress(current.url,orderUrl))
    throw Object.assign(Error('The worker order tab changed before wake-up.'),{prodigiOwnershipLost:true});
  if(!Number.isInteger(current.windowId))return;
  const window=await chrome.windows.get(current.windowId);
  if(window.state!=='minimized')return;
  // Activating a tab leaves a minimized window unrendered. Restore only this
  // exact owned supplier window, without taking focus from the user's work.
  const latest=await chrome.tabs.get(tab.id);
  const owners=(await chrome.storage.local.get('ordersWorkerTabs')).ordersWorkerTabs||{};
  if(owners[orderUrl]!==tab.id||latest.windowId!==current.windowId||!prodigiOrderAddress(latest.url,orderUrl))
    throw Object.assign(Error('The worker order tab changed before wake-up.'),{prodigiOwnershipLost:true});
  await chrome.windows.update(current.windowId,{state:'normal',focused:false});
}
async function prodigiWakeOwnedTab(tab,orderUrl,foreground=false) {
  // Waking is not navigation or supplier authority. Recheck ownership and URL.
  const saved=(await chrome.storage.local.get('ordersWorkerTabs')).ordersWorkerTabs||{};
  const current=await chrome.tabs.get(tab.id);
  if(orderUrl&&saved[orderUrl]===tab.id&&prodigiLoginAddress(current.url,orderUrl))throw prodigiSignInRequired();
  if(!orderUrl||saved[orderUrl]!==tab.id||!prodigiOrderAddress(current.url,orderUrl))
    throw Object.assign(Error('The worker order tab changed before wake-up.'),{prodigiOwnershipLost:true});
  await prodigiRestoreOwnedWindow(tab,orderUrl);
  await chrome.tabs.update(tab.id,{active:true,autoDiscardable:false});
  if(foreground){
    // An occluded window can acknowledge tab activation yet never render.
    // Escalate once, only for the active, still-owned QA inspection.
    const owners=(await chrome.storage.local.get('ordersWorkerTabs')).ordersWorkerTabs||{};
    const latest=await chrome.tabs.get(tab.id);
    if(owners[orderUrl]!==tab.id||latest.active!==true||!Number.isInteger(latest.windowId)||
       latest.windowId!==current.windowId||latest.url!==orderUrl||!foreground())
      throw Error('The worker order tab changed before foreground inspection.');
    await chrome.windows.update(latest.windowId,{focused:true});
  }
}
function prodigiUploadWake(plan,tab) {
  // One wake after processing has stalled, without navigation, another upload,
  // or a Save. The ownership/URL fence is rechecked immediately before waking.
  let timer=setTimeout(()=>{timer=null;void prodigiWakeOwnedTab(tab,plan.order_url).catch(()=>{});},30000);
  return ()=>{if(timer!==null)clearTimeout(timer);timer=null;};
}
async function prodigiWaitForPage(tab,refresh=false,attempts=60,orderUrl) {
  let previousPage,reloaded=false;
  let woke=false;
  async function probe(){
    try{
      if(orderUrl){
        const saved=(await chrome.storage.local.get('ordersWorkerTabs')).ordersWorkerTabs||{};
        const current=await chrome.tabs.get(tab.id);
        if(saved[orderUrl]===tab.id&&prodigiLoginAddress(current.url,orderUrl))throw prodigiSignInRequired();
      }
      return await prodigiReadyProbe(tab.id);
    }
    catch(error){
      if(error.code==='PRODIGI_SIGNIN_REQUIRED'){error.prodigiOwnershipLost=true;throw error;}
      // Edge may freeze a background content script indefinitely. One targeted
      // wake keeps the probe bounded without touching user-owned tabs/settings.
      if(error.code==='PRODIGI_READY_TIMEOUT'&&!woke&&orderUrl){
        try{await prodigiWakeOwnedTab(tab,orderUrl);woke=true;}
        catch(changed){changed.prodigiOwnershipLost=true;throw changed;}
      }
      throw error;
    }
  }
  if(refresh&&tab.ordersReused){
    try{previousPage=(await probe())?.page_instance;}catch(error){if(error.prodigiOwnershipLost)throw error;}
    if(typeof previousPage!=='string'||!previousPage){
      previousPage=undefined;
      for(let n=0;n<5&&!previousPage;n++){
        try{const identity=(await probe())?.page_instance;
          if(typeof identity==='string'&&identity)previousPage=identity;
        }catch(error){if(error.prodigiOwnershipLost)throw error;}
        if(!previousPage&&n>=2&&!woke&&orderUrl){await prodigiWakeOwnedTab(tab,orderUrl);woke=true;}
        if(!previousPage)await ordersDelay(1000);
      }
      // A frozen/orphaned content script cannot prove a reload is a new page.
      // Preserve it and let the authorised caller use one fresh owned context.
      if(!previousPage)return false;
    }
    // The image library can leave allowed filter parameters in the owned tab.
    // QA pins the clean detail URL; a reload alone would preserve those filters.
    let current=tab;
    if(orderUrl){
      const saved=(await chrome.storage.local.get('ordersWorkerTabs')).ordersWorkerTabs||{};
      current=await chrome.tabs.get(tab.id);
      if(saved[orderUrl]===tab.id&&prodigiLoginAddress(current.url,orderUrl))throw prodigiSignInRequired();
      if(saved[orderUrl]!==tab.id||!prodigiOrderAddress(current.url,orderUrl))
        throw Error('The worker order tab changed before refresh.');
    }
    if(orderUrl&&current.url!==orderUrl)await chrome.tabs.update(tab.id,{url:orderUrl});
    else await chrome.tabs.reload(tab.id);
    reloaded=true;
  }
  for(let n=0;n<attempts;n++){
    try{const state=await probe();
      if(state?.ready&&(!reloaded||(typeof state.page_instance==='string'&&state.page_instance!==previousPage)))return true;
    }catch(error){if(error.prodigiOwnershipLost)throw error;}
    // A missing receiver or a responsive Loading page does not hit the probe
    // timeout. Wake this owned exact tab once after bounded unsuccessful probes.
    if(n>=2&&!woke&&orderUrl){await prodigiWakeOwnedTab(tab,orderUrl);woke=true;}
    await ordersDelay(1000);
  }
  return false;
}
async function prodigiReadyOwnedPage(plan,tab,refresh,attempts){
  if(plan.preserve_existing_editor===true&&tab.ordersReused){
    // Preserve the previous editor and its unsaved work. The server verified
    // the saved target is empty; a replacement gets its own owned browser tab.
    const fresh=await prodigiWorkerTab(plan,true,tab.id,true);
    if(prodigiBrowserTransfer)prodigiBrowserTransfer.tab=fresh.id;
    return await prodigiWaitForPage(fresh,false,attempts,plan.order_url)?fresh:null;
  }
  let preserveNavigated=false,ownershipError;
  try{if(await prodigiWaitForPage(tab,refresh,attempts,plan.order_url))return tab;}
  catch(error){
    const canReplace=plan.kind==='product'||plan.selected_empty_product===true||
      plan.fresh_empty_item===true||plan.replace_artwork===true;
    if(!canReplace||!error.prodigiOwnershipLost||error.code==='PRODIGI_SIGNIN_REQUIRED')throw error;
    preserveNavigated=true;ownershipError=error;
  }
  // No supplier action has started. Use a new browser context once rather than
  // repeatedly reloading an unresponsive owned tab. Preserve the old tab.
  const allowed=plan.kind==='product'||(plan.kind==='qa'&&plan.fresh_saved_order===true)||
    plan.selected_empty_product===true||plan.fresh_empty_item===true||plan.replace_artwork===true;
  if(!allowed){if(ownershipError)throw ownershipError;return null;}
  if(!tab.ordersReused&&!preserveNavigated)return null;
  const fresh=await prodigiWorkerTab(plan,true,tab.id,preserveNavigated);
  if(prodigiBrowserTransfer)prodigiBrowserTransfer.tab=fresh.id;
  if(await prodigiWaitForPage(fresh,false,attempts,plan.order_url))return fresh;
  return null;
}

function prodigiPlanValid(plan) {
  if(plan?.hold_required!==undefined&&(plan.hold_required!==true||plan.environment!=='live'||
    plan.kind!==undefined||plan.exact_item!==true||!plan.reference||!/^prodigi_prepare:[1-9][0-9]*$/.test(plan.key)||
    !/^[A-Za-z0-9_-]{43}$/.test(plan.token)||!/^[A-Za-z0-9-]{1,100}$/.test(plan.item_id)))return false;
  if(plan?.api_original_fallback!==undefined&&(plan.api_original_fallback!==true||plan.environment!=='live'||
    plan.kind!==undefined||plan.exact_item!==true||plan.retain_original!==true||
    !/^prodigi_prepare:\d+$/.test(plan.key)||!/^[A-Za-z0-9_-]{43}$/.test(plan.token)||
    !/^[A-Za-z0-9-]{1,100}$/.test(plan.item_id)||!plan.library_asset_id))return false;
  if(plan?.api_quality_verified!==undefined&&(plan.api_quality_verified!==true||plan.kind!=='qa'||plan.environment!=='live'))return false;
  if(plan?.retain_original!==undefined&&(plan.retain_original!==true||plan.environment!=='live'||plan.kind!==undefined))return false;
  if(plan?.fresh_split_retry!==undefined&&(plan.kind!=='merge-add'||plan.environment!=='live'||
     typeof plan.fresh_split_retry!=='boolean'))return false;
  if(plan?.lease_required!==undefined&&(plan.lease_required!==true||
    ![undefined,'product','qa'].includes(plan.kind)||plan.environment!=='live'))return false;
  const host=plan?.environment==='sandbox'?'sandbox-beta-dashboard.pwinty.com':
    plan?.environment==='live'?'dashboard.prodigi.com':null;
  if(plan?.fresh_empty_item!==undefined&&(plan.fresh_empty_item!==true||host!=='dashboard.prodigi.com'||
    plan.kind!==undefined||plan.exact_item!==true||plan.replace_artwork!==undefined||
    !/^prodigi_prepare:\d+$/.test(plan.key)||!/^[A-Za-z0-9_-]{43}$/.test(plan.token)||
    !/^[A-Za-z0-9-]{1,100}$/.test(plan.item_id)))return false;
  if(plan?.library_asset_id!==undefined&&((plan.fresh_empty_item!==true&&plan.api_original_fallback!==true)||
    !/^[A-Za-z0-9-]{1,100}$/.test(plan.library_asset_id)))return false;
  if(plan?.preserve_existing_editor!==undefined&&(plan.preserve_existing_editor!==true||plan.fresh_empty_item!==true))return false;
  if(plan?.fresh_saved_order!==undefined && (plan.fresh_saved_order!==true || host!=='dashboard.prodigi.com' || plan.kind!=='qa'))return false;
  if(plan?.item_only!==undefined && (plan.item_only!==true || plan.kind!=='qa' || plan.exact_item!==true || plan.items!==undefined ||
    !/^[A-Za-z0-9-]{1,100}$/.test(plan.item_id)))return false;
  if(plan?.selected_empty_product!==undefined && (plan.selected_empty_product!==true || host!=='dashboard.prodigi.com' ||
    plan.kind!==undefined || plan.exact_item!==true || plan.replace_artwork!==undefined ||
    !/^prodigi_prepare:\d+$/.test(plan.key) || !/^[A-Za-z0-9_-]{43}$/.test(plan.token) ||
    !/^[A-Za-z0-9-]{1,100}$/.test(plan.item_id)))return false;
  if(plan?.kind==='merge-hold')return Boolean(host==='dashboard.prodigi.com'&&/^[A-Za-z0-9-]{1,100}$/.test(plan.order_id)&&
    plan.order_url===`https://${host}/orders/${plan.order_id}/detail`&&/^mergehold:prodigi_merge:[a-f0-9]{32}$/.test(plan.key)&&
    /^[A-Za-z0-9_-]{43}$/.test(plan.token)&&/^[a-f0-9]{64}$/.test(plan.sha256)&&typeof plan.reference==='string');
  if(plan?.replace_artwork!==undefined && (plan.replace_artwork!==true||host!=='dashboard.prodigi.com'||plan.exact_item!==true||
    !/^prodigi_prepare:\d+$/.test(plan.key)||!/^[A-Za-z0-9_-]{43}$/.test(plan.token)||!/^[A-Za-z0-9-]{1,100}$/.test(plan.item_id)))return false;
  if(plan?.kind==='qa' && plan.items!==undefined && (!Array.isArray(plan.items)||plan.items.length<2||plan.items.length>100||
    plan.exact_item!==true||new Set(plan.items.map(r=>r?.item_id)).size!==plan.items.length||
    !plan.items.some(r=>r?.item_id===plan.item_id&&r.sku===plan.sku&&r.colour===plan.colour)||
    plan.items.some(r=>!r||(r.api_quality_verified!==undefined&&r.api_quality_verified!==true)||!/^[A-Za-z0-9-]{1,100}$/.test(r.item_id)||!/^GLOBAL-(CFP|FAP)-A[1-4]$/.test(r.sku)||
      !(r.sku.startsWith('GLOBAL-FAP-')?r.colour==='':['Black','Natural','White'].includes(r.colour)))))return false;
  if(plan?.kind==='product'||plan?.kind==='merge-add')return Boolean(host==='dashboard.prodigi.com' && /^[A-Za-z0-9-]{1,100}$/.test(plan.order_id) && (plan.kind==='merge-add'||/^[A-Za-z0-9-]{1,100}$/.test(plan.item_id)) && plan.order_url===`https://${host}/orders/${plan.order_id}/detail` && (plan.kind==='merge-add'?/^merge:prodigi_merge:[a-f0-9]{32}$/:/^product:prodigi_prepare:\d+$/).test(plan.key) && /^[A-Za-z0-9_-]{43}$/.test(plan.token) && /^[a-f0-9]{64}$/.test(plan.sha256) && /^GLOBAL-(CFP|FAP)-A[1-4]$/.test(plan.sku) && (plan.sku.startsWith('GLOBAL-FAP-')?plan.colour==='':['Black','Natural','White'].includes(plan.colour)) && typeof plan.reference==='string');
  if(plan?.kind==='qa')return Boolean(host==='dashboard.prodigi.com' && plan.environment==='live' && /^[A-Za-z0-9-]{1,100}$/.test(plan.order_id) && plan.order_url===`https://${host}/orders/${plan.order_id}/detail` && /^prodigi_prepare:\d+$/.test(plan.key) && /^[A-Za-z0-9_-]{43}$/.test(plan.token) && typeof plan.reference==='string' && typeof plan.sku==='string' && typeof plan.colour==='string' && ['standard','express'].includes(plan.shipping_intent) && plan.branding_set==='SC EDITION BRANDING');
  return Boolean(host && (plan.kind===undefined||plan.kind==='certificate') && /^[A-Za-z0-9-]{1,100}$/.test(plan.order_id) &&
    plan.order_url===`https://${host}/orders/${plan.order_id}/detail` &&
    (plan.kind==='certificate'?/^https:\/\/sports-cave-image-factory\.onrender\.com\/api\/prodigi-document\/[A-Za-z0-9_-]{43}$/:/^https:\/\/sports-cave-image-factory\.onrender\.com\/api\/prodigi-artwork\/[A-Za-z0-9_-]{43}$/).test(plan.artwork_url) &&
    /^[a-f0-9]{64}$/.test(plan.sha256) && Number.isSafeInteger(plan.bytes) && plan.bytes>0 && plan.bytes<=128*1024*1024 &&
    (plan.kind==='certificate'?/^SC-\d+-certificate-[a-f0-9]{16}\.pdf$/:plan.api_original_fallback?
      /^SC-API-\d+-[a-f0-9]{24}-(?:[a-f0-9-]{8}|initial)$/:/^SC-\d+-[a-f0-9]{16}-[a-f0-9]{8}\.jpg$/).test(plan.filename) && typeof plan.reference==='string');
}
async function prodigiQAReceipt(plan,action,evidence=null,error='') {
  const token=(await chrome.storage.local.get('staffQueueCredential')).staffQueueCredential;
  if(!token)throw Error('Desktop pairing unavailable.');
  const requestFetch=action==='finish'?prodigiReadFetch:fetch;
  const response=await requestFetch(osOrigin+'/api/orders-companion/qa/'+action,{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify({key:plan.key,token:plan.token,evidence,...(error?{error}: {})}),credentials:'omit',signal:AbortSignal.timeout(150000)});
  if(!response.ok)throw Error('The pinned QA receipt could not be verified.');return response.json();
}
async function prodigiReceipt(plan,action,stage='readback',error='',errorCode='',assetId='') {
  if(plan.kind==='qa')return prodigiQAReceipt(plan,action,null,error?('QA '+stage+': '+String(error)).slice(0,240):'Interrupted QA; recheck the saved order without repeating an upload.');
  const token=(await chrome.storage.local.get('staffQueueCredential')).staffQueueCredential;
  if(!token) throw Error('Desktop pairing is unavailable.');
  const requestFetch=action==='finish'&&!['merge-add','merge-hold'].includes(plan.kind)?prodigiReadFetch:fetch;
  const response=await requestFetch(osOrigin+'/api/orders-companion/browser/'+action,{
    method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
    body:JSON.stringify({key:plan.key,token:plan.token,...(action==='permit'?{sha256:plan.sha256,...(plan.hold_required?{held_order:plan.order_id}:{}),...(assetId?{asset_id:assetId}:{})}:{stage,...(error?{error:String(error).slice(0,240)}:{}),...(errorCode?{error_code:errorCode}:{})})}),credentials:'omit',signal:AbortSignal.timeout(150000)});
  if(!response.ok) throw Error('The exact draft could not be verified.');
  return response.json();
}
async function prodigiResumeCompletion(plan) {
  const done=plan.ordersCompletion;
  const interrupted=plan.kind===undefined&&!done;
  const result=plan.kind==='qa'&&done?
    await prodigiQAReceipt(plan,'finish',done.evidence??null,done.error||''):
    await prodigiReceipt(plan,'finish',done?.stage||(interrupted?'open':'readback'),done?.error||
      (interrupted?'The supplier browser response was interrupted. Verify the saved order before continuing.':''),done?.error_code||'');
  await chrome.storage.local.remove('ordersBrowserPending');
  return result;
}
async function prodigiBrowserRun(plan) {
  if(!prodigiPlanValid(plan)) throw Error('Orders browser handoff rejected.');
  await chrome.storage.local.set({ordersBrowserPending:plan});
  if(typeof ordersProgressBegin==='function')ordersProgressBegin(plan);
  const progressTimer=typeof ordersProgressSend==='function'?setInterval(()=>void ordersProgressSend(),10000):null;
  let stage='download';if(typeof ordersProgressStage==='function')ordersProgressStage(plan.kind==='qa'?'open':plan.kind==='product'?'product':'download');
  let finishing=false;
  async function complete(stage,error='',evidence=null,errorCode=''){
    finishing=true;
    const pending={...plan,ordersCompletion:{stage,error,evidence,...(errorCode?{error_code:errorCode}:{})}};
    await chrome.storage.local.set({ordersBrowserPending:pending});
    return prodigiResumeCompletion(pending);
  }
  try {
    if(plan.lease_required===true){
      if(typeof ordersExecutionBegin!=='function')throw Error('Browser execution acknowledgement is unavailable.');
      await ordersExecutionBegin(plan);
    }
    if(plan.kind==='qa'||plan.kind==='product'||plan.kind==='merge-add'||plan.kind==='merge-hold'){
      stage='open';
      let tab=await prodigiWorkerTab(plan);prodigiBrowserTransfer={plan,bytes:new Uint8Array(),tab:tab.id,stage:'open'};
      // A pre-permit timeout may leave an open picker. Preserve that tab and
      // its editor. Only a new server-verified split claim may start fresh.
      if(plan.kind==='merge-add'&&plan.fresh_split_retry===true&&tab.ordersReused){
        tab=await prodigiWorkerTab(plan,true,tab.id);
        prodigiBrowserTransfer.tab=tab.id;
      }
      let refresh=plan.kind==='product'||(plan.kind==='qa'&&plan.fresh_saved_order===true);
      if(plan.kind==='merge-hold'&&tab.ordersReused){
        const state=await chrome.tabs.sendMessage(tab.id,{type:'prodigi:ready'});
        if(state?.busy!==false)throw Error('Close the unsaved duplicate-order editor before holding it.');
        refresh=true; // current pause controls; never reload an open duplicate editor
      }
      // Read verified persisted artwork, not a leftover post-Save editor.
      tab=await prodigiReadyOwnedPage(plan,tab,refresh,30);
      if(!tab)throw Error('The exact Prodigi order page did not become ready; check its loading or sign-in state.');
      stage=plan.kind==='qa'?'qa':'product';
      const message={type:plan.kind==='merge-hold'?'prodigi:merge-hold':plan.kind==='merge-add'?'prodigi:merge-add':plan.kind==='product'?'prodigi:product':'prodigi:qa',plan:{...plan,progress:typeof ordersProgressStage==='function'}};
      const result=typeof prodigiSigninHandoff==='function'?await prodigiSigninHandoff(plan,tab,message):await chrome.tabs.sendMessage(tab.id,message);
      if(result?.error&&typeof prodigiSigninNeeded==='function'&&await prodigiSigninNeeded(plan,Error(result.error))){
        finishing=true; // The sign-in outbox owns recovery until acknowledged.
        return await prodigiPauseForSignin(plan);
      }
      return await complete(result?.stage||'product',result?.error||'',result?.evidence||null);
    }
    const file=await prodigiReadFetch(plan.artwork_url,{credentials:'omit',redirect:'error',signal:AbortSignal.timeout(150000)},'download');
    if(!file.ok || (file.headers.get('content-length') && Number(file.headers.get('content-length'))!==plan.bytes))
      throw Error('The pinned JPG is unavailable.');
    const bytes=new Uint8Array(await file.arrayBuffer());
    if(bytes.length!==plan.bytes) throw Error('The JPG byte count changed.');
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('');
    if(hash!==plan.sha256) throw Error('The numbered JPG checksum changed.');
    stage='open';if(typeof ordersProgressStage==='function')ordersProgressStage('open');
    let tab=await prodigiWorkerTab(plan);
    prodigiBrowserTransfer={plan,bytes,tab:tab.id,stage:'open'};
    // Only a server-verified empty item may clear a product-selection shell.
    tab=await prodigiReadyOwnedPage(plan,tab,plan.selected_empty_product===true||plan.fresh_empty_item===true||plan.replace_artwork===true,60);
    if(!tab) {stage='readiness';throw Error('The exact Prodigi order page did not become ready; check its loading or sign-in state.');}
    const stopWake=prodigiUploadWake(plan,tab);
    let result;
    try{const message={type:'prodigi:upload',plan:{...plan,progress:typeof ordersProgressStage==='function'}};
      result=typeof prodigiSigninHandoff==='function'?await prodigiSigninHandoff(plan,tab,message):await chrome.tabs.sendMessage(tab.id,message);}
    finally{stopWake();}
    stage=result?.stage||'page';
    if(!result?.saved) throw Error(result?.error||'The companion stopped before a confirmed artwork Save.');
    return await complete(stage);
  } catch(error) {
    if(finishing)throw error; // Keep the exact completion/evidence until acknowledged.
    // The server records an auth wait before the browser navigates to login.
    // A consumed permit will resume through independent readback, never replay.
    if(typeof prodigiSigninNeeded==='function'&&await prodigiSigninNeeded(plan,error))
      return await prodigiPauseForSignin(plan);
    stage=error.prodigiStage||prodigiBrowserTransfer?.stage||stage;
    // Lost responses cannot prove a pre-click failure, even if the last
    // progress event preceded Select. Keep owner reset out of this path.
    if(plan.kind==='product'&&stage==='product-select')stage='product-readback';
    // Read back this same item; never repeat an uncertain Save or upload.
    return await complete(stage,plan.kind==='qa'?('QA '+stage+': '+String(error.message||'Browser handoff interrupted')).slice(0,240):String(error.message||'Browser handoff interrupted'),null,
      plan.kind===undefined&&stage==='download'&&error.code==='EXECUTION_UNAVAILABLE'?'EXECUTION_UNAVAILABLE':'');
  } finally {
    prodigiBrowserTransfer=null;
    if(typeof ordersExecutionEnd==='function')ordersExecutionEnd();
    if(progressTimer!==null)clearInterval(progressTimer);
    if(typeof ordersProgressEnd==='function')ordersProgressEnd();
  }
}
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  const job=prodigiBrowserTransfer;
  if(!job || sender.frameId!==0 || sender.tab?.id!==job.tab || !prodigiOrderAddress(sender.url,job.plan.order_url)) return;
  if(message?.type==='prodigi:progress'&&typeof message.stage==='string'){
    if(/^(page|row|editor|reset-image|picker|transfer|uploaded|orientation|permit|save|product|product-search|product-select|product-readback|product-row|shipping|inserts|tax-declaration)$/.test(message.stage))job.stage=message.stage;
    if(typeof ordersProgressStage==='function')ordersProgressStage(message.stage);
    reply({ok:true});return;
  }
  if(message?.type==='prodigi:inspect-wake'&&job.plan.kind==='qa'&&!job.plan.item_only&&
     sender.url===job.plan.order_url&&job.stage==='inserts'){
    // Only the current top frame can wake its own pinned supplier tab.
    const foreground=message.foreground===true&&!job.insertForegroundUsed;
    if(foreground)job.insertForegroundUsed=true;
    prodigiWakeOwnedTab({id:job.tab},job.plan.order_url,foreground&&
      (()=>job===prodigiBrowserTransfer&&job.stage==='inserts')).then(
      ()=>reply({ready:job===prodigiBrowserTransfer&&job.stage==='inserts'}),
      ()=>reply({ready:false}));
    return true;
  }
  if(message?.type==='prodigi:qa-permit'&&job.plan.kind==='qa'){prodigiQAReceipt(job.plan,'permit',message.evidence).then(reply,()=>reply({error:true}));return true;}
  if(message?.type==='prodigi:chunk') {
    if(typeof ordersExecutionState!=='undefined'&&ordersExecutionState?.lost){reply({error:true});return;}
    const offset=message.offset;
    if(!Number.isSafeInteger(offset)||offset<0||offset>=job.bytes.length||offset%262144) {reply({error:true});return;}
    const chunk=job.bytes.subarray(offset,Math.min(offset+262144,job.bytes.length));
    let binary=''; for(let n=0;n<chunk.length;n+=8192) binary+=String.fromCharCode(...chunk.subarray(n,n+8192));
    reply({base64:btoa(binary)});return;
  }
  if(message?.type==='prodigi:permit') {
    if(job.plan.hold_required&&message.held_order!==job.plan.order_id){reply({error:true});return;}
    if(message.sha256!==job.plan.sha256) {reply({error:true});return;}
    if(job.plan.retain_original&&message.asset_id!==undefined&&
      !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(message.asset_id||'')){reply({error:true});return;}
    // The catalogue can be ready in a throttled background tab. Make the
    // owned order active before spending the permit, not after a lost click.
    const ready=job.plan.kind==='product'?prodigiWakeOwnedTab({id:job.tab},job.plan.order_url):Promise.resolve();
    ready.then(()=>{
      if(job!==prodigiBrowserTransfer)throw Error('Expired supplier handoff.');
      return prodigiReceipt(job.plan,'permit','readback','','',job.plan.retain_original?message.asset_id:'');
    }).then(reply,()=>reply({error:true}));return true;
  }
});
