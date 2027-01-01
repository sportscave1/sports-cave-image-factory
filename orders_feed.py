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
from concurrent.futures import Future

_lock=threading.Lock()
_builders=threading.BoundedSemaphore(2)
_page_builders=threading.BoundedSemaphore(2)
# A click must not be rejected by speculative/polling listing reads. The DB
# pool remains unchanged; bounded reviews may proceed independently.
_review_builders=threading.BoundedSemaphore(2)
_review_lock=threading.Lock()
_review_pending={}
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
    return str(actor.get('id') or ''),actor.get('session_version'),bool(allowed(actor)),query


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
    # Compatibility for older non-paged clients. The page/Next path below never
    # calls this full-history builder.
    source=order_allocator.load_hybrid_orders_snapshot(limit=5000,search=query)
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
    if q.get('status') in ('Refunded','Cancelled') or str((row.get('cells') or {}).get('prodigi','')) in ('Refunded','Cancelled'):
        return 'complete'
    if q.get('customer_hold'):return 'attention'
    if art.get('active'):return 'progress'
    if art.get('repairable'):return 'attention'
    if q.get('has_error') or q.get('supplier_status') in ('cancelled','failed'):return 'attention'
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


class OrdersBusy(RuntimeError):
    """Reject excess listing reads promptly instead of queuing abandoned work."""


def page_window(*args, **kwargs):
    purpose = kwargs.get('purpose')
    if purpose not in ('initial','review'):
        if not _page_builders.acquire(blocking=False):
            raise OrdersBusy('Orders are busy. Retry shortly.')
        try:return _read_page_window(*args, **kwargs)
        finally:_page_builders.release()
    # Share only identical reads that are currently running. This is never a
    # status/permission cache: authentication precedes admission, the full actor
    # and request are in the key, and completed/failed work is removed at once.
    builders = _review_builders if purpose == 'review' else _page_builders
    identity=signature([args,kwargs])
    with _review_lock:
        future=_review_pending.get(identity)
        leader=future is None
        if leader:
            if not builders.acquire(blocking=False):
                raise OrdersBusy('Orders are busy. Retry shortly.')
            future=Future();_review_pending[identity]=future
    if not leader:return deepcopy(future.result())
    try:
        result=_read_page_window(*args, **kwargs)
        future.set_result(deepcopy(result))
        return result
    except BaseException as error:
        future.set_exception(error)
        raise
    finally:
        with _review_lock:_review_pending.pop(identity,None)
        builders.release()



def _review_base(actor, query, page, kind, cursor, opened):
    """Reuse only the listing; always reread the open supplier group's source."""
    import orders_listing as listing, orders_prodigi_grid as grid
    import order_allocator, orders_page, orders_display_reads
    listing.decode_cursor(cursor, listing.scope(actor, query, kind))
    owner = key(actor, query)
    with _lock:
        saved = next((deepcopy(value) for (identity, _), value in reversed(_windows.items())
            if identity == owner and value.get('page_info', {}).get('cursor') == cursor
            and value['page_info'].get('page') == page and value['page_info'].get('filter') == kind
            and any(grid.row_identity(row) == opened for row in value['raw'])), None)
    if saved is None:
        return None
    target = next(row for row in saved['raw'] if grid.row_identity(row) == opened)
    if not target.get('edition_order_id'):
        return None
    keys = listing.review_keys(actor, query, str(target['edition_order_id']),
        order_id=str(target.get('shopify_order_id') or ''))
    ids = list(dict.fromkeys(k['order_id'] for k in keys))
    if not ids:
        raise ValueError('This edition changed. Refresh the Orders listing.')
    source = order_allocator.load_hybrid_orders_snapshot(limit=len(ids), order_ids=ids, unit_keys=keys)
    if source is None:
        raise RuntimeError('Review details are temporarily unavailable.')
    fresh = [orders_page._normalise_row(row) for row in source.get('rows', [])]
    if not any(grid.row_identity(row) == opened for row in fresh):
        raise ValueError('This edition changed. Refresh the Orders listing.')
    payload = orders_display_reads.review_group(fresh, opened, permitted=allowed(actor))
    # Keep table membership stable. New sibling units are review-only pins until
    # the normal listing poll rechecks its filter and cursor.
    listed = {row['id'] for row in saved['rows'] if not row.get('pinned')}
    raw = {grid.row_identity(row): row for row in saved['raw'] if grid.row_identity(row) in listed}
    rich = {row['id']: row for row in saved['rows'] if row['id'] in listed}
    raw.update((grid.row_identity(row), row) for row in fresh)
    rich.update((row['id'], row) for row in payload)
    return list(raw.values()), list(rich.values()), saved['page_info'], listed, ids, set(row['id'] for row in payload)


def _read_page_window(actor, query, page=0, filter='all', opened='', known=None, *,
                cursor=None, purpose='refresh', initial=None):
    """Seek in the database, then enrich only this window and its open review."""
    import orders_listing as listing
    import order_allocator, orders_page, orders_prodigi_grid as grid, orders_display_reads
    if type(page) is not int or not 0 <= page <= 10000 or filter not in listing.KINDS:
        raise ValueError('Choose a valid Orders page.')
    started = time.perf_counter()
    base = _review_base(actor, query, page, filter, cursor, opened) if purpose == 'review' and opened else None
    refreshed_ids = None
    if base is not None:
        raw, rich, info, listed, order_ids, refreshed_ids = base
        selected_at = started
        hydrated_at = summary_at = time.perf_counter()
        selected = {'diagnostic': {'duration_ms': 0}}
    else:
        selected = listing.select_page(actor, query, filter, cursor, feed=True)
        selected_at=time.perf_counter()
        info = selected['page_info']
        if info['page'] != page:
            raise listing.CursorExpired('This Orders page expired. Refresh the listing.')
        keys = selected['keys']
        identity = lambda r: (str(r.get('shopify_order_id') or '').rsplit('/',1)[-1],
                              str(r.get('shopify_line_item_id') or '').rsplit('/',1)[-1],
                              int(r.get('allocation_index') or 1))
        requested = [(str(k['order_id']).rsplit('/',1)[-1],str(k['line_id']).rsplit('/',1)[-1],int(k['unit_index'])) for k in keys]
        order_ids = list(dict.fromkeys(k['order_id'] for k in keys))
        review_keys = []
        # A review outside this page stays bound to its exact account/query window.
        # Include its original order so the presenter rechecks current source truth.
        pin = None
        if opened:
            with _lock:
                for (owner, _), saved in reversed(_windows.items()):
                    if owner != key(actor,query):
                        continue
                    pin = next((r for r in saved['raw'] if grid.row_identity(r)==opened),None)
                    if pin:
                        break
            if pin:
                review_keys = listing.review_keys(actor,query,str(pin.get('edition_order_id') or ''))
                order_ids = list(dict.fromkeys(order_ids+[k['order_id'] for k in review_keys]))
        permitted = allowed(actor)
        pending = orders_display_reads.start_summary(keys, permitted) if not opened else None
        try:
            source = order_allocator.load_hybrid_orders_snapshot(limit=max(1,len(order_ids)),
                order_ids=order_ids,unit_keys=keys+review_keys,
                page_schema=selected.get('schema')) if order_ids else {'rows': []}
        except BaseException:
            if pending is not None:
                pending.cancel()
            raise
        if source is None:
            raise RuntimeError('Orders are temporarily unavailable.')
        raw_by_key = {identity(r):orders_page._normalise_row(r) for r in source.get('rows',[])}
        if any(k not in raw_by_key for k in requested):
            raise ValueError('Orders changed while loading this page. Refresh the listing.')
        raw = [raw_by_key[k] for k in requested]
        listed = {grid.row_identity(r) for r in raw}
        if pin:
            # Rehydrate the open order, including its immutable sibling units. No
            # previously cached action or status authorises a write.
            sibling_keys = {(str(k['order_id']).rsplit('/',1)[-1],str(k['line_id']).rsplit('/',1)[-1],int(k['unit_index'])) for k in review_keys}
            raw.extend(r for k,r in raw_by_key.items() if k in sibling_keys and grid.row_identity(r) not in listed)
        hydrated_at=time.perf_counter()
        display = orders_page._display_rows(raw,normalised=True,include_files=False) if raw else []
        rich = orders_display_reads.payload(raw,display,permitted=permitted,summary=True,pending=pending) if raw else []
        summary_at=time.perf_counter()
    if opened and base is None:
        target=next((r for r in raw if grid.row_identity(r)==opened),None)
        if target:
            try:
                target=orders_display_reads.review_row(target)
                resources=orders_display_reads.resources([target])
                detail_display=orders_page._display_rows([target],normalised=True,resources=resources)
                detail=orders_display_reads.payload([target],detail_display,permitted=allowed(actor),summary=False)[0]
                detail['details_loaded']=True
                rich=[detail if row['id']==opened else row for row in rich]
            except Exception as error:
                __import__('logging').getLogger(__name__).warning('ORDERS_REVIEW deferred kind=%s',type(error).__name__)
                for row in rich:
                    if row['id']==opened:
                        row['details_error']='Review details are temporarily unavailable. Retry.'
    if len({r['id'] for r in rich}) != len(rich):
        raise ValueError('Order identities need review before this page can load.')
    for row in rich:
        row['pinned'] = row['id'] not in listed
        if refreshed_ids is None or row['id'] in refreshed_ids:
            row['revision'] = signature([row['revision'],row['pinned']])
    stable_info = {k:v for k,v in info.items() if 'cursor' not in k}
    version = signature([stable_info,[(r['id'],r['revision']) for r in rich]])
    saved = dict(raw=raw,rows=rich,version=version,paged=True,page_info=info)
    with _lock:
        _windows[(key(actor,query),version)] = saved
        _windows.move_to_end((key(actor,query),version))
        while len(_windows)>24:
            _windows.popitem(last=False)
    elapsed = (time.perf_counter()-started)*1000
    result = delta(saved,known or {})
    result.update(page_info=info,delayed=False,timing=dict(total_ms=round(elapsed,1),
        index_ms=selected['diagnostic'].get('duration_ms',0),
        hydrate_ms=round((hydrated_at-selected_at)*1000,1),
        summary_ms=round((summary_at-hydrated_at)*1000,1),
        review_ms=round((time.perf_counter()-summary_at)*1000,1)))
    timings=result['timing']
    __import__('logging').getLogger(__name__).info(
        'ORDERS_PAGE purpose=%s page=%d filter=%s units=%d orders=%d changed=%d pinned=%d review_errors=%d '
        'index_ms=%.1f hydrate_ms=%.1f summary_ms=%.1f review_ms=%.1f duration_ms=%.1f',
        purpose,page,filter,len(listed),len(order_ids),len(result['rows']),len(rich)-len(listed),
        sum(bool(r.get('details_error')) for r in rich),timings['index_ms'],timings['hydrate_ms'],
        timings['summary_ms'],timings['review_ms'],elapsed)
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
        if not isinstance(body,dict) or set(body) not in ({'query','known'},{'query','known','page','filter','opened'},
            {'query','known','page','filter','opened','cursor','purpose'}):raise ValueError('Choose a saved Orders view.')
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
            purpose=body.get('purpose','refresh')
            if purpose not in ('initial','next','previous','filter','refresh','review'):
                raise ValueError('Choose a valid Orders request.')
            result=await run_in_threadpool(page_window,actor,query.strip(),body['page'],body['filter'],opened,known,
                cursor=body.get('cursor'),purpose=purpose)
            response=JSONResponse(result,headers=HEADERS)
            elapsed=(time.perf_counter()-started)*1000
            response.headers['Server-Timing']=f'orders_page;dur={elapsed:.1f}, '+', '.join(
                f'orders_{stage};dur={result["timing"][stage+"_ms"]:.1f}'
                for stage in ('index','hydrate','summary','review'))
            __import__('logging').getLogger(__name__).info(
                'ORDERS_HTTP status=200 purpose=%s page=%d filter=%s review=%d changed=%d bytes=%d duration_ms=%.1f',
                purpose,body['page'],body['filter'],bool(body['opened']),len(result['rows']),len(response.body),elapsed)
            return response
        saved,delayed=await run_in_threadpool(snapshot,actor,query.strip())
        result=delta(saved,known);elapsed=(time.perf_counter()-started)*1000
        if result['rows'] or result['removed'] or delayed or elapsed>1000:
            import logging
            logging.getLogger(__name__).info('ORDERS_FEED rows=%d changed=%d removed=%d delayed=%s duration_ms=%.1f',
                len(saved['rows']),len(result['rows']),len(result['removed']),delayed,elapsed)
        return JSONResponse(dict(**result,delayed=delayed),headers={**HEADERS,'Server-Timing':f'orders_feed;dur={elapsed:.1f}'})
    except Exception as error:
        from orders_listing import CursorExpired
        if isinstance(error,(CursorExpired,OrdersBusy)):
            code='orders_cursor_expired' if isinstance(error,CursorExpired) else 'orders_busy'
            status=409 if isinstance(error,CursorExpired) else 503
            __import__('logging').getLogger(__name__).warning(
                'ORDERS_HTTP status=%d code=%s duration_ms=%.1f',status,code,(time.perf_counter()-started)*1000)
            return JSONResponse(dict(error=str(error),code=code),status_code=status,
                headers={**HEADERS,**({'Retry-After':'1'} if status==503 else {})})
        __import__('logging').getLogger(__name__).warning('ORDERS_FEED deferred kind=%s duration_ms=%s',type(error).__name__,round((time.perf_counter()-started)*1000))
        return failure(error)


async def page_counts(request):
    """Independent aggregate request; never hydrate order/QA/file records."""
    from files_upload_api import _request_user
    from product_upload_api import HEADERS, failure
    import orders_listing
    started = time.perf_counter()
    try:
        actor = await run_in_threadpool(_request_user,request,required_page='Orders')
        raw = bytearray()
        async for block in request.stream():
            raw.extend(block)
            if len(raw)>4096:
                raise ValueError('Orders count request is too large.')
        body = json.loads(raw)
        if not isinstance(body,dict) or set(body)!={'query'} or not isinstance(body['query'],str) or len(body['query'])>200:
            raise ValueError('Choose a saved Orders view.')
        result = await run_in_threadpool(orders_listing.counts,actor,body['query'].strip())
        elapsed = (time.perf_counter()-started)*1000
        __import__('logging').getLogger(__name__).info('ORDERS_COUNTS duration_ms=%.1f',elapsed)
        return JSONResponse(result,headers={**HEADERS,'Server-Timing':f'orders_counts;dur={elapsed:.1f}'})
    except Exception as error:
        __import__('logging').getLogger(__name__).warning('ORDERS_COUNTS deferred kind=%s duration_ms=%.1f',
            type(error).__name__,(time.perf_counter()-started)*1000)
        return failure(error)
