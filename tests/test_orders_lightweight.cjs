const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const core=require('../components/orders_prodigi_grid/grid-core.js');
const paged=fs.readFileSync(require.resolve('../components/orders_prodigi_grid/paged.js'),'utf8');
const page=fs.readFileSync(require.resolve('../components/orders_prodigi_grid/index.html'),'utf8');

test('equal status timestamps still allow a compact row to receive full drawer details',()=>{
 const old={id:'allocation:1',details_loaded:false,review:{status:'Needs review',updated_at:'2026-01-01T00:00:00Z'}};
 const fresh={id:old.id,details_loaded:true,review:{...old.review,items:[{state:'pass'}],proof_url:'https://fixture.invalid/proof'}};
 const merged=core.preserveReview(old,fresh);
 assert.equal(merged.details_loaded,true);assert.equal(merged.review.items.length,1);
});

test('older drawer data cannot roll a newer compact status back',()=>{
 const old={id:'allocation:1',details_loaded:false,review:{status:'Complete',updated_at:'2026-01-02T00:00:00Z'}};
 const fresh={id:old.id,details_loaded:true,review:{status:'Needs review',can_reset:true,updated_at:'2026-01-01T00:00:00Z'}};
 const merged=core.preserveReview(old,fresh);
 assert.equal(merged.review.status,'Complete');assert.equal(merged.details_loaded,false);
 assert.equal(merged.review.can_reset,undefined);
});

test('unloaded drawer renders a loading state with no Reset or supplier action',()=>{
 const start=page.indexOf('function drawer('),end=page.indexOf('\nfunction orderRow',start);
 const nodes=[];const node=(tag,text,cls)=>{const value={tag,text,cls,children:[],append(...items){this.children.push(...items);},setAttribute(){}};nodes.push(value);return value;};
 const scope=vm.createContext({node,render(){},ordersRequestPage(){}});vm.runInContext(page.slice(start,end),scope);
 scope.r={details_loaded:false,cells:{order:'#SYN',customer:'Synthetic'},review:{can_reset:true,order_url:'https://fixture.invalid'}};
 vm.runInContext('drawer(r)',scope);
 assert(nodes.some(n=>n.text==='Loading edition details…'));
 assert(!nodes.some(n=>['Reset','Approve edition','Open proof'].includes(n.text)));
});

test('restored open rows request details once and closed rows request none',()=>{
 let requested=0;const scope=vm.createContext({args:{feed:{paged:true},rows:[{id:'allocation:1',details_loaded:false}]},opened:'',feedRefreshing:false,page:0,filter:'all'});
 vm.runInContext(paged,scope);scope.ordersRequestPage=()=>{requested++;vm.runInContext('ordersRequestedWindow={page:0}',scope);};
 vm.runInContext('ordersEnsureDetails()',scope);assert.equal(requested,0);
 scope.opened='allocation:1';vm.runInContext('ordersEnsureDetails();ordersEnsureDetails()',scope);assert.equal(requested,1);
});

test('paged tables use the compact feed instead of a second full-status poll',()=>{
 const start=page.indexOf('async function refreshProgress()'),end=page.indexOf('\nfunction poll()',start);
 let fetched=0;const scope=vm.createContext({args:{feed:{paged:true}},fetch(){fetched++;throw Error('Not expected');}});
 vm.runInContext(page.slice(start,end),scope);return vm.runInContext('refreshProgress()',scope).then(()=>assert.equal(fetched,0));
});
