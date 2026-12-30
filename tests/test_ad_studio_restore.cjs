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

test('export recovery requires the original retired handoff and never reopens its journal',async()=>{
  const f=fixture(), c=f.context;
  const {id,studio_resume:{receipt,chat}}=f.job;
  const job={id,receipt,chat_url:chat,resume_token:'play',missing:[],export_studio:{ad:id,id:'room'}};
  const calls=[];
  c.runAdStudio=async(...args)=>calls.push(args);
  c.setTimeout=()=>1;
  c.groupTabs.create=async()=>f.tab;
  c.chrome.tabs=c.groupTabs;
  f.saved.delete('adOwner:'+receipt);
  const run=()=>c.recoverAdExport(job,'paired',f.saved.get('publishAdJob'));
  await run();
  assert.equal(f.saved.has('publishAdJob'),false);
  const retired={job:id,retired:true,index:3,state:'submitted'};
  f.saved.set('journal',retired);
  await run();
  assert.equal(f.saved.get('publishAdJob').tab,6);
  job.missing=['ad_copy.csv'];
  await run();
  job.missing=[];
  f.tab.windowId++;
  await run();
  f.tab.windowId--;
  job.export_studio.sent=true;
  await run();
  assert.equal(calls.length,0);
  job.export_studio.sent=false;
  await run();
  assert.equal(calls.length,1);
  assert.equal(calls[0][1].exportRecovery,true);
  assert.equal(calls[0][3],retired);
  assert.equal(f.saved.get('journal'),retired);
  assert.equal(f.messages.length,0);
});

test('new export gets a rendered background window before binding and never moves on resume',async()=>{
  const f=fixture(), c=f.context;
  const {id,studio_resume:{receipt,chat}}=f.job;
  const job={id,receipt,chat_url:chat,resume_token:'play',missing:[],export_studio:{ad:id,id:'room'}};
  f.saved.delete('adOwner:'+receipt);
  f.saved.set('journal',{job:id,retired:true,index:3,state:'submitted'});
  const opened=[];
  c.setTimeout=()=>1;
  c.groupTabs.create=async()=>({...f.tab,url:'',pendingUrl:chat});
  c.chrome.tabs=c.groupTabs;
  c.chrome.windows={create:async options=>{opened.push({...options});return {id:9};}};
  let placed=0;
  c.runAdStudio=async()=>placed++;
  const run=()=>c.recoverAdExport(job,'paired',f.saved.get('publishAdJob'));
  await run();
  assert.equal(f.saved.get('publishAdJob').windowId,9);
  await run();
  assert.equal(placed,0);
  f.tab.windowId=9;
  await run();
  assert.equal(placed,1);
  assert.deepEqual(opened,[{tabId:6,type:'normal',focused:false}]);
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

test('split Ads after extension restart reclaims only a unique verified room',async()=>{
  const f=fixture(), c=f.context;
  let owner;
  c.groupRole='ads'; c.groupPaused=false;
  c.groupSession={get:async()=>owner||{},set:async value=>{owner=value;}};
  c.navigator={locks:{request:async (key,fn)=>fn()}};
  c.setTimeout=setTimeout; c.clearTimeout=clearTimeout;
  c.chrome.tabs={query:async()=>[f.tab,f.tab],sendMessage:c.companionMessage};
  c.groupTabs.get=async()=>owner?.['groupTab:6']==='ads'?f.tab:null;
  assert.equal(await f.restore(),false);
  assert.equal(owner,undefined);
  c.chrome.tabs.query=async()=>[f.tab];
  assert.equal(await f.restore(),true);
  assert.equal(owner['groupTab:6'],'ads');
  assert.equal(f.messages.some(m=>m.type.includes('send')),false);
});

test('deferred journal needs matching committed turn and no later Send',async()=>{
  const f=fixture(), c=f.context, route=f.job.studio_resume;
  f.journal.retired=true;
  delete f.journal.protocol; delete f.journal.chatUrl;
  route.protocol={version:2,stages:['a','d','b','e'].map((ch,i)=>{
    const id=ch.repeat(64);
    const marker=i<3?'SC_AD_STAGE: '+id:'Sports Cave automatic ad job '+f.job.id;
    return {id,marker,complete:'SC_AD_GENERATED: '+id,prompt:marker+'\nfixture',text_only:i===3};
  })};
  c.keyFor=id=>id===route.receipt?'receipt':id;
  const next=route.protocol.stages[3].id;
  f.saved.set(next,{state:'uncertain'});
  assert.equal(await f.restore(),false);
  f.saved.delete(next);
  assert.equal(await f.restore(),false);
  const probe=c.companionMessage;
  c.companionMessage=async (id,m)=>m.type==='project:room-state'?
    {owned:true,chat_url:route.chat,sent:true,providerRejected:true,unavailable:true}:probe(id,m);
  assert.equal(await f.restore(),true);
  assert.equal(f.saved.get('journal').retired,false);
  assert.equal(f.saved.get('journal').index,2);
});
