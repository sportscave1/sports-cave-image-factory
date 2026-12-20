const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),crypto=require('node:crypto');
const dir=path.join(__dirname,'../windows-upload-companion');
const chat='https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b-sc-mockups-uploads/c/01234567-0123-0123-0123-0123456789ab';
const job='01234567-0123-0123-0123-0123456789ac',id='f'.repeat(64),copy=x=>JSON.parse(JSON.stringify(x));
const roles=['black-frame','man-cave','office','living-room','size-guide','oak-frame','white-frame','unframed'];
const bytes=Buffer.from('RIFF0000WEBPfixture');
const files=roles.map(role=>({name:role+'.webp',type:'image/webp',size:bytes.length,
  data:bytes.toString('base64'),sha256:crypto.createHash('sha256').update(bytes).digest('hex')}));
const resumed={id:job,stage:5,shopify_resume:{id,marker:'SC_UPLOAD_STAGE: '+id,chat_url:chat,
  anchor:'SC_UPLOAD_STAGE: '+'a'.repeat(64),previous_marker:'SC_UPLOAD_STAGE: '+'d'.repeat(64),
  prompt:'SC_UPLOAD_STAGE: '+id+'\nResume Shopify. Generate nothing.'}};

function fixture({loseAck=false,cancelled=false,ready=true,wrongTab=false,badFile=false,fetchFail=false}={}){
  const records={staffQueueCredential:'t'.repeat(43)},sent=[],opened=[],requests=[];
  let context,owned=false;
  const chrome={storage:{local:{get:async key=>({[key]:records[key]&&copy(records[key])}),
    set:async value=>Object.assign(records,copy(value))}},runtime:{id:'fixture',getManifest:()=>({version:'1.7.87'}),
    onMessage:{addListener(){}},onStartup:{addListener(){}},onInstalled:{addListener(){}}},
    alarms:{get:async()=>({}),create:async()=>{},onAlarm:{addListener(){}}},tabs:{
      query:async()=>[{id:10,url:chat},{id:11,url:chat.replace(/ab$/,'ad')}],
      create:async options=>{opened.push(options);return {id:12};},
      get:async()=>({id:10,url:wrongTab?'https://chatgpt.com/':chat}),
      sendMessage:async(tab,message)=>{
        if(message.type==='project:shopify-ready')return {ready};
        if(message.type==='project:empty-room'){
          assert.equal(message.op,'check');assert.equal(message.marker,resumed.shopify_resume.previous_marker);
          return {state:ready?'bound':'review'};
        }
        if(message.type==='project:room-state')return {owned,responded:owned};
        assert.equal(message.type,'project:send');assert.equal(tab,10);
        const approved=await context.permit({id:message.id},{frameId:0,tab:{id:10},url:chat});
        if(!approved.ok)return {sent:false};
        assert.equal(records['uploadShopifyRecovery:'+id].state,'sending');
        sent.push(copy(message));owned=true;
        if(loseAck)throw Error('lost acknowledgement');
        return {sent:true};
      }}};
  const fetch=async(url,options)=>{
    assert.equal(new URL(url).origin,'https://sports-cave-image-factory.onrender.com');
    assert.equal(options.credentials,'omit');assert.equal(options.headers.Authorization,'Bearer '+'t'.repeat(43));
    const body=JSON.parse(options.body);requests.push(body);
    assert.equal(body.id,job);
    if(body.control)return {ok:true,json:async()=>cancelled?{stop:{id:job}}:{}};
    assert.equal(body.stage,id);
    if(fetchFail)throw Error('temporary Dropbox read failure');
    const value=body.role?copy(files[roles.indexOf(body.role)]):{files:files.map((file,index)=>({name:file.name,size:file.size,role:roles[index]}))};
    if(body.role&&badFile)value.sha256='0'.repeat(64);
    return {ok:true,json:async()=>value};
  };
  context=vm.createContext({chrome,fetch,URL,AbortSignal,setTimeout,clearTimeout,setInterval,clearInterval,
    crypto:crypto.webcrypto,atob,Uint8Array,Date});
  context.importScripts=file=>vm.runInContext(fs.readFileSync(path.join(dir,file),'utf8'),context);
  context.importScripts('worker.js');
  return {context,records,sent,opened,requests,setOwned(value){owned=value;}};
}

test('explicit recovered finish checks the original plate and cannot repeat Send',async()=>{
  for(const ready of [false,true]){
    const f=fixture({ready}),job=copy(resumed);
    Object.assign(job.shopify_resume,{empty_finish:true,text_only:true});
    await f.context.continueShopifyRecovery(job,null);
    await f.context.continueShopifyRecovery(job,null);
    assert.equal(f.sent.length,ready?1:0);
    if(ready){
      assert.equal(f.sent[0].stage.emptyFinish,true);
      assert.equal(f.sent[0].shopifyFiles,undefined);
    }
  }
});

test('Shopify-only recovery uses the exact saved chat and bytes, persists no bytes, submits once',async()=>{
  const f=fixture();
  await f.context.continueShopifyRecovery(copy(resumed),null);
  assert.equal(f.sent.length,1);assert.equal(f.opened.length,0);
  assert.deepEqual(f.sent[0].shopifyFiles,files);
  assert.equal(f.sent[0].reference,undefined);assert.equal(f.sent[0].stage.index,3);
  assert.equal(f.records['uploadShopifyRecovery:'+id].state,'submitted');
  assert.equal(f.records.staffQueueJob.chatUrl,chat);
  assert.equal(JSON.stringify(f.records).includes('data'),false,'Do not retain image payloads in extension storage');
  await f.context.continueShopifyRecovery(copy(resumed),f.records.staffQueueJob);
  assert.equal(f.sent.length,1);assert.equal(f.requests.length,10);
});

test('lost Shopify Send acknowledgement remains uncertain and cannot be replayed',async()=>{
  const f=fixture({loseAck:true});
  await f.context.continueShopifyRecovery(copy(resumed),null);
  assert.equal(f.records['uploadShopifyRecovery:'+id].state,'uncertain');
  await f.context.continueShopifyRecovery(copy(resumed),f.records.staffQueueJob);
  assert.equal(f.sent.length,1);
});

test('cancellation, old content script, wrong tab and corrupt bytes cannot submit or create a chat',async()=>{
  for(const options of [{cancelled:true},{ready:false},{wrongTab:true},{badFile:true},{fetchFail:true}]){
    const f=fixture(options);
    await f.context.continueShopifyRecovery(copy(resumed),null).catch(()=>{});
    assert.equal(f.sent.length,0);assert.equal(f.opened.length,0);
  }
});

test('old failed assistant response is ignored until the new recovery turn has its own reply',async()=>{
  const f=fixture(),local={shopifyResume:id,shopifyMarker:resumed.shopify_resume.marker,
    shopifyAnchor:resumed.shopify_resume.anchor,chatTab:10},old={blocked:true,reason:'old SHOPIFY blocker'};
  assert.equal(await f.context.shopifyRecoveryProgress(local,old),undefined);
  f.setOwned(true);
  assert.equal((await f.context.shopifyRecoveryProgress(local,old)).blocked,true);
});

test('v2 fourth-prompt recovery reuses the same chat and sends no image attachments',async()=>{
  const f=fixture({fetchFail:true}),job=copy(resumed);
  job.shopify_resume.text_only=true;
  await f.context.continueShopifyRecovery(job,null);
  assert.equal(f.sent.length,1);assert.equal(f.opened.length,0);
  assert.equal(f.sent[0].reference,undefined);assert.equal(f.sent[0].shopifyFiles,undefined);
  assert.equal(f.sent[0].chatUrl,chat);
  assert.equal(f.requests.length,1,'Only the cancellation checkpoint, no file-transfer requests');
});
