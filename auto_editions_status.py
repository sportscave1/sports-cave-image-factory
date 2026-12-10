"""Small authoritative Edition Ops status snapshots; no Dropbox/Shopify I/O."""
from datetime import datetime,timezone
import re
import time
import json
import hashlib
import hmac
import os
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse,JSONResponse
import auto_editions_api as api
import auto_editions_runtime as runtime
from auto_editions_onboarding_store import Queue

LABELS=('Not Connected','Connect','Queued','Deferred','Preparing','Review','Needs Review','Cloud Ready','Production Ready','Needs Repair','Failed','Unavailable','Uploading','Recovering','Not Mapped')
ICONS=dict(zip(LABELS,('○','↗','◷','–','↻','◇','◇','✅','✅','⚒','!','?')))

ICONS['Cancelling'+chr(8230)]=chr(8635)
LABELS+=('Cancelling'+chr(8230),)
ICONS.update(Uploading=chr(8593),Recovering=chr(8635))


def labels():
    if __import__('auto_editions_technical').enabled():return ('Not Mapped','Uploading','Cloud Ready','Repair','Repairing')
    from auto_editions_quality import enabled as quality_enabled
    from auto_editions_v17 import enabled as continuous
    hidden=('Review','Cloud Ready') if quality_enabled() else ('Review','Production Ready') if continuous() else ('Needs Review','Production Ready')
    from product_upload_services import enabled as intake_enabled
    if intake_enabled():hidden=tuple(label for label in hidden if label!='Cloud Ready')
    return tuple(dict.fromkeys('Repair' if label in ('Review','Needs Review','Needs Repair','Failed') else label for label in LABELS if label not in hidden))+('Repairing',)


CHECKPOINTS={'queued':'Queued','mapping_confirmed':'Mapping saved','claimed':'Companion claimed',
    'Preparing':'Preparing','Blocked':'Preparation paused','Cloud Ready':'Cloud Ready',
    'Needs PSD Repair':'PSD repair required','visual_quality_approved':'Visual review approved',
    'preparation_metrics':'Preparation uploaded','priority':'Priority updated','retry':'Retry queued','prepare_now':'Prepare Now queued'}
CHECKPOINTS['automatic_visual_assessment']='Automatic visual assessment'
CHECKPOINTS['reset_cleared']='Reset — manually Add PSD'

# Repair identity is ordered by id, independently of checkpoint timestamps.
# Share that lookup across the requested products instead of sorting per row.
SINGLE_REPAIR_SQL="""SELECT w.pid AS product_gid,
 (SELECT detail FROM auto_edition_onboarding_audit WHERE product_gid=w.pid
  AND event='edition_repair_request' ORDER BY id DESC LIMIT 1) AS detail
 FROM requested w"""
BATCH_REPAIR_SQL="""SELECT latest.product_gid,a.detail
 FROM (SELECT product_gid,max(id) AS id FROM auto_edition_onboarding_audit
       WHERE event='edition_repair_request' GROUP BY product_gid) latest
 JOIN LATERAL (SELECT detail FROM auto_edition_onboarding_audit
               WHERE id=latest.id LIMIT 1) a ON true
 WHERE latest.product_gid IN (SELECT pid FROM requested)"""
SQL="""WITH requested AS MATERIALIZED (SELECT unnest(%s::text[]) AS pid),
 latest_repairs AS MATERIALIZED ({repairs})
 SELECT w.pid AS product_gid,m.dropbox_file_id,q.file_id,q.status,q.priority,
 q.preparation_hash,q.source,q.reason,q.attempts,q.lease_until,q.updated_at,
 EXISTS(SELECT 1 FROM auto_edition_preparation_hosts h WHERE h.revoked_at IS NULL AND h.expires_at>now() AND h.last_seen_at>now()-interval '150 seconds') AS companion_connected,
 p.edition_total AS product_total,prep.manifest->'source' AS prepared_source,
 prep.manifest->'edition_total' AS prepared_total,prep.hash AS stored_hash,
 proof.pixel_exact,proof.outside_exact,proof.bound,
 approval.approved,approval.hash_count,a.event AS checkpoint,a.created_at AS checkpoint_at,
 {receipts} AS receipts_valid,{observed} AS observed_source,to_jsonb(q)->'replacement' AS replacement,to_jsonb(q)->'reset_cancellation' AS reset_cancellation,
 repair.detail AS repair_detail {quality_select} {visual_select} {technical_select}
 FROM requested w
 LEFT JOIN latest_repairs repair ON repair.product_gid=w.pid
 LEFT JOIN product_psd_mappings m ON m.shopify_product_gid=w.pid
 LEFT JOIN auto_edition_onboarding q ON q.product_gid=w.pid
 LEFT JOIN edition_products p ON COALESCE(NULLIF(p.shopify_product_gid,''),
   CASE WHEN p.shopify_product_id ~ '^[0-9]+$' THEN 'gid://shopify/Product/'||p.shopify_product_id ELSE p.shopify_product_id END)=w.pid
 LEFT JOIN auto_edition_preparations prep ON prep.hash=q.preparation_hash
 LEFT JOIN LATERAL (SELECT
   bool_or((value->>'pixel_exact')='true') AS pixel_exact,
   bool_or((value->>'outside_number_exact')='true') AS outside_exact,
   bool_and(COALESCE(value->>'preparation_hash'=prep.hash,false)) AS bound
   FROM jsonb_array_elements(CASE WHEN jsonb_typeof(prep.proofs)='array' THEN prep.proofs ELSE '[]'::jsonb END)) proof ON true
 LEFT JOIN LATERAL (SELECT count(DISTINCT l.preparation_hash) AS hash_count,
   bool_or(l.preparation_hash=q.preparation_hash
     AND l.approval->>'preparation_hash'=q.preparation_hash
     AND COALESCE(l.approval->>'actor_id','')<>''
     AND l.approval->>'visual_approved'='true' AND l.approval->>'pixel_exact'='true'
     AND l.approval->>'test_only'='true') AS approved
   FROM auto_edition_layouts l WHERE l.product_gid=w.pid) approval ON true
 LEFT JOIN LATERAL (SELECT event,created_at FROM auto_edition_onboarding_audit
   WHERE product_gid=w.pid ORDER BY created_at DESC,id DESC LIMIT 1) a ON true
 {inventory}
 {quality_join}
 {technical_join}
 {visual_join}
"""


def identity(value):
    if not re.fullmatch(r'gid://shopify/Product/[1-9][0-9]*',str(value or '')):
        raise ValueError('An exact product identity is required.')
    return value


def reason(value):
    text=' '.join(str(value or '').split())[:240]
    # Checkpoint failure text is never a channel for paths or credentials.
    if re.search(r'[A-Za-z][A-Za-z0-9+.-]*://|[A-Za-z]:[\\/]|(?:^|[\s:=(])/|token|password|secret|credential|Bearer\s|shpat_|sk_live|ghp_|\b[A-Za-z0-9_+-]{40,}\b',text,re.I):
        return 'Preparation needs attention. Technical details are retained in the server log.'
    return text


def unavailable(pid):
    return dict(product_gid=pid,status='Unavailable',icon='?',reason='Authoritative status unavailable. Retry refresh.',
                checkpoint='',checkpoint_at=None,preparation_hash=None,actions=[])


def project(row, *, writable=False, now=None, evidence=False):
    """Conservative states: no inferred connection, approval or print readiness."""
    now=now or datetime.now(timezone.utc)
    pid=row['product_gid'];status=row.get('status');digest=row.get('preparation_hash')
    state='Not Connected';why='';actions=[]
    mapped=row.get('dropbox_file_id')
    source=row.get('prepared_source') if isinstance(row.get('prepared_source'),dict) else {}
    valid=(row.get('stored_hash')==digest and bool(digest) and row.get('source')==row.get('prepared_source')
        and source.get('file_id')==mapped
        and source.get('product_gid')==pid
        and type(row.get('product_total')) is int and 1<=row['product_total']<=1000
        and row.get('prepared_total')==row.get('product_total')
        and bool(re.fullmatch(r'[a-f0-9]{64}',str(digest or '')))
        and bool(re.fullmatch(r'[a-f0-9]+',str(source.get('revision') or '')))
        and bool(re.fullmatch(r'[a-f0-9]{64}',str(source.get('content_hash') or '')))
        and row.get('pixel_exact') is True and row.get('outside_exact') is True and row.get('bound') is True)
    observed=row.get('observed_source')
    if observed and observed!=row.get('prepared_source'):valid=False
    from auto_editions_technical import enabled as technical_enabled,project as technical_project
    if technical_enabled():
        return technical_project(row,valid,bool(valid and row.get('receipts_valid')),writable=writable,now=now)
    automatic=False
    from auto_editions_visual import enabled as visual_enabled,current_identity as visual_current
    intake_technical=False
    if row.get('intake_approval') and row.get('intake_manifest'):
        from product_upload_readiness import current as intake_current
        if intake_current(row['intake_approval'],row['intake_manifest']):
            intake_technical=True
            row=dict(row,approved=True)
    if visual_enabled() and row.get('automatic_approval'):
        automatic=visual_current(row['automatic_approval'],digest,dict(source=source,dimensions=row.get('visual_dimensions'),edition_total=row.get('prepared_total'),colour_evidence=row.get('visual_colour')))
        row=dict(row,approved=row.get('approved') is True or automatic)
    if mapped:
        if not row.get('file_id'):
            state='Connect';why='Verified PSD has no onboarding checkpoint.';actions=['connect']
        elif row['file_id']!=mapped:
            state='Failed';why='Onboarding refers to a different mapping. Administrator review required.'
        elif status=='Awaiting preparation':
            state='Deferred' if row.get('priority',0)==0 else 'Recovering' if str(row.get('reason','')).startswith('Recovering') else 'Queued';actions=['prepare-now']
            from auto_editions_v17 import enabled as continuous
            if continuous():
                if type(row.get('product_total')) is not int or not 1<=row['product_total']<=1000:
                    state='Needs Repair';why='A valid product edition limit is required.';actions=[]
                elif digest:
                    state='Needs Review';why='A retained preparation needs checkpoint review.';actions=['review']
                elif state=='Deferred':state='Queued'
        elif status=='Preparing':
            lease=row.get('lease_until')
            if isinstance(lease,str):lease=datetime.fromisoformat(lease.replace('Z','+00:00'))
            if not lease or lease<=now:
                state='Failed';why='Companion lease expired. Durable worker recovery is pending.'
            else:
                state='Uploading' if row.get('reason')=='Uploading' else 'Recovering' if row.get('reason')=='Recovering' else 'Preparing'
                seen=row.get('updated_at')
                if isinstance(seen,str):seen=datetime.fromisoformat(seen.replace('Z','+00:00'))
                if seen and (now-seen).total_seconds()>150:
                    state='Recovering';why='Companion heartbeat is stale; waiting for owned lease recovery.'
        elif status=='Needs PSD Repair':state='Needs Repair';why=reason(row.get('reason'));actions=['retry'] if not digest else []
        elif digest:
            if not valid:state='Failed';why='Preparation differs from current source, edition limit or validation proofs. Review required.'
            elif status=='Cloud Ready' and row.get('approved') is True and row.get('hash_count')==1:state='Cloud Ready'
            elif status=='Blocked' and not row.get('approved'):state='Review';why='Prepared artwork requires visual approval.';actions=['review']
            else:state='Failed';why='Preparation approval or checkpoint is inconsistent. Administrator review required.'
        elif status=='Blocked':
            state='Failed';why=reason(row.get('reason')) or 'Preparation is blocked.';actions=['retry']
        else:state='Failed';why='Onboarding checkpoint requires administrator review.'
    # Missing/uncertain colour evidence is a review decision, not proof of PSD damage.
    if status in ('Blocked','Needs PSD Repair') and not digest:
        from worker_diagnostics import explain
        if explain(row.get('reason'))['code'] in ('PROFILE_MISSING','COLOUR_POLICY_PENDING','PROFILE_INSPECTOR_FAILURE','COLOUR_INCOMPATIBLE','ICC_MISMATCH'):
            state='Needs Review';why=reason(row.get('reason'));actions=['colour-review']
    if visual_enabled() and row.get('automatic_approval') and not automatic and valid and state=='Failed':
        state='Needs Review';why='Automatic visual evidence expired or its owner policy changed; recheck required.';actions=['review']
    from auto_editions_quality import enabled as quality_enabled,current_certificate,standards,standard_for
    if quality_enabled() and not intake_technical and digest and valid and state in ('Review','Cloud Ready'):
        check=row.get('quality_assessment')
        if check and row.get('quality_fresh') and current_certificate(check,row.get('quality_manifest') or {},standards()):
            state='Production Ready';why='Validated supplier assets for the approved variant scope.';actions=[]
        elif check and row.get('quality_fresh') and check.get('status') in ('Failed','Needs Repair'):
            state=check['status'];why=reason(check.get('reason'));actions=['recheck']
        elif not row.get('quality_fresh') and standard_for(row.get('quality_manifest') or {},standards()):
            state='Preparing';why='Automatic production validation is pending.';actions=[]
        elif state in ('Review','Cloud Ready'):
            state='Needs Review';why=reason((check or {}).get('reason')) or 'Artwork or supplier evidence requires review.'
            actions=['review']+(['recheck'] if check else [])
    reset=row.get('replacement') or {}
    if reset.get('manual_required') and not mapped:
        state='Not Connected';why='Reset; manually Add the PSD to start again.';actions=[]
    from auto_editions_discovery import enabled as discovery_enabled
    if reset.get('stage') in ('Discovering','Queued','Preparing','Failed'):
        state={'Discovering':'Queued','Queued':'Queued','Preparing':'Preparing','Failed':reset.get('failure_status','Failed')}[reset['stage']]
        why=reason(reset.get('reason')) or ('Verifying the original PSD.' if reset['stage']=='Discovering' else '')
        actions=[]
    from auto_editions_v17 import enabled as continuous
    uploaded=bool(valid and row.get('receipts_valid'))
    if continuous():
        if state=='Review':state='Needs Review'
        if digest and state in ('Cloud Ready','Production Ready','Needs Review') and not uploaded:
            state='Needs Review';why='Recorded upload receipts are incomplete or inconsistent; verify retained assets.';actions=['review']
    assessment=row.get('visual_assessment') or {}
    if valid and state in ('Review','Needs Review','Cloud Ready') and visual_enabled():
        if automatic:why=why or 'Auto Approved: exact source and reference evidence verified. Supplier certification remains separate.'
        elif assessment and row.get('approved') is not True and assessment.get('status')!='Auto Approved':
            state='Failed' if assessment.get('status')=='Failed' else 'Needs Review'
            why=reason(assessment.get('reason')) or 'Automatic visual evidence requires review.'
    cancellation=row.get('reset_cancellation') or {}
    cancelling=cancellation.get('stage') in ('Cancelling','Confirmed')
    if cancelling:
        state='Cancelling'+chr(8230);why='Waiting for Companion to confirm a safe stop. If offline, cancellation stays pending. Reset resumes automatically when confirmed.';actions=[]
    return dict(cancelling=cancelling,approval_status='Auto Approved' if automatic else None if row.get('approved') is True else assessment.get('status') if visual_enabled() else None,
                **({'uploaded':uploaded} if continuous() or evidence else {}),product_gid=pid,status=state,icon=ICONS[state],reason=why,
                reset_allowed=bool(writable and discovery_enabled() and not cancelling and reset.get('stage') not in ('Discovering','Queued','Preparing')),
                mapping_file_id=mapped,
                checkpoint=CHECKPOINTS.get(row.get('checkpoint'),'Checkpoint recorded' if row.get('checkpoint') else ''),
                checkpoint_at=str(row.get('checkpoint_at') or row.get('updated_at') or '') or None,
                preparation_hash=digest,actions=actions if writable else [])


def batch(connect, ids, *, writable=False, evidence=False):
    ids=list(dict.fromkeys(identity(pid) for pid in ids))
    if len(ids)>1000:raise ValueError('Status batch exceeds the Edition Ops limit.')
    if not ids:return {'rows':[],'query_count':0,'duration_ms':0}
    from auto_editions_discovery import enabled
    from auto_editions_quality import enabled as quality_enabled
    observed="jsonb_build_object('product_gid',w.pid,'file_id',i.file_id,'revision',i.metadata->>'rev','content_hash',i.metadata->>'content_hash')"
    from auto_editions_technical import enabled as technical_enabled
    sql=SQL.format(repairs=SINGLE_REPAIR_SQL if len(ids)==1 else BATCH_REPAIR_SQL,
                   observed=f"CASE WHEN i.file_id IS NOT NULL THEN {observed} WHEN c.complete THEN jsonb_build_object('missing',true) END" if enabled() else 'NULL::jsonb',
                   inventory='LEFT JOIN auto_edition_source_inventory i ON i.file_id=m.dropbox_file_id LEFT JOIN auto_edition_discovery_cursor c ON c.id=1' if enabled() else '',
                   receipts=__import__('auto_editions_v17').receipt_sql('prep') if technical_enabled() or __import__('auto_editions_v17').enabled() or evidence else 'NULL::boolean',
                   technical_select=", tc.state AS technical_state,tc.reason AS technical_reason,tc.lease_until AS technical_lease_until,tc.updated_at AS technical_updated_at,prep.manifest->'colour_evidence' AS technical_colour,(SELECT l.approval FROM auto_edition_layouts l WHERE l.product_gid=w.pid AND l.preparation_hash=prep.hash AND l.variant_id='*' AND l.approval->>'method'='auto-editions-technical-v1') AS technical_approval" if technical_enabled() else '',
                   technical_join='LEFT JOIN auto_edition_technical_checks tc ON tc.product_gid=w.pid AND tc.preparation_hash=q.preparation_hash AND tc.checkpoint_at=q.updated_at' if technical_enabled() else '',
                   quality_select=', qc.assessment AS quality_assessment,qc.next_check_at>now() AS quality_fresh,prep.manifest AS quality_manifest' if quality_enabled() and not technical_enabled() else '',
                   quality_join='LEFT JOIN auto_edition_quality_checks qc ON qc.preparation_hash=q.preparation_hash AND qc.product_gid=w.pid' if quality_enabled() and not technical_enabled() else '',
                   visual_select=", CASE WHEN va.detail IS NULL THEN NULL ELSE jsonb_build_object('status',va.detail->'assessment'->>'status','reason',va.detail->'assessment'->>'reason') END AS visual_assessment,prep.manifest->'dimensions' AS visual_dimensions,prep.manifest->'colour_evidence' AS visual_colour,(SELECT l.approval FROM auto_edition_layouts l WHERE l.product_gid=w.pid AND l.preparation_hash=prep.hash AND l.variant_id='*' AND l.approval->>'method'='auto-editions-visual-v1') AS automatic_approval" if __import__('auto_editions_visual').enabled() and not technical_enabled() else '',
                   visual_join="LEFT JOIN (SELECT DISTINCT ON(preparation_hash) preparation_hash,detail FROM auto_edition_setup_audit WHERE event='automatic_visual_assessment' ORDER BY preparation_hash,id DESC) va ON va.preparation_hash=prep.hash" if __import__('auto_editions_visual').enabled() and not technical_enabled() else '')
    start=time.perf_counter()
    from product_upload_services import enabled as intake_enabled
    # Technical projection returns before intake-only approval is considered.
    # Do not transfer every patch manifest for that unused branch on each poll.
    if intake_enabled() and not technical_enabled():
        sql=sql.replace(' FROM requested w', ",prep.manifest AS intake_manifest,(SELECT l.approval FROM auto_edition_layouts l WHERE l.product_gid=w.pid AND l.variant_id='*' AND l.preparation_hash=prep.hash AND l.approval->>'method'='product-upload-technical-v1') AS intake_approval FROM requested w",1)
    with connect() as conn,conn.cursor() as cur:
        cur.execute(sql,(ids,));raw=cur.fetchall()
    groups={pid:[] for pid in ids}
    for row in raw:groups[row['product_gid']].append(dict(row))
    result=[]
    from auto_editions_technical import colour_snapshot
    with colour_snapshot(connect):
        for pid,rows in groups.items():
            if len(rows)!=1:result.append(unavailable(pid))
            else:
                from auto_editions_repair import display
                view=project(rows[0],writable=writable,evidence=evidence)
                result.append(view if evidence else display(view,rows[0].get('repair_detail'),writable=writable))
    return {'rows':result,'companion_connected':any(r.get('companion_connected') for r in raw),'query_count':1+int(technical_enabled() and os.getenv('AUTO_EDITIONS_COLOUR_POLICY_BACKEND')=='audit'),'duration_ms':round((time.perf_counter()-start)*1000,2)}


async def actor(request, *, write=False):
    import files_upload_api as files
    import os_accounts
    user=await run_in_threadpool(files._request_user,request)
    if not os_accounts.can_access_page(user,'Edition Ops'):
        raise PermissionError('Edition Ops access is required.')
    if write:return await api.actor(request,setup=True,write=True)
    return user


def can_write(user):
    import os_accounts
    return runtime.enabled() and os_accounts.is_admin(user) and all(os_accounts.can_access_page(user,p) for p in ('Files','Orders','Edition Ops'))


def signature(data):
    import sc_auth
    key=sc_auth._signing_key(extra_secret=os.getenv('SPORTS_CAVE_AUTH_SECRET','').strip())
    payload=b'sports-cave-edition-status-v1\0'+json.dumps(data,sort_keys=True,separators=(',',':')).encode()
    return hmac.new(key,payload,hashlib.sha256).hexdigest()


def signed(data,user):
    snapshot={'actor_id':str(user.get('id','')),'issued_at':int(time.time())}
    return {**data,'snapshot':snapshot,'signature':signature({**snapshot,'rows':data['rows']})}


def verify_snapshot(value,user,ids):
    try:
        snapshot={**value['snapshot'],'rows':value['rows']}
        if (snapshot['actor_id']!=str(user.get('id','')) or not 0<=time.time()-snapshot['issued_at']<=90
                or not hmac.compare_digest(value['signature'],signature(snapshot))
                or {r['product_gid'] for r in snapshot['rows']}!=set(ids)):
            return None
        return {r['product_gid']:r for r in snapshot['rows']}
    except (KeyError,TypeError,ValueError):return None


def review_operations(connect,data):
    if __import__('auto_editions_technical').enabled():return data
    if not data['rows']:return data
    from auto_editions_bulk_jobs import ReviewJobs
    operations=ReviewJobs(connect).progress('display',product_gids=[r['product_gid'] for r in data['rows']])
    by_id={r['product_gid']:r for r in operations['rows']}
    for row in data['rows']:
        operation=by_id.get(row['product_gid'])
        if not operation or operation['hash']!=row.get('preparation_hash'):continue
        # Authoritative Cloud/Production Ready and repair outcomes always take precedence.
        if row['status'] in ('Review','Needs Review'):
            label={'Pending':'Approving…','Processing':'Approving…','Failed':'Approval Failed','Needs Attention':'Needs Review'}.get(operation['state'])
            if label:row['review_operation']=dict(label=label,state=operation['state'],reason=operation['reason'] or ('Queued for validation' if operation['state']=='Pending' else ''),job_id=operation['job_id'])
    return data


async def statuses(request):
    try:
        import files_upload_api as files
        import supabase_backend as db
        user=await actor(request)
        body=await files._json_body(request)
        if set(body)!={'product_gids'} or not isinstance(body['product_gids'],list):raise ValueError('A bounded product batch is required.')
        data=await run_in_threadpool(batch,db.connect,body['product_gids'],writable=can_write(user))
        data=await run_in_threadpool(review_operations,db.connect,data)
        return JSONResponse(signed(data,user),headers=api.HEADERS)
    except Exception as error:return api.failure(error)


def connect_existing(connect,pid,actor_id):
    """Only a missing checkpoint is recoverable here. Never replace/reset one."""
    identity(pid);queue=Queue(connect)
    if not actor_id:raise PermissionError('An identified administrator is required.')
    with connect() as conn,conn.cursor() as cur:
        cur.execute('LOCK TABLE edition_products IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('LOCK TABLE product_psd_mappings IN SHARE ROW EXCLUSIVE MODE')
        from psd_mapping_store import PostgresMappings
        PostgresMappings.product(cur,pid)
        cur.execute('SELECT dropbox_file_id FROM product_psd_mappings WHERE shopify_product_gid=%s',(pid,))
        mapping=cur.fetchone()
        if not mapping:raise ValueError('Save a verified PSD using the existing Add action first.')
        cur.execute('SELECT file_id FROM auto_edition_onboarding WHERE product_gid=%s FOR UPDATE',(pid,))
        current=cur.fetchone()
        if current:
            if current['file_id']!=mapping['dropbox_file_id']:raise ValueError('Existing checkpoint requires administrator review.')
            return
        queue.enqueue_cursor(cur,pid,mapping['dropbox_file_id'],actor_id)


async def connect_action(request):
    try:
        import files_upload_api as files
        import supabase_backend as db
        user=await actor(request,write=True)
        body=await files._json_body(request)
        if set(body)!={'product_gid'}:raise ValueError('Connect recovers one existing verified mapping.')
        await run_in_threadpool(connect_existing,db.connect,body['product_gid'],str(user['id']))
        return JSONResponse({'ok':True},headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def recheck_action(request):
    try:
        import files_upload_api as files
        import supabase_backend as db
        from auto_editions_quality_store import Quality
        user=await actor(request,write=True)
        body=await files._json_body(request)
        if set(body)!={'product_gid'}:raise ValueError('Recheck validates one existing preparation only.')
        await run_in_threadpool(Quality(db.connect).recheck,identity(body['product_gid']),str(user['id']))
        return JSONResponse({'ok':True},headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def production_readiness(request):
    try:
        import supabase_backend as db
        from auto_editions_quality_store import Quality
        await actor(request)
        result=await run_in_threadpool(Quality(db.connect).readiness,identity(request.query_params.get('product_gid')))
        return JSONResponse(result,headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def reset_action(request):
    try:
        import files_upload_api as files
        import supabase_backend as db
        from auto_editions_cancellation import Cancellation as Reset
        user=await actor(request,write=True)
        body=await files._json_body(request)
        if set(body)!={'product_gid','request_id'}:raise ValueError('Reset selects one design only.')
        stage=await run_in_threadpool(Reset(db.connect).clear,identity(body['product_gid']),body['request_id'],str(user['id']))
        return JSONResponse({'ok':stage!='Cancelling','stage':stage},status_code=202 if stage=='Cancelling' else 200,headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def detail_page(request):
    try:
        await actor(request)
        identity(request.query_params.get('product_gid'))
        return HTMLResponse((Path(__file__).parent/'components/auto_editions/status.html').read_text(encoding='utf-8'),headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def colour_review(request):
    try:
        user=await actor(request,write=request.method=='POST')
        if not can_write(user):raise PermissionError('Colour evidence review requires an authorised administrator.')
        if request.url.path.endswith('/colour-workflows'):
            import supabase_backend as db
            from auto_editions_colour_store import configuration
            config=await run_in_threadpool(configuration,db.read_connection)
            return JSONResponse(dict(workflows=[dict(workflow_id=p['scope']['workflow_id'],profile=p['profile']['description'])
                for p in config['policies'] if p.get('scope') and p['group']==config['default_group']]),headers=api.HEADERS)
        pid=identity(request.query_params.get('product_gid'))
        if request.url.path.endswith('/colour-review'):
            return HTMLResponse((Path(__file__).parent/'components/auto_editions/colour-review.html').read_text(encoding='utf-8'),headers=api.HEADERS)
        import supabase_backend as db
        from auto_editions_colour_review import snapshot,proposal
        if request.method=='POST':
            import files_upload_api as files
            body=await files._json_body(request)
            if request.url.path.endswith(('/colour-approve','/colour-resume')):
                from auto_editions_colour_store import approve_and_resume,resume_existing
                from auto_editions_onboarding_api import queue
                def apply():
                    auth=files._dropbox_context()
                    read=lambda fid:files.dropbox_integration.psd_open_metadata(auth['access_token'],fid,include_preview=False)
                    if request.url.path.endswith('/colour-approve'):
                        return approve_and_resume(queue(),pid,body,str(user['id']),read)
                    if set(body)!={'source'}:raise ValueError('Pinned source required.')
                    return resume_existing(queue(),pid,body['source'],str(user['id']),read)
                return JSONResponse(await run_in_threadpool(apply),headers=api.HEADERS)
            return JSONResponse(await run_in_threadpool(proposal,db.read_connection,pid,body),headers=api.HEADERS)
        value=await run_in_threadpool(snapshot,db.read_connection,pid)
        return JSONResponse(value,headers=api.HEADERS)
    except Exception as error:return api.failure(error)


ROUTES=(('/api/auto-editions/status',statuses,('POST',)),
        ('/auto-editions/colour-review',colour_review,('GET',)),
        ('/api/auto-editions/status/colour',colour_review,('GET',)),
        ('/api/auto-editions/status/colour-workflows',colour_review,('GET',)),
        ('/api/auto-editions/status/colour-proposal',colour_review,('POST',)),
        ('/api/auto-editions/status/colour-approve',colour_review,('POST',)),
        ('/api/auto-editions/status/colour-resume',colour_review,('POST',)),
        ('/api/auto-editions/status/connect',connect_action,('POST',)),
        ('/api/auto-editions/status/recheck',recheck_action,('POST',)),
        ('/api/auto-editions/status/production-readiness',production_readiness,('GET',)),
        ('/api/auto-editions/status/reset',reset_action,('POST',)),
        ('/auto-editions/status',detail_page,('GET',)))
