"""Complete manual remapping reset, plus recovery for earlier pending redos.

Legacy replacement recovery stays intact for already accepted work. Complete
reset unlinks active associations while retaining audit, preparations and assets.
"""
import json
import uuid

import auto_editions as ae
import psd_directory as psd
from psd_mapping_store import PostgresMappings,_record
from auto_editions_onboarding_store import Queue

BUSY=('Discovering','Queued','Preparing')
UNIMPORTED_PACKET_FAILURE='Prepared package retained; upload/checkpoint failed: Retained package generation or checksum changed.'


def locks(cur):
    # V15 discovery/registration order. Never lock the queue before mappings.
    cur.execute('LOCK TABLE edition_products IN SHARE ROW EXCLUSIVE MODE')
    cur.execute('LOCK TABLE product_psd_mappings IN SHARE ROW EXCLUSIVE MODE')


def snapshot(row):
    return {k:row.get(k) for k in ('file_id','source','edition_total','status','preparation_hash')}


def save(cur,pid,pending):
    cur.execute('UPDATE auto_edition_onboarding SET replacement=%s::jsonb WHERE product_gid=%s',
                (json.dumps(pending,default=str),pid))


def repair_candidate(cur,pid,pending):
    """Reuse an unchanged approved mapping for a source-pinned export repair.

    Display titles need not equal the original filename. This never grants a
    new association: the mapping, retained generation and exact source must
    still be the ones accepted by the repair service.
    """
    source=pending.get('updated_source') or pending.get('expected_source')
    if not source:
        from auto_editions_discovery import Discovery
        return Discovery.candidate(cur,pid,rematch=True)
    cur.execute('SELECT * FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,))
    mapping=cur.fetchone()
    cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s',(pid,))
    row=cur.fetchone()
    same_mapping=json.dumps(_record(mapping) if mapping else None,sort_keys=True,default=str)==json.dumps(pending.get('mapping_before'),sort_keys=True,default=str)
    if (not mapping or not same_mapping
            or mapping['dropbox_file_id']!=source.get('file_id')
            or not row or snapshot(row)!=pending.get('previous')
            or (not pending.get('updated_source') and row.get('source')!=source)):
        return None,'Needs mapping review','Pinned repair mapping or retained design changed.'
    cur.execute('SELECT shopify_product_gid FROM product_psd_mappings WHERE dropbox_file_id=%s',(source['file_id'],))
    owners=cur.fetchall()
    if len(owners)!=1 or owners[0]['shopify_product_gid']!=pid:
        return None,'Needs mapping review','Pinned repair source ownership is ambiguous.'
    cur.execute('SELECT metadata FROM auto_edition_source_inventory WHERE file_id=%s',(source['file_id'],))
    found=cur.fetchone();meta=(found or {}).get('metadata')
    if not meta or not psd.approved_file(meta) or ae.source_identity(pid,meta)!=source:
        return None,'Needs mapping review','Pinned repair source identity or approved location changed.'
    return meta,'Mapped',''


def queue_updated_source(cur,pid,mapping,metadata,actor):
    """Retain the active generation while preparing one exact revised original."""
    source=ae.source_identity(pid,metadata)
    cur.execute('SELECT *,lease_until>now() AS owned FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,))
    row=cur.fetchone();pending=(row or {}).get('replacement') or {}
    if (not row or not row.get('source') or row['source']==source
            or row['file_id']!=source['file_id'] or row['priority']<=0
            or row['status']=='Preparing' or row.get('owned')
            or pending.get('stage') in BUSY or pending.get('manual_required')
            or (row.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed')
            or pending.get('source')==source):
        return False
    replacement=dict(id=str(uuid.uuid4()),actor=actor,stage='Queued',attempts=0,reason='',
        previous=snapshot(row),mapping_before=_record(mapping),updated_source=source,
        source=source,file_id=source['file_id'])
    chosen,_,_=repair_candidate(cur,pid,replacement)
    if not chosen:return False
    save(cur,pid,replacement)
    Queue.audit(cur,pid,actor,'reset_requested',dict(request_id=replacement['id'],previous=snapshot(row)))
    Queue.audit(cur,pid,actor,'reset_queued',dict(request_id=replacement['id'],
        reason='Updated mapped PSD revision; previous generation retained.',verified_source=source))
    return True


class Reset:
    def __init__(self,connect):self.connect=connect

    def retry_failed(self,pid,actor):
        """Retry the same failed native replacement, retaining its active design.

        A retained preparation is not the failed replacement's checkpoint. Never
        redirect this action to verification of that older package or clear its
        mapping. Fresh Dropbox verification still runs when the host claims it.
        """
        from auto_editions_status import identity
        identity(pid)
        if not actor:raise PermissionError('An identified administrator is required.')
        with self.connect() as conn,conn.cursor() as cur:
            locks(cur);PostgresMappings.product(cur,pid)
            cur.execute('LOCK TABLE auto_edition_onboarding IN SHARE ROW EXCLUSIVE MODE')
            cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,))
            row=cur.fetchone();pending=(row or {}).get('replacement') or {}
            if pending.get('stage') in BUSY:return True  # Lost-response/double-click retry.
            if pending.get('stage')!='Failed':return False
            if (row['status'] not in ('Blocked','Needs PSD Repair','Cloud Ready') or pending.get('manual_required')
                    or (row.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed')):
                raise ValueError('This replacement requires separate recovery before retrying.')
            if pending.get('attempts',0)>=3:
                raise ValueError('Three native attempts failed. Review this design before starting a new replacement.')
            cur.execute("SELECT 1 FROM auto_edition_onboarding q WHERE status='Preparing' OR to_jsonb(q)->'replacement'->>'stage'='Preparing' LIMIT 1")
            if cur.fetchone():raise ValueError('Wait for the owned Companion operation to finish before retrying.')
            cur.execute('SELECT * FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,));mapping=cur.fetchone()
            same_mapping=json.dumps(_record(mapping) if mapping else None,sort_keys=True,default=str)==json.dumps(pending.get('mapping_before'),sort_keys=True,default=str)
            if not same_mapping or snapshot(row)!=pending.get('previous'):
                raise ValueError('The retained design changed. Review its mapping before retrying.')
            source=pending.get('source') or pending.get('expected_source') or {}
            cur.execute('SELECT metadata FROM auto_edition_source_inventory WHERE file_id=%s',(source.get('file_id'),));meta=cur.fetchone()
            if (not meta or not psd.approved_file(meta['metadata'])
                    or ae.source_identity(pid,meta['metadata'])!=source):
                raise ValueError('The replacement source changed. Review the exact PSD before retrying.')
            chosen,_,_=repair_candidate(cur,pid,pending)
            if not chosen or ae.source_identity(pid,chosen)!=source:
                raise ValueError('The original PSD is no longer uniquely matched. Review the mapping.')
            previous_reason=pending.get('reason','')
            if (pending.get('expected_source') and previous_reason==
                    'Original PSD matching is now ambiguous. The working design is retained.'):
                cur.execute("SELECT * FROM auto_edition_preparations WHERE manifest->>'reset_request_id'=%s ORDER BY created_at DESC LIMIT 2",(pending['id'],))
                imported=cur.fetchall()
                if len(imported)>1:raise ValueError('Multiple retained replacement packages require review; no package was selected.')
                if imported:
                    record=imported[0]
                    if record['manifest'].get('source')!=source:
                        raise ValueError('Retained replacement package source changed.')
                    # Package import already validated native pixels/ICC and
                    # published these exact assets. Recheck all current proof,
                    # role, colour and receipt evidence without rendering or
                    # uploading again. This is not a Cloud Ready certificate:
                    # the normal technical worker must verify cloud bytes.
                    from contextlib import contextmanager
                    from auto_editions_colour_store import configuration
                    from auto_editions_technical import certificate,_colour_snapshot
                    @contextmanager
                    def borrowed():yield conn
                    config=configuration(borrowed);context=_colour_snapshot.set(config)
                    try:certificate(record)
                    finally:_colour_snapshot.reset(context)
                    finish(cur,row,record['hash'],actor,'Technical verification pending.')
                    Queue.audit(cur,pid,actor,'reset_checkpoint_resumed',dict(request_id=pending['id'],
                        preparation_hash=record['hash'],native_attempts=pending.get('attempts',0),
                        reason='Validated uploaded replacement retained after the repaired final mapping check.'))
                    return True
            pending.update(stage='Queued',reason='',source=source,file_id=source['file_id'])
            pending.pop('failure_status',None)
            save(cur,pid,pending)
            Queue.audit(cur,pid,actor,'reset_retry',dict(request_id=pending['id'],source=source,
                previous_reason=previous_reason,completed_attempts=pending.get('attempts',0)))
            return True

    def clear(self,pid,request_id,actor):
        """Clear active state atomically; legacy replacement recovery remains supported below."""
        from auto_editions_status import identity
        identity(pid)
        if not isinstance(request_id,str) or str(uuid.UUID(request_id))!=request_id:
            raise ValueError('Exact reset request identity required.')
        if not actor:raise PermissionError('An identified administrator is required.')
        with self.connect() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1000ms'; SET LOCAL statement_timeout='5000ms'")
            locks(cur);PostgresMappings.product(cur,pid)
            cur.execute('LOCK TABLE auto_edition_onboarding IN SHARE ROW EXCLUSIVE MODE')
            cur.execute("SELECT 1 FROM auto_edition_onboarding_audit WHERE product_gid=%s AND event='reset_cleared' AND detail->>'request_id'=%s",(pid,request_id))
            if cur.fetchone():return 'Complete'
            cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,));row=cur.fetchone()
            pending=(row or {}).get('replacement') or {}
            if row and (row['status']=='Preparing' or pending.get('stage')=='Preparing' or row.get('lease_token')):
                raise ValueError('This design has an active or uncertain companion operation. Wait for owned recovery to finish before resetting.')
            # Never cancel order rendering or a running review validation underneath its owner.
            cur.execute('LOCK TABLE auto_edition_jobs IN SHARE ROW EXCLUSIVE MODE')
            cur.execute("SELECT 1 FROM auto_edition_jobs WHERE payload->'identity'->'source'->>'product_gid'=%s AND status IN ('Queued','Generating') LIMIT 1",(pid,))
            if cur.fetchone():raise ValueError('This design has a queued or active order artwork operation. Wait for it to finish before resetting.')
            cur.execute("SELECT to_regclass('public.auto_edition_review_jobs') AS name");reviews=cur.fetchone()['name']
            cancelled=[]
            if reviews:
                cur.execute('LOCK TABLE auto_edition_review_jobs IN SHARE ROW EXCLUSIVE MODE')
                cur.execute("SELECT 1 FROM auto_edition_review_jobs WHERE product_gid=%s AND state='Processing' LIMIT 1",(pid,))
                if cur.fetchone():raise ValueError('This design is currently approving. Wait for approval recovery to finish before resetting.')
                cur.execute("UPDATE auto_edition_review_jobs SET state='Skipped',reason='Design reset; manually Add its PSD before reviewing again.',lease_token=NULL,lease_until=NULL,updated_at=now() WHERE product_gid=%s AND state='Pending' RETURNING id",(pid,))
                cancelled=[r['id'] for r in cur.fetchall()]
            cur.execute('SELECT * FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,));mapping=cur.fetchone()
            cur.execute('SELECT * FROM auto_edition_layouts WHERE product_gid=%s FOR UPDATE',(pid,));layouts=[dict(r) for r in cur.fetchall()]
            detail=dict(request_id=request_id,previous=snapshot(row or {}),mapping_before=_record(mapping) if mapping else None,layouts_before=layouts,cancelled_review_jobs=cancelled)
            # Preserve the previous approvals and association in append-only history before unlinking.
            Queue.audit(cur,pid,actor,'reset_cleared',json.loads(json.dumps(detail,default=str)))
            PostgresMappings._audit(cur,pid,'replace',actor,detail['mapping_before'],dict(state='Reset',request_id=request_id,mapping_cleared=True))
            cur.execute('DELETE FROM auto_edition_layouts WHERE product_gid=%s',(pid,))
            cur.execute('DELETE FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,))
            marker=dict(id=request_id,actor=actor,stage='Complete',manual_required=True)
            cur.execute("""INSERT INTO auto_edition_onboarding(product_gid,file_id,status,priority,replacement,reason)
                VALUES(%s,'','Blocked',0,%s::jsonb,'Reset; manually Add the PSD to start again.')
                ON CONFLICT(product_gid) DO UPDATE SET file_id='',source=NULL,preparation_hash=NULL,
                status='Blocked',priority=0,reason=excluded.reason,attempts=0,lease_token=NULL,lease_until=NULL,
                replacement=excluded.replacement,updated_at=now()""",(pid,json.dumps(marker)))
        return 'Complete'

    def request(self,pid,request_id,actor,*,expected_source=None,expected_checkpoint=None,unimported=False,reprocess_ready=False):
        from auto_editions_discovery import enabled
        if not enabled():raise ValueError('Automatic PSD discovery is disabled.')
        if (not psd.product_id({'shopify_product_gid':pid}) or not isinstance(request_id,str)
                or str(uuid.UUID(request_id))!=request_id):
            raise ValueError('Exact product and reset request identities are required.')
        if not actor:raise PermissionError('An identified administrator is required.')
        if type(unimported) is not bool or unimported and (expected_source is None or expected_checkpoint is None):
            raise ValueError('Unimported recovery requires the exact source and failed checkpoint.')
        if (type(reprocess_ready) is not bool or reprocess_ready and
                (unimported or expected_source is None or expected_checkpoint is None)):
            raise ValueError('Current-source reprocessing requires its exact retained source and checkpoint.')
        with self.connect() as conn,conn.cursor() as cur:
            locks(cur)
            PostgresMappings.product(cur,pid)
            # The reset must observe a Dropbox delta AFTER its request. An
            # in-flight discovery page is insufficient; remember its lease.
            cur.execute('SELECT * FROM auto_edition_discovery_cursor WHERE id=1 FOR UPDATE')
            cursor=cur.fetchone()
            if not cursor:raise ValueError('Automatic PSD discovery is unavailable.')
            cur.execute('SELECT * FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,))
            mapping=cur.fetchone()
            cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,))
            row=cur.fetchone()
            if unimported and not row:raise ValueError('The failed preparation checkpoint is missing.')
            if reprocess_ready and not row:raise ValueError('The retained preparation checkpoint is missing.')
            # A delayed retry of an older completed request must never create
            # another redo after a newer reset has taken its place.
            if not row or (row.get('replacement') or {}).get('id')!=request_id:
                cur.execute("""SELECT event FROM auto_edition_onboarding_audit WHERE product_gid=%s
                    AND detail->>'request_id'=%s AND event LIKE 'reset_%%' ORDER BY id DESC LIMIT 1""",(pid,request_id))
                prior=cur.fetchone()
                if prior:
                    return {'reset_completed':'Complete','reset_failed':'Failed','reset_queued':'Queued'}.get(prior['event'],'Discovering')
            if row:
                pending=row.get('replacement') or {}
                allowed=('Cloud Ready',) if reprocess_ready else ('Blocked','Needs PSD Repair')
                if expected_source is not None and (row.get('source')!=expected_source or not mapping or mapping['dropbox_file_id']!=expected_source['file_id'] or row['status'] not in allowed or row['priority']<=0):
                    raise ValueError('Pinned repair source changed, is active, successful or deliberately deferred.')
                if expected_source is not None:
                    if expected_checkpoint is not None and (row.get('preparation_hash'),row.get('updated_at'))!=expected_checkpoint:
                        raise ValueError('Retained repair generation changed. Refresh before retrying.')
                    cur.execute('SELECT 1 FROM auto_edition_onboarding WHERE product_gid=%s AND lease_until>now()',(pid,))
                    if cur.fetchone():raise ValueError('Owned Companion lease must finish before export repair can be queued.')
                    if unimported:
                        if row.get('preparation_hash') or row['reason']!=UNIMPORTED_PACKET_FAILURE:
                            raise ValueError('Only the known unimported packet failure can use native reprocessing.')
                        cur.execute('SELECT 1 FROM auto_edition_layouts WHERE product_gid=%s',(pid,))
                        if cur.fetchone():raise ValueError('An active approved layout protects this design.')
                        cur.execute("SELECT 1 FROM auto_edition_jobs WHERE payload->'identity'->'source'->>'product_gid'=%s AND status IN ('Queued','Generating') LIMIT 1",(pid,))
                        if cur.fetchone():raise ValueError('Wait for the owned order artwork operation before reprocessing.')
                        cur.execute("SELECT 1 FROM auto_edition_review_jobs WHERE product_gid=%s AND state IN ('Pending','Processing') LIMIT 1",(pid,))
                        if cur.fetchone():raise ValueError('Wait for the owned approval operation before reprocessing.')
                        if (row.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed'):
                            raise ValueError('Reset cancellation must finish before reprocessing.')
                    elif reprocess_ready:
                        # Explicit operator recovery of an older successful
                        # export. Keep its mapping/layout/assets active until
                        # the same-source native replacement is verified.
                        cur.execute('SELECT manifest FROM auto_edition_preparations WHERE hash=%s',(row.get('preparation_hash'),))
                        retained=cur.fetchone()
                        if (not retained or retained['manifest'].get('source')!=expected_source
                                or ae.fingerprint(retained['manifest'])!=row.get('preparation_hash')):
                            raise ValueError('The retained preparation does not prove this exact original source.')
                        cur.execute("SELECT 1 FROM auto_edition_jobs WHERE payload->'identity'->'source'->>'product_gid'=%s AND status IN ('Queued','Generating') LIMIT 1",(pid,))
                        if cur.fetchone():raise ValueError('Wait for the owned order artwork operation before reprocessing.')
                        cur.execute("SELECT 1 FROM auto_edition_review_jobs WHERE product_gid=%s AND state IN ('Pending','Processing') LIMIT 1",(pid,))
                        if cur.fetchone():raise ValueError('Wait for the owned approval operation before reprocessing.')
                        if (row.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed'):
                            raise ValueError('Reset cancellation must finish before reprocessing.')
                    else:
                        cur.execute('SELECT state FROM auto_edition_technical_checks WHERE product_gid=%s AND preparation_hash=%s AND checkpoint_at=%s FOR UPDATE',(pid,row['preparation_hash'],row['updated_at']))
                        technical=cur.fetchone()
                        if not technical or technical['state']!='Failed':raise ValueError('Technical verification must finish before export repair can be queued.')
                if pending.get('manual_required'):raise ValueError('Manually Add the PSD before starting preparation again.')
                if pending.get('id')==request_id:return pending['stage']
                if row['status']=='Preparing' or pending.get('stage') in BUSY:
                    raise ValueError('This design is already processing. Wait for it to finish.')
            else:
                if mapping:
                    Queue(self.connect).enqueue_cursor(cur,pid,mapping['dropbox_file_id'],actor)
                else:
                    cur.execute("INSERT INTO auto_edition_onboarding(product_gid,file_id,status) VALUES(%s,'','Blocked')",(pid,))
                cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,))
                row=cur.fetchone()
            pending=dict(id=request_id,actor=actor,stage='Discovering',attempts=0,reason='',
                         inventory_lease=str(cursor.get('lease_token') or ''),
                         previous=snapshot(row),mapping_before=_record(mapping) if mapping else None)
            if expected_source is not None:pending['expected_source']=expected_source
            if unimported:pending['recovery_kind']='unimported_packet'
            if reprocess_ready:pending['recovery_kind']='current_source_reprocess'
            save(cur,pid,pending)
            cur.execute('UPDATE auto_edition_discovery_cursor SET next_poll_at=now() WHERE id=1')
            Queue.audit(cur,pid,actor,'reset_requested',dict(request_id=request_id,previous=snapshot(row),
                **({'recovery_kind':pending['recovery_kind']} if pending.get('recovery_kind') else {})))
        return 'Discovering'

    def discover(self,token,read_metadata,limit=5):
        """Called only after a complete page by the existing discovery worker."""
        from auto_editions_discovery import Discovery
        with self.connect() as conn,conn.cursor() as cur:
            Discovery.fence(cur,token)
            cur.execute("""SELECT product_gid,to_jsonb(q)->'replacement' AS pending
                FROM auto_edition_onboarding q
                WHERE to_jsonb(q)->'replacement'->>'stage'='Discovering'
                AND COALESCE(to_jsonb(q)->'replacement'->>'inventory_lease','')<>%s
                ORDER BY created_at LIMIT %s""",(str(token),max(1,min(limit,5))))
            rows=cur.fetchall()
        for request in rows:
            pid=request['product_gid'];candidate=None;fresh=None
            with self.connect() as conn,conn.cursor() as cur:
                candidate,_,why=repair_candidate(cur,pid,request['pending'])
            if candidate:
                try:
                    fresh=read_metadata(candidate['id'])
                    if (not psd.approved_file(fresh) or fresh['id']!=candidate['id']
                            or fresh['name']!=candidate['name']
                            or (fresh.get('path_display') or fresh.get('path_lower')).casefold()!=
                               (candidate.get('path_display') or candidate.get('path_lower')).casefold()):
                        raise ValueError('Original PSD identity or location changed.')
                    ae.source_identity(pid,fresh)
                except Exception:
                    fresh=None;why='Original PSD verification failed. The working design is retained.'
            with self.connect() as conn,conn.cursor() as cur:
                locks(cur);Discovery.fence(cur,token)
                cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,))
                row=cur.fetchone();pending=(row or {}).get('replacement') or {}
                if pending.get('id')!=request['pending']['id'] or pending.get('stage')!='Discovering':continue
                if fresh and pending.get('expected_source') and ae.source_identity(pid,fresh)!=pending['expected_source']:
                    fresh=None;why='Pinned repair source changed. The retained preparation and mapping were left untouched.'
                cur.execute('SELECT * FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,))
                mapping=cur.fetchone()
                same_mapping=json.dumps(_record(mapping) if mapping else None,sort_keys=True,default=str)==json.dumps(pending['mapping_before'],sort_keys=True,default=str)
                if not same_mapping or snapshot(row)!=pending['previous']:
                    fresh=None;why='The design changed while resetting. The current design is retained.'
                if fresh:
                    # Refresh just this exact, approved ID to its current revision;
                    # then rerun the unchanged validated filename/ownership rules.
                    cur.execute('UPDATE auto_edition_source_inventory SET metadata=%s::jsonb WHERE file_id=%s',
                                (json.dumps(fresh),fresh['id']))
                    chosen,_,why=repair_candidate(cur,pid,pending)
                    if not chosen or chosen['id']!=fresh['id']:fresh=None
                if fresh:
                    pending.update(stage='Queued',source=ae.source_identity(pid,fresh),file_id=fresh['id'],reason='')
                else:pending.update(stage='Failed',reason=why or 'No unique verified original PSD. The working design is retained.')
                save(cur,pid,pending)
                Queue.audit(cur,pid,pending['actor'],'reset_'+pending['stage'].lower(),dict(request_id=pending['id'],reason=pending['reason'],verified_source=pending.get('source')))
        return len(rows)


def finish(cur,row,digest,actor,reason,metrics=None):
    """Atomic audited mapping/checkpoint switch AFTER verified package import."""
    pending=row['replacement'];pid=row['product_gid']
    cur.execute('SELECT manifest FROM auto_edition_preparations WHERE hash=%s',(digest,))
    prepared=cur.fetchone()
    if (not prepared or prepared['manifest'].get('reset_request_id')!=pending['id']
            or prepared['manifest']['source']!=pending['source']):
        raise ValueError('Replacement preparation does not match this reset.')
    cur.execute('SELECT * FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,))
    mapping=cur.fetchone()
    if json.dumps(_record(mapping) if mapping else None,sort_keys=True,default=str)!=json.dumps(pending['mapping_before'],sort_keys=True,default=str):
        raise ValueError('Mapping changed. The current design is retained.')
    if snapshot(row)!=pending['previous']:raise ValueError('Active preparation changed during replacement.')
    cur.execute('SELECT edition_total FROM edition_products WHERE shopify_product_gid=%s',(pid,))
    product=cur.fetchone()
    if not product or product['edition_total']!=prepared['manifest']['edition_total']:
        raise ValueError('Edition limit changed. The working design is retained.')
    # Use the verified inventory identity and existing transactional mapping audit.
    cur.execute('SELECT metadata FROM auto_edition_source_inventory WHERE file_id=%s',(pending['file_id'],))
    meta=cur.fetchone()
    if not meta or ae.source_identity(pid,meta['metadata'])!=pending['source'] or not psd.approved_file(meta['metadata']):
        raise ValueError('Original PSD changed during replacement.')
    meta=meta['metadata']
    chosen,_,_=repair_candidate(cur,pid,pending)
    if not chosen or ae.source_identity(pid,chosen)!=pending['source']:
        raise ValueError('Original PSD matching is now ambiguous. The working design is retained.')
    path=meta.get('path_display') or meta['path_lower']
    if not mapping or mapping['dropbox_file_id']!=pending['file_id'] or mapping['file_path']!=path:
        cur.execute("""INSERT INTO product_psd_mappings(shopify_product_gid,dropbox_file_id,file_path,namespace_path,source,actor_id)
            VALUES(%s,%s,%s,%s,'automatic',%s) ON CONFLICT(shopify_product_gid) DO UPDATE SET
            dropbox_file_id=excluded.dropbox_file_id,file_path=excluded.file_path,namespace_path=excluded.namespace_path,
            source=excluded.source,actor_id=excluded.actor_id,updated_at=now() RETURNING *""",
            (pid,pending['file_id'],path,meta.get('namespace_path') or '',pending['actor']))
        PostgresMappings._audit(cur,pid,'replace' if mapping else 'automatic',pending['actor'],
                               _record(mapping) if mapping else None,_record(cur.fetchone()))
    pending.update(stage='Complete',preparation_hash=digest,reason='')
    cur.execute("""UPDATE auto_edition_onboarding SET file_id=%s,source=%s::jsonb,edition_total=%s,
        preparation_hash=%s,status='Blocked',reason=%s,replacement=%s::jsonb,updated_at=now() WHERE product_gid=%s""",
        (pending['file_id'],json.dumps(pending['source']),prepared['manifest']['edition_total'],digest,reason,json.dumps(pending),pid))
    Queue.audit(cur,pid,actor,'reset_completed',dict(request_id=pending['id'],previous=pending['previous'],preparation_hash=digest))
    if metrics is not None:Queue.audit(cur,pid,actor,'preparation_metrics',dict(metrics,preparation_hash=digest))
