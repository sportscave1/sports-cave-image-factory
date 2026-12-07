const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const core=require('../components/orders_prodigi_grid/grid-core.js');
const source=fs.readFileSync(require.resolve('../components/orders_prodigi_grid/paged.js'),'utf8');
const row=i=>({id:'allocation:'+i,revision:'a'.repeat(64),cells:{order:'#SYN'+i},review:{status:'Queued'},pinned:false});
function setup(fetch){
 const original=Array.from({length:50},(_,i)=>row(i+1));
 const scope=vm.createContext({core,OrdersPageCache:require('../components/orders_prodigi_grid/page-cache.js'),Date,AbortController,setTimeout:()=>1,clearTimeout(){},document:{hidden:false},inView:true,
  args:{feed:{paged:true,scope:'fixture',query:''},rows:original,page_info:{page:0,filter:'all',total:1000,counts:{all:1000},orders:1000}},
  page:0,filter:'all',query:'',opened:'',selected:new Set(['allocation:999']),SIZE:50,
  feedRefreshing:false,feedRetryAt:0,feedAbort:null,feedVersion:'',feedFailures:0,feedDelayed:false,
  viewportAnchor:()=>null,patchLiveListing(){},updateFeedNotice(){},selectionChanged(){scope.selectionUpdates=(scope.selectionUpdates||0)+1;},event(type,data){scope.lastEvent={type,...data};},fetch:async(url,options)=>url==='/api/orders/counts'?{ok:false}:fetch(url,options)});
 vm.runInContext(source,scope);scope.refreshFeed=()=>vm.runInContext('refreshOrdersPage()',scope);return scope;
}
test('navigation preserves selections and requests a complete fresh window',async()=>{
 let request;const next=Array.from({length:50},(_,i)=>row(i+51));
 const scope=setup(async(url,options)=>{request=JSON.parse(options.body);return{ok:true,json:async()=>({version:'b'.repeat(64),rows:next,order:next.map(r=>r.id),removed:[],
  page_info:{page:1,page_size:50,filter:'all',total:1000,counts:{all:1000},orders:1000}})}});
 await vm.runInContext("ordersRequestedWindow={page:1,filter:'all',serial:ordersPageSerial};refreshOrdersPage()",scope);
 assert.equal(request.page,1);assert.equal(Object.keys(request.known).length,0);assert.equal(scope.args.rows.length,50);
 assert.deepEqual([...scope.selected],['allocation:999']);assert.equal(scope.page,1);
 assert.equal(vm.runInContext('ordersRange(50)',scope),'51–100 of 1000');
 assert.equal(scope.lastEvent.type,'feed');assert.equal(scope.lastEvent.version,'b'.repeat(64));
});
test('invalid page responses retain the last useful rows and mark updates delayed',async()=>{
 const scope=setup(async()=>({ok:true,json:async()=>({version:'b'.repeat(64),order:['missing'],rows:[],page_info:{page:1,page_size:50,filter:'all',total:1000}})}));
 await vm.runInContext('refreshOrdersPage()',scope);
 assert.equal(scope.args.rows[0].id,'allocation:1');assert.equal(scope.feedDelayed,true);
});
test('all shipped Orders scripts and the inline page parse together',()=>{
 const page=fs.readFileSync(require.resolve('../components/orders_prodigi_grid/index.html'),'utf8');
 const scripts=[...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
 for(const script of scripts)new vm.Script(script);
 new vm.Script(source);
});

test('allocation arrival transfers an opened selected unit by its exact immutable key',async()=>{
 const fresh={...row(101),unit_key:'synthetic:unit:1'};
 const scope=setup(async()=>({ok:true,json:async()=>({version:'b'.repeat(64),rows:[fresh],order:[fresh.id],
  page_info:{page:0,page_size:50,filter:'all',total:1}})}));
 scope.args.rows=[{...row(1),id:'unit:synthetic:1',unit_key:fresh.unit_key}];
 scope.opened='unit:synthetic:1';scope.selected=new Set(['unit:synthetic:1','allocation:999']);
 await vm.runInContext('refreshOrdersPage()',scope);
 assert.equal(scope.opened,fresh.id);assert.equal(scope.args.rows.length,1);assert.equal(scope.selectionUpdates,1);
 assert.deepEqual([...scope.selected],['allocation:999',fresh.id]);
});
test('ambiguous unit keys cannot transfer selection or an open review to another allocation',async()=>{
 const fresh=[{...row(101),unit_key:'synthetic:unit:1'},{...row(102),unit_key:'synthetic:unit:1'}];
 const scope=setup(async()=>({ok:true,json:async()=>({version:'b'.repeat(64),rows:fresh,order:fresh.map(r=>r.id),
  page_info:{page:0,page_size:50,filter:'all',total:2}})}));
 scope.args.rows=[{...row(1),id:'unit:synthetic:1',unit_key:fresh[0].unit_key}];
 scope.opened='unit:synthetic:1';scope.selected=new Set([scope.opened]);
 await vm.runInContext('refreshOrdersPage()',scope);
 assert.equal(scope.opened,'unit:synthetic:1');assert.deepEqual([...scope.selected],[scope.opened]);
 const detached=scope.args.rows.find(r=>r.id===scope.opened);
 assert.equal(detached.detached,true);assert.equal(detached.review.can_reset,false);
});

test('Next uses its server cursor while global counts are still loading',async()=>{
 let request;const scope=setup(async(url,options)=>{request=JSON.parse(options.body);return {ok:true,json:async()=>({
   version:'b'.repeat(64),order:[row(51).id],rows:[row(51)],
   page_info:{page:1,page_size:50,filter:'all',total:null,counts:null,has_next:false,cursor:'current'}})};});
 scope.args.page_info={page:0,page_size:50,total:null,has_next:true,next_cursor:'server-signed-next'};
 assert.equal(vm.runInContext('ordersCanNext(50)',scope),true);
 vm.runInContext("ordersRequestPage(1,'all')",scope);
 await new Promise(setImmediate);
 assert.equal(request.cursor,'server-signed-next');assert.equal(request.purpose,'next');
 assert.equal(scope.page,1);assert.equal(vm.runInContext('ordersCanNext(50)',scope),false);
});

test('a scope change cannot display another account global counts',()=>{
 const scope=setup(async()=>({ok:false}));
 vm.runInContext("ordersCounts={orders:999,counts:{all:999}};ordersCountsScope='other-account'",scope);
 assert.equal(vm.runInContext("ordersCount('all',args.rows)",scope),1000);
 scope.args.page_info.counts=null;
 assert.equal(vm.runInContext("ordersCount('all',args.rows)",scope),'…');
 assert.equal(vm.runInContext('ordersCanNext(50)',scope),true);
});
