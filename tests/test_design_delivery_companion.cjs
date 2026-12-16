const assert=require('node:assert/strict');
const {test}=require('node:test');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto').webcrypto;
const uuid='11111111-1111-4111-8111-111111111111';
const source='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654-sports-cave-designs/c/'+uuid;
const psdUrl='https://chatgpt.com/library?file_id=libfile_fde3_f-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa_ef0689175b1081919579853be9ff5a21';
const jsonUrl=psdUrl.replace('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb');
const name='Original.psd';
const job={id:uuid,output:uuid,stage:5,chat:source,capability:'synthetic.'+'a'.repeat(64)};

function worker({wrongJson=false,missing=false,ambiguous=false}={}) {
  const store=new Map(),tabs=new Map([[1,{id:1,url:source,status:'complete'}]]),requests=[],listeners=[];
  const chrome={runtime:{id:'companion',onMessage:{addListener:f=>listeners.push(f)}},
    storage:{local:{get:async()=>({})}},tabs:{
      query:async()=>[...tabs.values()],get:async id=>tabs.get(id),
      create:async({url})=>{const tab={id:tabs.size+1,url,status:'complete'};tabs.set(tab.id,tab);return tab;},
      remove:async id=>tabs.delete(id),reload:async()=>{},
      sendMessage:async(id,m)=>{
        if(m.type==='project:design-links'){store.set('followups',(store.get('followups')||0)+1);return {sent:true};}
        if(m.type==='project:design-artifacts' && (missing||ambiguous))return {waiting:true,ambiguous};
        if(m.type==='project:design-artifacts')return {psd:{name,url:psdUrl},json:{name:'Original.upload.json',url:jsonUrl}};
        if(m.type==='project:design-library-json')assert.equal(m.output,uuid);
        if(m.type==='project:design-library-json')return {json:{morning_design_job_id:wrongJson?'another':uuid,upload_intent:'new_product',review_status:'needs_attention'}};
        const sender={id:'companion',tab:{id},frameId:0,url:tabs.get(id).url};
        await vm.runInContext('designDeliveryMessage',ctx)({nonce:m.nonce,action:'start',payload:{name,size:30,content_hash:'a'.repeat(64)}},sender);
        await vm.runInContext('designDeliveryMessage',ctx)({nonce:m.nonce,action:'chunk',data:Buffer.from('8BPS\x00\x01'+'x'.repeat(24),'binary').toString('base64'),offset:0,final:true},sender);
        return {complete:true};
      }
    }};
  const ctx=vm.createContext({chrome,URL,AbortSignal,crypto,atob,btoa,Uint8Array,setTimeout,clearTimeout,setInterval,clearInterval,
    queueId:/^[a-f0-9-]{36}$/,osOrigin:'https://sports-cave-image-factory.onrender.com',
    staffRead:async k=>store.get(k),staffWrite:async(k,v)=>store.set(k,v),
    fetch:async(url,options)=>{requests.push({url,options});const action=url.split('/').pop();
      const result=action==='start'?{state:'ready',offset:0}:action==='chunk'?{state:'complete',offset:30}:
        {state:'complete',metadata:{id:'id:psd',rev:'revision'},receipt:{id:'id:json',rev:'receipt-revision'}};
      return {ok:true,json:async()=>result};}});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../windows-upload-companion/design-delivery.js'),'utf8'),ctx);
  return {ctx,store,tabs,requests,run:code=>vm.runInContext(code,ctx)};
}

test('bound saved originals transfer automatically, then receipt prevents duplicate import',async()=>{
  const f=worker();
  await f.run('designDeliveryTick')([job]);
  assert.deepEqual(f.requests.map(r=>r.url.split('/').pop()),['start','chunk','receipt']);
  assert.equal(f.store.get('designDelivered:'+uuid).file_id,'id:psd');
  assert.equal(f.tabs.size,1);
  await f.run('designDeliveryTick')([job]);
  assert.equal(f.requests.length,3);
  assert.equal(f.requests[1].options.headers['X-Upload-Offset'],'0');
  assert.equal(f.requests[1].options.headers['X-Upload-Final'],'true');
});

test('different original receipt and unbound messages cannot create a transfer',async()=>{
  const f=worker({wrongJson:true});
  await f.run('designDeliveryTick')([job]);
  assert.equal(f.requests.length,0);
  assert.equal(f.store.get('designRecoveryReport').code,'identity');
  assert.match(f.store.get('designDeliveryError:'+uuid).message,/does not match/);
  await assert.rejects(f.run('designDeliveryMessage')({nonce:uuid,action:'status'},
    {id:'companion',frameId:0,tab:{id:1},url:source}),/Unbound/);
  assert.equal(f.requests.length,0);
});

test('Library allowlist accepts actual persistent IDs and rejects arbitrary pages and accounts',()=>{
  const f=worker(),normalize=f.run('designLibraryUrl');
  assert.equal(normalize(psdUrl+'&utm_source=chatgpt.com'),psdUrl);
  for(const url of ['https://evil.example/library?file_id=libfile_aaaaaaaa',psdUrl+'&account_id=another',
    psdUrl+'&redirect=https://evil.example',psdUrl+'#x',psdUrl.replace('libfile_','file_')])assert.equal(normalize(url),'');
});

function library({interrupt=false,wrongOrigin=false,tooLarge=false}={}) {
  const listeners=[],calls=[];
  const bytes=new Uint8Array(Buffer.from('8BPS\x00\x01'+'x'.repeat(200),'binary'));
  let acknowledged=0,failed=false;
  const location={href:psdUrl,origin:'https://chatgpt.com',pathname:'/library'};
  const chrome={runtime:{id:'companion',onMessage:{addListener:f=>listeners.push(f)},sendMessage:async m=>{
    calls.push(m);
    if(m.action==='start')return {state:'ready',offset:acknowledged};
    if(m.action==='status')return {state:acknowledged===bytes.length?'complete':'uploading',offset:acknowledged};
    assert.equal(m.offset,acknowledged);acknowledged+=atob(m.data).length;
    if(interrupt&&!failed){failed=true;throw Error('HTTP response lost after commit');}
    return {state:'complete',offset:acknowledged};
  }}};
  const ctx=vm.createContext({chrome,location,URL,Blob,Uint8Array,crypto,AbortSignal,atob,btoa,
    fetch:async()=>({ok:true,url:wrongOrigin?'https://evil.example/content':'https://chatgpt.com/api/library/files/'+new URL(psdUrl).searchParams.get('file_id')+'/content',
      body:new ReadableStream({start(c){c.enqueue(tooLarge?new Uint8Array(32769):bytes);c.close();}})})});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../windows-upload-companion/design-library.js'),'utf8'),ctx);
  return {calls,request:m=>new Promise(resolve=>listeners[0](m,{id:'companion'},resolve))};
}

test('Library source streams original PSD and resumes from acknowledgement after lost response',async()=>{
  const f=library({interrupt:true});
  const result=await f.request({type:'project:design-library-psd',url:psdUrl,name,nonce:uuid});
  assert.equal(result.complete,true);
  assert.deepEqual(f.calls.map(x=>x.action),['start','chunk','status']);
  assert.equal(f.calls[0].payload.size,206);
  assert.match(f.calls[0].payload.content_hash,/^[a-f0-9]{64}$/);
});

test('Library original rejects redirects and oversized JSON before any upload',async()=>{
  const f=library({wrongOrigin:true});
  assert.match((await f.request({type:'project:design-library-psd',url:psdUrl,name,nonce:uuid})).error,/unavailable/);
  assert.equal(f.calls.length,0);
  const g=library({tooLarge:true});
  assert.match((await g.request({type:'project:design-library-json',url:psdUrl})).error,/exceeds/);
  assert.equal(g.calls.length,0);
});


test('missing links report a retry, ask once in the bound chat and never upload guessed files',async()=>{
  const f=worker({missing:true});
  const run=f.run('designDeliveryTick');
  await run([job]);
  assert.equal(f.store.get('designRecoveryReport').code,'links');
  assert.equal(f.store.get('followups'),undefined);
  for(let n=0;n<2;n++){
    f.store.delete('designRecoveryReport');
    await run([{...job,request_links:true,revision:2}]);
  }
  assert.equal(f.store.get('followups'),1);
  assert.equal(f.requests.length,0);
  const other=worker({ambiguous:true});
  await other.run('designDeliveryTick')([{...job,request_links:true}]);
  assert.equal(other.store.get('designRecoveryReport').code,'ambiguous');
  assert.equal(other.store.get('followups'),undefined);
  assert.equal(other.requests.length,0);
});

test('protected job reads only matching assets, streams from native host, and verifies both revisions', async()=>{
  const f=worker(), {chrome}=f.ctx;
  const binding='c'.repeat(64), actions=[];
  const files={mask:{name:uuid+'.mask.png',url:psdUrl},plate:{name:uuid+'.plate.png',url:psdUrl.replace('aaaaaaaa','dddddddd')},
    json:{name:uuid+'.upload.json',url:jsonUrl}};
  chrome.tabs.sendMessage=async(id,m)=>{
    if(m.type==='project:design-artifacts'){assert.ok(m.protected);return files;}
    if(m.type==='project:design-library-json')assert.equal(m.output,uuid);
    if(m.type==='project:design-library-json')return {json:{morning_design_job_id:uuid,upload_intent:'new_product'}};
    assert.equal(m.type,'project:design-library-png');
    return {data:'YWJj'};
  };
  let answer;
  chrome.runtime.connectNative=()=>({
    onMessage:{addListener:f=>{answer=f;}},onDisconnect:{addListener:()=>{}},disconnect:()=>{},
    postMessage:m=>{
      actions.push(m.action);
      if(m.action==='read')return answer({offset:m.offset,data:Buffer.alloc(30).toString('base64')});
      assert.equal(m.output,uuid);assert.equal(m.binding,binding);
      if(m.action==='assemble')return answer({descriptor:{name,size:30,content_hash:'a'.repeat(64)},
        review:{morning_design_job_id:uuid}});
      answer({accepted:m.action});
    }
  });
  const original=f.ctx.fetch;
  let stale=true;
  f.ctx.fetch=async(url,options)=>{
    const r=await original(url,options),v=await r.json();
    if(v.receipt){
      Object.assign(v.metadata,{name,size:30,content_hash:'a'.repeat(64)});
      v.receipt.name=stale?'Wrong.upload.json':'Original.upload.json';
    }
    return {...r,json:async()=>v};
  };
  const run=()=>f.run('designDeliveryTick')([{...job,protected:binding}]);
  await run();
  assert.deepEqual(actions,['mask','plate','assemble','read']);
  assert.equal(f.store.get('designDelivered:'+uuid),undefined);
  stale=false;f.store.delete('designRecoveryReport');
  await run();
  assert.equal(f.store.get('designDelivered:'+uuid).receipt_revision,'receipt-revision');
  assert.equal(f.tabs.size,1);
});

test('paired Edge download verifies the named PSD before transfer and rejects ambiguity',async()=>{
  const f=worker(),{chrome}=f.ctx;
  const send=chrome.tabs.sendMessage,fetch=f.ctx.fetch;
  let started,receive;
  chrome.runtime.sendNativeMessage=async()=>({review_download:1});
  chrome.tabs.sendMessage=async(id,m)=>{
    if(m.type!=='project:design-library-psd')return send(id,m);
    assert.ok(m.nativeDownload);
    return {downloadStarted:started=Date.now()};
  };
  const item=()=>({url:'blob:https://chatgpt.com/'+uuid,filename:'Downloads/Original (2).psd',
    startTime:new Date(started).toISOString(),state:'complete',exists:true,danger:'safe',fileSize:30});
  chrome.downloads={search:async()=>[item(),{...item(),url:'https://other.example/file'}]};
  chrome.runtime.connectNative=()=>({onMessage:{addListener:cb=>receive=cb},onDisconnect:{addListener(){}},
    disconnect(){},postMessage(m){
      if(m.action==='read')return receive({offset:m.offset,data:Buffer.alloc(30).toString('base64')});
      assert.equal(m.action,'review_download');
      assert.equal(m.filename,'Original (2).psd');
      assert.equal(m.output,uuid);
      receive({inspection:'verified|28|001 / 100',descriptor:{size:30,name,content_hash:'a'.repeat(64)}});
    }});
  f.ctx.fetch=async(...args)=>{
    const res=await fetch(...args),json=await res.json();
    if(json.metadata){
      Object.assign(json.metadata,{name,size:30,content_hash:'a'.repeat(64)});
      json.receipt.name='Original.upload.json';
    }
    return res;
  };
  await f.run('designDeliveryTick')([job]);
  assert.deepEqual(f.requests.map(r=>r.url.split('/').pop()),['start','chunk','receipt']);
  assert.equal(f.store.get('designDelivered:'+uuid).inspection,'verified|28|001 / 100');
  chrome.downloads.search=async()=>[item(),item()];
  await assert.rejects(f.run('reviewDownloadItem')(name,psdUrl,started),/Ambiguous/);
});

test('only a matching released job forwards the Photoshop request and missing approval never uploads',async()=>{
  const f=worker(),{chrome}=f.ctx, fallback={output:uuid,title:'Test',edit:false};
  let receive;
  const sent=[];
  chrome.runtime.connectNative=()=>({onMessage:{addListener:cb=>receive=cb},onDisconnect:{addListener(){}},
    disconnect(){},postMessage(m){sent.push(m);receive(m.fallback?{failure:'photo_required'}:{waiting:true});}});
  for(const stage of [2,5])await f.run('designDeliveryTick')([{...job,stage,export_pair:true,fallback}]);
  assert.equal(sent[0].fallback,undefined);
  assert.equal(sent[1].fallback.output,uuid);
  assert.equal(f.store.get('designRecoveryReport').code,'photo_required');
  assert.equal(f.requests.length,0);
});

test('export inbox runs without a chat or Accept and requires a verified pair',async()=>{
  const f=worker(),{chrome}=f.ctx;
  f.tabs.clear();
  chrome.tabs.query=async()=>{throw Error('Chat is closed');};
  const tick=()=>f.run('designDeliveryTick')([{...job,stage:2,export_pair:true}]);
  let receive,mode='waiting';
  chrome.runtime.connectNative=()=>({onMessage:{addListener:cb=>receive=cb},onDisconnect:{addListener(){}},
    disconnect(){},postMessage(m){
      if(m.action==='read')return receive({offset:m.offset,data:Buffer.alloc(30).toString('base64')});
      assert.equal(m.action,'review_export');
      assert.equal(m.output,uuid);
      if(mode==='waiting')return receive({waiting:true});
      receive({inspection:'verified|28|001 / 100',descriptor:{size:30,name,content_hash:'a'.repeat(64)},
        review:{morning_design_job_id:mode==='wrong'?'other':uuid,upload_intent:'new_product',psd_sha256:'b'.repeat(64)}});
    }});
  await tick();
  assert.equal(f.store.get('designRecoveryReport'),undefined);
  mode='wrong';await tick();
  assert.equal(f.store.get('designRecoveryReport').code,'identity');
  assert.equal(f.requests.length,0);
  f.store.delete('designRecoveryReport');
  mode='missingReceipt';await tick();
  assert.equal(f.store.get('designDelivered:'+uuid),undefined);
  f.store.delete('designRecoveryReport');
  const fetch=f.ctx.fetch;
  f.ctx.fetch=async(...args)=>{
    const res=await fetch(...args),json=await res.json();
    if(json.metadata){
      Object.assign(json.metadata,{name,size:30,content_hash:'a'.repeat(64)});
      json.receipt.name='Original.upload.json';
    }
    return res;
  };
  await tick();
  assert.equal(f.store.get('designDelivered:'+uuid).receipt_revision,'receipt-revision');
  await tick();
  assert.equal(f.requests.length,6);
  assert.equal(f.tabs.size,0);
});
