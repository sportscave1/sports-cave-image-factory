"""Discover protected orders independently of JPG readiness. Only the paired
Companion can pause them. The hold-only wire format has no release authority.
"""
from datetime import datetime, timezone, timedelta
import hmac
import json
import logging
import re
import secrets
import threading
import time

import prodigi_preparation as prep
from prodigi_client import identifier

PREFIX = 'numbered_hold:'
WIRE = 'mergehold:prodigi_merge:ed170001'
_gate = threading.Lock()
_last = 0


def wire(key):
    return bool(re.fullmatch(WIRE+'[a-f0-9]{24}', key))


def stamp(seconds=0):
    return (datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat()


def save(q,key,v):
    q.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
        ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_at=now()""",(key,json.dumps(v)))


def read(q,key):
    q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(key,))
    return (q.fetchone() or {}).get('value') or {}


def belongs(order,job):
    return (str(order.get('merchantReference')) == job['reference']
            and str(order.get('id')) == job['order_id']
            and order.get('status') in ('paused','on_hold')
            and prep.editable_order(order)
            and any(str(i.get('merchantReference')).split('/')[-1] in job['lines'] for i in order['items']))


def history(order):
    return prep.digest(order.get('statusHistory') or [])


def scan(auth,provider):
    start = auth['numbered_guard_since']
    # One due Shopify reference per pass. Submitted orders use status sync.
    with prep.connect() as c,c.cursor() as q:
        q.execute("""SELECT split_part(e.shopify_order_id,'/',-1) ref,
            array_agg(distinct split_part(e.shopify_line_item_id,'/',-1)) lines,
            min(o.created_at) created, min(to_jsonb(o)->>'order_name') label FROM edition_orders e JOIN shopify_orders o ON
            o.shopify_order_id=ANY(ARRAY[e.shopify_order_id,split_part(e.shopify_order_id,'/',-1),
                'gid://shopify/Order/'||split_part(e.shopify_order_id,'/',-1)])
            LEFT JOIN app_settings h ON h.key='numbered_watch:'||split_part(e.shopify_order_id,'/',-1)
            WHERE o.created_at >= %s::timestamptz AND o.cancelled_at IS NULL
            AND e.status='assigned' AND e.invalidated_at IS NULL AND e.identity_enforced AND e.allocation_valid
            AND lower(coalesce(o.fulfillment_status,'')) NOT IN ('fulfilled','complete','completed')
            AND coalesce((h.value->>'due')::timestamptz,'epoch')<=now()
            AND NOT EXISTS (SELECT 1 FROM app_settings p WHERE p.key='prodigi_prepare:'||e.id::text
                AND p.value ? 'submission')
            GROUP BY 1 ORDER BY min(coalesce(h.updated_at,'epoch')),3 LIMIT 1""",(start,))
        row=q.fetchone()
        if not row or not row['ref'].isdigit():return
        ref=row['ref']
        key='numbered_watch:'+ref
        if read(q,key).get('due','')>stamp():return
        save(q,key,dict(due=stamp(60)))
    orders=provider.find(ref)
    references={ref,'gid://shopify/Order/'+ref}
    if row['label']:references.update((row['label'],row['label'].lstrip('#')))
    if not orders:
        for alias in sorted(references-{ref}):
            orders=provider.find(alias)
            if orders:break
    found=False
    for entry in orders:
        oid=identifier(entry.get('id'))
        reference=str(entry.get('merchantReference'))
        if reference not in references:continue
        if entry.get('status')=='draft':
            found=True
            continue
        if entry.get('status') not in ('paused','on_hold'):continue
        order=provider.order(oid)
        job=dict(reference=reference,order_id=oid,lines=row['lines'],since=start,phase='ready',due=stamp(),
                 label=row['label'] or reference,discovered_at=stamp())
        if not belongs(order,job):
            logging.warning('Numbered supplier order is not safely editable order=%s',oid)
            continue
        found=True
        with prep.connect() as c,c.cursor() as q:
            raw=PREFIX+prep.digest(oid)[:24]
            old=read(q,raw)
            if old and old.get('order_id')!=oid:raise ValueError('Conflicting order identities.')
            if old.get('phase')=='secured':
                if old.get('history')!=history(order):
                    logging.warning('Numbered order hold history changed order=%s',oid)
                continue
            if not old or old.get('phase')=='retired':
                save(q,raw,job)
            elif old.get('phase')!='secured':
                logging.warning('Numbered order awaiting confirmed indefinite pause order=%s',oid)
    with prep.connect() as c,c.cursor() as q:
        save(q,key,dict(due=stamp(300 if found else 60),found=found))


def kick():
    global _last
    if time.monotonic()-_last<20 or not _gate.acquire(blocking=False):return
    _last=time.monotonic()
    def work():
        try:
            from prodigi_submission import setting
            auth=setting()
            if prep.enabled() and auth.get('enabled') and auth.get('numbered_guard_since'):
                scan(auth,prep.Client())
        except Exception as exc:
            logging.warning('Numbered hold discovery deferred kind=%s',type(exc).__name__)
        finally:_gate.release()
    threading.Thread(target=work,daemon=True,name='numbered-hold').start()


def claim():
    from prodigi_submission import setting
    auth=setting()
    if not auth.get('enabled') or not auth.get('numbered_guard_since'):return None
    with prep.connect() as c,c.cursor() as q:
        q.execute("""SELECT key,value FROM app_settings WHERE key LIKE 'numbered_hold:%%'
            AND value->>'phase' IN ('ready','claimed','started')
            -- An initial ready hold has no backoff or outstanding lease.
            -- Avoid comparing an application timestamp with the DB clock for it.
            AND ((value->>'phase'='ready' AND NOT value ? 'attempts')
                 OR (value->>'due')::timestamptz<=now()) AND value->>'since'=%s
            AND (value->>'emergency'='true' OR NOT EXISTS(SELECT 1 FROM app_settings f
                 WHERE f.key='prodigi_submit_order:'||(app_settings.value->>'order_id')))
            ORDER BY updated_at LIMIT 1 FOR UPDATE SKIP LOCKED""",(auth['numbered_guard_since'],))
        row=q.fetchone()
        if not row:return
        job=row['value']
        token=secrets.token_urlsafe(32)
        oid=identifier(job['order_id'])
        job.update(phase='claimed',due=stamp(150),token_hash=prep.digest(token),attempts=job.get('attempts',0)+1)
        save(q,row['key'],job)
        return dict(kind='merge-hold',key=WIRE+row['key'][len(PREFIX):],token=token,environment='live',
                    order_id=oid,order_url='https://dashboard.prodigi.com/orders/'+oid+'/detail',
                    reference=job['reference'],sha256=prep.digest(job))


def usable(q,plan):
    job=read(q,PREFIX+plan['key'][len(WIRE):])
    return (job.get('phase')=='claimed' and job.get('due','')>stamp()
            and job['order_id']==plan['order_id'] and job['token_hash']==prep.digest(plan['token'])
            and prep.digest(job)==plan['sha256'])


def action(key,token,phase,sha=None,ok=False):
    from prodigi_submission import setting
    if not wire(key):raise ValueError('Invalid protection receipt.')
    raw=PREFIX+key[len(WIRE):]
    with prep.connect() as c,c.cursor() as q:
        job=read(q,raw)
    auth=setting()
    if (not auth.get('enabled') or not auth.get('numbered_guard_since') or job.get('since')!=auth['numbered_guard_since']
            or job.get('phase')!=phase or not hmac.compare_digest(job.get('token_hash',''),prep.digest(token))
            or job['due']<=stamp() or (phase=='claimed' and sha!=prep.digest(job))):
        raise ValueError('Expired numbered hold claim.')
    order=prep.Client().order(job['order_id'])
    with prep.connect() as c,c.cursor() as q:
        if read(q,raw)!=job:raise ValueError('Numbered hold already changed.')
        if (not job.get('emergency') and read(q,'prodigi_submit_order:'+job['order_id'])) or not belongs(order,job):
            job.update(phase='retired')
        elif phase=='claimed':
            job.update(phase='started',due=stamp(150))
            save(q,raw,job)
            return dict(permitted=True,order_id=job['order_id'],operation='hold-duplicate')
        elif ok:
            job.update(phase='secured',secured_at=stamp(),history=history(order))
        else:
            job.update(phase='ready',due=stamp(min(300,30*job['attempts'])))
        job.pop('token_hash',None)
        save(q,raw,job)
        return dict(status=job['phase'])


def permit(key,token,sha256):
    return action(key,token,'claimed',sha=sha256)


def finish(key,token,stage='readback',error=''):
    return action(key,token,'started',ok=not error and stage=='merge-hold-confirmed')


def print_manifest(order):
    # Exclude download progress. Pin each numbered URL, placement, product and ID.
    from prodigi_order_group import manifest
    return prep.digest([manifest(order), sorted((str(i['id']),i.get('sizing'))
                       for i in order['items'])])


def protect_changed(value,order):
    # A supplier-side edit can arrive during the post-submit countdown.
    # A spent submission fence can only request protection, never another POST.
    receipt=value.get('submission') or {}
    if (receipt.get('numbered_action')!='submit' or not receipt.get('attempted_at')
            or order.get('status') not in ('paused','on_hold') or not receipt.get('print_manifest')
            or receipt['print_manifest']==print_manifest(order)):
        return
    oid=identifier(value['order_id'])
    before=value['dashboard_qa']['before']
    ref=str(before['merchantReference'])
    lines=[str(i['merchantReference']).split('/')[-1] for i in before['items']]
    job=dict(reference=ref,order_id=oid,lines=lines,since=receipt['guard_since'],
             phase='ready',due=stamp(),emergency=True)
    if not belongs(order,job):
        raise ValueError('Changed print order cannot be safely paused. Check Prodigi immediately.')
    with prep.connect() as c,c.cursor() as q:
        key=PREFIX+prep.digest(oid)[:24]
        old=read(q,key)
        if not old.get('emergency'):
            job.update(label=value['snapshot']['order_reference'],discovered_at=stamp())
            save(q,key,job)
    raise ValueError('Artwork changed during the edit window. Check the emergency pause in Prodigi. No repeat submission.')
