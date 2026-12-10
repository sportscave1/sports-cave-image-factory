const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');

function fixture(){
  const listeners=new Map(), intervals=new Map(),timeouts=new Map(),requests=[];
  let sequence=0;
  const element=()=>({style:{},append(){},replaceChildren(){},setAttribute(){},getBoundingClientRect:()=>({height:24})});
  const root=element(),parent={postMessage(){}},document={hidden:false,getElementById:()=>root,createElement:element};
  const add=(name,fn)=>{if(!listeners.has(name))listeners.set(name,new Set());listeners.get(name).add(fn);};
  const ctx={document,parent,AbortController,location:{origin:'https://fixture.test'},
    crypto:{randomUUID:()=>String(++sequence)},requestAnimationFrame:fn=>fn(),
    setTimeout:fn=>{const id=++sequence;timeouts.set(id,fn);return id;},clearTimeout:id=>timeouts.delete(id),
    setInterval:fn=>{const id=++sequence;intervals.set(id,fn);return id;},clearInterval:id=>intervals.delete(id),
    ResizeObserver:class{observe(){}},addEventListener:add,frameElement:{}};
  ctx.window=ctx;
  const context=vm.createContext(ctx),windowObject=vm.runInContext('window',context);
  ctx.removeEventListener=(name,fn)=>listeners.get(name)?.delete(fn);
  ctx.postMessage=message=>{
    requests.push(message);
    queueMicrotask(()=>{for(const fn of [...listeners.get('message')||[]])fn({source:windowObject,origin:ctx.location.origin,
      data:{...message,direction:'response',result:{paired:true}}});});
  };
  vm.runInContext(fs.readFileSync('components/product_upload_gallery/app.js','utf8'),context);
  const render=args=>{for(const fn of [...listeners.get('message')||[]])fn({source:parent,data:{type:'streamlit:render',args}});};
  const settle=async()=>{for(let i=0;i<8;i++)await Promise.resolve();};
  return {ctx,intervals,requests,render,settle,hide:()=>{for(const fn of listeners.get('pagehide')||[])fn();}};
}

test('persistent reconnect wakes only the paired workflow, without overlapping or resending a prompt',async()=>{
  const f=fixture();f.render({mode:'queue-wake',persistent:true});await f.settle();
  assert.equal(f.requests.length,1);assert.equal(f.requests[0].action,'wake');assert.equal(f.intervals.size,1);
  f.render({mode:'queue-wake',persistent:true});await f.settle();assert.equal(f.intervals.size,1);
  for(const fn of f.intervals.values()){fn();fn();}await f.settle();assert.equal(f.requests.length,2);
  assert(f.requests.every(r=>r.action==='wake' && !r.prompt && !r.token));
  f.ctx.document.hidden=true;for(const fn of f.intervals.values())fn();await f.settle();assert.equal(f.requests.length,2);
  f.render({mode:'image',items:[]});assert.equal(f.intervals.size,0);
});

test('one-shot wakes remain one-shot and unloading stops persistent reconnects',async()=>{
  const f=fixture();f.render({mode:'queue-wake'});await f.settle();assert.equal(f.intervals.size,0);
  f.render({mode:'queue-wake',persistent:true});await f.settle();assert.equal(f.intervals.size,1);
  f.hide();assert.equal(f.intervals.size,0);
});

test('top-level cancel and play hints reach the extension without exposing a credential or prompt',async()=>{
  const listeners=new Map(),messages=[];
  const context=vm.createContext({document:{hidden:true,addEventListener:(name,fn)=>listeners.set(name,fn)},
    window:{addEventListener(){}},setInterval:()=>1,clearInterval(){},setTimeout:()=>1,
    chrome:{runtime:{id:'fixture',sendMessage:async message=>messages.push(message)}}});
  vm.runInContext(fs.readFileSync('windows-upload-companion/queue-wake.js','utf8'),context);
  const dispatch='00000000-0000-0000-0000-000000000001';
  listeners.get('sc-upload-cancelled')({detail:{dispatch_id:dispatch}});
  listeners.get('sc-upload-cancelled')({detail:{dispatch_id:'invalid'}});
  listeners.get('sc-upload-queue-changed')({});
  await Promise.resolve();
  assert.deepEqual(JSON.parse(JSON.stringify(messages)),[
    {type:'os:cancel-upload',id:dispatch},{type:'os:wake-uploads',immediate:true}]);
  vm.runInContext('chrome.runtime=undefined',context);
  assert.doesNotThrow(()=>listeners.get('sc-upload-cancelled')({detail:{dispatch_id:dispatch}}));
});
