const {test}=require('node:test');
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const flush=async()=>{for(let i=0;i<30;i++)await Promise.resolve();};
function fixture({token=true,status=200,retryAfter=null}={}){
  const values={staffQueueCredential:token?'x'.repeat(43):null};
  let alarm=null,created=0,polls=0,failHealth=false,now=100000;
  const messages=[],timers=[],events=[];
  const chrome={storage:{local:{get:async key=>{
    if(Array.isArray(key) && failHealth)throw Error('Orders status unavailable');
    return Array.isArray(key)?Object.fromEntries(key.map(k=>[k,values[k]])):{[key]:values[key]};
  },set:async record=>Object.assign(values,record)}},
    alarms:{get:async()=>alarm,create:async(name,options)=>{created++;alarm={name,...options};},onAlarm:{addListener(){}}},
    tabs:{create:async()=>{throw Error('A retry must not create a workflow tab');}},
    runtime:{getManifest:()=>({version:'test'}),onMessage:{addListener:fn=>messages.push(fn)},onStartup:{addListener(){}},onInstalled:{addListener(){}}}};
  const ctx=vm.createContext({chrome,URL,AbortSignal,
    setTimeout(fn,ms){const timer={fn,ms,unref(){}};timers.push(timer);return timer;},
    clearTimeout(timer){const index=timers.indexOf(timer);if(index>=0)timers.splice(index,1);},
    Date:class extends Date{static now(){return now;}},
    fetch:async(_url,options)=>{polls++;events.push(JSON.parse(options.body));
      const code=Array.isArray(status)?status.shift():status;
      if(code==='network')throw Error('synthetic disconnected transport');
      return {ok:code===200,status:code,headers:{get:()=>retryAfter},json:async()=>({})};}});
  ctx.importScripts=filename=>{
    if(['staff-queue.js','message-deadline.js','upload-stages.js'].includes(filename))
      vm.runInContext(fs.readFileSync('windows-upload-companion/'+filename,'utf8'),ctx);
  };
  vm.runInContext(fs.readFileSync('windows-upload-companion/worker.js','utf8'),ctx);
  return {values,messages,run:code=>vm.runInContext(code,ctx),created:()=>created,polls:()=>polls,
    timers,events,async retry(){const timer=timers.shift();assert.ok(timer);now+=timer.ms;timer.fn();await flush();},
    loseAlarm:()=>alarm=null,advance:()=>now+=16000,breakHealth:()=>failHealth=true};
}

test('temporary server and network failures retry promptly before a local upload exists, then return to idle',async()=>{
  const f=fixture({status:[503,'network',429,200]});await flush();
  await f.run('staffQueueTick()');
  for(const ms of [1000,2000,4000]){
    assert.equal(f.timers[0].ms,ms);assert.equal(f.values.staffQueueDiagnostic.retry_in_ms,ms);
    await f.retry();
  }
  assert.equal(f.polls(),4);assert.equal(f.timers.length,0);
  assert.equal(f.values.staffQueueDiagnostic.state,'connected');
  assert.equal(f.values.staffQueueJob,undefined);
});

test('retry preserves an uncertain receipt and stage journal, honors Retry-After, and never resubmits',async()=>{
  const f=fixture({status:[503,200],retryAfter:'2'});await flush();
  const receipt='a'.repeat(64),id='00000000-0000-0000-0000-000000000001';
  f.values.staffQueueJob={id,receipt};
  f.values['upload:'+receipt]={state:'uncertain',time:1};
  f.values['uploadStages:'+receipt]={index:1,state:'sending'};
  await f.run('staffQueueTick()');assert.equal(f.timers[0].ms,2000);
  await f.retry();
  assert.deepEqual(f.events.map(event=>[event.id,event.state]),[[id,'uncertain'],[id,'uncertain']]);
  assert.deepEqual(f.values['upload:'+receipt],{state:'uncertain',time:1});
  assert.deepEqual(f.values['uploadStages:'+receipt],{index:1,state:'sending'});
  assert.equal(f.values.staffQueueJob.receipt,receipt);
});

test('pairing failures are reported without a fast unauthenticated retry loop',async()=>{
  const f=fixture({status:401});await flush();await f.run('staffQueueTick()');
  assert.equal(f.timers.length,0);assert.equal(f.values.staffQueueDiagnostic.state,'pairing-required');
});
test('worker restart restores a missing alarm without starting an upload; concurrent wakes coalesce',async()=>{
  const f=fixture();await flush();assert.equal(f.created(),1);assert.equal(f.polls(),0);
  f.loseAlarm();await f.run('Promise.all([wakeStaffQueue(),wakeStaffQueue()])');await flush();
  assert.equal(f.created(),2);assert.equal(f.polls(),1);
  assert.equal(f.values.staffQueueDiagnostic.state,'connected','An empty idle response is normal, not a retry warning');
  await f.run('wakeStaffQueue()');await flush();assert.equal(f.polls(),1);
  f.advance();await f.run('wakeStaffQueue()');await flush();assert.equal(f.polls(),2);
});
test('unpaired profiles never poll or create alarms',async()=>{
  const f=fixture({token:false});await flush();await f.run('wakeStaffQueue()');await flush();
  assert.equal(f.created(),0);assert.equal(f.polls(),0);
});
test('upload polling stays independent of Orders health and preserves uncertain receipt',async()=>{
  const f=fixture();await flush();f.breakHealth();
  const receipt='a'.repeat(64);
  f.values.staffQueueJob={id:'00000000-0000-0000-0000-000000000001',receipt};
  f.values['upload:'+receipt]={state:'sending',time:1};
  await f.run('staffQueueTick()');
  assert.equal(f.polls(),1);assert.equal(f.values.staffQueueDiagnostic.state,'connected');
  assert.equal((await f.run(`uploadReceipt('${receipt}')`)).state,'uncertain');
  assert.equal(f.values['upload:'+receipt].state,'sending');
});
test('HTTP failures expose safe diagnostics and release the poll lock for retry',async()=>{
  for(const status of [401,403,429,503]){
    const f=fixture({status});await flush();
    await f.run('staffQueueTick()');await f.run('staffQueueTick()');
    assert.equal(f.polls(),2);assert.equal(f.values.staffQueueDiagnostic.status,status);
    assert.equal(f.values.staffQueueDiagnostic.state,status<429?'pairing-required':'server-retry');
    assert.deepEqual(Object.keys(f.values.staffQueueDiagnostic).sort(),
      status<429?['state','status','time']:['retry_in_ms','state','status','time']);
  }
});
test('only a top-frame OS sender can request an upload wake',async()=>{
  const f=fixture();await flush();const listener=f.messages[0];
  for(const sender of [{frameId:1,url:'https://sports-cave-image-factory.onrender.com/'},
    {frameId:0,url:'https://example.com/'}]){
    listener({type:'os:wake-uploads'},sender,()=>{});
  }
  await flush();assert.equal(f.polls(),0);
  listener({type:'os:wake-uploads'},{frameId:0,url:'https://sports-cave-image-factory.onrender.com/'},()=>{});
  await flush();assert.equal(f.polls(),1);
});
