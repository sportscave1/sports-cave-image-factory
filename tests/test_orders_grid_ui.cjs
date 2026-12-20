const test=require('node:test'),assert=require('node:assert/strict');
const core=require('../components/orders_prodigi_grid/grid-core.js');
test('supplier import retry is specific and never offered as a restart',()=>{
 const row={review:{status:'Prodigi import missing',has_error:true,can_restart:false}};
 assert.equal(core.fulfilmentLabel(row),'× Prodigi import missing');
 assert.equal(core.category(row),'attention');
 row.review.has_error=false;
 assert.equal(core.category(row),'progress');
});
test('only the failed product needs attention in a waiting multi-item order',()=>{
 const good={id:'good',review:{status:'Waiting for order',has_error:false,can_restart:false}};
 const bad={id:'bad',review:{status:'Needs QA',has_error:true,can_restart:true}};
 assert.equal(core.fulfilmentLabel(good),'Waiting for other items');
 assert.equal(core.category(good),'progress');
 assert.equal(core.fulfilmentLabel(bad),'× Needs attention');
 assert.deepEqual(core.filtered([good,bad],'attention'),[bad]);
});
const rows=Array.from({length:103},(_,i)=>({id:'allocation:'+i,cells:{prodigi:i%2?'Complete':'Needs certificate'},state:{tone:i===2?'success':''}}));

test('closed history overrides stale failures and is omitted from preparation polling',()=>{
 for(const label of ['Refunded','Cancelled']){
  const closed={id:'closed',cells:{prodigi:label},state:{tone:'warning'},review:{status:'Needs review',allocation_id:'1',has_error:true,can_restart:true,customer_hold:true,artwork:{repairable:true}}};
  const active={id:'active',cells:{prodigi:'Needs certificate'},review:{status:'Needs review',allocation_id:'2',can_restart:true}};
  assert.equal(core.category(closed),'complete');assert.equal(core.fulfilmentLabel(closed),label);
  assert.deepEqual(core.filtered([closed,active],'attention'),[active]);
  assert.deepEqual(core.statusIds([closed,active],'closed','all',0),['2']);
  const fresh={...closed,review:{status:label,updated_at:'2026-12-01T00:00:00Z',crossed_out:true}};
  assert.equal(core.preserveReview({...closed,review:{...closed.review,updated_at:'2026-12-07T00:00:00Z'}},fresh),fresh);
  const reopened={...active,review:{...active.review,updated_at:'2026-12-08T00:00:00Z'}};
  assert.equal(core.preserveReview(fresh,reopened),reopened);
 }
});

test('recovered certificate agrees with the drawer while production and historical QA remain separate',()=>{
 const row={certificate_complete:true,cells:{prodigi:'Pending'},review:{status:'Submitted',supplier_status:'in_production',items:[]}};
 assert.equal(core.certificateComplete(row),true);
 assert.equal(core.fulfilmentLabel(row),'In production');
 assert.equal(core.category(row),'ready');
 assert.equal(core.supplierAction(row).label,'View Prodigi order');
 assert.deepEqual(row.review.items,[]);
 const pending={...row,certificate_complete:false};
 assert.equal(core.certificateComplete(pending),false);
 assert.equal(core.fulfilmentLabel(pending),'In production');
});

test('a failed or uncertain existing submission remains a view action, never another approval',()=>{
 for(const status of ['Submission uncertain','Needs review']){
  const row={certificate_complete:true,cells:{prodigi:'Complete'},review:{status,submission_recorded:true,supplier_status:'failed',has_error:true,can_reset:false}};
  assert.equal(core.submissionRecorded(row),true);
  assert.equal(core.supplierAction(row).label,'View Prodigi order');
  assert.equal(core.category(row),'attention');
  assert.equal(core.fulfilmentLabel(row),'Failed');
 }
 assert.equal(core.supplierAction({review:{status:'Ready for manual payment'}}).label,'Approve edition');
 assert.equal(core.supplierAction({review:{status:'Submitted',customer_hold:true}}).label,'View held order');
});

test('customer review holds stay actionable but are not labelled as failed orders',()=>{
 const held={review:{status:'Customer hold',customer_hold:true,has_error:false,can_restart:false},state:{tone:'warning'}};
 assert.equal(core.fulfilmentLabel(held),'Customer hold');
 assert.equal(core.category(held),'attention');
 const failed={review:{status:'Needs QA',customer_hold:true,has_error:true,can_restart:false}};
 assert.equal(core.fulfilmentLabel(failed),'× Needs attention');
 assert.equal(core.category(failed),'attention');
});

test('existing supplier production and queue labels remain independent of customer review',()=>{
 assert.equal(core.fulfilmentLabel({review:{status:'Complete',supplier_status:'in_production'}}),'In production');
 assert.equal(core.fulfilmentLabel({review:{status:'Submitted',supplier_status:'on_hold'}}),'Submitted · on hold');
 assert.equal(core.fulfilmentLabel({review:{status:'Ready for manual payment',submission_enabled:true}}),'Submitting');
});
test('pending automatic preparation steps are queued while active work and errors remain explicit',()=>{
 for(const status of ['Awaiting product selection','Awaiting browser upload','Awaiting dashboard QA','Checking QA']){
  assert.equal(core.fulfilmentLabel({review:{status,has_error:false,can_restart:false}}),'Queued');
  assert.equal(core.category({review:{status,has_error:false,can_restart:false}}),'progress');
 }
 assert.equal(core.fulfilmentLabel({review:{status:'Browser uploading',has_error:false}}),'Browser uploading');
 assert.equal(core.fulfilmentLabel({review:{status:'Needs review',has_error:true}}),'× Needs attention');
});
test('fifty-row pages preserve every unit including the last partial page',()=>{
 const pages=[0,1,2].map(p=>core.pageRows(rows,p));assert.deepEqual(pages.map(p=>p.length),[50,50,3]);
 assert.deepEqual(pages.flat().map(r=>r.id),rows.map(r=>r.id));assert.equal(core.PAGE_SIZE,50);
});

test('the latest 5000 orders remain reachable in fifty-row pages',()=>{
 const history=Array.from({length:5000},(_,i)=>({id:'allocation:'+i}));
 const pages=Array.from({length:100},(_,page)=>core.pageRows(history,page));
 assert(pages.every(page=>page.length===50));
 assert.deepEqual(pages.flat().map(row=>row.id),history.map(row=>row.id));
 assert.deepEqual(core.pageRows(history,100),[]);
});
test('page selection preserves other-page identities and does not change the rows',()=>{
 const selected=new Set(['allocation:100']);const next=core.togglePage(selected,core.pageRows(rows,0),true);
 assert.equal(next.size,51);assert(next.has('allocation:100'));assert.equal(selected.size,1);
 const cleared=core.togglePage(next,core.pageRows(rows,0),false);assert.deepEqual([...cleared],['allocation:100']);
});
test('ready filter requires saved QA success rather than a missing-certificate label',()=>{
 assert.deepEqual(core.filtered(rows,'ready').map(r=>r.id),['allocation:2']);
 assert(core.filtered(rows,'attention').every(r=>r.cells.prodigi==='Needs certificate'&&r.state.tone!=='success'));
 assert(core.filtered(rows,'complete').every(r=>r.cells.prodigi==='Complete'));
 assert.equal(core.filtered(rows,'all').length,103);
});

test('countdown stays Submitted and completion follows the worker rather than stale certificate data',()=>{
 assert.equal(core.category({cells:{prodigi:'✓ Complete'},state:{tone:'complete'},review:{status:'Waiting',can_restart:true}}),'complete');
 assert.equal(core.category({cells:{prodigi:'Complete'},review:{status:'Submitted'},state:{tone:'success'}}),'ready');
 assert.equal(core.category({cells:{prodigi:'Needs certificate'},review:{status:'Complete'},state:{tone:'success'}}),'complete');
 assert.equal(core.category({cells:{prodigi:'Needs certificate'},review:{status:'Queued',can_restart:false},state:{tone:'pending'}}),'progress');
});

test('items from the same supplier order stay together without grouping a customer name alone',()=>{
 const a={id:'a',cells:{order:'#1',customer:'Same name'},review:{order_url:'https://dashboard.prodigi.com/orders/1/detail'}};
 const b={id:'b',cells:{order:'#2',customer:'Same name'},review:{order_url:'https://dashboard.prodigi.com/orders/2/detail'}};
 const c={id:'c',cells:{order:'#1',customer:'Same name'},review:{order_url:a.review.order_url}};
 assert.deepEqual(core.orderGroups([a,b,c]).map(r=>r.id),['a','c','b']);
 assert.deepEqual(core.siblings([a,b,c],a).map(r=>r.id),['a','c']);
 assert.deepEqual(core.siblings([a,b,c],b).map(r=>r.id),['b']);
 assert.deepEqual(core.orderGroups([a,b,c]),[a,c,b]);
});

test('a supplier pause adopted after QA is distinct from a companion submission',()=>{
 for(const supplier_status of ['paused','on_hold']){
   const held={review:{status:'Submitted',adopted_paused:true,protected_save:true,supplier_status}};
   assert.equal(core.fulfilmentLabel(held),'Paused · review release');
   assert.equal(core.category(held),'attention');
   assert.equal(core.category({review:{status:'Submitted',supplier_status}}),'ready');
   assert.equal(core.fulfilmentLabel({review:{status:'Submitted',adopted_paused:true,supplier_status}}),'QA passed · paused');
 }
});

test('supplier progress, qualification and delayed tracking remain distinct',()=>{
 const review={status:'Submission uncertain',has_error:true,supplier_status:'in_production'};
 assert.equal(core.fulfilmentLabel({review}),'In production · verify artwork');
 assert.equal(core.fulfilmentLabel({review:{...review,supplier_delayed:true}}),'In production · sync delayed');
 assert.equal(core.fulfilmentLabel({review:{...review,status:'Needs review',supplier_status:'on_hold'}}),'On hold · needs review');
});
test('a held order displays the exact production warning and remains a view action',()=>{
 const row={review:{status:'Needs review',supplier_status:'on_hold',has_error:true,submission_recorded:true,artwork_warning:'download failed'}};
 assert.equal(core.fulfilmentLabel(row),'On hold \u00b7 download failed');
 assert.equal(core.supplierAction(row).label,'View Prodigi order');
});
test('paid and submitted can coexist with an artwork error and production hold',()=>{
 const row={review:{status:'Needs review',supplier_status:'on_hold',checkpoints:{payment:'paid',matched:false,submitted:true,retrieval:'failed',revision:2}}};
 const checks=core.checkpoints(row);
 assert.deepEqual(checks.map(x=>x[1]),['pass','pass','fail','pending','pending','pending']);
 assert.match(checks[2][0],/revision 2/);
 assert.match(checks[4][0],/On hold/);
 row.review={status:'Complete',supplier_status:'in_production',submission_recorded:true};
 assert.equal(core.checkpoints(row)[1][1],'pending');
 assert.equal(core.checkpoints(row)[4][1],'pass');
});

test('manual production keeps the live supplier checkpoints and yields to later shipping',()=>{
 const review={status:'Submitted',manual_production:true,supplier_status:'on_hold',submission_recorded:true,checkpoints:{submitted:true,retrieval:'failed'}};
 const row={certificate_complete:true,review};
 assert.equal(core.fulfilmentLabel(row),'In production · manually confirmed');
 assert.equal(core.category(row),'ready');
 assert.equal(core.supplierAction(row).label,'View Prodigi order');
 assert.ok(core.checkpoints(row).some(([label,state])=>label.includes('Download failed')&&state==='fail'));
 assert.ok(core.checkpoints(row).some(([label,state])=>label.includes('On hold')&&state==='pending'));
 assert.equal(core.fulfilmentLabel({review:{...review,supplier_status:'shipped'}}),'Shipped');
 assert.equal(core.fulfilmentLabel({review:{...review,manual_production:false}}),'Submitted · on hold');
});
