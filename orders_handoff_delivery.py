"""Keep slow Orders planning outside the desktop's bounded HTTP poll.

Retain the exact existing handoff until its browser acknowledges or consumes it.
This server-only outbox grants no Select, Save, Add, payment or submission permit.
"""
import asyncio
from datetime import datetime, timedelta, timezone
import hmac
import json
import logging
from threading import BoundedSemaphore, Event, Thread
from types import SimpleNamespace
import uuid

from companion_poll_transaction import connection
import prodigi_preparation as prep

KEY = 'orders_handoff_delivery:v1'
SLOTS = BoundedSemaphore(2)
AUTH_SLOTS = BoundedSemaphore(1)
HEADERS = tuple('x-sports-cave-orders-' + name for name in (
    'version', 'continue', 'lease', 'signin-waiting', 'merge', 'qa', 'tax',
    'products', 'qa-batch', 'sequential', 'item-qa', 'browser', 'reset',
    'upload-recovery', 'preserve-editor', 'retained-original', 'api-original-fallback', 'artwork-hold', 'api-quality', 'documents'))


def stamp():
    return datetime.now(timezone.utc)


def read(q):
    q.execute('SELECT value FROM app_settings WHERE key=%s FOR UPDATE', (KEY,))
    row = q.fetchone()
    return row['value'] if row else {}


def save(q, value):
    q.execute('INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now()) '
              'ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()',
              (KEY, json.dumps(value)))


def owned(value, task):
    return (value.get('state') == 'planning' and value.get('owner') == task['owner']
            and value.get('scope') == task['scope']
            and datetime.fromisoformat(value['lease_until']) > stamp())


def usable(q, plan):
    """Check saved authority only; live source/supplier checks stay in permits."""
    import orders_execution as execution
    kind = plan.get('kind', 'artwork')
    if kind == 'qa':
        from orders_qa_delivery import usable as qa_usable
        return qa_usable(q, plan)
    if kind in ('merge-add', 'merge-hold'):
        from prodigi_numbered_hold import wire, usable as hold_usable
        if wire(plan['key']):return hold_usable(q,plan)
        raw = plan['key'].split(':', 1)[1]
        field = 'hold' if kind == 'merge-hold' else 'add'
        states = ('Holding duplicate',) if kind == 'merge-hold' else ('Adding', 'Separating numbered copies')
    elif kind in ('product', 'artwork', 'certificate'):
        raw = plan['key'].removeprefix('product:').removeprefix('document:')
        field, states = {
            'product': ('product_browser', ('Selecting product',)),
            'artwork': ('browser', ('Browser uploading',)),
            'certificate': ('document_browser', ('Certificate browser uploading',)),
        }[kind]
    else:
        return False
    q.execute('SELECT value FROM app_settings WHERE key=%s', (raw,))
    row = q.fetchone()
    value = row['value'] if row else {}
    receipt = value.get(field) or {}
    claim = prep.digest(plan['token'])
    if (not hmac.compare_digest(receipt.get('token_hash', ''), claim)
            or receipt.get('started') is not False or receipt.get('verified')
            or value.get('hidden') or value.get('submission')
            or (value.get('signin_wait') or {}).get('state') == 'waiting'):
        return False
    if kind.startswith('merge-'):
        if value.get('phase') not in states:
            return False
        order_id = (value.get('order_id') if value.get('kind') == 'unit-split'
                    else value.get('source_order_id' if kind == 'merge-hold' else 'target_order_id'))
    else:
        if value.get('status') not in states:
            return False
        order_id = value.get('order_id')
        if kind != 'certificate' and value.get('item_id') != plan.get('item_id'):
            return False
    if str(order_id) != plan['order_id']:
        return False
    if not 0 <= (stamp() - datetime.fromisoformat(receipt['claimed_at'])).total_seconds() < 80:
        return False
    if kind in ('product', 'artwork'):
        _, lease_key = execution.identity(plan['key'], kind)
        q.execute('SELECT value FROM app_settings WHERE key=%s', (lease_key,))
        row = q.fetchone()
        lease = row['value'] if row else {}
        if lease.get('policy') == execution.POLICY and lease.get('claim') == claim:
            return False  # Accepted work belongs to that browser, even after lease loss.
    return True


def poll(token, headers):
    if not prep.enabled() or headers.get('x-sports-cave-orders-signin-waiting') == '1':
        return None
    options = {key: headers.get(key, '') for key in HEADERS}
    scope = prep.digest(dict(credential=prep.digest(token), capabilities={
        key: value for key, value in options.items() if key != 'x-sports-cave-orders-continue'}))
    with connection(prep.connect, slots=SLOTS) as conn, conn.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb) '
                  'ON CONFLICT(key) DO NOTHING', (KEY, '{}'))
        value = read(q)
        if value.get('state') == 'planning' and datetime.fromisoformat(value['lease_until']) > stamp():
            return None
        if value.get('state') == 'ready':
            if datetime.fromisoformat(value['expires_at']) > stamp():
                if value.get('scope') != scope:
                    return None  # Never disclose or discard another desktop's capability.
                if usable(q, value['plan']):
                    return value['plan']
            save(q, {})
        if (value.get('scope') == scope and value.get('next_at')
                and datetime.fromisoformat(value['next_at']) > stamp()):
            return None
        task = dict(scope=scope, owner=str(uuid.uuid4()), state='planning',
                    lease_until=(stamp() + timedelta(seconds=120)).isoformat(),
                    deadline=(stamp() + timedelta(minutes=15)).isoformat())
        save(q, task)
    launch(task, token, options)
    return None


def renew(task):
    with connection(prep.connect, slots=SLOTS) as conn, conn.cursor() as q:
        value = read(q)
        if not owned(value, task) or datetime.fromisoformat(value['deadline']) <= stamp():
            return False
        value['lease_until'] = min(stamp() + timedelta(seconds=120),
                                   datetime.fromisoformat(value['deadline'])).isoformat()
        save(q, value)
    return True


def prepare(task, token, options):
    stop = Event()
    heartbeat = None
    try:
        if not renew(task):
            return

        def keep():
            while not stop.wait(30):
                try:
                    if not renew(task):
                        return
                except Exception:
                    return

        heartbeat = Thread(target=keep, daemon=True, name='orders-handoff-lease')
        heartbeat.start()
        from prodigi_preparation_api import desktop, _ready_handoff_inline
        desktop(token, slots=AUTH_SLOTS)
        if not prep.enabled():
            raise PermissionError('Orders preparation is paused.')
        headers = {**options, 'authorization': 'Bearer ' + token}
        plan = asyncio.run(_ready_handoff_inline(SimpleNamespace(headers=headers),
                                                options.get('x-sports-cave-orders-merge') == '1'))
        with connection(prep.connect, slots=SLOTS) as conn, conn.cursor() as q:
            value = read(q)
            if not owned(value, task):
                return
            if plan and usable(q, plan):
                save(q, dict(state='ready', scope=task['scope'], plan=plan,
                             expires_at=(stamp() + timedelta(seconds=60)).isoformat()))
            else:
                save(q, dict(state='idle', scope=task['scope'],
                             next_at=(stamp() + timedelta(seconds=10)).isoformat()))
    except Exception as error:
        logging.getLogger(__name__).warning('Orders handoff planning deferred kind=%s', type(error).__name__)
        try:
            with connection(prep.connect, slots=SLOTS) as conn, conn.cursor() as q:
                value = read(q)
                if owned(value, task):
                    save(q, dict(state='idle', scope=task['scope'], error_type=type(error).__name__,
                                 next_at=(stamp() + timedelta(seconds=30)).isoformat()))
        except Exception:
            pass  # Expired planning ownership fences a late result after an outage.
    finally:
        stop.set()
        if heartbeat:
            heartbeat.join(timeout=1)


def launch(task, token, options):
    Thread(target=prepare, args=(task, token, options), daemon=True, name='orders-handoff-delivery').start()
