"""Fresh, bounded Orders display reads; generation/write workflows are untouched."""
from contextlib import contextmanager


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
        statuses=grid.batch_status([r.get('edition_order_id') for r in rows],
            summary=summary,read_connection=lease)
        return grid.payload_rows(rows,display_rows,statuses,allowed=permitted,
            summary=summary,read_connection=lease)
    operation='orders.page.status_summary' if summary else 'orders.page.review'
    return db._run_read_operation(operation,read)[0]


def resources(rows):
    import supabase_backend as db,psd_directory,auto_editions_runtime as runtime
    from psd_mapping_store import PostgresMappings
    def read(cur):
        @contextmanager
        def lease():
            yield cur.connection
        ids=list(dict.fromkeys(psd_directory.product_id(r) for r in rows if psd_directory.product_id(r)))
        mapping=PostgresMappings(lease).read_products(ids)
        return mapping,runtime.download_links(rows,read_connection=lease)
    return db._run_read_operation('orders.page.files',read)[0]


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
