"""Prepare slow QA plans off-poll; deliver the same guarded claim durably.

Plans are scoped to the authenticated paired credential and capabilities. The
server-only app_settings store has RLS and no browser-role policies. This outbox
performs no supplier write, QA approval, or change to an existing permit.
"""
from datetime import datetime, timedelta, timezone
import json
import logging
from threading import BoundedSemaphore, Event, Thread
import uuid

import prodigi_preparation as prep
from companion_poll_transaction import connection

KEY='orders_qa_delivery:v1'
SLOTS=BoundedSemaphore(2)
AUTH_SLOTS=BoundedSemaphore(1)
LEASE=120


def stamp():return datetime.now(timezone.utc)


def read(q):
    q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(KEY,))
    row=q.fetchone()
    return row['value'] if row else {}


def save(q,value):
    q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) '
              'ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()',
              (KEY,json.dumps(value)))


def owned(value,task):
    return (value.get('state')=='planning' and value.get('owner')==task['owner']
            and value.get('scope')==task['scope']
            and datetime.fromisoformat(value['lease_until'])>stamp())


def usable(q,plan):
    """Cheap receipt read; the normal permit still checks live source/order."""
    import prodigi_dashboard_qa as qa
    import orders_execution as execution
    q.execute('SELECT value FROM app_settings WHERE key=%s',(plan['key'],))
    row=q.fetchone();value=row['value'] if row else {}
    receipt=value.get('dashboard_qa') or {};claim=prep.digest(plan['token'])
    if (receipt.get('token_hash')!=claim or receipt.get('policy')!=qa.POLICY
            or not receipt.get('lease_required') or receipt.get('started') or receipt.get('verified')
            or (stamp()-datetime.fromisoformat(receipt['claimed_at'])).total_seconds()>execution.SECONDS-10):
        return False
    ids=receipt.get('batch') or [value['allocation_id']]
    q.execute('SELECT key,value FROM app_settings WHERE key=ANY(%s)',([prep.PREFIX+str(aid) for aid in ids],))
    units=q.fetchall()
    if len(units)!=len(ids):return False
    for row in units:
        unit=row['value'];other=unit.get('dashboard_qa') or {}
        if (unit.get('status')!=qa.ACTIVE or unit.get('hidden') or unit.get('submission')
                or unit.get('order_id')!=plan['order_id'] or other.get('token_hash')!=claim
                or other.get('batch',ids)!=ids or other.get('started') or other.get('verified')
                or (unit.get('signin_wait') or {}).get('state')=='waiting'):
            return False
    leader=receipt.get('execution_allocation_id',value['allocation_id'])
    q.execute('SELECT value FROM app_settings WHERE key=%s',('orders_execution:'+str(leader)+':qa',))
    row=q.fetchone();lease=row['value'] if row else {}
    # An acknowledged plan belongs to its browser, including after lease loss.
    return not (lease.get('policy')==execution.POLICY and lease.get('claim')==claim)


def poll(token,options):
    if not prep.enabled():return {'plan':None,'pending':False}
    scope=prep.digest(dict(credential=prep.digest(token),capabilities={k:v for k,v in options.items() if k!='preferred_order'}))
    with connection(prep.connect,slots=SLOTS) as conn,conn.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb) ON CONFLICT(key) DO NOTHING',(KEY,'{}'))
        value=read(q)
        if value.get('state')=='planning' and datetime.fromisoformat(value['lease_until'])>stamp():
            return {'plan':None,'pending':True}
        if value.get('state')=='ready':
            if (value.get('scope')==scope and datetime.fromisoformat(value['expires_at'])>stamp()
                    and usable(q,value['plan'])):
                return {'plan':value['plan'],'pending':False}
            # Drop the delivery capability, never alter preparation evidence.
            value={};save(q,value)
        if value.get('scope')==scope and value.get('next_at') and datetime.fromisoformat(value['next_at'])>stamp():
            return {'plan':None,'pending':False}
        q.execute("SELECT key FROM app_settings WHERE key LIKE 'prodigi_prepare:%%' AND value->>'status'='Awaiting dashboard QA' "
                  "AND NOT value ? 'dashboard_qa' AND NOT COALESCE((value->>'hidden')::boolean,false) "
                  "AND COALESCE((value->>'qa_delivery_retry_at')::timestamptz,'epoch')<=now() LIMIT 1")
        if not q.fetchone():return {'plan':None,'pending':False}
        task=dict(scope=scope,owner=str(uuid.uuid4()),state='planning',
                  lease_until=(stamp()+timedelta(seconds=LEASE)).isoformat(),deadline=(stamp()+timedelta(minutes=15)).isoformat())
        save(q,task)
    launch(task,token,options)
    return {'plan':None,'pending':True}


def renew(task):
    with connection(prep.connect,slots=SLOTS) as conn,conn.cursor() as q:
        value=read(q)
        if not owned(value,task) or datetime.fromisoformat(value['deadline'])<=stamp():return False
        value['lease_until']=min(stamp()+timedelta(seconds=LEASE),datetime.fromisoformat(value['deadline'])).isoformat()
        save(q,value)
    return True


def prepare(task,token,options):
    stop=Event();heartbeat=None
    try:
        if not renew(task):return
        def keep():
            while not stop.wait(30):
                try:
                    if not renew(task):return
                except Exception:return # Expiry fences the eventual publish.
        heartbeat=Thread(target=keep,daemon=True,name='orders-qa-delivery-lease');heartbeat.start()
        from prodigi_preparation_api import desktop
        desktop(token,slots=AUTH_SLOTS) # Recheck pairing and permissions off-poll.
        if not prep.enabled():raise PermissionError('Orders preparation is paused.')
        from prodigi_dashboard_qa import claim
        plan=claim(**options)
        with connection(prep.connect,slots=SLOTS) as conn,conn.cursor() as q:
            value=read(q)
            if not owned(value,task):return
            if plan:
                save(q,dict(state='ready',scope=task['scope'],plan=plan,
                            expires_at=(stamp()+timedelta(seconds=60)).isoformat()))
            else:save(q,dict(state='idle',scope=task['scope'],next_at=(stamp()+timedelta(seconds=45)).isoformat()))
    except Exception as error:
        logging.getLogger(__name__).warning('QA delivery preparation deferred kind=%s',type(error).__name__)
        try:
            with connection(prep.connect,slots=SLOTS) as conn,conn.cursor() as q:
                value=read(q)
                if owned(value,task):save(q,dict(state='idle',scope=task['scope'],next_at=(stamp()+timedelta(seconds=30)).isoformat(),error_type=type(error).__name__))
        except Exception:pass # Durable planning lease expires after an outage.
    finally:
        stop.set()
        if heartbeat:heartbeat.join(timeout=1)


def launch(task,token,options):
    Thread(target=prepare,args=(task,token,options),daemon=True,name='orders-qa-delivery').start()
