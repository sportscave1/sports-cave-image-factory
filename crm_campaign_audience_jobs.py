"""Durable display-only audience jobs. No message content, profiles or send authority."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import logging
import threading
import time
import uuid

from crm_campaign_audience_prepare import audience_inputs
from crm_campaign_send import final_audience

TTL = 300
LEASE = 120
ATTEMPTS = 3
LOG = logging.getLogger(__name__)
ERRORS = {
    'timeout': 'Shopify took too long. Retry or check Shopify API availability.',
    'source_changed': 'Subscriber or segment data changed. Refresh to verify the latest selection.',
    'segment': 'Check the selected Shopify segments and their store connection.',
    'incomplete': 'Shopify returned incomplete customer data. Retry verification.',
    'unsubscribe': 'A Shopify unsubscribe link is missing. Check customer email permissions.',
    'limit': 'The audience exceeds the verification limit. Narrow the selection.',
    'service': 'Check Shopify access and worker connectivity, then retry.',
    'offline': 'No worker response. Check the CRM worker and retry.',
    'storage': 'Could not load verification status. Retry the connection.',
}


def prefix(shop):
    scope = hashlib.sha256(str(shop.namespace).encode()).hexdigest()[:24]
    return 'campaign-audience:v1:' + scope + ':'


def selection(document):
    doc = audience_inputs(document)
    doc['smart_hours'] = doc.get('smart_hours', 16)
    doc['shopify_segment_ids'] = sorted(doc.get('shopify_segment_ids', []))
    if not doc['shopify_segment_ids']:
        doc.pop('shopify_segment_store', None)
    if doc.get('market_audience'):
        # The derived display name is not part of native Shopify membership.
        doc.pop('audience', None)
    return doc


def key_for(shop, doc):
    raw = json.dumps(selection(doc), sort_keys=True, separators=(',', ':'))
    return prefix(shop) + hashlib.sha256(raw.encode()).hexdigest()


def revision(conn):
    row = conn.execute("SELECT value FROM crm_runtime_state WHERE key='cache_version'").fetchone()
    return row['value'] if row else {}


def save(conn, key, value):
    conn.execute("""INSERT INTO crm_runtime_state(key,value) VALUES(%s,%s::jsonb)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=now()""",
        (key, json.dumps(value)))


def expired(job, at):
    summary=job.get('summary') or {}
    next_release=summary.get('smart_release',{}).get('first')
    return (at >= min(job['finished'],summary.get('source_at',job['finished'])) + TTL
            or (next_release is not None and at >= next_release))


def cached(conn, key, at):
    """One read-only snapshot for the common poll. Mutations still serialize in request."""
    row=conn.execute("""SELECT j.value,src.value AS revision,
        CASE WHEN j.value->>'status'='ready' THEN
          EXISTS(SELECT FROM crm_marketing_sends WHERE NOT test_send AND status='ACCEPTED'
              AND provider_email_id IS NOT NULL AND updated_at>=to_timestamp(
                coalesce(j.value->>'started',j.value->>'finished')::double precision))
          OR EXISTS(SELECT FROM crm_suppressions WHERE updated_at>=to_timestamp(
                coalesce(j.value->>'started',j.value->>'finished')::double precision))
        ELSE false END AS changed
        FROM crm_runtime_state j LEFT JOIN crm_runtime_state src ON src.key='cache_version'
        WHERE j.key=%s""",(key,)).fetchone()
    if not row:return None
    job=row['value']
    if job.get('status') in ('queued','running') and at<=job['due']+LEASE:return job
    if (job.get('status')=='ready' and job.get('revision')==(row['revision'] or {})
            and not row['changed'] and not expired(job,at)):
        return job
    return None


def request(store, key, doc, refresh=False):
    """Serialize the short read/transition only. Never hold a lock across Shopify."""
    if not refresh and store.connect is None:
        from supabase_backend import read_connection
        with read_connection() as reader:
            known=cached(reader,key,time.time())
        if known is not None:return known
    with store.db() as conn:
        conn.execute("SELECT set_config('lock_timeout','2s',true),set_config('statement_timeout','5s',true)")
        conn.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (key,))
        row = conn.execute('SELECT value FROM crm_runtime_state WHERE key=%s FOR UPDATE', (key,)).fetchone()
        job = row['value'] if row else {}
        source = revision(conn)
        now = time.time()
        active = job.get('status') in ('queued', 'running')
        if active and now > job['due'] + LEASE:
            job.update(status='failed', error='offline', token=None)
            save(conn, key, job)
            active = False
        same = job.get('revision') == source
        fresh = same and job.get('status') == 'ready' and not expired(job,now)
        if fresh:
            # Receipts and suppressions change independently of Shopify notifications.
            fresh=not conn.execute("""SELECT 1 WHERE EXISTS(SELECT FROM crm_marketing_sends
                WHERE NOT test_send AND status='ACCEPTED' AND provider_email_id IS NOT NULL
                  AND updated_at>=to_timestamp(%s))
                OR EXISTS(SELECT FROM crm_suppressions WHERE updated_at>=to_timestamp(%s))""",
                (job.get('started',job['finished']),)*2).fetchone()
        # A burst of clicks from multiple browsers can only produce one refresh.
        force = refresh and (job.get('status')=='failed' or now - job.get('requested', 0) >= 3)
        if not active and (force or (job.get('status') != 'failed' and not fresh)
                           or (not same and job.get('error') != 'source_changed')):
            job = dict(status='queued', selection=selection(doc), revision=source, requested=now,
                       due=now, attempt=0, summary=job.get('summary'))
            save(conn, key, job)
        return job


def claim(store, shop, *, refresh_holds=False):
    scope = prefix(shop)
    with store.db() as conn:
        # Locale-aware collations can sort '~' before hexadecimal digits.
        # Match the literal namespace without depending on punctuation order.
        row = conn.execute("""SELECT key,value FROM crm_runtime_state
            WHERE starts_with(key,%s) AND (
              (value->>'status' IN ('queued','running') AND (value->>'due')::double precision <= %s)
              OR (%s AND value->>'status'='ready'
                AND (value#>>'{summary,smart_release,first}')::double precision <= %s
                AND (value->>'requested')::double precision > %s))
            ORDER BY value->>'status'='ready',updated_at LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (scope, time.time(), refresh_holds, time.time(), time.time()-TTL)).fetchone()
        if not row:
            return None
        job = row['value']
        # Only recently requested selections renew themselves. Explicit jobs
        # win priority and the same SQL lock fences concurrent expiry refreshes.
        if job['status']=='ready':
            job.update(attempt=0,error=None,due=job['summary']['smart_release']['first'])
        if job['attempt'] >= ATTEMPTS or time.time() > job['requested'] + 3*LEASE + 60:
            job.update(status='failed', error='timeout', token=None)
            save(conn, row['key'], job)
            return None
        job.update(status='running', started=time.time(), enqueued=job['due'], attempt=job['attempt']+1, token=str(uuid.uuid4()),
                   due=time.time()+LEASE, revision=revision(conn))
        save(conn, row['key'], job)
        return row['key'], job


def failure(exc):
    message = str(exc).lower()
    if isinstance(exc, TimeoutError) or 'timed out' in message: return 'timeout'
    for text, code in [('changed','source_changed'), ('limit reached','limit'),
                       ('incomplete','incomplete'), ('unsubscribe','unsubscribe'), ('segment','segment')]:
        if text in message: return code
    return 'service'


def finish(store, key, job, summary, error=None):
    with store.db() as conn:
        row = conn.execute('SELECT value FROM crm_runtime_state WHERE key=%s FOR UPDATE', (key,)).fetchone()
        if not row or row['value'].get('token') != job['token'] or row['value']['status'] != 'running':
            return
        now = time.time()
        if job['due'] <= now: error = 'timeout'
        if job['revision'] != revision(conn): error = 'source_changed'
        if error:
            retry = job['attempt'] < ATTEMPTS and error not in ('limit','unsubscribe')
            job.update(status='queued' if retry else 'failed', error=error,
                       due=now+5*2**(job['attempt']-1), token=None)
        else:
            job.update(status='ready', summary=summary, finished=now, error=None, token=None)
        save(conn, key, job)
    LOG.info('campaign_audience status=%s attempt=%s reason=%s', job['status'], job['attempt'], error)


_WORK = ThreadPoolExecutor(max_workers=2, thread_name_prefix='eligibility')
_SLOTS = threading.BoundedSemaphore(2)


def bounded_audience(shop, store, doc, *, calculate=None):
    # A timed-out read has no access to the claim or publication path. Bound
    # even abandoned calls so a provider outage cannot grow an unbounded queue.
    if not _SLOTS.acquire(blocking=False):
        raise TimeoutError('Verification busy')
    try:
        task = _WORK.submit(calculate or final_audience, shop, store, doc)
    except Exception:
        _SLOTS.release()
        raise
    task.add_done_callback(lambda _: _SLOTS.release())
    return task.result(timeout=LEASE-10)


def tick(store, shop, index=None, *, background_store=None):
    item = claim(store, shop, refresh_holds=bool(index and index.view))
    if not item: return False
    key, job = item
    started = time.monotonic()
    try:
        doc = job['selection']
        if key != key_for(shop, doc): raise ValueError('Selection changed')
        summary = index.count(shop,store,doc,job['revision']) if index else None
        indexed = summary is not None
        if summary is None and index and doc.get('market_audience') and not doc.get('campaign_key','').startswith('sc_journal_'):
            from crm_campaign_audience_index import cold_count
            summary=bounded_audience(shop,background_store or store,doc,calculate=cold_count)
        if summary is None:
            state = bounded_audience(shop, background_store or store, doc)
            summary = {k:state[k] for k in ('members','eligible','excluded','checked_at','complete')}
            if not summary['complete'] or summary['eligible'] != len(state['recipients']):
                raise ValueError('Incomplete audience')
        if not summary['complete'] or summary['members']!=summary['eligible']+sum(summary['excluded'].values()):
            raise ValueError('Incomplete audience breakdown')
    except Exception as exc:
        finish(store, key, job, None, failure(exc))
    else:
        finish(store, key, job, summary)
        LOG.info('audience_verification indexed=%s members=%d eligible=%d queue_ms=%d work_ms=%d',
                 indexed, summary['members'], summary['eligible'],
                 max(0, round((job['started']-job['enqueued'])*1000)),
                 round((time.monotonic()-started)*1000))
    return True


def run(store, shop, stop):
    from crm_campaign_store import CampaignStore
    from crm_campaign_audience_index import Index
    from copy import copy
    drafts = CampaignStore(store.connect)
    index = Index()
    threading.Thread(target=index.run,args=(copy(shop),drafts,stop),
                     name='campaign-audience-index',daemon=True).start()
    LOG.setLevel(logging.INFO)
    # One dedicated transport for the serial claim/count/finish loop. Every
    # transaction still ends before waiting. Pool tasks and index rebuilds must
    # never borrow the connection owned by the polling thread.
    connection=None
    if store.connect is None:
        from crm_publication_connection import Connection
        from supabase_backend import connect
        connection=Connection(connect)
    jobs=CampaignStore(connection) if connection else drafts
    try:
        while not stop.is_set():
            try:
                worked = tick(jobs, shop, index, background_store=drafts)
            except Exception as exc:
                LOG.warning('campaign_audience_worker_unavailable type=%s', type(exc).__name__)
                stop.wait(5)
            else:
                if not worked: stop.wait(.5)
    finally:
        if connection:connection.close()


class Display:
    """Bounded stale-while-revalidate reads. No database I/O in Streamlit."""
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='audience-status')
        self.lock = threading.Lock()
        self.rows = {}

    def read(self, shop, store, document, refresh=False):
        doc = selection(document)
        key = key_for(shop, doc)
        identity = (key, store.connect)
        now = time.monotonic()
        with self.lock:
            if identity not in self.rows:
                if len(self.rows) >= 128:
                    idle = [k for k,v in self.rows.items() if not v.get('pending')]
                    if not idle: return dict(status='failed', error='storage')
                    del self.rows[min(idle, key=lambda k:self.rows[k]['next'])]
                self.rows[identity] = dict(next=0, job={'status':'queued'})
            row = self.rows[identity]
            if row.get('pending') and now-row['started'] > 12:
                row.update(pending=None, next=now+10, job=dict(row['job'],status='failed',error='storage'))
            if refresh: row['refresh'] = True
            outdated = row['job']['status']=='ready' and expired(row['job'],time.time())
            if not row.get('pending') and (row.get('refresh') or outdated or now >= row['next']):
                token = object()
                row.update(pending=token, started=now)
                force = row.pop('refresh', False)
                if force: row['job'] = dict(row['job'],status='queued',error=None)
                self.pool.submit(self._load, row, token, store, key, doc, force)
            result = deepcopy(row['job'])
            if result['status']=='ready' and expired(result,time.time()):
                result['status']='queued'
            return result

    def _load(self, row, token, store, key, doc, force):
        try:
            job = request(store, key, doc, force)
        except Exception as exc:
            LOG.warning('audience_status_unavailable type=%s',type(exc).__name__)
            job = dict(status='failed', error='storage')
        with self.lock:
            if row.get('pending') is not token: return
            if not job.get('summary'): job['summary'] = row['job'].get('summary')
            row.update(job=job, pending=None, next=time.monotonic()+(8 if job['status']=='ready' else .35))


DISPLAY = Display()
