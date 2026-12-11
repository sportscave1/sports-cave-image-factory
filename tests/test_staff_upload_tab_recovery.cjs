const {test}=require('node:test');
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const id='00000000-0000-0000-0000-000000000001';
const workflow='https://sports-cave-image-factory.onrender.com/?page=product_uploads&staff_upload_job='+id;

function fixture({stage=1,address=workflow,receipt=null,saved=null,clock=100000}={}){
  let now=clock,checkpoint='2026-12-10T00:00:00.000Z',reloads=0,creates=0,onPoll=null;
  const values=saved||{staffQueueCredential:'x'.repeat(43),staffQueueJob:{id,tab:1,...(receipt?{receipt}:{})}};
  const chrome={storage:{local:{get:async key=>({[key]:structuredClone(values[key])}),set:async value=>Object.assign(values,value)}},
    alarms:{get:async()=>({}),onAlarm:{addListener(){}}},
    runtime:{onStartup:{addListener(){}},onInstalled:{addListener(){}}},
    tabs:{get:async()=>({id:1,url:address}),reload:async()=>reloads++,create:async()=>{creates++;return {id:2};}}};
  const ctx=vm.createContext({chrome,URL,AbortSignal,setTimeout:()=>({unref(){}}),clearTimeout(){},Date:class extends Date{static now(){return now;}},
    osOrigin:'https://sports-cave-image-factory.onrender.com',uploadReceipt:async()=>({state:receipt?'uncertain':'ready'}),
    fetch:async()=>{onPoll?.();return {ok:true,json:async()=>({job:{id,stage,checkpoint}})};}});
  vm.runInContext(fs.readFileSync('windows-upload-companion/staff-queue.js','utf8'),ctx);
  return {values,tick:()=>vm.runInContext('staffQueueTick()',ctx),advance:ms=>now+=ms,
    checkpoint:value=>checkpoint=value,onPoll:fn=>onPoll=fn,reloads:()=>reloads,creates:()=>creates};
}

test('a stalled preparation tab recovers with bounded backoff and no second workflow',async()=>{
  const f=fixture();await f.tick();assert.equal(f.reloads(),0);
  for(const wait of [120000,240000,480000]){
    f.advance(wait-1);await f.tick();const before=f.reloads();
    f.advance(1);await f.tick();assert.equal(f.reloads(),before+1);
  }
  f.advance(9999999);await f.tick();assert.equal(f.reloads(),3);assert.equal(f.creates(),0);
  assert.equal(f.values.staffQueueJob.recovery.attempts,3);
});

test('verified progress restarts the stall window',async()=>{
  const f=fixture();await f.tick();f.advance(120000);await f.tick();
  assert.equal(f.reloads(),1);
  f.checkpoint('2026-12-10T00:01:00.000Z');await f.tick();
  assert.equal(f.values.staffQueueJob.recovery.attempts,0);
  f.advance(119999);await f.tick();assert.equal(f.reloads(),1);
  f.advance(1);await f.tick();assert.equal(f.reloads(),2);
});

test('an MV3 restart retains the recovery delay and attempt budget',async()=>{
  const f=fixture();await f.tick();f.advance(120000);await f.tick();
  const restarted=fixture({saved:f.values,clock:220000});
  await restarted.tick();assert.equal(restarted.reloads(),0);
  assert.equal(restarted.values.staffQueueJob.recovery.attempts,1);
  restarted.advance(240000);await restarted.tick();assert.equal(restarted.reloads(),1);
  assert.equal(restarted.values.staffQueueJob.recovery.attempts,2);
});

test('a stage-four component failure before receipt registration recovers in place',async()=>{
  const f=fixture({stage:4});await f.tick();f.advance(120000);await f.tick();
  assert.equal(f.reloads(),1);assert.equal(f.creates(),0);
});

test('registered handoffs, uncertain sends and stage five are never replayed',async()=>{
  for(const options of [{stage:5},{receipt:'a'.repeat(64)},{stage:4,receipt:'a'.repeat(64)}]){
    const f=fixture(options);await f.tick();f.advance(9999999);await f.tick();
    assert.equal(f.reloads(),0);assert.equal(f.creates(),0);
  }
});

test('an owned ChatGPT tab prevents handoff recovery even without a receipt',async()=>{
  const f=fixture({stage:4});f.values.staffQueueJob.chatTab=2;
  await f.tick();f.advance(120000);await f.tick();assert.equal(f.reloads(),0);
});

test('an unrelated origin with the same job parameter is never reloaded',async()=>{
  const f=fixture({address:workflow.replace('sports-cave-image-factory.onrender.com','example.test')});
  await f.tick();f.advance(9999999);await f.tick();assert.equal(f.reloads(),0);
});

test('a receipt arriving during observation supersedes preparation recovery',async()=>{
  for(const stage of [1,4]){
    const f=fixture({stage});await f.tick();f.advance(120000);
    f.onPoll(()=>{f.values.staffQueueJob.receipt='b'.repeat(64);});
    await f.tick();assert.equal(f.reloads(),0);
    assert.equal(f.values.staffQueueJob.receipt,'b'.repeat(64));
  }
});

test('an assignment changed during stage-four observation is left untouched',async()=>{
  const f=fixture({stage:4});await f.tick();f.advance(120000);
  f.onPoll(()=>{f.values.staffQueueJob={id:'new-assignment',tab:3};});
  await f.tick();assert.equal(f.reloads(),0);assert.equal(f.values.staffQueueJob.id,'new-assignment');
});

test('old servers without a progress checkpoint keep their existing behavior',async()=>{
  const f=fixture();f.checkpoint(undefined);await f.tick();f.advance(9999999);await f.tick();
  assert.equal(f.reloads(),0);assert.equal(f.creates(),0);
});
