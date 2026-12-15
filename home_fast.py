"""Home panels consume bounded display snapshots, independent of shell rendering."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo
from time import monotonic
from display_snapshot import Snapshots
from workspace_display_cache import user_scope
import os_accounts


# Separate from companion reads: saturated companion lanes cannot queue Home work.
SNAPSHOTS = Snapshots(workers=4, limit=32, byte_limit=32_000_000)


# Archive reads can be large and should never occupy the Home workers.
SPORTS_ADS = Snapshots(workers=1, limit=16, ttl=60)
SPORTS_ARCHIVE = Snapshots(workers=1, limit=16, ttl=300, retry=30)


def sports_data(today):
    import home_sports_morning_brief as brief
    saved = brief.get_app_setting(brief.SETTING_KEY, ensure_schema_first=False, pooled=True)
    # Reject malformed refreshes before they can replace a usable snapshot.
    if saved:
        brief.parse_edition(brief._edition_json(saved), today)
    return dict(saved=saved)


def sports_ads(today):
    from home_ad_recommendations import saved_picks
    return saved_picks(today)


def sports_history(today):
    import home_sports_morning_brief as brief
    editions, _ = brief.archive_page(today, size=20)
    return [dict(date=entry['date'], recommendations=[
        dict(sport=item['sport'], markets=item['markets'])
        for item in entry['recommendations']]) for entry in editions]


def sports_statuses(day):
    from morning_design_queue import list_jobs
    return {job['id']: job['label'] for job in list_jobs(day, display_only=True)}


def _on_home(st, scope):
    return (st.session_state.get('current_page', 'Dashboard') == 'Dashboard'
            and st.session_state.get('sports_cave_authenticated', True) is not False
            and user_scope(st.session_state.get('sports_cave_current_user') or {}) == scope)


def _statuses(scope, today, day):
    return SNAPSHOTS.read((scope, str(today), day, 'Sports Updates'),
                          lambda: sports_statuses(day))['value']


def _sports_snapshot(scope, today):
    def load():
        value = sports_data(today)
        if value['saved']:
            _statuses(scope, today, value['saved']['date'])
        return value
    return SNAPSHOTS.read((scope, str(today), 'Sports Updates'), load)


def prefetch(user, today, local_now, weekly_loader):
    # Use exactly the same keys as the visible panels. Snapshot slots reject
    # excess work immediately, including during navigation and repeat visits.
    user = deepcopy(user)
    scope = user_scope(user)
    SNAPSHOTS.read((scope, str(local_now.date()), "This Week's Work"),
                   lambda: _weekly_data(user, local_now, weekly_loader))
    reporting = os_accounts.can_access_reporting(user)
    if os_accounts.is_reporting_owner(user):
        key = (scope, str(today), 'Sports Updates')
        _sports_snapshot(scope, today)
        SPORTS_ARCHIVE.read(key, lambda: sports_history(today))
        if reporting:
            SPORTS_ADS.read(key, lambda: sports_ads(today))
    if reporting:
        SNAPSHOTS.read((scope, str(today), 'CRM Morning Brief'), lambda: meta_data(today))


def sports_panel(st, user, today):
    scope = user_scope(user)
    key = (scope, str(today), 'Sports Updates')
    # This panel contains only HTML and text. Keep it mounted between checks
    # so a cache hit cannot interrupt an open brief or reset the calendar.
    slot = st.empty()
    previous = None
    pending = []
    reporting = os_accounts.can_access_reporting(user)

    def content():
        nonlocal previous
        pending.clear()
        if not _on_home(st, scope):
            return
        result = _sports_snapshot(scope, today)
        history = SPORTS_ARCHIVE.read(key, lambda: sports_history(today))['value']
        ads = SPORTS_ADS.read(key, lambda: sports_ads(today))['value'] if reporting else []
        value = result['value']
        if value is None:
            if result['state'] == 'loading':
                pending.append((SNAPSHOTS, key))
            message = ('Sports Updates · temporarily unavailable. Retrying automatically…'
                       if result['state'] == 'unavailable' else 'Sports Updates · loading…')
            if previous != message:
                slot.caption(message)
                previous = message
            return

        saved = value['saved']
        day = saved['date'] if saved else None
        statuses = _statuses(scope, today, day) if day else {}
        if statuses is None:
            pending.append((SNAPSHOTS, (scope, str(today), day, 'Sports Updates')))
        if ads is None:
            pending.append((SPORTS_ADS, key))
        if history is None:
            pending.append((SPORTS_ARCHIVE, key))
        snapshot = dict(saved=saved, ad_picks=ads or [], statuses=statuses, editions=history or [])
        if not _on_home(st, scope):
            return
        if result['state'] == 'stale':
            stamp = datetime.fromtimestamp(result['checked_at'], ZoneInfo('Australia/Sydney')).strftime('%H:%M')
            st.caption(f'Showing saved information checked at {stamp} Sydney · refreshing')
        if previous == snapshot:
            return
        from home_sports_morning_brief import render
        with slot.container():
            render(st, user, today, snapshot=snapshot)
        previous = snapshot

    st.fragment(run_every=1)(content)()

    def finish_first_read():
        # All panels are now in flight. Reuse the active reads and the same
        # placeholder rather than waiting for the first periodic fragment tick.
        # Never wait on refreshes of already visible data.
        deadline = monotonic() + .35
        # The main brief can unlock a second batch of optional reads.
        for _ in range(2):
            if not pending or not _on_home(st, scope):
                return
            awaiting_brief = pending[0] == (SNAPSHOTS, key)
            for cache, pending_key in pending:
                remaining = deadline - monotonic()
                if remaining <= 0 or not _on_home(st, scope):
                    break
                cache.wait(pending_key, remaining)
            content()
            if not awaiting_brief or monotonic() >= deadline:
                return

    return finish_first_read if pending else None


# Only the bounded Home workers submit these independent saved reads.
_META_READS = ThreadPoolExecutor(max_workers=2, thread_name_prefix='home-saved')


def _optional(read, fallback):
    try:
        return read()
    except Exception:
        return fallback


def meta_data(today):
    from datetime import timedelta
    import home_meta_morning_brief as brief
    import home_crm_reporting as crm
    import home_seo_report

    day = today - timedelta(days=1)
    saved = brief.get_app_setting(brief.SETTING_KEY, ensure_schema_first=False, pooled=True)
    refresh = _META_READS.submit(_optional, lambda: brief.home_design_refresh.render_html(today), '')
    seo = _META_READS.submit(_optional, home_seo_report.latest, {})
    cached_crm = _optional(lambda: dict(state='saved', data=crm.saved(day, day)), None)
    return dict(saved=saved, refresh=refresh.result(), crm=cached_crm, seo=seo.result())


def panel(st, user, today, name, loader, renderer):
    key = (user_scope(user), str(today), name)
    scope = user_scope(user)
    def current():
        # Session-state access also yields to pending navigation/stop requests.
        return _on_home(st, scope)

    @st.fragment(run_every=30, parallel=True)
    def content():
        if not current():
            return
        # A separate status slot keeps loaded content at a stable position.
        # All widgets render once, directly in their owning fragment.
        status = st.empty()
        result = SNAPSHOTS.read(key, loader)
        if result['value'] is None and result['state'] == 'loading':
            status.caption(name + ' · loading saved information…')
            deadline = monotonic() + 8
            while result['value'] is None and result['state'] == 'loading' and monotonic() < deadline:
                SNAPSHOTS.wait(key, .05)
                if not current():
                    return
                result = SNAPSHOTS.read(key, loader)
        if not current():
            return
        value = result['value']
        if value is None:
            status.caption(name + (' · temporarily unavailable; retry below' if result['state'] == 'unavailable'
                                   else ' · loading saved information…'))
            if result['state'] == 'unavailable' and st.button('Retry ' + name, key='home-panel-retry-' + name):
                SNAPSHOTS.invalidate(key)
                st.rerun(scope='fragment')
            return
        status.empty()
        if result['state'] == 'stale':
            stamp = datetime.fromtimestamp(result['checked_at'], ZoneInfo('Australia/Sydney')).strftime('%H:%M')
            st.caption(f'Showing saved information checked at {stamp} Sydney · refreshing')
        renderer(value)
    content()


def render_briefs(st, user, today):
    user = deepcopy(user)
    owner = os_accounts.is_reporting_owner(user)
    reporting = os_accounts.can_access_reporting(user)
    def sports():
        if owner:
            return sports_panel(st, user, today)
    if reporting:
        left, right = st.columns([3, 2], gap='medium')
        with left:
            finish = sports()
        with right, st.container(key='home-meta-brief'):
            def show(value):
                from home_meta_morning_brief import render
                render(st, user, today, snapshot=value)
            panel(st, user, today, 'CRM Morning Brief', lambda: meta_data(today), show)
        return finish
    return sports()


def _weekly_data(user, local_now, loader):
    value = loader(user, datetime.now(local_now.tzinfo))
    value['completed_work_total'] = len(value.get('completed_work', []))
    value['completed_work'] = value.get('completed_work', [])[:100]
    return value


def render_weekly(st, user, local_now, loader, renderer):
    user = deepcopy(user)
    panel(st, user, local_now.date(), "This Week's Work",
          lambda: _weekly_data(user, local_now, loader),
          lambda value: renderer(user, local_now, snapshot=value))
