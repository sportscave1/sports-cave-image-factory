'use strict';
let ordersRequestedWindow=null,ordersPageSerial=0;
let ordersCounts=null,ordersCountsAt=0,ordersCountsScope='',ordersCountsBusy=false;
let ordersCountsAbort=null,ordersActiveRequest=null,ordersPrefetch=null,ordersPrefetchTimer=null;
let ordersPages=null,ordersCacheEpoch=0,ordersOptimistic=false,ordersPageExpired=false;
function ordersCache(){return ordersPages||(ordersPages=new OrdersPageCache());}
function ordersCacheScope(){return JSON.stringify([args.feed?.scope,args.feed?.query]);}
function ordersCancelPrefetch(){clearTimeout(ordersPrefetchTimer);ordersPrefetchTimer=null;ordersPrefetch?.abort.abort();ordersPrefetch=null;}
function ordersInvalidatePages(){ordersCacheEpoch++;ordersPages?.clear();ordersCancelPrefetch();}
function ordersPause(){
  ordersCancelPrefetch();ordersCountsAbort?.abort();ordersCountsAbort=null;ordersCountsBusy=false;
  ordersActiveRequest=null;feedAbort?.abort();feedAbort=null;feedRefreshing=false;
  ordersPageSerial++;if(ordersRequestedWindow)ordersRequestedWindow.serial=ordersPageSerial;
}
function ordersResetScope(){
  ordersPause();ordersInvalidatePages();ordersOptimistic=false;ordersPageExpired=false;ordersRequestedWindow=null;
  ordersCounts=null;ordersCountsAt=0;ordersCountsScope='';
}
function ordersCurrentCounts(){return ordersCountsScope===args.feed?.scope?ordersCounts:null;}
function ordersListingRows(rows){return args.feed?.paged?(rows||[]).filter(r=>!r.pinned):core.visible(rows,filter,query);}
function ordersVisibleRows(rows){return args.feed?.paged?ordersListingRows(rows):core.pageRows(core.visible(rows,filter,query),page);}
function ordersCount(id,rows){return args.feed?.paged?(args.page_info?.counts?.[id]??ordersCurrentCounts()?.counts?.[id]??'…'):core.filtered(rows,id).length;}
function ordersTotal(fallback){return args.feed?.paged?(args.page_info?.total||0):fallback;}
function ordersSummary(rows){return args.feed?.paged?(ordersCurrentCounts()?ordersCurrentCounts().orders+' orders · '+ordersCurrentCounts().counts.all+' units':ordersListingRows(rows).length+' units on this page'):new Set(rows.filter(r=>!r.detached).map(r=>r.cells?.order)).size+' orders · '+rows.filter(r=>!r.detached).length+' units';}
function ordersCanNext(fallback){return args.feed?.paged&&typeof args.page_info?.has_next==='boolean'?args.page_info.has_next:(page+1)*SIZE<ordersTotal(fallback);}
function ordersRange(fallback){const shown=ordersListingRows(args.rows||[]).length,total=args.page_info?.total??ordersCurrentCounts()?.counts?.[filter];return args.feed?.paged?(shown?(page*SIZE+1)+'–'+(page*SIZE+shown)+(Number.isInteger(total)?' of '+total:''):'0 units'):(fallback?(page*SIZE+1)+'–'+Math.min((page+1)*SIZE,fallback)+' of '+fallback:'0 orders');}
async function ordersEnsureCounts(){
  const context=args.feed;if(!context?.paged)return;
  if(ordersCountsScope!==context.scope){ordersCountsScope=context.scope;ordersCounts=null;ordersCountsAt=0;}
  if(ordersCountsBusy||ordersRequestedWindow||feedRefreshing||document.hidden||!inView||Date.now()-ordersCountsAt<30000)return;
  ordersCountsBusy=true;const abort=new AbortController();ordersCountsAbort=abort;const deadline=setTimeout(()=>abort.abort(),8000);
  try{
    const response=await fetch('/api/orders/counts',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({query:context.query}),signal:abort.signal});
    if(!response.ok)throw Error('Counts unavailable');
    const result=await response.json();
    if(args.feed?.scope!==context.scope||ordersCountsAbort!==abort||abort.signal.aborted)return;
    if(!Number.isSafeInteger(result.orders)||result.orders<0||!['all','attention','progress','ready','complete'].every(k=>Number.isSafeInteger(result.counts?.[k])&&result.counts[k]>=0))throw Error('Invalid counts');
    ordersCounts=result;ordersCountsAt=Date.now();patchLiveListing(new Set(),viewportAnchor());
  }catch{if(ordersCountsAbort===abort)ordersCountsAt=Date.now()-20000;}finally{clearTimeout(deadline);if(ordersCountsAbort===abort){ordersCountsBusy=false;ordersCountsAbort=null;}}
}
function ordersRequestPage(next,kind,force=false,restart=false,reviewOnly=false){
  if(!force&&ordersRequestedWindow?.page===next&&ordersRequestedWindow.filter===kind&&ordersRequestedWindow.opened===opened&&feedRefreshing)return;
  const changed=kind!==filter,purpose=reviewOnly?'review':restart?'refresh':changed?'filter':next>page?'next':next<page?'previous':'refresh';
  const cursor=restart||changed?null:next>page?args.page_info?.next_cursor:next<page?args.page_info?.previous_cursor:args.page_info?.cursor;
  ordersPause();if(changed)ordersInvalidatePages();
  ordersRequestedWindow={page:next,filter:kind,cursor,purpose,opened,serial:++ordersPageSerial};
  const cached=purpose==='next'||purpose==='previous'?ordersCache().get(ordersCacheScope(),kind,next):null;
  if(cached){ordersOptimistic=true;ordersApplyPage(cached,true);}
  for(const id of ['orders-prev-page','orders-next-page']){const b=document.getElementById?.(id);if(b)b.disabled=true;}
  feedDelayed=false;ordersPageExpired=false;updateFeedNotice();
  feedRetryAt=0;
  if(!feedRefreshing)void refreshFeed();
}
function ordersOpen(id){opened=id;if(args.feed?.paged)ordersRequestPage(page,filter,false,false,true);render();}
function ordersEnsureDetails(){
  if(!args.feed?.paged||!opened||feedRefreshing||ordersRequestedWindow)return;
  const row=(args.rows||[]).find(r=>r.id===opened);
  if(row?.details_loaded===false&&!row.details_error)ordersRequestPage(page,filter,false,false,true);
}
function ordersValidatePage(result,wanted,previous){
    const info=result.page_info;
    if(!info||!Number.isInteger(info.page)||info.page<0||info.page_size!==50||(info.total!==null&&(!Number.isInteger(info.total)||info.total<0))||
      !['all','attention','progress','ready','complete'].includes(info.filter)||!Array.isArray(result.order)||result.order.length>150||
      !Array.isArray(result.rows)||!/^[a-f0-9]{64}$/.test(result.version))throw Error('Invalid Orders page.');
    if(info.page!==wanted.page||info.filter!==wanted.filter)throw Error('Unexpected Orders page.');
    if(new Set(result.order).size!==result.order.length)throw Error('Ambiguous Orders page.');
    if(result.rows.some(r=>!r||typeof r.id!=='string'||!result.order.includes(r.id)||!/^[a-f0-9]{64}$/.test(r.revision))||new Set(result.rows.map(r=>r.id)).size!==result.rows.length)throw Error('Invalid Orders row.');
    const incoming=new Map((result.rows||[]).map(r=>[r.id,r]));
    return {...result,rows:result.order.map(id=>{const fresh=incoming.get(id)||previous.get(id);if(!fresh)throw Error('Incomplete Orders page.');return fresh;})};
}
function ordersApplyPage(result,cached=false){
    const beforeSelection=Array.from(selected).join(),previous=new Map((args.rows||[]).map(r=>[r.id,r]));
    const next=result.rows.map(fresh=>cached?fresh:core.preserveReview(previous.get(fresh.id),fresh));
    // Allocation arrival replaces a temporary row only for one exact immutable unit.
    const nextSelected=new Set(selected);let nextOpened=opened;
    for(const prior of previous.values()){
      if(cached||!prior.unit_key||result.order.includes(prior.id))continue;
      const before=[...previous.values()].filter(r=>r.unit_key===prior.unit_key),after=next.filter(r=>r.unit_key===prior.unit_key);
      if(before.length===1&&after.length===1&&after[0].id!==prior.id){if(nextSelected.delete(prior.id))nextSelected.add(after[0].id);if(nextOpened===prior.id)nextOpened=after[0].id;}
    }
    const active=previous.get(nextOpened);
    if(active&&!next.some(r=>r.id===nextOpened))next.push({...active,...(cached?{details_loaded:false}:{}),pinned:true,detached:true,review:{...active.review,status:'Outside current results',can_reset:false,can_restart:false,can_merge_restart:false}});
    const moved=page!==result.page_info.page||filter!==result.page_info.filter,anchor=moved?{scroll:0,focus:viewportAnchor()?.focus}:viewportAnchor();
    selected=nextSelected;opened=nextOpened;args.rows=next;args.page_info=result.page_info;page=result.page_info.page;filter=result.page_info.filter;
    args.order=result.order;
    if(!cached){feedVersion=result.version;feedDelayed=!!result.delayed;feedFailures=0;feedRetryAt=0;ordersRequestedWindow=null;ordersOptimistic=false;}
    const changed=new Set(next.filter(row=>JSON.stringify(previous.get(row.id))!==JSON.stringify(row)).map(row=>row.id));
    patchLiveListing(changed,anchor);
    if(cached)return;
    if(beforeSelection!==Array.from(selected).join()||typeof pendingSelection!=='undefined'&&pendingSelection)selectionChanged();
    else if(!result.delayed&&args.feed.version!==result.version)event('feed',{scope:args.feed.scope,version:result.version});
}
async function ordersFetchPage(context,wanted,known,review,abort){
  const response=await fetch('/api/orders/feed',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({query:context.query,known,page:wanted.page,filter:wanted.filter,opened:review,cursor:wanted.cursor??null,purpose:wanted.purpose??'refresh'}),signal:abort.signal});
  if(!response.ok){
    let code='';try{code=(await response.json()).code;}catch{}
    throw Object.assign(Error('Orders page is temporarily unavailable.'),{code});
  }
  return response.json();
}
function ordersSchedulePrefetch(){
  if(!args.feed?.paged||opened||ordersRequestedWindow||feedRefreshing||ordersPrefetch||document.hidden||!inView||!args.page_info?.has_next||!args.page_info.next_cursor)return;
  if(typeof navigator!=='undefined'&&(navigator.connection?.saveData||['slow-2g','2g'].includes(navigator.connection?.effectiveType)))return;
  if(ordersCache().get(ordersCacheScope(),filter,page+1))return;
  clearTimeout(ordersPrefetchTimer);ordersPrefetchTimer=setTimeout(()=>{ordersPrefetchTimer=null;void ordersPrefetchNext();},350);
}
async function ordersPrefetchNext(){
  if(opened||feedRefreshing||ordersRequestedWindow||ordersPrefetch||document.hidden||!inView||!args.page_info?.has_next)return;
  const context=args.feed,epoch=ordersCacheEpoch,cacheScope=ordersCacheScope(),abort=new AbortController();
  const wanted={page:page+1,filter,cursor:args.page_info.next_cursor,purpose:'next'};
  if(!wanted.cursor||ordersCache().get(cacheScope,filter,wanted.page))return;
  const request={abort};ordersPrefetch=request;const deadline=setTimeout(()=>abort.abort(),8000);
  try{
    const result=ordersValidatePage(await ordersFetchPage(context,wanted,{},'',abort),wanted,new Map());
    if(ordersPrefetch!==request||abort.signal.aborted||epoch!==ordersCacheEpoch||cacheScope!==ordersCacheScope())return;
    ordersCache().put(cacheScope,result);
  }catch{/* Speculation must never replace the current table or its error state. */}
  finally{clearTimeout(deadline);if(ordersPrefetch===request)ordersPrefetch=null;}
}
function ordersSeedPage(){
  if(!args.feed?.paged||ordersOptimistic||!args.page_info)return;
  ordersCache().put(ordersCacheScope(),{page_info:args.page_info,version:feedVersion||args.feed.version,order:(args.rows||[]).map(r=>r.id),rows:args.rows||[]});
  ordersSchedulePrefetch();
}
async function refreshOrdersPage(){
  const context=args.feed;
  if(!context||feedRefreshing||ordersPageExpired||document.hidden||!inView||Date.now()<feedRetryAt||ordersPrefetch&&!ordersRequestedWindow)return;
  const wanted=ordersRequestedWindow||{page,filter,cursor:page===0?null:args.page_info?.cursor,purpose:'refresh',serial:ordersPageSerial};
  const review=opened,previous=new Map((args.rows||[]).map(r=>[r.id,r]));
  const request={};ordersActiveRequest=request;feedRefreshing=true;const abort=new AbortController();feedAbort=abort;const deadline=setTimeout(()=>abort.abort(),8000);
  try{
    // Navigation always obtains a complete fresh window, including after an
    // optimistic cache hit. Delta polling remains bounded to visible rows.
    const known=ordersRequestedWindow&&wanted.purpose!=='review'?{}:Object.fromEntries((args.rows||[]).filter(r=>r.revision&&!r.detached).slice(0,200).map(r=>[r.id,r.revision]));
    const result=await ordersFetchPage(context,wanted,known,review,abort);
    if(ordersActiveRequest!==request||abort.signal.aborted||args.feed?.scope!==context.scope||wanted.serial!==ordersPageSerial||opened!==review)return;
    const complete=ordersValidatePage(result,wanted,previous);
    if(!ordersOptimistic&&page===wanted.page&&filter===wanted.filter&&(feedVersion||context.version)&& (feedVersion||context.version)!==result.version)ordersInvalidatePages();
    ordersCache().put(ordersCacheScope(),complete);ordersApplyPage(complete);
  }catch(error){
    if(ordersActiveRequest===request&&args.feed?.scope===context.scope&&!document.hidden&&wanted.serial===ordersPageSerial){
      feedDelayed=true;ordersPageExpired=error.code==='orders_cursor_expired';if(ordersPageExpired)ordersInvalidatePages();
      feedFailures=Math.min(5,feedFailures+1);feedRetryAt=Date.now()+Math.min(30000,1000*2**(feedFailures-1));updateFeedNotice();
    }
  }finally{
    clearTimeout(deadline);
    if(ordersActiveRequest===request){
      ordersActiveRequest=null;feedRefreshing=false;if(feedAbort===abort)feedAbort=null;
      const prev=document.getElementById?.('orders-prev-page'),next=document.getElementById?.('orders-next-page');
      if(prev)prev.disabled=page===0;if(next)next.disabled=!ordersCanNext((args.rows||[]).length);
      void ordersEnsureCounts();if(!feedDelayed)ordersSchedulePrefetch();
    }
  }
}
function ordersRetry(){if(ordersPageExpired){ordersInvalidatePages();ordersRequestPage(0,filter,true,true);return;}feedRetryAt=0;feedDelayed=false;updateFeedNotice();void refreshFeed();}
function ordersAfterAction(){ordersInvalidatePages();if(args.feed?.paged){ordersRequestPage(page,filter,true);return;}void refreshProgress();}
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
