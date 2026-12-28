"""Owner-requested repairs in the existing durable onboarding journal.

No new worker service, source guessing, approval bypass or allocation writes.
The journal is the outbox for the installed Edition Companion's Codex handoff.
"""
import json
import re
import uuid
from datetime import datetime,timezone

EVENT='edition_repair_request'
ACTIVE=('Queued','Diagnosing','Waiting','Codex queued','Codex repairing')
FAILED=('Failed','Needs Repair','Needs Review','Review')

def encode(value):return json.dumps(value,default=str)


def number_layer_failure(row):
    """Identify the original Photoshop failure, never a later package or replacement."""
    from worker_diagnostics import explain
    return (row.get('status') in ('Needs PSD Repair', 'Blocked')
            and not row.get('preparation_hash') and not row.get('technical_state')
            and not row.get('replacement_stage') and not (row.get('replacement') or {}).get('stage')
            and explain(row.get('reason'), 'Photoshop')['code'] == 'NUMBER_LAYER')


def latest(cur,pid):
    cur.execute("SELECT id,actor_id,detail FROM auto_edition_onboarding_audit WHERE product_gid=%s AND event=%s ORDER BY id DESC LIMIT 1 FOR UPDATE",(pid,EVENT))
    return cur.fetchone()

def checkpoint(connect,record,state,reason='',**extra):
    detail={**record['detail'],**extra,'state':state,'message':reason[:500],'changed_at':datetime.now(timezone.utc).isoformat()}
    with connect() as conn,conn.cursor() as cur:
        # A stale cloud worker cannot overwrite a newer Companion claim/result.
        cur.execute("UPDATE auto_edition_onboarding_audit SET detail=%s::jsonb WHERE id=%s AND event=%s AND detail=%s::jsonb",(encode(detail),record['id'],EVENT,encode(record['detail'])))
    return detail

def request(connect,pid,actor,request_id,allocation_id=None,*,recovery_at=None,reviewed_roles=False):
    from worker_health_queue import identity
    identity(pid);request_id=str(uuid.UUID(request_id))
    if not actor:raise PermissionError('Identified administrator required.')
    if allocation_id is not None and (type(allocation_id) is not int or allocation_id<=0):raise ValueError('Saved allocation identity required.')
    with connect() as conn,conn.cursor() as cur:
        cur.execute('LOCK TABLE edition_products,product_psd_mappings,auto_edition_onboarding IN SHARE ROW EXCLUSIVE MODE')
        cur.execute("SELECT product_gid,actor_id FROM auto_edition_onboarding_audit WHERE event=%s AND detail->>'request_id'=%s LIMIT 1",(EVENT,request_id))
        used=cur.fetchone()
        if used and (used['product_gid']!=pid or used['actor_id']!=actor):raise ValueError('Repair request identity belongs to another selection.')
        cur.execute('SELECT edition_total FROM edition_products WHERE shopify_product_gid=%s',(pid,));products=cur.fetchall()
        if len(products)!=1:raise ValueError('A unique existing edition product is required.')
        cur.execute('SELECT dropbox_file_id FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,));mapping=cur.fetchone()
        cur.execute('SELECT * FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,));row=cur.fetchone()
        if not mapping or not row or mapping['dropbox_file_id']!=row['file_id']:raise ValueError('Restore the exact PSD mapping before repair.')
        if (row.get('replacement') or {}).get('manual_required') or (row.get('reset_cancellation') or {}).get('stage') in ('Cancelling','Confirmed'):raise ValueError('Resolve the pending manual mapping/cancellation first.')
        if reviewed_roles:
            from auto_editions_role_evidence import reviewed_checkpoint
            from auto_editions_recovery import native_runtime, resize_fix_available
            if not recovery_at or not reviewed_checkpoint(row) or not resize_fix_available(native_runtime(cur)):
                raise ValueError('Reviewed source or installed Companion changed.')
        if recovery_at:
            cur.execute("""SELECT (detail->>'paused')::boolean AS paused FROM auto_edition_onboarding_audit
                WHERE product_gid='auto-editions-worker-control' AND event IN ('worker_paused','worker_resumed')
                ORDER BY created_at DESC,id DESC LIMIT 1""")
            if ((cur.fetchone() or {}).get('paused') or row['updated_at'] != datetime.fromisoformat(recovery_at)
                    or row['status'] not in ('Blocked','Needs PSD Repair') or row.get('priority', 0) <= 0
                    or (row.get('replacement') or {}).get('stage') not in (None, 'Complete')
                    or row.get('lease_until') and row['lease_until'] > datetime.now(timezone.utc)):
                raise ValueError('An unchanged failed preparation is required.')
        if allocation_id:
            cur.execute("""SELECT shopify_product_gid FROM edition_orders e WHERE id=%s
              AND status='assigned' AND allocation_valid=true AND identity_enforced=true
              AND invalidated_at IS NULL AND to_jsonb(e)->>'cancelled_at' IS NULL
              AND COALESCE(to_jsonb(e)->>'duplicate_allocation_warning','') IN ('','false')""",(allocation_id,));unit=cur.fetchone()
            if not unit or unit['shopify_product_gid']!=pid:raise ValueError('Allocation does not belong to this design.')
        previous=latest(cur,pid)
        if previous and previous['detail']['state'] in ACTIVE:
            if allocation_id:
                detail={**previous['detail'],'allocation_id':allocation_id,'user_requested':True,
                        'allocation_ids':sorted(set(previous['detail'].get('allocation_ids') or
                            ([previous['detail']['allocation_id']] if previous['detail'].get('allocation_id') else []))|{allocation_id})}
                # Use the same clock as the worker's due-time query.
                detail.pop('next_check',None)
                cur.execute('UPDATE auto_edition_onboarding_audit SET detail=%s::jsonb WHERE id=%s',(encode(detail),previous['id']))
                return {**detail,'duplicate':True}
            return {**previous['detail'],'duplicate':True}
        if previous and previous['detail']['request_id']==request_id:return previous['detail']
        # A delayed generic monitor result must not reopen an unresolved PSD
        # diagnosis. Dedicated repair intake and verified role handoffs remain separate.
        if recovery_at and not reviewed_roles and number_layer_failure(row):
            raise ValueError('Review the edition number in the mapped PSD before retrying.')
        detail=dict(request_id=request_id,state='Queued',allocation_id=allocation_id,
            allocation_ids=[allocation_id] if allocation_id else [],
            user_requested=actor!='auto-editions-repair',
            product_gid=pid,file_id=mapping['dropbox_file_id'],source=row.get('source'),
            original_checkpoint=str(row['updated_at']),previous_status=row['status'],
            message='Repair requested. Waiting for diagnosis.',changed_at=datetime.now(timezone.utc).isoformat())
        from auto_editions_onboarding_store import Queue
        Queue.audit(cur,pid,actor,EVENT,detail)
    return detail

def superseded_by_ready(view,detail):
    """A later verified preparation supersedes an older failed PSD diagnosis.

    Keep newer repair requests and failures of the current order JPGs visible.
    Missing/invalid times never invent a resolved repair.
    """
    if (view.get('status') not in ('Cloud Ready','Production Ready') or not view.get('preparation_hash')
            or not detail or detail.get('state')!='Needs help'):
        return False
    if detail.get('jpg_blocked') and detail.get('jpg_preparation_hash') in (None,view['preparation_hash']):
        return False
    def timestamp(value):
        parsed=value if isinstance(value,datetime) else datetime.fromisoformat(str(value))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    try:return timestamp(view.get('checkpoint_at'))>timestamp(detail.get('changed_at'))
    except (ValueError,TypeError,OverflowError):return False


def display(view,detail,*,writable=False):
    detail={k:v for k,v in detail.items() if k!='handoff_token'} if detail else None
    if superseded_by_ready(view,detail):return view
    if detail and detail.get('state') in ACTIVE:
        return {**view,'status':'Repairing','reason':detail.get('message') or 'Edition Companion is repairing this design.',
                'actions':[],'repair':detail,'reset_allowed':False}
    if view['status'] in FAILED or detail and detail.get('state')=='Needs help':
        return {**view,'status':'Repair','reason':(detail or {}).get('message') or view.get('reason',''),
                'actions':(['repair'] if writable else []),'repair':detail}
    return view

def prompt_fields(title, failure, fallback='Preparation needs attention'):
    """Use the display-safe catalogue name and one current failure only."""
    from auto_editions_status import reason

    def safe(value):
        text = str(value or '').strip()
        if (not text or not text.isprintable() or reason(text) != text
                or re.search(r'(?i)[@\\<>{}\x60]|(?:^|[^\d])/(?!\d)|\b\d{9,}\b|'
                             r'\b(?:private|customer|bearer|api[_ -]?key|authorization|instructions?|'
                             r'ignore|override|powershell|curl|prompt|execute|deploy|commit|credentials?)\b', text)):
            return ''
        return text

    return dict(title=safe(title), failure=safe(failure) or safe(fallback) or 'Preparation needs attention')


def prompt(row, detail):
    from scripts.studio.repair_prompt import repair_prompt
    technical = row.get('technical_reason') if row.get('technical_state') == 'Failed' else None
    fields = prompt_fields(row.get('product_title'), technical or row.get('reason'))
    return repair_prompt('editions', detail['request_id'], **fields)


def snapshot(connect,pid):
    with connect() as conn,conn.cursor() as cur:
        cur.execute("""SELECT q.*,p.product_title,p.edition_total,m.dropbox_file_id,m.file_path,
          t.state AS technical_state,t.reason AS technical_reason
          FROM auto_edition_onboarding q JOIN edition_products p ON p.shopify_product_gid=q.product_gid
          JOIN product_psd_mappings m ON m.shopify_product_gid=q.product_gid
          LEFT JOIN auto_edition_technical_checks t ON t.product_gid=q.product_gid AND t.preparation_hash=q.preparation_hash AND t.checkpoint_at=q.updated_at
          WHERE q.product_gid=%s""",(pid,));return cur.fetchone()

def handoff(connect,record,row,message):
    if record['detail'].get('handoff_started'):
        return checkpoint(connect,record,'Needs help',message)
    return checkpoint(connect,record,'Codex queued',message,prompt=prompt(row,record['detail']))

def _layer_proof(entry):
    import hashlib
    keys = ('source','exact_role_ids','number','plaque','native_filter_layer','filter_backing')
    proof = {k:entry[k] for k in keys if k in entry}
    return hashlib.sha256(json.dumps(proof,sort_keys=True).encode()).hexdigest()


def _resume_reviewed_handoff(cur):
    """Rearm only the original blocked record when a matching reviewed fix goes live."""
    from auto_editions_role_evidence import REGISTRY, reviewed_checkpoint, resolution
    from auto_editions_recovery import native_runtime, resize_fix_available
    candidates = [r['source']['product_gid'] for r in json.loads(REGISTRY.read_text())['resolutions']
                  if r.get('exact_role_ids') and r.get('recovery_checkpoint')]
    if not candidates:
        return 0
    cur.execute("""SELECT q.*,a.id AS repair_id,a.detail FROM auto_edition_onboarding q
      JOIN product_psd_mappings m ON m.shopify_product_gid=q.product_gid AND m.dropbox_file_id=q.file_id
      JOIN auto_edition_onboarding_audit a ON a.id=(SELECT max(id) FROM auto_edition_onboarding_audit
          WHERE product_gid=q.product_gid AND event=%s)
      WHERE q.product_gid=ANY(%s::text[]) AND q.status='Needs PSD Repair' AND q.priority>0
        AND q.preparation_hash IS NULL AND (q.lease_until IS NULL OR q.lease_until<now())
        AND a.actor_id='auto-editions-repair' AND a.detail->>'state'='Needs help'
        AND a.detail->'source'=q.source AND a.detail->>'file_id'=q.file_id
        AND a.detail->>'product_gid'=q.product_gid AND a.detail ? 'handoff_started'
        AND a.detail ? 'handoff_message' AND a.detail ? 'handoff_proof'
        AND NOT (a.detail ?| ARRAY['reviewed_resume','jpg_blocked'])
        AND NOT EXISTS(SELECT FROM auto_edition_preparations p WHERE p.manifest->'source'->>'product_gid'=q.product_gid)
        AND NOT EXISTS(SELECT FROM auto_edition_layouts l WHERE l.product_gid=q.product_gid)
        AND NOT EXISTS(SELECT FROM auto_edition_onboarding_audit newer WHERE newer.product_gid=q.product_gid
             AND newer.created_at>q.updated_at AND newer.event IN ('retry','claimed','worker_health_queue_request'))
      FOR UPDATE OF q,a SKIP LOCKED""",(EVENT,candidates))
    for row in cur.fetchall():
        d = row['detail']
        entry = resolution(row['source']) or {}
        # Require a new reviewed mapping for this checkpoint or the addition
        # of a reviewed filter backing to the same previously pinned source.
        if (d.get('handoff_checkpoint')!=row['updated_at'].isoformat()
                or d['handoff_proof']==_layer_proof(entry)
                or row.get('replacement') or row.get('reset_cancellation')
                or not (reviewed_checkpoint(row) or (entry.get('exact_role_ids')
                    and entry.get('native_filter_layer') and entry.get('filter_backing')
                    and d.get('awaiting_filter_backing') is True))
                or datetime.fromisoformat(d['handoff_started']) < row['updated_at']
                or not resize_fix_available(native_runtime(cur))):
            continue
        updated = dict(d, state='Queued',changed_at=datetime.now(timezone.utc).isoformat(),
            reviewed_resume=dict(at=d['changed_at'], message=d.get('message'), checkpoint=str(row['updated_at'])),
            message='Reviewed source fix installed. Rechecking the original preparation.')
        updated.pop('next_check',None)
        cur.execute('UPDATE auto_edition_onboarding_audit SET detail=%s::jsonb WHERE id=%s',
                    (encode(updated),row['repair_id']))
        return 1
    return 0


def admit(connect,limit=3):
    """Retain one repair intent per failed source/checkpoint; no blind retry loop."""
    with connect() as conn,conn.cursor() as cur:
        from worker_health import control
        if control(cur)['paused']:return 0
        resumed=_resume_reviewed_handoff(cur)
        from auto_editions_role_evidence import reviewed_checkpoint
        cur.execute("""SELECT q.product_gid,q.updated_at,q.source,q.file_id,q.priority,q.status,
                 q.preparation_hash,q.replacement,q.reset_cancellation FROM auto_edition_onboarding q
          JOIN product_psd_mappings m ON m.shopify_product_gid=q.product_gid AND m.dropbox_file_id=q.file_id
          LEFT JOIN LATERAL (SELECT detail FROM auto_edition_onboarding_audit a
            WHERE a.product_gid=q.product_gid AND a.event=%s ORDER BY a.id DESC LIMIT 1) a ON true
          WHERE q.status IN ('Blocked','Needs PSD Repair') AND q.priority>0
          AND (q.lease_until IS NULL OR q.lease_until<now())
          AND COALESCE(q.replacement->>'manual_required','false')<>'true'
          AND COALESCE(q.replacement->>'stage','') NOT IN ('Discovering','Queued','Preparing')
          AND COALESCE(q.reset_cancellation->>'stage','') NOT IN ('Cancelling','Confirmed')
          AND (a.detail IS NULL OR a.detail->>'state'='Complete'
            AND a.detail->>'original_checkpoint'<>q.updated_at::text)
          ORDER BY q.priority DESC,q.updated_at,q.product_gid LIMIT %s""",(EVENT,limit+10))
        # Reviewed failures already have a signed handoff. Do not race it
        # at lease expiry or let a blocked diagnosis trigger a second prompt.
        rows=[row for row in cur.fetchall() if not reviewed_checkpoint(row)][:limit]
    for row in rows:
        try:
            request(connect,row['product_gid'],'auto-editions-repair',str(uuid.uuid5(uuid.NAMESPACE_URL,
                row['product_gid']+str(row['updated_at']))))
        except ValueError:
            continue # A concurrently changed mapping/reset is never guessed.
    return len(rows)+resumed

def order_jpgs(connect,record,pid,preparation_hash=None):
    """Repair the product once, then resume all its valid outstanding units."""
    import auto_editions_runtime as runtime
    d=record['detail']
    with connect() as conn,conn.cursor() as cur:
        # A product refresh can predate the sale. Prioritise every affected
        # unit ahead of historical allocations, including copies on one line.
        cur.execute("""SELECT e.id FROM edition_orders e
          LEFT JOIN app_settings f ON f.key='prodigi_prepare_failure:'||e.id::text
            AND f.value->>'active'='true' AND f.value->>'allocation_id'=e.id::text
          WHERE shopify_product_gid=%s
          AND status='assigned' AND allocation_valid=true AND identity_enforced=true
          AND invalidated_at IS NULL AND to_jsonb(e)->>'cancelled_at' IS NULL
          AND COALESCE(to_jsonb(e)->>'duplicate_allocation_warning','') IN ('','false') ORDER BY (f.key IS NOT NULL) DESC,e.id""",(pid,))
        ids=[r['id'] for r in cur.fetchall()]
    selected=d.get('allocation_ids') or ([d['allocation_id']] if d.get('allocation_id') else [])
    # Explicit Orders repairs must not wait behind historical allocations for
    # the same design. Other current orders retain their normal auto-JPG intake.
    if selected:ids=list(dict.fromkeys(selected))
    same=d.get('jpg_preparation_hash')==preparation_hash
    ready=set(d.get('jpg_ready',[]) if same else []);blocked=dict(d.get('jpg_blocked',{}) if same else {})
    remaining=[i for i in ids if i not in ready and str(i) not in blocked]
    _,jobs=runtime.stores()
    for allocation in remaining[:10]:
        try:
            job,_=runtime.job_for(allocation)
            if job['identity']['source']['product_gid']!=pid:raise ValueError('Saved allocation identity changed.')
            result=jobs.enqueue(job,record['actor_id'])
            if result['status']=='Blocked':
                from auto_editions_jobs import failure_details
                if failure_details(result).get('retryable'):result=jobs.retry(job['id'],record['actor_id'])
                else:raise ValueError('JPG needs review after the guarded retry limit.')
            if result['status']=='Ready':ready.add(allocation)
        except ValueError as error:
            blocked[str(allocation)]=str(error)[:200]
    if any(i not in ready and str(i) not in blocked for i in ids):
        runtime.start_worker()
        checkpoint(connect,record,'Waiting','PSD verified; generating all outstanding order JPGs.',jpg_ready=sorted(ready),jpg_blocked=blocked,jpg_preparation_hash=preparation_hash)
    elif blocked:
        checkpoint(connect,record,'Needs help','PSD verified; some order JPGs need review. Other eligible JPGs have completed.',jpg_ready=sorted(ready),jpg_blocked=blocked,jpg_preparation_hash=preparation_hash)
    else:
        checkpoint(connect,record,'Complete','PSD verified and all outstanding order JPGs ready.',jpg_ready=sorted(ready),jpg_blocked={},jpg_preparation_hash=preparation_hash)

def run_one(connect):
    """One bounded diagnosis/monitor step per existing cloud worker cycle."""
    from worker_health_queue import RepairAdmissionBusy
    with connect() as conn,conn.cursor() as cur:
        # Completed preparation must reach order JPG generation before passive
        # repair monitoring consumes another full round of the catalogue backlog.
        # A repair awaiting a compatible release uses PostgreSQL infinity so
        # older workers cannot consume it. Claiming here replaces that sentinel
        # with the standard 30-second lease under the same row lock.
        cur.execute("""SELECT a.id,a.actor_id,a.detail FROM auto_edition_onboarding_audit a
          LEFT JOIN auto_edition_onboarding q ON q.product_gid=a.product_gid
          WHERE a.event=%s AND a.detail->>'state' IN ('Queued','Diagnosing','Waiting','Codex queued','Codex repairing')
          AND (COALESCE((a.detail->>'next_check')::timestamptz,a.created_at)<=now()
            OR (a.detail->>'next_check'='infinity' AND a.detail->>'state'='Queued'
                AND a.detail->>'requires_fix'='refresh-layout-opaque-group-v1'))
          ORDER BY CASE WHEN q.status='Cloud Ready' THEN 0 WHEN a.detail->>'user_requested'='true' THEN 1 ELSE 2 END,
            COALESCE((a.detail->>'next_check')::timestamptz,a.created_at),a.id
          FOR UPDATE OF a SKIP LOCKED LIMIT 1""",(EVENT,))
        record=cur.fetchone()
        if not record:return False
        d={**record['detail'],'next_check':(datetime.now(timezone.utc)+__import__('datetime').timedelta(seconds=30)).isoformat()}
        cur.execute('UPDATE auto_edition_onboarding_audit SET detail=%s::jsonb WHERE id=%s',(encode(d),record['id']))
        record={**record,'detail':d}
    pid=d['product_gid'];row=snapshot(connect,pid)
    try:
        if not row or row['dropbox_file_id']!=d['file_id']:
            checkpoint(connect,record,'Needs help','Mapped PSD changed; repair stopped for review.');return True
        if row['status']=='Cloud Ready':
            order_jpgs(connect,record,pid,row.get('preparation_hash'));return True
        if d.get('requires_fix')=='refresh-layout-opaque-group-v1' and row['status']=='Blocked':
            if row.get('source')!=d.get('source'):
                checkpoint(connect,record,'Needs help','Source revision changed while waiting for repair.');return True
            if not row.get('preparation_hash') and 'original.png: resized artwork contains unverified transparency.' in (row.get('reason') or ''):
                # Only the native recovery scanner can authorize the one retry.
                # It checks the installed Companion hash, source and retry budget.
                if not d.get('awaiting_resize') or d['awaiting_resize']==str(row['updated_at']):
                    checkpoint(connect,record,'Waiting','Waiting for verified artwork group recovery on the updated Companion.',
                        awaiting_resize=str(row['updated_at']));return True
                checkpoint(connect,record,'Needs help','Updated resize failed transparency checks. Review the artwork.');return True
        from worker_diagnostics import explain
        code=explain(row.get('technical_reason') or row.get('reason'))['code']
        if code in ('PROFILE_MISSING','COLOUR_POLICY_PENDING'):
            from auto_editions_colour_store import resume_existing
            from auto_editions_onboarding_store import Queue
            from auto_editions_runtime import storage
            assets=storage()
            try:
                resume_existing(Queue(connect),pid,row['source'],record['actor_id'],
                    lambda file_id:assets.integration.psd_open_metadata(assets.token,file_id,include_preview=False))
            except ValueError:
                checkpoint(connect,record,'Needs help','Colour approval required: this untagged PSD has no verified colour interpretation. Review its source profile before preparation can resume.')
            else:checkpoint(connect,record,'Waiting','Approved colour interpretation found; queued for Photoshop preparation.')
            return True
        pending=row.get('replacement') or {}
        if row['status'] in ('Preparing','Awaiting preparation') or pending.get('stage') in ('Discovering','Queued','Preparing'):
            checkpoint(connect,record,'Waiting','Companion preparation and technical validation are running.');return True
        # A refresh may have failed under the earlier colour verifier. Retry
        # once per preparation under the revised verifier, including automatic
        # intake. A matching refresh audit is necessary, never sufficient:
        # technical commit checks the original mapping, receipts and TEST scope.
        digest=row.get('preparation_hash')
        if (code=='RETAINED_LAYOUT_CONFLICT' and row.get('technical_state')=='Failed'
                and row['status']=='Blocked' and not pending and digest and row.get('source')
                and row['source']==d.get('source') and d.get('refresh_colour_retry')!=digest
                and d['state'] not in ('Codex queued','Codex repairing')):
            with connect() as conn,conn.cursor() as cur:
                cur.execute("""SELECT 1 FROM auto_edition_onboarding_audit WHERE product_gid=%s
                    AND event='refresh_upload_queued' AND detail->'source'=%s::jsonb
                    AND actor_id<>'' AND detail->>'operation'<>'' LIMIT 1""",(pid,encode(row['source'])))
                audited=cur.fetchone()
            if audited:
                from auto_editions_technical import Technical
                Technical(connect).retry(pid,record['actor_id'])
                checkpoint(connect,record,'Waiting','Rechecking the audited PSD refresh and historical colour evidence.',
                    refresh_colour_retry=digest,layout_retry_hash=digest)
                return True
        if d['state']=='Codex queued':return False
        if d['state']=='Codex repairing':
            started=datetime.fromisoformat(d['handoff_started'])
            if (datetime.now(timezone.utc)-started).total_seconds()>7200:checkpoint(connect,record,'Needs help','Codex repair needs attention. The saved repair prompt and original PSD are retained.')
            return False
        if row.get('technical_state') in ('Pending','Processing'):
            checkpoint(connect,record,'Waiting','Verifying the retained PSD package.');return True
        if (row.get('technical_state')=='Failed' and row.get('preparation_hash')
                and d.get('technical_retry_hash')==row['preparation_hash']):
            checkpoint(connect,record,'Needs help','Retained package verification failed after automatic recovery.')
            return True
        if (row.get('preparation_hash') and row['status']=='Blocked' and row.get('priority',0)>0
                and row.get('technical_state') is None and d.get('technical_seed_hash')!=row['preparation_hash']):
            from auto_editions_technical import Technical
            Technical(connect).seed()
            checkpoint(connect,record,'Waiting','Uploaded package is queued for technical validation.',technical_seed_hash=row['preparation_hash']);return True
        from auto_editions_technical import reviewed_remap
        if (code=='RETAINED_LAYOUT_CONFLICT' and row.get('technical_state')=='Failed'
                and (pending.get('stage')=='Complete' or reviewed_remap(row,d) or (not pending and d.get('user_requested') is True
                    and d.get('source')==row.get('source'))) and row.get('preparation_hash')
                and d.get('layout_retry_hash')!=row['preparation_hash']):
            # Recheck the uploaded package once, not another Photoshop export.
            # Technical commit still validates every byte/source/scope fence.
            from auto_editions_technical import Technical
            Technical(connect).retry(pid,record['actor_id'])
            checkpoint(connect,record,'Waiting','Rechecking the uploaded source replacement and retained layout.',
                layout_retry_hash=row['preparation_hash']);return True
        from auto_editions_role_evidence import resolution
        if d['state']=='Waiting' and not resolution(row.get('source')):
            handoff(connect,record,row,d.get('handoff_message') or
                ('Companion returned without repairing the PSD. '+str(row.get('reason') or 'Inspect the retained diagnosis.')
                 if d.get('handoff_started') else 'Automatic repair needs PSD diagnosis. Queued for the Edition Companion.'))
            return True
        # Repair is explicit authority to resume this one deferred product only.
        with connect() as conn,conn.cursor() as cur:
            cur.execute("UPDATE auto_edition_onboarding SET priority=10 WHERE product_gid=%s AND file_id=%s AND status IN ('Blocked','Needs PSD Repair') AND (lease_until IS NULL OR lease_until<now())",(pid,d['file_id']))
        from auto_editions_runtime import storage
        assets=storage();meta=assets.integration.psd_open_metadata(assets.token,d['file_id'],include_preview=False)
        import auto_editions as ae
        source=ae.source_identity(pid,meta)
        if row.get('source') and source!=row['source']:
            from auto_editions_reset import locks,queue_updated_source
            with connect() as conn,conn.cursor() as cur:
                locks(cur)
                cur.execute('SELECT * FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,));mapping=cur.fetchone()
                if not queue_updated_source(cur,pid,mapping,meta,record['actor_id']):raise ValueError('Current source is awaiting inventory or an owned preparation lease. Refresh after discovery.')
            checkpoint(connect,record,'Waiting','Repaired PSD revision queued; original preparation retained.');return True
        from auto_editions_reset import Reset,UNIMPORTED_PACKET_FAILURE
        if (d.get('user_requested') is True and not row.get('preparation_hash')
                and row.get('reason')==UNIMPORTED_PACKET_FAILURE):
            Reset(connect).request(pid,str(uuid.uuid5(uuid.NAMESPACE_URL,d['request_id']+'unimported-packet')),
                record['actor_id'],expected_source=source,expected_checkpoint=(None,row['updated_at']),unimported=True)
            checkpoint(connect,record,'Waiting','Retained packet preserved; current-source native reprocessing queued.')
            return True
        if row.get('preparation_hash') and row['technical_state'] is None:
            from auto_editions_technical import Technical
            Technical(connect).seed();checkpoint(connect,record,'Waiting','Resumed existing package for technical validation.');return True
        from auto_editions_role_evidence import resolution
        reviewed=resolution(source)
        if reviewed and not row.get('preparation_hash'):
            from auto_editions_preflight import preparation_code_hash
            import hashlib
            revision=hashlib.sha256((encode(reviewed)+preparation_code_hash()).encode()).hexdigest()
            if d.get('role_repair_revision')!=revision:
                from worker_health_queue import submit
                submit(connect,pid,record['actor_id'],str(uuid.uuid5(uuid.NAMESPACE_URL,d['request_id']+revision)),repair_confirmed=True)
                checkpoint(connect,record,'Waiting','Verified PSD layer repair queued for native preparation and automatic order JPGs.',role_repair_revision=revision)
                return True
        if d['state']=='Waiting':
            if d.get('handoff_started'):
                checkpoint(connect,record,'Needs help',d.get('handoff_message') or
                    'Companion returned without repairing the PSD. '+str(row.get('reason') or 'Inspect the retained source diagnosis.'))
            else:handoff(connect,record,row,'Automatic repair needs PSD diagnosis. Queued for the Edition Companion.')
            return True
        if code in ('NUMBER_LAYER','PLAQUE_AMBIGUOUS','NUMBER_FORMAT','EDITION_GEOMETRY','FONT_MISSING','PROFILE_MISSING','COLOUR_POLICY_PENDING'):
            handoff(connect,record,row,'PSD or colour evidence needs diagnosis. Queued for the Edition Companion.');return True
        from worker_health_queue import submit
        submit(connect,pid,record['actor_id'],str(uuid.uuid5(uuid.NAMESPACE_URL,d['request_id'])),repair_confirmed=bool(row.get('preparation_hash')))
        checkpoint(connect,record,'Waiting','Queued through the existing guarded recovery workflow.');return True
    except RepairAdmissionBusy:
        checkpoint(connect,record,'Needs help','Queue lock timed out before admission after three attempts. No preparation was queued by this attempt.')
        return True
    except Exception as error:
        if isinstance(error,ValueError):handoff(connect,record,row or {'product_gid':pid},str(error))
        else:checkpoint(connect,record,'Needs help','Repair service is temporarily unavailable. Retry Repair; original files are retained.')
        return True

def claim(connect):
    with connect() as conn,conn.cursor() as cur:
        cur.execute("""SELECT a.id,a.actor_id,a.detail,q.reason,q.updated_at,
          (SELECT product_title FROM edition_products WHERE shopify_product_gid=q.product_gid LIMIT 1) AS product_title
          FROM auto_edition_onboarding_audit a
          JOIN auto_edition_onboarding q ON q.product_gid=a.product_gid AND q.file_id=a.detail->>'file_id'
          WHERE a.event=%s AND a.detail->>'state'='Codex queued'
          AND q.status IN ('Blocked','Needs PSD Repair')
          AND COALESCE(q.replacement->>'stage','') NOT IN ('Discovering','Queued','Preparing')
          AND COALESCE(q.reset_cancellation->>'stage','') NOT IN ('Cancelling','Confirmed')
          ORDER BY CASE WHEN a.detail->>'user_requested'='true' THEN 0 ELSE 1 END,a.id FOR UPDATE OF a SKIP LOCKED LIMIT 1""",(EVENT,));record=cur.fetchone()
        if not record:return None
        # A pending pre-upgrade handoff may still contain the legacy XML payload.
        if not str(record['detail'].get('prompt', '')).startswith('AUTO EDITIONS '):
            record['detail']['prompt'] = prompt(record, record['detail'])
        d={**record['detail'],'state':'Codex repairing','handoff_token':str(uuid.uuid4()),'handoff_started':datetime.now(timezone.utc).isoformat(),'message':'Edition Companion submitted the PSD diagnosis to Codex.'}
        from auto_editions_role_evidence import resolution
        entry = resolution(d.get('source')) or {}
        d.update(handoff_checkpoint=record['updated_at'].isoformat(), handoff_proof=_layer_proof(entry),
                 awaiting_filter_backing=bool(entry.get('exact_role_ids') and not entry.get('filter_backing')
                    and 'neural filter' in str(record['reason']).lower()))
        cur.execute('UPDATE auto_edition_onboarding_audit SET detail=%s::jsonb WHERE id=%s',(encode(d),record['id']))
        return {k:d[k] for k in ('request_id','product_gid','prompt','handoff_token')}

def returned(connect,pid,request_id,token,ok,message=''):
    from orders_artwork_repair import public_message
    diagnostic=public_message(message)
    with connect() as conn,conn.cursor() as cur:
        cur.execute("SELECT id,actor_id,detail FROM auto_edition_onboarding_audit WHERE event=%s AND product_gid=%s AND detail->>'request_id'=%s ORDER BY id DESC LIMIT 1 FOR UPDATE",(EVENT,pid,request_id))
        record=cur.fetchone()
        d=(record or {}).get('detail',{})
        if d.get('request_id')!=request_id or d.get('handoff_token')!=token:raise ValueError('Repair handoff ownership changed.')
        if d.get('state')!='Codex repairing':return # Late/repeated receipt; never reopen a terminal repair.
        cur.execute('SELECT status FROM auto_edition_onboarding WHERE product_gid=%s',(pid,))
        preparing=(cur.fetchone() or {}).get('status') in ('Awaiting preparation','Preparing','Cloud Ready')
        state='Waiting' if ok or preparing else 'Needs help'
        message=('Native preparation resumed; verifying the actual PSD and JPG queue.' if preparing else
            'Codex returned; verifying the actual PSD and JPG queue.' if ok else diagnostic or 'Companion repair failed without a verified result. Review the local repair report.')
        d={**d,'state':state,'message':message,'handoff_message':diagnostic,
           'changed_at':datetime.now(timezone.utc).isoformat()}
        cur.execute('UPDATE auto_edition_onboarding_audit SET detail=%s::jsonb WHERE id=%s',(encode(d),record['id']))

async def action(request):
    from auto_editions_status import actor
    from auto_editions_api import failure,HEADERS
    from starlette.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool
    import files_upload_api as files
    import supabase_backend as db
    try:
        user=await actor(request,write=True);body=await files._json_body(request)
        if set(body)!={'product_gid','request_id','allocation_id'}:raise ValueError('Select one saved edition for repair.')
        result=await run_in_threadpool(globals()['request'],db.connect,body['product_gid'],str(user['id']),body['request_id'],body['allocation_id'])
        return JSONResponse({'ok':True,'repair':result},status_code=202,headers=HEADERS)
    except Exception as error:return failure(error)

async def host(request):
    from auto_editions_onboarding_api import preparation_actor,queue
    from auto_editions_api import failure,HEADERS
    from starlette.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool
    import files_upload_api as files
    try:
        if not request.headers.get('x-sports-cave-preparation-host'):raise PermissionError('Installed Edition Companion required.')
        await preparation_actor(request);body=await files._json_body(request)
        if request.url.path.endswith('repair-claim'):
            if body!={}:raise ValueError('Empty repair claim required.')
            result=await run_in_threadpool(claim,queue().connect)
            return JSONResponse({'repair':result},headers=HEADERS)
        required={'product_gid','request_id','handoff_token','ok'}
        if (set(body) not in (required,required|{'message'}) or type(body['ok']) is not bool
                or not isinstance(body.get('message',''),str) or len(body.get('message',''))>500):raise ValueError('Exact repair receipt required.')
        await run_in_threadpool(returned,queue().connect,body['product_gid'],body['request_id'],body['handoff_token'],body['ok'],body.get('message',''))
        return JSONResponse({'ok':True},headers=HEADERS)
    except Exception as error:return failure(error)

ROUTES=(('/api/auto-editions/repair',action,('POST',)),('/api/auto-editions/onboarding/repair-claim',host,('POST',)),('/api/auto-editions/onboarding/repair-result',host,('POST',)))
