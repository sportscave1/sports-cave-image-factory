"""Administrator onboarding through the existing linked-PSD transfer companion."""
import json
from pathlib import Path
import re
import tempfile
import threading
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse,JSONResponse,FileResponse
import auto_editions as ae
import auto_editions_api as api
import auto_editions_cloud as cloud
import auto_editions_runtime as runtime
from auto_editions_package import MAX_PACKAGE_BYTES,unpack

IMPORT_LOCK=threading.Lock()


def setup_context(allocation_id):
    unit,mapping,metadata,assets=runtime.context(allocation_id)
    if (unit.get('allocation_valid') is not True or unit.get('identity_enforced') is not True
            or unit.get('invalidated_at') or unit.get('status') not in ('assigned','completed','fulfilled')):
        raise ValueError('Choose an existing valid allocation, including a completed order.')
    source=ae.source_identity(unit['shopify_product_gid'],metadata)
    return dict(allocation_id=allocation_id,source=source,
                metadata={k:metadata[k] for k in ('id','rev','content_hash','size','name')},
                number=unit['edition_number'],total=unit['edition_total'],
                variant_id=str(unit.get('shopify_variant_id') or ''),
                product_title=unit.get('product_title',''),variant_title=unit.get('variant_title',''))


async def page(request):
    try:
        await api.actor(request,setup=True);api.allocation(request)
        return HTMLResponse((Path(__file__).parent/'components/auto_editions/setup.html').read_text(),headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def details(request):
    try:
        await api.actor(request,setup=True)
        registry,_=runtime.stores()
        unit,mapping=await run_in_threadpool(registry.unit,api.allocation(request))
        current='';print_spec=None
        try:
            manifest=(await run_in_threadpool(registry.for_unit,unit))['manifest']
            current=ae.fingerprint(manifest)
            from auto_editions_print import describe
            print_spec=describe(unit.get('variant_title',''),manifest)
        except cloud.PreparationBlocked:pass
        candidate=request.query_params.get('preparation_hash','')
        candidate_info=None
        if candidate:
            if not re.fullmatch(r'[a-f0-9]{64}',candidate):raise ValueError('Invalid preparation identity.')
            row=await run_in_threadpool(registry.read,candidate)
            if not row or row['manifest']['source']['product_gid']!=unit['shopify_product_gid']:
                raise ValueError('Preparation does not belong to this product.')
            candidate_info=dict(hash=candidate,dimensions=row['manifest']['dimensions'],
                source_dimensions=row['manifest']['source_dimensions'],upscaled=row['manifest']['upscaled'])
        return JSONResponse(dict(candidate=candidate_info,product_gid=unit['shopify_product_gid'],product_title=unit.get('product_title',''),
            variant_title=unit.get('variant_title',''),variant_id=unit.get('shopify_variant_id'),
            number=unit['edition_number'],total=unit['edition_total'],linked=bool(mapping),
            current_hash=current,template_name=ae.reference_template().get('name','SC_Auto_Editions_Base_Template_V1.psd'),
            print_status='TEST / NOT PRINT READY' if current else 'NOT CONFIGURED',print_spec=print_spec),headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def prepare(request):
    try:
        import files_upload_api as files
        user=await api.actor(request,setup=True,write=True)
        if await files._json_body(request)!={}:raise ValueError('Preparation uses the current linked PSD.')
        ctx=await run_in_threadpool(setup_context,api.allocation(request))
        auth=await run_in_threadpool(files._dropbox_context)
        meta=await run_in_threadpool(files.dropbox_integration.psd_open_metadata,auth['access_token'],ctx['source']['file_id'],include_preview=False)
        if ae.source_identity(ctx['source']['product_gid'],meta)!=ctx['source']:raise ValueError('Source changed. Retry.')
        record=files.NATIVE_TRANSFER_MANAGER.create_psd(access_token=auth['access_token'],root_path=auth['root_path'],user=user,metadata=meta)
        record.v6_setup=dict(context=ctx,actor_id=str(user['id']),session_version=user.get('session_version'),importing=False)
        return JSONResponse(dict(grant=dict(base_url=str(request.base_url).rstrip('/'),ticket=record.ticket,secret=record.secret)),headers=api.HEADERS)
    except Exception as error:return api.failure(error)


def grant_context(request):
    import files_upload_api as files
    if not runtime.enabled():raise PermissionError('Cloud setup is disabled.')
    manager=files.NATIVE_TRANSFER_MANAGER
    with manager._lock:
        record=manager.get(request.query_params.get('ticket'),files._native_transfer_secret(request))
        setup=getattr(record,'v6_setup',None)
        if not setup:raise PermissionError('Administrator preparation grant required.')
        if setup['actor_id']!='legacy-master-admin':
            user=files.os_accounts.DEFAULT_STORE.get_user(setup['actor_id'])
            if not user or str(user.get('session_version'))!=str(setup['session_version']):
                raise PermissionError('Administrator session changed.')
            cloud.require_access(user,setup=True)
    if setup['context'].get('automatic'):
        from auto_editions_onboarding_api import product_context
        if setup.get('host_token_hash'):
            from auto_editions_onboarding_api import queue,host_account
            with queue().connect() as conn,conn.cursor() as cur:
                cur.execute('''SELECT * FROM auto_edition_preparation_hosts WHERE token_hash=%s
                    AND revoked_at IS NULL AND expires_at>now()''',(setup['host_token_hash'],))
                host=cur.fetchone()
                if not host:raise PermissionError('Preparation host was revoked.')
                host_account(host)
        current=product_context(setup['context']['product_gid'],setup['context']['lease_token'])
    else:
        current=setup_context(setup['context']['allocation_id'])
    if current!=setup['context']:raise ValueError('Linked source or allocation changed during preparation.')
    return setup


async def context(request):
    try:
        setup=await run_in_threadpool(grant_context,request)
        return JSONResponse(setup['context'],headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def package(request):
    intake_ready=False
    acquired=False
    setup=None
    import time
    started=time.monotonic();timings={}
    correlation=request.headers.get('x-sc-transfer-id','')
    if not re.fullmatch('[a-f0-9]{32}',correlation):correlation=__import__('uuid').uuid4().hex
    timings['correlation_id']=correlation
    request_id=request.headers.get('x-sc-request-id','')
    timings['request_id']=request_id if re.fullmatch('[a-f0-9]{32}',request_id) else __import__('uuid').uuid4().hex
    try:
        setup=await run_in_threadpool(grant_context,request)
        timings['authentication_context_seconds']=round(time.monotonic()-started,6)
        acquired=IMPORT_LOCK.acquire(blocking=False)
        if not acquired:
            # Contention is temporary, not a source/ownership conflict. Do not
            # consume the grant or read/publish any of this package's body.
            return JSONResponse(dict(ok=False,code='preparation_verifier_busy',retryable=True,
                error='Another preparation is being verified. Retry shortly.'),
                status_code=503,headers={**api.HEADERS,'Retry-After':'30'})
        if setup.get('imported'):raise ValueError('This preparation grant was already used.')
        with tempfile.TemporaryDirectory(prefix='sc-edition-import-') as folder:
            root=Path(folder);archive=root/'package.zip'
            size=0;receive_started=time.monotonic();first_body=None
            with archive.open('xb') as output:
                async for block in request.stream():
                    if block and first_body is None:first_body=time.monotonic()
                    size+=len(block)
                    if size>MAX_PACKAGE_BYTES:raise ValueError('Preparation transfer exceeds its limit.')
                    output.write(block)
            body_complete=time.monotonic()
            timings.update(handler_to_first_body_seconds=round((first_body or body_complete)-started,6),
                body_receive_seconds=round(body_complete-receive_started,6),
                first_body_to_complete_seconds=round(body_complete-(first_body or body_complete),6),
                server_received_bytes=size)
            timings['receive_seconds']=round(time.monotonic()-started,3)
            timings['package_bytes']=size
            result=await import_archive(archive,setup,lambda:grant_context(request),started,timings)
            cleanup_started=time.monotonic()
        timings['temporary_cleanup_seconds']=round(time.monotonic()-cleanup_started,6)
        timings['handler_total_seconds']=round(time.monotonic()-started,6)
        return JSONResponse(result,headers={**api.HEADERS,'X-SC-Transfer-ID':correlation,'X-SC-Received-Bytes':str(size),
            'X-SC-Handler-Seconds':str(timings['handler_total_seconds']),
            'X-SC-Body-Receive-Seconds':str(timings['first_body_to_complete_seconds']),
            'X-SC-Body-Wait-Seconds':str(round((first_body or body_complete)-receive_started,6))})
    except Exception as error:
        if acquired and isinstance(error,ValueError) and setup and setup['context'].get('reset_id'):
            try:
                from auto_editions_onboarding_api import queue
                ctx=setup['context']
                await run_in_threadpool(queue().checkpoint,ctx['product_gid'],ctx['lease_token'],setup['actor_id'],
                    'Blocked',str(error) if isinstance(error,ValueError) else 'Replacement verification failed. The working design is retained.')
            except Exception:pass # Existing bounded lease recovery retains ownership.
        return api.failure(error)
    finally:
        if acquired:IMPORT_LOCK.release()


async def import_archive(archive,setup,revalidate,started,timings,expected=None):
    import time
    intake_ready=False
    verification_job=None
    assets_root=archive.parent/'assets';assets_root.mkdir()
    size=archive.stat().st_size
    if not timings.get('resumable_protocol'):timings['receive_seconds']=round(time.monotonic()-started,3)
    phase=time.monotonic()
    timings['package_bytes']=size
    if not timings.get('resumable_protocol'):timings['receive_mib_s']=round(size/1024**2/max(timings['receive_seconds'],.000001),4)
    ctx=setup['context']
    async def progress(stage):
        if ctx.get('automatic'):
            from auto_editions_onboarding_api import queue
            try:await run_in_threadpool(queue().import_progress,ctx['product_gid'],ctx['lease_token'],stage)
            except Exception:__import__('logging').getLogger(__name__).warning('preparation_progress_unavailable stage=%s',stage)
    await progress('Validating')
    manifest,proofs=await run_in_threadpool(unpack,archive,assets_root,ctx['source'],ctx['number'],ctx['total'],resumable=bool(timings.get('resumable_protocol')))
    from auto_editions_preparation_geometry import for_context,matches
    if for_context(manifest['source_dimensions'],ctx)['references'] and not matches(manifest,ctx):
        raise ValueError('Preparation target or policy changed; prepare the current proportional master again.')
    if expected is not None and ae.fingerprint(manifest)!=expected:raise ValueError('Bound preparation fingerprint differs; publication refused.')
    if ctx.get('reset_id') and manifest.get('reset_request_id')!=ctx['reset_id']:
        raise ValueError('Reset requires an updated companion and a fresh Photoshop preparation.')
    timings['validation_seconds']=round(time.monotonic()-phase,3);phase=time.monotonic()
    assets=runtime.storage()
    await progress('Publishing')
    receipts=await run_in_threadpool(assets.publish_preparation,manifest,assets_root)
    timings['dropbox_upload_seconds']=round(time.monotonic()-phase,3);phase=time.monotonic()
    timings.update({k:v for k,v in getattr(assets,'timings',{}).items() if k.startswith('prepared_')})
    timings['dropbox_publish_mib_s']=round(timings.get('prepared_upload_bytes',0)/1024**2/max(timings['dropbox_upload_seconds'],.000001),4)
    await run_in_threadpool(revalidate)
    timings['source_revalidation_seconds']=round(time.monotonic()-phase,6);phase=time.monotonic()
    registry,_=runtime.stores()
    digest=await run_in_threadpool(registry.save,manifest,proofs,receipts,setup['actor_id'])
    timings['database_save_seconds']=round(time.monotonic()-phase,3)
    timings['total_before_checkpoint_seconds']=round(time.monotonic()-started,3)
    phase=time.monotonic()
    if ctx.get('automatic'):
        from auto_editions_onboarding_api import queue,host_account
        imported_state=await run_in_threadpool(queue().imported_state,ctx['product_gid'],digest,ctx['source'])
        verification_job=await run_in_threadpool(queue().checkpoint,ctx['product_gid'],ctx['lease_token'],setup['actor_id'],
            imported_state,'Existing exact preparation approval retained.' if imported_state=='Cloud Ready' else
            'Technical verification pending.' if __import__('auto_editions_technical').enabled() else
            'Prepared and pixel-verified; visual quality review required before Cloud Ready.',digest=digest,metrics=timings,
            reserve_technical=__import__('auto_editions_technical').enabled())
    setup['imported']=digest
    from product_upload_services import enabled as intake_enabled
    if ctx.get('automatic') and intake_enabled():
        from product_upload_readiness import complete
        intake_ready=await run_in_threadpool(complete,registry.connect,ctx['product_gid'])
    # Optional derived cache only, after durable import/checkpoint. The
    # existing bounded preview pool retains private local file links.
    try:
        from auto_editions_review_thumbnails import ReviewBuildStore,schedule_prepared
        schedule_prepared(dict(hash=digest,manifest=manifest,proofs=proofs,receipts=receipts),
                          assets_root,ReviewBuildStore(registry.connect))
    except Exception:
        __import__('logging').getLogger(__name__).warning('review_thumbnail_pending preparation=%s',digest)
    timings['database_checkpoint_seconds']=round(time.monotonic()-phase,3)
    # Disabled by default. Reuse the exact imported files and fresh cloud
    # receipts; never regenerate or upload during visual reconciliation.
    from auto_editions_visual import enabled as visual_enabled
    if ctx.get('automatic') and __import__('auto_editions_technical').enabled():
        from auto_editions_technical import Technical
        # Return the durable receipt without holding HTTP through verification.
        # The private snapshot survives scratch cleanup; the SQL reservation
        # prevents a competing cloud verifier. Process loss uses normal recovery.
        if verification_job:
            from auto_editions_verification_handoff import schedule
            service=Technical(registry.connect)
            try:
                scheduled=await run_in_threadpool(schedule,service,assets,verification_job,manifest,assets_root)
            except Exception:
                scheduled=False
                __import__('logging').getLogger(__name__).exception('technical_handoff_deferred preparation=%s',digest)
            if not scheduled:
                await run_in_threadpool(service.fail,verification_job,'Local verification busy; retained cloud assets queued.',True)
            timings['technical_verification_handoff']='local' if scheduled else 'durable_recovery'
    elif ctx.get('automatic') and visual_enabled():
        visual_started=time.monotonic()
        try:
            from auto_editions_visual_store import Visual
            from auto_editions_onboarding_api import queue
            await run_in_threadpool(Visual(queue().connect).run_one,assets,pid=ctx['product_gid'],local_root=assets_root)
        except Exception:
            # The already-durable import must remain recoverable. The
            # existing discovery worker retries missing visual evidence.
            __import__('logging').getLogger(__name__).warning('automatic_visual_pending preparation=%s',digest)
        timings['automatic_visual_seconds']=round(time.monotonic()-visual_started,3)
    timings['total_seconds']=round(time.monotonic()-started,3)
    final_status_started=time.monotonic()
    response_status='Cloud Ready' if intake_ready else 'Uploading' if __import__('auto_editions_technical').enabled() else 'Awaiting visual approval'
    if ctx.get('automatic') and (__import__('auto_editions_technical').enabled() or visual_enabled()):
        # Report the durable exact-hash decision, never infer success from a
        # completed comparison call or fabricate a human approval.
        try:
            if await run_in_threadpool(queue().imported_state,ctx['product_gid'],digest,ctx['source'])=='Cloud Ready':response_status='Cloud Ready'
        except Exception:pass
    timings['final_status_seconds']=round(time.monotonic()-final_status_started,6)
    timings['handler_total_seconds']=round(time.monotonic()-started,6)
    return dict(preparation_hash=digest,status=response_status,uploaded=True,
                verification_pending=response_status=='Uploading',print_ready=False,timings=timings)


async def approve(request):
    try:
        import files_upload_api as files
        user=await api.actor(request,setup=True,write=True)
        body=await files._json_body(request)
        if set(body)!={'preparation_hash','expected_hash','confirm_test_layout'} or body['confirm_test_layout'] is not True:
            raise ValueError('Confirm the artwork, plaque placement and exact variant for TEST use.')
        registry,_=runtime.stores()
        record=await run_in_threadpool(registry.read,body['preparation_hash'])
        if not record:raise ValueError('Prepare this design first.')
        unit,mapping,meta,_=await run_in_threadpool(runtime.context,api.allocation(request))
        approval=dict(actor_id=str(user['id']),preparation_hash=body['preparation_hash'],pixel_exact=True,visual_approved=True)
        cloud.confirmed_job(unit,mapping,meta,dict(manifest=record['manifest'],approval=approval,
                            variant_ids=[str(unit.get('shopify_variant_id') or '')]))
        await run_in_threadpool(registry.approve,body['preparation_hash'],unit,str(user['id']),body['expected_hash'])
        return JSONResponse(dict(status='TEST READY',print_ready=False),headers=api.HEADERS)
    except Exception as error:return api.failure(error)


async def preview(request):
    folder=None
    try:
        await api.actor(request,setup=True)
        digest=request.query_params.get('preparation_hash','')
        if not re.fullmatch(r'[a-f0-9]{64}',digest):raise ValueError('Invalid preparation identity.')
        registry,_=runtime.stores();record=await run_in_threadpool(registry.read,digest)
        unit,mapping,meta,assets=await run_in_threadpool(runtime.context,api.allocation(request))
        if not record or record['manifest']['source']!=ae.source_identity(unit['shopify_product_gid'],meta):
            raise ValueError('Preview does not match the linked source.')
        manifest=record['manifest'];folder=tempfile.TemporaryDirectory(prefix='sc-edition-preview-')
        root=Path(folder.name)
        def render():
            for asset in [manifest['master'],manifest['patches'][str(unit['edition_number'])]]:
                assets.fetch(digest,asset,root/asset['name'])
            ae.render_jpg(manifest,root,unit['edition_number'],root/'preview.jpg')
        await run_in_threadpool(render)
        return FileResponse(root/'preview.jpg',media_type='image/jpeg',headers=api.HEADERS,background=BackgroundTask(folder.cleanup))
    except Exception as error:
        if folder:folder.cleanup()
        return api.failure(error)


ROUTES=(('/auto-editions/setup',page,('GET',)),('/api/auto-editions/details',details,('GET',)),
        ('/api/auto-editions/prepare',prepare,('POST',)),('/api/auto-editions/context',context,('GET',)),
        ('/api/auto-editions/package',package,('POST',)),('/api/auto-editions/approve',approve,('POST',)),
        ('/api/auto-editions/preview',preview,('GET',)))

# Existing route registration imports this tuple; no parallel upload service.
from companion_package_api import ROUTES as RESUMABLE_ROUTES
from companion_acceptance import ROUTES as ACCEPTANCE_ROUTES
ROUTES=ROUTES+RESUMABLE_ROUTES+ACCEPTANCE_ROUTES
