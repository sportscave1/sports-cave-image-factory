"""One bounded local read, reused by the existing cached companion status feed."""
from orders_progress import apply_progress


def snapshot(connect, *, editions=None):
    from companion_read_connection import read_connection
    import prodigi_preparation as prep
    from order_completion import completion_sql
    from orders_listing import manual_production_sql
    from orders_completed_guard import ledger_sql,matching_failure_sql
    try:
        with read_connection(connect) as c,c.cursor() as q:
            q.execute("""WITH saved_units AS (
              SELECT DISTINCT ON (value->>'allocation_id') value,updated_at
              FROM app_settings WHERE (key LIKE 'prodigi_prepare:%%' OR key LIKE 'orders_auto_jpg:%%' OR key LIKE 'prodigi_prepare_failure:%%') AND (key NOT LIKE 'prodigi_prepare_failure:%%' OR COALESCE((value->>'active')::boolean,false)) AND NOT COALESCE((value->>'hidden')::boolean,false)
              AND NOT (key LIKE 'orders_auto_jpg:%%' AND EXISTS (
                SELECT 1 FROM edition_orders e JOIN app_settings f ON f.key LIKE 'certificate_frame_unit:%%'
                AND regexp_replace(f.value->>'shopify_order_id','^.*/','')=regexp_replace(to_jsonb(e)->>'shopify_order_id','^.*/','')
                AND regexp_replace(f.value->>'shopify_line_item_id','^.*/','')=regexp_replace(to_jsonb(e)->>'shopify_line_item_id','^.*/','')
                WHERE e.id::text=app_settings.value->>'allocation_id'))
              ORDER BY value->>'allocation_id',CASE WHEN key LIKE 'prodigi_prepare_failure:%%' THEN 0 WHEN key LIKE 'prodigi_prepare:%%' THEN 1 ELSE 2 END,updated_at DESC
            ), units AS (
              SELECT saved_units.updated_at,
                CASE WHEN saved_units.value->>'status' IN ('Repairing','Needs review')
                     THEN to_jsonb(e)->>'shopify_product_gid' END AS product_gid,
                CASE WHEN saved_units.value->>'status' IN ('Repairing','Needs review','Repair')
                     THEN to_jsonb(e)->>'shopify_order_name' END AS order_name,
                CASE WHEN closed.label IS NOT NULL THEN saved_units.value ||
                  jsonb_build_object('status',closed.label,'closed_order',true,
                    'upload_retry_pending',false,'signin_wait',NULL)
                  WHEN completed.row_id IS NOT NULL AND ("""+matching_failure_sql('saved_units.value')+""")
                  THEN saved_units.value || jsonb_build_object('status','Complete',
                    'upload_retry_pending',false,'signin_wait',NULL)
                  WHEN """+manual_production_sql('saved_units.value')+"""
                    AND NOT EXISTS (SELECT 1 FROM app_settings h WHERE h.key='inbox_companion_order:'||
                      regexp_replace(o.shopify_order_id,'^.*/','') AND h.value->>'blocking'='true')
                  THEN saved_units.value || jsonb_build_object('status','Submitted','_manual_production',true)
                  ELSE saved_units.value END AS value
              FROM saved_units
              LEFT JOIN edition_orders e ON e.id::text=saved_units.value->>'allocation_id'
              LEFT JOIN prodigi_dispatch_rows completed ON completed.row_id='edition-order|'||e.id::text
                AND ("""+ledger_sql('completed','e')+""")
              LEFT JOIN app_settings frame ON frame.key='certificate_frame_unit:'||(saved_units.value->>'allocation_id')
              LEFT JOIN shopify_orders o ON o.shopify_order_id IN (
                COALESCE(NULLIF(saved_units.value#>>'{snapshot,identity,order_id}',''),
                  frame.value->>'shopify_order_id',to_jsonb(e)->>'shopify_order_id'),
                'gid://shopify/Order/'||regexp_replace(COALESCE(
                  NULLIF(saved_units.value#>>'{snapshot,identity,order_id}',''),
                  frame.value->>'shopify_order_id',to_jsonb(e)->>'shopify_order_id'),'^.*/',''))
              LEFT JOIN LATERAL (SELECT """+completion_sql('o')+""" AS label) closed ON true
            ), stats AS (SELECT count(*) FILTER(WHERE value->>'upload_retry_pending'='true' OR value->>'status' IN
              ('Awaiting production image','Awaiting API original attachment','API artwork waiting','Waiting for order','Queued','Waiting','Preparing JPG','Awaiting product selection','Awaiting browser upload','Awaiting dashboard QA','Ready for manual payment','Merge preparing')) AS waiting FROM units)
            SELECT recent.value,recent.updated_at,recent.product_gid,recent.order_name,stats.waiting,
              CASE WHEN recent.value#>>'{supplier_sync,artwork_issue,hold_reason}' IS NOT NULL
                     OR recent.value#>>'{last_failure,stage}'='product_selection' THEN
                (SELECT jsonb_build_object('status',w->>'status','stage',w#>>'{sent,stage}',
                     'signal',left(w#>>'{sent,evidence,0}',120),'finished',w ? 'finished')
                 FROM (SELECT value->'watches'->('orders:'||(recent.value->>'allocation_id')) AS w
                       FROM app_settings WHERE key='recovery_fix:v1') recovery)
              END AS diagnosis,
              artwork.value->>'order_reference' AS artwork_ref,artwork.value->>'title' AS artwork_title,
              (SELECT h.value->>'label' FROM app_settings h WHERE h.key LIKE 'numbered_hold:%%'
                AND h.value->>'phase' IN ('ready','claimed','started')
                AND (h.value->>'discovered_at')::timestamptz < now()-interval '5 minutes'
                AND (h.value->>'emergency'='true' OR NOT EXISTS(SELECT 1 FROM app_settings f
                  WHERE f.key='prodigi_submit_order:'||(h.value->>'order_id')))
                ORDER BY h.value->>'discovered_at' LIMIT 1) AS overdue_hold,
              EXISTS(SELECT 1 FROM app_settings WHERE key='orders_submit_after_qa' AND value->>'enabled'='true') AS automatic,
              (EXISTS(SELECT 1 FROM app_settings WHERE key='orders_companion_seen' AND updated_at>now()-interval '95 seconds')
               OR EXISTS(SELECT 1 FROM product_upload_desktop WHERE singleton AND seen_at>now()-interval '95 seconds')) AS online
            FROM stats LEFT JOIN LATERAL (SELECT * FROM units ORDER BY
              CASE WHEN value->'signin_wait'->>'state'='waiting' THEN -1
                   WHEN value->>'status' IN ('API artwork uploading','Uploading','Selecting product','Browser uploading','Generating','Checking QA','Checking dashboard QA','Submitting','Certificate pending') THEN 0
                   WHEN value->>'status'='Queued' AND jsonb_typeof(value#>'{preflight_retry,failures}')='number'
                     AND value#>'{preflight_retry,failures}'>='4'::jsonb THEN 1
                   WHEN value->>'status'='Repairing' OR value#>>'{last_failure,code}'='request.PreparationBlocked' THEN 1
                   WHEN value->>'status' IN ('Needs QA','Needs review','Needs attention','Status unavailable','Repair','Submission uncertain') THEN 1
                   WHEN value->>'status' IN ('Awaiting production image','Awaiting API original attachment','API artwork waiting','Waiting for order','Queued','Waiting','Preparing JPG','Awaiting product selection','Awaiting browser upload','Awaiting dashboard QA','Ready for manual payment','Submitted') THEN 2 ELSE 3 END,updated_at DESC LIMIT 10) recent ON true
            LEFT JOIN app_settings artwork ON artwork.key='orders_auto_jpg:'||(recent.value->>'allocation_id')
              AND artwork.value->>'allocation_id'=recent.value->>'allocation_id'
              AND COALESCE(artwork.value->>'hidden','false')<>'true'""")
            rows=q.fetchall()
        editions_by_id = {item['id']: item for item in (editions or {}).get('jobs', [])}
        jobs=[]
        repair_waiting = 0
        if rows and rows[0].get('overdue_hold'):
            jobs.append(dict(id='numbered-hold',title=rows[0]['overdue_hold'],state='failed',
                can_restart=False,label='Prodigi pause unconfirmed',
                detail='Check the supplier countdown now. Keep the Orders Companion signed in until the pause is confirmed.',
                crossed_out=False,updated_at='',percent=0,estimated=False))
        for row in rows:
            v=row.get('value')
            if not v:continue
            status=v.get('status','Needs review')
            from prodigi_upload_recovery import pending
            closed=bool(v.get('closed_order'))
            recovering=not closed and pending(v)
            state=('complete' if status in ('Complete','Ready','Submitted','Refunded','Cancelled') else 'running' if status in
                ('API artwork uploading','Uploading','Selecting product','Browser uploading','Generating','Checking QA','Checking dashboard QA','Submitting','Certificate pending')
                else 'waiting' if status in ('Awaiting production image','Awaiting API original attachment','API artwork waiting','Waiting for order','Queued','Waiting','Preparing JPG','Awaiting product selection','Awaiting browser upload','Awaiting dashboard QA','Ready for manual payment') else 'failed')
            snap=v.get('snapshot') or {}
            signin=not closed and (v.get('signin_wait') or {}).get('state')=='waiting'
            receipt=v.get('submission') or {}
            label='JPG ready' if status=='Ready' else status
            detail=''
            if receipt and not closed:
                from prodigi_status_sync import LABELS
                supplier=LABELS.get(receipt.get('supplier_status'))
                if supplier:
                    label='In production · manually confirmed' if v.get('_manual_production') else supplier
                    if state=='failed' and status=='Submission uncertain':
                        label+=' · verify artwork'
                    elif state=='failed' and status not in ('Cancelled','Refunded'):
                        from prodigi_download_guard import issue_label
                        label+=' · '+(issue_label(v) or 'needs review')
                    elif status=='Certificate pending':
                        label+=' · certificate pending'
                    if (v.get('supplier_sync') or {}).get('delayed'):
                        label+=' · sync delayed'
                    detail=v.get('message','')
            jobs.append(dict(id=str(v.get('allocation_id')),title=(snap.get('order_reference') or v.get('order_reference') or '')+' · '+(snap.get('product') or v.get('title') or 'Order'),
                state='waiting' if signin or recovering else state,can_restart=state=='failed' and not receipt and not signin and not recovering,label='Prodigi sign-in needed' if signin else 'Recovering artwork' if recovering else label,
                detail='Sign into Prodigi in Edge. Waiting orders resume automatically after sign-in.' if signin else detail,
                crossed_out=closed,updated_at=str(row['updated_at']),percent=100 if state=='complete' else 0,estimated=False))
            matched = apply_progress(jobs[-1], row, editions_by_id.get(row.get('product_gid')), signin or recovering)
            diagnosis = row.get('diagnosis') or {}
            if jobs[-1]['state'] == 'failed' and status == 'Needs review' and receipt.get('supplier_status') == 'on_hold':
                from prodigi_download_guard import HOLD_REASONS
                issue = (v.get('supplier_sync') or {}).get('artwork_issue') or {}
                reason = issue.get('hold_reason')
                matched = (issue.get('active') and issue.get('kind') == 'supplier_reported_issue'
                           and isinstance(reason, str) and reason in HOLD_REASONS
                           and diagnosis.get('stage') == 'Supplier submission check'
                           and diagnosis.get('signal') == HOLD_REASONS[reason][1])
            if matched:
                if diagnosis.get('status') == 'Diagnosing':
                    jobs[-1]['label'] += ' · Diagnosing'
                elif diagnosis.get('status') == 'Needs human review' and diagnosis.get('finished'):
                    jobs[-1]['label'] += ' · Review needed'
                    jobs[-1]['detail'] = 'Codex diagnosis finished. ' + jobs[-1]['detail']
            if jobs[-1]['state'] == 'failed' and v.get('support_ticket'):
                from prodigi_ticket_recovery import pending as ticket_pending, notice
                if ticket_pending(v):
                    ticket = v['support_ticket']
                    if ticket.get('notice_at'):
                        jobs[-1]['label'] += ' · Ticket update'
                    jobs[-1]['detail'] = notice(ticket) + ' ' + jobs[-1]['detail']
            if state == 'failed' and jobs[-1]['state'] == 'waiting' and not (signin or recovering):
                repair_waiting += 1
        return dict(enabled=prep.enabled(),automation_enabled=bool(rows and rows[0]['automatic']),online=bool(rows and rows[0]['online']),waiting=rows[0]['waiting'] + repair_waiting if rows else 0,jobs=jobs)
    except Exception:return dict(enabled=prep.enabled(),online=False,waiting=0,jobs=[],unavailable=True)
