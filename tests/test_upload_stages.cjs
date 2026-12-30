const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {test}=require('node:test');
const crypto=require('node:crypto');
const dir=path.join(__dirname,'../windows-upload-companion');
const chat='https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b-sc-mockups-uploads/c/01234567-0123-0123-0123-0123456789ab';
const job='01234567-0123-0123-0123-0123456789ac';
const receipt='e'.repeat(64);
const protocol={version:1,stages:['man-cave','office','living-room','shopify'].map((role,index)=>{
  const id='abcd'[index].repeat(64),marker='SC_UPLOAD_STAGE: '+id;
  return {id,marker,role,filename:role+'.webp',complete:'SC_ROOM_SAVED: '+id,
    prompt:marker+'\nOnly '+role+' for this stage.'};
})};
const bytes=Buffer.from('synthetic original bytes'),reference={name:'original.webp',type:'image/webp',
  size:bytes.length,data:bytes.toString('base64'),sha256:crypto.createHash('sha256').update(bytes).digest('hex')};
const copy=value=>value===undefined?undefined:JSON.parse(JSON.stringify(value));

const uploadChat=chat,uploadProtocol=protocol;
async function workerFixture({ads=false,refresh=false,senderUrl,tabUrl,permitTabUrl,senderTab=10,senderFrame=0,attachFiles=false,downloadFailure=false,version=1}={}){
  const chat=ads?'https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/c/'+job:uploadChat;
  senderUrl??=chat;tabUrl??=chat;permitTabUrl??=tabUrl;
  const protocol=copy(uploadProtocol);
  if(ads){
    protocol.version=2;
    protocol.stages.forEach((stage,i)=>{
      stage.marker=i===3?'Sports Cave automatic ad job '+job:'SC_AD_STAGE: '+stage.id;
      stage.prompt=stage.marker+'\nFrozen stage '+i;
      if(i===3)stage.text_only=true;
      else stage.complete='SC_AD_GENERATED: '+stage.id;
    });
  }
  const records={staffQueueJob:{id:job,tab:4}},sent=[],opened=[],diagnostics=[];
  let now=10000,lastIndex=0,unavailable=false,rejected=false,generating=false,complete=false,foreign=false,failAfterPermit=false,inPermit=false;
  const chrome={storage:{local:{get:async key=>({[key]:copy(records[key])}),
    set:async values=>Object.assign(records,copy(values))}},runtime:{id:'fixture',getManifest:()=>({version:'1.7.85'}),
    onMessage:{addListener(){}},onInstalled:{addListener(){}},onStartup:{addListener(){}}},
    alarms:{get:async()=>null,create:async()=>{},onAlarm:{addListener(){}}},tabs:{
      create:async options=>{opened.push(options);return {id:10,windowId:7};},
      update:async (id,options)=>{(context.tabUpdates??=[]).push({id,...options});},
      get:async id=>({id,windowId:7,url:inPermit?permitTabUrl:tabUrl}),
      sendMessage:async (_tab,message)=>{
        if(message.type==='project:cancel')return {stopped:true};
        if(message.type==='project:progress')return {chat_url:chat,finished:true,generating:false};
        if(message.type==='project:ready')return {ready:true};
        if(message.type==='project:room-state' && message.marker!==protocol.stages[0].marker)
          assert.equal(message.chatUrl,chat,'Later stages carry the bound conversation when the first turn is hidden');
        if(message.type==='project:room-state')return {owned:!foreign,sent:true,chat_url:chat,preparedSupport:true,editorClear:!context.hasDraft,generating,
          roomFailure:context.roomFailure,unavailable, image:complete || rejected,complete:complete && message.marker===protocol.stages[lastIndex].marker};
        if(message.type==='project:send'){
          inPermit=Boolean(message.continuation);
          const approved=await context.permit({id:message.id},{frameId:message.continuation?senderFrame:0,
            tab:{id:message.continuation?senderTab:10},url:message.continuation?senderUrl:opened[0].url});
          inPermit=false;
          if(!approved.ok)return {sent:false,reason:'Submission not reserved'};
          const journal=records['uploadStages:'+receipt];
          assert.equal(journal.state,'sending','Send boundary is durable before click');
          lastIndex=message.stage.index;complete=false;unavailable=false;
          sent.push(copy(message));
          if(failAfterPermit)throw Error('Lost acknowledgement');
          return {sent:true};
        }
        throw Error('Unexpected message '+message.type);
      }}};
  const context=vm.createContext({chrome,URL,AbortSignal,setTimeout,clearTimeout,setInterval,clearInterval,
    crypto:crypto.webcrypto,atob,Uint8Array,Date:{now:()=>now}});
  context.importScripts=file=>vm.runInContext(fs.readFileSync(path.join(dir,file),'utf8'),context);
  context.importScripts('worker.js');
  if(attachFiles)context.savedShopifyFiles=async()=>{
    if(downloadFailure)throw Error('Temporary saved-file read failed');
    return Array.from({length:8},(_,index)=>({...reference,name:'saved-'+index+'.webp'}));
  };
  const prompt='Run this Product Uploads workflow for fixture. https://www.dropbox.com/home/Fixture '+
    'STEP 5 — VERIFY EDITION OPS AND ATTACH THE ORIGINAL PSD';
  const selected=copy(protocol);if(attachFiles)selected.stages[3].shopify_files=true;
  if(version===2){
    selected.version=2;
    for(const stage of selected.stages.slice(0,3))stage.complete='SC_ROOM_GENERATED: '+stage.id;
    selected.stages[3].text_only=true;
    context.savedShopifyFiles=async()=>{throw Error('Text-only fourth prompt must never fetch attachments');};
  }
  if(ads){
    const opening={project:vm.runInContext('adProject',context),id:job,receipt,cover_stages:selected,
      workflow_mode:refresh?'creative_refresh':'publish_upload',reference};
    await context.startAd(opening);
    await vm.runInContext('queue',context);
    return {context,records,sent,opened,opening,chat,foreign(value){foreign=value;},setUnavailable(image=false){unavailable=true;rejected=image;},setComplete(){complete=true;},fail(){failAfterPermit=true;},advance(){now+=2000;}};
  }
  const start=()=>context.start({receipt,prompt,staffJob:job,reference,roomStages:selected,senderTab:4});
  assert.equal((await start()).accepted,true);
  await vm.runInContext('queue',context);
  return {context,records,sent,opened,start,setComplete(value){complete=value;},setGenerating(value){generating=value;},
    foreign(value){foreign=value;},failAfterPermit(){failAfterPermit=true;},advanceTime(ms){now+=ms;}};
}

test('one owned chat receives three separate room stages, then existing ChatGPT upload stage',async()=>{
  const f=await workerFixture(),{context,records,sent,opened}=f;
  assert.equal(sent.length,1);
  assert.equal(sent[0].prompt,protocol.stages[0].prompt);
  assert.equal(records['uploadStages:'+receipt].state,'submitted');
  for(let index=0;index<3;index++){
    const local=records.staffQueueJob;
    f.setGenerating(true);
    assert.equal(await context.observeUploadStage(local),null);
    await context.continueUploadStages(local,{version:1,index});
    assert.equal(sent.length,index+1);
    f.setGenerating(false);f.setComplete(true);
    assert.equal(await context.observeUploadStage(local),null);
    f.advanceTime(2000);
    const evidence=await context.observeUploadStage(local);
    assert.deepEqual(copy(evidence),{id:protocol.stages[index].id,index,complete:true});
    await context.continueUploadStages(local,{version:1,index:index+1});
    assert.equal(sent.length,index+2);
    const next=sent.at(-1);
    assert.equal(records['upload:'+protocol.stages[index+1].id].state,'submitted');
    assert.equal(records.uploadCompanionLast.state,'submitted');
    assert.equal(next.continuation,true);
    assert.equal(next.chatUrl,chat);
    assert.equal(next.prompt,protocol.stages[index+1].prompt);
    if(index<2)assert.deepEqual(next.reference,reference);
    else assert.equal(next.reference,undefined);
    // Replayed polls cannot send a stage twice.
    await context.continueUploadStages(local,{version:1,index:index+1});
    assert.equal(sent.length,index+2);
  }
  assert.equal(opened.length,1,'No extra chats');
  await f.start();
  assert.equal(sent.length,4,'Repeated source page start cannot replay anything');
});

test('later stages submit when the message sender retains the initial project URL',async()=>{
  const project='https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/project';
  const canonical=chat.replace('-sc-mockups-uploads','');
  for(const senderUrl of [project,canonical]){
    const f=await workerFixture({senderUrl});
    for(let index=1;index<=3;index++){
      f.setComplete(true);
      await f.context.observeUploadStage(f.records.staffQueueJob);
      f.advanceTime(2000);
      await f.context.observeUploadStage(f.records.staffQueueJob);
      await f.context.continueUploadStages(f.records.staffQueueJob,{version:1,index});
      assert.equal(f.sent.length,index+1,'Each prepared stage reaches the same submission path');
      assert.equal(f.records.uploadCompanionLast.state,'submitted');
    }
    assert.equal(f.opened.length,1);
  }
});

test('stage submission stays bound to its current chat, exact tab, frame and unsent journal',async()=>{
  const otherChat=chat.replace('0123456789ab','0123456789ff');
  for(const options of [{senderUrl:otherChat},{senderUrl:'https://example.com/'},
    {permitTabUrl:otherChat},{senderTab:11},{senderFrame:1}]){
    const f=await workerFixture(options);
    f.setComplete(true);await f.context.observeUploadStage(f.records.staffQueueJob);f.advanceTime(2000);
    await f.context.observeUploadStage(f.records.staffQueueJob);
    await f.context.continueUploadStages(f.records.staffQueueJob,{version:1,index:1});
    assert.equal(f.sent.length,1,'A changed destination cannot submit the next prompt');
    assert.equal(f.records['uploadStages:'+receipt].state,'attention');
  }
});

test('lost send acknowledgement survives worker state and never resubmits the room',async()=>{
  const f=await workerFixture(),local=f.records.staffQueueJob;
  f.setComplete(true);await f.context.observeUploadStage(local);f.advanceTime(2000);
  await f.context.observeUploadStage(local);
  f.failAfterPermit();
  await f.context.continueUploadStages(local,{version:1,index:1});
  assert.equal(f.records['uploadStages:'+receipt].state,'uncertain');
  assert.equal(f.records.uploadCompanionLast.state,'uncertain');
  await f.context.continueUploadStages(local,{version:1,index:1});
  await f.start();
  assert.equal(f.sent.length,2);
  f.foreign(true);
  const evidence=await f.context.observeUploadStage(local);
  assert.equal(evidence.complete,false);
  assert.equal(evidence.state,'uncertain');
});

test('intervening user work, cancellation and wrong stage cannot advance or open another chat',async()=>{
  for(const mode of ['user','cancel','jump']){
    const f=await workerFixture(),local=f.records.staffQueueJob;
    f.setComplete(true);await f.context.observeUploadStage(local);f.advanceTime(2000);
    await f.context.observeUploadStage(local);
    if(mode==='user')f.foreign(true);
    if(mode==='cancel')await f.context.stopStaffJob({...local,chatUrl:chat});
    await f.context.continueUploadStages(local,{version:1,index:mode==='jump'?3:1});
    assert.equal(f.sent.length,1);
    assert.equal(f.opened.length,1);
  }
});

test('terminal records release large original/prompt data but retain the non-replay journal',async()=>{
  const f=await workerFixture();
  await f.context.retireUploadStages(f.records.staffQueueJob);
  assert.equal(f.records['uploadStages:'+receipt].retired,true);
  assert.equal(f.records['uploadStages:'+receipt].reference,undefined);
  await f.start();
  assert.equal(f.sent.length,1);
});

test('new uploads attach the eight saved files only after all three individual rooms finish',async()=>{
  for(const downloadFailure of [false,true]){
    const f=await workerFixture({attachFiles:true,downloadFailure});
    for(let index=0;index<3;index++){
      const local=f.records.staffQueueJob;
      f.setComplete(true);await f.context.observeUploadStage(local);f.advanceTime(2000);
      await f.context.observeUploadStage(local);
      if(index===2&&downloadFailure){
        await assert.rejects(f.context.continueUploadStages(local,{version:1,index:3}),/read failed/);
        assert.equal(f.records['uploadStages:'+receipt].index,2);
        assert.equal(f.records['uploadStages:'+receipt].state,'submitted');
      }else await f.context.continueUploadStages(local,{version:1,index:index+1});
    }
    assert.equal(f.sent.length,downloadFailure?3:4);
    assert.ok(f.sent.slice(0,3).every(message=>!message.shopifyFiles));
    if(!downloadFailure)assert.equal(f.sent[3].shopifyFiles.length,8);
    assert.equal(f.opened.length,1);
  }
});

test('First room refusal stays on the original window and tab without resending the source',async()=>{
  const f=await workerFixture({version:2}),local=f.records.staffQueueJob,c=f.context;
  c.roomFailure='refusal';
  await c.observeUploadStage(local);f.advanceTime(2000);
  const failed=await c.observeUploadStage(local);
  const ticket={nonce:'first',stage:failed.id,index:0,job,role:'man-cave',filename:'man-cave.webp',failure:'refusal'};
  const held={version:2,index:0,hold:true,room_ticket:ticket};
  let count=0;
  c.chrome.runtime.sendNativeMessage=async()=>{count++;return {type:'product_room',receipt:{ticket,qa:true}};};
  const get=c.chrome.tabs.get;
  c.chrome.tabs.get=async id=>({...await get(id),windowId:8});
  await c.continueUploadStages(local,held);
  assert.equal(count,0);
  c.chrome.tabs.get=get;
  await c.continueUploadStages(local,held);
  assert.equal(count,1);
  assert.equal((await c.observeUploadStage(local)).receipt.ticket.nonce,'first');
  await c.continueUploadStages(local,{version:2,index:1,recovered:[failed.id]});
  assert.equal(f.sent.length,1);
  assert.equal(f.opened.length,1);
});

test('Product Uploads native ticket binds the failed slot and only permits a verified text finish',async()=>{
  const f=await workerFixture({version:2}),local=f.records.staffQueueJob,c=f.context;
  for(let index=0;index<2;index++){
    f.setComplete(true);await c.observeUploadStage(local);f.advanceTime(2000);
    await c.observeUploadStage(local);
    await c.continueUploadStages(local,{version:2,index:index+1});
  }
  c.roomFailure='refusal';
  assert.equal((await c.observeUploadStage(local)).settling,true);
  f.advanceTime(2000);
  const failed=await c.observeUploadStage(local);
  assert.equal(failed.failure,'refusal');
  const ticket={nonce:'fixture',stage:failed.id,index:2,job,role:'living-room',filename:'living-room.webp',failure:'refusal'};
  let calls=0;
  c.chrome.runtime.sendNativeMessage=async(host,message)=>{
    calls++;assert.deepEqual(copy(message),{product_room:ticket});
    return {type:'product_room',receipt:{ticket,qa:true}};
  };
  const held={version:2,index:2,hold:true,room_ticket:ticket};
  await c.continueUploadStages(local,{...held,room_ticket:{...ticket,job:'wrong'}});
  const tabs=c.chrome.tabs,original=tabs.get;
  for(const change of [{windowId:8},{url:chat.slice(0,-36)+job},
                        {discarded:true},{pendingUrl:chat},{windowId:undefined}]){
    tabs.get=async id=>({...await original(id),...change});
    await c.continueUploadStages(local,held);
  }
  tabs.get=original;
  local.chatTab=11;
  await c.continueUploadStages(local,held);
  local.chatTab=10;
  f.foreign(true);await c.continueUploadStages(local,held);f.foreign(false);
  f.setGenerating(true);await c.continueUploadStages(local,held);f.setGenerating(false);
  assert.equal(calls,0);
  const native=c.chrome.runtime.sendNativeMessage;
  c.chrome.runtime.sendNativeMessage=async()=>{
    tabs.get=async id=>({...await original(id),windowId:8});
    return {type:'product_room',receipt:{ticket,qa:true}};
  };
  await c.continueUploadStages(local,held);
  assert.equal(f.records['uploadStages:'+receipt].roomReceipt,undefined);
  tabs.get=original;
  c.chrome.runtime.sendNativeMessage=native;
  await c.continueUploadStages(local,held);
  await c.continueUploadStages(local,held);
  assert.equal(calls,1);
  assert.deepEqual(copy((await c.observeUploadStage(local)).receipt.ticket),ticket);
  const finish={version:2,index:3,recovered:[failed.id]};
  await c.continueUploadStages(local,finish);
  assert.equal(f.sent.length,3);
  finish.recovery_finish=protocol.stages[3].marker+'\nVerify the pinned room.';
  tabs.get=async id=>({...await original(id),windowId:8});
  await c.continueUploadStages(local,finish);
  assert.equal(f.sent.length,3);
  tabs.get=original;
  await c.continueUploadStages(local,finish);
  await c.continueUploadStages(local,finish);
  assert.equal(f.sent.length,4);
  assert.equal(f.sent[3].prompt,finish.recovery_finish);
  assert.equal(f.sent[3].reference,undefined);
  assert.equal(f.opened.length,1);
});

test('protect the worker-created room tab from discard and release only the same chat',async()=>{
  const f=await workerFixture({version:2});
  const local=f.records.staffQueueJob;
  assert.deepEqual(copy(f.context.tabUpdates),[{id:10,autoDiscardable:false}]);
  await f.context.observeUploadStage(local);
  await f.context.retireUploadStages(local);
  assert.deepEqual(copy(f.context.tabUpdates.at(-1)),{id:10,autoDiscardable:true});
  const moved=await workerFixture({version:2});
  await moved.context.observeUploadStage(moved.records.staffQueueJob);
  moved.context.chrome.tabs.get=async()=>({id:10,url:'https://example.com/'});
  await moved.context.retireUploadStages(moved.records.staffQueueJob);
  assert.equal(moved.context.tabUpdates.length,1);
});

test('v2 sends exactly three individual generation turns followed by one text-only final workflow',async()=>{
  const f=await workerFixture({version:2});
  for(let index=0;index<3;index++){
    const local=f.records.staffQueueJob;
    await f.context.continueUploadStages(local,{version:2,index:index+1});
    assert.equal(f.sent.length,index+1,'Cannot send the next prompt before its image returns');
    f.setComplete(true);await f.context.observeUploadStage(local);f.advanceTime(2000);
    const evidence=await f.context.observeUploadStage(local);
    assert.deepEqual(copy(evidence),{id:protocol.stages[index].id,index,complete:true,image:true});
    await f.context.continueUploadStages(local,{version:1,index:index+1});
    assert.equal(f.sent.length,index+1,'A stale protocol version cannot advance the new run');
    await f.context.continueUploadStages(local,{version:2,index:index+1});
    await f.context.continueUploadStages(local,{version:2,index:index+1});
    assert.equal(f.sent.length,index+2,'No duplicated next prompt');
  }
  assert.equal(f.opened.length,1);
  assert.ok(f.sent.slice(0,3).every(message=>message.reference?.name===reference.name&&!message.shopifyFiles));
  assert.equal(f.sent[3].stage.index,3);
  assert.equal(f.sent[3].reference,undefined);
  assert.equal(f.sent[3].shopifyFiles,undefined);
  assert.equal(f.sent[3].chatUrl,chat);
  const local=f.records.staffQueueJob;
  f.foreign(true);assert.equal(await f.context.observeUploadStage(local),null);
  f.foreign(false);
  assert.deepEqual(copy(await f.context.observeUploadStage(local)),{id:protocol.stages[3].id,index:3,submitted:true});
  const events=[];
  f.records.staffQueueCredential='paired';
  const original=f.context.chrome.tabs.sendMessage;
  f.context.chrome.tabs.sendMessage=async(tab,m)=>m.type==='project:progress' ?
    {chat_url:chat,finished:true,approvalPending:true} : original(tab,m);
  f.context.fetch=async(_,opts)=>{
    events.push(JSON.parse(opts.body));
    return {ok:true,json:async()=>({job:{id:job,stage:5,room_stage:{index:3,version:2}}})};
  };
  await f.context.staffQueueTick();
  assert.equal(events[0].approval_pending,true);
  assert.equal(events[0].state,'submitted');
  f.foreign(true);
  await f.context.staffQueueTick();
  assert.equal(events[1].approval_pending,undefined);
  assert.equal(f.sent.length,4);
});

test('recover only a confirmed pre-permit draft failure in the same chat',async()=>{
  const f=await workerFixture({version:2});
  const local=f.records.staffQueueJob;
  f.setComplete(true);
  await f.context.observeUploadStage(local);
  const journal=f.records['uploadStages:'+receipt];
  Object.assign(journal,{index:1,state:'attention'});
  const id=journal.protocol.stages[1].id;
  const stage={version:2,index:1};
  const reason='The restored draft could not be saved safely. It was left untouched.';
  for(const state of ['sending','uncertain','submitted','failed']){
    f.records['upload:'+id]={state,reason};
    await f.context.continueUploadStages(local,stage);
    assert.equal(f.sent.length,state==='failed'?2:1);
  }
  assert.equal(f.sent[1].stage.index,1);
  assert.equal(f.sent[1].chatUrl,chat);
});

test('Ads shares the durable four-stage sender, reconciles a lost acknowledgement and never replays',async()=>{
  const f=await workerFixture({ads:true}),{context,records,sent,opened,opening}=f;
  assert.equal(sent.length,1);
  const local={...records.publishAdJob,chatTab:10,adJob:job};
  for(let i=0;i<3;i++){
    f.setComplete();
    assert.equal(await context.observeUploadStage(local),null);
    f.advance();
    const evidence=await context.observeUploadStage(local);
    assert.equal(evidence.index,i);
    assert.equal(evidence.image,true);
    if(i===1)f.fail();
    await context.continueUploadStages(local,{version:2,index:i+1});
    await context.continueUploadStages(local,{version:2,index:i+1});
    assert.equal(sent.length,i+2);
    assert.equal(sent.at(-1).prompt,opening.cover_stages.stages[i+1].prompt);
  }
  assert.equal((await context.observeUploadStage(local)).submitted,true);
  await context.startAd(opening);
  assert.equal(opened.length,1);
  assert.equal(sent.length,4);
  for(const message of sent.slice(0,3))assert.deepEqual(message.reference,reference);
  assert.equal(sent[3].reference,undefined);
});

test('Ads polling never collects intermediate responses and hands off only after the fourth Send',async()=>{
  const f=await workerFixture({ads:true}),{context,records,sent,chat}=f;
  records.staffQueueCredential='fixture';
  let index=0,collections=0;
  context.fetch=async(_url,options)=>{
    const event=JSON.parse(options.body);
    if(event.staged_ads && event.id===job && event.chat_url===chat && event.cover_stage?.index===index){
      if(index===3 ? event.cover_stage.submitted : event.cover_stage.image && event.cover_stage.complete)index++;
    }
    return {ok:true,json:async()=>({job:{stage:'generating',id:job,cover_stage:index<4?{index,version:2}:null}})};
  };
  context.collectAd=async()=>{collections++;};
  const checks=[];
  context.setTimeout=(fn,ms)=>ms===1700 ? checks.push(fn) : setTimeout(fn,ms);
  for(let i=0;i<3;i++){
    f.setComplete();
    await context.adQueueTick();
    assert.equal(sent.length,i+1);
    assert.equal(checks.length,1);
    f.advance();
    await checks.shift()();
    assert.equal(sent.length,i+2,records.publishAdJob.transferError);
    assert.equal(collections,0);
  }
  await context.adQueueTick();
  assert.equal(collections,1);
  assert.equal(records['uploadStages:'+receipt].retired,true);
});

for(const rejected of [false,true]) test('Ads advances once after unavailable, returned image = '+rejected,async()=>{
  const f=await workerFixture({ads:true}),{context,records,sent}=f;
  const local={...records.publishAdJob,chatTab:10,adJob:job};
  f.setUnavailable(rejected);
  assert.equal(await context.observeUploadStage(local),null);
  f.advance();
  const proof=await context.observeUploadStage(local);
  assert.equal(proof.unavailable,true);
  assert.equal(proof.image,rejected);
  assert.equal(proof.reviewFailed,rejected);
  assert.equal(proof.complete,false);
  await context.continueUploadStages(local,{version:2,index:1});
  assert.equal(sent.length,2);
  assert.equal(sent[1].stage.previousUnavailable,true);
  assert.equal(sent[1].stage.index,1);
  f.setComplete();
  assert.equal(await context.observeUploadStage(local),null);
  f.advance();
  assert.equal((await context.observeUploadStage(local)).image,true);
  await context.continueUploadStages(local,{version:2,index:2});
  assert.equal(sent[2].stage.previousUnavailable,false);
});

test('Ads remembers an unavailable predecessor on a safe pre-Send draft retry',async()=>{
  const f=await workerFixture({ads:true}),{context,records,sent}=f;
  const local={...records.publishAdJob,chatTab:10,adJob:job};
  f.setUnavailable();
  await context.observeUploadStage(local);
  const journal=records['uploadStages:'+receipt];
  Object.assign(journal,{index:1,state:'attention',retriedBeforeSend:true,previousUnavailable:true,unavailable:false});
  const id=journal.protocol.stages[1].id;
  records['upload:'+id]={state:'failed',reason:'The restored draft could not be saved safely. It was left untouched.'};
  await context.continueUploadStages(local,{version:2,index:1});
  assert.equal(sent.length,2);
  assert.equal(sent[1].stage.previousUnavailable,true);
  const latest=records['uploadStages:'+receipt];
  assert.equal(latest.suggestionChecked,true);
  latest.state='attention';
  records['upload:'+id]={state:'failed',reason:'The restored draft could not be saved safely. It was left untouched.'};
  await context.continueUploadStages(local,{version:2,index:1});
  assert.equal(sent.length,2);
});

test('Ads recovers a spent legacy check only with an empty editor and no permit',async()=>{
  const f=await workerFixture({ads:true}),{context,records,sent}=f;
  const local={...records.publishAdJob,chatTab:10,adJob:job};
  f.setComplete(true);
  await context.observeUploadStage(local);
  const journal=records['uploadStages:'+receipt];
  Object.assign(journal,{index:1,state:'attention',retriedBeforeSend:true,suggestionChecked:true});
  const id=journal.protocol.stages[1].id;
  const failed=records['upload:'+id]={state:'failed',reason:'The restored draft could not be saved safely. It was left untouched.'};
  const check=()=>context.continueUploadStages(local,{version:2,index:1});
  context.hasDraft=true;await check();assert.equal(sent.length,1);
  context.hasDraft=false;
  for(const state of ['uncertain','sending','submitted']){
    failed.state=state;await check();assert.equal(sent.length,1);
  }
  failed.state='failed';f.foreign(true);await check();assert.equal(sent.length,1);
  f.foreign(false);await check();await check();assert.equal(sent.length,2);
  assert.equal(sent[1].id,id);
});

test('local cover backups use a job-specific filename and never repeat a completed download',async()=>{
  const {context,records}=await workerFixture({ads:true});
  const local={...records.publishAdJob,chatTab:10,adJob:job};
  const journal=records['uploadStages:'+receipt];
  local.chat_url=journal.chatUrl='https://chatgpt.com/g/g-p-6a6bd98cd6f081918788b544dcdecfc2/c/'+job;
  const downloads=[];
  context.chrome.downloads={download:async x=>downloads.push(x),search:async()=>[{state:'complete'}]};
  context.companionMessage=async(_,m)=>({id:m.id,data:'data:image/png;base64,iVBORw0KGgoAAA'});
  await context.saveAdCards(local,journal,2);await context.saveAdCards(local,journal,2);
  assert.equal(downloads.length,2);assert.ok(downloads[1].filename.endsWith(job+'/cover-2.png'));
  context.companionMessage=async(_,m)=>({id:m.id,data:'data:image/png;base64,PHNjcmlwdD4='});
  await context.saveAdCards(local,journal,3);assert.equal(downloads.length,2);
});

for(const refresh of [false,true]) test('Ads waits for one Photoshop receipt and resumes the original conversation, refresh='+refresh,async()=>{
  const f=await workerFixture({ads:true,refresh}),{context,records,sent,chat}=f;
  records.staffQueueCredential='paired';
  const original=context.chrome.tabs.sendMessage;
  let phase=0, sends=0, placements=0, confirmed=false;
  const seed='a'.repeat(32),marker='SC_STUDIO_'+seed+'_1_0';
  const step=()=>({id:seed,ad:job,marker,prompt:marker+' empty room',sent:phase>0,
    rooms:phase>=2?1:0,outputs:2,version:String(phase)});
  const chrome=context.chrome;
  Object.assign(context,{URLSearchParams,Blob,setTimeout:()=>0});
  chrome.tabs.sendMessage=async(tab,m)=>{
    if(m.type==='studio:bind')return {ok:m.chat===chat && tab===10};
    if(m.type==='studio:room'){
      assert.equal(tab,10);assert.equal(m.chat,chat);
      if(m.op==='check')return {state:'bound'};
      if(m.op==='prepare')return {state:'prepared'};
      if(m.op==='send'){assert.equal(phase,1);sends++;throw Error('lost acknowledgement');}
      return {state:'image',bytes:btoa('black room')};
    }
    const result=await original(tab,m);
    if(m.type==='project:room-state' && result.unavailable && m.detectRejection)result.providerRejected=true;
    if(m.type==='project:progress')result.blocked=true;
    return result;
  };
  chrome.runtime.sendNativeMessage=async()=>({type:'ready',version:1});
  chrome.runtime.connectNative=()=>{
    assert.equal(phase,2);
    let reply;
    return {onMessage:{addListener(fn){reply=fn;}},onDisconnect:{addListener(){}},disconnect(){},
      postMessage(message){
        if(message.source){assert.deepEqual(message.rooms,[null,null,'room']);return;}
        if(message.done)return;
        assert.equal(message.next,2);
        placements++;
        reply({type:'chunk',slot:2,data:btoa('finished')});
        reply({type:'ready',slot:2});
      }};
  };
  context.fetch=async(url,options)=>{
    const q=new URL(url).searchParams;
    if(!q.has('action')){
      const event=JSON.parse(options.body);
      assert.equal(event.state,'submitted');
      assert.equal(event.chat_url,chat);
      if(event.cover_stage?.providerRejected)confirmed=true;
      const status=confirmed && phase<3?{studio:step()}:{cover_stage:{version:2,index:phase===3?1:0}};
      return {ok:true,json:async()=>({job:{stage:'generating',id:job,...status}})};
    }
    assert.equal(q.get('ad'),job);
    assert.equal(q.get('version'),String(phase));
    switch(q.get('action')){
      case 'send': assert.equal(phase++,0);break;
      case 'room': assert.equal(phase++,1);break;
      case 'plan': return {ok:true,json:async()=>({rooms:[null,null,'room'],source:{},first:2})};
      case 'poll': break;
      case 'output': assert.equal(await options.body.text(),'finished');assert.equal(phase++,2);break;
      default: throw Error('unexpected '+q);
    }
    return {ok:true,json:async()=>phase===3?{}:step()};
  };
  f.setUnavailable();
  for(let i=0;i<5 && phase<3;i++){
    await context.adQueueTick();f.advance();
    assert.equal(sent.length,1);
  }
  assert.equal(phase,3,records.publishAdJob.transferError);
  assert.equal(sends,1);
  assert.equal(placements,1);assert.equal(f.opened.length,1);
  await context.adQueueTick();
  assert.equal(sent.length,2);
  assert.equal(sent[1].stage.previousUnavailable,true);
  assert.equal(sent[1].chatUrl,chat);
});

test('Photoshop receipt rides the next original Ads turn once, including duplicate callbacks',async()=>{
  const f=await workerFixture({ads:true}),{context,records,chat,sent}=f;
  const local={...records.publishAdJob,chatTab:10,adJob:job,chat_url:chat};
  f.setUnavailable();
  records.publishAdJob.chat_url=chat;
  await context.observeUploadStage(local);
  const recovery={url:chat,files:{0:'collector-hallway.jpg'}};
  const status={version:2,index:1,placed:['0','0'],recovery};
  assert.equal(await context.originalAdRoute(local,{id:job,recovery_chat:recovery,cover_stage:status},true),true);
  await context.continueUploadStages(local,status);
  await context.continueUploadStages(local,status);
  assert.equal(sent.length,2);
  assert.equal(sent[1].chatUrl,chat);
  assert.equal(sent[1].prompt.split('collector-hallway.jpg').length,2);
  assert.equal(sent[1].stage.previousUnavailable,true);
  assert.equal(records['uploadStages:'+receipt].handoffs[0].chat,job);
  assert.equal(records['uploadStages:'+receipt].handoffs[0].stage,sent[1].id);
  assert.equal(records['uploadStages:'+receipt].handoffs[0].state,'submitted');
  await context.retireUploadStages(local);
  assert.equal(records['uploadStages:'+receipt].handoffs[0].file,'collector-hallway.jpg');
});

test('Unreachable original stays pending and cannot open a new chat or repeat an open',async()=>{
  const f=await workerFixture({ads:true}),{context,records,chat,sent}=f;
  const local={...records.publishAdJob,chatTab:10,adJob:job,chat_url:chat};
  f.setUnavailable();
  await context.observeUploadStage(local);
  const response={id:job,recovery_chat:{url:chat,files:{0:'collector-hallway.jpg'}},cover_stage:{index:1,placed:['0']}};
  const urls=[];
  context.chrome.tabs.query=async()=>[];
  context.chrome.tabs.create=async o=>{urls.push(o.url);throw Error('offline');};
  for(let i=0;i<2;i++)assert.equal(await context.originalAdRoute(local,response,false),false);
  assert.deepEqual(urls,[]);
  assert.equal(records['adReturn:'+receipt].state,'pending-original');
  context.chrome.tabs.query=async()=>[{id:77,url:chat}];
  assert.equal(await context.originalAdRoute(local,response,false),false);
  assert.equal(records.publishAdJob.tab,10);
  response.recovery_chat.url=chat.replace(job,'00000000-0000-0000-0000-000000000000');
  assert.equal(await context.originalAdRoute(local,response,true),false);
  assert.equal(sent.length,1);
  assert.deepEqual(urls,[]);
});

test('Creative Refresh final export skips only locally placed slots and retains all copy rows',async()=>{
  const f=await workerFixture({ads:true,refresh:true}),{context,records,sent}=f;
  const local={...records.publishAdJob,chatTab:10,adJob:job};
  records['uploadStages:'+receipt].protocol.stages[3].prompt+=' Export the available JPEGs and the three-row ad_copy.csv. Export each cover as a JPEG: collector-hallway.jpg, architectural-wall.jpg, man-cave.jpg. EXACT CSV TEMPLATE — POPULATE ALL THREE ADS, DO NOT RETURN A BLANK TEMPLATE\ncolumns';
  for(let i=0;i<3;i++){
    if(i===1)f.setComplete();else f.setUnavailable();
    await context.observeUploadStage(local);f.advance();
    await context.observeUploadStage(local);
    await context.continueUploadStages(local,{version:2,index:i+1,placed:i===2?['0','2']:['0']});
  }
  assert.equal(sent.length,4);
  assert.match(sent[3].prompt,/slot\(s\) 1, 3 in Photoshop/);
  assert.match(sent[3].prompt,/architectural-wall.jpg/);
  assert.doesNotMatch(sent[3].prompt,/collector-hallway.jpg|man-cave.jpg/);
  assert.match(sent[3].prompt,/EXACT CSV TEMPLATE[^\n]+\ncolumns/);
  assert.match(sent[3].prompt,/all three rows of ad_copy.csv/);
});


test('Three saved Photoshop covers request just the CSV with the original contract',async()=>{
  const f=await workerFixture({ads:true}),{context,records,sent}=f;
  const local={...records.publishAdJob,chatTab:10,adJob:job};
  records['uploadStages:'+receipt].protocol.stages[3].prompt+=' Export the available JPEGs and the three-row ad_copy.csv. Export each cover as 1024 x 1024. Exact column order: frozen columns. Save the three JPEGs and populated ad_copy.csv individually. Attach the same four files together. Only when all three verified JPEGs and the verified CSV are downloadable';
  for(let i=0;i<3;i++){
    if(i===1)f.setComplete();else f.setUnavailable();
    await context.observeUploadStage(local);f.advance();
    await context.observeUploadStage(local);
    await context.continueUploadStages(local,{version:2,index:i+1,placed:i===2?['0','1','2']:['0']});
  }
  assert.equal(sent.length,4);
  assert.match(sent[3].prompt,/Attach only ad_copy.csv/);
  assert.match(sent[3].prompt,/Exact column order: frozen columns/);
  assert.doesNotMatch(sent[3].prompt,/JPEG|four files/);
  assert.match(sent[3].prompt,/all three rows of ad_copy.csv/);
});


test('Staged Ads collection waits for the original tab even before any Photoshop placement',async()=>{
  const {context,records,chat,opened}=await workerFixture({ads:true});
  const owner=records.publishAdJob;
  owner.chat_url=chat;
  context.chrome.tabs.get=async()=>null;
  context.chrome.tabs.query=async()=>{throw Error('Must not search for a replacement chat');};
  await context.collectAd({id:job,receipt,chat_url:chat},'fixture');
  assert.equal(opened.length,1);
  assert.equal(records.publishAdJob.tab,10);
});

test('Ads room never follows another window, tab, or conversation, including a move during prepare',async()=>{
  const f=await workerFixture({ads:true}),{context,records,chat,opened}=f;
  const owner=records.publishAdJob;
  owner.chat_url=chat;
  const journal=records['uploadStages:'+receipt];
  Object.assign(journal,{providerRejected:true,chatUrl:chat});
  const id='b'.repeat(32),marker='SC_STUDIO_'+id+'_1_0';
  const step={id,ad:job,marker,prompt:marker+' fixture',sent:false,rooms:0};
  const original={id:owner.tab,url:chat,windowId:owner.windowId};
  let current=original, messages=0, requests=0;
  context.setTimeout=()=>0;
  context.URLSearchParams=URLSearchParams;
  context.fetch=async()=>{requests++;throw Error('No network permitted');};
  context.chrome.tabs.get=async()=>current;
  context.chrome.runtime.sendNativeMessage=async()=>({type:'ready',version:1});
  context.chrome.tabs.sendMessage=async(tab,msg)=>{
    messages++;current={...original,windowId:17};
    assert.equal(msg.op,'prepare');return {state:'prepared'};
  };
  for(const diff of [{id:77},{windowId:17},{url:chat+'x'},{pendingUrl:chat+'x'}]){
    current={...original,...diff};
    await context.runAdStudio('fixture',step,owner,journal);
  }
  assert.equal(messages,0);
  current=original;
  await context.runAdStudio('fixture',step,owner,journal);
  assert.equal(messages,1);
  assert.equal(requests,0);
  assert.equal(opened.length,1);
});

test('new V2 uploads keep the same tab in an unfocused display window before the first permit',async()=>{
  const f=await workerFixture({version:2}),{context:c,records}=f;
  const key='uploadStages:'+receipt, journal=records[key];
  const session={},created=[],moves=[];
  const project=vm.runInContext('project',c);
  c.chrome.storage.session={get:async k=>({[k]:session[k]}),set:async v=>Object.assign(session,v)};
  let focused=false, priorURL=chat;
  c.chrome.windows={
    create:async opts=>{created.push(copy(opts));return {id:80+created.length};},
    get:async id=>({id,type:'normal',state:'normal',focused,
      tabs:[{id:session.uploadDisplayWindow.tabId,url:priorURL,active:true}]})
  };
  const tabs=c.chrome.tabs;
  tabs.get=async id=>({id,windowId:7,pendingUrl:project});
  tabs.move=async(id,opts)=>{moves.push({id,...opts});return {id,windowId:opts.windowId};};
  await c.rememberChatTab(job,10);
  assert.equal(created.length,0,'submitted jobs must never move');
  journal.state='opening';
  await c.rememberChatTab(job,11);
  assert.deepEqual(created,[{tabId:11,type:'normal',focused:false}]);
  await c.rememberChatTab(job,12);
  assert.deepEqual(moves,[{id:12,windowId:81,index:-1}]);
  assert.equal(session.uploadDisplayWindow.tabId,12);
  focused=true;await c.rememberChatTab(job,13);
  focused=false;priorURL='https://example.com';await c.rememberChatTab(job,14);
  assert.equal(created.length,3);assert.equal(moves.length,1);
  tabs.get=async id=>({id,windowId:7,url:chat});
  await c.rememberChatTab(job,15);
  assert.equal(created.length,3,'never move a conversation');
  assert.equal(f.sent.length,1);
});

test('hidden V2 room wakes after a matching server poll without sending or advancing',async()=>{
  const f=await workerFixture({version:2}),{context:c,records}=f;
  const local=records.staffQueueJob, key='uploadStages:'+receipt;
  await c.observeUploadStage(local);
  const tabs=c.chrome.tabs, get=tabs.get, send=tabs.sendMessage;
  let focused=false, active=false, probe=true, moved=false;
  c.chrome.windows={get:async()=>({type:'normal',state:'normal',focused})};
  tabs.get=async id=>({...await get(id),active,windowId:moved?77:7});
  tabs.sendMessage=async(id,msg)=>msg.probeRender?{wakeChat:probe}:send(id,msg);
  const wakes=()=>c.tabUpdates.filter(x=>x.active);
  const poll=(change={})=>c.continueUploadStages(local,{version:2,index:0,...change});
  await poll();
  f.advanceTime(91000);
  focused=true;await poll();focused=false;
  active=true;await poll();active=false;
  probe=false;await poll();probe=true;
  moved=true;await poll();moved=false;
  await poll({hold:true});
  records[key].state='uncertain';await poll();records[key].state='submitted';
  records.staffQueueJob={...local,receipt:'other'};await poll();records.staffQueueJob=local;
  assert.equal(wakes().length,0);
  await poll();await poll();
  assert.deepEqual(copy(wakes()),[{id:10,active:true,autoDiscardable:false}]);
  f.advanceTime(89000);await poll();
  assert.equal(wakes().length,1);
  f.advanceTime(2000);await poll();
  f.advanceTime(100000);await poll();
  assert.equal(wakes().length,2,'two attempts maximum if the first activation was lost');
  assert.equal(f.sent.length,1);
  assert.equal(records[key].index,0);
  assert.equal(await c.observeUploadStage(local),null);
  f.setComplete(true);
  assert.equal(await c.observeUploadStage(local),null);
  f.advanceTime(2000);
  assert.ok((await c.observeUploadStage(local)).complete);
  await poll({index:1});await poll({index:1});
  assert.equal(f.sent.length,2);
  f.advanceTime(91000);
  await poll({index:1});
  assert.equal(wakes().length,3);
  assert.equal(f.sent.length,2);
});

test('verified reference failure retries once on the same completed room before Send only',async()=>{
  const f=await workerFixture({version:2});
  const local=f.records.staffQueueJob, key='uploadStages:'+receipt;
  f.setComplete(true);
  await f.context.observeUploadStage(local);
  const journal=f.records[key];
  Object.assign(journal,{index:1,state:'attention'});
  const id=journal.protocol.stages[1].id;
  const failure={state:'failed',reason:'ChatGPT could not attach the verified black-frame WebP. The prompt was not sent without its original.'};
  const run=()=>f.context.continueUploadStages(local,{version:2,index:1});
  f.records['upload:'+id]=failure;
  await run();
  assert.equal(f.sent.length,1);
  f.advanceTime(31000);
  for(const state of ['sending','uncertain','submitted']){
    f.records['upload:'+id]={...failure,state};
    await run();
  }
  f.records['upload:'+id]=failure;
  f.foreign(true);await run();f.foreign(false);
  journal.roomOrigin.window=9;await run();journal.roomOrigin.window=7;
  f.setComplete(false);await run();f.setComplete(true);
  assert.equal(f.sent.length,1);
  await run();
  assert.equal(f.sent.length,2);
  assert.deepEqual(f.sent[1].reference,reference);
  assert.equal(f.sent[1].chatUrl,chat);
  assert.equal(f.records[key].retriedBeforeSend,true);
  f.records[key].state='attention';f.records['upload:'+id]=failure;
  f.advanceTime(31000);await run();
  assert.equal(f.sent.length,2);
});

test('signed Ads inspection reuses only a failed pre-permit turn in its exact saved chat once',async()=>{
  const f=await workerFixture({ads:true}),{context,records,sent}=f;
  records.publishAdJob.chat_url=f.chat;
  const local={...records.publishAdJob,chatTab:10,adJob:job};
  f.setComplete();await context.observeUploadStage(local);
  const journal=records['uploadStages:'+receipt];
  Object.assign(journal,{index:1,state:'attention'});
  const id=journal.protocol.stages[1].id;
  const failed=records['upload:'+id]={state:'failed',reason:'Waiting for enabled Send button.'};
  context.hasDraft=true;f.foreign(true);
  assert.equal((await context.observeUploadStage(local)).prepared_check,true);
  const check=(prepared_check)=>context.continueUploadStages(local,{version:2,index:1,prepared_check});
  await check(job);f.foreign(false);await check();
  for(const state of ['uncertain','sending','submitted']){
    failed.state=state;await check(job);
  }
  assert.equal(sent.length,1);
  failed.state='failed';await check(job);await check(job);
  assert.equal(sent.length,2);assert.equal(sent[1].id,id);assert.equal(sent[1].preparedCheck,true);
  assert.equal(records['uploadStages:'+receipt].checkedIncident,job);
});
