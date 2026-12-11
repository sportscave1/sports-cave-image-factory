const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const {test}=require('node:test');
function fixture({finished=false,blocked=false,generating=false,state='submitted',holdProgress=false}={}) {
  const id='00000000-0000-0000-0000-000000000001',receipt='a'.repeat(64);
  const records=new Map([['staffQueueCredential','x'.repeat(43)],['staffQueueJob',{id,receipt,tab:1,chatTab:2}],
    ['upload:'+receipt,{state,time:1}]]);
  const messages=[],removed=[];
  const chat='https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/c/00000000-0000-0000-0000-000000000002';
  let reply={stop:{id}},events,releaseProgress,onMessage;
  const requests=[];
  const chrome={runtime:{getManifest:()=>({version:'1.3.4'}),onMessage:{addListener(fn){onMessage=fn;}},onStartup:{addListener(){}},onInstalled:{addListener(){}}},
    alarms:{onAlarm:{addListener(){}},get:async()=>null,create:async()=>{}},
    storage:{local:{get:async key=>({[key]:records.get(key)}),set:async values=>Object.entries(values).forEach(([key,value])=>records.set(key,value))}},
    tabs:{get:async tab=>({id:tab,url:tab===2 ? chat : 'https://sports-cave-image-factory.onrender.com/?staff_upload_job='+id}),
      sendMessage:async(tab,message)=>{messages.push({tab,...message});if(holdProgress&&message.type==='project:progress')return new Promise(resolve=>{releaseProgress=resolve;});return message.type==='project:cancel'?{stopped:true}:
        {finished,blocked,generating,reason:blocked?'ChatGPT error: Network error':'',activity:'stable',chat_url:chat};},
      remove:async tab=>removed.push(tab),reload:async()=>{}}};
  const ctx=vm.createContext({chrome,URL,AbortSignal,Date,setTimeout,clearTimeout,setInterval:()=>1,clearInterval(){},fetch:async(_,options)=>{
    events=JSON.parse(options.body);requests.push(events);return {ok:true,json:async()=>reply};}});
  ctx.importScripts=file=>vm.runInContext(fs.readFileSync('windows-upload-companion/'+file,'utf8'),ctx);
  ctx.importScripts('worker.js');
  return {id,receipt,chat,records,messages,removed,requests,events:()=>events,respond:value=>reply=value,run:code=>vm.runInContext(code,ctx),
    release:value=>releaseProgress(value),invoke:(message,sender)=>new Promise(resolve=>{if(!onMessage(message,sender,resolve))resolve();})};
}
test('server cancellation stops only the owned ChatGPT response and upload tab, and journals cancellation',async()=>{
  const f=fixture();await f.run('staffQueueTick()');
  assert.deepEqual(f.messages.filter(m=>m.type==='project:cancel').map(m=>m.tab),[2]);
  assert.deepEqual(f.removed,[1]);
  assert.equal(f.records.get('upload:'+f.receipt).state,'cancelled');
  assert.equal(f.records.get('staffQueueJob'),null);
});
test('completed but unverified conversation remains available for verification',async()=>{
  const f=fixture({finished:true});f.respond({job:{id:f.id,stage:5}});
  await f.run('staffQueueTick()');
  f.records.get('staffQueueJob').idleSince=Date.now()-4*60*1000;
  await f.run('staffQueueTick()');
  assert.equal(f.events().state,'submitted');
});
test('live ChatGPT errors propagate to the server',async()=>{
  const f=fixture({blocked:true});f.respond({});await f.run('staffQueueTick()');
  assert.equal(f.events().state,'blocked');assert.match(f.events().reason,/Network error/);
});

test('uncertain handoff still reports a completed blocker without resending',async()=>{
  const f=fixture({state:'uncertain',finished:true,blocked:true});f.respond({});
  await f.run('staffQueueTick()');
  assert.equal(f.events().state,'blocked');
  assert.match(f.events().reason,/Network error/);
  assert.deepEqual(f.messages.map(m=>m.type),['project:progress']);
});

test('an observed response recovers an uncertain receipt without claiming publication',async()=>{
  const f=fixture({state:'uncertain',finished:true});f.respond({job:{id:f.id,stage:5}});
  await f.run('staffQueueTick()');
  assert.equal(f.events().state,'submitted');
  assert.equal(f.records.get('upload:'+f.receipt).state,'submitted');
  assert.deepEqual(f.messages.map(m=>m.type),['project:progress']);
});

test('uncertainty without a response remains uncertain and an active response is not blocked',async()=>{
  for(const generating of [false,true]) {
    const f=fixture({state:'uncertain',blocked:generating,generating});f.respond({});
    await f.run('staffQueueTick()');
    assert.equal(f.events().state,'uncertain');
    assert.deepEqual(f.messages.map(m=>m.type),['project:progress']);
  }
});

test('cancel bypasses a stalled progress observation and its late reply cannot revive the upload',async()=>{
  const f=fixture({holdProgress:true});
  const tick=f.run('staffQueueTick()');
  for(let i=0;i<30&&!f.messages.length;i++)await Promise.resolve();
  assert.equal(f.messages[0].type,'project:progress');
  assert.equal((await f.run('cancelStaffQueueJob("'+f.id+'")')).stopped,true);
  assert.equal(f.records.get('staffQueueJob'),null);
  assert.equal(f.records.get('upload:'+f.receipt).state,'cancelled');
  assert.deepEqual(f.requests,[{id:f.id,control:'cancel'}]);
  f.release({finished:true,activity:'late',chat_url:f.chat});await tick;
  assert.equal(f.records.get('staffQueueJob'),null);
  assert.equal(f.records.get('upload:'+f.receipt).state,'cancelled');
  assert.deepEqual(f.removed,[1]);
});

test('page hints need server confirmation, the exact dispatch, and a trusted top-level OS page',async()=>{
  const f=fixture();f.respond({});
  assert.equal((await f.run('cancelStaffQueueJob("'+f.id+'")')).stopped,false);
  assert.equal(f.messages.length,0);
  const sender={frameId:0,url:'https://sports-cave-image-factory.onrender.com/'};
  f.respond({stop:{id:f.id}});
  assert.equal(await f.invoke({type:'os:cancel-upload',id:f.id},{...sender,frameId:1}),undefined);
  assert.equal(await f.invoke({type:'os:cancel-upload',id:f.id},{...sender,url:sender.url.replace('.com/','.com.evil.test/')}),undefined);
  assert.equal((await f.run('cancelStaffQueueJob("00000000-0000-0000-0000-000000000099")')).stopped,false);
  assert.equal((await f.invoke({type:'os:cancel-upload',id:f.id},sender)).stopped,true);
  assert.equal(f.messages.filter(message=>message.type==='project:cancel').length,1);
});

test('active uploads report their exact conversation and schedule a five-second follow-up',async()=>{
  const f=fixture({generating:true});f.respond({job:{id:f.id,stage:5}});
  await f.run('staffQueueTick()');
  assert.equal(f.events().chat_url,f.chat);
  assert.equal(f.events().state,'submitted');
  assert.notEqual(f.run('staffFastTimer'),null);
  f.run('clearTimeout(staffFastTimer)');
});
