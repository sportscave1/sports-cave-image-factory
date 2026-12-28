"""Restartable, independently backed-off recovery tasks in the existing job store.

Task leases coordinate web processes. Supplier mutations remain exclusively under
the existing source checks, optimistic commits and one-use permits.
"""
from datetime import datetime, timedelta, timezone
import json
import threading
import uuid

from companion_poll_transaction import connection
import prodigi_preparation as prep

PREFIX = 'orders_reconcile:'
CONFIG = 'orders_reconcile_config'
KINDS = ('execution','upload','empty','product','qa','merge','prepare','prefetch','recipient','psd','artwork_repair')
_gate = threading.Lock()
_slots = threading.BoundedSemaphore(2)


def schedule(actor, headers, idle):
    prep.require_user(actor)
    flags = {k:v for k,v in headers.items() if k in (
        'x-sports-cave-orders-upload-recovery','x-sports-cave-orders-empty-editor',
        'x-sports-cave-orders-upload-ready','x-sports-cave-orders-fresh-page',
        'x-sports-cave-orders-preserve-editor','x-sports-cave-orders-insert-close','x-sports-cave-orders-insert-wake',
        'x-sports-cave-orders-insert-visibility',
        'x-sports-cave-orders-item-qa','x-sports-cave-orders-merge') and v == '1'}
    value = dict(actor_id=str(actor['id']), capabilities=flags, idle=bool(idle), seen_at=prep.now())
    with connection(prep.connect, slots=_slots) as conn, conn.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) '
                  'ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()', (CONFIG,json.dumps(value)))
        # A single seed statement per poll, regardless of the number of tasks.
        # Existing leases and backoff must survive re-pairing and redeploys.
        # Seed and claim on the same database clock. A slightly faster
        # application clock must not turn the first recovery pass into a no-op.
        tasks = {PREFIX+k:dict(kind=k,state='ready',failures=0) for k in KINDS}
        q.execute('INSERT INTO app_settings(key,value,updated_at) '
                  "SELECT key,jsonb_set(value,'{next_at}',to_jsonb(now())),now() FROM jsonb_each(%s::jsonb) ORDER BY key "
                  'ON CONFLICT(key) DO NOTHING', (json.dumps(tasks),))


def wake_preparation(connect):
    """Allow a healthy idle preparation task to run on the next worker pass."""
    if not prep.enabled():
        return False
    with connection(connect, slots=_slots) as conn, conn.cursor() as q:
        q.execute("""UPDATE app_settings SET value=jsonb_set(value,'{next_at}',to_jsonb(now())),updated_at=now()
            WHERE key=%s AND value->>'state'='ready' AND value->>'lease_owner' IS NULL
            AND (value->>'next_at')::timestamptz>now() RETURNING key""", (PREFIX+'prepare',))
        return bool(q.fetchone())


def _load_actor(config):
    import os_accounts
    with connection(prep.connect, slots=_slots) as conn, conn.cursor() as q:
        q.execute('SELECT actor_id FROM product_upload_desktop WHERE singleton'); paired=q.fetchone()
    if not paired or str(paired['actor_id']) != config.get('actor_id'):
        raise PermissionError('Recovery desktop pairing changed.')
    actor=os_accounts.DEFAULT_STORE.get_user(config['actor_id']);prep.require_user(actor)
    if not os_accounts.can_access_page(actor,'Upload Companion'):
        raise PermissionError('Recovery actor access changed.')
    return actor


def claim(excluded=()):
    if not prep.enabled():return None
    with connection(prep.connect, slots=_slots) as conn, conn.cursor() as q:
        q.execute('SELECT value FROM app_settings WHERE key=%s',(CONFIG,)); config=q.fetchone()
        if not config:return None
        config=config['value']
        q.execute("""SELECT key,value FROM app_settings WHERE key=ANY(%s) AND NOT key=ANY(%s)
            AND (value->>'next_at')::timestamptz<=now()
            AND COALESCE((value->>'lease_until')::timestamptz,'epoch')<=now()
            ORDER BY (value->>'next_at')::timestamptz,key FOR UPDATE SKIP LOCKED LIMIT 1""",
            ([PREFIX+k for k in KINDS],list(excluded)))
        row=q.fetchone()
        if not row:return None
        value=row['value'];owner=str(uuid.uuid4())
        value.update(state='running',lease_owner=owner,lease_until=(datetime.now(timezone.utc)+timedelta(seconds=120)).isoformat(),started_at=prep.now())
        q.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s',(json.dumps(value),row['key']))
    return dict(key=row['key'],owner=owner,value=value,config=config)


def renew(task):
    with connection(prep.connect, slots=_slots) as conn, conn.cursor() as q:
        q.execute("""UPDATE app_settings SET value=jsonb_set(value,'{lease_until}',to_jsonb((now()+interval '120 seconds')::text)),updated_at=now()
            WHERE key=%s AND value->>'lease_owner'=%s AND (value->>'lease_until')::timestamptz>now() RETURNING key""",
            (task['key'],task['owner']))
        return bool(q.fetchone())


def finish(task, error=None):
    with connection(prep.connect, slots=_slots) as conn, conn.cursor() as q:
        q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE',(task['key'],)); row=q.fetchone()
        if (not row or row['value'].get('lease_owner') != task['owner']
                or datetime.fromisoformat(row['value']['lease_until'])<=datetime.now(timezone.utc)):return False
        value=row['value'];failures=value.get('failures',0)+1 if error else 0
        delay=min(300,5*2**min(failures,6)) if error else 15
        value.update(state='retry' if error else 'ready',failures=failures,lease_owner=None,lease_until=None,
                     next_at=(datetime.now(timezone.utc)+timedelta(seconds=delay)).isoformat(),finished_at=prep.now())
        value['last_elapsed_ms']=max(0,round((datetime.now(timezone.utc)-datetime.fromisoformat(value['started_at'])).total_seconds()*1000))
        value['last_error'] = dict(code=value['kind']+'.'+type(error).__name__,at=prep.now()) if error else None
        q.execute('UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key=%s',(json.dumps(value),task['key']))
    return True


def execute(task, actor):
    caps=task['config'].get('capabilities') or {};kind=task['value']['kind']
    if kind=='execution':
        from orders_execution import recover
        return recover(actor)
    if kind=='artwork_repair':
        from orders_artwork_recovery import recover
        return recover(actor)
    if kind=='psd':
        from orders_psd_recovery import recover
        return recover(actor)
    if kind=='recipient':
        from prodigi_recipient_recovery import recover as recover_recipients
        return recover_recipients(actor)
    if kind=='upload' and caps.get('x-sports-cave-orders-upload-recovery')=='1':
        from orders_delivery_recovery import recover_artwork
        recover_artwork(actor)
        from prodigi_upload_recovery import recover
        return recover(actor,**({'preserve_editor_supported':True} if caps.get('x-sports-cave-orders-preserve-editor')=='1' else {}))
    if kind=='empty' and caps.get('x-sports-cave-orders-empty-editor')=='1':
        from prodigi_browser import recover_selected_empty_editors
        kw={}
        if caps.get('x-sports-cave-orders-upload-ready')=='1':kw=dict(page_supported=True,processing_supported=True)
        elif caps.get('x-sports-cave-orders-fresh-page')=='1':kw=dict(page_supported=True)
        return recover_selected_empty_editors(actor,**kw)
    if kind=='product' and caps.get('x-sports-cave-orders-empty-editor')=='1':
        from prodigi_product_browser import recover_readbacks
        return recover_readbacks(actor)
    if kind=='qa' and caps.get('x-sports-cave-orders-item-qa')=='1':
        from prodigi_dashboard_qa import recover_waiting_item_qa
        kw={}
        if caps.get('x-sports-cave-orders-fresh-page')=='1':kw['page_supported']=True
        if caps.get('x-sports-cave-orders-insert-close')=='1':
            kw['close_supported']=True
            if caps.get('x-sports-cave-orders-insert-wake')=='1':
                kw['wake_supported']=True
                if caps.get('x-sports-cave-orders-insert-visibility')=='1':
                    kw['visibility_supported']=True
        return recover_waiting_item_qa(actor,**kw)
    if kind=='merge' and caps.get('x-sports-cave-orders-merge')=='1':
        from prodigi_consolidation import record_capability,commit_ready
        record_capability()
        from prodigi_units import admit,advance
        from orders_delivery_recovery import recover_units
        recover_units()
        admit();advance();return commit_ready()
    if kind=='prepare':
        from orders_api_artwork import tick as api_artwork_tick
        if api_artwork_tick():return True
        from prodigi_preparation_api import _preparation_slots
        if _preparation_slots.acquire(blocking=False):
            try:return prep.tick(queued_only=not task['config'].get('idle',True))
            finally:_preparation_slots.release()
    if kind=='prefetch':
        from orders_prefetch import run
        return run()


def run_pass():
    done=[]
    for _ in KINDS:
        task=claim(done)
        if not task:break
        done.append(task['key']);stop=threading.Event();lost=threading.Event()
        def heartbeat(owned=task, stop=stop, lost=lost):
            while not stop.wait(30):
                try:
                    if not renew(owned):lost.set();return
                except Exception:lost.set();return
        thread=threading.Thread(target=heartbeat,daemon=True,name='orders-recovery-lease');thread.start()
        error=None
        try:
            actor=_load_actor(task['config'])
            if not prep.enabled() or lost.is_set():raise RuntimeError('Recovery lease unavailable.')
            execute(task,actor)
            if lost.is_set():raise RuntimeError('Recovery lease was lost.')
        except Exception as exc:
            error=exc
            __import__('logging').getLogger(__name__).warning('Orders recovery deferred category=%s kind=%s',task['value']['kind'],type(exc).__name__)
        finally:
            stop.set();thread.join(timeout=1)
            finish(task,error)
    return len(done)


def kick():
    from orders_api_artwork import kick as kick_api_artwork
    kick_api_artwork()
    if not _gate.acquire(blocking=False):return False
    def run():
        try:run_pass()
        except Exception as exc:__import__('logging').getLogger(__name__).warning('Orders recovery scheduler retry kind=%s',type(exc).__name__)
        finally:_gate.release()
    try:threading.Thread(target=run,daemon=True,name='orders-durable-recovery').start()
    except Exception:_gate.release();raise
    return True
