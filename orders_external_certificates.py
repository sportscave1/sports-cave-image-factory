"""Independent, leased certificate recovery for observed production orders.

No supplier writes, print QA assertions, new allocations or fulfilment replay.
"""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import uuid
import prodigi_preparation as prep


def after(seconds):
    return (datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat()


def validate_allocation(value):
    import certificate_frame_fulfilment as frames
    if frames.is_unit(value['allocation_id']):
        frames.completed_certificate_reference(value,prep.connect)
        return frames.unit(value['allocation_id'],prep.connect)[0]
    from auto_editions_store import Preparations
    from auto_editions_api import same_allocation
    unit,_=Preparations(prep.connect).unit(value['allocation_id'])
    if not same_allocation(unit,value['snapshot']['identity']):
        raise ValueError('Certificate allocation, ownership or edition identity changed.')
    return unit


def tick():
    from orders_automatic import owner
    from prodigi_submission import complete_certificate,LOCK,FINALISED
    if not prep.enabled() or not owner():return
    with prep.connect() as c,c.cursor() as q:
        q.execute('SELECT pg_try_advisory_xact_lock(%s) AS acquired',(LOCK,))
        if not q.fetchone()['acquired']:return
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
          AND value->'submission'->>'observed_external'='true'
          AND value->'submission'->>'finalised'='true'
          AND value->>'status'='Submitted'
          AND (COALESCE(value->>'certificate_url','')=''
               OR COALESCE(value->'external_certificate'->>'state','')<>'Complete')
          AND NOT COALESCE((value->>'hidden')::boolean,false) AND NOT value ? 'merge_pending'
          AND COALESCE((value->'submission'->>'lease_until')::timestamptz,'epoch')<now()
          AND COALESCE((value->'external_certificate'->>'next_at')::timestamptz,'epoch')<now()
          ORDER BY updated_at LIMIT 1 FOR UPDATE SKIP LOCKED""")
        row=q.fetchone()
        if not row:return
        value=row['value'];previous=value.get('external_certificate') or {}
        value['external_certificate']=dict(state='Uploading',token=str(uuid.uuid4()),
            attempts=int(previous.get('attempts',0))+1,started_at=prep.now(),next_at=after(600))
        # The GET-only tracker honours this same durable lease.
        value['submission']['lease_until']=after(600)
        prep.save(q,value)
    expected=deepcopy(value)
    try:
        from prodigi_status_sync import refresh
        order=prep.Client().order(value['order_id'])
        if order.get('status') not in FINALISED:raise ValueError('Supplier production is no longer confirmed.')
        refresh(value,order,lambda _:None)
        if value['status']!='Submitted':raise ValueError('Supplier issue requires review before certificate upload.')
        if (value.get('supplier_sync',{}).get('artwork_issue') or {}).get('active'):
            raise ValueError('Production artwork has not cleared verification.')
        from prodigi_checkpoints import asset_of, retrieval
        checkpoint=value['submission'].get('artwork_checkpoint') or {}
        if (not checkpoint.get('matched') or checkpoint.get('retrieval')!='retrieved'
                or order.get('issues') or not order.get('items')
                or any(retrieval(asset_of(item))!='retrieved' for item in order['items'])):
            raise ValueError('Confirm every final print on this existing order before certificate recovery.')
        validate_allocation(value)
        # A reset or a newer claim during the supplier GET invalidates this job.
        if prep.read(value['allocation_id'])!=expected:return
        url=complete_certificate(value,record_qa=False)
        validate_allocation(value)
        value['certificate_url']=url
        value['external_certificate'].update(state='Complete',completed_at=prep.now())
        value['message']='Supplier production confirmed and customer certificate uploaded. Historical automatic print QA remains unconfirmed.'
    except Exception as error:
        value['external_certificate'].update(state='Retry pending',next_at=after(300),
            error_type=type(error).__name__,error='Certificate verification or upload pending. Check supplier and allocation status.')
        if value['status']=='Submitted':
            value['message']='Certificate verification or upload pending. The existing order will be checked again without resubmission.'
    value['submission']['lease_until']=prep.now()
    with prep.connect() as c,c.cursor() as q:
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(row['key'],))
        current=q.fetchone()
        if not current or current['value']!=expected:return
        prep.save(q,value)
