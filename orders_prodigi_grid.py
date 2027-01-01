"""Compact Orders table. One batched local status read; no supplier I/O here."""
from pathlib import Path
from datetime import datetime
import re,hashlib,json
from urllib.parse import urljoin

ORIGIN='https://sports-cave-image-factory.onrender.com'
ACTIVE={'Waiting for order','Queued','Uploading','API artwork uploading','API artwork waiting','Creating sandbox draft','Awaiting product selection','Awaiting browser upload','Selecting product','Browser uploading','Checking QA','Preparing JPG','Preparing certificate','Awaiting certificate browser','Certificate browser uploading','Awaiting dashboard QA','Checking dashboard QA','Submitting','Certificate pending','Submitted'}
ACTIVE.add('Separating numbered copies')
ACTIVE.add('Awaiting API original attachment')
ACTIVE.add('Awaiting production image')


def latest_update(values):
    def stamp(value):
        try:return datetime.fromisoformat(value.replace('Z','+00:00')).timestamp()
        except (ValueError,TypeError):return 0
    return max(values,key=stamp,default=None)


def supplier_link(order_id):
    value=str(order_id or '')
    return 'https://dashboard.prodigi.com/orders/'+value+'/detail' if re.fullmatch(r'[A-Za-z0-9-]{1,100}',value) else ''


def action_state(saved, fulfilment=""):
    if str(fulfilment).strip() in ('Refunded','Cancelled'):
        return dict(label=str(fulfilment).strip(),tone='complete',action='',url='',
                    detail='This order is closed. Its history is retained.')
    inbox=(saved or {}).get('_inbox') or {}
    if inbox.get('blocking'):
        return dict(label='Paused customer request' if inbox.get('paused') else 'Customer request · review',tone='warning',action='',url=supplier_link((saved or {}).get('order_id')),detail=inbox.get('label','Review customer request in Inbox Companion.'))
    if ((saved or {}).get('signin_wait') or {}).get('state')=='waiting':
        from prodigi_signin import DETAIL
        return dict(label='Sign in to Prodigi',tone='warning',action='',url=supplier_link(saved.get('order_id')),detail=DETAIL)
    if str(fulfilment).strip().lower()=="complete":
        if saved and saved.get('status')=='Complete':
            return dict(label='Complete',tone='success',action='',url=supplier_link(saved.get('order_id')),detail=saved.get('message','Supplier submission confirmed.'))
        return dict(label="✓ Complete",tone="complete",action="",url="",detail="This order is already complete.")
    if not saved:return dict(label='Send',tone='plain',action='send',url='',detail='Prepare and check this existing order. Submission follows the Orders companion setting.')
    state=saved.get('status','Needs review')
    from prodigi_upload_recovery import pending
    if pending(saved):
        return dict(label='Recovering artwork',tone='pending',action='',url='',detail=saved.get('message','Rechecking the unchanged supplier item before retrying.'))
    failure=saved.get('last_failure') or {}
    if (state in ('Needs QA','Needs review') and failure.get('stage')=='preflight'
            and failure.get('error_type')=='ArtworkQuality'
            and not any(saved.get(k) for k in ('browser','write_intent','document_write_intent'))):
        return dict(label='Send',tone='plain',action='send',url='',detail='Attach artwork now. Print quality is checked in the later QA stage; payment stays manual.')
    if state in ('Submitted','Complete','Certificate pending'):
        return dict(label='Complete' if state=='Complete' else ('Certificate pending' if state=='Certificate pending' else 'Submitted'),tone='success',action='',url=supplier_link(saved.get('order_id')),detail=saved.get('message','Supplier submission confirmed.'))
    if state in ('Submitting','Submission uncertain'):
        return dict(label=state,tone='pending',action='',url='',detail=saved.get('message',''))
    if state=='Ready for manual payment':
        return dict(label='Ready in Prodigi',tone='success',action='',url=supplier_link(saved.get('order_id')),detail='All QA passed. Submission follows the Orders companion setting; open this exact order.')
    if state=='Awaiting production image':
        return dict(label='Waiting for production image',tone='pending',action='',url='',detail=saved.get('message','Checking the saved print image before submission.'))
    if state=='Waiting for order':return dict(label='Waiting for other items',tone='pending',action='',url='',detail=saved.get('message',''))
    if state=='Separating numbered copies':return dict(label='Separating copies…',tone='pending',action='',url='',detail=saved.get('message',''))
    if state in ('Awaiting dashboard QA','Checking dashboard QA'):return dict(label='Checking QA…',tone='pending',action='',url='',detail=saved.get('message',''))
    if state in ACTIVE:return dict(label='Preparing…',tone='pending',action='',url='',detail=saved.get('message',''))
    return dict(label='⚠ Review',tone='warning',action='review',url='',detail=saved.get('message','Review the saved QA checks.'))


def batch_status(ids,*,summary=False,read_connection=None,page_flags=None):
    import prodigi_preparation as queue
    keys=[queue.PREFIX+str(int(i)) for i in ids if str(i).isdigit()]
    if not keys:return {}
    keys += [queue.FAILURE_PREFIX+str(int(i)) for i in ids if str(i).isdigit()]
    keys.append('orders_submit_after_qa')
    if not summary:
        keys.append('orders_companion_runtime')
        keys += ['orders_runtime:'+str(int(i)) for i in ids if str(i).isdigit()]
        keys += ['orders_execution:'+str(int(i))+':'+kind for i in ids if str(i).isdigit() for kind in ('artwork','product','qa')]
    connect=read_connection or queue.connect
    with connect() as c,c.cursor() as q:
        projection="value"
        if summary:
            # Allowlist the small fields needed by labels and category rules.
            # Large QA/history/supplier snapshots stay in the drawer read.
            projection="""coalesce((SELECT jsonb_object_agg(k,v) FROM jsonb_each(value) e(k,v)
                WHERE k=ANY(ARRAY['status','updated_at','order_id','enabled','active',
                    'upload_retry_pending','hidden','preflight_retry','channel_refresh',
                    'product_readback_retry_at','qa_retry_at','certificate_url'])), '{}'::jsonb)
                || jsonb_build_object('message',left(value->>'message',512),
                   'checks',coalesce((SELECT jsonb_object_agg(k,v) FROM jsonb_each(
                     CASE WHEN jsonb_typeof(value->'checks')='object' THEN value->'checks' ELSE '{}'::jsonb END) e(k,v)
                     WHERE k=ANY(ARRAY[__CHECK_KEYS__])),'{}'::jsonb),
                   'signin_wait',jsonb_build_object('state',value#>'{signin_wait,state}'),
                   'merge_pending',CASE WHEN coalesce(value->'merge_pending','null') NOT IN ('null','{}','false','[]','0','""') THEN true ELSE null END,
                   'snapshot',jsonb_build_object('identity',jsonb_build_object('order_id',value#>'{snapshot,identity,order_id}'),
                     'job_id',value#>'{snapshot,job_id}',
                     'output',jsonb_build_object('sha256',value#>'{snapshot,output,sha256}')),
                   'browser',jsonb_build_object('started',value#>'{browser,started}','verified',value#>'{browser,verified}',
                     'last_stage',value#>'{browser,last_stage}','client_error',left(value#>>'{browser,client_error}',512),
                     'readback_changed_fields',CASE WHEN value#>'{browser,readback_changed_fields}'='[]' THEN '[]'::jsonb ELSE null END),
                   'last_failure',CASE WHEN coalesce(value->'last_failure','null') NOT IN ('null','{}','false','[]','0','""')
                     THEN jsonb_build_object('stage',value#>'{last_failure,stage}','error_type',value#>'{last_failure,error_type}',
                       'message',left(value#>>'{last_failure,message}',512),'code',value#>'{last_failure,code}','at',value#>'{last_failure,at}')
                     ELSE null END,
                   'submission',CASE WHEN coalesce(value->'submission','null') NOT IN ('null','{}','false')
                     THEN jsonb_build_object('_present',true,'supplier_status',value#>'{submission,supplier_status}',
                       'protected_save',value#>'{submission,protected_save}',
                       'adopted_paused',value#>'{submission,adopted_paused}','checked_at',value#>'{submission,checked_at}') ELSE null END,
                   'write_intent',CASE WHEN coalesce(value->'write_intent','null') NOT IN ('null','{}','false') THEN true ELSE null END,
                   'document_write_intent',CASE WHEN coalesce(value->'document_write_intent','null') NOT IN ('null','{}','false') THEN true ELSE null END,
                   'supplier_sync',jsonb_build_object('delayed',value#>'{supplier_sync,delayed}',
                     'artwork_issue',jsonb_build_object('active',value#>'{supplier_sync,artwork_issue,active}',
                       'kind',value#>'{supplier_sync,artwork_issue,kind}',
                       'hold_reason',left(value#>>'{supplier_sync,artwork_issue,hold_reason}',24))),
                   'external_certificate',jsonb_build_object('state',value#>'{external_certificate,state}'),
                   'upload_recovery',jsonb_build_object('retry_at',value#>'{upload_recovery,retry_at}'))"""
            from prodigi_dashboard_qa import CHECKS
            projection=projection.replace('__CHECK_KEYS__',','.join("'"+k+"'" for k in CHECKS))
        from orders_listing import manual_production_sql
        sql = ('SELECT key,'+projection+' AS value,'+manual_production_sql('value')+
               ' AS manual_production FROM app_settings WHERE key=ANY(%s)')
        args = (keys,)
        if page_flags:
            # Also cover orders without a preparation. Keep full flag values
            # separate from the allowlisted production status projection.
            sql += ' UNION ALL SELECT key,value,false FROM app_settings WHERE key=ANY(%s)'
            args += (list(page_flags),)
        from orders_artwork_repair import batch as artwork_status
        artwork_rows = None
        if summary and read_connection and callable(getattr(c, 'pipeline', None)):
            # Send the two independent display queries together. Use two
            # cursors on the same exclusive lease and the same read deadline.
            from contextlib import nullcontext
            with c.pipeline():
                q.execute(sql, args)
                artwork_rows = artwork_status(lambda: nullcontext(c), ids)
        else:
            q.execute(sql, args)
        rows=q.fetchall()
        if page_flags:
            page_flags.update({r['key']:r['value'] for r in rows if r['key'] in page_flags})
            rows = [r for r in rows if r['key'] not in page_flags]
        for record in rows:
            if record.get('manual_production') is True:
                record['value']['_manual_production']=True
        group_execution_keys=list({'orders_execution:'+str((r['value'].get('dashboard_qa') or {}).get('execution_allocation_id'))+':qa'
            for r in rows if (r['value'].get('dashboard_qa') or {}).get('execution_allocation_id')})
        if group_execution_keys:
            q.execute('SELECT key,value FROM app_settings WHERE key=ANY(%s)',(group_execution_keys,))
            rows.extend(q.fetchall())
        from inbox_companion import available,FLAG,order_identity
        identities={r['key'].split(':')[1]:order_identity(r['value'].get('snapshot',{}).get('identity',{}).get('order_id'))
                    for r in rows if r['key'].startswith(queue.PREFIX)}
        flags = dict(page_flags or {})
        # An allocation may reference a different original order. Always read
        # missing flags, even if every order on the current page was covered.
        flag_keys=list({FLAG+identity for identity in identities.values()
                        if identity and FLAG+identity not in flags}) if available() else []
        if flag_keys:
            q.execute('SELECT key,value FROM app_settings WHERE key=ANY(%s)',(flag_keys,))
            flags.update({r['key']:r['value'] for r in q.fetchall()})
    states={r['key'].split(':')[1]:r['value'] for r in rows if r['key'].startswith(queue.PREFIX)}
    states.update({r['key'].split(':')[1]:r['value'] for r in rows if r['key'].startswith(queue.FAILURE_PREFIX) and r['value'].get('active')})
    automatic=next((r['value'].get('enabled') is True for r in rows if r['key']=='orders_submit_after_qa'),False)
    from orders_runtime import public
    runtime={r['key'].split(':')[-1]:r['value'] for r in rows if r['key'].startswith('orders_runtime:')}
    companion=next((r['value'] for r in rows if r['key']=='orders_companion_runtime'),{})
    from orders_execution import public as execution_public
    executions={r['key']:r['value'] for r in rows if r['key'].startswith('orders_execution:')}
    for aid,value in states.items():
        inbox=flags.get(FLAG+identities.get(aid,''))
        if inbox:value['_inbox']=inbox
        value['_submit_enabled']=automatic
        value['_runtime']=public(value,runtime.get(aid,{}))
        value['_companion_version']=companion.get('version','')
        value['_execution']=next((result for kind in ('artwork','product','qa')
            if (result:=execution_public(value,executions.get('orders_execution:'+
                str((value.get('dashboard_qa') or {}).get('execution_allocation_id',aid) if kind=='qa' else aid)+':'+kind,{})))),{})
    if artwork_rows is None:
        artwork_rows = artwork_status(connect, ids)
    for aid,artwork in artwork_rows.items():
        states.setdefault(aid,{})['_artwork']=artwork
    return states


def safe_link(value):
    value=str(value or '')
    if value.startswith('/') and not value.startswith('//'):return urljoin(ORIGIN,value)
    if value.startswith('https://'):return value
    return ''


def row_identity(row):
    aid=str(row.get('edition_order_id') or '')
    if aid:return 'allocation:'+aid
    return unit_identity(row)


def unit_identity(row):
    return 'unit:'+hashlib.sha256(json.dumps([str(row.get(k) or '') for k in
        ('shopify_order_id','shopify_line_item_id','allocation_index','unit_ordinal','shopify_product_id')]).encode()).hexdigest()[:24]


def read_statuses(rows,actor):
    import prodigi_preparation as queue
    import os_accounts
    if not (queue.enabled() and os_accounts.is_admin(actor) and os_accounts.can_access_page(actor,'Prodigi')):return {}
    try:return batch_status([r.get('edition_order_id') for r in rows])
    except Exception:
        return {str(r.get('edition_order_id')):{'status':'Status unavailable','message':'Status could not be read. Review this unit before sending.'} for r in rows}



def shipping_summary(saved):
    """Use the verified selected quote already saved by QA; no supplier calls."""
    receipt=(saved or {}).get('dashboard_qa') or {}
    if not receipt.get('verified') or (saved or {}).get('checks',{}).get('shipping') is not True:return ''
    shipping=(receipt.get('evidence') or {}).get('shipping') or {}
    selected=shipping.get('selected') or (receipt.get('shipping') or {}).get('target')
    options=shipping.get('options') or (receipt.get('shipping') or {}).get('options') or []
    matches=[row for row in options if isinstance(row,dict) and row.get('service')==selected]
    labels={'budget':'Budget','standard':'Standard','standardplus':'Standard Plus','express':'Express','overnight':'Overnight'}
    if len(matches)!=1 or selected not in labels:return ''
    quote=matches[0];cents=quote.get('cents');currency=quote.get('currency')
    if type(cents) is not int or not 0<=cents<=10000000 or currency not in ('$','£','€'):return ''
    return f"{labels[selected]} · {currency}{cents//100}.{cents%100:02d}"


def review(saved,row,jpg,*,summary=False):
    from orders_completed_guard import matching_failure,apply,POLICY
    if str(row.get('prodigi','')).strip().lower()=='complete' and matching_failure(saved or {}):
        saved=__import__('copy').deepcopy(saved)
        apply(saved,dict(policy=POLICY,row_id=row.get('row_id') or 'edition-order|'+str(row.get('edition_order_id'))))
    from order_completion import completion_label
    closed=completion_label(row)
    if closed:
        return dict(status=closed,message='This order is closed. Its preparation history is retained.',
            crossed_out=True,artwork={},progress={},execution={},diagnostic={},items=[],
            customer_hold=False,has_error=False,can_restart=False,can_reset=False,can_merge_restart=False,
            supplier_status='',allocation_id=str(row.get('edition_order_id') or ''),
            updated_at=latest_update([str(v) for v in (row.get('updated_at'),
                (saved or {}).get('updated_at')) if v]),order_url=supplier_link((saved or {}).get('order_id')),
            preview='',proof_url='')
    from prodigi_dashboard_qa import CHECKS
    state=(saved or {}).get('status','Waiting')
    checks=(saved or {}).get('checks') or {}
    inbox=(saved or {}).get('_inbox') or {}
    customer_hold=inbox.get('blocking') is True
    hold_only=(customer_hold and state in ('Needs QA','Needs review','Ready for manual payment')
        and not (saved or {}).get('submission') and not (saved or {}).get('last_failure')
        and bool(checks) and all(checks.get(k) is True for k in CHECKS))
    if hold_only:state='Customer hold'
    from prodigi_upload_recovery import pending
    if not customer_hold and pending(saved or {}):state='Recovering artwork'
    runtime=(saved or {}).get('_runtime') or {}
    submitted=bool((saved or {}).get('submission'))
    delayed=((saved or {}).get('supplier_sync') or {}).get('delayed') is True
    from orders_import_status import checkpoint
    lookup = checkpoint(saved or {}) if not customer_hold and state=='Queued' else None
    stopped=state in ('Needs QA','Needs review','Needs attention','Submission uncertain','Status unavailable')
    snap=(saved or {}).get('snapshot') or {}
    if re.fullmatch('[a-f0-9]{64}',str(snap.get('job_id') or '')) and snap.get('output',{}).get('sha256'):
        jpg=ORIGIN+'/api/auto-editions/file?allocation_id='+str(row['edition_order_id'])+'&job_id='+snap['job_id']+'&inline=1'
    from prodigi_download_guard import issue_label
    failure=(saved or {}).get('last_failure') or {}
    split_failure=bool(stopped and (saved or {}).get('unit_split') and failure.get('stage')=='unit_split')
    items=[] if summary else [dict(label=label,state='pass' if checks.get(key) is True else 'fail' if stopped and (checks.get(key) is False or (key=='final_check' and not split_failure)) else 'pending') for key,label in CHECKS.items()]
    artwork=(saved or {}).get('_artwork') or {}
    if state in ('Submitted','Complete','Certificate pending','Submission uncertain') or str(row.get('prodigi','')).lower()=='complete':
        artwork={**artwork,'active':False,'repairable':False} if artwork else {}
    repairing=bool(artwork.get('active') or artwork.get('repairable')) and state not in ('Submitted','Complete','Certificate pending','Submission uncertain')
    if repairing and not customer_hold:
        state='PSD repairing' if artwork.get('active') else 'PSD repair'
        stopped=False
        items=[] if summary else [dict(label=label,state='pending') for label in CHECKS.values()]
    timestamps=[str(v) for v in (runtime.get('seen_at'),((saved or {}).get('_execution') or {}).get('seen_at'),(saved or {}).get('updated_at'),
        ((saved or {}).get('last_failure') or {}).get('at'),artwork.get('updated_at'),inbox.get('updated_at')) if v]
    message=(artwork.get('message') if repairing else None) or runtime.get('label') or (saved or {}).get('message') or 'Waiting for automatic artwork preparation.'
    if lookup and not repairing:
        state, message, stopped = lookup['label'], lookup['detail'], lookup['failed']
    if submitted:
        message=saved.get('message') or message
        if delayed:message='Supplier sync delayed. Showing last known status. '+message
    if customer_hold:
        reason='Address-change request needs review in Inbox Companion.' if inbox.get('kind')=='address' else 'Customer request needs review in Inbox Companion.'
        message=('Artwork QA passed. '+reason+' This is a submission hold; Reset is not needed.') if hold_only else reason+' '+message
    elif inbox.get('label'):message=inbox['label']+' · '+message
    manual=(saved or {}).get('_manual_production') is True and not customer_hold and not repairing
    if manual:
        state='Submitted'
        stopped=False
        message='In production · manually confirmed. Prodigi still reports a download hold. '+message
    if summary:
        return dict(status=state,manual_production=manual,message=str(message)[:512],
            preview=jpg.split('#')[0]+'&preview=1' if '/api/auto-editions/file?' in jpg else '',
            customer_hold=customer_hold,has_error=stopped,submission_recorded=submitted,supplier_delayed=delayed,
            can_restart=stopped and not lookup and not submitted and not customer_hold,allocation_id=str(row.get('edition_order_id') or ''),
            updated_at=latest_update(timestamps),order_url=supplier_link((saved or {}).get('order_id')),
            submission_enabled=(saved or {}).get('_submit_enabled'),
            artwork_warning=issue_label(saved), protected_save=((saved or {}).get('submission') or {}).get('protected_save') is True, adopted_paused=((saved or {}).get('submission') or {}).get('adopted_paused') is True, supplier_status=((saved or {}).get('submission') or {}).get('supplier_status',''),
            artwork={k:(str(v)[:512] if isinstance(v,str) else v) for k,v in artwork.items()
                if k in ('active','repairable','product_gid','allocation_id','state','message','cause','updated_at','request_id')})
    retry_split=None
    if split_failure and not customer_hold and not saved.get('submission') and not saved.get('merge_pending'):
        from orders_delivery_recovery import SPLIT_ERROR
        if state=='Needs review' and (failure.get('message') or '').endswith(SPLIT_ERROR):
            retry_split=failure.get('at')
    from prodigi_checkpoints import display
    return dict(status=state,manual_production=manual,message=message,checkpoints=display(saved),split_failure_at=retry_split,
        artwork=artwork,
        progress=runtime,execution=(saved or {}).get('_execution') or {},
        diagnostic={k:((saved or {}).get('last_failure') or {}).get(k) for k in ('code','stage','error_type','at')},
        retry_at=next(((saved or {}).get(k) for k in ('product_readback_retry_at','qa_retry_at') if (saved or {}).get(k)),
            (lookup or {}).get('retry_at') or ((saved or {}).get('upload_recovery') or {}).get('retry_at')),
        companion_version=(saved or {}).get('_companion_version',''),
        customer_hold=customer_hold,hold_kind=inbox.get('kind','') if customer_hold else '',has_error=stopped,
        updated_at=latest_update(timestamps),proof_url=jpg if '/api/auto-editions/file?' in jpg else '',
        submission_enabled=(saved or {}).get('_submit_enabled'),
        insert_names=((saved or {}).get('qa') or {}).get('inserts',{}).get('names',[]),
        shipping_quote=shipping_summary(saved),
        artwork_warning=issue_label(saved), protected_save=((saved or {}).get('submission') or {}).get('protected_save') is True, adopted_paused=((saved or {}).get('submission') or {}).get('adopted_paused') is True, supplier_status=((saved or {}).get('submission') or {}).get('supplier_status',''),
        submission_recorded=bool((saved or {}).get('submission')),
        supplier_checked_at=((saved or {}).get('submission') or {}).get('checked_at'),
        supplier_delayed=((saved or {}).get('supplier_sync') or {}).get('delayed',False),
        can_merge_restart=stopped and not customer_hold and bool((saved or {}).get('merge_pending')),
        items=items,can_restart=stopped and not lookup and not submitted and not customer_hold,can_reset=stopped and not split_failure and not lookup and not customer_hold and not bool((saved or {}).get('submission')) and not bool((saved or {}).get('merge_pending')),allocation_id=str(row.get('edition_order_id') or ''),
        order_url=supplier_link((saved or {}).get('order_id')),
        preview=jpg.split('#')[0]+'&preview=1' if '/api/auto-editions/file?' in jpg else '')


def payload_rows(rows,display_rows,statuses,*,allowed,summary=False,read_connection=None,inbox_flags=None):
    from order_completion import completion_label
    from inbox_companion import available,FLAG,prep,order_identity
    flags=dict(inbox_flags or {})
    if inbox_flags is None and allowed and available():
        # Include requests received before an allocation/preparation exists, in one read.
        keys=list({FLAG+order_identity(r.get('shopify_order_id')) for r in rows if order_identity(r.get('shopify_order_id'))})
        with (read_connection or prep.connect)() as c,c.cursor() as q:
            q.execute('SELECT key,value FROM app_settings WHERE key=ANY(%s)',(keys,))
            flags={r['key']:r['value'] for r in q.fetchall()}
    payload=[]
    for r,d in zip(rows,display_rows):
        aid=str(r.get('edition_order_id') or '')
        saved=dict(statuses.get(aid) or {})
        inbox=flags.get(FLAG+order_identity(r.get('shopify_order_id')))
        if inbox:saved['_inbox']=inbox
        state=action_state(saved or None,r.get("prodigi")) if allowed and (aid.isdigit() or inbox) else dict(label='—',action='',tone='muted',url='',detail='')
        closed=completion_label(r)
        if closed:state=action_state(None,closed)
        elif str(r.get('prodigi',''))=='Refund Pending':state=dict(label='Blocked',action='',tone='warning',url='',detail='Refund pending')
        payload.append(dict(id=row_identity(r),cells={k:str(d.get(k) or '') for k in ('order','edition','customer','product','variant','shipping','date','prodigi')},
            psd=safe_link(d.get('file')),jpg=safe_link(d.get('print_jpg')),
            jpg_label=str(d.get('print_jpg') or '').rsplit('#',1)[-1] if '#' in str(d.get('print_jpg') or '') else ('Open JPG' if safe_link(d.get('print_jpg')) else str(d.get('print_jpg') or '')),
            state=state,certificate=(ORIGIN+'/api/orders/certificate?allocation_id='+aid if aid.isdigit() and str(r.get('prodigi','')).lower()=='complete' else safe_link(r.get('certificate_pdf_url') or r.get('shopify_file_url'))),
            jpg_download=(safe_link(d.get('print_jpg')).replace('&inline=1','').split('#')[0] if '/api/auto-editions/file?' in str(d.get('print_jpg')) else '')))
        payload[-1]['review']=review(saved,r,payload[-1]['jpg'],summary=summary)
        if summary:
            payload[-1]['details_loaded']=False
        if r.get('source_kind')=='framed_certificate':
            # This purchase frames an issued certificate, independently of the
            # supplier's preparation, payment and production checkpoints.
            payload[-1]['certificate_complete']=True
            payload[-1]['certificate']=ORIGIN+'/api/orders/certificate?allocation_id='+aid
        if not closed and statuses.get(aid,{}).get('status')=='Complete' and statuses[aid].get('certificate_url'):
            payload[-1]['cells']['prodigi']='Complete'
            payload[-1]['certificate']=ORIGIN+'/api/orders/certificate?allocation_id='+aid
        if (saved.get('external_certificate') or {}).get('state')=='Complete' and saved.get('certificate_url'):
            payload[-1]['certificate_complete']=True
            payload[-1]['certificate']=ORIGIN+'/api/orders/certificate?allocation_id='+aid
        if payload[-1]['jpg_label']=='Open':payload[-1]['jpg_label']='Open JPG'
        shipping=payload[-1]['cells']['shipping']
        if shipping.strip().lower() in ('standard','express'):payload[-1]['cells']['shipping']=shipping.strip()+' shipping'
    for raw,item in zip(rows,payload):
        item['unit_key']=unit_identity(raw) if raw.get('shopify_order_id') and raw.get('shopify_line_item_id') else ''
        item['revision']=hashlib.sha256(json.dumps(item,sort_keys=True,default=str).encode()).hexdigest()
    return payload


def _rerun_active_fragment(st):
    """A fragment called in a full app render may consume a pending grid event.

    Its browser already applied the delta/selection. Persist that event, but do
    not request an illegal fragment rerun (or force a full-page reload). During
    an actual fragment rerun, acknowledge the adopted state immediately.
    """
    from streamlit.runtime.scriptrunner import get_script_run_ctx
    context=get_script_run_ctx(suppress_warning=True)
    if context and context.fragment_ids_this_run:
        st.rerun(scope='fragment')


def retain_selected_rows(page_rows,existing_rows,selected_ids):
    """Keep explicit cross-page selections without retaining visited history."""
    selected_ids=set(selected_ids)
    current={row_identity(r):r for r in page_rows}
    for row in existing_rows:
        identity=row_identity(row)
        if identity in selected_ids and identity not in current:
            current[identity]=row
    return list(current.values())


def render(rows,display_rows,*,grid_key,selected,actor,statuses=None):
    import streamlit as st
    import streamlit.components.v1 as components
    import prodigi_preparation as queue
    import os_accounts
    component=components.declare_component('orders_prodigi_grid',path=str(Path(__file__).parent/'components/orders_prodigi_grid'))
    allowed=queue.enabled() and os_accounts.is_admin(actor) and os_accounts.can_access_page(actor,'Prodigi')
    import orders_feed
    query=str(st.session_state.get('orders_loaded_query') or '')
    scope=orders_feed.signature([str(actor.get('id') or ''),actor.get('session_version'),bool(allowed),query,st.session_state.get('orders_load_generation')])
    live=st.session_state.get('orders-grid-feed') or {}
    initial=(st.session_state.get('orders_allocation_meta') or {}).get('paging')
    paged=bool(initial) or len(rows)>50 or bool(live.get('scope')==scope and live.get('snapshot',{}).get('paged'))
    if live.get('scope')==scope:
        rows=retain_selected_rows(live['snapshot']['raw'],rows,
            st.session_state.get('orders-grid-selected-ids') or []) if paged else live['snapshot']['raw']
    by_id={row_identity(r):r for r in rows}
    if statuses is None:statuses=read_statuses(rows,actor)
    payload=live['snapshot']['rows'] if live.get('scope')==scope else initial['rows'] if initial else payload_rows(rows,display_rows,statuses,allowed=allowed)
    page_info=live.get('snapshot',{}).get('page_info') if live.get('scope')==scope else initial.get('page_info') if initial else None
    version=live.get('snapshot',{}).get('version','') if live.get('scope')==scope else initial.get('version','') if initial else ''
    if paged and not page_info:
        orders_feed.seed(actor,query,rows,payload)
        first=orders_feed.page_window(actor,query,initial={r['id']:r for r in payload[:50]})
        payload=first['rows'];page_info=first['page_info'];version=first['version']
    st.session_state['orders-grid-feed-active']=True
    active=allowed and (bool(statuses) or any(str(r.get('prodigi','')).lower()!='complete' for r in rows))
    chosen=st.session_state.get('orders-grid-selected-ids',[row_identity(r) for r in selected])
    event=component(rows=payload,selected=chosen,active=active,page_info=page_info,
                    feed=dict(scope=scope,query=query,version=version,paged=paged),
                    key='orders-prodigi-grid',default=None)
    if not isinstance(event,dict) or not event.get('event') or event['event']==st.session_state.get('orders-grid-last-event'):return
    st.session_state['orders-grid-last-event']=event['event']
    saved=None
    if event.get('type') in ('feed','select') and event.get('scope') and event['scope']!=scope:return
    if event.get('type') in ('feed','select') and event.get('scope')==scope:
        saved=orders_feed.recalled(actor,query,event.get('version'))
        if saved is not None:
            st.session_state['orders-grid-feed']=dict(scope=scope,snapshot=saved)
            if saved.get('paged'):
                rows=retain_selected_rows(saved['raw'],st.session_state.get('orders_allocation_rows') or [],
                    st.session_state.get('orders-grid-selected-ids') or [])
                by_id={row_identity(r):r for r in rows}
                st.session_state['orders_allocation_rows']=rows
            else:
                st.session_state['orders_allocation_rows']=saved['raw']
                rows=saved['raw'];by_id={row_identity(r):r for r in rows}
    if event.get('type')=='feed':
        if event.get('scope')!=scope or saved is None:return
        _rerun_active_fragment(st)
        return
    if event.get('type')=='select':
        st.session_state.pop('orders-prodigi-review',None)
        previous=set(st.session_state.get('orders-grid-selected-ids') or [])
        chosen=set(str(i) for i in event.get('ids',[]) if str(i) in by_id or str(i) in previous)
        st.session_state['orders-grid-selected-ids']=list(chosen)
        if paged:
            page_rows=(saved or live.get('snapshot') or {}).get('raw') or rows
            rows=retain_selected_rows(page_rows,rows,chosen)
            st.session_state['orders_allocation_rows']=rows
        st.session_state[grid_key]={'selection':{'rows':[i for i,r in enumerate(rows) if row_identity(r) in chosen]}}
        _rerun_active_fragment(st)
        return
    if event.get('type')=='refresh':
        st.rerun()
        return
    rid=str(event.get('id',''))
    if rid not in by_id or not allowed:return
    aid=str(by_id[rid].get('edition_order_id') or '')
    if not aid.isdigit():return
    if event.get('type')=='send':
        if str(by_id[rid].get('prodigi','')).strip().lower()=='complete':return
        try:
            queued=queue.request(actor,int(aid))
        except Exception as error:
            st.session_state['orders-prodigi-feedback']=str(error) if isinstance(error,ValueError) else 'Could not queue preparation. Open Fulfilment for review.'
        else:st.toast((queued or {}).get('message') or 'Preparing the existing Prodigi draft. Payment and Submit stay manual.')
        st.rerun()
    if event.get('type')=='review':
        st.session_state['orders-grid-selected-ids']=[rid]
        st.session_state[grid_key]={'selection':{'rows':[i for i,r in enumerate(rows) if row_identity(r)==rid]}}
        st.session_state['orders-prodigi-review']=aid
        st.rerun()
