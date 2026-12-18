"""Bounded, read-only Orders diagnostics. Never send order content to Codex."""
from companion_read_connection import read_connection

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
    'registry lock': 'Studio registry lock denied',
    'original bytes are settling': 'Supplier original pending',
    'repeatedly differs from the archived jpg': 'Supplier original mismatch',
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


def evidence(message):
    text = str(message or '')[:1600].lower()
    return list(dict.fromkeys(label for phrase, label in SIGNALS.items() if phrase in text))


def feed(connect, tracked):
    """Only recent failures and the exact prior watches, including closures."""
    from prodigi_preparation import enabled
    ids = [str(i) for i in tracked if str(i).isascii() and str(i).isdigit()][:32]
    with read_connection(connect) as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT DISTINCT ON (unit) * FROM (
              SELECT value->>'allocation_id' AS unit, value->>'status' AS status,
                CASE WHEN key LIKE 'orders_auto_jpg:%%' THEN 'jpg'
                     ELSE value#>>'{last_failure,stage}' END AS stage, updated_at,
                left(concat_ws(' ',value#>>'{last_failure,code}',value->>'error_code',value->>'message',
                      value#>>'{last_failure,message}'),1600) AS diagnostic,
                CASE WHEN key LIKE 'prodigi_prepare:%%' THEN 2
                     WHEN key LIKE 'prodigi_prepare_failure:%%' THEN 1 ELSE 0 END AS precedence,
                value#>>'{api_artwork,phase}'='verified' AS verified,
                value#>>'{submission,supplier_status}' AS supplier,
                value#>>'{signin_wait,state}'='waiting' AS signin
              FROM app_settings
              WHERE (key LIKE 'prodigi_prepare%%' OR key LIKE 'orders_auto_jpg:%%')
                AND (key='prodigi_prepare:'||(value->>'allocation_id')
                 OR (key='orders_auto_jpg:'||(value->>'allocation_id')
                     AND value->>'status' IN ('Repair','Needs review')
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
        """, (ids, ids))
        rows = cur.fetchall()
    jobs = []
    for row in rows:
        status = row['status']
        if row['signin']:
            state = 'review'
        elif status == 'Certificate pending' and row['stage'] == 'certificate_after_submission':
            state = 'failed'
        elif row['supplier'] == 'failed' or status in ('Needs QA', 'Needs review', 'Repair', 'Submission uncertain', 'Failed'):
            state = 'failed'
        elif status in ('API artwork waiting','API artwork uploading','Browser uploading',
                        'Checking dashboard QA','Checking QA','Submitting','Certificate pending',
                        'Generating','Selecting product','Uploading'):
            state = 'running'
        elif status in ('Cancelled','Refunded'):
            state = 'cancelled'
        elif row['unit'] not in ids:
            continue
        elif status in ('Submitted', 'Complete'):
            state = 'complete'
        else:
            # A resumed job is neither failed nor verified complete.
            state = 'review'
        signals = evidence(row['diagnostic']) if state == 'failed' else []
        if row['supplier'] == 'failed':
            signals.append('Supplier reported failure')
        if state == 'failed' and not signals:
            signals.append('Order check failed')
        if row['verified']:
            signals.append('Supplier original verified')
        if status == 'Submission uncertain':
            signals.append('Submission uncertain')
        jobs.append(dict(id=row['unit'], state=state, stage=status if state == 'running' else STAGES.get(row['stage'], 'Order checks'),
                         updated_at=row['updated_at'].isoformat(), order_evidence=signals))
    return dict(enabled=enabled(), online=True, jobs=jobs)
