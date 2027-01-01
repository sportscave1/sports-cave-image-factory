"""Same-origin account-authenticated Product Uploads routes, independently gated."""
import os
import logging
from time import perf_counter
from pathlib import Path
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, Response
from database_read_pool import display_capable
from product_upload_intake import Intakes, public, TRANSPORT_CHUNK
from product_upload_services import Dropbox, Handoff, enabled, reconcile

HEADERS = {'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff',
           'X-Frame-Options':'SAMEORIGIN', 'Referrer-Policy':'no-referrer'}


class MeasuredStorage:
    """Request-local timing only; never retain tokens or artwork in metrics."""
    def __init__(self, provider, timings):
        self.provider, self.timings = provider, timings

    def __getattr__(self, name):
        member = getattr(self.provider, name)
        if not callable(member):
            return member
        def call(*args, **kwargs):
            started = perf_counter()
            try:
                return member(*args, **kwargs)
            finally:
                self.timings['storage'] = self.timings.get('storage', 0) + (perf_counter() - started) * 1000
        return call


def measured_response(response, timings, started, operation):
    timings['total'] = (perf_counter() - started) * 1000
    response.headers['Server-Timing'] = ', '.join(f'{key};dur={value:.2f}' for key, value in timings.items())
    logging.getLogger(__name__).info('product_upload operation=%s status=%s timings_ms=%s',
                                  operation, response.status_code, {k: round(v, 2) for k, v in timings.items()})
    return response


@display_capable
def connect():
    import supabase_backend
    return supabase_backend.connect()


async def actor(request, *, write=False, automatic=True):
    import files_upload_api as files
    import os_accounts
    if write and (not request.headers.get('origin') or not files._same_origin(request)):
        raise PermissionError('Request origin rejected.')
    user = await run_in_threadpool(files._request_user, request, required_page='Product Uploads')
    if not os_accounts.can_access_page(user, 'Product Uploads'):
        raise PermissionError('Product Uploads access is required.')
    if automatic:
        if not enabled():
            raise ValueError('Automatic uploads are disabled. The manual workflow remains available.')
        if not os_accounts.can_attach_missing_psd(user):
            raise PermissionError('Your account needs permission to attach a product PSD.')
    return user


def failure(error):
    from files_upload_api import FilesUploadError
    from product_upload_relay import RelayBusy
    if isinstance(error, RelayBusy):
        return JSONResponse(dict(error=str(error)), status_code=503, headers={**HEADERS, 'Retry-After':'1'})
    from product_upload_artwork import PreparationError
    if isinstance(error, PreparationError):
        return JSONResponse(dict(error=str(error), **({'upload':error.upload} if hasattr(error,'upload') else {})), status_code=error.status_code, headers=HEADERS)
    known = isinstance(error, (ValueError, PermissionError, FilesUploadError))
    return JSONResponse(dict(error=str(error) if known else 'The service is temporarily unavailable. Your saved upload is retained; retry shortly.'),
                        status_code=403 if isinstance(error, PermissionError) else error.status_code if isinstance(error, FilesUploadError) else 409 if known else 503,
                        headers=HEADERS)


async def page(request):
    try:
        await actor(request, automatic=False)
        from starlette.responses import RedirectResponse
        return RedirectResponse('/?page=product_uploads', headers=HEADERS)
    except Exception as error:
        return failure(error)


async def script(request):
    try:
        await actor(request, automatic=False)
        return Response((Path(__file__).parent/'components/product_uploads/app.js').read_text(encoding='utf-8'), media_type='application/javascript', headers=HEADERS)
    except Exception as error:
        return failure(error)


async def mapping_script(request):
    try:
        await actor(request, automatic=False)
        return Response((Path(__file__).parent/'components/product_uploads/mapping.js').read_text(encoding='utf-8'), media_type='application/javascript', headers=HEADERS)
    except Exception as error:
        return failure(error)


async def state(request):
    try:
        user = await actor(request, automatic=False)
        import os_accounts
        if not enabled() or not os_accounts.can_attach_missing_psd(user):
            return JSONResponse(dict(enabled=False, upload=None), headers=HEADERS)
        key = request.query_params.get('id')
        row = await run_in_threadpool(Intakes(connect).read, key, user['id']) if key else None
        if row and row['data'].get('workflow_version') == 3:
            from product_upload_dropbox import status
            row = await run_in_threadpool(status, row, connect)
        elif row and row['data'].get('product_gid'):
            row = await run_in_threadpool(reconcile, row, connect)
            # Persist the exact technical completion for refresh/recovery; polling
            # has no provider side effects and cannot approve other jobs.
            def save():
                with Intakes(connect).locked(str(row['id']), user['id']) as (current, cur):
                    if current['data'].get('bound_source') == row['data'].get('bound_source'):
                        current['data'].update({k:v for k,v in row['data'].items() if k in ('state','reason','preparation_hash','preparation','preview_url','companion_connected')})
            await run_in_threadpool(save)
        return JSONResponse(dict(enabled=True, upload=public(row)), headers=HEADERS)
    except Exception as error:
        return failure(error)


async def action(request):
    started = perf_counter(); timings = {}; op = request.path_params['action']
    try:
        import files_upload_api as files
        op = request.path_params['action']
        manual = op in ('prompt', 'mockups', 'map')
        user = await actor(request, write=True, automatic=not manual)
        timings['auth'] = (perf_counter() - started) * 1000
        body = await files._json_body(request)
        operation_started = perf_counter()
        store = Intakes(connect); key = body.get('id'); uid = user['id']
        if op == 'queue-update':
            from product_upload_live_refresh import queue_update
            if body.get('mode') != 'UPDATE':
                raise ValueError('Select Update Existing first.')
            result = await run_in_threadpool(queue_update, user, body.get('file_id'), body.get('revision'), body.get('id'))
            return measured_response(JSONResponse(result, headers=HEADERS), timings, started, op)
        if op in ('browse', 'select'):
            from product_upload_dropbox import browse, select, status
            provider = MeasuredStorage(await run_in_threadpool(Dropbox), timings)
            if op == 'browse':
                result = await run_in_threadpool(browse, provider, uid, body.get('root','review'), body.get('path',''), body.get('page',''), body.get('search',''))
                return measured_response(JSONResponse(result, headers=HEADERS), timings, started, op)
            row = await run_in_threadpool(select, connect, provider, key, uid, body.get('mode'), body.get('file_id'), body.get('revision'))
            row = await run_in_threadpool(status, row, connect)
        elif op in ('start', 'finish', 'resume'):
            raise ValueError('Choose an existing PSD from Dropbox. Manual PSD transfers have been removed.')
        elif op == 'prepare':
            from product_upload_jobs import prepare
            from product_upload_dropbox import status
            await run_in_threadpool(prepare,connect,key,uid,Dropbox)
            row = await run_in_threadpool(store.read,key,uid)
            row = await run_in_threadpool(status,row,connect)
        elif op == 'saved-transfer':
            from product_upload_package import native_grant
            import os_accounts
            if not os_accounts.can_access_page(user, 'Files'):
                raise PermissionError('Files access is required to copy saved files.')
            row = await run_in_threadpool(store.read, key, uid)
            provider = await run_in_threadpool(Dropbox)
            context = await run_in_threadpool(files._dropbox_context)
            record = await run_in_threadpool(native_grant, row, body.get('version'), provider, user, context)
            record.validate = lambda: __import__('product_upload_package').package(store.read(key, uid), body.get('version'))
            return JSONResponse(dict(transfer=dict(base_url=str(request.base_url).rstrip('/'), ticket=record.ticket, secret=record.secret)), headers=HEADERS)
        elif op == 'mode':
            selected = body.get('mode')
            metadata = None
            if selected == 'SMART':
                from design_review_metadata import is_working_file, legacy_metadata, read_handoff
                current = await run_in_threadpool(store.read, key, uid)
                if not current or current['data'].get('workflow_version') != 3:
                    raise ValueError('Choose a Dropbox PSD for Smart Upload.')
                source = current['data']['source']
                if is_working_file(source['name']):
                    raise ValueError('Select the final PSD instead of a trial for Smart Upload.')
                provider = await run_in_threadpool(Dropbox)
                metadata = await run_in_threadpool(read_handoff, provider, source, allow_stale_sport=True)
                if metadata is None:
                    metadata = legacy_metadata(source)
            row = await run_in_threadpool(store.change_mode, key, uid, selected, metadata=metadata)
        elif op == 'copied':
            row = await run_in_threadpool(store.copied, key, uid, body.get('mode'), body.get('source_version', ''))
        elif op == 'prompt':
            from product_upload_prompt_copy import prepare
            prompt = await run_in_threadpool(prepare, store, key, uid, body.get('mode'), body.get('source_version', ''))
            return JSONResponse(dict(prompt=prompt), headers=HEADERS)
        elif op == 'map':
            return JSONResponse(dict(mapping=await run_in_threadpool(mapping_snapshot, key, user)), headers=HEADERS)
        elif op == 'mockups':
            import os_accounts
            if not os_accounts.can_access_page(user,'Files'):
                raise PermissionError('Files access is required to browse mockups. You can still copy a prompt using the manual workflow.')
            provider = MeasuredStorage(await run_in_threadpool(Dropbox), timings)
            return JSONResponse(await run_in_threadpool(provider.mockups), headers=HEADERS)
        elif op in ('resolve', 'link'):
            provider = MeasuredStorage(await run_in_threadpool(Dropbox), timings)
            service = Handoff(connect, provider)
            row = await run_in_threadpool(service.resolve if op == 'resolve' else service.link, key, user,
                                          body.get('value') if op == 'resolve' else body.get('product_id'))
        elif op == 'retry-file':
            def retry_file():
                with store.locked(key, uid) as (current, cur):
                    task = current['data'].get('lifecycle')
                    if not task or task['state'] != 'Error': raise ValueError('No failed file handoff needs retrying.')
                    task.update(state='Queued', checked_at=None, reason='')
                    return current
            row = await run_in_threadpool(retry_file)
        elif op == 'retry':
            row = await run_in_threadpool(store.read, key, uid)
            if not row or not row['data'].get('product_gid'):
                raise ValueError('Resolve and link the product first.')
            from auto_editions_onboarding_store import Queue
            def retry():
                from auto_editions_technical import enabled as technical_enabled,Technical
                pid=row['data']['product_gid']
                with connect() as conn,conn.cursor() as cur:
                    cur.execute('SELECT preparation_hash FROM auto_edition_onboarding WHERE product_gid=%s',(pid,))
                    q=cur.fetchone()
                if technical_enabled() and q and q.get('preparation_hash'):
                    return Technical(connect).retry(pid,str(uid))
                return Queue(connect).retry(pid,str(uid))
            await run_in_threadpool(retry)
        else:
            raise ValueError('Unknown Product Uploads action.')
        timings['handoff' if op in ('link', 'resolve') else 'operation'] = (perf_counter() - operation_started) * 1000
        return measured_response(JSONResponse(dict(upload=public(row)), headers=HEADERS), timings, started, op)
    except Exception as error:
        return measured_response(failure(error), timings, started, op)


async def chunk(request):
    return failure(ValueError('Manual PSD transfers have been removed. Choose PSD from Dropbox.'))


async def mapping_status(request):
    try:
        user = await actor(request, automatic=False)
        result = await run_in_threadpool(mapping_snapshot, request.query_params.get('id'), user)
        return JSONResponse(dict(mapping=result), headers=HEADERS)
    except Exception as error:
        return failure(error)


def mapping_snapshot(key, user):
    import os_accounts
    from product_upload_edition_navigation import destination
    if not os_accounts.can_access_page(user, 'Edition Ops'):
        raise PermissionError('Edition Ops access is required.')
    row = Intakes(connect).read(key, user['id'])
    if not row:
        raise ValueError('The saved upload was not found.')
    return destination(row, connect)


async def preview(request):
    try:
        user = await actor(request)
        row = await run_in_threadpool(Intakes(connect).read, request.query_params['id'], user['id'])
        if not row or row['data'].get('preparation_hash') != request.query_params.get('hash'):
            raise ValueError('Preview belongs to a previous source version.')
        row = await run_in_threadpool(reconcile, row, connect)
        if row['data'].get('state') != 'Cloud Ready' or row['data'].get('preparation_hash') != request.query_params.get('hash'):
            raise ValueError('This preview no longer matches the current PSD mapping.')
        from auto_editions_store import Preparations
        from auto_editions_bulk import preview_builds, prepared_fetch, evidence
        from auto_editions_review_thumbnails import ReviewBuildStore
        record = await run_in_threadpool(Preparations(connect).read, row['data']['preparation_hash'])
        # The reconciler already verifies strict readiness with current colour
        # policy. Thumbnail rendering uses the existing preview-only evidence.
        from auto_editions_preview_evidence import evidence as preview_evidence
        if not record or preview_evidence(record)['source'] != row['data']['bound_source']:
            raise ValueError('The prepared design changed.')
        data = await run_in_threadpool(preview_builds.read, record, prepared_fetch(), 300, ReviewBuildStore(connect))
        if data is None:
            return JSONResponse(dict(state='Preparing preview'), status_code=202, headers={**HEADERS, 'Retry-After':'5'})
        return Response(data, media_type='image/jpeg', headers={**HEADERS, 'Cache-Control':'private, max-age=900', 'Vary':'Cookie'})
    except Exception as error:
        return failure(error)


from product_upload_render import ROUTES as RENDER_ROUTES


async def source_preview(request):
    try:
        user = await actor(request)
        row = await run_in_threadpool(Intakes(connect).read, request.query_params['id'], user['id'])
        if not row or row['data'].get('workflow_version') != 3: raise ValueError('Select a Dropbox PSD first.')
        provider = await run_in_threadpool(Dropbox)
        expected = row['data']['source']
        if (row['data'].get('server_artwork') or {}).get('state') == 'Ready':
            from product_upload_artwork import ready
            try:
                folder = await run_in_threadpool(ready,row,connect,provider)
                data = await run_in_threadpool((folder/'preview.webp').read_bytes)
            except (ValueError, FileNotFoundError):
                # The durable Ready receipt can outlive disposable server files.
                # Recover only a thumbnail below, never rebuild or regenerate.
                pass
            else:
                return Response(data,media_type='image/webp',headers=HEADERS)
        meta = await run_in_threadpool(provider.metadata_if_present, expected['id'])
        if not meta or any(meta.get(k) != expected.get(k) for k in ('id','rev','content_hash')):
            raise ValueError('The selected revision changed. Select its current PSD again.')
        data = await run_in_threadpool(provider.api.get_psd_thumbnail_bytes, provider.token, meta['id'])
        after = await run_in_threadpool(provider.metadata_if_present, expected['id'])
        if not after or any(after.get(k) != expected.get(k) for k in ('id','rev','content_hash')):
            raise ValueError('PSD revision changed while loading the preview. Choose its current revision again.')
        return Response(data, media_type='image/jpeg', headers=HEADERS)
    except Exception as error: return failure(error)

async def original_asset(request):
    try:
        user = await actor(request, automatic=False)
        from product_upload_gallery import resolve
        from starlette.responses import FileResponse
        path = await run_in_threadpool(resolve, request.query_params.get('token', ''), user['id'], Intakes(connect).read)
        return FileResponse(path, headers=HEADERS)
    except Exception as error:
        return failure(error)


async def saved_package(request):
    try:
        from product_upload_package import view
        user = await actor(request)
        row = await run_in_threadpool(Intakes(connect).read, request.query_params.get('id'), user['id'])
        provider = await run_in_threadpool(Dropbox)
        return JSONResponse(await run_in_threadpool(view, row, provider), headers=HEADERS)
    except Exception as error: return failure(error)


async def clipboard_launch(request):
    try:
        from product_upload_clipboard import REQUESTS
        from product_upload_package import package
        from urllib.parse import quote
        import os_accounts
        user = await actor(request, write=True)
        if not os_accounts.can_access_page(user, 'Files'):
            raise PermissionError('Files access is required to copy saved files.')
        body = await request.json()
        key, version = body.get('id'), body.get('version')
        if not key or not version: raise ValueError('Select the current saved package first.')
        validate = lambda: package(Intakes(connect).read(key, user['id']), version)
        code = await run_in_threadpool(REQUESTS.create, user, key, version, validate)
        origin = str(request.base_url).rstrip('/')
        return JSONResponse(dict(code=code, url='sports-cave-files://webp?origin='+quote(origin, safe='')+'#'+code), headers=HEADERS)
    except Exception as error: return failure(error)


async def clipboard_status(request):
    try:
        from product_upload_clipboard import REQUESTS
        user = await actor(request, write=True)
        body = await request.json()
        result = await run_in_threadpool(REQUESTS.status, body.get('code'), user, body.get('cancel') is True, body.get('copy') is True)
        return JSONResponse(result, headers=HEADERS)
    except Exception as error: return failure(error)


async def clipboard_native(request):
    """One-use capability was issued by an authenticated, authorised browser."""
    try:
        from product_upload_clipboard import REQUESTS
        from product_upload_package import native_grant
        import files_upload_api as files
        if not request.headers.get('origin') or not files._same_origin(request):
            raise PermissionError('Request origin rejected.')
        body = await request.json()
        code = body.get('code')
        if request.url.path.endswith('/clipboard-complete'):
            result = await run_in_threadpool(REQUESTS.native, code, body.get('secret'), body.get('event'),
                body.get('count', 0), body.get('sequence', 0), body.get('error', ''), body.get('copy_ms'))
            return JSONResponse(result, headers=HEADERS)
        record = await run_in_threadpool(REQUESTS.claim, code)
        try:
            row = await run_in_threadpool(Intakes(connect).read, record['key'], record['user']['id'])
            provider = await run_in_threadpool(Dropbox)
            context = await run_in_threadpool(files._dropbox_context)
            grant = await run_in_threadpool(native_grant, row, record['version'], provider, record['user'], context)
            grant.validate = lambda: REQUESTS.active(code)
            return JSONResponse(dict(secret=record['secret'], transfer=dict(base_url=str(request.base_url).rstrip('/'),
                ticket=grant.ticket, secret=grant.secret)), headers=HEADERS)
        except Exception as error:
            await run_in_threadpool(REQUESTS.native, code, record['secret'], 'failed', error=
                str(error) if isinstance(error, ValueError) else 'Could not prepare saved files. Retry Copy all WEBP files.')
            raise
    except Exception as error: return failure(error)


async def clipboard_page(request):
    name = 'native_clipboard.js' if request.url.path.endswith('.js') else 'native_clipboard.html'
    return Response((Path(__file__).parent/'components/product_uploads'/name).read_text(encoding='utf-8'),
        media_type='application/javascript' if name.endswith('.js') else 'text/html',
        headers={**HEADERS, 'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'"})


async def saved_image(request):
    upstream = None
    try:
        from product_upload_package import package, verified
        from starlette.responses import StreamingResponse
        import files_upload_api as files
        user = await actor(request)
        row = await run_in_threadpool(Intakes(connect).read, request.query_params.get('id'), user['id'])
        result = package(row, request.query_params.get('version', ''))
        item = next((x for x in result['items'] if x['role'] == request.query_params.get('role')), None)
        if not item: raise ValueError('This saved image is unavailable.')
        provider = await run_in_threadpool(Dropbox)
        meta = await run_in_threadpool(verified, provider, item)
        if request.query_params.get('thumbnail') == '1':
            data = await run_in_threadpool(provider.api.get_thumbnail_bytes, provider.token, meta.get('path_display') or meta['path_lower'], size='w128h128')
            await run_in_threadpool(verified, provider, item)
            return Response(data, media_type='image/jpeg', headers=HEADERS)
        actual, upstream = await run_in_threadpool(provider.api.get_psd_file_response, provider.token, meta['id'], meta['rev'])
        if any(actual.get(k) != meta.get(k) for k in ('id', 'rev', 'content_hash', 'size')):
            raise ValueError(item['name'] + ' changed during retrieval. Retry Save all.')
        disposition = 'attachment' if request.query_params.get('download') == '1' else 'inline'
        return StreamingResponse(files._stream_upstream_response(upstream), media_type='image/webp',
            headers={**HEADERS, 'Content-Length': str(meta['size']), 'Content-Disposition': files._content_disposition(disposition, item['name'])})
    except Exception as error:
        if upstream is not None: upstream.close()
        return failure(error)


async def _review_user(request):
    import files_upload_api as files
    import os_accounts

    user = await run_in_threadpool(files._request_user, request, required_page='Design Studio')
    if not os_accounts.can_access_page(user, 'Files'):
        raise PermissionError('Files access is required to view the review PSD.')
    return user


def _review_metadata(request, provider, *, allow_refresh_staging=False):
    from product_upload_dropbox import REVIEW, approved, within
    from design_review_metadata import is_refresh_staging, is_working_file

    file_id, revision = (request.query_params.get(key, '') for key in ('id', 'rev'))
    if not file_id.startswith('id:') or not revision:
        raise ValueError('Select an exact Review PSD revision.')
    metadata = provider.metadata_if_present(file_id)
    if (not metadata or not approved(metadata) or metadata['id'] != file_id
            or not within(metadata['path_display'], REVIEW) or metadata['rev'] != revision
            or (is_working_file(metadata['name'])
                and not (allow_refresh_staging and is_refresh_staging(metadata['name'])))):
        raise ValueError('The selected Review PSD changed. Choose its current revision.')
    return metadata


async def _gallery_review_user(request):
    import os_accounts

    user = await _review_user(request)
    if (not enabled() or not os_accounts.can_access_page(user, 'Product Uploads')
            or not os_accounts.can_attach_missing_psd(user)):
        raise PermissionError('Design Studio review access is required.')
    return user


async def review_thumbnail(request):
    """Serve a browser-lazy preview of an exact, authorized Review revision."""
    try:
        await _gallery_review_user(request)

        def thumbnail():
            provider = Dropbox()
            metadata = _review_metadata(request, provider, allow_refresh_staging=True)
            return provider.api.get_psd_thumbnail_bytes(provider.token, metadata['id'], revision=metadata['rev'])

        data = await run_in_threadpool(thumbnail)
        return Response(data, media_type='image/jpeg',
                        headers={**HEADERS, 'Cache-Control': 'private, max-age=120', 'Vary': 'Cookie'})
    except Exception as error:
        return failure(error)


async def review_edit_prompt(request):
    """Build only the clicked prompt and bind it to the current Review PSD."""
    try:
        await _gallery_review_user(request)

        def prepare_prompt():
            from pathlib import PurePosixPath
            from design_review_metadata import legacy_metadata, read_handoff
            from home_morning_brief_actions import _prompt

            provider = Dropbox()
            source = _review_metadata(request, provider)
            try:
                details = read_handoff(provider, source) or legacy_metadata(source)
            except ValueError as error:
                details = dict(legacy_metadata(source), review_notes=str(error))
            title = details.get('design_name') or PurePosixPath(source['name']).stem
            return _prompt(title, details.get('product_context') or 'Preserve the story in the original artwork.',
                           edit=dict(source=source, metadata=details))

        prompt = await run_in_threadpool(prepare_prompt)
        return JSONResponse({'prompt': prompt}, headers=HEADERS)
    except Exception as error:
        return failure(error)


async def review_edit_enqueue(request):
    """Queue the selected revision and user instructions for Companion."""
    try:
        user = await _gallery_review_user(request)
        from files_upload_api import _same_origin
        if not request.headers.get('origin') or not _same_origin(request):
            raise PermissionError('Request origin rejected.')
        body = await request.json()
        comments = body.get('comments', '')
        if not isinstance(comments, str) or not comments.strip() or len(comments) > 20000:
            raise ValueError('Enter edit instructions of up to 20,000 characters.')
        def enqueue_edit():
            from pathlib import PurePosixPath
            from uuid import UUID, uuid5, NAMESPACE_URL
            import hashlib
            from design_review_metadata import read_handoff
            from design_edit_delivery import brief, SHARED
            from morning_design_queue import connect, _job_prompt
            provider = Dropbox()
            source = _review_metadata(request, provider)
            details = read_handoff(provider, source)
            reference = ''
            confirmation = body.get('unpublished_source')
            if details and confirmation:
                raise ValueError('Review metadata changed. Reopen Edit.')
            if not details:
                from design_edit_delivery import draft_candidate, DRAFT, legacy_link, legacy_marker
                from design_review_metadata import _handoff_details
                candidate = draft_candidate(provider, source)
                if candidate and not confirmation:
                    return dict(queued=False, unpublished_source=candidate, name=source['name'],
                                error='Confirm this is unpublished artwork before editing.')
                if confirmation:
                    if confirmation != candidate:
                        raise ValueError('The selected draft changed. Reopen Edit.')
                    reference = DRAFT + candidate
                    details = {}
                else:
                    details = _handoff_details(legacy_link(provider, source), source)
                    reference = legacy_marker(details)
            title = details.get('design_name') or PurePosixPath(source['name']).stem
            if 'Queue output receipt:' in comments or 'Queue retry receipt:' in comments:
                raise ValueError('Enter just your changes without internal queue receipts.')
            request_id = body.get('request_id')
            # Older open dialogs do not yet supply a per-submission UUID.
            attempt = (str(UUID(str(request_id))) if request_id else
                       hashlib.sha256(comments.strip().encode()).hexdigest())
            key = str(uuid5(NAMESPACE_URL, f"sports-cave-review-edit-v2:{user['id']}:{source['id']}:{source['rev']}:{attempt}"))
            request_text = brief(comments, source)
            label = ' '.join(request_text.splitlines()[0].split())[:160]
            prompt = _job_prompt(key, label, '**USER-REQUESTED NEW DESIGN**\n' + request_text) + SHARED + reference
            from sports_sales_calendar import sydney_date
            with connect() as conn, conn.cursor() as cur:
                cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
                cur.execute("SELECT prompt FROM morning_design_jobs WHERE id=%s", (key,))
                existing = cur.fetchone()
                if existing and not existing['prompt'].startswith(prompt):
                    raise ValueError('This submission has different instructions. Reopen Edit to start another.')
                cur.execute('SELECT id FROM morning_design_jobs WHERE section=%s AND file_id=%s AND stage BETWEEN 0 AND 3', ('edit', source['id']))
                active = cur.fetchone()
                if active and str(active['id']) != key:
                    raise ValueError('This artwork already has a queued edit. Wait for that edit before applying another.')
                cur.execute('''INSERT INTO morning_design_jobs(id,edition_date,section,title,prompt,file_id,file_rev)
                    VALUES(%s,%s,'edit',%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING''',
                    (key,sydney_date(),title,prompt,source['id'],source['rev']))
            return dict(queued=True,id=key)
        result = await run_in_threadpool(enqueue_edit)
        return JSONResponse(result, status_code=200 if result['queued'] else 409, headers=HEADERS)
    except Exception as error:
        return failure(error)


async def review_create_enqueue(request):
    """Submit a user's design brief to the existing single-generation companion queue."""
    try:
        user = await _gallery_review_user(request)
        from files_upload_api import _same_origin
        if not request.headers.get('origin') or not _same_origin(request):
            raise PermissionError('Request origin rejected.')
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError('Enter the design you want to create.')
        brief = body.get('brief')
        if not isinstance(brief, str) or not brief.strip() or len(brief) > 20000:
            raise ValueError('Enter a design brief of up to 20,000 characters.')
        from uuid import UUID, uuid5, NAMESPACE_URL
        try:
            request_id = str(UUID(str(body.get('request_id', ''))))
        except ValueError as error:
            raise ValueError('Reload the design form and submit again.') from error
        brief = brief.strip()
        key = str(uuid5(NAMESPACE_URL, 'sports-cave-create-design:' + str(user['id']) + ':' + request_id))
        title = ' '.join(brief.splitlines()[0].split())[:160]
        from morning_design_queue import _job_prompt, connect
        from sports_sales_calendar import sydney_date
        prompt = _job_prompt(key, title, '**USER-REQUESTED NEW DESIGN**\n' + brief)
        def enqueue_create():
            with connect() as conn, conn.cursor() as cur:
                cur.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton FOR UPDATE')
                cur.execute("SELECT prompt FROM morning_design_jobs WHERE id=%s", (key,))
                existing = cur.fetchone()
                if existing and existing['prompt'] != prompt:
                    raise ValueError('This submission already has a different brief. Reopen Create design to start another.')
                cur.execute("""INSERT INTO morning_design_jobs(id,edition_date,section,title,prompt)
                    VALUES(%s,%s,'create',%s,%s) ON CONFLICT(id) DO NOTHING""",
                    (key,sydney_date(),title,prompt))
            return dict(queued=True,id=key)
        return JSONResponse(await run_in_threadpool(enqueue_create), headers=HEADERS)
    except Exception as error:
        return failure(error)


async def review_source(request):
    """Download the selected, immutable Review PSD through the signed-in Files session."""
    from starlette.responses import StreamingResponse
    import files_upload_api as files

    upstream = None
    try:
        await _review_user(request)
        provider = await run_in_threadpool(Dropbox)
        metadata = await run_in_threadpool(_review_metadata, request, provider)
        actual, upstream = await run_in_threadpool(provider.api.get_psd_file_response, provider.token,
                                                    metadata['id'], metadata['rev'])
        if any(actual.get(key) != metadata.get(key) for key in ('id', 'rev', 'size', 'content_hash')):
            raise ValueError('The selected Review PSD revision could not be verified.')
        return StreamingResponse(files._stream_upstream_response(upstream), media_type='application/octet-stream',
                                 headers={**HEADERS, 'Content-Length': str(metadata['size']),
                                          'Content-Disposition': files._content_disposition('attachment', metadata['name'])})
    except Exception as error:
        if upstream is not None:
            upstream.close()
        return failure(error)


from product_upload_staff_queue import ROUTES as STAFF_QUEUE_ROUTES
from mockup_studio import route as mockup_studio_route
from seo_sales_queue import route as seo_sales_route

from morning_design_queue import ROUTES as MORNING_DESIGN_ROUTES
from design_delivery_upload import ROUTES as DESIGN_DELIVERY_ROUTES

ROUTES = (*RENDER_ROUTES, *STAFF_QUEUE_ROUTES, *MORNING_DESIGN_ROUTES, *DESIGN_DELIVERY_ROUTES,
          ('/api/seo-blog/tick', seo_sales_route, ('POST',)),
          ('/api/mockup-studio/tick', mockup_studio_route, ('POST',)),
          ('/product-uploads', page, ('GET',)), ('/product-uploads.js', script, ('GET',)),
          ('/product-upload-native', clipboard_page, ('GET',)),
          ('/product-upload-native.js', clipboard_page, ('GET',)),
          ('/api/product-uploads/clipboard-launch', clipboard_launch, ('POST',)),
          ('/api/product-uploads/clipboard-status', clipboard_status, ('POST',)),
          ('/api/product-uploads/clipboard-claim', clipboard_native, ('POST',)),
          ('/api/product-uploads/clipboard-complete', clipboard_native, ('POST',)),
          ('/api/product-uploads/saved-package', saved_package, ('GET',)),
          ('/api/product-uploads/saved-image', saved_image, ('GET',)),
          ('/product-upload-mapping.js', mapping_script, ('GET',)),
          ('/api/product-uploads/asset', original_asset, ('GET',)),
          ('/api/design-review/source', review_source, ('GET',)),
          ('/api/design-review/thumbnail', review_thumbnail, ('GET',)),
          ('/api/design-review/edit-prompt', review_edit_prompt, ('GET',)),
          ('/api/design-review/edit-queue', review_edit_enqueue, ('POST',)),
          ('/api/design-review/create-queue', review_create_enqueue, ('POST',)),
          ('/api/product-uploads/source-preview', source_preview, ('GET',)),
          ('/api/product-uploads/mapping-status', mapping_status, ('GET',)),
          ('/api/product-uploads/state', state, ('GET',)), ('/api/product-uploads/chunk', chunk, ('POST',)),
          ('/api/product-uploads/preview', preview, ('GET',)), ('/api/product-uploads/{action}', action, ('POST',)))
