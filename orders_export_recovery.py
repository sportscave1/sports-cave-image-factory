"""Repair only a proved, unsubmitted low-resolution export of the same master."""
import json,logging
import auto_editions as ae
import prodigi_preparation as prep

MESSAGE='API original print quality is not approved. Final print JPG resolution is below the supplier recommendation.'
PREFIX='orders_export_recovery:'


def same_master(old,new):
    return {k:v for k,v in old.items() if k!='final_export'}=={k:v for k,v in new.items() if k!='final_export'}


def tick():
    if not prep.enabled():return
    from orders_automatic import owner
    from prodigi_submission import setting
    config=setting()
    if config.get('enabled') is not True:return
    actor=owner(config)
    if not actor:return
    with prep.connect() as conn,conn.cursor() as q:
        q.execute("""SELECT value FROM app_settings WHERE key LIKE 'prodigi_prepare:%%'
            AND value->>'status'='Needs review' AND value->>'message'=%s
            AND value->'api_artwork'->>'phase'='verified'
            AND value->'browser'->>'verified'='true'
            AND value#>'{api_artwork,quality,blockers}'='["Final print JPG resolution is below the supplier recommendation."]'::jsonb
            AND NOT value ? 'submission_intent' AND NOT value ? 'dashboard_qa'
            AND NOT value ? 'submission' AND NOT COALESCE((value->>'hidden')::boolean,false)
            ORDER BY updated_at LIMIT 2""",(MESSAGE,))
        rows=q.fetchall()
    for row in rows:
        try:recover(row['value'],actor)
        except Exception as error:
            logging.getLogger(__name__).warning('Print export recovery deferred kind=%s',type(error).__name__)


def recover(value,actor):
    prep.require_user(actor)
    if (value.get('status')!='Needs review' or any(k in value for k in
            ('submission','submission_intent','dashboard_qa','manual_required','closed_order'))
            or value.get('hidden') or value.get('message')!=MESSAGE
            or (value.get('browser') or {}).get('verified') is not True
            or (value.get('api_artwork') or {}).get('phase')!='verified'
            or (value['api_artwork'].get('quality') or {}).get('blockers')!=['Final print JPG resolution is below the supplier recommendation.']):
        raise ValueError('Only independently verified unsubmitted print-resolution failures can recover.')
    import auto_editions_runtime as runtime
    job,_=runtime.job_for(value['allocation_id']);old=value['snapshot']
    from auto_editions_final_export import validate
    export=validate(job)
    if (not export or job['id']==old['job_id'] or not same_master(old['identity'],job['identity'])
            or job['number']!=old['number'] or job['total']!=old['total']):
        raise ValueError('Print export recovery requires the same approved master, allocation and edition.')
    _,jobs=runtime.stores();record=jobs.enqueue(job,str(actor['id']))
    if record['status']=='Blocked' and record.get('error_code')=='source_changed' and record.get('attempts',3)<3:
        record=jobs.retry(job['id'],str(actor['id']))
    detail=dict(policy='same-master-print-export-v1',old_job_id=old['job_id'],job_id=job['id'],
        source_sha256=old['output']['sha256'],dimensions=export['dimensions'],state=record['status'])
    if record['status']=='Ready':
        if record['result'].get('dimensions')!=export['dimensions']:
            raise ValueError('The new print export dimensions were not verified.')
        # Existing Reset preserves the supplier image until replacement Save,
        # archives every old receipt, and independently rejects charges,
        # production, submission intent, changed identity and uncertain writes.
        from prodigi_reset import reset_order
        reset_order(actor,value['allocation_id'],expected_export=(value,job['id']))
        detail['state']='Replacement queued'
    with prep.connect() as conn,conn.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()',
            (PREFIX+str(value['allocation_id']),json.dumps(detail)))
    return detail
