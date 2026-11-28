'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const url='https://dashboard.prodigi.com/orders/99/detail';
function setup(state='minimized',change=''){
 const saved={ordersWorkerTabs:{[url]:9}},updates=[];let reads=0;
 const context=vm.createContext({URL,chrome:{storage:{local:{get:async()=>saved}},
  runtime:{onMessage:{addListener(){}}},
  tabs:{get:async()=>{
   reads++;const tab={id:9,url,windowId:7};
   if(reads===2){if(change==='mapping')saved.ordersWorkerTabs[url]=10;
    if(change==='window')tab.windowId=8;if(change==='destination')tab.url=url.replace('/99/','/100/');}
   return tab;
  }},windows:{get:async()=>({state}),update:async(id,options)=>updates.push({id,options})}}});
 vm.runInContext(fs.readFileSync(require.resolve('../windows-upload-companion/prodigi-browser.js'),'utf8'),context);
 return {context,updates};
}
test('only the exact owned minimized supplier window is restored without focus or supplier actions',async()=>{
 const h=setup();await vm.runInContext(`prodigiRestoreOwnedWindow({id:9},${JSON.stringify(url)})`,h.context);
 assert.deepEqual(JSON.parse(JSON.stringify(h.updates)),[{id:7,options:{state:'normal',focused:false}}]);
});
for(const state of ['normal','maximized','fullscreen'])test('an existing '+state+' window is preserved',async()=>{
 const h=setup(state);await vm.runInContext(`prodigiRestoreOwnedWindow({id:9},${JSON.stringify(url)})`,h.context);
 assert.equal(h.updates.length,0);
});
for(const change of ['mapping','window','destination'])test('window restore stops if '+change+' changes during lookup',async()=>{
 const h=setup('minimized',change);
 await assert.rejects(vm.runInContext(`prodigiRestoreOwnedWindow({id:9},${JSON.stringify(url)})`,h.context),/changed before wake/);
 assert.equal(h.updates.length,0);
});
