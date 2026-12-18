const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync('components/sports_cave_top_bar/index.html', 'utf8');
class Element {
  constructor() {this.children=[];this.dataset={};this.style={};this.events={};this.classList={toggle(){}};}
  focus() {this.focused=true;}
  append(...items) {for(const item of items){item.parent=this;this.children.push(item);}}
  replaceChildren(...items) {this.children=[];this.append(...items);}
  contains(item) {return item === this || this.children.some(child=>child.contains(item));}
  setAttribute(k,v) {this[k]=v;}
  removeAttribute(k) {delete this[k];}
  addEventListener(k,v) {this.events[k]=v;}
  remove() {this.parent.children=this.parent.children.filter(x=>x!==this);}
}
const nodes = new Map(), timers=[], storage=new Map();
const documentEvents = {}, windowEvents = {};
const state={config:{uploadScope:'admin',staffUploadProgress:true,navigationRouteLabels:{edition_ops:'Edition Ops'}}};
let payload={online:true,jobs:[]};
let queueResponse;
let disconnected=false, hold=false, notModified=false; const reads=[];
const writes=[];
const context={state, timers:new Set(), URLSearchParams, icon:name=>name,
 doc:{createElement:()=>new Element(),addEventListener:(event,callback)=>documentEvents[event]=callback},
 root:{querySelectorAll:()=>[],querySelector:id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);},classList:{toggle(){}}},
 listenerController:new AbortController(), listenerOptions:{}, later:(fn,ms)=>{const timer={fn,ms};timers.push(timer);return timer;},
 parentWindow:{AbortController,
 // Summary rotation is covered by browser tests; this fixture exercises polling timers only.
 setInterval:()=>1,
 setTimeout:(fn,ms)=>{const timer={fn,ms};timers.push(timer);return timer;},
 clearTimeout:timer=>{const i=timers.indexOf(timer);if(i>=0)timers.splice(i,1);},
 addEventListener:(event,callback)=>windowEvents[event]=callback,
 sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},
 fetch:async(url,options)=>{
   if(disconnected)throw Error('offline');
   if (options?.method === 'POST') {
     const body=JSON.parse(options.body);
     writes.push({url,body});
     if(url.endsWith('/restart')) {
       payload.jobs[0]={...payload.jobs[0],stage:0,restartable:false,label:'Restart requested'};
       return {ok:true,json:async()=>({job:payload.jobs[0]})};
     }
     if (queueResponse) return queueResponse;
     payload.queues[body.queue].enabled=body.enabled;
     return {ok:true,json:async()=>({enabled:body.enabled})};
   }
   if(hold) return new Promise((resolve,reject)=>{
     reads.push({resolve,signal:options.signal});
     options.signal.addEventListener('abort',()=>reject(Object.assign(Error('timeout'),{name:'AbortError'})),{once:true});
   });
   reads.push({signal:options.signal,headers:options.headers});
   if(notModified)return {status:304,ok:false,json:async()=>{throw Error('304 must not parse JSON');}};
   return {ok:true,headers:{get:()=> 'fixture-etag'},json:async()=>payload};
 }}};
vm.createContext(context);
const install = () => vm.runInContext('{'+
 source.slice(source.indexOf('    const uploadNotices ='),source.indexOf('    const state ='))+
 '\nthis.show=showUploadNotice;this.refresh=refreshStaffProgress;}',context);
install();
(async()=>{
 const region=nodes.get('#sc-upload-notices');
 payload={online:true,jobs:[{id:'old-upload',stage:7,title:'Old failure',label:'Needs attention',detail:'Review retained'}],
   queues:{design:{enabled:true,jobs:[{id:'old-design',state:'failed',title:'Old design',label:'Needs attention',detail:'Retained detail'}]}}};
 await context.refresh();
 assert.equal(region.children.length,0,'initial historical snapshot is silent');
 assert.equal(timers.length,1);assert.equal(timers[0].ms,15000,'idle polling is slower');
 const row=nodes.get('#sc-os-design-list').children[0];
 notModified=true;
 await context.refresh();assert.equal(nodes.get('#sc-os-design-list').children[0],row);
 assert.equal(reads.at(-1).headers['If-None-Match'],'fixture-etag','unchanged polls validate the accepted view');
 assert.equal(nodes.get('#sc-os-design-status').dataset.stale,'false');
 notModified=false;
 assert.equal(timers.length,1,'manual refresh replaces scheduled refresh');
 const beforeCommit=reads.length;
 documentEvents['sc-design-edit-queued']({type:'sc-design-edit-queued',detail:null});
 for(let i=0;i<20;i++)await Promise.resolve();
 assert.equal(reads.length,beforeCommit+1,'committed enqueue refreshes header immediately');
 assert.equal(reads.at(-1).headers['If-None-Match'],undefined,'committed actions demand a full response');
 hold=true;
 const first=context.refresh(), second=context.refresh();
 assert.equal(reads.length,4,'overlapping polls share one request');
 reads.at(-1).resolve({ok:true,json:async()=>payload});
 await Promise.all([first,second]);assert.equal(timers.length,1);
 const hanging=context.refresh();
 const old=reads.at(-1);
 const afterAction=context.refresh(false);
 assert.equal(reads.at(-1),old,'action waits for previous read');
 old.resolve({ok:true,json:async()=>payload});
 await first;
 for(let i=0;i<10;i++)await Promise.resolve();
 assert.notEqual(reads.at(-1),old,'action requests a newer snapshot');
 reads.at(-1).resolve({ok:true,json:async()=>payload});
 await Promise.all([hanging,afterAction]);assert.equal(timers.length,1);
 const timed=context.refresh();
 timers.find(t=>t.ms===8000).fn();await timed;
 assert.equal(reads.at(-1).signal.aborted,true,'hung read aborts');
 assert.equal(nodes.get('#sc-os-design-status').dataset.stale,'true');
 assert.equal(timers.length,1);assert.equal(timers[0].ms,4000);
 hold=false;
 payload.queues.design.jobs[0].state='running';
 await context.refresh();
 assert.equal(nodes.get('#sc-os-design-status').dataset.stale,'false');
 assert.equal(timers[0].ms,2000,'active work polls faster');
 context.doc.hidden=true;const before=reads.length;
 await context.refresh();assert.equal(reads.length,before,'hidden tab does not fetch');
 assert.equal(timers[0].ms,30000);
 context.doc.hidden=false;documentEvents.visibilitychange();
 for(let i=0;i<10;i++)await Promise.resolve();
 assert.equal(reads.length,before+1,'visible tab refreshes immediately');
 hold=true;const obsolete=context.refresh();
 state.config.uploadScope='different-user';
 reads.at(-1).resolve({ok:true,json:async()=>({jobs:[{title:'Private old job'}]})});
 await obsolete;
 assert.notEqual(nodes.get('#sc-os-staff-upload-title').textContent,'Private old job');
 hold=false;notModified=true;
 await context.refresh();
 assert.equal(reads.at(-1).headers['If-None-Match'],undefined,'account changes cannot reuse the prior validator');
 assert.equal(nodes.get('#sc-os-design-status').dataset.stale,'true','unexpected 304 without an accepted view is retryable');
 notModified=false;
 const design={id:'edit1',title:'Same title',phase:'editing',state:'running',label:'Editing PSD',
   started_at:Date.now()/1000-95,last_signal:Date.now()/1000-5,updated_at:'a',estimated:true};
 payload={online:true,display_state:'ready',checked_at:Date.now()/1000,jobs:[],
   queues:{design:{enabled:true,jobs:[design,{...design,id:'older',state:'complete',label:'Done'}]}}};
 await context.refresh();
 const meter=nodes.get('#sc-os-design-meter'), clock=nodes.get('#sc-os-design-clock');
 assert.match(clock.textContent,/1m 3[56]s/);
 assert.match(nodes.get('#sc-os-design-freshness').textContent,/Last report [56]s/);
 assert.equal(meter.value,undefined);
 assert.equal(meter['aria-valuetext'],'Editing PSD');
 assert.equal(region.children.length,0,'same-title history stays silent');
 const activeRow=nodes.get('#sc-os-design-list').children[0];
 design.last_signal+=1;await context.refresh();
 assert.equal(nodes.get('#sc-os-design-list').children[0],activeRow,'heartbeat keeps action buttons mounted');
 disconnected=true;await context.refresh();disconnected=false;
 assert.equal(clock.textContent,'Delayed');
 assert.equal(nodes.get('#sc-os-design-stage').textContent,'Editing PSD','outage preserves last stage');
 Object.assign(design,{phase:'photoshop',label:'Companion takeover'});
 await context.refresh();assert.equal(region.children.length,1);
 assert.match(region.children[0].children[0].textContent,/Photoshop/);
 Object.assign(design,{phase:'upload',percent:37,label:'Uploading PSD',estimated:false});
 await context.refresh();assert.equal(meter.value,37);
 design.percent=63;await context.refresh();
 assert.equal(region.children.length,2,'chunk progress is silent');
 Object.assign(design,{phase:'confirming',label:'Confirming Review',percent:99,estimated:true});
 await context.refresh();assert.equal(meter.value,undefined);
 Object.assign(design,{state:'complete',phase:'',label:'Done',percent:100,estimated:false,updated_at:'b'});
 payload.display_state='stale';await context.refresh();
 assert.equal(region.children.length,2,'stale results cannot announce completion');
 payload.display_state='ready';await context.refresh();await context.refresh();
 assert.equal(region.children.length,3);assert.equal(meter.value,100);
 assert.match(region.children.at(-1).children[0].textContent,/Delivered to Review/);
 Object.assign(design,{id:'edit2',state:'running',phase:'editing',label:'Editing PSD'});
 await context.refresh();
 Object.assign(design,{state:'failed',phase:'',label:'Source PSD needs review'});
 await context.refresh();await context.refresh();
 assert.equal(region.children.length,4);assert.equal(region.children.at(-1).dataset.kind,'error');
 assert.equal(region.children.at(-1).role,'alert');
 Object.assign(design,{id:'edit3',state:'running',phase:'upload',label:'Uploading PSD',percent:48});
 await context.refresh();
 Object.assign(design,{phase:'retry',label:'PSD transfer · retry scheduled',estimated:true});
 await context.refresh();assert.equal(meter.value,undefined);
 assert.match(region.children.at(-1).children[0].textContent,/retry automatically/);
 Object.assign(design,{phase:'reupload',label:'Re-uploading PSD',percent:2,estimated:false});
 await context.refresh();assert.equal(meter.value,2);
 assert.match(region.children.at(-1).children[0].textContent,/restarted/);
 const past=region.children.length;
 const work={id:'upload-a', dispatch_id:'attempt-1', stage:5,phase:'room',checkpoint:1,
   title:'Artwork',label:'1/3 Man Cave · ChatGPT',updated_at:new Date().toISOString()};
 const older={id:'old',stage:6,phase:'complete',title:'Older',label:'Done',updated_at:'2020-01-01'};
 payload={display_state:'ready',checked_at:Date.now()/1000,upload_report_at:Date.now()/1000-5,
   online:true,upload_polling:true,jobs:[work,older],queues:{upload:{display:true,enabled:true,waiting:0}}};
 await context.refresh();
 const stage=nodes.get('#sc-os-staff-upload-stage'),uploadMeter=nodes.get('#sc-os-staff-upload-meter');
 assert.equal(uploadMeter.value,undefined);
 assert.equal(stage.textContent,work.label);
 assert.equal(timers.at(-1).ms,1200);
 assert.match(nodes.get('#sc-os-upload-freshness').textContent,/Companion poll [56]s/);
 assert.equal(region.children.length,past);
 Object.assign(work,{phase:'placement',label:'1/3 Man Cave · Companion placement'});
 await context.refresh();await context.refresh();
 assert.equal(region.children.length,past+1);
 disconnected=true;await context.refresh();disconnected=false;
 assert.equal(stage.textContent,work.label);
 assert.equal(nodes.get('#sc-os-upload-clock').textContent,'Delayed');
 payload.upload_polling=false;await context.refresh();
 assert.match(stage.textContent,/contact delayed/);
 Object.assign(work,{stage:7,phase:'error',label:'Stopped',detail:'Check the file',restartable:false});
 payload.jobs=[older,work];payload.display_state='stale';await context.refresh();
 assert.equal(region.children.length,past+1);
 payload.display_state='ready';await context.refresh();await context.refresh();
 assert.equal(stage.textContent,'Stopped','old success must not hide a more recent failure');
 assert.equal(region.children.length,past+2);
 assert.match(region.children.at(-1).children[0].textContent,/Check the file/);
 Object.assign(work,{dispatch_id:'attempt-2',stage:2,phase:'generate',label:'Generating'});
 payload.upload_polling=true;await context.refresh();
 Object.assign(work,{stage:6,phase:'complete',label:'Mapped',percent:100});
 await context.refresh();await context.refresh();
 assert.equal(region.children.length,past+3);assert.equal(uploadMeter.value,100);
 timers.splice(0);
 hold=true;
 const destroyed=context.refresh();context.listenerController.abort();await destroyed;
 assert.equal(timers.length,0,'destroy aborts read and does not reschedule');
 console.log('Companion polling: silent history, retained DOM, single flight, fresh action reads, timeout recovery, adaptive cadence, visibility and teardown passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
