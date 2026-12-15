"""Home panels consume bounded display snapshots, independent of shell rendering."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo
from time import monotonic
from display_snapshot import Snapshots
from workspace_display_cache import user_scope
import os_accounts


# Separate from companion reads: saturated companion lanes cannot queue Home work.
SNAPSHOTS = Snapshots(workers=3, limit=32, byte_limit=32_000_000)


# Archive reads can be large and should never occupy the Home workers.
SPORTS_ADS = Snapshots(workers=1, limit=16, ttl=60)
SPORTS_ARCHIVE = Snapshots(workers=1, limit=16, ttl=300, retry=30)


def sports_data(today):
    import home_sports_morning_brief as brief
    saved = brief.get_app_setting(brief.SETTING_KEY, ensure_schema_first=False)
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


def sports_panel(st, user, today):
    scope = user_scope(user)
    key = (scope, str(today), 'Sports Updates')
    # This panel contains only HTML and text. Keep it mounted between checks
    # so a cache hit cannot interrupt an open brief or reset the calendar.
    slot = st.empty()
    previous = None

    @st.fragment(run_every=1)
    def content():
        nonlocal previous
        if not _on_home(st, scope):
            return
        result = SNAPSHOTS.read(key, lambda: sports_data(today))
        history = SPORTS_ARCHIVE.read(key, lambda: sports_history(today))['value']
        ads = SPORTS_ADS.read(key, lambda: sports_ads(today))['value'] if os_accounts.can_access_reporting(user) else []
        if previous is None and result['state'] == 'loading':
            SNAPSHOTS.wait(key, .05)
            if not _on_home(st, scope):
                return
            result = SNAPSHOTS.read(key, lambda: sports_data(today))
        value = result['value']
        if value is None:
            message = ('Sports Updates · temporarily unavailable. Retrying automatically…'
                       if result['state'] == 'unavailable' else 'Sports Updates · loading…')
            if previous != message:
                slot.caption(message)
                previous = message
            return

        saved = value['saved']
        day = saved['date'] if saved else None
        statuses = SNAPSHOTS.read((scope, str(today), day, 'Sports Updates'),
                                  lambda: sports_statuses(day))['value'] if day else {}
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

    content()


def meta_data(today):
    import home_meta_morning_brief as brief
    saved = brief.get_app_setting(brief.SETTING_KEY, ensure_schema_first=False)
    try:
        refresh = brief.home_design_refresh.render_html(today)
    except Exception:
        refresh = ''
    import home_crm_reporting as crm
    from datetime import timedelta
    day = today - timedelta(days=1)
    try:
        cached_crm = dict(state='saved', data=crm.saved(day, day))
    except Exception:
        cached_crm = None
    import home_seo_report
    try:
        seo_report = home_seo_report.latest()
    except Exception:
        seo_report = {}
    return dict(saved=saved, refresh=refresh, crm=cached_crm, seo=seo_report)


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
            if st.button('Retry ' + name, key='home-panel-retry-' + name):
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
            sports_panel(st, user, today)
    if reporting:
        left, right = st.columns([3, 2], gap='medium')
        with left:
            sports()
        with right, st.container(key='home-meta-brief'):
            def show(value):
                from home_meta_morning_brief import render
                render(st, user, today, snapshot=value)
            panel(st, user, today, 'CRM Morning Brief', lambda: meta_data(today), show)
    else:
        sports()


def render_weekly(st, user, local_now, loader, renderer):
    user = deepcopy(user)
    def load():
        value = loader(user, datetime.now(local_now.tzinfo))
        value['completed_work_total'] = len(value.get('completed_work', []))
        value['completed_work'] = value.get('completed_work', [])[:100]
        return value
    panel(st, user, local_now.date(), "This Week's Work",
          load, lambda value: renderer(user, local_now, snapshot=value))
