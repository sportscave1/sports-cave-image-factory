const assert=require('node:assert/strict'),vm=require('vm'),fs=require('fs');
(async()=>{
 const local={id:'job',receipt:'a',chatTab:1};
 const stage={id:'stage',role:'office',filename:'office.webp',marker:'marker'};
 const ticket={index:1,stage:'stage',role:'office',filename:'office.webp',nonce:'a'.repeat(32),job:'job',failure:'refusal',scene:{room:'Office'}};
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
 active=true;await run();assert.equal(sent,1);assert.match(record.plate.prompt,/solid matte BLACK/);
 await run();await run();assert.equal(sent,1);assert.equal(record.roomReceipt.ticket.nonce,ticket.nonce);
 record.roomReceipt=null; record.plate.review=true;
 await run();assert.equal(sent,1);assert.equal(record.roomReceipt.ticket.nonce,ticket.nonce);
 assert.equal(record.plate.review,false);
 console.log('Ownership, lost ack, single send, receipt passed');
})();
