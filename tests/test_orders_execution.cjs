const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),{webcrypto}=require('node:crypto');
const source=fs.readFileSync(require.resolve('../windows-upload-companion/orders-execution.js'),'utf8');
const plan={key:'prodigi_prepare:1',token:'a'.repeat(43),lease_required:true};
function setup(response){
 const data={staffQueueCredential:'synthetic'},calls=[],timers=[];
 const scope=vm.createContext({crypto:webcrypto,Date,AbortSignal,osOrigin:'https://fixture.invalid',ordersRuntimeVersion:()=> '1.7.68',
  chrome:{storage:{local:{get:async()=>data,set:async v=>Object.assign(data,v)}}},
  fetch:async(url,opts)=>{calls.push({url,opts});return response();},setInterval:fn=>{timers.push(fn);return timers.length;},clearInterval(){}});
 vm.runInContext(source,scope);scope.plan=plan;return {scope,data,calls,timers};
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
 assert.equal(failed.calls.length,3);assert.equal(failed.timers.length,0);
});
test('legacy handoffs retain their existing guarded flow without new authority',async()=>{
 const {scope,calls}=setup(()=>assert.fail('Legacy plans do not negotiate a lease'));scope.plan={key:'fixture'};
 await vm.runInContext('ordersExecutionBegin(plan)',scope);assert.equal(calls.length,0);
});
