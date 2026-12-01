"""Queue an exact mapped-source replacement for an active allocated order.

This never accepts a stale preparation, changes a mapping or grants approval.
The existing native preparation and technical verification remain mandatory.
"""
import auto_editions as ae
import psd_directory as psd
from auto_editions_cloud import require_access
from auto_editions_reset import locks,queue_updated_source
from product_upload_mapping_hold import held


def selection(cur,allocation_id):
    cur.execute("""SELECT e.shopify_product_gid FROM edition_orders e WHERE e.id=%s
        AND e.status='assigned' AND e.allocation_valid=true AND e.identity_enforced=true
        AND e.invalidated_at IS NULL AND to_jsonb(e)->>'cancelled_at' IS NULL
        AND COALESCE(to_jsonb(e)->>'duplicate_allocation_warning','') IN ('','false')
        AND NOT EXISTS (SELECT 1 FROM app_settings p WHERE p.key='prodigi_prepare:'||e.id::text)
        AND NOT EXISTS (SELECT 1 FROM app_settings f WHERE f.key LIKE 'certificate_frame_unit:%%'
            AND regexp_replace(f.value->>'shopify_order_id','^.*/','')=regexp_replace(to_jsonb(e)->>'shopify_order_id','^.*/','')
            AND regexp_replace(f.value->>'shopify_line_item_id','^.*/','')=regexp_replace(to_jsonb(e)->>'shopify_line_item_id','^.*/',''))""",(allocation_id,))
    unit=cur.fetchone()
    if not unit:return None,None
    pid=unit['shopify_product_gid']
    cur.execute('SELECT * FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,))
    rows=cur.fetchall()
    if len(rows)!=1:return None,None
    mapping=dict(rows[0])
    if held(cur,pid,mapping['dropbox_file_id']):return None,None
    return pid,mapping


def request(connect,allocation_id,actor,*,metadata_reader=None):
    """Recover only intake; an existing supplier preparation requires review."""
    actor_id=require_access(actor,setup=True)
    if type(allocation_id) is not int or allocation_id<=0:raise ValueError('Select one allocated edition.')
    with connect() as conn,conn.cursor() as cur:
        pid,mapping=selection(cur,allocation_id)
    if not mapping:return False
    if metadata_reader is None:
        from auto_editions_runtime import storage
        assets=storage()
        metadata_reader=lambda fid:assets.integration.psd_open_metadata(assets.token,fid,include_preview=False)
    # The external freshness read must not hold catalogue/mapping locks.
    metadata=metadata_reader(mapping['dropbox_file_id'])
    source=ae.source_identity(pid,metadata)
    if source['file_id']!=mapping['dropbox_file_id'] or not psd.approved_file(metadata):return False
    with connect() as conn,conn.cursor() as cur:
        locks(cur)
        current_pid,current_mapping=selection(cur,allocation_id)
        if current_pid!=pid or current_mapping!=mapping:return False
        cur.execute('SELECT shopify_product_gid FROM product_psd_mappings WHERE dropbox_file_id=%s',(source['file_id'],))
        owners=cur.fetchall()
        if len(owners)!=1 or owners[0]['shopify_product_gid']!=pid:return False
        cur.execute('SELECT *,lease_until>now() AS owned FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,))
        row=cur.fetchone();pending=(row or {}).get('replacement') or {}
        if (not row or row['status']!='Cloud Ready' or not row.get('source')
                or row['file_id']!=source['file_id'] or row['source']==source
                or pending.get('manual_required')
                or (row.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed')):
            return False
        if pending.get('stage') in ('Discovering','Queued','Preparing'):
            return pending.get('stage') in ('Queued','Preparing') and pending.get('updated_source')==source
        if row.get('owned'):return False
        # An actual valid order may promote only this previously deferred design.
        # Roll back the priority as well if any existing replacement guard fails.
        cur.execute('SAVEPOINT order_source_recovery')
        cur.execute('UPDATE auto_edition_onboarding SET priority=GREATEST(priority,10) WHERE product_gid=%s',(pid,))
        queued=queue_updated_source(cur,pid,current_mapping,metadata,actor_id)
        if not queued:cur.execute('ROLLBACK TO SAVEPOINT order_source_recovery')
        cur.execute('RELEASE SAVEPOINT order_source_recovery')
        return queued
