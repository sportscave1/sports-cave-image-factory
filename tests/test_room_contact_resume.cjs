const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const src=fs.readFileSync('windows-upload-companion/room-contact-resume.js','utf8');
function fixture(){
  const calls=[],storage={},id='a'.repeat(36),chat='https://chatgpt.com/g/fixture/c/'+id;
  const ticket={index:2,role:'living-room',failure:'plate_only',nonce:'f'.repeat(32),job:id};
  const offer={ticket,incident:id,chat,anchor:'SC_UPLOAD_STAGE: '+'c'.repeat(64),path:'approved.psd'};
  const ctx={groupReady:true,groupPaused:false,groupReload:false,groupBusy:()=>false,
    groupSession:{get:async()=>storage,set:async v=>Object.assign(storage,v)},
    staffDeviceKey:'token',staffRead:async k=>k==='token'?'paired':storage[k],staffWrite:async(k,v)=>storage[k]=v,
    placingRooms:new Set(),osOrigin:'https://fixture',uploadChat:/^https:\/\/chatgpt.com\//,queueId:/^a{36}$/,
    delay:async()=>{},AbortSignal,
    groupFetch:async(url,opts)=>{
      assert.equal(opts.headers.Authorization,'Bearer paired');
      const event=JSON.parse(opts.body);
      calls.push(event.control);
      const result={'room-offer':{offer},'room-prepare':{ready:!ctx.stop,receipt_only:!!ctx.occupied},
        'room-receipt':{verified:!ctx.wait}}[event.control];
      assert.ok(result);
      return {ok:true,json:async()=>result};
    },
    groupTabs:{create:async o=>{assert.equal(o.url,chat);assert.equal(o.active,false);return {id:4}},
      get:async id=>{assert.equal(id,4);return {url:ctx.drift?'other':chat}}},
    companionMessage:async(id,msg)=>{
      assert.equal(id,4);assert.equal(msg.chatUrl,chat);assert.equal(msg.type,'project:empty-room');
      assert.equal(msg.marker,'SC_UPLOAD_STAGE: '+ticket.nonce.repeat(2));
      assert.ok(['collect','check'].includes(msg.op)); calls.push(msg.op);
      if(ctx.cancel)ctx.stop=true;
      if(ctx.lost)ctx.drift=true;
      return msg.op==='collect'?{state:'image',bytes:'saved'}:{state:ctx.changed?'review':'bound'};
    },
    chrome:{runtime:{sendNativeMessage:async(name,{empty_room:r})=>{
      assert.equal(name,'au.com.sportscave.mockup_studio');
      calls.push(r.receipt_only?'read':'place');
      if(!r.receipt_only)assert.equal(r.bytes,'saved');
      return {state:'saved',receipt:{ticket,qa:true,empty_frame:true}};
    }}}};
  vm.createContext(ctx);vm.runInContext(src,ctx);
  return {ctx,calls,run:()=>ctx.recoverLostRoom()};
}
test('existing original only, no repeat even if receipt confirmation was lost',async()=>{
  const {ctx,calls,run}=fixture();ctx.wait=true;await run();
  assert.deepEqual(calls,['room-offer','room-prepare','collect','room-prepare','check','place','room-receipt']);
  ctx.wait=false;await run();await run();
  assert.equal(calls.filter(x=>x==='place').length,1);assert.equal(calls.filter(x=>x==='read').length,1);
  assert.equal(ctx.placingRooms.size,0);
});
test('occupied output only requests an existing QA receipt',async()=>{
  const {ctx,calls,run}=fixture();ctx.occupied=true;await run();
  assert.deepEqual(calls,['room-offer','room-prepare','read','room-receipt']);
});
for(const flag of ['groupPaused','groupReload','lost','cancel','changed','stop']){
  test('no placement after '+flag,async()=>{
    const {ctx,calls,run}=fixture();ctx[flag]=true;await run();
    assert.equal(calls.includes('place'),false);assert.equal(ctx.placingRooms.size,0);
  });
}
