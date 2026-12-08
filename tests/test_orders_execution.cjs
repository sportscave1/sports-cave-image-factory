const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),{webcrypto}=require('node:crypto');
const source=fs.readFileSync(require.resolve('../windows-upload-companion/orders-execution.js'),'utf8');
const plan={key:'prodigi_prepare:1',token:'a'.repeat(43),lease_required:true};
function setup(response){
 const data={staffQueueCredential:'synthetic'},calls=[],timers=[],delays=[];
 const scope=vm.createContext({crypto:webcrypto,Date,AbortSignal,osOrigin:'https://fixture.invalid',ordersRuntimeVersion:()=> '1.7.68',
  chrome:{storage:{local:{get:async()=>data,set:async v=>Object.assign(data,v)}}},
  fetch:async(url,opts)=>{calls.push({url,opts});return response();},setInterval:fn=>{timers.push(fn);return timers.length;},clearInterval(){},
  setTimeout:(fn,ms)=>{delays.push(ms);queueMicrotask(fn);}});
 vm.runInContext(source,scope);scope.plan=plan;return {scope,data,calls,timers,delays};
}
test('execution is acknowledged before work and renews the same durable browser owner',async()=>{
 const {scope,calls,timers,data}=setup(()=>({ok:true,json:async()=>({status:'accepted'})}));
 await vm.runInContext('ordersExecutionBegin(plan)',scope);
 assert.equal(calls.length,1);assert.equal(timers.length,1);assert.match(data.ordersExecutionWorker,/^[a-f0-9-]{36}$/);
 assert.equal(JSON.parse(calls[0].opts.body).action,'accept');assert.equal(calls[0].opts.credentials,'omit');
 timers[0]();await new Promise(setImmediate);
 assert.equal(JSON.parse(calls[1].opts.body).action,'renew');assert.equal(JSON.parse(calls[1].opts.body).worker_id,data.ordersExecutionWorker);
 vm.runInContext('ordersExecutionEnd()',scope);assert.equal(vm.runInContext('ordersExecutionState',scope),null);
});
test('a retired execution stops transfer and a failed acknowledgement never starts a lease timer',async()=>{
 let retired=false;const {scope,timers}=setup(()=>({ok:true,json:async()=>({status:retired?'retired':'accepted'})}));
 await vm.runInContext('ordersExecutionBegin(plan)',scope);retired=true;timers[0]();await new Promise(setImmediate);
 assert.equal(vm.runInContext('ordersExecutionState.lost',scope),true);
 const failed=setup(()=>({ok:false,status:503}));await assert.rejects(vm.runInContext('ordersExecutionBegin(plan)',failed.scope));
 assert.equal(failed.calls.length,4);assert.equal(failed.timers.length,0);
 assert.deepEqual(failed.delays,[1000,2000,4000]);
});

test('SC3690: busy acknowledgement retries with delay and the same claim/worker before starting execution',async()=>{
 let attempt=0;const run=setup(()=>++attempt<3?{ok:false,status:503,headers:{get:()=> '3'}}:
  {ok:true,json:async()=>({status:'accepted'})});
 await vm.runInContext('ordersExecutionBegin(plan)',run.scope);
 assert.deepEqual(run.delays,[3000,3000]);assert.equal(run.timers.length,1);
 const payloads=run.calls.map(c=>JSON.parse(c.opts.body));
 assert.equal(new Set(payloads.map(p=>p.worker_id)).size,1);
 assert(payloads.every(p=>p.key===plan.key&&p.token===plan.token&&p.action==='accept'));
});

for(const status of [401,403,409])test('permanent HTTP '+status+' is not retried as capacity pressure',async()=>{
 const run=setup(()=>({ok:false,status}));
 await assert.rejects(vm.runInContext('ordersExecutionBegin(plan)',run.scope),e=>e.code==='EXECUTION_REJECTED');
 assert.equal(run.calls.length,1);assert.equal(run.delays.length,0);assert.equal(run.timers.length,0);
});

test('network loss retains an explicit recoverable admission error and bounded Retry-After',async()=>{
 const network=setup(()=>{throw new TypeError('Failed to fetch');});
 await assert.rejects(vm.runInContext('ordersExecutionBegin(plan)',network.scope),e=>e.code==='EXECUTION_UNAVAILABLE'&&
  e.message==='Execution acknowledgement temporarily unavailable. The saved handoff will be retried.');
 assert.deepEqual(network.delays,[1000,2000,4000]);assert.equal(network.timers.length,0);
 const busy=setup(()=>({ok:false,status:429,headers:{get:()=> '3600'}}));
 await assert.rejects(vm.runInContext('ordersExecutionBegin(plan)',busy.scope),e=>e.code==='EXECUTION_UNAVAILABLE');
 assert.deepEqual(busy.delays,[10000,10000,10000]);
});

test('renewal permission rejection stops the existing execution immediately',async()=>{
 let denied=false;const run=setup(()=>denied?{ok:false,status:403}:{ok:true,json:async()=>({status:'accepted'})});
 await vm.runInContext('ordersExecutionBegin(plan)',run.scope);
 denied=true;run.timers[0]();await new Promise(setImmediate);
 assert.equal(vm.runInContext('ordersExecutionState.lost',run.scope),true);
 assert.equal(run.calls.length,2);assert.equal(run.delays.length,0);
});
test('legacy handoffs retain their existing guarded flow without new authority',async()=>{
 const {scope,calls}=setup(()=>assert.fail('Legacy plans do not negotiate a lease'));scope.plan={key:'fixture'};
 await vm.runInContext('ordersExecutionBegin(plan)',scope);assert.equal(calls.length,0);
});
