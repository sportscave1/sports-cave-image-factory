const assert=require('node:assert/strict'),vm=require('vm'),fs=require('fs');
(async()=>{
 const local={id:'job',receipt:'a',chatTab:1};
 const stage={id:'stage',role:'office',filename:'office.webp',marker:'marker'};
 const ticket={index:1,stage:'stage',role:'office',filename:'office.webp',nonce:'a'.repeat(32),job:'job',failure:'refusal',scene:{'Selected room':'Office','Selected camera angle':'Front'}};
 const brief=(i,scene)=>['Shopify', 'BEGIN IMAGE TOOL BRIEF '+(i+1)+' — DELIVERY SLOT ROOM',
  'Selected room: '+scene['Selected room'],'Selected camera angle: '+scene['Selected camera angle'],
  'custom scene '+i+'!'.repeat(30000),'END IMAGE TOOL BRIEF '+(i+1),'Shopify'].join('\n');
 stage.prompt=brief(1,ticket.scene);
 let record={job:'job',index:1,state:'submitted',protocol:{stages:[stage,stage]},roomFailure:'refusal'};
 let sent=0,active=true;
 const c=vm.createContext({placingRooms:new Set(),staffJobKey:'job',staffRead:async k=>k==='job'?local:record,
  stageStopped:()=>false,sameRoomOrigin:()=>active,ownedRoomFailure:async()=>true,
  groupTabs:{get:async()=>({})},staffDiagnostic:async()=>{},
  chrome:{storage:{local:{set:async o=>{record=structuredClone(o.k)}}},runtime:{sendNativeMessage:async (_, {empty_room:x})=>
    x.bytes||x.receipt_only?{state:'saved',receipt:{ticket}}:{state:'ready',width:4134,height:2923}}},
  companionMessage:async(_,m)=>{
    if(m.op==='send'){sent++;throw Error('lost acknowledgement')}
    return {state:{prepare:'prepared',check:'bound',collect:'image'}[m.op],bytes:'test'};
  }});
 vm.runInContext(fs.readFileSync('windows-upload-companion/empty-room-worker.js','utf8'),c);
 const run=()=>c.runEmptyRoom(local,structuredClone(record),'k',{room_ticket:ticket,source_path:'/example.psd'});
 active=false;await run();assert.equal(sent,0);
 active=true;await run();assert.equal(sent,1);assert.match(record.plate.prompt,/insert is solid black/);assert.match(record.plate.prompt,/reflective glass.*mullions/);
 await run();await run();assert.equal(sent,1);assert.equal(record.roomReceipt.ticket.nonce,ticket.nonce);
 record.roomReceipt=null; record.plate.review=true;
 await run();assert.equal(sent,1);assert.equal(record.roomReceipt.ticket.nonce,ticket.nonce);
 assert.equal(record.plate.review,false);
 for(let index=0;index<3;index++){
  const scene={'Selected room':'Room '+index,'Selected camera angle':'Side '+index};
  const t={index,scene};
  const prompt=brief(index,scene);
  const make=(width,height)=>c.emptyFramePrompt(t,{width,height},'MARK',prompt);
  const msg=make(4134,2923);
  assert.match(msg,/one twentieth.*45-degree mitres.*four distinct corners/);
  assert.doesNotMatch(msg,/slim black|slim front moulding|manual review|stop generation/i);
  assert.ok(msg.startsWith('MARK\n') && msg.includes('87 cm wide × 62 cm high'));
  assert.ok(msg.includes('84.1 × 59.4') && msg.includes('custom scene '+index+'!'.repeat(30000)));
  assert.ok(!msg.includes('Shopify') && make(2923,4134).includes('62 cm wide × 87 cm high'));
  assert.throws(()=>c.emptyFramePrompt(t,{width:1,height:2},'MARK',prompt+prompt));
  assert.throws(()=>c.emptyFramePrompt(t,{width:1,height:2},'MARK',prompt.replace('Room '+index,'another room')));
 }
 const node={focus(){c.document.activeElement=this}},form={},url='chat';
 let files=[],draft='',clicks=0;
 const marker='SC_UPLOAD_STAGE: '+'b'.repeat(64);
 const message={marker,chatUrl:url,prompt:marker+'\nlong brief',failure:'refusal',previous:'prior'};
 Object.assign(c,{ad:false,design:false,busy:false,cancelled:false,location:{href:url},conversation:/chat/,
  roomState:m=>({owned:m==='prior',roomFailure:'refusal'}),input:()=>node,formFor:()=>form,attachments:()=>files,
  pastedText:'Remove pasted text attachment',hasDraft:()=>!!draft,exactText:(_,v)=>draft===v,
  document:{execCommand:(_,__,v)=>{draft=v}},fill:async()=>{files=[{getAttribute:()=>c.pastedText}]},
  waitFor:async fn=>fn()||fn(),sendButton:()=>({getAttribute:()=>null,click:()=>clicks++})});
 vm.runInContext(fs.readFileSync('windows-upload-companion/empty-room-page.js','utf8'),c);
 const page=op=>c.emptyRoomPage({...message,op});
 draft='unrelated';assert.equal(await page('prepare'),undefined);draft='';
 assert.equal((await page('prepare')).state,'prepared');
 const owned=files[0];files=[{...owned}];assert.equal(await page('send'),undefined);
 files=[owned];assert.equal((await page('send')).state,'clicked');await page('send');assert.equal(clicks,1);
 console.log('Ownership, lost ack, single send, receipt passed');
})();
