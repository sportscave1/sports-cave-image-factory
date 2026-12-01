const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync(require.resolve('../windows-upload-companion/orders-progress.js'),'utf8');
function setup(storage,fetch){
 const scope=vm.createContext({Date,AbortSignal,osOrigin:'https://fixture.invalid',fetch,
  chrome:{runtime:{getManifest:()=>({version:'1.7.68'})},storage:{local:{get:async()=>storage,set:async v=>Object.assign(storage,v)}}}});
 vm.runInContext(source,scope);scope.plan={key:'prodigi_prepare:1',token:'a'.repeat(43)};return scope;
}
test('failed progress survives a worker restart and is removed only after acknowledgement',async()=>{
 const storage={staffQueueCredential:'synthetic'};let calls=0;
 const first=setup(storage,async()=>{calls++;return{ok:false,status:503};});
 vm.runInContext('ordersProgressBegin(plan)',first);await new Promise(setImmediate);
 assert.equal(storage.ordersProgressOutbox.length,1);assert.equal(storage.ordersQueueDiagnostic.code,'PROGRESS_HTTP_503');
 storage.ordersProgressOutbox[0].next_at=0;
 const restarted=setup(storage,async()=>{calls++;return{ok:true,status:200};});
 await vm.runInContext('ordersProgressFlush()',restarted);
 assert.equal(calls,2);assert.equal(storage.ordersProgressOutbox.length,0);
});
test('retired progress is diagnosed and cannot block newer work',async()=>{
 const storage={staffQueueCredential:'synthetic',ordersProgressOutbox:[]};
 const scope=setup(storage,async()=>({ok:false,status:403}));
 vm.runInContext('ordersProgressBegin(plan)',scope);await new Promise(setImmediate);
 assert.equal(storage.ordersProgressOutbox.length,0);assert.equal(storage.ordersQueueDiagnostic.code,'PROGRESS_HTTP_403');
});
