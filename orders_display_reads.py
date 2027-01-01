"""Fresh, bounded Orders display reads; generation/write workflows are untouched."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor

# Bounded across all requests. Each job owns its own read-only database lease.
_review_reads = ThreadPoolExecutor(max_workers=4, thread_name_prefix="orders-review")


def download_links(rows):
    import auto_editions_runtime as runtime
    import supabase_backend as db
    if not runtime.enabled():
        return {}

    def read(cur):
        @contextmanager
        def current_lease():
            # Store readers open their own cursors, exclusively on this request's
            # autocommit lease. No extra checkout, preflight or transaction.
            yield cur.connection
        return runtime.download_links(rows or [], read_connection=current_lease)

    return db._run_read_operation('orders.jpg_status', read)[0]


def payload(rows,display_rows,*,permitted,summary):
    import orders_prodigi_grid as grid
    if not permitted:
        return grid.payload_rows(rows,display_rows,{},allowed=False,summary=summary)
    import supabase_backend as db
    def read(cur):
        @contextmanager
        def lease():
            yield cur.connection
        ids = [r.get('edition_order_id') for r in rows]
        flags = None
        if summary and any(str(i).isdigit() for i in ids):
            from inbox_companion import available, FLAG, order_identity
            if available():
                flags = {FLAG+identity: None for r in rows
                         if (identity := order_identity(r.get('shopify_order_id')))}
        statuses=grid.batch_status(ids, summary=summary, read_connection=lease, page_flags=flags)
        return grid.payload_rows(rows,display_rows,statuses,allowed=permitted,
            summary=summary,read_connection=lease,inbox_flags=flags)
    operation='orders.page.status_summary' if summary else 'orders.page.review'
    return db._run_read_operation(operation,read)[0]


def resources(rows, *, executor=None, download_future=None):
    import supabase_backend as db,psd_directory,auto_editions_runtime as runtime
    from psd_mapping_store import PostgresMappings
    def mapping(cur):
        @contextmanager
        def lease():
            yield cur.connection
        ids=list(dict.fromkeys(psd_directory.product_id(r) for r in rows if psd_directory.product_id(r)))
        return PostgresMappings(lease).read_products(ids)
    if executor is not None:
        mapped=executor.submit(lambda:db._run_read_operation('orders.page.files',mapping)[0])
        links=download_future or executor.submit(download_links,rows)
        # Drain both jobs on failure, retaining no work beyond the request.
        try:
            return mapped.result(),links.result()
        finally:
            for job in (mapped,links):
                try:job.result()
                except Exception:pass
    def read(cur):
        @contextmanager
        def lease():
            yield cur.connection
        return mapping(cur),runtime.download_links(rows,read_connection=lease)
    return db._run_read_operation('orders.page.files',read)[0]


def _review_state(row, permitted):
    import supabase_backend as db,orders_prodigi_grid as grid
    if not permitted:
        return {},{}
    def read(cur):
        @contextmanager
        def lease():
            yield cur.connection
        states=grid.batch_status([row.get('edition_order_id')],read_connection=lease)
        from inbox_companion import available,FLAG,order_identity
        flags={}
        identity=order_identity(row.get('shopify_order_id'))
        if available() and identity:
            cur.execute('SELECT key,value FROM app_settings WHERE key=ANY(%s)',([FLAG+identity],))
            flags={r['key']:r['value'] for r in cur.fetchall()}
        return states,flags
    return db._run_read_operation('orders.page.review',read)[0]


def review_group(rows, opened, *, permitted):
    """Build the full open panel with independent bounded reads in parallel."""
    import orders_page,orders_prodigi_grid as grid,logging
    target=review_row(next(row for row in rows if grid.row_identity(row)==opened))
    siblings=[row for row in rows if grid.row_identity(row)!=opened]
    sibling_display=orders_page._display_rows(siblings,normalised=True,include_files=False)
    # The JPG lookup has the longest dependency chain. Start it first so the
    # existing three-lease DB pool cannot put it behind shorter sibling reads.
    download=_review_reads.submit(download_links,[target])
    state=_review_reads.submit(_review_state,target,permitted)
    summary=_review_reads.submit(payload,siblings,sibling_display,
        permitted=permitted,summary=True) if siblings else None
    try:
        resource_error=None
        try:assets=resources([target],executor=_review_reads,download_future=download)
        except Exception as error:resource_error=error
        statuses,flags=state.result()
        rich=summary.result() if summary else []
        if resource_error is None:
            display=orders_page._display_rows([target],normalised=True,resources=assets)
            detail=grid.payload_rows([target],display,statuses,allowed=permitted,inbox_flags=flags)[0]
            detail['details_loaded']=True
        else:
            logging.getLogger(__name__).warning('ORDERS_REVIEW deferred kind=%s',type(resource_error).__name__)
            display=orders_page._display_rows([target],normalised=True,include_files=False)
            detail=grid.payload_rows([target],display,statuses,allowed=permitted,summary=True,inbox_flags=flags)[0]
            detail['details_error']='Review details are temporarily unavailable. Retry.'
        by_id={row['id']:row for row in rich+[detail]}
        return [by_id[grid.row_identity(row)] for row in rows]
    finally:
        for job in (download,state,summary):
            if job is not None:
                try:job.result()
                except Exception:pass


def frame_rows(rows,*,order_ids,unit_ids):
    import supabase_backend as db,certificate_frame_fulfilment as frames
    def read(cur):
        @contextmanager
        def lease():
            yield cur.connection
        return frames.merge_rows(rows,lease,order_ids=order_ids,unit_ids=unit_ids,display_only=True)
    return db._run_read_operation('orders.page.frames',read)[0]


def review_row(row):
    """Resolve issued-certificate links only for an opened frame review."""
    if row.get('source_kind')!='framed_certificate':
        return row
    import supabase_backend as db,certificate_frame_fulfilment as frames,orders_page
    def read(cur):
        @contextmanager
        def lease():
            yield cur.connection
        current=frames.merge_rows([],lease,order_ids=[row['shopify_order_id']],
            unit_ids=[row['edition_order_id']],display_only=False)
        if len(current)!=1:
            raise ValueError('The paid certificate identity changed. Refresh the listing.')
        return orders_page._normalise_row(current[0])
    return db._run_read_operation('orders.page.frame_review',read)[0]
