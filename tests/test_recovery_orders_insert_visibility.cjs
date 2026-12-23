'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');

// A successful tab activation reply can precede document visibility.
async function inspect(mode) {
  let listener, result, modal, now=0, wakes=0, opens=0, cancels=0, permits=0;
  const hideAfterOpen=['closing','other','navigation','detached','reopened'].includes(mode);
  const timers=new Map(), location={href:'https://fixture.invalid/orders/99'};
  const visible=textContent=>({textContent,isConnected:true,getClientRects:()=>[{}],getAttribute:()=>null});
  const heading=visible('Inserts');
  const main={innerText:'REF\nInserts\nInserts are unavailable',querySelectorAll:()=>[heading]};
  heading.parentElement=main;
  function dialog(id) {
    const cancel={...visible('Cancel'),click(){
      cancels++;
      assert.equal(id,'inspection');
      assert.equal(document.hidden,false);
      modal=null;
    }};
    return {...visible(''),id,querySelectorAll(selector){
      if(selector==='h1,h2')return [visible('Inserts on this order')];
      if(selector==='button')return [cancel];
      if(selector.startsWith('[data-test'))return [visible('Slip')];
      throw Error(selector);
    }};
  }
  const edit={...visible('View & edit'),click(){
    assert.equal(document.hidden,false);
    opens++;
    modal=dialog('inspection');
    if(hideAfterOpen)document.hidden=true;
  }};
  const document={hidden:!hideAfterOpen&&mode!=='intervening',
    querySelector:()=>main,querySelectorAll(selector){
      if(selector==='main h1')return [visible('99')];
      if(selector==='table tbody tr')return [{}];
      if(selector==='[role="dialog"]')return modal?[modal]:[];
      if(selector==='button[data-test="add-inserts-button"]')return mode==='intervening'&&now<3000?[]:[edit];
      if(selector==='main select')return [{value:'standard',options:[{textContent:'Standard: $1.00'}]}];
      throw Error(selector);
    }};
  const context=vm.createContext({document,location,URL,prodigiPinnedRow:rows=>rows[0],
    setTimeout(fn,ms){timers.set(fn,now+ms);return fn;},clearTimeout:fn=>timers.delete(fn),
    chrome:{runtime:{id:'fixture',onMessage:{addListener:fn=>listener=fn},sendMessage:async message=>{
      if(message.type==='prodigi:inspect-wake'){
        wakes++;
        assert.equal(message.foreground,wakes===2);
        if(wakes===2 && mode==='denied')return {ready:false};
        if(wakes===2 && !['stuck','detached'].includes(mode))document.hidden=false;
        return {ready:true};
      }
      assert.equal(message.type,'prodigi:qa-permit');
      assert.equal(modal,null);
      permits++;
      return {permitted:false};
    }}}});
  for(const file of ['prodigi-wait.js','prodigi-dashboard-qa.js'])
    vm.runInContext(fs.readFileSync(require.resolve('../windows-upload-companion/'+file),'utf8'),context);
  const plan={order_url:location.href,order_id:'99',reference:'REF',shipping_intent:'standard',
    items:[{item_id:'1',api_quality_verified:true},{item_id:'2',api_quality_verified:true}]};
  listener({type:'prodigi:qa',plan},{id:'fixture'},reply=>{result=reply;});
  while(!result){
    await new Promise(resolve=>setImmediate(resolve));
    if(result)break;
    const [fn,due]=[...timers].sort((a,b)=>a[1]-b[1])[0];
    timers.delete(fn);
    now=due;
    assert.ok(now<=15000);
    if(now===3000){
      if(mode==='navigation')location.href+='?changed';
      if(mode==='other'||mode==='intervening')modal=dialog('different');
      if(mode==='closing')modal=dialog('inspection');
      if(mode==='detached'||mode==='reopened')modal=null;
    }
    if(now===4000 && mode==='reopened')modal=dialog('inspection');
    fn();
  }
  assert.equal(timers.size,0);
  return {error:result.error,wakes,opens,cancels,permits};
}

for(const mode of ['opening','closing'])test('reacquire visibility before '+mode,async()=>{
  const {error,...counts}=await inspect(mode);
  assert.match(error,/^QA shipping:/);
  assert.deepEqual(counts,{wakes:2,opens:1,cancels:1,permits:1});
});
test('persistent hidden document retains the exact pre-permit timeout',async()=>{
  assert.deepEqual(await inspect('stuck'),{
    error:'QA inserts: The expected Prodigi control did not finish loading.',
    wakes:2,opens:0,cancels:0,permits:0});
});
test('disappearing dialog alone does not establish visibility',async()=>{
  assert.deepEqual(await inspect('detached'),{
    error:'QA inserts: The expected Prodigi control did not finish loading.',
    wakes:2,opens:1,cancels:0,permits:0});
});
test('a second wake must still prove worker ownership',async()=>{
  assert.deepEqual(await inspect('denied'),{
    error:'QA inserts: Could not wake the owned saved-inserts page.',
    wakes:2,opens:0,cancels:0,permits:0});
});
test('never adopt an editor that appeared while waiting for the first button',async()=>{
  assert.deepEqual(await inspect('intervening'),{
    error:'QA inserts: Close the existing order editor before QA.',
    wakes:0,opens:0,cancels:0,permits:0});
});
for(const mode of ['other','navigation','reopened'])test('no second wake or dismissal after '+mode,async()=>{
  const {error,...counts}=await inspect(mode);
  assert.match(error,/inspection changed|exact QA order changed/);
  assert.deepEqual(counts,{wakes:1,opens:1,cancels:0,permits:0});
});
