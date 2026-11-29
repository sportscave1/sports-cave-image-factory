"""Account-authorised, read-only deltas for the Orders history window.

All links and cells use the existing presenter. No Shopify/supplier requests,
artwork downloads, allocation changes or preparation actions run in this feed.
"""
from collections import OrderedDict
from copy import deepcopy
import hashlib,json,re,threading,time
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
import prodigi_preparation as prep

_lock=threading.Lock()
_builders=threading.BoundedSemaphore(2)
_cache=OrderedDict()
_building=set()
_windows=OrderedDict()
_page_rows=OrderedDict()
# A 5,000-order history can contain multiple fulfilment units per order.
MAX_ROWS=50000
# Each validated ASCII identity/revision pair fits within 230 JSON bytes.
MAX_REQUEST_BYTES=MAX_ROWS*230+4096
MAX_AGE=30


def allowed(actor):
    import os_accounts
    return prep.enabled() and os_accounts.is_admin(actor) and os_accounts.can_access_page(actor,'Prodigi')


def key(actor,query):
    return str(actor.get('id') or ''),bool(allowed(actor)),query


def signature(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()


def marker():
    # Reuse the shared short committed-state probe. Completed-state and mapping
    # updates are also picked up by the bounded 30-second snapshot lifetime.
    from orders_wake import version
    return version()


def build(actor,query,*,light=False):
    import order_allocator,orders_page,psd_directory
    from orders_display_reads import download_links
    import orders_prodigi_grid as grid
    source=order_allocator.load_hybrid_orders_snapshot(limit=orders_page.DEFAULT_VISIBLE_ROW_LIMIT,search=query)
    if source is None:raise RuntimeError('Orders are temporarily unavailable.')
    raw=[orders_page._normalise_row(r) for r in source.get('rows',[])]
    if len(raw)>MAX_ROWS:raise ValueError('This result is too large for live updates. Narrow the order search.')
    display=orders_page._display_rows(raw,normalised=True,resources=({}, {}) if light else (psd_directory.page_directory(),download_links(raw)))
    permitted=allowed(actor)
    ids=[r.get('edition_order_id') for r in raw if not light or str(r.get('prodigi','')).lower()!='complete']
    statuses=(grid.batch_status(ids,summary=True) if light else grid.batch_status(ids)) if permitted else {}
    rows=grid.payload_rows(raw,display,statuses,allowed=permitted)
    identities=[r['id'] for r in rows]
    if len(set(identities))!=len(identities):raise ValueError('Order identities need review before live updates.')
    return dict(raw=raw,rows=rows,version=signature([(r['id'],r['revision']) for r in rows]))


def snapshot(actor,query,*,paged=False):
    identity=key(actor,query)+(('paged',) if paged else ());stamp=time.monotonic();current_marker=marker()
    with _lock:
        previous=_cache.get(identity)
        if previous and previous['marker']==current_marker and stamp-previous['at']<MAX_AGE:
            _cache.move_to_end(identity)
            return deepcopy(previous['snapshots'][-1]),False
        if identity in _building:
            if previous:return deepcopy(previous['snapshots'][-1]),True
            raise RuntimeError('Orders updates are loading; retry shortly.')
        _building.add(identity)
    if not _builders.acquire(blocking=False):
        with _lock:_building.discard(identity)
        if previous:return deepcopy(previous['snapshots'][-1]),True
        raise RuntimeError('Orders updates are busy; retry shortly.')
    try:
        fresh=build(actor,query,light=True) if paged else build(actor,query)
        with _lock:
            old=_cache.get(identity) or {};history=list(old.get('snapshots',[]))
            if not history or history[-1]['version']!=fresh['version']:history.append(fresh)
            else:history[-1]=fresh
            _cache[identity]=dict(at=time.monotonic(),marker=current_marker,snapshots=history[-3:])
            _cache.move_to_end(identity)
            while len(_cache)>8:_cache.popitem(last=False)
        return deepcopy(fresh),False
    finally:
        with _lock:_building.discard(identity)
        _builders.release()


def recalled(actor,query,version):
    with _lock:
        page=_windows.get((key(actor,query),version))
        if page is not None:return deepcopy(page)
        entry=_cache.get(key(actor,query)) or {}
        saved=next((s for s in entry.get('snapshots',[]) if s['version']==version),None)
        return deepcopy(saved) if saved is not None else None


def category(row):
    q=row.get('review') or {};state=row.get('state') or {};art=q.get('artwork') or {}
    if q.get('customer_hold'):return 'attention'
    if art.get('active'):return 'progress'
    if art.get('repairable'):return 'attention'
    if q.get('status')=='Submitted':return 'ready'
    if q.get('status')=='Complete' or state.get('tone')=='complete':return 'complete'
    if str((row.get('cells') or {}).get('prodigi','')).lower()=='complete':return 'complete'
    if state.get('tone')=='success':return 'ready'
    if row.get('review') is not None and not q.get('can_restart'):return 'progress'
    return 'attention'


def group_key(row):
    return (row.get('review') or {}).get('order_url') or str((row.get('cells') or {}).get('order') or '').strip() or row['id']


def seed(actor,query,raw,payload):
    """Reuse the initial server read; never send the full history to the iframe."""
    identity=key(actor,query)+('paged',)
    try:current_marker=marker()
    except Exception:current_marker=''
    with _lock:
        old=_cache.get(identity)
        if old and old['marker']==current_marker and time.monotonic()-old['at']<MAX_AGE:return
        saved=dict(raw=raw,rows=payload,version=signature([(r['id'],r['revision']) for r in payload]))
        _cache[identity]=dict(at=time.monotonic(),marker=current_marker,snapshots=[deepcopy(saved)])
        _cache.move_to_end(identity)
        while len(_cache)>8:_cache.popitem(last=False)


def page_window(actor,query,page=0,filter='all',opened='',known=None,*,initial=None):
    if type(page) is not int or not 0<=page<=10000 or filter not in ('all','attention','progress','ready','complete'):
        raise ValueError('Choose a valid Orders page.')
    catalog,delayed=snapshot(actor,query,paged=True)
    import orders_prodigi_grid as grid
    if initial is None and allowed(actor):
        # Global counts need current states, not all the large per-item supplier
        # snapshots. Refresh a small projection while leaving file enrichment to
        # the requested page and its open review only.
        fresh=grid.batch_status([r.get('edition_order_id') for r in catalog['raw'] if str(r.get('prodigi','')).lower()!='complete'],summary=True)
        raw_by_id={grid.row_identity(r):r for r in catalog['raw']}
        for row in catalog['rows']:
            raw_row=raw_by_id[row['id']];saved=fresh.get(str(raw_row.get('edition_order_id')))
            if saved:
                row['review']=grid.review(saved,raw_row,'')
                row['state']=grid.action_state(saved,raw_row.get('prodigi',''))
        catalog['version']=signature([catalog['version'],[(r['id'],category(r),
            (r.get('review') or {}).get('status'),(r.get('review') or {}).get('order_url'),
            (r.get('review') or {}).get('updated_at')) for r in catalog['rows']]])
    counts={kind:0 for kind in ('all','attention','progress','ready','complete')}
    groups={}
    for row in catalog['rows']:
        counts['all']+=1;kind=category(row);counts[kind]+=1
        if filter=='all' or filter==kind:groups.setdefault(group_key(row),[]).append(row)
    ordered=[r for group in groups.values() for r in group]
    page=min(page,max(0,(len(ordered)-1)//50));chosen=ordered[page*50:(page+1)*50]
    listed={r['id'] for r in chosen};by_id={r['id']:r for r in catalog['rows']}
    current=by_id.get(opened)
    if current:
        siblings=[r for r in catalog['rows'] if group_key(r)==group_key(current)]
        chosen=chosen+[r for r in siblings[:100] if r['id'] not in listed]
    chosen_ids={r['id'] for r in chosen}
    raw=[r for r in catalog['raw'] if grid.row_identity(r) in chosen_ids]
    rich_key=(key(actor,query),catalog['version'],page,filter,opened)
    with _lock:
        cached=_page_rows.get(rich_key)
        if cached and time.monotonic()-cached['at']>=MAX_AGE:cached=None
    if initial is not None and all(r['id'] in initial for r in chosen):
        rich=[deepcopy(initial[r['id']]) for r in chosen]
    elif cached:
        rich=deepcopy(cached['rows'])
    else:
        import orders_page,psd_directory
        from orders_display_reads import download_links
        display=orders_page._display_rows(raw,normalised=True,resources=(psd_directory.page_directory(),download_links(raw)))
        statuses=grid.batch_status([r.get('edition_order_id') for r in raw]) if allowed(actor) else {}
        rendered={r['id']:r for r in grid.payload_rows(raw,display,statuses,allowed=allowed(actor))}
        rich=[rendered[r['id']] for r in chosen]
    if not cached:
        with _lock:
            _page_rows[rich_key]=dict(at=time.monotonic(),rows=deepcopy(rich))
            _page_rows.move_to_end(rich_key)
            while len(_page_rows)>24:_page_rows.popitem(last=False)
    for row in rich:
        row['pinned']=row['id'] not in listed
        row['revision']=signature([row['revision'],row['pinned']])
    info=dict(page=page,filter=filter,page_size=50,total=len(ordered),counts=counts,orders=len({group_key(r) for r in catalog['rows']}))
    version=signature([catalog['version'],info,[(r['id'],r['revision']) for r in rich]])
    saved=dict(raw=raw,rows=rich,version=version,paged=True,page_info=info)
    with _lock:
        _windows[(key(actor,query),version)]=saved
        _windows.move_to_end((key(actor,query),version))
        while len(_windows)>24:_windows.popitem(last=False)
    result=delta(saved,known or {})
    result.update(page_info=info,delayed=delayed)
    return result


def delta(saved,known):
    rows=saved['rows'];ids=[r['id'] for r in rows]
    return dict(version=saved['version'],order=ids,
        rows=[r for r in rows if known.get(r['id'])!=r['revision']],
        removed=sorted(set(known)-set(ids)))


async def feed(request):
    from files_upload_api import _request_user
    from product_upload_api import HEADERS,failure
    started=time.perf_counter()
    try:
        actor=await run_in_threadpool(_request_user,request,required_page='Orders')
        raw=bytearray()
        async for block in request.stream():
            raw.extend(block)
            if len(raw)>MAX_REQUEST_BYTES:raise ValueError('Orders update request is too large.')
        body=json.loads(raw)
        if not isinstance(body,dict) or set(body) not in ({'query','known'},{'query','known','page','filter','opened'}):raise ValueError('Choose a saved Orders view.')
        query=body['query'];known=body['known']
        if not isinstance(query,str) or len(query)>200:raise ValueError('Order search is too long.')
        paged='page' in body
        if not isinstance(known,dict) or len(known)>(200 if paged else MAX_ROWS) or any(
            not isinstance(k,str) or not re.fullmatch(r'[A-Za-z0-9:_.-]{1,150}',k) or
            not isinstance(v,str) or not re.fullmatch(r'[a-f0-9]{64}',v) for k,v in known.items()):
            raise ValueError('Orders update identities are invalid.')
        if paged:
            opened=body['opened']
            if not isinstance(opened,str) or (opened and not re.fullmatch(r'[A-Za-z0-9:_.-]{1,150}',opened)):
                raise ValueError('Choose a valid edition to review.')
            result=await run_in_threadpool(page_window,actor,query.strip(),body['page'],body['filter'],opened,known)
            elapsed=(time.perf_counter()-started)*1000
            return JSONResponse(result,headers={**HEADERS,'Server-Timing':f'orders_page;dur={elapsed:.1f}'})
        saved,delayed=await run_in_threadpool(snapshot,actor,query.strip())
        result=delta(saved,known);elapsed=(time.perf_counter()-started)*1000
        if result['rows'] or result['removed'] or delayed or elapsed>1000:
            import logging
            logging.getLogger(__name__).info('ORDERS_FEED rows=%d changed=%d removed=%d delayed=%s duration_ms=%.1f',
                len(saved['rows']),len(result['rows']),len(result['removed']),delayed,elapsed)
        return JSONResponse(dict(**result,delayed=delayed),headers={**HEADERS,'Server-Timing':f'orders_feed;dur={elapsed:.1f}'})
    except Exception as error:
        __import__('logging').getLogger(__name__).warning('ORDERS_FEED deferred kind=%s duration_ms=%s',type(error).__name__,round((time.perf_counter()-started)*1000))
        return failure(error)
