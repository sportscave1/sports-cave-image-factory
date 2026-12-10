const {test}=require('node:test');
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const {webcrypto}=require('node:crypto');
const id='00000000-0000-0000-0000-000000000001', receipt='a'.repeat(64);
async function harness(mode,{changed=false,prior=false}={}) {
 const bytes=Buffer.from('synthetic verified original'),records=new Map(),runs=[],saves=[];
 const reference={name:'original.webp',type:'image/webp',size:bytes.length,data:bytes.toString('base64'),
  sha256:Buffer.from(await webcrypto.subtle.digest('SHA-256',bytes)).toString('hex')};
 if(changed)reference.sha256='b'.repeat(64);
 if(prior)records.set('receipt:'+receipt,{state:'submitted'});
 const c=vm.createContext({Uint8Array,atob,crypto:webcrypto,queueId:/^[a-f0-9-]{36}$/,
  suppliedReceipt:/^[a-f0-9]{64}$/,pending:new Map(),queue:Promise.resolve(),keyFor:key=>'receipt:'+key,
  staffRead:async key=>records.get(key),staffWrite:async(key,value)=>records.set(key,value),
  save:async(...args)=>saves.push(args),run:async(key,prompt,operation)=>runs.push({key,prompt,operation}),
  chrome:{alarms:{onAlarm:{addListener(){}}},runtime:{onStartup:{addListener(){}},onInstalled:{addListener(){}}}}});
 const worker=fs.readFileSync('windows-upload-companion/worker.js','utf8');
 vm.runInContext(worker.slice(worker.indexOf('async function verifiedReference('),worker.indexOf('async function uploadReceipt(')),c);
 vm.runInContext(fs.readFileSync('windows-upload-companion/ad-queue.js','utf8'),c);
 c.job={id,receipt,project:'https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/project',
  prompt:'Sports Cave automatic ad job '+id+'\nApproved brief',workflow_mode:mode,reference};
 await vm.runInContext('startAd(job);',c);await c.queue;
 return {runs,saves,reference,records};
}
for(const mode of ['publish_upload','creative_refresh']) {
 test(mode+' attaches the exact verified original before scheduling Send',async()=>{
  const h=await harness(mode);assert.equal(h.runs.length,1);assert.equal(h.runs[0].operation.reference,h.reference);
 });
 test(mode+' rejects a changed attachment without scheduling Send',async()=>{
  const h=await harness(mode,{changed:true});assert.equal(h.runs.length,0);assert.equal(h.saves.length,0);
 });
 test(mode+' never repeats an existing submitted handoff',async()=>{
  const h=await harness(mode,{prior:true});assert.equal(h.runs.length,0);assert.equal(h.saves.length,0);
 });
}
test('legacy ad handoff remains prompt-only',async()=>{
 const h=await harness(undefined);assert.equal(h.runs.length,1);assert.equal(h.runs[0].operation.reference,undefined);
});
