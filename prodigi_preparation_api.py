"""Paired Orders companion polling. The Prodigi key stays on the server."""
import re
import time
from threading import BoundedSemaphore, Thread

# Short Orders auth must not queue behind other workers' external operations.
_orders_auth_slots=BoundedSemaphore(1)
_orders_action_auth_slots=BoundedSemaphore(1)
_preparation_slots=BoundedSemaphore(1)
_recovery_slots=BoundedSemaphore(1)
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
import prodigi_preparation as queue

def _record_runtime_version(value,build=''):
    from orders_runtime import record_version
    try:record_version(value,build) if build else record_version(value)
    except Exception:pass  # Telemetry failure never changes a handoff outcome.


def _prepare_waiting_orders():
    # Ready browser work must not starve older queued orders. Run one bounded
    # admission after its HTTP response, never a concurrent QA/readback pass.
    # tick retains its cross-process advisory lock and supplier write fences.
    if not _preparation_slots.acquire(blocking=False):return
    try:queue.tick(queued_only=True)
    except Exception as error:
        import logging
        logging.getLogger(__name__).warning('Orders background preparation retry kind=%s',type(error).__name__)
    finally:_preparation_slots.release()


def _recover_waiting_orders(actor,headers):
    """Existing guarded reconciliation; never issue a browser handoff here."""
    if headers.get('x-sports-cave-orders-upload-recovery')=='1':
        from orders_delivery_recovery import recover_artwork
        recover_artwork(actor)
        from prodigi_upload_recovery import recover
        recover(actor)
    if headers.get('x-sports-cave-orders-empty-editor')=='1':
        from prodigi_browser import recover_selected_empty_editors
        if headers.get('x-sports-cave-orders-upload-ready')=='1':
            recover_selected_empty_editors(actor,page_supported=True,processing_supported=True)
        elif headers.get('x-sports-cave-orders-fresh-page')=='1':
            recover_selected_empty_editors(actor,page_supported=True)
        else:recover_selected_empty_editors(actor)
        from prodigi_product_browser import recover_readbacks
        recover_readbacks(actor)
    if headers.get('x-sports-cave-orders-item-qa')=='1':
        from prodigi_dashboard_qa import recover_waiting_item_qa
        if headers.get('x-sports-cave-orders-fresh-page')=='1':
            recover_waiting_item_qa(actor,page_supported=True)
        else:recover_waiting_item_qa(actor)
    if headers.get('x-sports-cave-orders-merge')=='1':
        from prodigi_consolidation import record_capability,commit_ready
        record_capability()
        from prodigi_units import admit,advance
        from orders_delivery_recovery import recover_units
        recover_units()
        admit();advance();commit_ready()


def _kick_recovery(actor,headers,idle):
    # A slow provider read must not keep an MV3 fetch waiting for its headers.
    # One daemon pass per process; durable stage guards still arbitrate changes
    # across processes and against a concurrent browser permit/Reset.
    if not _recovery_slots.acquire(blocking=False):return False
    def run():
        try:
            _recover_waiting_orders(actor,headers)
            if not idle:_prepare_waiting_orders()
            elif _preparation_slots.acquire(blocking=False):
                try:queue.tick()
                finally:_preparation_slots.release()
        except Exception as error:
            __import__('logging').getLogger(__name__).warning('Orders background reconciliation retry kind=%s',type(error).__name__)
        finally:_recovery_slots.release()
    try:Thread(target=run,daemon=True,name='orders-reconciliation').start()
    except Exception:
        _recovery_slots.release();raise
    return True


def _fast_poll(version):
    return bool(re.fullmatch(r'1\.\d{1,3}\.\d{1,3}',version)) and tuple(map(int,version.split('.'))) >= (1,7,67)


def _kick_durable_recovery(actor,headers,idle):
    from orders_reconciliation import schedule,kick
    schedule(actor,headers,idle)
    return kick()


def desktop(token,*,slots=None,update=None):
    import product_upload_staff_queue as pairing
    import os_accounts
    from companion_poll_transaction import connection
    limiter=_orders_auth_slots if slots is None else slots
    with connection(queue.connect,slots=limiter) as conn, conn.cursor() as cur:
        # Authenticate through MVCC; another worker's long transaction must not
        # make Orders wait for the shared desktop heartbeat row lock.
        extra = '' if update is None else """,(SELECT value FROM app_settings
            WHERE key='orders_edge_update:v1' AND updated_at>now()-interval '55 seconds') AS offer"""
        cur.execute('SELECT actor_id'+extra+' FROM product_upload_desktop WHERE singleton AND token_hash=%s',
                    (pairing.digest(token),))
        row = cur.fetchone()
        if row and update is not None and row.get('offer'):
            update.update(row['offer'])
    if not row:
        raise PermissionError('Pair this desktop in Companion control first.')
    user = os_accounts.DEFAULT_STORE.get_user(row['actor_id'])
    queue.require_user(user)
    if not os_accounts.can_access_page(user, 'Upload Companion'):
        raise PermissionError('Orders companion access is required.')
    with connection(queue.connect,slots=limiter) as conn,conn.cursor() as cur:
        cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES('orders_companion_seen','true',now())
            ON CONFLICT(key) DO UPDATE SET updated_at=now()
            WHERE app_settings.updated_at<now()-interval '20 seconds'""")
    return user


async def ready_handoff(request, merge_supported):
    if (request.headers.get('x-sports-cave-orders-lease') == '1'
            and _fast_poll(request.headers.get('x-sports-cave-orders-version', ''))):
        from orders_handoff_delivery import poll
        return await run_in_threadpool(poll, request.headers.get('authorization', '')[7:], request.headers)
    return await _ready_handoff_inline(request, merge_supported)


async def _ready_handoff_inline(request, merge_supported):
    # Shared browser authentication is unavailable on this paired desktop.
    # Continue preparation, server readback and status sync without opening more
    # supplier tabs until its durable sign-in wait has reconciled.
    if request.headers.get('x-sports-cave-orders-signin-waiting')=='1':return None
    from prodigi_browser import claim
    browser = None
    preferred=request.headers.get('x-sports-cave-orders-continue','')
    priority={'preferred_order':preferred} if re.fullmatch(r'[A-Za-z0-9-]{1,100}',preferred) else {}
    if request.headers.get('x-sports-cave-orders-lease')=='1':priority['lease_supported']=True
    if merge_supported:
        from prodigi_units import claim as unit_claim
        from prodigi_numbered_hold import claim as hold_claim
        try:browser=await run_in_threadpool(hold_claim)
        except Exception as exc:
            __import__('logging').warning('Numbered hold claim deferred kind=%s',type(exc).__name__)
        if browser is None:browser=await run_in_threadpool(unit_claim)
        from prodigi_consolidation import claim as merge_claim
        if browser is None:browser=await run_in_threadpool(merge_claim)
    # Finish already-uploaded orders before starting another large transfer.
    if browser is None and request.headers.get('x-sports-cave-orders-qa')=='1':
        from prodigi_dashboard_qa import claim as qa_claim
        options=dict(tax_supported=request.headers.get('x-sports-cave-orders-tax')=='1',exact_item_supported=request.headers.get('x-sports-cave-orders-products')=='1',batch_supported=request.headers.get('x-sports-cave-orders-qa-batch')=='1',sequential_supported=request.headers.get('x-sports-cave-orders-sequential')=='1',item_qa_supported=request.headers.get('x-sports-cave-orders-item-qa')=='1',**priority)
        if request.headers.get('x-sports-cave-orders-api-quality')=='1':options['api_quality_supported']=True
        # Current leased clients already plan inside the general durable outbox.
        # Claim QA here so its delivery window is not nested behind another poll.
        browser=await run_in_threadpool(qa_claim,**options)
    # Continue the selected item through upload before choosing a sibling.
    if browser is None and request.headers.get('x-sports-cave-orders-browser')=='1':
        recovery={'upload_recovery_supported':True} if request.headers.get('x-sports-cave-orders-upload-recovery')=='1' else {}
        if request.headers.get('x-sports-cave-orders-preserve-editor')=='1':recovery['preserve_editor_supported']=True
        if request.headers.get('x-sports-cave-orders-retained-original')=='1':recovery['retained_upload_supported']=True
        if request.headers.get('x-sports-cave-orders-artwork-hold')=='1':recovery['hold_supported']=True
        if request.headers.get('x-sports-cave-orders-api-original-fallback')=='1':recovery['api_fallback_supported']=True
        browser=await run_in_threadpool(claim,exact_item_supported=request.headers.get('x-sports-cave-orders-products')=='1',reset_supported=request.headers.get('x-sports-cave-orders-reset')=='1',**recovery,**priority)
    if browser is None and request.headers.get('x-sports-cave-orders-products')=='1' and __import__('os').getenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','').lower()=='true':
        from prodigi_product_browser import claim as product_claim
        browser=await run_in_threadpool(product_claim,**priority)
    if browser is None and request.headers.get('x-sports-cave-orders-documents')=='1' and __import__('os').getenv('SPORTS_CAVE_PRODIGI_LEGACY_DOCUMENT_UPLOAD','').lower()=='true':
        from prodigi_document_browser import claim as document_claim
        browser=await run_in_threadpool(document_claim)
    return browser


async def tick(request):
    from product_upload_api import HEADERS, failure
    stage='request';started=time.monotonic()
    try:
        auth = request.headers.get('authorization', '')
        if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}', auth):
            raise PermissionError('A paired desktop credential is required.')
        # No provider URLs, artwork, QA claims or production actions from Edge.
        body = bytearray()
        async for block in request.stream():
            body.extend(block)
            if len(body) > 2:
                raise ValueError('Orders tick accepts no job instructions.')
        if bytes(body) not in (b'', b'{}'):
            raise ValueError('Orders tick accepts no job instructions.')
        if not queue.enabled():
            return JSONResponse({'enabled': False, 'job': None}, headers=HEADERS)
        stage='authentication'
        from companion_update import valid
        runtime_version=request.headers.get('x-sports-cave-orders-version','')
        build=request.headers.get('x-sports-cave-companion-build','')
        update={}
        if not valid(build) or build.split('+')[0]!=runtime_version:build=''
        actor=await run_in_threadpool(desktop, auth[7:], **({'update':update} if build else {}))
        fast_poll=_fast_poll(runtime_version)
        capabilities={key:request.headers.get(key,'') for key in (
            'x-sports-cave-orders-upload-recovery','x-sports-cave-orders-empty-editor',
            'x-sports-cave-orders-upload-ready','x-sports-cave-orders-fresh-page',
            'x-sports-cave-orders-preserve-editor',
            'x-sports-cave-orders-item-qa','x-sports-cave-orders-merge')}
        # Only the paired, versioned lease path can advertise the upgraded
        # insert inspection to the durable QA worker.
        if (fast_poll and build and request.headers.get('x-sports-cave-orders-lease')=='1'
                and request.headers.get('x-sports-cave-orders-insert-close')=='1'):
            capabilities['x-sports-cave-orders-insert-close']='1'
            if request.headers.get('x-sports-cave-orders-insert-wake')=='1':
                capabilities['x-sports-cave-orders-insert-wake']='1'
                if request.headers.get('x-sports-cave-orders-insert-visibility')=='1':
                    capabilities['x-sports-cave-orders-insert-visibility']='1'
        if not fast_poll:
            stage='reconciliation'
            await run_in_threadpool(_recover_waiting_orders,actor,capabilities)
        merge_supported=request.headers.get('x-sports-cave-orders-merge')=='1'
        from orders_automatic import kick as admit_orders
        admit_orders()
        value = None
        from prodigi_submission import kick
        kick()
        from prodigi_status_sync import kick as sync_supplier_status
        sync_supplier_status()
        stage='ready_handoff'
        browser = await ready_handoff(request,merge_supported)
        if browser is None and not fast_poll:
            stage='preparation'
            value = await run_in_threadpool(queue.tick)
            stage='prepared_handoff'
            browser = await ready_handoff(request,merge_supported)
        from starlette.background import BackgroundTasks
        background=BackgroundTasks()
        if runtime_version:
            background.add_task(_record_runtime_version,runtime_version,*([build] if build else []))
        from orders_runtime import record_poll
        kind='idle' if browser is None else browser.get('kind','artwork')
        if kind.startswith('merge'):kind='merge'
        background.add_task(record_poll,round((time.monotonic()-started)*1000),kind)
        if fast_poll:
            background.add_task(_kick_durable_recovery if request.headers.get('x-sports-cave-orders-lease')=='1' else _kick_recovery,
                                actor,capabilities,browser is None)
        elif browser is not None:background.add_task(_prepare_waiting_orders)
        refresh = None
        if (browser is None and fast_poll and request.headers.get('x-sports-cave-orders-channel-sync')=='1'
                and request.headers.get('x-sports-cave-orders-signin-waiting')!='1'):
            from orders_channel_sync import claim
            try:
                refresh = await run_in_threadpool(claim)
            except Exception as exc:
                __import__('logging').warning('Channel refresh deferred kind=%s',type(exc).__name__)
        if (build and update.get('current')==build and browser is None and not refresh
                and request.headers.get('x-sports-cave-orders-signin-waiting')!='1'):
            offer={'companion_update':update}
        else:offer={}
        return JSONResponse({'enabled': queue.enabled(), **offer, 'job':
            {'allocation_id': value['allocation_id'], 'status': value['status']} if value else None,
            'browser': browser, **({'channel_refresh':refresh} if refresh else {})}, headers=HEADERS,background=background)
    except Exception as error:
        import logging
        logging.getLogger(__name__).warning('Orders poll retry stage=%s kind=%s',stage,type(error).__name__)
        return failure(error)


from prodigi_artwork import serve as serve_artwork
from prodigi_documents import serve as serve_document


async def browser_action(request):
    from product_upload_api import HEADERS, failure
    stage='authentication'
    try:
        import json
        auth=request.headers.get('authorization','')
        if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}',auth):
            raise PermissionError('A paired desktop credential is required.')
        await run_in_threadpool(desktop,auth[7:],slots=_orders_action_auth_slots)
        stage='request_validation'
        raw=bytearray()
        async for block in request.stream():
            raw.extend(block)
            if len(raw)>512: raise ValueError('Orders receipt is too large.')
        body=json.loads(raw)
        is_permit=request.url.path.endswith('/permit')
        hold={}
        if is_permit and isinstance(body,dict) and 'held_order' in body:
            if (not re.fullmatch(r'prodigi_prepare:[1-9][0-9]*',str(body.get('key')))
                    or not isinstance(body['held_order'],str) or not re.fullmatch(r'[A-Za-z0-9-]{1,100}',body['held_order'])):
                raise ValueError('Invalid artwork pause receipt.')
            hold['held_order']=body.pop('held_order')
        if (not isinstance(body,dict) or (set(body) not in ({'key','token','sha256'},{'key','token','sha256','asset_id'}) if is_permit else set(body) not in ({'key','token'},{'key','token','stage'},{'key','token','stage','error'},{'key','token','stage','error','error_code'})) or
            not all(isinstance(v,str) for v in body.values()) or
            len(body.get('error',''))>240 or
            not re.fullmatch(r'[A-Za-z0-9_-]{43}',body['token'])):
            raise ValueError('Only an exact Orders handoff receipt is accepted.')
        if 'asset_id' in body and (not re.fullmatch(r'prodigi_prepare:[1-9][0-9]*',body['key'])
                or not re.fullmatch(r'[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}',body['asset_id'])):
            raise ValueError('Only the retained artwork original may accompany this Save permit.')
        if not is_permit and body.get('stage','readback') not in ('readback','download','open','signin','readiness','page','row','editor','reset-image','picker','transfer','uploaded','orientation','permit','save','product','product-search','product-select','product-readback','merge-hold','merge-hold-confirmed'):
            raise ValueError('Unknown browser stage.')
        if 'error_code' in body:
            from orders_execution_errors import ACK_UNAVAILABLE_CODE
            if (body['error_code']!=ACK_UNAVAILABLE_CODE or body.get('stage')!='download'
                    or not re.fullmatch(r'prodigi_prepare:[1-9][0-9]*',body['key'])):
                raise ValueError('Unknown execution failure receipt.')
        import os
        if (re.fullmatch(r'(?:document:)?prodigi_sandbox_test:[a-f0-9-]{36}',body['key']) and
            os.getenv('SPORTS_CAVE_PRODIGI_SANDBOX_ENABLED','').lower()!='true'):
            return JSONResponse({'status':'Stopped'},headers=HEADERS)
        from prodigi_browser import permit,finish
        if body['key'].startswith(('merge:','mergehold:')):
            from prodigi_numbered_hold import wire
            if wire(body['key']):
                from prodigi_numbered_hold import permit,finish
            else:
                from prodigi_consolidation import permit,finish
        if body['key'].startswith('document:'):
            from prodigi_document_browser import permit,finish
        if body['key'].startswith('product:'):
            from prodigi_product_browser import permit,finish
        kind=('product' if body['key'].startswith('product:') else
              'document' if body['key'].startswith('document:') else
              'merge' if body['key'].startswith(('merge:','mergehold:')) else 'artwork')
        stage=kind+('.permit' if is_permit else '.finish')
        extra={'error':body.get('error','')} if not body['key'].startswith('document:') else {}
        if 'error_code' in body:extra['error_code']=body['error_code']
        result=await run_in_threadpool(permit,body['key'],body['token'],body['sha256'],**hold,**({'asset_id':body['asset_id']} if 'asset_id' in body else {})) if is_permit else await run_in_threadpool(finish,body['key'],body['token'],body.get('stage','readback'),**extra)
        if not is_permit and kind=='product' and result.get('status')=='Awaiting browser upload':
            # finish() has committed the verified selection. Wake the existing
            # leased scheduler for this item rather than waiting for a poll.
            # Its normal routing, sibling locks and admission checks still apply.
            try:
                import orders_api_artwork
                orders_api_artwork.kick(draft_key=body['key'].removeprefix('product:'))
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning('Artwork wake deferred kind=%s',type(exc).__name__)
        return JSONResponse(result,headers=HEADERS)
    except Exception as error:
        __import__('logging').getLogger(__name__).warning('Orders browser request stopped stage=%s kind=%s sqlstate=%s',stage,type(error).__name__,getattr(error,'sqlstate',''))
        return failure(error)


async def dashboard_qa_action(request):
    from product_upload_api import HEADERS,failure
    stage='authentication'
    try:
        import json
        auth=request.headers.get('authorization','')
        if not re.fullmatch(r'Bearer [A-Za-z0-9_-]{43}',auth):raise PermissionError('A paired desktop credential is required.')
        await run_in_threadpool(desktop,auth[7:],slots=_orders_action_auth_slots)
        raw=bytearray()
        async for block in request.stream():
            raw.extend(block)
            if len(raw)>32768:raise ValueError('QA receipt is too large.')
        body=json.loads(raw)
        if (not isinstance(body,dict) or set(body) not in ({'key','token','evidence'},{'key','token','evidence','error'})
            or not isinstance(body['key'],str) or not isinstance(body['token'],str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{43}',body['token'])
            or not isinstance(body.get('error',''),str) or len(body.get('error',''))>240):raise ValueError('Invalid QA receipt.')
        from prodigi_dashboard_qa import permit,finish
        stage='permit_verification' if request.url.path.endswith('/permit') else 'finish_verification'
        result=await run_in_threadpool(permit,body['key'],body['token'],body['evidence']) if request.url.path.endswith('/permit') else await run_in_threadpool(finish,body['key'],body['token'],body['evidence'],body.get('error',''))
        if request.url.path.endswith('/finish') and result.get('status')=='Ready for manual payment':
            from prodigi_consolidation import kick_commit
            kick_commit()
            from prodigi_submission import kick
            kick() # Owner gate and durable order fence still precede any POST.
        return JSONResponse(result,headers=HEADERS)
    except Exception as error:
        __import__('logging').getLogger(__name__).warning('Orders QA request stopped stage=%s kind=%s sqlstate=%s',stage,type(error).__name__,getattr(error,'sqlstate',''))
        return failure(error)


from orders_certificate import open_certificate


async def restart_order(request):
    from files_upload_api import _request_user,_same_origin
    from product_upload_api import HEADERS,failure
    try:
        if not request.headers.get('origin') or not _same_origin(request):raise PermissionError('Request origin rejected.')
        user=await run_in_threadpool(_request_user,request,required_page='Orders')
        queue.require_user(user)
        body=await request.json()
        if not isinstance(body,dict) or set(body) not in ({'allocation_id'},{'allocation_id','split_failure_at'}) or type(body['allocation_id']) is not int or body['allocation_id']<=0:
            raise ValueError('Choose an allocated order to restart.')
        from prodigi_reset import reset_order
        current=await run_in_threadpool(queue.read,body['allocation_id'])
        if 'split_failure_at' in body:
            # A stale split action must never fall through to a full artwork Reset.
            from orders_delivery_recovery import recover_units
            from prodigi_units import PHASE
            stamp=body['split_failure_at']
            if (not isinstance(stamp,str) or not stamp or not current or not current.get('unit_split')
                    or (current.get('last_failure') or {}).get('at')!=stamp
                    or not await run_in_threadpool(recover_units,requested=current)):
                raise ValueError('Could not verify the stopped split and unchanged draft. Refresh the order and review both copies.')
            return JSONResponse({'status':PHASE},headers=HEADERS)
        if current and current.get('merge_pending'):
            from prodigi_consolidation import restart_qa
            result=await run_in_threadpool(restart_qa,user,body['allocation_id'])
        else:result=await run_in_threadpool(reset_order,user,body['allocation_id'])
        if result and result.get('status') in ('Queued','Preparing JPG','Checking QA','Awaiting dashboard QA','Checking dashboard QA'):
            def clear_request_failure():
                with queue.connect() as c,c.cursor() as q:
                    q.execute("UPDATE app_settings SET value=value || %s::jsonb,updated_at=now() WHERE key=%s",
                        (__import__('json').dumps(dict(active=False,resolved_at=queue.now())),queue.FAILURE_PREFIX+str(body['allocation_id'])))
            await run_in_threadpool(clear_request_failure)
        return JSONResponse({'status':(result or {}).get('status','Queued')},headers=HEADERS)
    except Exception as error:
        # Never log provider exception text: it can contain signed image URLs.
        import logging,traceback
        frames=traceback.extract_tb(error.__traceback__)
        location=' > '.join(f'{frame.filename.rsplit("/",1)[-1]}:{frame.lineno}:{frame.name}' for frame in frames[-6:])
        logging.getLogger(__name__).warning('Orders Reset stopped kind=%s sqlstate=%s location=%s',
            type(error).__name__,getattr(error,'sqlstate',''),location)
        return failure(error)


async def order_status(request):
    from files_upload_api import _request_user
    from product_upload_api import HEADERS,failure
    try:
        user=await run_in_threadpool(_request_user,request,required_page='Orders');queue.require_user(user)
        raw=request.query_params.get('allocations','')
        if len(raw)>2500 or not re.fullmatch(r'[1-9][0-9]*(?:,[1-9][0-9]*){0,199}',raw):
            raise ValueError('Choose up to 200 allocated editions.')
        ids=raw.split(',')
        from orders_prodigi_grid import batch_status,review
        saved=await run_in_threadpool(batch_status,ids)
        return JSONResponse({'orders':{aid:review(saved.get(aid),{'edition_order_id':aid},'') for aid in ids}},headers=HEADERS)
    except Exception as error:return failure(error)

from orders_wake import listen as orders_notifications
from orders_feed import feed as orders_row_feed
from orders_feed import page_counts as orders_page_counts
from orders_runtime import endpoint as orders_progress
from orders_runtime import metrics_endpoint as orders_metrics
from orders_execution import endpoint as orders_execution
from prodigi_signin import endpoint as prodigi_signin

ROUTES = (('/api/orders-companion/signin',prodigi_signin,('POST',)),('/api/orders/feed',orders_row_feed,('POST',)),('/api/orders/counts',orders_page_counts,('POST',)),('/api/orders-companion/notifications',orders_notifications,('GET',)),('/api/orders-companion/status',order_status,('GET',)),('/api/orders-companion/restart',restart_order,('POST',)),('/api/orders/certificate',open_certificate,('GET',)),('/api/orders-companion/qa/permit',dashboard_qa_action,('POST',)),
          ('/api/orders-companion/qa/finish',dashboard_qa_action,('POST',)),('/api/orders-companion/tick', tick, ('POST',)),
          ('/api/orders-companion/browser/permit',browser_action,('POST',)),
          ('/api/orders-companion/browser/finish',browser_action,('POST',)),
          ('/api/prodigi-artwork/{token}', serve_artwork, ('GET', 'HEAD')),
          ('/api/prodigi-document/{token}', serve_document, ('GET','HEAD')),
          ('/api/orders-companion/progress',orders_progress,('POST',)),
          ('/api/orders-companion/execution',orders_execution,('POST',)),
          ('/api/orders-companion/metrics',orders_metrics,('GET',)))
