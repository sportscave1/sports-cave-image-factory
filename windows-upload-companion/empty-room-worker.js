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
      const prompt=emptyFramePrompt(t,info,marker);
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

function emptyFramePrompt(ticket,info,marker){
  const landscape=info.width>=info.height;
  const width=landscape?87:62, height=landscape?62:87;
  const room=ticket.scene['Selected room']||ticket.role;
  const [item,cm]=/bedroom|bed suite/i.test(room)?['queen headboard',160]:
    /office|study|workspace/i.test(room)?['desk',160]:
    /living|lounge|sitting|sofa/i.test(room)?['sofa',220]:['low timber console',180];
  return [marker,
    'Generate ONE new square photorealistic interior product photograph. Use only this room description, without attachments or any imagery from earlier turns.',
    ...Object.entries(ticket.scene).filter(([,v])=>v).map(([k,v])=>k+' — '+v),
    'SIZE IS FIXED. Sports Cave XL, A1 print in a slim black frame. Outer size '+width+' cm wide × '+height+' cm high, '+(landscape?'landscape':'portrait')+'. Clear opening '+(landscape?'84.1 × 59.4':'59.4 × 84.1')+' cm. Preserve this rigid rectangle in perspective. Never print measurements.',
    'Place it above a '+cm+' cm wide '+item+' against that wall. Show both furniture ends. Before perspective, the frame spans only '+Math.round(width/cm*100)+'% of the '+item+' width. Keep around 2.5 metres of wall visible across the square. Full room context with floor and furniture. No close-up or oversized statement piece. Keep foreground furniture clear of the frame.',
    'The insert is solid black and empty, with no artwork, people, silhouettes, logos, lettering or mat. The front is one continuous sheet of premium clear reflective glass. A real daylight window reflection with softly defined mullions must be clearly visible at thumbnail size on one outer third of the glass, fading towards the deep black centre. Include a faint reflected room shape and a narrow glint along the inner bevel. Match the window direction, perspective and softness to the room. No opaque glare, graphic stripes or flat matte panel.',
    'Show the entire slim black timber rail and all four inside corners. Give the rail a narrow edge highlight and believable side depth. Mount flush to the wall with a tight contact shadow along the back edge and a softer short cast shadow falling away from the window. No halo or floating edges.',
    'Return only the square image, minimum 1024 × 1024. Use only image generation for this turn.'].join('\n');
}
