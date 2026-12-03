"""Admit new allocated orders to the existing JPG worker in small durable batches."""
import json,os,logging
from datetime import datetime,timezone

PREFIX='orders_auto_jpg:'
SINCE='orders_auto_jpg_since'
LOG=logging.getLogger(__name__)
SOURCE_CHANGED_MESSAGE='Mapping or Dropbox revision changed; prepare and approve again.'


def admit(connect,limit=3):
    if os.getenv('SPORTS_CAVE_ORDERS_AUTO_JPG','true').lower()!='true':return 0
    import auto_editions_runtime as runtime
    with connect() as c,c.cursor() as q:
        q.execute("INSERT INTO app_settings(key,value,updated_at) VALUES(%s,to_jsonb(now()::text),now()) ON CONFLICT(key) DO NOTHING",(SINCE,))
        q.execute('SELECT value FROM app_settings WHERE key=%s',(SINCE,));since=q.fetchone()['value']
        q.execute("""SELECT e.id,e.shopify_product_gid,e.shopify_order_name,p.product_title,
          o.status AS preparation_status,a.value AS journal,j.id AS job_id,j.status AS job_status
          FROM edition_orders e
          LEFT JOIN edition_products p ON p.shopify_product_gid=e.shopify_product_gid
          LEFT JOIN auto_edition_onboarding o ON o.product_gid=e.shopify_product_gid
          LEFT JOIN app_settings a ON a.key=%s||e.id::text
          LEFT JOIN LATERAL (SELECT id,status FROM auto_edition_jobs
            WHERE payload->'identity'->>'allocation_id'=e.id::text ORDER BY updated_at DESC LIMIT 1) j ON true
          WHERE e.status='assigned' AND e.allocation_valid=true AND e.identity_enforced=true
            AND NOT EXISTS (SELECT 1 FROM app_settings f WHERE f.key LIKE 'certificate_frame_unit:%%'
              AND regexp_replace(f.value->>'shopify_order_id','^.*/','')=regexp_replace(to_jsonb(e)->>'shopify_order_id','^.*/','')
              AND regexp_replace(f.value->>'shopify_line_item_id','^.*/','')=regexp_replace(to_jsonb(e)->>'shopify_line_item_id','^.*/',''))
            AND e.invalidated_at IS NULL AND to_jsonb(e)->>'cancelled_at' IS NULL
            AND COALESCE(to_jsonb(e)->>'duplicate_allocation_warning','') IN ('','false')
            AND COALESCE(NULLIF(to_jsonb(e)->>'assigned_at','')::timestamptz,
                         NULLIF(to_jsonb(e)->>'created_at','')::timestamptz)>=%s::timestamptz
            AND (COALESCE(a.value->>'status','')<>'Ready' OR NOT COALESCE((a.value->>'fulfilment_queued')::boolean,false))
            AND COALESCE(a.value->>'status','')<>'Needs review'
            AND (COALESCE(a.value->>'status','')<>'Repair' OR a.value->>'error_code'='source_changed'
                OR EXISTS (SELECT 1 FROM app_settings f WHERE f.key='prodigi_prepare_failure:'||e.id::text
                    AND f.value->>'active'='true' AND f.value->>'message'=%s
                    AND f.value->'last_failure'->>'error_type'='PreparationBlocked'))
            AND (a.updated_at IS NULL OR a.updated_at<now()-interval '30 seconds'
                 OR (j.status='Ready' AND COALESCE(a.value->>'status','')<>'Ready'))
          ORDER BY a.updated_at NULLS FIRST,e.id LIMIT %s""",(PREFIX,since,SOURCE_CHANGED_MESSAGE,max(1,min(limit,10))))
        rows=q.fetchall()
    _,jobs=runtime.stores()
    for row in rows:
        try:
            admit_one(connect,jobs,runtime,row)
        except Exception as error:
            # Rotate a failed dependency to the back of the bounded queue. A
            # missing PSD/provider failure must not strand unrelated paid units.
            LOG.warning('Orders JPG admission deferred allocation=%s kind=%s',row['id'],type(error).__name__)
            value=dict(allocation_id=row['id'],order_reference=row.get('shopify_order_name'),
                title=row.get('product_title') or 'Edition artwork',status='Retrying',
                message='Artwork preparation is temporarily unavailable; this unit will retry.',
                job_id=row.get('job_id'),error_type=type(error).__name__,
                updated_at=datetime.now(timezone.utc).isoformat())
            try:save(connect,row['id'],value)
            except Exception as storage_error:
                LOG.warning('Orders JPG retry journal unavailable allocation=%s kind=%s',row['id'],type(storage_error).__name__)
    return len(rows)


def save(connect,allocation_id,value):
    with connect() as c,c.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()',
                  (PREFIX+str(allocation_id),json.dumps(value)))


def admit_one(connect,jobs,runtime,row):
    status='Waiting';message='Waiting for prepared artwork';job_id=row.get('job_id');error_code=None
    try:
        if row.get('job_status')=='Ready':status,message='Ready','JPG ready'
        elif row.get('job_status') in ('Queued','Generating'):status,message=row['job_status'],'Preparing numbered JPG'
        elif row.get('preparation_status')=='Cloud Ready':
            job,_=runtime.job_for(row['id']);result=jobs.enqueue(job,'orders-auto-jpg')
            status,job_id,message=result['status'],job['id'],'Preparing numbered JPG'
        elif row.get('preparation_status') in ('Blocked','Needs PSD Repair'):
            status,message='Repairing','Edition Companion repair queue'
    except ValueError as error:
        status,message='Repair','Artwork preparation needs repair; use the existing Repair action.'
        from auto_editions_cloud import PreparationBlocked
        if isinstance(error,PreparationBlocked) and error.code=='source_changed':
            error_code=error.code
            from orders_automatic import owner
            from orders_source_recovery import request
            try:
                if request(connect,int(row['id']),owner()):
                    status,message='Repairing','Companion is preparing the current mapped PSD; previous approved artwork is retained.'
            except PermissionError:
                status,message='Needs review','An administrator must authorise preparation of the current mapped PSD.'
    value=dict(allocation_id=row['id'],order_reference=row.get('shopify_order_name'),
        title=row.get('product_title') or 'Edition artwork',status=status,message=message,job_id=job_id,
        updated_at=datetime.now(timezone.utc).isoformat())
    if error_code:value['error_code']=error_code
    if status=='Ready':
        from orders_automatic import owner
        try:
            actor=owner()
            if actor:
                import prodigi_preparation as prep
                prep.request(actor,int(row['id']))
                value['fulfilment_queued']=True
        except (ValueError,PermissionError) as error:
            value.update(status='Needs review',message=str(error))
    save(connect,row['id'],value)
