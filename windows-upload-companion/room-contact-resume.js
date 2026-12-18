// Isolated, read-only chat recovery. No prompt, Send permit, staff job or tab adoption.
async function recoverLostRoom(){
  if(!groupReady || groupPaused || groupReload || groupBusy())return;
  const token=await staffRead(staffDeviceKey);
  if(!token)return;
  const request=async(control,fields={})=>{
    if(groupPaused || groupReload || token!==await staffRead(staffDeviceKey))return {};
    const response=await groupFetch(osOrigin+'/api/staff-product-uploads/tick',{
      method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
      credentials:'omit',redirect:'error',signal:AbortSignal.timeout(60000),
      body:JSON.stringify({control,...fields})});
    return response.ok?response.json():{};
  };
  const {offer}=await request('room-offer');
  if(!offer || groupPaused || groupReload || groupBusy())return;
  const {ticket,chat,incident,anchor,path}=offer;
  if(!ticket || ticket.index!==2 || ticket.role!=='living-room' || ticket.failure!=='plate_only' ||
     !uploadChat.test(chat) || !queueId.test(incident) || !queueId.test(ticket.job) ||
     !/^[a-f0-9]{32}$/.test(ticket.nonce) || !/^SC_UPLOAD_STAGE: [a-f0-9]{64}$/.test(anchor))return;
  const key='contactRoom:'+incident, fields={offer,incident}, marker='SC_UPLOAD_STAGE: '+ticket.nonce.repeat(2);
  const prior=await staffRead(key);
  if(prior && (prior.nonce!==ticket.nonce || ['verified','review'].includes(prior.state)))return;
  const note=state=>staffWrite(key,{nonce:ticket.nonce,state,at:Date.now()});
  const native=(receipt_only,bytes)=>chrome.runtime.sendNativeMessage('au.com.sportscave.mockup_studio',
    {empty_room:{ticket,path,receipt_only,bytes}});
  const accept=async result=>{
    if(result?.state!=='saved' || result.receipt?.ticket?.nonce!==ticket.nonce ||
       result.receipt.qa!==true || result.receipt.empty_frame!==true)return false;
    await note('saved');
    const status=await request('room-receipt',{...fields,receipt:result.receipt});
    if(status.verified)await note('verified');
    return true;
  };
  placingRooms.add(ticket.nonce);
  try {
    const check=await request('room-prepare',fields);
    if(check.ready!==true || groupPaused || groupReload)return;
    // A lost reply after native dispatch must only recover the signed-off file.
    if(prior?.state==='placing' || prior?.state==='saved' || check.receipt_only){
      if(!await accept(await native(true)))await note('review');
      return;
    }
    // Open the exact server-bound conversation in a new, background, queue-owned
    // tab. Never refresh or post into an existing tab that may have a user draft.
    const tabKey=key+':tab';
    let tabId=(await groupSession.get(tabKey))[tabKey];
    let tab=tabId && await groupTabs.get(tabId).catch(()=>null);
    if(!tab){
      tab=await groupTabs.create({url:chat,active:false});
      await groupSession.set({[tabKey]:tab.id});
    }
    const current=async()=>{
      const live=await groupTabs.get(tab.id).catch(()=>null);
      return live && live.url===chat && !live.pendingUrl && !live.discarded && !groupPaused && !groupReload;
    };
    const page=op=>companionMessage(tab.id,{type:'project:empty-room',op,marker,chatUrl:chat,
      anchor,reserved:ticket.nonce},{frameId:0}).catch(()=>null);
    await note('reading');
    for(let i=0;i<25;i++){
      await delay(1200);
      if(groupPaused || groupReload)return;
      if(!await current())continue;
      const image=await page('collect');
      if(image?.state==='review'){await note('review');return;}
      if(image?.state!=='image' || !image.bytes || typeof image.bytes!=='string')continue;
      const gate=await request('room-prepare',fields);
      if(gate.ready!==true || gate.receipt_only || !await current() ||
         (await page('check'))?.state!=='bound' || !await current())return;
      await note('placing');
      const result=await native(false,image.bytes);
      if(result?.state==='busy'){await note('busy');return;}
      if(!await accept(result))await note('review');
      return;
    }
  } finally {
    placingRooms.delete(ticket.nonce);
  }
}

if(typeof groupRole!=='undefined' && groupRole==='uploads'){
  let checkingLostRoom=false;
  const checkLostRoom=async()=>{
    if(checkingLostRoom)return;
    checkingLostRoom=true;
    try {await recoverLostRoom();}
    catch {await staffDiagnostic('room-contact-check-deferred').catch(()=>{});}
    finally {checkingLostRoom=false;}
  };
  setTimeout(checkLostRoom,7500);
  setInterval(checkLostRoom,45000);
}
