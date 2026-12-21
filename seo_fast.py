"""Small, bounded SEO display caches. No Streamlit calls in background workers."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
from threading import BoundedSemaphore, Lock
from time import monotonic

from display_snapshot import Snapshots

log = logging.getLogger(__name__)
INDEX = Snapshots(workers=1, limit=1, ttl=45, retry=15, max_age=300)
PANELS = Snapshots(workers=3, limit=16, ttl=45, retry=15, byte_limit=32_000_000)
REFRESH = 20 * 60
RETRY = 90


def _load_index():
    """One pooled read for all menu summaries. Never select Google secrets."""
    import supabase_backend as db
    import google_seo
    import home_seo_report
    import seo_blog_ideas

    def read(cur):
        cur.execute("""
            SELECT (SELECT value FROM app_settings WHERE key=%s) AS edition,
                   (SELECT value->'current' FROM app_settings WHERE key=%s) AS ideas,
                   c.workspace_key, c.connected_at, c.updated_at, c.disconnected_at,
                   c.gsc_site_url, c.ga4_property_id, c.ga4_property_currency
            FROM (SELECT 1) a LEFT JOIN seo_google_connections c ON c.workspace_key=%s
        """, (home_seo_report.KEY, seo_blog_ideas.KEY, google_seo.GOOGLE_SEO_WORKSPACE_KEY))
        row = dict(cur.fetchone())
        edition = row.pop('edition') or {}
        ideas = row.pop('ideas')
        return dict(edition=edition, ideas=ideas, connection=google_seo._safe_connection(row))

    result, _ = db._run_read_operation('seo_display_index', read)
    # Start the default dashboard before a user navigates to SEO. Other filters
    # are fetched on demand and reuse the same bounded cache.
    try:
        import seo_overview
        from google_direct_reporting import GoogleReports
        page = 'Cricket collection'
        query = seo_overview.priority_queries(result['edition'], 'Australia').get(page, '')
        dashboard(GoogleReports(), result['connection'], seo_overview.COLLECTIONS[page], 'Australia', 28, query)
    except Exception as exc:
        log.warning('SEO prefetch unavailable type=%s', type(exc).__name__)
    return result


def index():
    return INDEX.read('seo', _load_index)


def _saved(key):
    import supabase_backend as db
    return db.get_app_setting(key, ensure_schema_first=False, pooled=True)


def _persist(key, value):
    import supabase_backend as db
    # A slower refresh on another web instance must not replace a newer result.
    with db.connect() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO app_settings(key,value,updated_at) VALUES (%s,%s::jsonb,now())
            ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=now()
            WHERE app_settings.value->>'checked' IS NULL
               OR app_settings.value->>'checked' < excluded.value->>'checked'
        """, (key, json.dumps(value, default=str)))


def _complete(data):
    return all(data.get(k) is not None for k in
               ('clicks', 'impressions', 'sessions', 'ecommercePurchases', 'purchaseRevenue'))


class Dashboard:
    """Coalesce identical reads. Publish saved data before starting Google I/O."""
    def __init__(self, *, read=_saved, write=_persist, workers=3, limit=64):
        self.read, self.write, self.limit = read, write, limit
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='seo-refresh')
        self.slots = BoundedSemaphore(workers)
        self.lock = Lock()
        self.entries = OrderedDict()

    def expire(self):
        with self.lock:
            for entry in self.entries.values():
                entry['end'] = None

    def request(self, scope, end, load):
        # Fixed number of storage slots per page/market/range. The exact
        # property and query must still match before any value can be shown.
        page, market, days, query, _ = scope
        slot = json.dumps([page, market, days, bool(query)])
        key = 'seo_display_v1:' + sha256(slot.encode()).hexdigest()
        with self.lock:
            entry = self.entries.get(scope)
            if entry is None:
                if len(self.entries) >= self.limit:
                    victim = next((k for k, v in self.entries.items() if not v['pending']), None)
                    if victim is None:
                        return dict(data=None, pending=True, note='')
                    del self.entries[victim]
                entry = dict(data=None, pending=False, note='', due=0, end=None)
                self.entries[scope] = entry
            self.entries.move_to_end(scope)
            due = entry['end'] != end or monotonic() >= entry['due']
            if due and not entry['pending'] and self.slots.acquire(blocking=False):
                entry.update(pending=True, end=end, note='')
                self.pool.submit(self._refresh, entry, key, scope, load)
            result = deepcopy(entry)
            result['pending'] |= due
            return result

    def _refresh(self, entry, key, scope, load):
        note, ttl = '', RETRY
        page, market, days, query, identity = scope
        try:
            previous = entry['data']
            if not previous:
                try:
                    saved = self.read(key) or {}
                    if (saved.get('identity') == identity and saved.get('url') == page
                            and saved.get('market') == market and saved.get('days') == days
                            and saved.get('query') == query and saved.get('checked') and _complete(saved)):
                        previous = saved
                        with self.lock:
                            entry['data'] = previous
                except Exception as exc:
                    log.warning('SEO saved display read failed type=%s', type(exc).__name__)
            checked = datetime.now(timezone.utc).isoformat()
            data = load()
            if not _complete(data):
                # Never splice different dates together or overwrite the last
                # complete snapshot with an outage or an empty API response.
                keep = previous and _complete(previous)
                note = ('Refresh incomplete. Showing the last saved figures.' if keep else
                        'Some Google data is unavailable for this selection.')
                if not keep:
                    with self.lock:
                        entry['data'] = data
                return
            data.update(checked=checked, identity=identity)
            with self.lock:
                entry['data'] = data
            try:
                self.write(key, data)
                ttl = REFRESH
            except Exception as exc:
                note = 'Updated in memory. Saving will retry shortly.'
                log.warning('SEO display save failed type=%s', type(exc).__name__)
        except Exception as exc:
            note = 'Refresh unavailable. Retrying shortly.'
            log.warning('SEO dashboard refresh failed type=%s', type(exc).__name__)
        finally:
            with self.lock:
                entry.update(pending=False, note=note, due=monotonic() + ttl)
            self.slots.release()


DASHBOARD = Dashboard()


def dashboard(reports, connection, url, market, days, query):
    import seo_overview
    import seo_phase1 as model
    if connection.get('disconnected_at') or not (connection.get('gsc_site_url') or connection.get('ga4_property_id')):
        return dict(data=None, pending=False, note='No Google property selected. Check Tracking health.')
    # Exclude routine sync timestamps, retain account/property and reconnect boundaries.
    identity = sha256(json.dumps([connection.get(k) for k in (
        'workspace_key', 'connected_at', 'disconnected_at', 'gsc_site_url',
        'ga4_property_id', 'ga4_property_currency')], default=str).encode()).hexdigest()
    scope = url, market, days, query, identity
    scoped = reports.for_request(connection)
    return DASHBOARD.request(scope, str(model.period(days)[1]),
                             lambda: seo_overview.read_google(scoped, url, market, days, query))


def poll_until(changed, interval=0.5):
    """Poll pending reads briefly, or watch an open overview at low frequency."""
    import streamlit as st
    epoch = st.session_state.get('navigation_epoch')
    route = st.session_state.get('current_page')

    first = True

    @st.fragment(run_every=interval)
    def check():
        nonlocal first
        if first:
            first = False
            return
        if (st.session_state.get('navigation_epoch') == epoch
                and st.session_state.get('current_page') == route and changed()):
            st.rerun()
    check()


def display_index():
    """Return immediately, even on the first connection after a deploy."""
    import streamlit as st
    result = index()
    if result['state'] in ('loading', 'busy', 'stale'):
        poll_until(lambda: index()['state'] in ('ready', 'unavailable'))
    if result['state'] == 'unavailable':
        st.warning('Saved SEO summaries are temporarily unavailable.')
        poll_until(lambda: index()['value'] is not None, interval=15)
    return result['value']


def panel(key, loader):
    """Nonblocking read-only subpage summaries. Editors always reload before writes."""
    import streamlit as st
    result = PANELS.read(key, loader)
    if result['state'] in ('loading', 'busy', 'stale'):
        poll_until(lambda: PANELS.read(key, loader)['state'] in ('ready', 'unavailable'))
    if result['state'] == 'unavailable':
        st.warning('Saved records are temporarily unavailable.')
    elif result['value'] is None:
        st.caption('Loading saved records…')
    return result['value']


# Large, optional search tables stay session-local. Never persist raw rows.
_DETAILS = ThreadPoolExecutor(max_workers=4, thread_name_prefix='seo-detail')
_SLOTS = BoundedSemaphore(12)


class ReportReads:
    """Nonblocking equivalent of the analytics fetch helper for SEO detail views."""
    def __init__(self, session, scope, generation):
        self.entries = session.setdefault('seo-detail-results', OrderedDict())
        self.scope, self.generation = scope, generation
        self.waiting = []
        self.busy = False

    def fetch(self, key, callback):
        import streamlit as st
        slot = self.scope, key
        if slot not in self.entries and len(self.entries) >= 16:
            self.entries.popitem(last=False)
        entry = self.entries.setdefault(slot, dict(due=0, value=None, future=None))
        self.entries.move_to_end(slot)
        future = entry['future']
        if future and future.done():
            entry['future'] = None
            try:
                value = future.result()
            except Exception:
                entry.update(due=monotonic()+60, failed=True)
            else:
                ttl = 30 if key[0] == 'GA4 realtime' else 300
                entry.update(value=value, due=monotonic()+ttl, failed=False)
        if entry['future'] is None and (entry['due'] <= monotonic() or entry.get('generation') != self.generation):
            if _SLOTS.acquire(blocking=False):
                future = _DETAILS.submit(callback)
                future.add_done_callback(lambda _: _SLOTS.release())
                entry.update(future=future, generation=self.generation)
            else:
                self.busy = True
        if entry['future'] is not None:
            self.waiting.append(entry['future'])
        elif entry.get('failed'):
            st.warning(f'{key[0]} is unavailable.' + (' Showing saved results for these filters.' if entry['value'] else ''))
        return entry['value']

    def watch(self):
        if self.waiting or self.busy:
            import streamlit as st
            st.caption('Refreshing search reports in the background. Saved results stay visible.')
            poll_until(lambda: self.busy or any(f.done() for f in self.waiting))
