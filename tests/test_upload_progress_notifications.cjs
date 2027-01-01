const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync('components/sports_cave_top_bar/index.html', 'utf8');
class Element {
  constructor() {this.children=[];this.dataset={};this.style={};this.events={};this.classList={toggle(){}};}
  focus() {this.focused=true;}
  append(...items) {for(const item of items){item.parent=this;this.children.push(item);}}
  insertBefore(item,before) {
    if(item.parent)item.parent.children=item.parent.children.filter(child=>child!==item);
    item.parent=this;
    const index=this.children.indexOf(before);
    this.children.splice(index<0?this.children.length:index,0,item);
  }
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
let disconnected=false;
const writes=[];
let historyCompletions=0;
const navigations=[];
state.config.currentRouteKey='dashboard';
const context={state, timers:new Set(), URL, URLSearchParams, icon:name=>name,
 clearNavigationPending(){historyCompletions++;},
 sidebarButtonRouteKey:button=>button.dataset.scRouteKey,
 beginNavigation:route=>navigations.push(route),
 doc:{querySelector:()=>null,createElement:()=>new Element(),addEventListener:(event,callback)=>documentEvents[event]=callback},
 root:{dataset:{},querySelectorAll:()=>[],querySelector:id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);},classList:{toggle(){}}},
 listenerController:new AbortController(), listenerOptions:{}, later:(fn,ms)=>{const timer={fn,ms};timers.push(timer);return timer;},
 parentWindow:{AbortController,location:{href:'https://fixture.test/?page=dashboard'},
 setInterval:()=>({kind:'interval'}),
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
   return {ok:true,json:async()=>payload};
 }}};
vm.createContext(context);
const install = () => vm.runInContext('{'+
 source.slice(source.indexOf('    const uploadNotices ='),source.indexOf('    const state ='))+
 // Include the shared navigation listeners that own outside clicks and history.
 source.slice(source.indexOf('    const handleHistoryNavigation ='),source.indexOf('    filesButton.addEventListener("click"'))+
 source.slice(source.indexOf('    doc.addEventListener("click"'),source.indexOf('    parentWindow.addEventListener(\n      "resize"'))+
 source.slice(source.indexOf('    parentWindow.addEventListener("popstate"'),source.indexOf('    parentWindow.addEventListener("pageshow", reconcileDocumentRoute'))+
 '\nthis.show=showUploadNotice;this.refresh=refreshStaffProgress;}',context);
install();
(async()=>{
 // A click queued just before a Streamlit remount must not show a loader
 // for the discarded controller, even if the original button is still attached.
 const button={isConnected:true,dataset:{scRouteKey:'design_studio'},
   closest:selector=>selector.includes('stSidebar')?button:null};
 documentEvents.click({target:button});
 state.destroyed=true;
 timers.shift().fn();
 assert.deepEqual(navigations,[]);
 state.destroyed=false;
 documentEvents.click({target:button});
 timers.shift().fn();
 assert.deepEqual(navigations,['design_studio']);
 const region=nodes.get('#sc-upload-notices');
 context.show({id:'job',kind:'success',text:'Upload started · Test'});
 assert.equal(region.children.length,1);assert.equal(region.children[0].dataset.kind,'success');
 assert.equal(timers[0].ms,3000);timers.shift().fn();assert.equal(timers[0].ms,200);timers.shift().fn();
 assert.equal(region.children.length,0);
 context.show({id:'job',kind:'success',text:'duplicate'});assert.equal(region.children.length,0);
 context.show({id:'error',kind:'error',text:'Could not upload'});
 assert.equal(timers.length,0);assert.equal(region.children[0].role,'alert');
 region.children[0].children[1].events.click();assert.equal(region.children.length,0);
 context.show({id:'error',kind:'error',text:'same failure'});assert.equal(region.children.length,0);
 payload={online:true,jobs:[{id:'queued',title:'Real title',stage:2,label:'Generating mockups',percent:34,detail:'',storefront:'',updated_at:'now'}]};
 await context.refresh();assert.equal(nodes.get('#sc-os-staff-upload-title').textContent,'Real title');
 assert.equal(nodes.get('#sc-os-staff-upload-meter').value,34);
 const status=nodes.get('#sc-os-staff-uploads');
 payload.jobs[0]={...payload.jobs[0],stage:7,phase:'error',label:'Needs attention',detail:'Dropbox unavailable'};
 await context.refresh();
 assert.equal(status.open,false);
 assert.equal(region.children.length,1,'a watched upload failure sends one notice');
 assert.equal(region.children[0].dataset.kind,'attention');
 assert.match(region.children[0].children[0].textContent,/Dropbox unavailable/);
 region.children[0].children[1].events.click();
 await context.refresh();
 assert.equal(region.children.length,0,'a repeat poll does not resend the alert');
 assert.match(nodes.get('#sc-os-staff-upload-list').children[0].children[3].textContent,/Dropbox unavailable/);
 assert.equal(writes.length,0,'status polling never restarts a failed upload');
 const summaryReset=nodes.get('#sc-os-staff-upload-reset');
 assert.equal(summaryReset.hidden,false);
 const reset=nodes.get('#sc-os-staff-upload-list').children[0].children[0];
 assert.equal(reset['aria-label'],'Restart upload: Real title');
 await reset.onclick({preventDefault(){},stopPropagation(){}});
 assert.deepEqual(writes[0],{url:'/api/staff-product-uploads/restart',body:{id:'queued',updated_at:'now'}});
 assert.equal(summaryReset.hidden,true);
 writes.length=0;
 payload.jobs[0]={...payload.jobs[0],stage:7,restartable:true};
 await context.refresh();
 await summaryReset.onclick({preventDefault(){},stopPropagation(){}});
 assert.equal(writes.length,1);
 writes.length=0;
 payload.jobs[0]={...payload.jobs[0],stage:7,restartable:true};
 await context.refresh();
 status.open=true;   // Native summary activation.
 payload.jobs[0].detail='Dropbox still unavailable';
 await context.refresh();
 assert.equal(status.open,true);
 documentEvents.click({target:status});
 assert.equal(status.open,true);
 documentEvents.click({target:new Element(),composedPath:()=>[status]});
 assert.equal(status.open,true,'inside clicks retargeted by a shadow root stay inside');
 documentEvents.click({target:new Element()});
 assert.equal(status.open,false);
 await context.refresh();
 assert.equal(status.open,false);
 assert.equal(region.children.length,0);
 for(const event of ['pagehide','pageshow','popstate']){
   status.open=true;
   context.show({id:event,kind:'error',text:'Result of an immediate upload action'});
   windowEvents[event]({persisted:true});
   assert.equal(status.open,false);
   assert.equal(region.children.length,0);
 }
 status.open=true;
 assert.equal(historyCompletions,1,'same-route history dismisses panels and resolves exactly once');
 const actionNotice={id:'prior-action',kind:'error',text:'Prior action failed'};
 context.show(actionNotice);
 install();  // Same parent DOM, new Streamlit iframe.
 assert.equal(status.open,false);
 assert.equal(region.children.length,0);
 context.show(actionNotice);
 assert.equal(region.children.length,0);
 payload={online:true,jobs:[{id:'done',title:'Published design',stage:6,label:'Published and PSD mapped',percent:100,
   storefront:'https://example.com/products/exact-handle'}],queues:{design:{waiting:4,enabled:true},upload:{waiting:2,enabled:false}}};
 await context.refresh();
 const design=nodes.get('#sc-os-queue-design'), upload=nodes.get('#sc-os-queue-upload');
 assert.equal(design['aria-label'],'Pause design queue (4 waiting)');
 assert.equal(upload['aria-label'],'Play upload queue (2 waiting)');
 await design.events.click();await upload.events.click();
 assert.deepEqual(writes.map(write=>write.body),[{queue:'design',enabled:false},{queue:'upload',enabled:true}]);
 assert.equal(design['aria-label'],'Play design queue (4 waiting)');
 assert.equal(upload['aria-label'],'Pause upload queue (2 waiting)');
 let finishQueueRequest;
 queueResponse=new Promise(resolve=>finishQueueRequest=resolve);
 const oldRequest=design.events.click();
 windowEvents.popstate({});
 finishQueueRequest({ok:false});
 await oldRequest;
 assert.equal(region.children.length,0,'a queue error from the previous page stays dismissed');
 queueResponse=undefined;
 const links=nodes.get('#sc-os-staff-upload-list').children[0].children[2].children;
 assert.deepEqual(links.map(link=>link.textContent),['View live listing','See in Edition Ops']);
 assert.equal(links[1].href,'/?page=edition_ops&edition_handle=exact-handle');
 const postingId='8a8925ad-9a54-4243-9948-62889bd5c1ca';
 payload.jobs[0].ad={label:'Creating the Meta campaign',posting_id:postingId};
 await context.refresh();
 assert.match(nodes.get('#sc-os-staff-upload-stage').textContent,/Published and PSD mapped/);
 assert.ok(!nodes.get('#sc-os-staff-upload-stage').textContent.includes('Creating the Meta campaign'),
   'ad progress does not change the verified upload completion summary');
 assert.ok(nodes.get('#sc-os-staff-upload-list').children[0].children.some(
   child=>child.textContent==='Ad · Creating the Meta campaign'), 'ad detail stays available in the upload history');
 assert.equal(nodes.get('#sc-os-staff-upload-meter').value,100);
 assert.equal(nodes.get('#sc-os-staff-upload-list').children[0].children.find(child=>child.textContent==='See in Posting').href,
              '/?page=ads_posting&meta_posting_job='+postingId);
 assert.equal(status.open,false);

 nodes.get('#sc-os-staff-uploads').open=true;
 nodes.get('#sc-os-staff-upload-close').events.click();
 assert.equal(nodes.get('#sc-os-staff-uploads').open,false);
 assert.equal(nodes.get('#sc-os-staff-upload-summary').focused,true);
 payload={jobs:[],queues:{design:{waiting:1,enabled:false},upload:{waiting:0,enabled:true}}};
 await context.refresh();
 assert.equal(nodes.get('#sc-os-companion-status').hidden,false);
 assert.equal(nodes.get('#sc-os-staff-uploads').hidden,true);
 assert.equal(upload.hidden,true);
 payload={online:true,jobs:[],queues:{upload:{waiting:0,enabled:true,display:true},
   design:{waiting:1,enabled:true,jobs:[{id:'design-fixture',title:'Design in progress',state:'running',label:'Generating',percent:45,estimated:true}]},
   ads:{waiting:0,enabled:true,online:true,jobs:[{id:'ad-fixture',title:'Ad in progress',state:'running',label:'Waiting for covers',percent:40}]}}};
 await context.refresh();
 assert.equal(nodes.get('#sc-os-staff-uploads').hidden,false,'idle upload companion remains visible');
 assert.equal(nodes.get('#sc-os-staff-upload-stage').textContent,'Ready');
 assert.equal(nodes.get('#sc-os-design-title').textContent,'Design in progress');
 assert.equal(nodes.get('#sc-os-design-meter')['aria-valuetext'],'Estimated 45% · Generating · 1 waiting');
 assert.equal(nodes.get('#sc-os-ads-meter').value,40);
 const adControl=nodes.get('#sc-os-queue-ads');
 assert.equal(adControl.hidden,false,'active queue can be paused without waiting jobs');
 const saved=payload, adStage=nodes.get('#sc-os-ads-stage');
 for(const display_state of ['loading','busy']) {
   payload={display_state};await context.refresh();
   assert.equal(adStage.textContent,'Refreshing · Last: Waiting for covers');
   assert.equal(adControl.disabled,true);
   assert.equal(timers.at(-1).ms,1000);
 }
 payload=saved;await context.refresh();
 assert.equal(adStage.textContent,'Waiting for covers');
 assert.equal(adControl.disabled,false);
 const beforeWrites=writes.length;
 await adControl.events.click();
 assert.deepEqual(writes[beforeWrites].body,{queue:'ads',enabled:false});
 payload.queues.ads.jobs[0]={...payload.queues.ads.jobs[0],state:'failed',label:'Ad needs attention',detail:'Missing cover',updated_at:'failed-at'};
 await context.refresh();
 assert.equal(nodes.get('#sc-os-ads-status').dataset.state,'failed');
 assert.equal(nodes.get('#sc-os-ads-status').open,false,'polling cannot force open the popup');
 assert.equal(region.children.length,0,'historical companion failures never create popups');
 const originalRow=nodes.get('#sc-os-ads-list').children[0];
 const notices=region.children.length;
 await context.refresh();assert.equal(region.children.length,notices,'failure notice is not repeated');
 assert.ok(nodes.get('#sc-os-ads-list').children[0].children.some(child=>child.textContent==='Ad needs attention · Missing cover'));
 assert.equal(nodes.get('#sc-os-ads-list').children[0],originalRow,'unchanged snapshots retain DOM and handlers');
 disconnected=true;await context.refresh();
 assert.equal(nodes.get('#sc-os-design-status').dataset.stale,'true');
 assert.equal(nodes.get('#sc-os-design-stage').textContent,'Generating · 1 waiting');
 assert.equal(nodes.get('#sc-os-design-clock').textContent,'Delayed');
 assert.match(nodes.get('#sc-os-design-freshness').textContent,/^Reconnecting/);
 assert.equal(adStage.textContent,'Retrying status · Last: Ad needs attention');
 await context.refresh();
 assert.equal(adStage.textContent,'Retrying status · Last: Ad needs attention');
 disconnected=false;await context.refresh();
 assert.equal(adStage.textContent,'Ad needs attention');
 assert.equal(nodes.get('#sc-os-design-status').dataset.stale,'false');
 assert.equal(nodes.get('#sc-os-design-title').textContent,'Design in progress');
 const activeDesign=payload.queues.design.jobs[0];
 const missed={...activeDesign,state:'failed',label:'Delivery incomplete',delivery_error:true,
               detail:'Missing hidden artwork',updated_at:new Date().toISOString()};
 payload.queues.design.jobs=[missed];await context.refresh();
 assert.equal(region.children.length,1);
 assert.equal(region.children[0].role,'alert');
 assert.match(region.children[0].children[0].textContent,/Missing hidden artwork/);
 await context.refresh();assert.equal(region.children.length,1);
 nodes.get('#sc-os-design-status').open=true;
 nodes.get('#sc-os-design-status').events.toggle();
 assert.equal(region.children.length,1,'opening details does not dismiss a delivery failure');
 region.children[0].children[1].events.click();
 await context.refresh();assert.equal(region.children.length,0,'dismissal survives polling');
 payload.queues.design.jobs=[activeDesign,{...missed,id:'unseen'}];await context.refresh();
 assert.equal(region.children.length,1,'missed recent error arrives without a prior running poll');
 assert.match(nodes.get('#sc-os-design-stage').textContent,/Another delivery failed/);
 payload.queues.design.jobs[1]={...missed,id:'unseen',state:'complete',delivery_error:false,label:'Done'};
 await context.refresh();assert.equal(region.children.length,0,'confirmed recovery clears the failure');
 payload.queues.design.jobs=[{...missed,id:'historical',updated_at:'2020-01-01T00:00:00Z'}];
 await context.refresh();assert.equal(region.children.length,0,'old jobs stay in history');
 const edition={id:'gid://shopify/Product/1',title:'Sample',state:'complete',label:'Cloud Ready',updated_at:new Date().toISOString()};
 const editions=payload.queues.editions={enabled:true,online:true,waiting:0,jobs:[edition]};
 await context.refresh();
 assert.equal(region.children.length,0,'no historical success');
 const failedEdition={...edition,state:'failed',label:'Cloud verification failed'};
 editions.jobs=[{...failedEdition,updated_at:'2020-01-01T00:00:00Z'}];
 await context.refresh();assert.equal(region.children.length,0,'old failure stays silent');
 editions.jobs=[failedEdition];editions.unavailable=true;
 await context.refresh();assert.equal(region.children.length,0,'unavailable queue is silent');
 editions.unavailable=false;payload.display_state='stale';
 await context.refresh();assert.equal(region.children.length,0,'no alerts from stale data');
 payload.display_state='ready';
 await context.refresh();await context.refresh();
 assert.equal(region.children.length,1);
 assert.equal(region.children[0].role,'alert');
 assert.match(region.children[0].children[0].textContent,/Cloud verification failed/);
 region.children[0].children[1].events.click();
 await context.refresh();assert.equal(region.children.length,0,'dismissal survives refresh');
 editions.jobs=[{...failedEdition,notice_at:new Date(Date.now()+1000).toISOString()}];
 await context.refresh();assert.equal(region.children.length,1,'new failure at same checkpoint alerts');
 editions.jobs=[{...edition,state:'running',label:'Cloud verification · retry scheduled',verification_retry:1}];
 await context.refresh();
 editions.jobs[0].label='Retrying cloud verification';
 await context.refresh();assert.equal(region.children.length,1,'one notice per retry, old error cleared');
 assert.equal(region.children[0].dataset.kind,'attention');
 assert.equal(nodes.get('#sc-os-editions-stage').textContent,'Retrying cloud verification');
 editions.jobs=[edition];await context.refresh();await context.refresh();
 assert.equal(region.children.length,1,'only recovery remains visible');
 assert.equal(region.children[0].dataset.kind,'success');
 assert.match(region.children[0].children[0].textContent,/Cloud Ready/);
 region.children[0].children[1].events.click();
 payload.display_state='loading';
 payload.editions_display_state='ready';
 payload.editions_checked_at=Date.now()/1000;
 const independent={...edition,id:'gid://shopify/Product/2',title:'Independent',state:'running',label:'Validating package'};
 editions.jobs=[independent];
 await context.refresh();
 assert.equal(nodes.get('#sc-os-editions-stage').textContent,'Validating package');
 assert.doesNotMatch(nodes.get('#sc-os-editions-freshness').textContent,/delayed|not available/);
 payload.display_state='ready';payload.editions_display_state='stale';payload.editions_checked_at-=20;
 editions.jobs=[{...independent,state:'failed',label:'Cloud verification failed'}];
 await context.refresh();
 assert.match(nodes.get('#sc-os-editions-freshness').textContent,/delayed/);
 assert.equal(region.children.length,0,'a fresh upload receipt cannot authorise a stale edition alert');
 payload.display_state='stale';payload.editions_display_state='ready';payload.editions_checked_at=Date.now()/1000;
 await context.refresh();
 assert.equal(region.children[0].role,'alert','a fresh edition reports independently of delayed uploads');
 assert.equal(nodes.get('#sc-os-editions-status').dataset.stale,'false');
 editions.jobs=[{...independent,state:'complete',label:'Cloud Ready'}];
 await context.refresh();
 assert.equal(region.children[0].dataset.kind,'success');
 region.children[0].children[1].events.click();
 delete payload.editions_display_state;delete payload.editions_checked_at;payload.display_state='ready';
 payload.queues={};await context.refresh();
 assert.equal(nodes.get('#sc-os-design-card').hidden,true);
 assert.equal(nodes.get('#sc-os-ads-card').hidden,true);
 state.config.staffUploadProgress=false;const prior=timers.length;await context.refresh();assert.equal(timers.length,prior-1);
 console.log('Upload overlays: one-shot notices, click-only status, dismissal on navigation and remount, progress and queue controls passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
