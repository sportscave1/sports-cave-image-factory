const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync('windows-upload-companion/queue-wake.js','utf8');

test('queue wake tolerates missing, reloaded, and synchronously invalidated extension contexts',async()=>{
  for(const chrome of [undefined,{}, {runtime:{}}, {runtime:{id:'test',sendMessage(){throw Error('Extension context invalidated');}}},
    {runtime:{id:'test',sendMessage:()=>Promise.reject(Error('Worker restarting'))}}]) {
    const listeners={},timers=[];
    vm.runInNewContext(source,{chrome,window:{addEventListener(){}},setInterval:()=>1,clearInterval(){},document:{addEventListener:(name,fn)=>listeners[name]=fn},setTimeout:fn=>timers.push(fn)});
    assert.doesNotThrow(()=>listeners.click({isTrusted:true,target:{closest:()=>({textContent:'Add to queue'})}}));
    for(const fn of timers)assert.doesNotThrow(fn);
    assert.doesNotThrow(()=>listeners['sc-design-edit-queued']());
    await Promise.resolve();
  }
});

test('a live extension is woken after committed queue actions and ignores unrelated clicks',()=>{
  const listeners={},timers=[],sent=[];
  vm.runInNewContext(source,{window:{addEventListener(){}},setInterval:()=>1,clearInterval(){},chrome:{runtime:{id:'test',sendMessage:m=>{sent.push(m);return Promise.resolve();}}},
    document:{addEventListener:(name,fn)=>listeners[name]=fn},setTimeout:fn=>timers.push(fn)});
  listeners.click({isTrusted:false});
  listeners.click({isTrusted:true,target:{closest:()=>({textContent:'Other action'})}});
  assert.equal(timers.length,0);
  listeners.click({isTrusted:true,target:{closest:()=>({textContent:'Add to queue'})}});
  timers.forEach(fn=>fn());listeners['sc-design-edit-queued']();
  assert.equal(sent.filter(m=>m.type==='os:wake-designs').length,3);
  assert.equal(sent.filter(m=>m.type==='os:wake-uploads').length,1);
});

test('upload wake survives missing alarms, reconnects on visibility/online, and cleans up on navigation',()=>{
  const listeners={},intervals=new Map(),sent=[];let id=0;
  const document={hidden:false,addEventListener:(name,fn)=>listeners[name]=fn};
  vm.runInNewContext(source,{document,window:{addEventListener:(name,fn)=>listeners[name]=fn},
    chrome:{runtime:{id:'test',sendMessage:m=>{sent.push(m);return Promise.resolve();}}},
    setTimeout(){},setInterval:(fn,ms)=>{assert.equal(ms,30000);intervals.set(++id,fn);return id;},clearInterval:id=>intervals.delete(id)});
  assert.equal(sent.length,1);
  document.hidden=true;intervals.values().next().value();assert.equal(sent.length,1);
  document.hidden=false;listeners.visibilitychange();listeners.online();assert.equal(sent.length,3);
  listeners.pageshow();assert.equal(intervals.size,1);
  listeners.pagehide();assert.equal(intervals.size,0);
  listeners.online();assert.equal(sent.length,4);
  listeners.pageshow();assert.equal(intervals.size,1);
  assert.ok(sent.every(m=>m.type==='os:wake-uploads' && Object.keys(m).length===1));
});
