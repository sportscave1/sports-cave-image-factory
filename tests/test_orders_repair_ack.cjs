const test=require('node:test');
const assert=require('node:assert/strict');
const repair=require('../components/orders_prodigi_grid/repair.js');

test('a stale refresh after the local render cannot reopen the repair action', async t=>{
  const artwork={product_gid:'gid://shopify/Product/100',allocation_id:1,request_id:'previous',
    updated_at:'old',repairable:true,active:false};
  const row={review:{allocation_id:'1',artwork}};
  const old=structuredClone(row);
  const calls=t.mock.method(globalThis,'fetch',async()=>({ok:true,json:async()=>({
    ok:true,repair:{request_id:'new',state:'Queued',changed_at:'now',message:'Queued'}
  })}));
  await repair.submit(row,()=>repair.state(row));
  assert.equal(repair.state(old).canSubmit,false);
  await repair.submit(old,()=>{});
  assert.equal(calls.mock.callCount(),1);
  const sibling=structuredClone(old);
  sibling.review.allocation_id=sibling.review.artwork.allocation_id=2;
  assert.equal(repair.state(sibling).canSubmit,true);
  old.review.artwork={...artwork,request_id:'new',updated_at:'later',state:'Needs help'};
  assert.equal(repair.state(old).canSubmit,true);
  old.review.status='Submitted';
  assert.equal(repair.state(old),null);
});
