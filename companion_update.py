"""Version receipts for the paired browser and signed Windows updater."""
import json
import re

KEY = 'orders_edge_update:v1'


def valid(tag):
    return isinstance(tag, str) and bool(re.fullmatch(r'1\.[0-9]{1,3}\.[0-9]{1,3}(?:\+sc\.[0-9a-f]{32})?', tag))


def status(state, target, runtime, now):
    # A disk version is a request, never the verification receipt.
    previous = state.get('edge_update') or {}
    since = previous['since'] if previous.get('target') == target else now
    running = runtime.get('build') or runtime.get('version')
    if not valid(running):
        running = ''
    seen = runtime.get('seen') or 0
    current = bool(running and 0 <= now-seen < 95)
    if not current:
        label = 'Waiting for heartbeat'
    elif running == target and seen >= since:
        label = 'Verified'
    elif not runtime.get('build'):
        label = 'First reload required'
    elif now-since > 240:
        label = 'Update unconfirmed'
    else:
        label = 'Waiting for idle'
    record = dict(target=target, running=running, status=label, since=since, seen=seen)
    state['edge_update'] = record
    return record


def publish(cur, record, idle, now):
    running, target = record['running'], record['target']
    if not idle or running == target or record['status'] not in ('Waiting for idle','Update unconfirmed'):
        # Existing offers expire independently even if the monitor goes offline.
        cur.execute('DELETE FROM app_settings WHERE key=%s', (KEY,))
        return
    ticket = dict(current=running, target=target, expires=now+55)
    cur.execute("""INSERT INTO app_settings(key,value,updated_at) VALUES(%s,%s::jsonb,now())
        ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()""",
        (KEY,json.dumps(ticket)))
