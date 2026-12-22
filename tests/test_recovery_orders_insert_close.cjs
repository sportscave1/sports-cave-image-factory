'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

// Simulate React replacing the open inspection during the final Cancel.
async function inspect(mode) {
  let listener, modal, clock = 0, clicks = 0, escapes = 0, permits = 0, finishes = 0;
  const location = {href:'https://fixture.invalid/orders/99'};
  const visible = textContent => ({textContent, isConnected:true, getClientRects:()=>[{}], getAttribute:()=>null});
  const heading = visible('Inserts');
  const main = {innerText:'REF-TEST\nInserts\nInserts are unavailable', querySelectorAll:()=>[heading]};
  heading.parentElement = main;
  function editor(replaced) {
    const cancel = {...visible('Cancel'),
      get disabled(){return replaced && ['delayed','navigation'].includes(mode) && clock<5600;},
      click(){
        clicks++;
        if (clicks===2 && mode!=='stuck') {
          cancel.isConnected=false;
          modal=editor(true);
        }
      },
      dispatchEvent(event){
        if (event.key==='Escape') {
          escapes++;
          if (replaced && !this.disabled) modal=null;
        }
      }
    };
    return {...visible(''), id:replaced && mode==='different id'?'unrelated':'inspection',
      getAttribute:key=>key==='data-state'?(replaced && mode==='navigation' && clock>=5200?'closed':'open'):null,
      getAnimations(){return [{playState:'running',effect:{target:this,getComputedTiming:()=>({endTime:100})},
        finish(){finishes++;modal=null;}}];},
      querySelectorAll(selector){
        if(selector==='h1,h2')return [visible(replaced && mode==='other'?'Shipping':'Inserts on this order')];
        if(selector==='button')return [cancel];
        if(selector.startsWith('[data-test'))return [visible(replaced && mode==='changed'?'Other':'Slip')];
        throw Error(selector);
      }
    };
  }
  const edit = {...visible('View & edit'),click(){modal=editor(false);}};
  const document = {querySelector:()=>main, querySelectorAll(selector){
    if(selector==='main h1')return [visible('99')];
    if(selector==='table tbody tr')return [{}];
    if(selector==='button[data-test="add-inserts-button"]')return [edit];
    if(selector==='[role="dialog"]')return modal?[modal]:[];
    if(selector==='main select')return [{value:'standard',options:[{textContent:'Standard: $1.00'}]}];
    throw Error(selector);
  }};
  const timers = new Map();
  const context = vm.createContext({document, location, URL, prodigiPinnedRow:rows=>rows[0],
    KeyboardEvent:class {constructor(type,options){Object.assign(this,options);}},
    setTimeout(fn,ms){timers.set(fn,clock+ms);return fn;},
    clearTimeout:fn=>timers.delete(fn),
    chrome:{runtime:{id:'fixture',onMessage:{addListener:fn=>listener=fn},
      sendMessage:async()=>{permits++;return {permitted:false};}}}});
  for(const file of ['prodigi-wait.js','prodigi-dashboard-qa.js']){
    vm.runInContext(fs.readFileSync(require.resolve('../windows-upload-companion/'+file),'utf8'),context);
  }
  const plan={order_url:location.href,order_id:'99',reference:'REF-TEST',shipping_intent:'standard',
    items:[{item_id:'1',api_quality_verified:true},{item_id:'2',api_quality_verified:true}]};
  if(mode==='background'){
    // Connect the real inspection messages to the paired worker. Only
    // simulated tab activation can make this fixture visible.
    document.hidden=true;
    let receive;
    const worker=vm.createContext({URL,chrome:{
      runtime:{onMessage:{addListener:fn=>receive=fn}},
      storage:{local:{get:async()=>({ordersWorkerTabs:{[plan.order_url]:9}})}},
      tabs:{get:async()=>({id:9,url:plan.order_url}),update:async(id,opts)=>{
        assert.equal(id,9);assert.equal(opts.active,true);document.hidden=false;
      }}
    },plan});
    plan.kind='qa';plan.progress=true;
    vm.runInContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-browser.js'),'utf8'),worker);
    vm.runInContext('prodigiBrowserTransfer={plan,tab:9,stage:"open"}',worker);
    context.chrome.runtime.sendMessage=async message=>{
      if(message.type==='prodigi:qa-permit'){
        assert.equal(document.hidden,false);assert.equal(modal,null);permits++;
        return {permitted:false};
      }
      return new Promise(resolve=>receive(message,{frameId:0,tab:{id:9},url:plan.order_url},resolve));
    };
  }
  let result;
  listener({type:'prodigi:qa',plan},{id:'fixture'},reply=>{result=reply;});
  while(!result){
    await new Promise(resolve=>setImmediate(resolve));
    if(result)break;
    const [fn,due]=[...timers].sort((a,b)=>a[1]-b[1])[0];
    timers.delete(fn);
    clock=due;
    assert.ok(clock<=15000);
    if(mode==='navigation' && clock>=5200)location.href+='?changed';
    fn();
  }
  assert.equal(timers.size,0);
  return {error:result.error,clicks,escapes,permits,finishes};
}

for(const mode of ['replacement','delayed','background'])test('final Cancel re-renders the same inspection: '+mode, async()=>{
  const result=await inspect(mode);
  assert.match(result.error,/^QA shipping:/); // Stub refuses the first permit.
  assert.equal(result.clicks,2);
  assert.equal(result.escapes,1);
  assert.equal(result.permits,1);
});

test('unresponsive inspection still stops before permit',async()=>{
  assert.deepEqual(await inspect('stuck'),{error:'QA inserts: Saved inserts dialog did not close.',
    clicks:2,escapes:1,permits:0,finishes:0});
});

for(const mode of ['other','changed','different id','navigation'])test('leave changed inspection untouched: '+mode,async()=>{
  const result=await inspect(mode);
  assert.match(result.error,/^QA inserts:/);
  assert.equal(result.clicks,2);
  assert.equal(result.permits+result.finishes+result.escapes,0);
});
