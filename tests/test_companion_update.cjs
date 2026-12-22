'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const read=name=>fs.readFileSync(require.resolve('../windows-upload-companion/'+name),'utf8');
const version='1.7.123',target='1.7.124',build=version+'+sc.'+'a'.repeat(32);
const ticket=()=>({current:version,target,expires:Math.floor(Date.now()/1000)+50});
function worker(saved={},overrides={}){
  const events=[],messages=[];
  const manifest={version,background:{service_worker:'split-background.js'}};
  const chrome={runtime:{getManifest:()=>manifest,sendMessage:async m=>{messages.push(m);return true;},
    reload:()=>{events.push('reload');assert(saved.companionReload.target);},
    onStartup:{addListener(){}},onInstalled:{addListener(){}}},
    storage:{local:{get:async()=>saved,set:async patch=>{Object.assign(saved,patch);events.push('persist');},
      remove:async name=>delete saved[name]}},alarms:{get:async()=>true,onAlarm:{addListener(){}}}};
  const ctx=vm.createContext({chrome,Date,...overrides});
  vm.runInContext(read('companion-update.js'),ctx);
  return {ctx,chrome,events,messages,manifest,saved};
}
test('idle paired update spends before reload and suppresses replay across restarts',async()=>{
  const w=worker();
  await w.ctx.companionApplyUpdate(ticket());
  assert.deepEqual(w.events,['persist','reload']);
  assert.deepEqual(w.messages.map(m=>m.role),['ads','uploads','design']);
  const restored=worker(w.saved);
  await restored.ctx.companionApplyUpdate(ticket());
  assert.deepEqual(restored.events,[]);
  restored.manifest.version=target;
  assert.equal(restored.ctx.companionBuild(),target);
});
test('same version patched build is read only from loaded manifest',async()=>{
  const w=worker();
  await w.ctx.companionApplyUpdate({...ticket(),target:build});
  assert.equal(w.ctx.companionBuild(),version);
  w.manifest.version_name=build;
  assert.equal(w.ctx.companionBuild(),build);
  await w.ctx.companionApplyUpdate({...ticket(),target:build,current:build});
  assert.equal(w.events.length,2);
});
test('a pending receipt appearing while the groups drain vetoes reload',async()=>{
  for(const key of ['inboxBrowserPending','ordersBrowserPending']){
    const w=worker();
    w.chrome.runtime.sendMessage=async m=>{if(m.role==='design')w.saved[key]={queued:true};return true;};
    await w.ctx.companionApplyUpdate(ticket());
    assert.deepEqual(w.events,[]);
  }
});
test('a late drain vote or an expired ticket never starts a reload',async()=>{
  for(const elapsed of [21001,10001]){
    let now=Date.now();
    const w=worker({},{Date:{now:()=>now}});
    w.chrome.runtime.sendMessage=async m=>{if(m.role==='uploads')now+=elapsed;return true;};
    const expires=Math.floor(now/1000)+(elapsed>20000?50:10);
    await w.ctx.companionApplyUpdate({...ticket(),expires});
    assert.deepEqual(w.events,[]);
  }
});
test('old, invalid, replayed, expired and wrong-source tickets are inert',async()=>{
  for(const patch of [{current:'1.7.119'},{target:version},{target:'1.7.119'},{target:'1.7.125?remote'},
    {expires:1},{expires:Date.now()},{target:null}]){
    const w=worker();
    await w.ctx.companionApplyUpdate({...ticket(),...patch});
    assert.deepEqual(w.events,[]);assert.deepEqual(w.messages,[]);
  }
});
test('busy workers and pending receipts never reload',async()=>{
  for(const k of ['inboxTickRunning','inboxActive','prodigiBrowserTransfer','staffTickRunning','adTickRunning',
      'designTickRunning','ordersContinuationTimer','companionStudioBusy','inboxBrowserPending','ordersBrowserPending']){
    const w=worker({[k]:true},{[k]:k==='companionStudioBusy'?()=>true:true});
    await w.ctx.companionApplyUpdate(ticket());
    assert.deepEqual(w.events,[],k);
  }
  const w=worker();
  w.chrome.runtime.sendMessage=async m=>m.role!=='uploads';
  await w.ctx.companionApplyUpdate(ticket());
  assert.deepEqual(w.events,[]);
});
test('drain is temporary, respects manual pause and rejects other senders',()=>{
  for(const paused of [true,false]){
    let listen,release,answer;
    const ctx=vm.createContext({chrome:{runtime:{id:'fixture',onMessage:{addListener:f=>listen=f}}},
      groupRole:'ads',groupPaused:paused,groupReady:true,groupReload:false,groupBusy:()=>false,
      setTimeout:f=>release=f});
    vm.runInContext(read('companion-update.js'),ctx);
    const req={type:'companion:drain',role:'ads'};
    listen(req,{id:'other'},v=>answer=v);
    assert.equal(answer,undefined);
    listen(req,{id:'fixture'},v=>answer=v);
    assert(answer&&ctx.groupPaused&&ctx.groupReload);
    release();assert.equal(ctx.groupPaused,paused);
  }
});
test('the paired poll reports the running build and does not reload over a job',async()=>{
  for(const busy of [false,true]){
    const w=worker({staffQueueCredential:'fixture'},{
      setInterval,clearInterval,AbortSignal,osOrigin:'https://offline.invalid',ordersRuntimeVersion:()=>version});
    const calls=[];
    w.ctx.fetch=async (url,opts)=>{
      calls.push(opts.headers['X-Sports-Cave-Companion-Build']);
      assert.equal(opts.headers['X-Sports-Cave-Orders-Insert-Wake'],'1');
      return {ok:true,json:async()=>({enabled:true,job:busy?{status:'busy'}:null,companion_update:ticket()})};
    };
    vm.runInContext(read('orders-queue.js'),w.ctx);
    assert(await w.ctx.ordersQueueTick());
    assert.deepEqual(calls,[version]);assert.equal(w.events.includes('reload'),!busy);
  }
});

test('drain stops new polls, waits for idle and refuses long work without changing the saved pause',()=>{
  for(const busyAtDeadline of [true,false]){
    let now=0,busy=true,listen,answer;
    const timers=new Map(),ctx=vm.createContext({
      chrome:{runtime:{id:'fixture',onMessage:{addListener:f=>listen=f}}},
      groupRole:'design',groupPaused:false,groupReady:true,groupReload:false,
      groupBusy:()=>busy,Date:{now:()=>now},setTimeout:(fn,ms)=>timers.set(ms,fn)});
    vm.runInContext(read('companion-update.js'),ctx);
    const msg={type:'companion:drain',role:'design'},sender={id:'fixture'};
    assert.equal(listen(msg,sender,v=>answer=v),true);
    assert.equal(answer,undefined);assert(ctx.groupPaused&&ctx.groupReload);
    listen(msg,sender,v=>assert.equal(v,false));
    busy=busyAtDeadline;now=busy?18000:12000;timers.get(150)();
    assert.equal(answer,!busy);assert.equal(ctx.groupPaused,!busy);
    timers.get(26000)();assert(!ctx.groupPaused&&!ctx.groupReload);
  }
});
