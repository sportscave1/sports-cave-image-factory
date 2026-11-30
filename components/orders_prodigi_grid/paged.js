'use strict';
let ordersRequestedWindow=null,ordersPageSerial=0;
function ordersListingRows(rows){return args.feed?.paged?(rows||[]).filter(r=>!r.pinned):core.visible(rows,filter,query);}
function ordersVisibleRows(rows){return args.feed?.paged?ordersListingRows(rows):core.pageRows(core.visible(rows,filter,query),page);}
function ordersCount(id,rows){return args.feed?.paged?(args.page_info?.counts?.[id]||0):core.filtered(rows,id).length;}
function ordersTotal(fallback){return args.feed?.paged?(args.page_info?.total||0):fallback;}
function ordersSummary(rows){return args.feed?.paged?(args.page_info?.orders||0)+' orders · '+(args.page_info?.counts?.all||0)+' units':new Set(rows.filter(r=>!r.detached).map(r=>r.cells?.order)).size+' orders · '+rows.filter(r=>!r.detached).length+' units';}
function ordersRange(fallback){const total=ordersTotal(fallback);return total?(page*SIZE+1)+'–'+Math.min((page+1)*SIZE,total)+' of '+total:'0 orders';}
function ordersRequestPage(next,kind){
  ordersRequestedWindow={page:next,filter:kind,serial:++ordersPageSerial};
  feedRetryAt=0;feedAbort?.abort();
  if(!feedRefreshing)void refreshFeed();
}
function ordersOpen(id){opened=id;render();if(args.feed?.paged)ordersRequestPage(page,filter);}
async function refreshOrdersPage(){
  const context=args.feed;
  if(!context||feedRefreshing||document.hidden||!inView||Date.now()<feedRetryAt)return;
  const wanted=ordersRequestedWindow||{page,filter,serial:ordersPageSerial};
  feedRefreshing=true;const abort=new AbortController();feedAbort=abort;const deadline=setTimeout(()=>abort.abort(),25000);
  try{
    const known=Object.fromEntries((args.rows||[]).filter(r=>r.revision&&!r.detached).slice(0,200).map(r=>[r.id,r.revision]));
    const response=await fetch('/api/orders/feed',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({query:context.query,known,page:wanted.page,filter:wanted.filter,opened}),signal:abort.signal});
    if(!response.ok)throw Error('Orders page is temporarily unavailable.');
    const result=await response.json();
    if(args.feed?.scope!==context.scope||wanted.serial!==ordersPageSerial)return;
    const info=result.page_info;
    if(!info||!Number.isInteger(info.page)||info.page<0||info.page_size!==50||!Number.isInteger(info.total)||info.total<0||info.total>50000||
      !['all','attention','progress','ready','complete'].includes(info.filter)||!Array.isArray(result.order)||result.order.length>150||
      !Array.isArray(result.rows)||!/^[a-f0-9]{64}$/.test(result.version))throw Error('Invalid Orders page.');
    const beforeSelection=Array.from(selected).join();
    const previous=new Map((args.rows||[]).map(r=>[r.id,r]));
    const incoming=new Map((result.rows||[]).map(r=>[r.id,r]));
    const next=result.order.map(id=>{const fresh=incoming.get(id)||previous.get(id);if(!fresh)throw Error('Incomplete Orders page.');return core.preserveReview(previous.get(id),fresh);});
    if(new Set(result.order).size!==result.order.length)throw Error('Ambiguous Orders page.');
    // Allocation arrival replaces a temporary row only for one exact immutable unit.
    const nextSelected=new Set(selected);let nextOpened=opened;
    for(const prior of previous.values()){
      if(!prior.unit_key||result.order.includes(prior.id))continue;
      const before=[...previous.values()].filter(r=>r.unit_key===prior.unit_key),after=next.filter(r=>r.unit_key===prior.unit_key);
      if(before.length===1&&after.length===1&&after[0].id!==prior.id){if(nextSelected.delete(prior.id))nextSelected.add(after[0].id);if(nextOpened===prior.id)nextOpened=after[0].id;}
    }
    const active=previous.get(nextOpened);
    if(active&&!next.some(r=>r.id===nextOpened))next.push({...active,pinned:true,detached:true,review:{...active.review,status:'Outside current results',can_reset:false,can_restart:false,can_merge_restart:false}});
    const anchor=viewportAnchor();selected=nextSelected;opened=nextOpened;args.rows=next;args.page_info=result.page_info;page=result.page_info.page;filter=result.page_info.filter;
    args.order=result.order;feedVersion=result.version;feedDelayed=!!result.delayed;feedFailures=0;feedRetryAt=0;ordersRequestedWindow=null;
    patchLiveListing(new Set(result.rows.map(r=>r.id)),anchor);
    if(beforeSelection!==Array.from(selected).join())selectionChanged();
    else if(!result.delayed&&args.feed.version!==result.version)event('feed',{scope:context.scope,version:result.version});
  }catch{
    if(args.feed?.scope===context.scope&&!document.hidden&&wanted.serial===ordersPageSerial){feedDelayed=true;feedFailures=Math.min(3,feedFailures+1);feedRetryAt=Date.now()+Math.min(30000,5000*2**feedFailures);updateFeedNotice();}
  }finally{
    clearTimeout(deadline);feedRefreshing=false;if(feedAbort===abort)feedAbort=null;
    if(ordersRequestedWindow&&wanted.serial!==ordersPageSerial)setTimeout(()=>void refreshFeed(),0);
  }
}
function ordersExecutionDetails(content,q){
  const execution=q.execution||{},diagnostic=q.diagnostic||{};
  if(!execution.acknowledged&&!diagnostic.code&&!q.retry_at)return;
  const details=node('details'),title=node('summary','Recovery details');details.append(title);
  if(execution.acknowledged){
    details.append(node('small',execution.expired?'Worker connection expired · reconciliation pending':'Browser acknowledged this step','secondary'));
    if(execution.seen_at)details.append(node('small','Last worker contact: '+new Date(execution.seen_at).toLocaleTimeString(),'secondary'));
  }
  if(diagnostic.code)details.append(node('small','Diagnostic: '+diagnostic.code,'secondary'));
  if(q.retry_at)details.append(node('small','Next recovery attempt: '+new Date(q.retry_at).toLocaleTimeString(),'secondary'));
  content.append(details);
}
