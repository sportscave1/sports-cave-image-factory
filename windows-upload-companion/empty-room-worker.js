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
    // A collection reply can arrive after this same room was stopped,
    // reserved again, put under review or given a receipt.
    return job?.id===local.id && !job.stopRequested && !stageStopped(local) && !job.shopifyResume &&
      (!job.chatUrl || job.chatUrl===record.chatUrl) &&
      job.receipt===local.receipt && job.chatTab===local.chatTab && fresh?.job===local.id &&
      !fresh.retired && fresh.chatUrl===record.chatUrl && fresh.index===record.index &&
      fresh.state==='submitted' && fresh.roomFailure===record.roomFailure &&
      fresh.plate?.ticket?.nonce===record.plate?.ticket?.nonce &&
      fresh.plate?.marker===record.plate?.marker && fresh.plate?.reserved===record.plate?.reserved &&
      fresh.plate?.review===record.plate?.review &&
      fresh.roomReceipt?.ticket?.nonce===record.roomReceipt?.ticket?.nonce &&
      sameRoomOrigin(fresh,local.chatTab,await groupTabs.get(local.chatTab).catch(()=>null));
  };
  const native=(bytes,receipt_only=false)=>chrome.runtime.sendNativeMessage('au.com.sportscave.mockup_studio',
    {empty_room:{ticket:t,path:status.source_path,bytes,receipt_only}});
  placingRooms.add(t.nonce);
  try{
    if(!await active())return;
    const marker='SC_UPLOAD_STAGE: '+t.nonce.repeat(2);
    if(!old || next){
      if(!next && !await ownedRoomFailure(local,record,key))return;
      const info=await native();
      if(info?.state!=='ready'){
        await staffDiagnostic('room-source-review',{room:t.index});return;
      }
      const prompt=emptyFramePrompt(t,info,marker,stage.prompt);
      if(!await active())return;
      record={...record,index:t.index,roomFailure:t.failure,roomReceipt:null,
        plate:{ticket:t,marker,prompt,previous:next?old.marker:stage.marker,previousComplete:stage.complete,afterPlate:Boolean(next)}};
      await chrome.storage.local.set({[key]:record});
    }
    const p=record.plate;
    if(p.marker!==marker)return;
    const page=op=>companionMessage(local.chatTab,{type:'project:empty-room',op,
      chatUrl:record.chatUrl,anchor:record.protocol.stages[0].marker,marker,reserved:p.reserved,prompt:p.prompt,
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
    if(image?.state!=='image' || typeof image.bytes!=='string' || !image.bytes || !await active())return;
    const out=await native(image.bytes);
    if(out?.state==='busy')return;
    if(out?.state!=='saved' || out.receipt?.ticket?.nonce!==t.nonce)throw Error('Check Photoshop');
    if(await active() && (await page('check'))?.state==='bound' && await active())
      await chrome.storage.local.set({[key]:{...record,roomReceipt:out.receipt}});
  }catch(error){
    if(record.plate && await active() && /Check Photoshop|Check empty room/.test(error.message))
      await chrome.storage.local.set({[key]:{...record,plate:{...record.plate,review:true}}});
    await staffDiagnostic('room-placement-review',{room:t.index});
  }finally{placingRooms.delete(t.nonce);}
}

function emptyFramePrompt(ticket,info,marker,prompt){
  // Consume the assigned visual brief only. No workflow, product attachment,
  // Shopify instructions or neighbouring slots belong in a plate request.
  const slot=ticket.index+1, begin='BEGIN IMAGE TOOL BRIEF '+slot+' — DELIVERY SLOT ';
  const end='END IMAGE TOOL BRIEF '+slot;
  if(typeof prompt!=='string' || prompt.split(begin).length!==2 || prompt.split(end).length!==2 ||
     !(info.width>0 && info.height>0))throw Error('Check room brief');
  const start=prompt.indexOf(begin), stop=prompt.indexOf(end);
  const body=prompt.slice(start,stop);
  if(stop<=start || !body.includes('\nSelected room: '+ticket.scene['Selected room']+'\n') ||
     !body.includes('\nSelected camera angle: '+ticket.scene['Selected camera angle']+'\n') ||
     /(?:BEGIN|END) IMAGE TOOL BRIEF /.test(body.slice(begin.length)))throw Error('Check room assignment');
  const size=info.width>=info.height?'87 cm wide × 62 cm high, landscape, A1 proportions 84.1 × 59.4':
    '62 cm wide × 87 cm high, portrait, A1 proportions 59.4 × 84.1';
  const lock='The complete reference product for this photograph is a satin-black Sports Cave XL timber frame, '+size+
    '. The insert is solid black, completely empty under premium clear reflective glass. No print, picture, people, lettering, logos, plaque, mat or border inside. Preserve natural glass reflections, visible window mullions and shadows. Never show dimensions.';
  const frame='Match the Sports Cave black product frame. Use a single flat-faced satin-black timber moulding, with the face of each rail about one twentieth of the long outside edge before perspective. Give it a restrained fine grain along each rail, flush 45-degree mitres and a small clean bevel where the glass meets the timber. The lit rail picks up soft charcoal highlights while the opposite rail stays deep black. Keep the side return shallow. All four rails have the same physical width, naturally foreshortened by the camera. Show the complete inner rectangle with four distinct corners and the glass seated just inside the rails.';
  const brief=body
    .replaceAll('slim front moulding','flat satin-black front moulding')
    .replace(/^## 3\. ABSOLUTE PRODUCT AND ARTWORK LOCK\r?\n[\s\S]*?(?=^# 10\. ACTUAL HUMAN HOME REALISM)/m,'## 3. PRODUCT LOCK\n'+lock+'\n\n')
    .replace(/^Keep the original artwork's subjects,.*?Treat the whole frame/m,'Treat the whole frame')
    .replace('Display the supplied original Sports Cave black-framed print','Display the specified Sports Cave black frame with its solid black insert')
    .replaceAll('the exact uploaded Sports Cave','the specified Sports Cave')
    .replaceAll('the exact uploaded design and frame','the solid black insert and specified frame')
    .replaceAll('the uploaded image','the black-insert product description above');
  return [marker,'Generate ONE square room photograph using only the complete visual brief below. No other tools or prior images. The only change to the normal product is the insert. Throughout this brief, original, artwork, print, supplied product and reference all mean the following physical product. No image attachment is required. Instructions to preserve artwork details mean preserve an uninterrupted black insert. Keep all room, camera, scale, construction, lighting and glazing rules. The explicit Selected room and Selected camera angle take priority over legacy examples and the delivery slot name.',
    lock,frame,brief+end,'Final check before generation: '+lock+' Return only the single square image.'].join('\n');
}
