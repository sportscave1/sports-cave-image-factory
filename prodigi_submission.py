"""QA-gated submission of existing orders; durable intent forbids repeat submits.

Disabled until an owner activates it in the OS. Supplier delay settings belong
to Prodigi. Only owner-scoped verified numbered orders can resume. No creation or payment settings.
"""
import json
from copy import deepcopy
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import prodigi_preparation as prep

SETTING='orders_submit_after_qa'
LOCK=19721129
ACCEPTED={'submitted','paused','on_hold','in_production','partially_shipped','shipped','completed'}
FINALISED={'in_production','partially_shipped','shipped','completed'}
_gate=threading.Lock()

class StaleQA(ValueError):pass


def setting():
    with prep.connect() as c,c.cursor() as q:
        q.execute('SELECT value FROM app_settings WHERE key=%s',(SETTING,))
        row=q.fetchone()
    return row['value'] if row else {'enabled':False}


def configure(user,enabled):
    prep.require_user(user)
    value=dict(enabled=bool(enabled),actor=str(user['id']),changed_at=prep.now())
    previous=setting()
    if previous.get('numbered_guard_since') and previous.get('actor')==value['actor']:
        value['numbered_guard_since']=previous['numbered_guard_since']
    with prep.connect() as c,c.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()',
                  (SETTING,json.dumps(value)))
    return value


def pending_original(value,order,item,snap):
    """Prove one exact API original directly when draft download has not begun."""
    api=value.get('api_artwork') or {}
    browser=value.get('browser') or {}
    before=(value.get('dashboard_qa') or {}).get('before') or {}
    prior=[i for i in before.get('items') or [] if str(i.get('id'))==str(item['id'])]
    assets=item.get('assets') or []
    output=snap['output']
    if (order.get('status')!='draft' or str(before.get('id'))!=str(order['id'])
            or before.get('status')!='draft' or len(prior)!=1 or len(assets)!=1
            or prior[0].get('assets')!=assets
            or assets[0].get('status')!='NotYetDownloaded' or item.get('sizing')!='fitPrintArea'
            or api.get('phase')!='verified' or api.get('browser_fallback')
            or browser.get('api_artwork') is not True or browser.get('supplier_original_bytes_verified') is not True
            or not api.get('asset_id') or api['asset_id']!=browser.get('original_asset_id')
            or not output.get('sha256') or api.get('source_sha256')!=output['sha256']
            or browser.get('original_sha256')!=output['sha256']):
        return None
    from prodigi_print_transport import approved,verify_item
    url=assets[0]['url']
    if approved(url).hostname=='productimagegenerator.services.prodigi.com':return None
    # Direct originals require a full stream, archived byte count and SHA-256.
    proof=verify_item(value,snap,item)
    if (proof['source_sha256']!=output['sha256'] or proof['bytes']!=output['bytes']
            or proof['url_hash']!=value['url_hash']):
        raise ValueError('Draft print image proof differs from the numbered original.')
    from prodigi_download_guard import original_key
    return original_key(order,item)


def require_artwork(order,*,originals=(),production_readback=False):
    """Asset status is volatile and excluded from the QA hash. Check every current slot."""
    from urllib.parse import urlsplit
    from prodigi_download_guard import proved_pending
    from prodigi_client import ReadUnavailable
    items=order.get('items')
    if not isinstance(items,list) or not items:
        raise ValueError('No supplier items available for artwork verification.')
    waiting=False
    for item in items:
        assets=item.get('assets') if isinstance(item,dict) else None
        if not isinstance(assets,list) or len(assets)!=1 or not isinstance(assets[0],dict):
            raise ValueError('Missing or ambiguous artwork. Check every supplier item before release.')
        asset=assets[0]
        url=asset.get('url')
        if (asset.get('printArea')!='default' or not isinstance(url,str) or not url.startswith('https://')
                or not urlsplit(url).hostname or any(c.isspace() for c in url)):
            raise ValueError('A supplier item has no valid print image. Keep the order paused.')
        state=str(asset.get('status','')).casefold().replace('_','')
        if proved_pending(order,item,originals):
            continue
        if state in ('inprogress','notyetdownloaded'):
            waiting=True
            continue  # A later failed or missing slot must take priority.
        # Only a verified post-submit production read can use a downloaded
        # original. Draft, paused and pre-POST gates remain strict.
        if production_readback and order.get('status') in FINALISED and state in ('downloaded','success'):
            continue
        if state!='complete':
            raise ValueError('Prodigi has not confirmed every print image. Keep this order paused.')
    if waiting:
        raise ReadUnavailable('Waiting for Prodigi to finish downloading every print image. Keep this order paused.')


def checked_unit(value,provider,resolver,authorisation,order=None):
    from inbox_companion import submission_guard
    from prodigi_dashboard_qa import current,current_for_order,pinned_order,POLICY,CHECKS
    submission_guard(value)
    receipt=value.get('dashboard_qa') or {};qa=value.get('qa') or {}
    if (not authorisation.get('enabled') or qa.get('policy')!=POLICY or not receipt.get('verified')
        or set(qa.get('checks') or {})!=set(CHECKS) or not all(v is True for v in qa['checks'].values())):
        raise ValueError('Submission requires activated owner authorisation and every automatic QA check.')
    if receipt.get('source')=='prodigi-v5-draft':
        from prodigi_draft_worker import configuration
        config=configuration()
        if (not config or config['numbered_guard_since']!=receipt.get('since')
                or not authorisation.get('numbered_guard_since')):
            raise StaleQA('Cloud draft scope changed. Refreshing supplier QA.')
    stamp=datetime.fromisoformat(receipt['checked_at'])
    age=(datetime.now(timezone.utc)-stamp).total_seconds()
    if not -30<=age<=300 or receipt['checked_at']<authorisation['changed_at']:
        raise StaleQA('Refreshing automatic QA before submission.')
    snap,order,item=current(value,provider,resolver) if order is None else current_for_order(value,order,resolver)
    if str((snap.get('recipient') or {}).get('address',{}).get('countryCode','')).upper()=='US':
        from prodigi_dashboard_qa import TAX_POLICY
        if receipt.get('tax_policy')!=TAX_POLICY or receipt.get('tax_collected') is not True or order.get('usSalesTaxAlreadyCollected') is False:
            raise StaleQA('Refreshing the saved sales-tax declaration before submission.')
    pinned=pinned_order(order);pinned['shippingMethod']=order.get('shippingMethod')
    if prep.digest(pinned)!=receipt.get('validated_order_hash'):
        require_artwork(order)  # Report missing slots even when the order also changed.
        raise ValueError('The supplier order changed after QA. Recheck this exact order before submission.')
    return snap,order,item


def verify_original(candidate):
    # Only GETs run in parallel. Source reads, reservations and POST stay serial.
    import requests
    from prodigi_client import ReadUnavailable
    from prodigi_print_transport import verify_item
    unit,snap,order,item=candidate
    try:
        if item['assets'][0].get('status')=='NotYetDownloaded':
            return pending_original(unit,order,item,snap)
        browser=unit.get('browser') or {}
        if (str(item['assets'][0].get('status')).casefold()=='complete'
                and (browser.get('api_artwork') or browser.get('original_binding_policy'))):
            verify_item(unit,snap,item)
    except requests.RequestException:
        raise ReadUnavailable('Original download interrupted. Rechecking the saved print before submission.') from None


def checked(value,provider,resolver,authorisation,*,units=None,proofs=None,track_held=False,numbered=False):
    from prodigi_stage import resolver_once
    from prodigi_order_group import members,WaitingForItems
    from prodigi_download_guard import check_group
    resolver=resolver_once(resolver)
    snap,order,item=checked_unit(value,provider,resolver,authorisation)
    if order.get('status')=='draft' and 'submit' not in order.get('allowedActions',[]):
        raise ValueError('Prodigi does not allow this existing order to be submitted through the API. Open it for manual handling.')
    group=members(value,order,resolver)
    candidates=[(value,snap,order,item)]
    for unit in group:
        if unit['allocation_id']==value['allocation_id']:continue
        if unit['status'] not in ('Ready for manual payment','Awaiting production image') and not unit.get('submission'):
            raise WaitingForItems('Waiting for every numbered item in this order to pass QA before submission.')
        candidates.append((unit,*checked_unit(unit,provider,resolver,authorisation,order)))
    if len(group)>1:
        with ThreadPoolExecutor(max_workers=4,thread_name_prefix='prodigi-original') as pool:
            originals=set(pool.map(verify_original,candidates))
    else:
        originals={verify_original(candidates[0])}
    originals.discard(None)
    from prodigi_client import ReadUnavailable
    try:
        require_artwork(order,originals=originals)
    except ReadUnavailable:
        # A protected Save can leave retrieval pending until manual release.
        # Only the reservation path can adopt this existing order. Never
        # issue a draft proof or relax the independent pre-POST check.
        from prodigi_checkpoints import matches_original
        if (not track_held or order.get('status') not in ('paused','on_hold')
                or order.get('issues') or not (numbered or any((u.get('browser') or {}).get('hold_verified_at') for u in group))
                or not all(matches_original(u,i) for u,_,_,i in candidates)):
            raise
    else:
        if len(group)>1:check_group(order,originals=originals)
    if units is not None:units.extend(group)
    if proofs is not None:proofs.update(originals)
    return order


def complete_certificate(value,*,record_qa=True):
    """Existing Shopify certificate/account flow; never marks Shopify shipped."""
    import certificate_frame_fulfilment as frames
    if frames.is_unit(value['allocation_id']):
        return frames.completed_certificate_reference(value,prep.connect)
    import os_pages,certificate_job,supabase_backend
    rows,_=os_pages.prodigi_find_order_rows_from_cache(value['snapshot']['order_reference'])
    rows=[r for r in rows if str(r.get('edition_order_id'))==str(value['allocation_id'])]
    if len(rows)!=1:raise ValueError('Submitted order certificate row is missing or ambiguous.')
    row=dict(rows[0])
    if not record_qa:
        import order_refunds
        if order_refunds.blocked(row):raise ValueError('Refunded certificate order requires review.')
        from orders_external_certificates import validate_allocation
        unit=validate_allocation(value)
        def key(v):return str(v or '').rsplit('/',1)[-1]
        if (key(row.get('shopify_order_id'))!=key(unit['shopify_order_id'])
                or key(row.get('shopify_line_item_id'))!=key(unit['shopify_line_item_id'])
                or int(row.get('edition_number') or 0)!=unit['edition_number']
                or int(row.get('edition_total') or row.get('edition_limit') or 0)!=unit['edition_total']):
            raise ValueError('Certificate row differs from the current allocated order and edition.')
    result=certificate_job.run_certificate_job_with_timeout(row,source_page='Prodigi',upload=True)
    if (not result.get('ok') or result.get('metafields_synced') is False
            or not record_qa and result.get('metafields_synced') is not True):
        raise ValueError(result.get('error') or 'Certificate/account upload is not confirmed.')
    record=result.get('record') or {}
    url=record.get('certificate_pdf_url') or record.get('pdf_url') or record.get('certificate_url')
    if not url or not url.startswith('https://'):raise ValueError('Uploaded certificate has no confirmed hosted PDF.')
    if not record_qa:
        os_pages.bump_supabase_cache_version('orders','order-summary')
        return url  # Certificate evidence never manufactures historical print QA.
    row.update(certificate_pdf_url=url,shopify_file_url=url)
    answers={k:'Yes' for k in prep.CHECKS}
    _,saved=os_pages.prodigi_upsert_dispatch_row([],row,status='Complete',qa_answers=answers,
        notes='Supplier submission confirmed; automatic dashboard QA passed. Supplier status: '+value['submission']['supplier_status'])
    supabase_backend.upsert_prodigi_dispatch_row(saved,ensure_schema_first=False)
    os_pages.bump_supabase_cache_version('orders','order-summary')
    return url


def run(value,provider,resolver,persist,certificate=complete_certificate,*,may_post=False,authorisation=None,before_post=None):
    """Only a caller holding the freshly committed intent may POST once."""
    receipt=value.get('submission') or {}
    if receipt.get('observed_external'):
        from prodigi_status_sync import refresh
        refresh(value,provider.order(value['order_id']),persist)
        return value  # Observation never acquires submit, QA or certificate authority.
    if may_post and not receipt.get('adopted_paused'):
        try:
            units=[];proofs=set()
            current=checked(value,provider,resolver,authorisation or {},units=units,proofs=proofs)
            if current.get('status') in ('paused','on_hold'):receipt['adopted_paused']=True
            else:
                # Original downloads and sibling checks can take time. Read again
                # before spending the durable POST permit, with no DB lock held.
                from prodigi_dashboard_qa import pinned_order
                latest=provider.order(value['order_id'])
                require_artwork(latest,originals=proofs)
                if (latest.get('status')!='draft' or not prep.editable_order(latest)
                        or 'submit' not in latest.get('allowedActions',[])
                        or latest.get('shippingMethod')!=current.get('shippingMethod')
                        or latest.get('usSalesTaxAlreadyCollected')!=current.get('usSalesTaxAlreadyCollected')
                        or pinned_order(latest)!=pinned_order(current)):
                    raise ValueError('The supplier draft changed during final verification. Submission blocked.')
                from prodigi_submission_recovery import POLICY
                if receipt.get('policy')==POLICY:
                    if before_post is None:raise ValueError('The exact submission POST fence is required.')
                    before_post(value,units,authorisation or {})
                provider.submit(value['order_id'])
        except Exception as error:
            receipt['request_issue']=str(error) if isinstance(error,ValueError) else 'Supplier acknowledgement uncertain.'
    try:
        order=provider.order(value['order_id'])
        if str(order.get('id'))!=str(value['order_id']):raise ValueError('Supplier returned a different order.')
        state=order.get('status')
        # Match identity even after the provider has moved beyond editable draft.
        before=value['dashboard_qa'].get('before') or {}
        if str(order.get('merchantReference'))!=str(before.get('merchantReference')):
            raise ValueError('Supplier order reference changed; review this exact order.')
        if state in ACCEPTED or state in ('failed','cancelled'):
            receipt.update(supplier_status=state,checked_at=prep.now())
        if state not in ACCEPTED:
            receipt['lease_until']=prep.now()
            value.update(status='Submission uncertain',message='Submission not confirmed ('+str(state)+'). Open the same order for review; it will not be submitted again automatically.')
            persist(value);return value
        import prodigi_checkpoints as checkpoints
        targets=[i for i in order.get('items') or [] if str(i.get('id'))==str(value['item_id'])]
        target=targets[0] if len(targets)==1 else None
        matched=checkpoints.matches_original(value,target)
        checkpoints.observe(value,order,target,matches=matched)
        from prodigi_order_group import manifest
        from prodigi_numbered_hold import protect_changed
        protect_changed(value,order)
        expected=receipt.get('items') or manifest(before)
        if not expected or manifest(order)!=expected:
            raise ValueError('Supplier items or artwork changed after QA. Check the order before release.')
        if receipt.get('numbered_action')=='resume' and state in ('paused','on_hold') and receipt.get('request_issue'):
            raise ValueError('Release not confirmed. Review the existing hold. '+receipt['request_issue'])
        # A real POST can start the edit window before Prodigi fetches the
        # original. Track that acknowledgement without certifying a download.
        from prodigi_client import ReadUnavailable
        if state in FINALISED:
            import re
            from prodigi_print_transport import reported_issue
            # Preserve supplier production independently of artwork readiness.
            # Store only short status codes, never URLs or provider messages.
            receipt['asset_states']=[s if re.fullmatch('[a-zA-Z_]{1,48}',s) else 'unknown'
                for item in order['items'] for asset in item.get('assets',[])
                for s in [str(asset.get('status') or 'missing')]]
            if order.get('issues') or any(reported_issue(order,i) for i in order['items']):
                value.setdefault('supplier_sync',{}).update(artwork_issue=dict(active=True,
                    kind='supplier_reported_issue',detected_at=prep.now(),previous_status='Submitted'))
                receipt['lease_until']=prep.now()
                value.update(status='Needs review',message='Prodigi reports a supplier issue after submission. Check the existing order before issuing a certificate.')
                persist(value)
                return value
        try:
            require_artwork(order,production_readback=True)
        except ReadUnavailable:
            items=order.get('items') or []
            if (receipt.get('adopted_paused') and receipt.get('protected_save')
                    and (not receipt.get('attempted_at') or receipt.get('numbered_action')=='resume')
                    and (not receipt.get('request_issue') or state in FINALISED)
                    and not order.get('issues') and matched and value['dashboard_qa'].get('verified') is True):
                receipt.update(download_pending=True,lease_until=prep.now())
                value.update(status='Submitted',message=(
                    'Paused indefinitely before artwork save. Review this existing order in Prodigi for manual release. Image download still pending.'
                    if state in ('paused','on_hold') else
                    'Prodigi reports the order has advanced. Waiting for image download confirmation before issuing the certificate.'))
                persist(value)
                return value
            if state in FINALISED and receipt.get('attempted_at') and not receipt.get('request_issue'):
                receipt.update(download_pending=True,lease_until=prep.now())
                value.update(status='Submitted',message='Prodigi reports production. Waiting for artwork download confirmation before issuing the certificate.')
                persist(value)
                return value
            if (state not in ('submitted','paused','on_hold') or order.get('issues')
                    or not receipt.get('attempted_at') or receipt.get('request_issue')
                    or receipt.get('confirmed') or receipt.get('adopted_paused')
                    or before.get('status')!='draft' or value['dashboard_qa'].get('verified') is not True
                    or not target or prep.digest(target['assets'][0]['url'])!=value.get('url_hash')):
                raise
            if len(items)>1:
                # The spent group permit and exact manifest prove a single handoff,
                # never a successful download. Every sibling remains tracking-only.
                from prodigi_submission_recovery import POLICY
                if (receipt.get('policy')!=POLICY or receipt.get('phase')!='posting'
                        or not receipt.get('leader_allocation') or not receipt.get('claim_id')
                        or receipt.get('items')!=manifest(order)):
                    raise
            elif ((value.get('api_artwork') or {}).get('phase')!='verified'
                    or (value.get('browser') or {}).get('supplier_original_bytes_verified') is not True
                    or (value.get('browser') or {}).get('api_artwork') is not True):
                raise
            receipt.update(download_pending=True,lease_until=prep.now())
            value.update(status='Submitted',message=(
                'Prodigi received the order and reports a hold. Check its editing countdown or pause in Prodigi. Do not submit again.'
                if state in ('paused','on_hold') else
                'Prodigi received the order. Artwork download and production are pending. Tracking only. Do not submit again.'))
            persist(value)
            return value
        receipt.pop('download_pending',None)
        receipt.update(confirmed=True,confirmed_at=receipt.get('confirmed_at') or prep.now())
        if state not in FINALISED:
            receipt['lease_until']=prep.now()
            value.update(status='Submitted',message=(
                'Artwork QA passed. An indefinite pause was verified before Save. Check the current hold and release manually in Prodigi.'
                if state in ('paused','on_hold') and (receipt.get('protected_save') or (value.get('browser') or {}).get('hold_verified_at'))
                else 'Submitted to Prodigi Â· supplier reports on hold. Open Prodigi to review its current hold/countdown; payment and production are not confirmed.'
                if state=='on_hold' else 'Existing Prodigi order verified Â· pause preserved; payment and production are not confirmed.'
                if state=='paused' and receipt.get('adopted_paused')
                else 'Submitted to Prodigi Â· awaiting payment/production under your supplier countdown.'))
            persist(value);return value
        items=order.get('items') or []
        mapping=value['snapshot']['mapping']
        target=[i for i in items if str(i.get('id'))==str(value['item_id'])]
        if (len(target)!=1 or target[0].get('quantity')!=1
            or target[0].get('sku')!=mapping['prodigi_code'] or len(target[0].get('assets') or [])!=1
            or prep.digest(target[0]['assets'][0].get('url'))!=value.get('url_hash')):
            raise ValueError('The finalised order artwork or product differs from its verified unit; review before certificate upload.')
        if not matched:
            raise ValueError('Final print revision changed. Verify the existing supplier attachment.')
        if len(items)>1:
            from prodigi_order_group import manifest
            if manifest(order)!=receipt.get('items'):raise ValueError('The finalised order items differ from their QA submission manifest.')
        receipt.update(finalised=True,finalised_at=receipt.get('finalised_at') or prep.now())
        value.update(status='Certificate pending',message='Prodigi accepted this order. Uploading the customer certificate; no repeat submission.')
        persist(value)
    except Exception as error:
        receipt['lease_until']=prep.now()
        if isinstance(error,ValueError) and receipt.get('supplier_status') in FINALISED:
            value.update(status='Submission uncertain',message='Production reported. Certificate verification blocked. '+str(error).split(' Keep this order paused.')[0])
        else:
            value.update(status='Submission uncertain',message=str(error) if isinstance(error,ValueError) else 'Supplier readback unavailable. The same order will be checked without resubmitting.')
        persist(value);return value
    # Passive status reconciliation validates production without waiting for a
    # PDF upload. The existing leased certificate worker finishes that job.
    if certificate is None:
        receipt['lease_until']=prep.now()
        persist(value)
        return value
    try:
        value['certificate_url']=value.get('certificate_url') or certificate(value)
        value.pop('last_failure',None)
        value.update(status='Complete',message='Supplier submission and customer certificate upload confirmed.')
    except Exception as error:
        value.update(status='Certificate pending',message='Order already submitted. Certificate upload needs retry; submission will not repeat.')
        prep.record_failure(value,'certificate_after_submission',str(error) if isinstance(error,ValueError) else 'Certificate upload failed.')
    receipt['lease_until']=prep.now()
    persist(value)
    return value


def tick():
    from prodigi_submission_recovery import recover_unspent
    try:
        if recover_unspent():return
    except Exception:
        __import__('logging').getLogger(__name__).warning('Submission preflight scan deferred')
    from prodigi_consolidation import admit_pending
    from companion_poll_transaction import PollBusy
    try:
        if admit_pending() is False:return # another admission/readback owns this decision
    except PollBusy:
        # Preserve the consolidation decision barrier. Capacity pressure is a
        # deferred tick, not a crashed worker and never permission to bypass QA.
        __import__('logging').getLogger(__name__).info('Orders submission deferred reason=consolidation_busy')
        return
    authorisation=setting()
    # Reconciliation and certificate retries continue if new submissions pause.
    with prep.connect() as c,c.cursor() as q:
        q.execute('SELECT pg_try_advisory_xact_lock(%s) AS acquired',(LOCK,))
        if not q.fetchone()['acquired']:return
        # A known failed sibling needs its artwork/QA repaired first. Expiring
        # the passed sibling's receipt must not repeatedly refresh that whole
        # blocked group and occupy the browser ahead of other ready orders.
        # Once the blocker advances, checked() still requires fresh full QA.
        q.execute("""SELECT key,value FROM app_settings p WHERE key LIKE 'prodigi_prepare:%%'
          AND NOT COALESCE((value->>'hidden')::boolean,false) AND NOT value ? 'merge_pending' AND (
           (value->>'status' IN ('Ready for manual payment','Awaiting production image') AND %s AND NOT value ? 'submission'
            AND COALESCE((value->>'submit_check_after')::timestamptz,'epoch')<now()
            AND NOT EXISTS (SELECT 1 FROM app_settings blocked
              WHERE blocked.key LIKE 'prodigi_prepare:%%' AND blocked.key<>p.key
                AND blocked.value->>'order_id'=p.value->>'order_id'
                AND COALESCE(p.value->>'order_id','')<>''
                AND NOT COALESCE((blocked.value->>'hidden')::boolean,false)
                AND blocked.value->>'status'='Needs QA'
                AND blocked.value->'dashboard_qa'->>'verified'='true')) OR
           (value->>'status' IN ('Submitting','Submission uncertain','Certificate pending') AND
            (value->>'status'='Certificate pending' OR updated_at<now()-interval '30 seconds')
            AND COALESCE((value->'submission'->>'lease_until')::timestamptz,'epoch')<now()))
          ORDER BY CASE value->>'status' WHEN 'Ready for manual payment' THEN 0 WHEN 'Awaiting production image' THEN 0
            WHEN 'Submitting' THEN 1 WHEN 'Submission uncertain' THEN 1
            WHEN 'Certificate pending' THEN 2 ELSE 3 END,updated_at
          LIMIT 1 FOR UPDATE SKIP LOCKED""",(bool(authorisation.get('enabled')),))
        row=q.fetchone()
        if not row:return
    # Release the candidate transaction before supplier/source reads. The final
    # transaction below rechecks every sibling and the owner setting atomically.
    value=row['value'];before=deepcopy(value);may_post=not bool(value.get('submission'))
    units=[];problem=None;numbered_action=None
    if may_post:
        from prodigi_order_group import WaitingForItems,refresh_qa
        try:
            from prodigi_release_guard import scope,preflight
            provider=prep.Client()
            numbered=scope(value,authorisation)
            order=checked(value,provider,prep.resolve,authorisation,units=units,track_held=True,numbered=numbered)
            if numbered:
                numbered_action=preflight(provider,order,units,authorisation)
        except (WaitingForItems,StaleQA,ValueError) as error:problem=error
        except Exception as error:
            # A temporary dependency outage must not monopolise the oldest slot.
            __import__('logging').warning('Numbered preflight deferred kind=%s',type(error).__name__)
            problem=__import__('prodigi_client').ReadUnavailable('Order verification unavailable. Retrying this order only.')
    expected={v['allocation_id']:deepcopy(v) for v in units} if problem is None and units else {value['allocation_id']:before}
    with prep.connect() as c,c.cursor() as q:
        q.execute('SELECT pg_advisory_xact_lock(%s)',(LOCK,))
        q.execute("SELECT value FROM app_settings WHERE key=%s FOR UPDATE NOWAIT",(row['key'],))
        current=q.fetchone()
        if not current or current['value']!=before:return
        if may_post:
            q.execute('SELECT value FROM app_settings WHERE key=%s FOR SHARE',(SETTING,))
            current_setting=q.fetchone()
            if not current_setting or current_setting['value']!=authorisation:return
            if problem is not None:
                if isinstance(problem,WaitingForItems):
                    value.update(message=str(problem),submit_check_after=(datetime.now(timezone.utc)+timedelta(seconds=60)).isoformat())
                    prep.save(q,value)
                elif isinstance(problem,StaleQA):refresh_qa(q,value)
                elif isinstance(problem,__import__('prodigi_client').ReadUnavailable):
                    value.update(status='Awaiting production image',message=str(problem),
                        submit_check_after=(datetime.now(timezone.utc)+timedelta(seconds=60)).isoformat())
                    prep.save(q,value)
                else:
                    value.update(status='Needs QA',message=str(problem));prep.save(q,value)
                return
            q.execute("SELECT value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%' AND value->>'order_id'=%s AND NOT COALESCE((value->>'hidden')::boolean,false) ORDER BY key FOR UPDATE NOWAIT",(value['order_id'],))
            current_units={v['value']['allocation_id']:v['value'] for v in q.fetchall()}
            if current_units!=expected:return # Reset, merge, sibling or source plan changed.
            # A supplier-wide unique fence also covers an accidental second OS
            # allocation pointing at this same existing provider order.
            from prodigi_submission_recovery import POLICY,reserve_fence
            import uuid
            receipt=dict(intent_at=prep.now(),actor=authorisation['actor'],adopted_paused=order.get('status') in ('paused','on_hold'),
                         policy=POLICY,claim_id=str(uuid.uuid4()),phase='preflight')
            if receipt['adopted_paused'] and any((u.get('browser') or {}).get('hold_verified_at') for u in units):
                receipt['protected_save']=True
            if numbered_action:
                from prodigi_numbered_hold import print_manifest
                receipt.update(numbered_action=numbered_action,release_order=str(order['id']),
                               guard_since=authorisation['numbered_guard_since'],print_manifest=print_manifest(order))
                if numbered_action=='resume':receipt['protected_save']=True
            if not reserve_fence(q,value,units,receipt):
                value.update(status='Needs review',message='This supplier order already has a submission intent. Review the original handoff.');prep.save(q,value);return
            value['submission']=receipt
            from prodigi_order_group import reserve
            reserve(q,value,order,authorisation,units=units)
        value.update(status='Submitting' if may_post else value['status'],message='Confirming this exact supplier order. Submission is never blindly retried.')
        value['submission']['lease_until']=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
        prep.save(q,value)
    from prodigi_submission_recovery import mark_post
    # Only this invocation owns the fresh permit. Recovery/readback never
    # enters this branch, even if the supplier lost its acknowledgement.
    if numbered_action=='resume':
        try:
            mark_post(value,units,authorisation)
            provider.release_numbered(value['order_id'],value['submission'],authorisation)
        except Exception as exc:
            value['submission']['request_issue']=str(exc) if isinstance(exc,ValueError) else 'Release acknowledgement uncertain.'
    run(value,prep.Client(),prep.resolve,lambda v:_save(v),may_post=may_post and not value['submission'].get('adopted_paused'),authorisation=authorisation,before_post=mark_post)
    from prodigi_order_group import publish
    publish(value)


def _save(value):
    with prep.connect() as c,c.cursor() as q:
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(prep.PREFIX+str(value['allocation_id']),))
        current=(q.fetchone() or {}).get('value') or {}
        before=current.get('submission') or {};incoming=value.get('submission') or {}
        if (not before or any(before.get(k)!=incoming.get(k) for k in ('intent_at','actor','claim_id'))
                or current.get('supplier_artwork_recovery')!=value.get('supplier_artwork_recovery')
                or current.get('supplier_sync',{}).get('artwork_issue',{}).get('active') is True
                   and value.get('supplier_sync',{}).get('artwork_issue',{}).get('active') is not True
                or any(current.get(k)!=value.get(k) for k in ('order_id','item_id','fingerprint','hidden'))
                or before.get('confirmed') and not incoming.get('confirmed')
                or before.get('finalised') and not incoming.get('finalised')
                or current.get('certificate_url') and current.get('certificate_url')!=value.get('certificate_url')):
            return False # A retired/older worker cannot restore its old intent.
        if before.get('attempted_at'):
            incoming.update(phase=before.get('phase','posting'),attempted_at=before['attempted_at'])
        prep.save(q,value)
        return True


def kick():
    if not prep.enabled() or not _gate.acquire(blocking=False):return
    def work():
        import logging
        try:tick()
        except Exception:
            logging.getLogger(__name__).exception('Orders submission worker stopped safely')
        finally:
            try:
                from orders_external_certificates import tick as recover_certificate
                recover_certificate()
            except Exception:
                logging.getLogger(__name__).exception('Independent certificate recovery deferred')
            finally:_gate.release()
    threading.Thread(target=work,daemon=True,name='orders-submit').start()


def controls(user):
    import streamlit as st
    prep.require_user(user)
    with st.expander('Orders companion Â· submission settings'):
        current=setting()
        st.caption('After all QA passes, submit the existing Prodigi order and upload the customer certificate. Submit commits supplier charges and production under your Prodigi settings.')
        if current.get('enabled'):
            st.success('Submit after QA is enabled.')
            if st.button('Pause automatic submission',key='orders-submit-pause'):
                configure(user,False);st.rerun()
        else:
            agreed=st.checkbox('I authorise supplier charges and production when every QA check passes.',key='orders-submit-authorise')
            if st.button('Enable submit after QA',disabled=not agreed,key='orders-submit-enable'):
                configure(user,True);st.rerun()
            st.caption('Currently paused. Existing ready orders need a fresh QA pass after activation.')
