const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const code = fs.readFileSync(path.join(__dirname,'../windows-upload-companion/ad-queue.js'),'utf8');

function fixture() {
  const id='12345678-0000-4000-8000-000000000001', receipt='a'.repeat(64);
  const chat='https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/c/'+id;
  const stage='b'.repeat(64), marker='SC_STUDIO_'+'c'.repeat(32)+'_3_0';
  const job={id,studio:{ad:id,id:'c'.repeat(32),rooms:1},studio_resume:{index:2,receipt,chat,marker,stage}};
  const pin={id,tab:6,windowId:5,chat_url:chat};
  const journal={job:id,index:2,chatUrl:chat,state:'submitted',providerRejected:true,
    protocol:{version:2,stages:[{}, {}, {id:stage,marker:'SC_AD_STAGE: '+stage}]}};
  const saved=new Map([['adOwner:'+receipt,pin],['journal',journal],['receipt',{state:'submitted'}],
    ['receiptOwner:'+receipt,'ads']]);
  const tab={id:6,windowId:5,url:chat,status:'complete'};
  const messages=[],listener={addListener(){}};
  const context=vm.createContext({chrome:{alarms:{onAlarm:listener},runtime:{onStartup:listener,onInstalled:listener}},
    groupTabs:{get:async()=>tab},pending:new Map(),queueId:/^[a-f0-9-]{36}$/,suppliedReceipt:/^[a-f0-9]{64}$/,
    staffRead:async k=>saved.get(k),staffWrite:async(k,v)=>saved.set(k,v),
    keyFor:()=> 'receipt',uploadStagesKey:()=> 'journal',
    companionMessage:async (target,message)=>{
      assert.equal(target,pin.tab);
      messages.push(message);
      return message.type==='studio:bind'?{ok:true}:{state:'bound'};
    }});
  vm.runInContext(code,context);
  return {job,tab,journal,saved,messages,context,restore:()=>context.restoreAdStudio(job,null)};
}

test('restore only observes the original stage and its saved room',async()=>{
  const f=fixture();
  assert.equal(await f.restore(),true);
  assert.deepEqual(f.messages.map(m=>m.op||m.type),['studio:bind','check']);
  const restored=f.saved.get('publishAdJob');
  assert.equal(restored.tab,6);
  assert.equal(restored.adRooms[f.job.studio.id].marker,f.job.studio_resume.marker);
});

for(const [reason,change] of Object.entries({
  'wrong window':f=>f.tab.windowId++,
  'unrelated conversation':f=>f.tab.url+='0',
  'unverified image':f=>f.context.companionMessage=async()=>({ok:true,state:'waiting'}),
  'retired journal':f=>f.journal.retired=true,
  'different stage':f=>f.job.studio_resume.index=1,
  'different receipt owner':f=>f.saved.set('receiptOwner:'+f.job.studio_resume.receipt,'uploads'),
  'unconfirmed submission':f=>f.saved.get('receipt').state='sending',
  'pending operation':f=>f.context.pending.set('op',{}),
  'queue changed':f=>f.saved.set('publishAdJob',{id:'other'})
})) test('cannot restore with '+reason,async()=>{
  const f=fixture();
  change(f);
  assert.equal(await f.restore(),false);
  assert.notEqual(f.saved.get('publishAdJob')?.id,f.job.id);
});
