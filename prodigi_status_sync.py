"""Bounded GET-only supplier tracking, independent of submission/PDF uploads.

One read per existing supplier order, shared by its numbered units. Durable
leases coordinate web/desktop processes; no countdown or supplier writes.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import threading
import json
from copy import deepcopy
import prodigi_preparation as prep
import prodigi_submission as submission
import prodigi_checkpoints as checkpoints
import prodigi_ticket_recovery as tickets

LOCK = 19721130
_gate = threading.Lock()
_start_gate = threading.Lock()
_thread = None
LABELS = {'submitted':'Submitted','paused':'Paused','on_hold':'On hold',
          'in_production':'In production','partially_shipped':'Partially shipped',
          'shipped':'Shipped','completed':'Completed','cancelled':'Cancelled','failed':'Failed'}
TERMINAL = {'completed','cancelled','failed'}


def after(seconds):
    return (datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat()


def budget(q):
    # Tracking must yield promptly during a database incident. These apply only
    # to this transaction, never to artwork/certificate uploads or other pages.
    q.execute("SET LOCAL lock_timeout='1s'")
    q.execute("SET LOCAL statement_timeout='3s'")


def save(value,*,expected=None):
    with prep.connect() as c,c.cursor() as q:
        budget(q)
        if expected and tickets.pending(expected) and not tickets.pending(value):
            # Never advance a ticket after its submission fence or a customer stop changed.
            if (value.get('status') != 'Certificate pending' or not tickets.bound(value)
                    or not tickets.fence_intact(q, value)):
                value = deepcopy(expected)
                value['message'] = 'Ticket recovery blocked by the submission record or a customer hold. Do not resubmit.'
                value['submission']['lease_until'] = prep.now()
        return prep.save(q,value,expected=expected)


def external_item(value,order):
    """Prove the existing unit, without asserting artwork bytes or automatic QA."""
    snap=value['snapshot']
    if prep.digest(snap)!=value.get('fingerprint'):raise ValueError('Saved supplier source changed.')
    item=prep.validate_order_identity(order,snap,value['order_id'],value['item_id'])
    assets=item.get('assets') or []
    if len(assets)!=1 or not isinstance(assets[0].get('url'),str) or not assets[0]['url'].startswith('https://'):
        raise ValueError('Production artwork is missing; manual review required.')
    return item


def external_assets_match(receipt,assets):
    # Older tracking receipts hashed the volatile download state along with
    # the URL. Reconstruct only that field, preserving every other attribute.
    if prep.digest(assets)==receipt.get('assets_hash'):return True
    if len(assets)!=1:return False
    for status in ('NotYetDownloaded','InProgress','Downloaded','Success','Complete','FailedToDownload','Error',
                   'not_yet_downloaded','in_progress','complete','error','success','downloaded'):
        if prep.digest([{**assets[0],'status':status}])==receipt.get('assets_hash'):return True
    return False


def observe_external(q,value,order):
    """Archive a stale failure and track confirmed production. No supplier writes/PDF."""
    if (value.get('submission') or value.get('status') not in ('Needs review','Needs QA','Queued','Preparing JPG')
            or order.get('status') not in submission.FINALISED):return None
    item=external_item(value,order)
    fence='prodigi_submit_order:'+value['order_id']
    q.execute('SELECT value FROM app_settings WHERE key=%s',(fence,))
    existing=q.fetchone()
    if existing and not existing['value'].get('observed_external'):return None
    stamp=prep.now()
    # A first external observation is not approval of a different asset.
    pinned=value.get('url_hash')
    matches=bool(pinned and prep.digest(item['assets'][0]['url'])==pinned)
    if (value.get('dashboard_qa') or {}).get('before'):
        matches=matches and checkpoints.matches_original(value,item)
    receipt=dict(observed_external=True,confirmed=True,finalised=True,supplier_status=order['status'],
        checked_at=stamp,confirmed_at=stamp,merchant_reference=str(order['merchantReference']),
        assets_hash=prep.digest(item['assets']) if matches else None,lease_until=stamp)
    q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) ON CONFLICT(key) DO NOTHING RETURNING key',
        (fence,json.dumps(dict(observed_external=True,allocation_id=value['allocation_id'],observed_at=stamp))))
    if not q.fetchone():
        q.execute('SELECT value FROM app_settings WHERE key=%s',(fence,))
        if not (q.fetchone() or {}).get('value',{}).get('observed_external'):
            raise ValueError('Supplier submission advanced; external observation deferred.')
    q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())',
        ('prodigi_external_history:'+str(value['allocation_id'])+':'+str(__import__('uuid').uuid4()),json.dumps(value)))
    value.update(status='Submitted',submission=receipt,checks={},
        message='Already '+LABELS[order['status']].lower()+' in Prodigi. Tracking only; no repeat upload or submission. Earlier automatic QA and the customer certificate are not confirmed.')
    value.pop('last_failure',None)
    value.pop('saved_readback_retry_at',None)
    value.pop('upload_retry_pending',None)
    value['supplier_sync']=dict(checked_at=stamp,status=order['status'],next_at=after(86400 if order['status'] in TERMINAL else 300))
    refresh(value,order,lambda _:None)
    prep.save(q,value)
    q.execute('UPDATE app_settings SET value=value || %s::jsonb,updated_at=now() WHERE key=%s',
        (json.dumps(dict(active=False,resolved_at=stamp)),prep.FAILURE_PREFIX+str(value['allocation_id'])))
    return value


def recent_held_save(value):
    """Watch for manual release while a recent held Save awaits verification."""
    receipt=value.get('browser') or {}
    if (receipt.get('started') is not True or not receipt.get('hold_verified_at')
            or receipt.get('last_stage') not in ('save','readback') or receipt.get('verified')):
        return False
    try:
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(receipt['save_permitted_at'])).total_seconds()
    except (KeyError,TypeError,ValueError):
        return False
    return 0<=age<3600


def reconcile_external():
    """One bounded GET-only stale-failure check; a reset/worker advance wins races."""
    with prep.connect() as c,c.cursor() as q:
        budget(q)
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
          AND value->>'status' IN ('Needs review','Needs QA') AND NOT value ? 'submission'
          AND NOT value ? 'merge_pending' AND NOT COALESCE((value->>'hidden')::boolean,false)
          AND COALESCE(value->>'order_id','')<>'' AND COALESCE(value->>'item_id','')<>''
          AND COALESCE((value->'supplier_sync'->>'next_at')::timestamptz,'epoch')<now()
          ORDER BY updated_at LIMIT 1 FOR UPDATE SKIP LOCKED""")
        row=q.fetchone()
        if not row:return
        value=row['value'];value.setdefault('supplier_sync',{})['next_at']=after(600)
        prep.save(q,value)
    expected=deepcopy(value)
    try:order=prep.Client().order(value['order_id'])
    except Exception:return  # Lease/backoff preserves the original failure.
    with prep.connect() as c,c.cursor() as q:
        budget(q)
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE NOWAIT',(row['key'],))
        current=q.fetchone()
        if not current or current['value']!=expected:return
        if (order.get('status') in ('paused','on_hold','submitted') and recent_held_save(value)):
            # Keep the ten-minute failure lease unless a fresh GET proves the
            # exact product and attached image. No retry of Save or Send now.
            external_item(value,order)
            value['supplier_sync']['next_at']=after(60)
            prep.save(q,value)
            return
        observe_external(q,value,order)


def refresh(value, order, persist, *, poll_interval=60, invoices=None):
    """Observe only the pinned supplier identity; never repeat submission/PDF."""
    if (value.get('submission') or {}).get('observed_external'):
        item=external_item(value,order)
        if order.get('status') in submission.ACCEPTED:
            from prodigi_download_guard import record_production
            blocked=record_production(value, order, item, after(max(300, poll_interval)))
            checkpoints.observe(value,order,item, matches=external_assets_match(value['submission'],item['assets']), invoices=invoices)
            if blocked:
                persist(value)
                return
        previous_external_issue=((value.get('supplier_sync') or {}).get('artwork_issue') or {}).get('active')
        receipt=value['submission'];state=order.get('status')
        if (state not in submission.ACCEPTED|{'cancelled','failed'} or str(order.get('merchantReference'))!=receipt['merchant_reference']):
            raise ValueError('Externally fulfilled supplier identity/artwork changed.')
        receipt.update(supplier_status=state,checked_at=prep.now())
        value['supplier_sync']=dict(checked_at=prep.now(),status=state,next_at=after(86400 if state in TERMINAL else max(300,poll_interval)))
        # A later hold/cancellation is a supplier fact, not a failed GET. Keep
        # the submission fence and any issued certificate; never restart it.
        from prodigi_print_transport import reported_issue
        if state not in {'cancelled','failed'} and not external_assets_match(receipt,item['assets']):
            # A reviewer can acknowledge this exact replacement without
            # disabling future change detection or recording automatic QA.
            issue=dict(active=True,kind='external_artwork_changed',detected_at=prep.now())
            asset=item['assets'][0]
            if (state in submission.FINALISED and not order.get('issues') and not reported_issue(order,item)
                    and asset.get('printArea')=='default'
                    and str(asset.get('status','')).casefold() in {'success','complete','downloaded'}):
                issue['replacement_assets_hash']=prep.digest(item['assets'])
            value['supplier_sync']['artwork_issue']=issue
            message='Prodigi artwork details changed. Verify the attachment on this existing order. No repeat submission.'
            if state=='on_hold' and (value.get('production_review') or {}).get('support_contacted') is True:
                issue['kind']='awaiting_support_verification'
                message='Order on hold. Support contacted. Awaiting Prodigi artwork verification. Do not submit again.'
            value.update(status='Needs review',message=message)
            persist(value);return
        if state not in {'cancelled','failed'} and reported_issue(order,item):
            value['supplier_sync']['artwork_issue']=dict(active=True,kind=reported_issue(order,item),detected_at=prep.now())
            value.update(status='Needs review',message='Prodigi reports an issue on this existing order. Review the artwork and production status. No repeat submission.')
            persist(value);return
        if state in {'cancelled','failed'}:
            value.update(status='Needs review',message='Prodigi reports '+state+'. Review this existing order; fulfilment will not repeat.')
            persist(value);return
        if value.get('status')=='Needs review' and previous_external_issue:
            value['status']='Submitted'
        value['message']='Prodigi reports '+LABELS[state].lower()+'. Tracking only; no repeat upload or submission. Earlier automatic QA and the customer certificate are not confirmed.'
        if (value.get('external_certificate') or {}).get('state')=='Complete' and value.get('certificate_url'):
            value['message']='Prodigi reports '+LABELS[state].lower()+'. Customer certificate uploaded. Historical automatic print QA remains unconfirmed.'
        persist(value);return
    before=(value.get('dashboard_qa') or {}).get('before') or {}
    if (str(order.get('id')) != str(value.get('order_id')) or
            str(order.get('merchantReference')) != str(before.get('merchantReference'))):
        raise ValueError('Supplier tracking identity mismatch.')
    state=order.get('status')
    if state not in LABELS:
        raise ValueError('Supplier tracking status is not recognised.')
    receipt=value['submission']
    receipt.update(supplier_status=state,checked_at=prep.now())
    previous_issue=(value.get('supplier_sync') or {}).get('artwork_issue') or {}
    value['supplier_sync']={'checked_at':prep.now(),'status':state,
        'next_at':after(86400 if state in TERMINAL else max(300 if state in submission.FINALISED else 60,poll_interval))}
    from prodigi_print_transport import reported_issue
    targets=[i for i in order.get('items',[]) if str(i.get('id'))==str(value.get('item_id'))]
    target=targets[0] if len(targets)==1 else None
    matched=checkpoints.matches_original(value,target)
    checkpoints.observe(value,order,target,matches=matched,invoices=invoices)
    issue=reported_issue(order,target) if target and state in submission.ACCEPTED else ''
    if (not issue and state in submission.ACCEPTED and target and not matched
            and checkpoints.revision(checkpoints.asset_of(target)) and value.get('url_hash')):
        issue='external_artwork_changed'
    if issue:
        from prodigi_numbered_hold import protect_changed
        try:protect_changed(value,order)
        except ValueError as exc:
            value['supplier_sync']['artwork_issue']=dict(active=True,kind=issue,detected_at=prep.now())
            value.update(status='Needs review',message=str(exc))
            persist(value)
            return
        value['supplier_sync']['artwork_issue']=dict(active=True,kind=issue,detected_at=prep.now(),
            previous_status=previous_issue.get('previous_status',value['status']))
        from prodigi_download_guard import HOLD_REASONS, hold_reason
        reason = hold_reason(order.get('issues'), receipt, previous_issue) if issue == 'supplier_reported_issue' else ''
        if reason:
            value['supplier_sync']['artwork_issue']['hold_reason'] = reason
            message = (HOLD_REASONS[reason][1] + ' Check the existing order history with Prodigi support. '
                       'Verify production and charges before taking action. Do not submit again.')
        else:
            message = ('Prodigi reported an artwork download failure.' if issue == 'artwork_download'
                       else 'Prodigi reported a supplier issue.')
            message += ' Review the existing order. Do not submit again.'
        if value.get('certificate_url'):
            message += ' Existing certificate retained.'
        value.update(status='Needs review', message=message)
        if issue=='external_artwork_changed':
            value['message']='Final artwork changed. Verify the numbered print on the existing order. Do not submit again.'
        persist(value);return
    if previous_issue.get('active'):
        # A disappearing issue flag is not proof that support attached the right
        # edition. Auto-clear only the unchanged pinned source after a fresh GET.
        value['supplier_sync']['artwork_issue']=previous_issue
        if (state in submission.FINALISED and matched and not order.get('issues')
                and receipt['artwork_checkpoint']['retrieval']=='retrieved'
                and len(targets)==1 and len(targets[0].get('assets') or [])==1
                and prep.digest(targets[0]['assets'][0].get('url'))==value.get('url_hash')
                and not value.get('supplier_artwork_recovery')):
            if 'support_ticket' in value:
                tickets.advance(value, order)
                persist(value)
                return
            from prodigi_print_transport import verify_item
            verify_item(value,value['snapshot'],targets[0])
            value.update(status=previous_issue.get('previous_status','Submitted'),
                message='Supplier production issue cleared. Prodigi downloaded the unchanged print image.')
            value['supplier_sync']['artwork_issue'].update(active=False,resolved_at=prep.now())
        persist(value);return
    if value.get('supplier_artwork_recovery'):
        value['supplier_sync']['artwork_issue']=dict(active=True,kind='awaiting_support_verification')
        value.update(status='Needs review',message='Replacement artwork was sent to Prodigi support. Awaiting confirmed attachment and production readback; the original submission and certificate are retained.')
        persist(value);return
    if value['status']=='Submitted' and state in {'cancelled','failed'}:
        value.update(status='Needs review',message='Prodigi reports '+state+'. Open the existing order for review.')
        persist(value)
    elif value['status']=='Submitted':
        class Readback:
            def order(self, order_id):
                if str(order_id)!=str(order['id']):raise ValueError('Wrong supplier order.')
                return order
        # Retain the full artwork/product/manifest checks before certificates.
        submission.run(value,Readback(),prep.resolve,persist,certificate=None)
    else:
        persist(value)


def tick(limit=20):
    with prep.connect() as c,c.cursor() as q:
        budget(q)
        q.execute('SELECT pg_try_advisory_xact_lock(%s) AS acquired',(LOCK,))
        if not q.fetchone()['acquired']:return
        # Reserve API capacity for uploads/QA. Prodigi v5 allows 1,000 reads and
        # writes/hour/key; passive tracking gets at most ~400 reads/hour as the
        # tracked population grows. One read still serves every order sibling.
        q.execute("""SELECT count(DISTINCT value->>'order_id') AS total FROM app_settings
          WHERE key LIKE 'prodigi_prepare:%%' AND value ? 'submission'
          AND NOT COALESCE((value->>'hidden')::boolean,false)
          AND (value->>'status' IN ('Submitted','Complete') OR
            (value->>'status'='Needs review' AND value#>>'{supplier_sync,artwork_issue,active}'='true'))
          AND (COALESCE(value#>>'{supplier_sync,status}','') NOT IN ('completed','cancelled','failed')
               OR (value ? 'support_ticket' AND value->>'status'='Needs review'
                  AND value#>>'{supplier_sync,status}'='completed'))""")
        poll_interval=max(60,int(q.fetchone()['total'])*9)
        q.execute("""SELECT key,value FROM app_settings
          WHERE key LIKE 'prodigi_prepare:%%' AND value ? 'submission'
          AND NOT COALESCE((value->>'hidden')::boolean,false)
          AND (value->>'status' IN ('Submitted','Complete') OR
            (value->>'status'='Needs review' AND value#>>'{supplier_sync,artwork_issue,active}'='true'))
          AND (COALESCE(value#>>'{supplier_sync,status}','') NOT IN ('completed','cancelled','failed')
               OR (value ? 'support_ticket' AND value->>'status'='Needs review'
                  AND value#>>'{supplier_sync,status}'='completed'))
          AND COALESCE((value->'supplier_sync'->>'next_at')::timestamptz,'epoch')<now()
          AND COALESCE((value->'submission'->>'lease_until')::timestamptz,'epoch')<now()
          ORDER BY COALESCE(value->'supplier_sync'->>'checked_at',''),updated_at
          LIMIT 200 FOR UPDATE SKIP LOCKED""")
        groups={}
        for row in q.fetchall():
            v=row['value'];oid=v.get('order_id')
            if not oid or (oid not in groups and len(groups)>=limit):continue
            groups.setdefault(oid,[]).append(v)
        # A single submission can have staggered per-item polling times.
        # Include its other waiting editions in this GET, but retain each
        # allocation's own lease, artwork checks and certificate job.
        claims={(oid,v['submission']['claim_id']) for oid,units in groups.items() for v in units
                if v['status']=='Submitted' and v['submission'].get('leader_allocation')
                and v['submission'].get('claim_id')}
        remaining=200-sum(map(len,groups.values()))
        if claims and remaining:
            q.execute("""SELECT value FROM app_settings
              WHERE key LIKE 'prodigi_prepare:%%' AND value->>'status'='Submitted'
              AND value->>'order_id'=ANY(%s)
              AND NOT COALESCE((value->>'hidden')::boolean,false) AND NOT value ? 'merge_pending'
              AND COALESCE(value->'supplier_sync'->>'status','') NOT IN ('completed','cancelled','failed')
              AND (value->'supplier_sync'->>'next_at')::timestamptz>=now()
              AND COALESCE((value->'submission'->>'lease_until')::timestamptz,'epoch')<now()
              LIMIT %s FOR UPDATE SKIP LOCKED""",([str(oid) for oid,_ in claims],remaining))
            for row in q.fetchall():
                v=row['value'];oid=v.get('order_id')
                if (oid,(v.get('submission') or {}).get('claim_id')) in claims:
                    groups[oid].append(v)
        for v in (unit for units in groups.values() for unit in units):
            v.setdefault('supplier_sync',{})['next_at']=after(120)
            # Submission reconciliation cannot race this production readback.
            v['submission']['lease_until']=after(300)
            prep.save(q,v)
    def read(oid):
        # Search only opted-in Inbox tickets, off the DB transaction. Always
        # read Prodigi after mail so a notice cannot certify an old response.
        notices = [tickets.mailbox_update(v) for v in groups[oid]]
        try:return prep.Client().order(oid), notices
        except Exception:return None, notices
    invoices=checkpoints.billing_reader()
    with ThreadPoolExecutor(max_workers=4,thread_name_prefix='prodigi-read') as pool:
        ordered = sorted(groups, key=lambda oid: any(tickets.pending(v) for v in groups[oid]))
        for oid, (order, notices) in zip(ordered, pool.map(read, ordered)):
            for value, notice in zip(groups[oid], notices):
                expected=deepcopy(value)
                if notice:
                    value['support_ticket'] = notice
                try:
                    if order is None:raise ValueError('Supplier status temporarily unavailable.')
                    refresh(value,order,lambda _:None,poll_interval=poll_interval,invoices=invoices)
                except Exception:
                    # Preserve last good supplier state and certificate. Back off
                    # instead of treating a network failure as a production failure.
                    value.setdefault('supplier_sync',{}).update(next_at=after(60),delayed=True)
                finally:
                    if tickets.pending(value) and (value.get('supplier_sync') or {}).get('status') == 'completed':
                        value['supplier_sync']['next_at'] = after(max(300, poll_interval))
                    value['submission']['lease_until']=prep.now()
                    save(value,expected=expected)
    submission.kick()
    # A failed draft can be fulfilled outside the Companion. Discover that
    # without granting Save, submit, certificate or payment authority.
    try:reconcile_external()
    except Exception:
        __import__('logging').getLogger(__name__).info('External supplier status reconciliation deferred')


def kick():
    if not prep.enabled() or not _gate.acquire(blocking=False):return
    def work():
        try:tick()
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Supplier status sync delayed')
        finally:_gate.release()
    threading.Thread(target=work,daemon=True,name='orders-status').start()


def start_worker():
    """Keep tracking alive while the artwork worker is busy or Edge is closed."""
    global _thread
    if not prep.enabled():return
    with _start_gate:
        if _thread and _thread.is_alive():return
        def loop():
            wake=threading.Event()
            while True:
                kick()
                try:
                    from prodigi_numbered_hold import kick as protect
                    protect()
                    from prodigi_draft_worker import kick as drafts
                    drafts()
                except Exception:
                    __import__('logging').exception('Numbered order protection sweep deferred')
                wake.wait(15)
        _thread=threading.Thread(target=loop,daemon=True,name='orders-status-clock')
        _thread.start()
