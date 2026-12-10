"""Cookie-authenticated cloud downloads. No companion or allocation mutations."""
import json
import asyncio
import re
from pathlib import Path
import tempfile
import time
import logging

from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse,JSONResponse,FileResponse,RedirectResponse
import auto_editions as ae
import auto_editions_cloud as cloud
import auto_editions_runtime as runtime
from auto_editions_jobs import failure_details

HEADERS={'Cache-Control':'private, no-store','Referrer-Policy':'no-referrer',
         'X-Content-Type-Options':'nosniff','X-Frame-Options':'SAMEORIGIN'}


async def actor(request,*,setup=False,write=False):
    import files_upload_api as files
    if not runtime.enabled():raise cloud.PreparationBlocked('Cloud editions are not enabled.')
    if write and (not request.headers.get('origin') or not files._same_origin(request)):
        raise PermissionError('Request origin rejected.')
    user=await run_in_threadpool(files._request_user,request)
    cloud.require_access(user,setup=setup)
    return user


def failure(error):
    known=isinstance(error,(ValueError,PermissionError))
    return JSONResponse({'ok':False,'error':str(error) if known else 'Auto Editions is temporarily unavailable. Retry shortly.'},
                        status_code=403 if isinstance(error,PermissionError) else 409 if known else 503,headers=HEADERS)


def allocation(request):
    value=request.query_params.get('allocation_id','')
    if not value.isdigit() or int(value)<=0:raise ValueError('Open an allocated order unit from Orders.')
    return int(value)


async def page(request):
    try:
        await actor(request);allocation(request)
        return HTMLResponse((Path(__file__).parent/'components/auto_editions/download.html').read_text(encoding='utf-8'),headers=HEADERS)
    except Exception as error:return failure(error)


async def start(request):
    started=time.monotonic();timings={}
    try:
        import files_upload_api as files
        user=await actor(request,write=True)
        timings['authentication_ms']=round((time.monotonic()-started)*1000,3);phase=time.monotonic()
        if await files._json_body(request)!={}:raise ValueError('Edition numbers are read from the saved allocation.')
        job,_=await run_in_threadpool(runtime.job_for,allocation(request))
        timings['request_identity_ms']=round((time.monotonic()-phase)*1000,3);phase=time.monotonic()
        job['request_timings']=timings.copy()
        _,jobs=runtime.stores()
        row=await run_in_threadpool(jobs.enqueue,job,str(user['id']))
        timings['enqueue_ms']=round((time.monotonic()-phase)*1000,3)
        runtime.start_worker()
        timings['request_total_ms']=round((time.monotonic()-started)*1000,3)
        return JSONResponse({'ok':True,'job_id':row['id'],'status':row['status'],'test_only':not bool(job.get('production')),'timings':timings},headers=HEADERS)
    except Exception as error:return failure(error)


async def current(request):
    await actor(request)
    job,assets=await run_in_threadpool(runtime.job_for,allocation(request))
    if request.query_params.get('job_id')!=job['id']:raise ValueError('Allocation or artwork changed. Generate again.')
    _,jobs=runtime.stores()
    row=await run_in_threadpool(jobs.read,job['id'])
    if not row:raise ValueError('Generation request is unavailable.')
    return job,assets,row


async def status(request):
    try:
        job,_,row=await current(request)
        runtime.start_worker()
        return JSONResponse({'ok':True,'status':row['status'],'error_code':row['error_code'],
                             **failure_details(row),
                             'filename':row['result']['filename'] if row['status']=='Ready' else None,
                             'resolution_info':resolution_information(job,row),
                             'test_only':row.get('result',{}).get('test_only',True) if row.get('result') else True},headers=HEADERS)
    except Exception as error:return failure(error)


def resolution_information(job,row):
    # Read existing metadata only. Never affects renderer, download or readiness.
    from auto_editions_resolution import for_job
    return for_job(job,row.get('result') or {}) if row and row.get('status')=='Ready' else None


def download_feedback(request,response,outcome):
    # Native attachment downloads have no reliable iframe load/completion event.
    # This attempt-scoped receipt acknowledges response headers only, never saving.
    token=request.query_params.get('download_token','')
    if re.fullmatch(r'[a-f0-9]{32}',token):
        response.set_cookie('sc-jpg-'+token,outcome,max_age=120,path='/',
                            secure=request.url.scheme=='https',httponly=False,samesite='strict')
    return response


async def download(request):
    folder=None
    started=time.monotonic();timings={}
    try:
        user,job,assets,row=await stored_current(request,with_user=True)
        timings['download_auth_identity_ms']=round((time.monotonic()-started)*1000,3);phase=time.monotonic()
        if row['status']!='Ready':raise ValueError('The JPG is not ready yet.')
        _,jobs=runtime.stores()
        # Permanent archives are already pinned. Older expiring outputs still
        # require the atomic retention fence before bytes can be served.
        if row['result'].get('retained') is not True:
            await run_in_threadpool(jobs.retain,job['id'],str(user['id']))
        timings['retain_database_ms']=round((time.monotonic()-phase)*1000,3)
        result=row['result'];output=result['output']
        preview=request.query_params.get('preview')=='1'
        if preview:
            from orders_preview import cached
            small=cached(output['sha256'])
            if small.is_file():
                await run_in_threadpool(assets.verify_output,output)
                return FileResponse(small,media_type='image/jpeg',headers=HEADERS)
            if isinstance(assets,cloud.DropboxAssets):
                # Never transfer the print-sized original to render the drawer.
                data=await run_in_threadpool(assets.output_preview,output)
                await stored_current(request,assets=assets)
                from io import BytesIO
                from orders_preview import create
                small=await run_in_threadpool(create,BytesIO(data),output['sha256'])
                elapsed=(time.monotonic()-started)*1000
                logging.getLogger(__name__).info('ORDERS_PREVIEW strategy=thumbnail bytes=%d duration_ms=%.1f',len(data),elapsed)
                return FileResponse(small,media_type='image/jpeg',headers={**HEADERS,'Server-Timing':f'orders_preview;dur={elapsed:.1f}'})
        folder=tempfile.TemporaryDirectory(prefix='sc-edition-download-')
        path=Path(folder.name)/'output.jpg'
        def fetch():
            from auto_editions_asset_cache import output_assets
            phase=time.monotonic()
            # A cache hit is not permission to serve a missing/changed archive.
            assets.verify_output(output)
            timings['archive_identity_ms']=round((time.monotonic()-phase)*1000,3);phase=time.monotonic()
            if output_assets.copy(output['sha256'],path):
                timings['output_cache_hit']=1
                timings['output_fetch_ms']=round((time.monotonic()-phase)*1000,3)
                return
            timings['output_cache_hit']=0
            metadata,response=assets.output_response(output)
            try:
                if (metadata.get('id')!=output['file_id'] or metadata.get('rev')!=output['revision']
                        or metadata.get('size')!=output['bytes'] or not 0<output['bytes']<=cloud.MAX_OUTPUT_BYTES):
                    raise ValueError('Cached output changed; download blocked.')
                count=0
                with path.open('wb') as target:
                    for block in response.iter_content(chunk_size=1024*1024):
                        count+=len(block)
                        if count>output['bytes']:raise ValueError('Cached output exceeded its verified size.')
                        target.write(block)
                if count!=output['bytes'] or ae.file_hash(path)!=output['sha256']:
                    raise ValueError('Cached output checksum failed.')
                try:output_assets.remember(output['sha256'],path)
                except OSError:pass
            finally:response.close()
            timings['output_fetch_ms']=round((time.monotonic()-phase)*1000,3)
        await run_in_threadpool(fetch)
        # Permissions/source are rechecked after the potentially slow transfer.
        phase=time.monotonic()
        await stored_current(request,assets=assets)
        if preview:
            from orders_preview import create
            small=await run_in_threadpool(create,path,output['sha256'])
            folder.cleanup();folder=None
            return FileResponse(small,media_type='image/jpeg',headers=HEADERS)
        timings['download_final_identity_ms']=round((time.monotonic()-phase)*1000,3)
        timings['download_prepare_ms']=round((time.monotonic()-started)*1000,3)
        logging.getLogger('uvicorn.error').info('AUTO_EDITIONS_DOWNLOAD_TIMINGS job=%s stages=%s',job['id'],timings)
        headers={**HEADERS,'Server-Timing':', '.join(f'{k};dur={v}' for k,v in timings.items())}
        response=FileResponse(path,media_type='image/jpeg',filename=result['filename'],content_disposition_type='inline' if request.query_params.get('inline')=='1' else 'attachment',headers=headers,
                            background=BackgroundTask(folder.cleanup))
        # Larger bounded chunks reduce thread-pool handoffs for 35-41 MB files.
        response.chunk_size=1024*1024
        return download_feedback(request,response,'started')
    except Exception as error:
        if folder:folder.cleanup()
        return download_feedback(request,failure(error),'error')



def same_allocation(unit,identity):
    return (unit.get('allocation_valid') is True and unit.get('identity_enforced') is True
        and not unit.get('invalidated_at') and not unit.get('cancelled_at')
        and not unit.get('duplicate_allocation_warning')
        and unit.get('status') in ('assigned','completed','fulfilled')
        and (unit.get('allocation_index') or unit.get('unit_ordinal'))==identity.get('ordinal')
        and unit.get('id')==identity.get('allocation_id')
        and unit.get('shopify_order_id')==identity.get('order_id')
        and unit.get('shopify_line_item_id')==identity.get('line_id')
        and unit.get('edition_number')==identity.get('number')
        and unit.get('edition_total')==identity.get('total')
        and str(unit.get('shopify_variant_id') or '')==identity.get('variant_id')
        and unit.get('shopify_product_gid')==identity.get('source',{}).get('product_gid'))


async def bound_snapshot(request,*,authenticated=None,with_user=False):
    """Overlap independent reads, never return data before authorization passes."""
    saved_id=request.query_params.get('job_id','')
    if not re.fullmatch(r'[a-f0-9]{64}',saved_id):
        if authenticated is None:await actor(request)
        raise ValueError('Invalid saved artwork identity.')
    unit_id=allocation(request)
    _,jobs=runtime.stores()
    if authenticated is not None:
        snapshot=await run_in_threadpool(jobs.read_bound,saved_id,unit_id)
        return (authenticated,snapshot) if with_user else snapshot
    # Both operations are read-only. No permission or row data is cached.
    user,snapshot=await asyncio.gather(actor(request),run_in_threadpool(jobs.read_bound,saved_id,unit_id))
    return (user,snapshot) if with_user else snapshot


async def stored_current(request,*,authenticated=None,assets=None,with_user=False):
    # Retained historical output is bound to its exact allocation, not today's PSD.
    user,(row,unit)=await bound_snapshot(request,authenticated=authenticated,with_user=True)
    if row and (row.get('result') or {}).get('retained') is True:
        if not same_allocation(unit,row['payload']['identity']):raise PermissionError('Artwork does not match this allocation.')
        resolved=(row['payload'],assets or await run_in_threadpool(runtime.storage),row)
    else:
        resolved=await current(request)
    return (user,*resolved) if with_user else resolved


async def state(request):
    began=time.monotonic()
    try:
        saved_id=request.query_params.get('job_id','')
        if saved_id:
            row,unit=await bound_snapshot(request)
            if not row:raise ValueError('Generation request is unavailable.')
            job=row['payload']
            if not same_allocation(unit,job['identity']):raise PermissionError('Artwork does not match this allocation.')
            # Status never serves pixels. The worker fences current source and
            # approval before and after rendering; downloads recheck access.
            assets=await run_in_threadpool(runtime.storage) if row['status']=='Ready' else None
        else:
            await actor(request)
            job,assets=await run_in_threadpool(runtime.job_for,allocation(request))
            _,jobs=runtime.stores();row=await run_in_threadpool(jobs.read,job['id'])
        if row and row['status']=='Ready':
            await run_in_threadpool(assets.verify_output,row['result']['output'])
        runtime.start_worker()
        return JSONResponse(dict(ok=True,job_id=job['id'],status=row['status'] if row else 'Not generated',
            timings={'state_ms':round((time.monotonic()-began)*1000,3)},
            ready_at=str(row.get('updated_at')) if row and row['status']=='Ready' else None,
            error_code=row.get('error_code') if row else None,**failure_details(row),
            filename=(row.get('result') or {}).get('filename') if row else None,
            resolution_info=resolution_information(job,row)),headers=HEADERS)
    except Exception as error:return failure(error)


async def retry(request):
    try:
        user=await actor(request,write=True)
        job,_=await run_in_threadpool(runtime.job_for,allocation(request))
        _,jobs=runtime.stores();row=await run_in_threadpool(jobs.read,job['id'])
        # job_for has just revalidated allocation, source revision and approval.
        # A changed identity creates its own job; a retry keeps the same number.
        if not row or (row['status']=='Blocked' and row['error_code']=='cache_expired'):
            row=await run_in_threadpool(jobs.enqueue,job,str(user['id']))
        else:
            row=await run_in_threadpool(jobs.retry,job['id'],str(user['id']))
        runtime.start_worker()
        return JSONResponse(dict(ok=True,job_id=job['id'],status=row['status'],
                                 **failure_details(row)),headers=HEADERS)
    except Exception as error:return failure(error)


async def location(request):
    try:
        job,assets,row=await stored_current(request)
        if row['status']!='Ready':raise ValueError('The saved JPG is not ready. Return to Orders and retry.')
        metadata=await run_in_threadpool(assets.verify_output,row['result']['output'])
        path=metadata.get('path_display') or metadata['path_lower']
        return JSONResponse(dict(ok=True,file_id=metadata['id'],revision=metadata['rev'],path=path,
            folder_path=path.rsplit('/',1)[0],filename=metadata.get('name') or path.rsplit('/',1)[-1],
            test_only=True,resolution_info=resolution_information(job,row)),headers=HEADERS)
    except Exception as error:return failure(error)


async def view(request):
    """Open the exact saved JPG; never redirect back to the Orders workspace."""
    try:
        await actor(request)
        allocation(request)
        if not re.fullmatch(r'[a-f0-9]{64}',request.query_params.get('job_id','')):
            raise ValueError('Invalid saved artwork identity.')
    except Exception as error:return failure(error)
    from urllib.parse import urlencode
    return RedirectResponse('/api/auto-editions/file?'+urlencode(dict(allocation_id=allocation(request),
        job_id=request.query_params['job_id'],inline='1')),headers=HEADERS)


ROUTES=(('/auto-editions/download',page,('GET',)),('/api/auto-editions/start',start,('POST',)),
        ('/api/auto-editions/status',status,('GET',)),('/api/auto-editions/file',download,('GET',)),('/api/auto-editions/state',state,('GET',)),('/api/auto-editions/retry',retry,('POST',)),('/auto-editions/view',view,('GET',)),('/auto-editions/open',view,('GET',)),('/api/auto-editions/location',location,('GET',)))
