'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const core=require('../components/orders_prodigi_grid/grid-core.js');
const read=name=>fs.readFileSync(require.resolve('../components/orders_prodigi_grid/'+name),'utf8');
const html=read('index.html');
const tick=()=>new Promise(setImmediate),deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
const row=id=>({id:'allocation:'+id,unit_key:'unit:'+id,revision:'a'.repeat(64),details_loaded:false,pinned:false,cells:{order:'#SYN'+id},review:{status:'Queued'}});
function result(page=0,kind='all',version='b'){
 const rows=Array.from({length:50},(_,i)=>row(page*50+i+1));
 return {rows,order:rows.map(r=>r.id),version:version.repeat(64),delayed:false,
  page_info:{page,filter:kind,page_size:50,total:null,has_next:page<3,cursor:'cursor-'+page,next_cursor:page<3?'cursor-'+(page+1):null,previous_cursor:page?'back-'+(page-1):null}};
}
function setup(handler){
 let now=100000,timerId=0;const timers=new Map(),calls=[],events=[],patches=[];
 const buttons={'orders-prev-page':{disabled:true},'orders-next-page':{disabled:false}};
 class Clock extends Date{static now(){return now;}}
 const context=vm.createContext({core,Date:Clock,AbortController,SIZE:50,Map,Set,JSON,
  setTimeout(fn,ms){const id=++timerId;timers.set(id,{fn,ms});return id;},clearTimeout:id=>timers.delete(id),
  setInterval:()=>1,clearInterval(){},document:{hidden:false,getElementById:id=>buttons[id],querySelector:()=>null},inView:true,
  args:{feed:{paged:true,scope:'account-session-role-query',query:'',version:'a'.repeat(64)},rows:result().rows,page_info:result().page_info},
  page:0,filter:'all',query:'',opened:'',selected:new Set(['allocation:999']),pendingSelection:null,
  event:(type,data)=>events.push({type,...data}),selectionChanged(){events.push({type:'select'});},render(){},
  fetch:async(url,options)=>{
   const call={url,body:JSON.parse(options.body),signal:options.signal};calls.push(call);
   if(url==='/api/orders/counts')return {ok:true,json:async()=>({orders:200,counts:{all:200,attention:0,progress:200,ready:0,complete:0}})};
   return handler?handler(call):{ok:true,json:async()=>result(call.body.page,call.body.filter)};
  }});
 for(const file of ['live.js','page-cache.js','paged.js'])vm.runInContext(read(file),context);
 context.viewportAnchor=()=>({scroll:123,focus:'orders-next-page'});
 context.patchLiveListing=(changed,anchor)=>patches.push({ids:[...changed],anchor});context.updateFeedNotice=()=>{};
 const run=code=>vm.runInContext(code,context);
 return {context,run,calls,events,patches,buttons,timers,advance:ms=>{now+=ms;},feedCalls:()=>calls.filter(c=>c.url==='/api/orders/feed')};
}
const reply=value=>({ok:true,json:async()=>value});

test('cache is bounded to three pages, expires after 15 seconds and cannot cross account/query scopes',()=>{
 const s=setup();for(let page=0;page<5;page++){s.context.value=result(page);s.run("ordersCache().put(ordersCacheScope(),value)");}
 assert.equal(s.run('ordersCache().pages.size'),3);assert.equal(s.run("ordersCache().get(ordersCacheScope(),'all',0)"),null);
 s.advance(15000);assert.equal(s.run("ordersCache().get(ordersCacheScope(),'all',4)"),null);
 s.context.value=result();s.run('ordersCache().put(ordersCacheScope(),value)');s.context.args.feed.query='other';
 assert.equal(s.run("ordersCache().get(ordersCacheScope(),'all',0)"),null);assert.equal(s.run('ordersCache().pages.size'),0);
});
test('cache enforces its byte budget and returns isolated objects',()=>{
 const s=setup();s.context.value=result();s.run('ordersCache().put(ordersCacheScope(),value)');
 s.run("ordersCache().get(ordersCacheScope(),'all',0).rows[0].review.status='Changed'");
 assert.equal(s.run("ordersCache().get(ordersCacheScope(),'all',0).rows[0].review.status"),'Queued');
 s.context.value=result(1);s.context.value.rows[0].cells.product='x'.repeat(256*1024);
 s.run('ordersCache().put(ordersCacheScope(),value)');assert.equal(s.run("ordersCache().get(ordersCacheScope(),'all',1)"),null);
 for(let page=1;page<5;page++){s.context.value=result(page);s.context.value.rows[0].cells.product='x'.repeat(100000);s.run('ordersCache().put(ordersCacheScope(),value)');}
 assert(s.run('ordersCache().bytes')<=512*1024);assert(s.run('ordersCache().pages.size')<=3);
});
test('full QA, signed review files, delayed and pinned windows are excluded from the cache',()=>{
 for(const mode of ['full','pinned','detached','delayed']){
  const s=setup();s.context.value=result();if(mode==='delayed')s.context.value.delayed=true;
  else if(mode==='full')Object.assign(s.context.value.rows[0],{details_loaded:true,psd:'signed-url',review:{can_reset:true,items:[1]}});
  else s.context.value.rows[0][mode]=true;
  s.run('ordersCache().put(ordersCacheScope(),value)');assert.equal(s.run('ordersCache().pages.size'),0);
 }
});
test('prefetch warms exactly one next page without changing rows, drawer, selection or parent version',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);
 const pending=s.run('ordersPrefetchNext()');s.run('ordersPrefetchNext();ordersSchedulePrefetch()');
 assert.equal(s.feedCalls().length,1);const call=s.feedCalls()[0];assert.equal(call.body.page,1);assert.equal(call.body.opened,'');assert.deepEqual(call.body.known,{});
 hold.resolve(reply(result(1)));await pending;
 assert.equal(s.context.page,0);assert.equal(s.context.opened,'');assert.deepEqual([...s.context.selected],['allocation:999']);assert.equal(s.events.length,0);
 assert(s.run("ordersCache().get(ordersCacheScope(),'all',1)"));assert.equal(s.feedCalls().length,1);
});
test('a warm Next displays synchronously, preserves selection, resets scroll and revalidates before publishing',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);s.context.value=result(1);s.run('ordersCache().put(ordersCacheScope(),value)');
 s.run("ordersRequestPage(1,'all')");assert.equal(s.context.page,1);assert.equal(s.context.args.rows[0].id,'allocation:51');
 assert.equal(s.patches[0].anchor.scroll,0);assert.equal(s.events.length,0);assert.equal(s.run('ordersOptimistic'),true);
 assert.equal(s.buttons['orders-next-page'].disabled,true);assert.deepEqual(s.feedCalls()[0].body.known,{});
 const fresh=result(1,'all','c');fresh.rows[0].review.status='Complete';hold.resolve(reply(fresh));await tick();
 assert.equal(s.context.args.rows[0].review.status,'Complete');assert.equal(s.run('ordersOptimistic'),false);assert.equal(s.events[0].version,'c'.repeat(64));
 assert.deepEqual([...s.context.selected],['allocation:999']);
});
test('uncached Next immediately shows pending feedback and retains useful rows until it arrives',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);s.run("ordersRequestPage(1,'all')");
 assert.equal(s.context.page,0);assert.equal(s.run('ordersRequestedWindow.page'),1);assert.equal(s.context.args.rows[0].id,'allocation:1');
 assert.equal(s.buttons['orders-next-page'].disabled,true);hold.resolve(reply(result(1)));await tick();assert.equal(s.context.page,1);
});
test('cached navigation redraws the pinned drawer without its previous action controls',()=>{
 const hold=deferred(),s=setup(()=>hold.promise);s.context.opened='allocation:1';
 Object.assign(s.context.args.rows[0],{details_loaded:true,review:{can_reset:true}});
 s.context.value=result(1);s.run('ordersCache().put(ordersCacheScope(),value)');s.run("ordersRequestPage(1,'all')");
 const active=s.context.args.rows.find(r=>r.id==='allocation:1');assert.equal(active.details_loaded,false);assert.equal(active.review.can_reset,false);
 assert(s.patches[0].ids.includes(active.id));assert.equal(s.context.opened,active.id);
});
test('a stale cached allocation cannot transfer selection back from the current immutable unit',()=>{
 const hold=deferred(),s=setup(()=>hold.promise);s.context.args.rows[0].unit_key='same-unit';s.context.selected=new Set(['allocation:1']);
 s.context.value=result(1);s.context.value.rows[0].unit_key='same-unit';s.run('ordersCache().put(ordersCacheScope(),value)');
 s.run("ordersRequestPage(1,'all')");assert.deepEqual([...s.context.selected],['allocation:1']);
});
test('clicks abort a slow background poll and obsolete replies cannot undo navigation or unlock another request',async()=>{
 const old=deferred(),fresh=deferred(),s=setup(call=>call.body.page===0?old.promise:fresh.promise);
 const polling=s.run('refreshOrdersPage()');s.run("ordersRequestPage(1,'all')");assert.equal(s.feedCalls().length,2);assert.equal(s.feedCalls()[0].signal.aborted,true);
 old.resolve(reply(result(0)));await polling;assert.equal(s.run('feedRefreshing'),true);assert.equal(s.context.page,0);
 fresh.resolve(reply(result(1)));await tick();assert.equal(s.context.page,1);assert.equal(s.events.length,1);
});
test('rapid filter changes reject out-of-order replies and deduplicate repeated clicks',async()=>{
 const first=deferred(),second=deferred(),s=setup(c=>c.body.filter==='attention'?first.promise:second.promise);
 s.run("ordersRequestPage(0,'attention');ordersRequestPage(0,'attention')");assert.equal(s.feedCalls().length,1);
 s.run("ordersRequestPage(0,'ready')");second.resolve(reply(result(0,'ready')));await tick();first.resolve(reply(result(0,'attention')));await tick();
 assert.equal(s.context.filter,'ready');assert.equal(s.events.length,1);assert.equal(s.feedCalls()[0].signal.aborted,true);
});
test('a click overtakes prefetch even if the aborted speculative reply later completes',async()=>{
 const speculative=deferred(),fresh=deferred();let n=0;const s=setup(()=>++n===1?speculative.promise:fresh.promise);
 const pending=s.run('ordersPrefetchNext()');s.run("ordersRequestPage(1,'all')");assert.equal(s.feedCalls()[0].signal.aborted,true);
 speculative.resolve(reply(result(1,'all','d')));await pending;assert.equal(s.run('ordersCache().pages.size'),0);
 fresh.resolve(reply(result(1,'all','c')));await tick();assert.equal(s.run('feedVersion'),'c'.repeat(64));
});
test('opening a different unit interrupts details already loading for the same page',async()=>{
 const old=deferred(),fresh=deferred();let n=0;const s=setup(()=>++n===1?old.promise:fresh.promise);
 s.run("ordersOpen('allocation:1');ordersOpen('allocation:2')");assert.equal(s.feedCalls().length,2);assert.equal(s.feedCalls()[1].body.opened,'allocation:2');
 const current=result();current.rows[1].details_loaded=true;fresh.resolve(reply(current));await tick();old.resolve(reply(result()));await tick();
 assert.equal(s.context.opened,'allocation:2');assert.equal(s.context.args.rows[1].details_loaded,true);
});
test('hidden/offscreen views do not prefetch, poll or count and pause cancels pending work',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);s.context.document.hidden=true;
 await s.run('refreshOrdersPage();ordersPrefetchNext();ordersEnsureCounts()');assert.equal(s.calls.length,0);
 s.context.document.hidden=false;s.context.inView=false;await s.run('refreshOrdersPage();ordersPrefetchNext();ordersEnsureCounts()');assert.equal(s.calls.length,0);
 s.context.inView=true;const pending=s.run('refreshOrdersPage()');s.run('ordersPause()');assert.equal(s.feedCalls()[0].signal.aborted,true);
 hold.resolve(reply(result()));await pending;assert.equal(s.events.length,0);assert.equal(s.run('feedRefreshing'),false);
});
test('slow connections and save-data mode skip speculation',()=>{
 const s=setup();s.context.navigator={connection:{saveData:true}};s.run('ordersSchedulePrefetch()');assert.equal(s.timers.size,0);
 s.context.navigator.connection={effectiveType:'2g'};s.run('ordersSchedulePrefetch()');assert.equal(s.timers.size,0);
 s.context.navigator.connection={effectiveType:'4g'};s.run('ordersSchedulePrefetch()');assert.equal([...s.timers.values()].filter(t=>t.ms===350).length,1);
});
test('navigation failures retain the requested destination and Retry bypasses backoff immediately',async()=>{
 let n=0;const s=setup(c=>++n===1?{ok:false}:reply(result(c.body.page)));
 s.run("ordersRequestPage(1,'all')");await tick();assert.equal(s.run('feedDelayed'),true);assert.equal(s.context.page,0);assert.equal(s.run('ordersRequestedWindow.page'),1);
 s.run('ordersRetry()');await tick();assert.equal(s.context.page,1);assert.equal(s.run('feedDelayed'),false);assert.equal(s.feedCalls().length,2);
});
test('timeout is bounded to eight seconds and retains the current table',async()=>{
 const s=setup(call=>new Promise((resolve,reject)=>call.signal.addEventListener('abort',()=>reject(Error('timeout')))));
 s.run("ordersRequestPage(1,'all')");const deadline=[...s.timers.values()].find(t=>t.ms===8000);assert(deadline);deadline.fn();await tick();
 assert.equal(s.run('feedDelayed'),true);assert.equal(s.context.page,0);assert.equal(s.run('feedRefreshing'),false);
});
test('malformed prefetched rows never enter the cache or corrupt the current table',async()=>{
 const bad=result(1);bad.rows[1].id=bad.rows[0].id;const s=setup(()=>reply(bad));await s.run('ordersPrefetchNext()');
 assert.equal(s.run('ordersCache().pages.size'),0);assert.equal(s.context.args.rows.length,50);assert.equal(s.run('feedDelayed'),false);
});
test('source changes invalidate other cached windows before the next prefetch',async()=>{
 const s=setup(()=>reply(result(0,'all','c')));s.context.value=result(1);s.run('ordersCache().put(ordersCacheScope(),value)');
 await s.run('refreshOrdersPage()');assert.equal(s.run("ordersCache().get(ordersCacheScope(),'all',1)"),null);
});
test('unchanged polling sends bounded revisions and does not rebuild any table row',async()=>{
 const value=result(0,'all','a');value.rows=[];const s=setup(()=>reply(value));
 await s.run('refreshOrdersPage()');assert.equal(Object.keys(s.feedCalls()[0].body.known).length,50);assert.equal(s.patches[0].ids.length,0);
});
test('actions invalidate prefetched data and request fresh opened details',()=>{
 const hold=deferred(),s=setup(()=>hold.promise);s.context.opened='allocation:1';s.context.value=result(1);
 s.run('ordersCache().put(ordersCacheScope(),value);ordersAfterAction()');assert.equal(s.run('ordersCache().pages.size'),0);
 assert.equal(s.feedCalls()[0].body.opened,'allocation:1');assert.deepEqual(s.feedCalls()[0].body.known,{});
});
test('an action forces a new read even when the same drawer was already refreshing',async()=>{
 const old=deferred(),fresh=deferred();let n=0;const s=setup(()=>++n===1?old.promise:fresh.promise);
 s.run("ordersOpen('allocation:1');ordersAfterAction()");assert.equal(s.feedCalls().length,2);assert.equal(s.feedCalls()[0].signal.aborted,true);
 const value=result(0,'all','c');value.rows[0].review.status='Complete';fresh.resolve(reply(value));await tick();old.resolve(reply(result()));await tick();
 assert.equal(s.context.args.rows[0].review.status,'Complete');
});
test('cached rows cannot run the inline artwork repair before revalidation',()=>{
 const s=setup();s.context.OrdersArtworkRepair={state:()=>({canSubmit:true,label:'Repair artwork'})};
 s.context.node=(tag,text,cls)=>({tag,textContent:text,cls,children:[],dataset:{},style:{},setAttribute(){},append(...items){this.children.push(...items);}});
 s.context.badge=s.context.node;s.context.link=s.context.node;
 vm.runInContext(html.slice(html.indexOf('function orderRow('),html.indexOf('function patchOrderRows(')),s.context);
 s.run('ordersOptimistic=true');s.context.row=row(1);const element=s.run('orderRow(row)');
 assert.equal(element.children.at(-1).children[0].disabled,true);
});
test('scope reset aborts all reads and clears account data before another account can reuse it',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);s.context.value=result(1);s.run('ordersCache().put(ordersCacheScope(),value)');
 const pending=s.run('refreshOrdersPage()');s.run('ordersResetScope()');s.context.args.feed.scope='different-account';
 hold.resolve(reply(result()));await pending;assert.equal(s.run('ordersCache().pages.size'),0);assert.equal(s.run('ordersCounts'),null);assert.equal(s.events.length,0);
});
test('counts deduplicate and an old request cannot publish or finish a new account request',async()=>{
 const s=setup(),one=deferred(),two=deferred();let n=0;
 s.context.fetch=()=>++n===1?one.promise:two.promise;const old=s.run('ordersEnsureCounts()');await s.run('ordersEnsureCounts()');assert.equal(n,1);
 s.run('ordersResetScope()');s.context.args.feed.scope='new';const fresh=s.run('ordersEnsureCounts()');
 one.resolve(reply({orders:999,counts:{all:999,attention:0,progress:999,ready:0,complete:0}}));await old;assert.equal(s.run('ordersCountsBusy'),true);assert.equal(s.run('ordersCounts'),null);
 two.resolve(reply({orders:3,counts:{all:3,attention:0,progress:3,ready:0,complete:0}}));await fresh;assert.equal(s.run('ordersCounts.orders'),3);
});
test('loading and error feedback is accessible and Retry has a direct action',()=>{
 const s=setup(),nodes=new Map(),nav={append(n){nodes.set(n.id,n);}},listing={setAttribute(k,v){this[k]=v;}};
 const node=(tag,text,cls)=>({tag,textContent:text,cls,children:[],setAttribute(k,v){this[k]=v;},append(n){this.children.push(n);},remove(){nodes.delete(this.id);}});
 s.context.node=node;s.context.document.querySelector=selector=>selector==='.listing nav'?nav:selector==='.listing'?listing:null;s.context.document.getElementById=id=>nodes.get(id);
 // Restore the actual notice implementation; the other tests spy on rendering.
 const live=read('live.js');vm.runInContext(live.slice(live.indexOf('function updateFeedNotice()'),live.indexOf('async function refreshFeed()')),s.context);
 s.run("ordersRequestedWindow={page:1};updateFeedNotice()");let notice=nodes.get('orders-update-notice');assert.equal(notice.textContent,'Loading orders…');assert.equal(notice.role,'status');assert.equal(listing['aria-busy'],'true');
 s.run('feedDelayed=true;updateFeedNotice()');notice=nodes.get('orders-update-notice');assert.equal(notice.children.at(-1).textContent,'Retry');assert.equal(typeof notice.children.at(-1).onclick,'function');
});
function wireMessages(s){
 const parent={};s.context.parent=parent;s.context.rememberedScope=s.context.args.feed.scope;
 s.context.window={addEventListener(type,callback){s.message=data=>callback({source:parent,data:{type:'streamlit:render',args:data}});}};
 vm.runInContext(html.slice(html.indexOf("window.addEventListener('message'"),html.indexOf("document.addEventListener('visibilitychange'")),s.context);
}
test('a parent selection acknowledgement cannot replace an optimistic page with the previous page',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);wireMessages(s);const initial=structuredClone(s.context.args);
 s.context.value=result(1);s.run('ordersCache().put(ordersCacheScope(),value)');s.run("ordersRequestPage(1,'all')");
 s.message(initial);assert.equal(s.context.page,1);assert.equal(s.context.args.rows[0].id,'allocation:51');
 hold.resolve(reply(result(1,'all','c')));await tick();s.message(structuredClone(initial));
 assert.equal(s.context.page,1);assert.equal(s.context.args.rows[0].id,'allocation:51');
});
test('selecting a cached row defers its parent event until the fresh server window is available',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);
 vm.runInContext(html.slice(html.indexOf('function selectionChanged()'),html.indexOf('let lastFrameHeight')),s.context);
 s.context.value=result(1);s.run('ordersCache().put(ordersCacheScope(),value)');s.run("ordersRequestPage(1,'all');selected.add('allocation:51');selectionChanged()");
 assert.equal(s.events.length,0);hold.resolve(reply(result(1,'all','c')));await tick();
 assert.equal(s.events.length,1);assert.equal(s.events[0].type,'select');assert.equal(s.events[0].version,'c'.repeat(64));assert(s.events[0].ids.includes('allocation:51'));
});
test('account/session changes clear the saved drawer, selection and cache in the real parent message handler',()=>{
 const s=setup();wireMessages(s);s.context.opened='allocation:1';s.context.value=result(1);s.run('ordersCache().put(ordersCacheScope(),value)');
 s.message({feed:{scope:'another-session',paged:true,version:'c'.repeat(64),query:''},rows:[row(900)],selected:[],page_info:result().page_info});
 assert.equal(s.context.opened,'');assert.equal(s.context.selected.size,0);assert.equal(s.run('ordersCache().pages.size'),0);assert.equal(s.context.args.rows[0].id,'allocation:900');
});
test('visibility wiring cancels and discards prefetched data, then resumes the current requested window',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);let visibility;
 s.context.document.addEventListener=(type,callback)=>{visibility=callback;};
 vm.runInContext(html.slice(html.indexOf("document.addEventListener('visibilitychange'"),html.indexOf("parent.addEventListener('resize'")),s.context);
 s.context.value=result(1);s.run('ordersCache().put(ordersCacheScope(),value)');s.run("ordersRequestPage(1,'all')");
 s.context.document.hidden=true;visibility();assert.equal(s.feedCalls()[0].signal.aborted,true);assert.equal(s.run('ordersCache().pages.size'),0);
 s.context.document.hidden=false;visibility();assert.equal(s.feedCalls().length,2);assert.equal(s.feedCalls()[1].body.page,1);
 hold.resolve(reply(result(1)));await tick();assert.equal(s.context.page,1);
});
test('all referenced component scripts exist and parse as a single browser bundle',()=>{
 const scripts=[...html.matchAll(/<script src="([^"]+)"><\/script>/g)].map(m=>read(m[1]));
 const inline=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
 new vm.Script([...scripts,...inline].join('\n'));
});
test('expired cursors stop automatic retries and Latest orders explicitly starts at a fresh first page',async()=>{
 let n=0;const s=setup(call=>++n===1?{ok:false,status:409,json:async()=>({code:'orders_cursor_expired'})}:reply(result(call.body.page)));
 s.run("ordersRequestPage(1,'all')");await tick();assert.equal(s.run('ordersPageExpired'),true);assert.equal(s.context.page,0);
 s.advance(60000);await s.run('refreshOrdersPage()');assert.equal(s.feedCalls().length,1);
 s.run('ordersRetry()');await tick();assert.equal(s.feedCalls()[1].body.page,0);assert.equal(s.feedCalls()[1].body.cursor,null);assert.equal(s.run('ordersPageExpired'),false);
});
test('a server-busy response retains the destination and recovers through normal Retry',async()=>{
 let n=0;const s=setup(call=>++n===1?{ok:false,status:503,json:async()=>({code:'orders_busy'})}:reply(result(call.body.page)));
 s.run("ordersRequestPage(1,'all')");await tick();assert.equal(s.run('ordersPageExpired'),false);assert.equal(s.run('feedDelayed'),true);
 s.run('ordersRetry()');await tick();assert.equal(s.context.page,1);
});
test('1000 navigation bursts reject late replies while rows, timers and cache remain bounded',async()=>{
 const pending=[],s=setup(call=>{const hold=deferred();pending.push({hold,body:call.body,signal:call.signal});return hold.promise;});
 for(let burst=0;burst<1000;burst++){
  const start=pending.length;
  s.run("ordersRequestPage(0,'attention',true);ordersRequestPage(0,'ready',true);ordersRequestPage(1,'all',true)");
  assert.equal(pending.length-start,3);assert.equal(pending.slice(start).filter(r=>!r.signal.aborted).length,1);
  // Complete the newest request first, followed by two obsolete responses.
  for(const request of pending.slice(start).reverse())request.hold.resolve(reply(result(request.body.page,request.body.filter)));
  await tick();assert.equal(s.context.page,1);assert.equal(s.context.filter,'all');assert.equal(s.context.args.rows.length,50);
  assert.equal(s.run('ordersCache().pages.size')<=3,true);assert.equal(s.run('ordersCache().bytes')<=512*1024,true);
  assert(s.timers.size<=1);assert.deepEqual([...s.context.selected],['allocation:999']);
 }
 assert.equal(s.feedCalls().length,3000);assert.equal(s.run('feedRefreshing'),false);assert.equal(s.run('ordersRequestedWindow'),null);
});
test('100 failed navigations recover without losing the last useful page or leaking deadline timers',async()=>{
 let fail=true;const s=setup(call=>fail?{ok:false,status:503,json:async()=>({code:'orders_busy'})}:reply(result(call.body.page)));
 for(let cycle=0;cycle<100;cycle++){
  const before=s.context.args.rows[0].id;fail=true;s.run("ordersInvalidatePages();ordersRequestPage(page===0?1:0,'all',true)");await tick();
  assert.equal(s.context.args.rows[0].id,before);assert.equal(s.run('feedDelayed'),true);
  fail=false;s.run('ordersRetry()');await tick();assert.equal(s.run('feedDelayed'),false);assert(s.timers.size<=1);
 }
 assert.equal(s.feedCalls().length,200);assert.deepEqual([...s.context.selected],['allocation:999']);
});


test('review clicks use the detail path and send bounded revisions instead of reloading the table',async()=>{
 const hold=deferred(),s=setup(()=>hold.promise);
 s.run("ordersOpen('allocation:1')");
 const call=s.feedCalls()[0];assert.equal(call.body.purpose,'review');
 assert.equal(Object.keys(call.body.known).length,50);
 const changed=result();changed.rows=[{...changed.rows[0],details_loaded:true}];
 hold.resolve(reply(changed));await tick();
 assert.equal(s.context.args.rows.length,50);assert.equal(s.context.args.rows[0].details_loaded,true);
 assert(s.patches.some(p=>p.ids.length===1&&p.ids[0]==='allocation:1'));
 assert(s.patches.every(p=>p.ids.every(id=>id==='allocation:1')));
});


test('an open review takes priority over speculative next-page reads',async()=>{
 const s=setup();s.context.opened='allocation:1';
 s.run('ordersSchedulePrefetch()');await s.run('ordersPrefetchNext()');
 assert.equal(s.feedCalls().length,0);
 s.run('ordersRequestPage(1,filter)');await tick();
 assert.equal(s.feedCalls().length,1);
 assert.equal(s.feedCalls()[0].body.purpose,'next');
});
