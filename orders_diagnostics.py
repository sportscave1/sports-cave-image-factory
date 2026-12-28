"""Bounded, read-only Orders diagnostics. Never send order content to Codex."""
import re

from companion_read_connection import read_connection
from orders_progress import (MILESTONES, api_checkpoint, api_read_failure, production_review,
                             selection_evidence, selection_read)

# The recovery controller accepts only these fixed descriptions. A receipt is
# evidence of a failed step, never a permit to replay a supplier operation.
STAGES = {
    'certificate_after_submission': 'Certificate upload',
    'request': 'Preparing artwork', 'supplier_match': 'Matching supplier item',
    'dashboard_qa': 'Checking dashboard QA', 'api.artwork': 'Uploading API artwork',
    'browser': 'Browser upload', 'submit': 'Submission', 'qa': 'Checking QA',
    'certificate': 'Certificate', 'upload': 'Artwork upload', 'jpg': 'Numbered JPG',
    'browser_upload': 'Browser upload', 'product_browser': 'Selecting product',
    'submission': 'Submission', 'document_browser': 'Document upload',
}
SIGNALS = {
    'mapping or dropbox revision changed': 'Dropbox revision changed',
    'conflicting retained layout': 'Conflicting retained layout',
    'cloud verification unavailable': 'Cloud verification unavailable',
    'database contention interrupted': 'Verification database lock conflict',
    'registry lock': 'Studio registry lock denied',
    'original bytes are settling': 'Supplier original pending',
    'supplier original repeatedly differs from the archived jpg': 'Supplier original mismatch',
    'supplier saved repeatedly differs from the archived jpg': 'Saved artwork mismatch',
    'preparationblocked': 'Preparation blocked',
    'verificationerror': 'Verification failed',
    'source_changed': 'Source changed', 'asset_invalid': 'Invalid artwork asset',
    'worker_unavailable': 'Worker unavailable', 'connectionerror': 'Connection error',
    'originalmismatch': 'Supplier original mismatch', 'missingjpg': 'Missing JPG',
    'readunavailable': 'Supplier read unavailable',
    'supplier saved bytes are settling': 'Saved artwork pending',
    'lease expired': 'Lease expired', 'sign in': 'Sign-in required',
    'required product': 'Product selection required', 'address': 'Address check',
    'shipping': 'Shipping check', 'certificate': 'Certificate check',
    'colour profile': 'Colour profile check', 'resolution': 'Image resolution check',
    'payment': 'Payment check', 'packing slip': 'Packing slip check',
    'supplier artwork': 'Supplier artwork check', 'slot': 'Artwork slot check',
    'timeout': 'Timeout', 'timed out': 'Timeout',
}


# Only fixed repair checkpoints and outcomes cross the desktop boundary.
PSD_STEPS = {
    'Queued': 'Repaired PSD · JPG queued',
    'Generating': 'Regenerating numbered JPG',
    'Verifying': 'Checking saved artwork',
    'Retry': 'Retrying artwork checks',
}
PSD_FAILURES = {
    'source': 'PSD identity or approval changed',
    'jpg': 'Numbered JPG generation blocked',
    'snapshot': 'Numbered JPG or order details changed',
    'supplier': 'Supplier draft or saved artwork differs',
    'quality': 'Print quality check failed',
    'read': 'Artwork read retries exhausted',
    'timeout': 'Numbered JPG generation timed out',
}


def recovery_step(status, failure, recovery):
    if (status == 'Needs review' and failure and isinstance(recovery, dict)
            and recovery.get('failure_at') == failure.get('at')
            and failure.get('stage') == 'dashboard_qa'):
        return PSD_STEPS.get(recovery.get('state')), PSD_FAILURES.get(recovery.get('reason'))
    return None, None


def evidence(message):
    text = str(message or '')[:1600].lower()
    return list(dict.fromkeys(label for phrase, label in SIGNALS.items() if phrase in text))


# UploadFenceLost stops the losing allocation without saving the disputed
# item IDs or a last_failure. Only its exact current message proves this guard.
ALLOCATION_CONFLICT = 'This Prodigi item belongs to another numbered allocation.'


def queued_guard(stage, allocation_conflict):
    if stage == 'source_identity':
        return 'Artwork source check', 'Artwork source identity check failed'
    if stage is None and allocation_conflict:
        return 'Supplier item ownership', 'Supplier item reserved for another allocation'
    return None


# Match the saved guard only. Discovery can reject zero or multiple candidates
# with the same message; neither proves that an import is pending.
MATCH_GUARDS = {
    'The API could not prove one existing Shopify-imported order. Open Fulfilment for manual matching; no order was created.':
        'No unique supplier order match',
    'The API could not prove one item for this Shopify line. No artwork was attached.':
        'No unique supplier line match',
    'The Prodigi order lookup is incomplete or ambiguous.': 'Incomplete or ambiguous supplier lookup',
    'Prodigi returned an unsupported order response.': 'Unsupported supplier order response',
    'A verified Prodigi order/item ID is required.': 'Invalid supplier order or item ID',
    'Prodigi returned a different order during matching.': 'Supplier order changed during matching',
    'Prodigi returned a different order ID.': 'Supplier order ID mismatch',
    'The Prodigi order reference does not exactly match the saved Shopify order.': 'Supplier order reference mismatch',
    'The exact Prodigi item is missing or ambiguous.': 'No unique supplier item match',
    'Numbered artwork requires one separately identifiable item per copy.': 'Numbered item quantity check',
    'Prodigi does not expose the exact Shopify line reference. Manual item review is required.':
        'Supplier line reference mismatch',
    'Multiple items share this line reference; the numbered unit cannot be proved.': 'Duplicate line reference',
    'The Prodigi SKU does not match the Fulfilment reference size/product.': 'Supplier SKU mismatch',
    'The Prodigi frame colour does not match the Fulfilment reference.': 'Supplier frame colour mismatch',
    'Multiple print areas require manual preservation; no artwork was replaced.': 'Supplier print area check',
    'An unselected product with existing artwork requires manual preservation.': 'Existing artwork on unselected product',
    'Allocation, artwork or Fulfilment mapping changed. Manual reconciliation is required.': 'Preparation source changed',
}


def supplier_match_signal(message):
    if not isinstance(message, str):
        return None
    if message.startswith('Artwork requires an unpaid editable draft or pause window with no production history. '
                          'Supplier status: '):
        return 'Supplier draft is not editable'
    if message.startswith('No Prodigi product is selected on this item. Select the existing Fulfilment reference '):
        return 'Product selection required'
    return MATCH_GUARDS.get(message)


READ_CAUSES = {
    'declared_size': 'Supplier declared size mismatch',
    'short_body': 'Short supplier response',
    'oversized_body': 'Oversized supplier response',
    'different_bytes': 'Supplier checksum mismatch',
}


# Exact companion failures only. A diagnostic category never authorises a retry.
INSERT_GUARDS = {
    'QA inserts: Saved inserts inspection changed before closing.': 'Saved inserts inspection changed',
    'QA inserts: Saved inserts button did not become ready.': 'Saved inserts button not ready',
    'QA inserts: Saved inserts dialog did not open after two attempts.': 'Saved inserts dialog open timeout',
    'QA inserts: Saved insert names did not finish loading.': 'Saved insert names load timeout',
    'QA inserts: Saved inserts dialog did not close.': 'Saved inserts dialog close timeout',
    'QA inserts: A unique Cancel control is required.': 'Saved inserts cancel control missing or ambiguous',
    'QA inserts: The exact QA order changed.': 'Saved inserts order identity check',
    'QA inserts: The saved inserts control changed before inspection.': 'Saved inserts control changed',
    'QA inserts: The expected Prodigi control did not finish loading.': 'Saved inserts supplier control timeout',
    'QA inserts: The expected QA control did not finish loading.': 'Saved inserts QA control timeout',
}


def dashboard_qa_signal(message):
    if 'The JPG has no embedded colour profile' in message:
        return 'Missing embedded ICC'
    if 'The JPG colour profile is invalid' in message:
        return 'Invalid embedded ICC'
    # The companion can suffix the product row with a supplier item ID.
    # Match only the recorded failure, never forward its text or that ID.
    if re.match(r'^QA product-row(?:-[A-Za-z0-9-]{1,100})?: ', message):
        return 'Product row check'
    if message.startswith('QA open: '):
        return 'Dashboard page check'
    if message.startswith('QA inserts: '):
        return 'Saved inserts check'
    if message.startswith('QA tax-declaration: ') or message in (
            'The sales-tax-collected declaration was not confirmed; recheck this draft.',
            'Prodigi has not saved the sales-tax-collected declaration yet; recheck this draft.'):
        return 'Tax declaration check'
    if message in ('Dashboard QA evidence is incomplete.', 'The exact item-only QA evidence is incomplete.',
                   'Every grouped item needs its own quality and product evidence.'):
        return 'Incomplete dashboard QA evidence'
    if message == 'Grouped QA item IDs differ from the pinned order.':
        return 'Grouped item identity check'
    return None


def feed(connect, tracked, *, editions=None):
    """Only recent failures and the exact prior watches, including closures."""
    from prodigi_preparation import enabled
    from orders_import_status import checkpoint
    ids = [str(i) for i in tracked if str(i).isascii() and str(i).isdigit()][:32]
    with read_connection(connect) as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT DISTINCT ON (unit) * FROM (
              SELECT value->>'allocation_id' AS unit, value->>'status' AS status,
                CASE WHEN value->>'status'='Awaiting product selection' AND value->>'order_id'<>''
                    THEN EXISTS (SELECT 1 FROM app_settings peer
                        WHERE peer.key LIKE 'prodigi_prepare:%%' AND peer.key<>app_settings.key
                        AND peer.value->>'order_id'=app_settings.value->>'order_id'
                        AND peer.value->>'status'='Needs review'
                        AND peer.value#>>'{api_artwork,policy}'='existing-draft-original-v1'
                        AND peer.value#>>'{api_artwork,phase}' IN ('prepared','ingest_intent','patch_intent','browser_fallback')
                        AND COALESCE(peer.value->>'hidden','false')<>'true') END AS blocked_by_artwork,
                value->'preflight_retry' AS lookup,
                value->>'channel_refresh' AS refresh,
                CASE WHEN value ? 'preflight_retry' THEN
                    md5(jsonb_build_array(key,value->'fingerprint',value#>'{stage_timing,entered_at}',
                        value->'order_id',value->'item_id',value->'initial_artwork_permission')::text) END AS lookup_id,
                CASE WHEN value->>'status'='Queued' AND value ? 'preflight_retry'
                     THEN left(value->>'message', 220) END AS lookup_message,
                value#>>'{last_failure,at}' AS failure_at, value->'psd_recovery' AS repair,
                CASE WHEN value#>>'{last_failure,stage}'='dashboard_qa'
                     AND value#>>'{last_failure,message}'=value->>'message'
                     THEN left(value#>>'{last_failure,message}',240) END AS qa_failure,
                value#>>'{dashboard_qa,started}' AS qa_started,
                CASE WHEN value#>>'{dashboard_qa,started}'='false'
                     AND value#>>'{dashboard_qa,token_hash}' IS NOT NULL AND NOT value ? 'submission'
                     THEN md5(jsonb_build_array(value->'order_id',value#>'{dashboard_qa,token_hash}',
                         value#>'{dashboard_qa,batch}',value->'message')::text) END AS qa_group,
                CASE WHEN jsonb_typeof(value#>'{dashboard_qa,batch}')='array'
                     THEN jsonb_array_length(value#>'{dashboard_qa,batch}') END AS qa_size,
                value->>'qa_prepermit_recovery_policy' AS qa_retry_policy,
                value->>'qa_prepermit_recoveries' AS qa_retries,
                value->>'qa_insert_close_recovered' AS qa_close_used,
                CASE WHEN value#>>'{last_failure,stage}'='supplier_match' AND NOT (value ? 'submission')
                     THEN left(value#>>'{last_failure,message}',240) END AS match_failure,
                value#>>'{stage_durations,-1,stage}'='Queued' AND NOT (value ? 'submission') AS was_queued,
                CASE WHEN value#>>'{last_failure,error_type}'='ReadUnavailable'
                     AND NOT (value ? 'submission') AND NOT (value ? 'write_intent')
                     THEN value#>>'{stage_durations,-1,stage}' END AS selection_previous,
                CASE WHEN value#>>'{last_failure,stage}'='product_selection'
                     THEN left(value#>>'{last_failure,message}',120) END AS selection_error,
                value ? 'product_browser' AS product_claimed,
                value#>>'{api_artwork,phase}' AS api_phase,
                (value#>'{api_artwork,original_read_mismatch,last_read}') @>
                    '{"reason":"declared_size","http_status":200,"content_type":"image/jpeg","declared_bytes":0,"actual_bytes":null}'::jsonb
                    AND value#>>'{api_artwork,original_read_mismatch,last_read,expected_sha256}'=value#>>'{snapshot,output,sha256}'
                    AND value#>>'{api_artwork,original_read_mismatch,last_read,expected_bytes}'=value#>>'{snapshot,output,bytes}'
                    AS empty_original,
                left(value#>>'{api_artwork,original_read_mismatch,last_read,reason}',32) AS original_reason,
                left(value#>>'{api_artwork,saved_read_mismatch,last_read,reason}',32) AS saved_reason,
                CASE WHEN jsonb_typeof(value#>'{api_artwork,original_read_mismatch,observations}')='number'
                     THEN value#>'{api_artwork,original_read_mismatch,observations}' END AS original_reads,
                CASE WHEN jsonb_typeof(value#>'{api_artwork,saved_read_mismatch,observations}')='number'
                     THEN value#>'{api_artwork,saved_read_mismatch,observations}' END AS saved_reads,
                CASE WHEN value#>>'{stage_durations,-1,stage}'='API artwork uploading'
                     AND value#>>'{last_failure,stage}'='api.artwork'
                     AND value#>>'{last_failure,error_type}'='ValueError'
                     AND value#>>'{last_failure,message}'=value->>'message'
                     AND NOT (value ? 'submission') AND NOT (value ? 'write_intent')
                     THEN left(value->>'message',120) END AS api_failure,
                value->>'message'=%s AND NOT (value ? 'write_intent') AS allocation_conflict,
                CASE WHEN key LIKE 'orders_auto_jpg:%%' THEN 'jpg'
                     ELSE value#>>'{last_failure,stage}' END AS stage, updated_at,
                left(concat_ws(' ',value#>>'{last_failure,code}',value->>'error_code',value->>'message',
                      value#>>'{last_failure,message}'),1600) AS diagnostic,
                CASE WHEN key LIKE 'prodigi_prepare:%%' THEN 2
                     WHEN key LIKE 'prodigi_prepare_failure:%%' THEN 1 ELSE 0 END AS precedence,
                value#>>'{api_artwork,phase}'='verified' AS verified,
                value#>>'{submission,supplier_status}' AS supplier,
                value#>'{submission,confirmed}'='true'::jsonb AS confirmed,
                CASE WHEN value#>'{supplier_sync,artwork_issue,active}'='true'::jsonb
                     THEN left(value#>>'{supplier_sync,artwork_issue,kind}',64) END AS issue_kind,
                left(value#>>'{supplier_sync,artwork_issue,hold_reason}',24) AS hold_reason,
                value#>>'{submission,artwork_checkpoint,retrieval}'='pending' AS image_pending,
                value#>>'{submission,billing_checkpoint,state}'='unknown' AS billing_unknown,
                value#>>'{signin_wait,state}'='waiting' AS signin
              FROM app_settings
              WHERE (key LIKE 'prodigi_prepare%%' OR key LIKE 'orders_auto_jpg:%%')
                AND (key='prodigi_prepare:'||(value->>'allocation_id')
                 OR (key='orders_auto_jpg:'||(value->>'allocation_id')
                     AND value->>'status' IN ('Repair','Needs review','Repairing','Retrying','Blocked','Needs attention','Status unavailable','Needs PSD Repair','PSD repair','Failed','Generating','Queued','Ready')
                     AND NOT EXISTS (SELECT 1 FROM app_settings prior
                       WHERE prior.key='prodigi_prepare:'||(app_settings.value->>'allocation_id')))
                 OR (key='prodigi_prepare_failure:'||(value->>'allocation_id')
                     AND value->>'active'='true'))
                AND value->>'allocation_id' ~ '^[1-9][0-9]{0,18}$'
                AND COALESCE(value->>'hidden','false')<>'true'
                AND (value->>'allocation_id'=ANY(%s::text[])
                     OR (updated_at>now()-interval '1 day'
                         AND (value->>'status' NOT IN ('Complete','Submitted','Cancelled','Refunded','Ready')
                              OR value#>>'{submission,supplier_status}'='failed')))
              ORDER BY (value->>'allocation_id'=ANY(%s::text[])) DESC,updated_at DESC LIMIT 120
            ) recent ORDER BY unit,precedence DESC,updated_at DESC
        """, (ALLOCATION_CONFLICT, ids, ids))
        rows = cur.fetchall()
        # Reuse the same edition checkpoints the signed poll already fetched.
        # An intake receipt can keep saying Repairing after its worker stopped.
        by_product = {j['id']: j for j in (editions or {}).get('jobs', [])}
        linked = {}
        intake = [r['unit'] for r in rows if r['status'] == 'Repairing' or
                  r['stage'] == 'request' and 'preparationblocked' in r['diagnostic'].lower()]
        intake = [i for i in intake if int(i) <= 2**63-1]
        if intake and editions is not None and not editions.get('unavailable'):
            cur.execute('SELECT id::text AS unit,shopify_product_gid AS pid FROM edition_orders '
                        'WHERE id=ANY(%s::bigint[])', (intake,))
            linked = {r['unit']: by_product.get(r['pid']) for r in cur.fetchall()}
    jobs = []
    for row in rows:
        status = row['status']
        step, problem = recovery_step(status, dict(stage=row['stage'], at=row['failure_at']), row['repair'])
        edition = linked.get(row['unit'])
        lookup = checkpoint(dict(status=status, preflight_retry=row['lookup'], message=row['lookup_message']))
        if row['signin']:
            state = 'review'
        elif lookup:
            state = 'failed' if lookup['failed'] else 'running'
            step = lookup['label']
        elif row['unit'] in linked and not editions.get('enabled', True):
            state = 'review'
        elif edition and edition['state'] in ('running','waiting','complete'):
            state = 'running'
            step = {'running':'Preparing PSD','waiting':'PSD repair queued',
                    'complete':'PSD verified - waiting for JPG'}[edition['state']]
        elif status == 'Repairing' and row['unit'] in linked:
            state = 'failed'
        elif step and row['supplier'] != 'failed':
            state = 'running'
        elif status == 'Certificate pending' and row['stage'] == 'certificate_after_submission':
            state = 'failed'
        elif row['supplier'] == 'failed' or status in ('Needs QA', 'Needs review', 'Repair', 'Submission uncertain', 'Failed',
                                                    'Blocked', 'Needs attention', 'Status unavailable', 'Needs PSD Repair', 'PSD repair'):
            state = 'failed'
        elif status in ('API artwork waiting','API artwork uploading','Browser uploading',
                        'Checking dashboard QA','Checking QA','Submitting','Certificate pending',
                        'Generating','Selecting product','Uploading','Repairing','Retrying',
                        'Queued','Awaiting dashboard QA','Preparing JPG','Awaiting browser upload',
                        'Awaiting product selection','Awaiting production image','Awaiting API original attachment'):
            state = 'running'
        elif status in ('Cancelled','Refunded'):
            state = 'cancelled'
        elif row['unit'] not in ids:
            continue
        elif status in ('Submitted', 'Complete', 'Ready'):
            state = 'complete'
        else:
            # A resumed job is neither failed nor verified complete.
            state = 'review'
        signals = evidence(row['diagnostic']) if state == 'failed' else []
        if lookup:
            signals = [lookup['label'], 'Automatic retry scheduled', 'No supplier write started']
            if row.get('refresh') == 'dispatched':
                signals.append('Native channel refresh requested. Do not create a replacement.')
        elif status == 'Queued' and row['stage'] == 'jpg':
            step = 'Numbered JPG queued'
        if state == 'failed' and status in ('Repairing','Needs PSD Repair','PSD repair'):
            signals.append('PSD repair needs attention')
            if edition:
                signals.extend(s for s in evidence(edition.get('detail')) if s not in signals)
        if problem and state == 'failed':
            signals.append(problem)
        if row['supplier'] == 'failed':
            signals.append('Supplier reported failure')
        percent = 30 if lookup else 15 if step == 'Numbered JPG queued' else 0
        failure_stage = STAGES.get(row['stage'], 'Order checks')
        api = (row.get('api_phase'), row.get('original_reads'), row.get('saved_reads'))
        readback = (state == 'failed' and status == 'Needs review' and row.get('precedence') == 2
                    and not row['supplier'] and not row['verified']
                    and api_read_failure(row['stage'], row.get('api_failure'), *api))
        queued = (state == 'failed' and status == 'Needs review' and row.get('precedence') == 2
                  and row.get('was_queued') and not row['supplier'] and not row['verified']
                  and queued_guard(row['stage'], row.get('allocation_conflict')))
        selection = (state == 'failed' and status in ('Needs review', 'Needs attention') and row.get('precedence') == 2
                     and not row['supplier'] and not row['verified']
                     and selection_read(row['stage'], row.get('selection_previous'), row.get('product_claimed')))
        if state == 'running' and status in ('API artwork waiting', 'API artwork uploading'):
            _, percent = api_checkpoint(*api)
        elif readback:
            failure_stage, percent = readback
            field = 'original_reason' if failure_stage == 'Checking supplier original' else 'saved_reason'
            cause = READ_CAUSES.get(row.get(field))
            if (field == 'original_reason' and row.get('original_reason') == 'declared_size'
                    and row.get('empty_original') is True):
                cause = 'Empty supplier original'
            if cause:
                signals.append(cause)
        elif state == 'running' and status in ('Awaiting dashboard QA', 'Checking dashboard QA',
                                              'Awaiting product selection', 'Selecting product'):
            percent = MILESTONES[status]
        elif state == 'running' and row.get('precedence') == 2 and status in ('Preparing JPG', 'Queued'):
            percent = MILESTONES[status]
        elif selection:
            failure_stage, percent = selection
            selection_evidence(signals, failure_stage, row.get('selection_error'))
        elif queued:
            failure_stage, guard = queued
            if not signals:
                signals.append(guard)
            percent = MILESTONES['Queued']
        elif (state == 'failed' and status == 'Needs review' and row['stage'] == 'supplier_match'
              and row['supplier'] != 'failed'):
            guard = supplier_match_signal(row.get('match_failure'))
            if guard and guard not in signals:
                signals.insert(0, guard)
            if row.get('was_queued'):
                percent = MILESTONES['Queued']
        elif state == 'failed' and not row['stage'] and not lookup:
            # Status sync mentions a retained certificate in the production
            # warning. Use the active guard instead of guessing from that text.
            review = production_review(status, row['supplier'], row.get('issue_kind'),
                                       row.get('confirmed'), row['verified'])
            if review:
                label, percent = review
                failure_stage = 'Supplier production check'
                signals = [label] + [s for s in signals if s != 'Certificate check']
                from prodigi_download_guard import HOLD_REASONS
                reason = row.get('hold_reason')
                if (row['supplier'] == 'on_hold' and row.get('issue_kind') == 'supplier_reported_issue'
                        and not row.get('confirmed') and reason in HOLD_REASONS):
                    failure_stage = 'Supplier submission check'
                    signals = [HOLD_REASONS[reason][1], 'Submission attempted. Do not resubmit.']
                    if row.get('image_pending'):
                        signals.append('Supplier image download pending')
                    if row.get('billing_unknown'):
                        signals.append('Billing unconfirmed')
        elif state == 'failed' and status == 'Needs review' and row['stage'] == 'dashboard_qa':
            guard = dashboard_qa_signal(row.get('qa_failure') or '')
            if guard:
                signals.append(guard)
            # Only the primary preparation's current QA failure can identify
            # the insert guard. The combined diagnostic may include stale text.
            if row.get('precedence') == 2 and not row['supplier']:
                detail = INSERT_GUARDS.get(row.get('qa_failure'))
                if detail:
                    signals.append(detail)
                    if row.get('qa_started') == 'false':
                        signals.append('Before QA permit')
                        if (row.get('qa_size') or 0) > 1:
                            signals.append('Grouped draft QA')
                        if row.get('qa_retry_policy') == 'nonblocking-telemetry-v1' and row.get('qa_retries') == '2':
                            signals.append('Pre-permit retries exhausted (2/2)')
                        if row.get('qa_close_used') == 'true':
                            signals.append('Insert close recheck used')
            # Active QA is no longer running. Keep only its verified prerequisite.
            if row['verified'] and row['supplier'] != 'failed':
                percent = MILESTONES['Awaiting dashboard QA']
        if (state == 'failed' and status == 'Needs review' and row['stage'] == 'api.artwork'
                and not row['supplier'] and not row['verified'] and row.get('api_phase') in (None, 'prepared')
                and (row.get('api_failure') or '').startswith('Before supplier upload: ')):
            label = dashboard_qa_signal(row['api_failure'])
            if label in ('Missing embedded ICC', 'Invalid embedded ICC') and label not in signals:
                signals.append(label)
        if state == 'failed' and status in ('Needs attention', 'Status unavailable'):
            signals.append(status)
        if state == 'failed' and not signals:
            signals.append('Order check failed')
        if row['verified']:
            signals.append('Supplier original verified')
        if status == 'Submission uncertain':
            signals.append('Submission uncertain')
        if state=='running' and status=='Awaiting product selection' and row.get('blocked_by_artwork'):
            jobs.append(dict(id=row['unit'],state='waiting',dependency=True,stage='Waiting for artwork on another item',
                             updated_at=row['updated_at'].isoformat(),percent=percent,attempts=0,dispatch_id=None,
                             order_evidence=['Another item on this draft requires artwork review']))
            continue
        jobs.append(dict(id=row['unit'], state=state, stage=(step or status) if state == 'running' or lookup else
                         'PSD recovery' if problem else failure_stage,
                         **(dict(qa_group=row['qa_group']) if row.get('qa_group') and 'Grouped draft QA' in signals else {}),
                         **(dict(observed_failure=row['failure_at']) if 'Empty supplier original' in signals else {}),
                         percent=percent,
                         attempts=lookup['count'] if lookup else 0,
                         dispatch_id=row['lookup_id'] if lookup else None,
                         updated_at=row['updated_at'].isoformat(), order_evidence=signals))
    return dict(enabled=enabled(), online=True, jobs=jobs)
