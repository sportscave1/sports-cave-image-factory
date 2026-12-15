// A ticket is never a permit to submit twice. Persist intent before clicking.
async function runEmptyRoom(local,record,key,status){
  const t=status.room_ticket, stage=record.protocol.stages[t.index], old=record.plate;
  const next=t.index===record.index+1 && t.failure==='plate_only' &&
    old && record.roomReceipt?.ticket?.nonce===old.ticket.nonce;
  if(local.adJob || local.shopifyResume || !status.source_path || !stage || t.index>=3 ||
     t.job!==local.id || record.state!=='submitted' || t.role!==stage.role ||
     t.filename!==stage.filename || t.stage!==stage.id || !/^[a-f0-9]{32}$/.test(t.nonce) ||
     (!next && (record.index!==t.index || record.roomFailure!==t.failure ||
       (old && old.ticket.nonce!==t.nonce))) || placingRooms.has(t.nonce) ||
     record.roomReceipt?.ticket?.nonce===t.nonce)return;
  const active=async()=>{
    const job=await staffRead(staffJobKey), fresh=await staffRead(key);
    return job?.id===local.id && !job.stopRequested && !stageStopped(local) &&
      job.receipt===local.receipt && job.chatTab===local.chatTab && fresh?.job===local.id &&
      !fresh.retired && fresh.chatUrl===record.chatUrl && fresh.index===record.index &&
      sameRoomOrigin(fresh,local.chatTab,await groupTabs.get(local.chatTab).catch(()=>null));
  };
  const native=(bytes,receipt_only=false)=>chrome.runtime.sendNativeMessage('au.com.sportscave.mockup_studio',
    {empty_room:{ticket:t,path:status.source_path,bytes,receipt_only}});
  placingRooms.add(t.nonce);
  try{
    if(!await active())return;
    if(!old || next){
      if(!next && !await ownedRoomFailure(local,record,key))return;
      const info=await native();
      if(info?.state!=='ready'){
        await staffDiagnostic('room-source-review',{room:t.index});return;
      }
      const marker='SC_UPLOAD_STAGE: '+t.nonce.repeat(2);
      const prompt=[marker,
        'Generate ONE square photorealistic interior photograph only. No artwork or reference attachments. Keep the selected room and camera below.',
        ...Object.entries(t.scene).filter(([,v])=>v).map(([k,v])=>k+' — '+v),
        'One large slim matte-black gallery frame on the wall. The entire opening is plain solid matte BLACK, completely empty. Landscape opening aspect ratio '+info.width+' by '+info.height+'. No mat, no border inside, no picture, lettering, logos, people or silhouettes.',
        'Show all four inside corners clearly, with a narrow edge highlight on the black rail and subtle real glass sheen. No obstructions. Frame fills about 62% of the photo width. Premium natural lighting, realistic materials. Return just the square image at 1024 by 1024 or higher. Do not use any tools other than image generation.'].join('\n');
      if(!await active())return;
      record={...record,index:t.index,roomFailure:t.failure,roomReceipt:null,
        plate:{ticket:t,marker,prompt,previous:next?old.marker:stage.marker,previousComplete:stage.complete,afterPlate:Boolean(next)}};
      await chrome.storage.local.set({[key]:record});
    }
    const p=record.plate;
    const page=op=>companionMessage(local.chatTab,{type:'project:empty-room',op,
      chatUrl:record.chatUrl,anchor:record.protocol.stages[0].marker,marker:p.marker,prompt:p.prompt,
      previous:p.previous,previousComplete:p.previousComplete,afterPlate:p.afterPlate,failure:t.failure},{frameId:0});
    if(!p.reserved){
      const res=await page('prepare');
      if(res?.state!=='prepared' || !await active())return;
      p.reserved=Date.now();
      await chrome.storage.local.set({[key]:record});
      if(await active())await page('send');
      return;
    }
    if(p.review){
      if((await page('check'))?.state!=='bound' || !await active())return;
      const saved=await native(undefined,true);
      if(saved?.state==='saved' && saved.receipt?.ticket?.nonce===t.nonce && await active())
        await chrome.storage.local.set({[key]:{...record,plate:{...p,review:false},roomReceipt:saved.receipt}});
      return;
    }
    const image=await page('collect');
    if(image?.state==='review')throw Error('Check empty room');
    if(image?.state!=='image' || !await active())return;
    const out=await native(image.bytes);
    if(out?.state==='busy')return;
    if(out?.state!=='saved' || out.receipt?.ticket?.nonce!==t.nonce)throw Error('Check Photoshop');
    if(await active() && (await page('check'))?.state==='bound')
      await chrome.storage.local.set({[key]:{...record,roomReceipt:out.receipt}});
  }catch(error){
    if(record.plate && await active() && /Check Photoshop|Check empty room/.test(error.message))
      await chrome.storage.local.set({[key]:{...record,plate:{...record.plate,review:true}}});
    await staffDiagnostic('room-placement-review',{room:t.index});
  }finally{placingRooms.delete(t.nonce);}
}
