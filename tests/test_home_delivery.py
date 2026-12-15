"""Offline checks for Home transport, rendering, and scoped prefetch."""
import asyncio
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from display_snapshot import Snapshots
import home_fast
from home_weekly_table import render_table


@pytest.mark.parametrize('encoding', [b'gzip', b'identity'])
def test_encoded_response_starts_before_body(encoding):
    from streamlit.web.server.starlette.starlette_gzip_middleware import SelectiveGZipMiddleware
    messages = []

    async def send(message):
        messages.append(message)

    async def app(scope, receive, send):
        await send(dict(type='http.response.start', status=200,
                        headers=[(b'content-encoding', b'br')]))
        await send(dict(type='http.response.body', body=b'encoded'))

    scope = dict(type='http', method='GET', path='/fixture', headers=[(b'accept-encoding', encoding)])
    asyncio.run(SelectiveGZipMiddleware(app)(scope, None, send))
    assert [m['type'] for m in messages] == ['http.response.start', 'http.response.body']
    assert messages[1]['body'] == b'encoded'


def test_weekly_table_escapes_text_and_keeps_grid_available():
    st = Mock()
    rows = [{'Staff': '<img src=x>', 'Work': 'A & B'}]
    render_table(st, rows, interactive=False, key='home-completed-work-week', height=190)
    markup = st.html.call_args.args[0]
    assert '&lt;img src=x&gt;' in markup and 'A &amp; B' in markup
    assert '<img' not in markup
    st.dataframe.assert_not_called()
    render_table(st, rows, interactive=True, key='home-completed-work-week', height=190)
    assert st.dataframe.call_args.args[0] == rows


def test_worker_prefetch_only_reads_weekly_once(monkeypatch):
    cache = Snapshots(workers=1)
    monkeypatch.setattr(home_fast, 'SNAPSHOTS', cache)
    now = datetime(2026, 11, 18, tzinfo=timezone.utc)
    user = dict(id='worker', role='worker', page_permissions=['dashboard'])
    weekly = Mock(return_value={'completed_work': list(range(220))})
    key = (home_fast.user_scope(user), str(now.date()), "This Week's Work")
    try:
        home_fast.prefetch(user, now.date(), now, weekly)
        assert cache.wait(key, 2)
        home_fast.prefetch(user, now.date(), now, weekly)
        assert list(cache.rows) == [key]
        assert weekly.call_count == 1
        value = cache.read(key, weekly)['value']
        assert len(value['completed_work']) == 100 and value['completed_work_total'] == 220
    finally:
        cache.close()


def test_home_settings_use_bounded_read_pool_only_when_requested(monkeypatch):
    from unittest.mock import MagicMock
    import supabase_backend as db
    pooled = MagicMock()
    direct = MagicMock()
    for factory in (pooled, direct):
        cursor = factory.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = {'value': {'saved': True}}
    monkeypatch.setattr(db, 'read_connection', pooled)
    monkeypatch.setattr(db, 'connect', direct)
    assert db.get_app_setting('fixture', ensure_schema_first=False, pooled=True) == {'saved': True}
    pooled.assert_called_once()
    direct.assert_not_called()
    assert db.get_app_setting('fixture', ensure_schema_first=False) == {'saved': True}
    direct.assert_called_once()


@pytest.mark.parametrize('leave', [False, True])
def test_sports_first_pass_completes_without_timer_or_cross_route_render(monkeypatch, leave):
    from threading import Event
    import home_sports_morning_brief as brief

    user = {'id': 'fixture'}
    today = datetime(2026, 11, 18).date()
    release = Event()
    def load(day):
        assert release.wait(2)
        return {'saved': {'date': str(day)}}

    caches = [Snapshots(workers=2) for _ in range(3)]
    for name, cache in zip(('SNAPSHOTS', 'SPORTS_ARCHIVE', 'SPORTS_ADS'), caches):
        monkeypatch.setattr(home_fast, name, cache)
    monkeypatch.setattr(home_fast.os_accounts, 'can_access_reporting', lambda _: True)
    monkeypatch.setattr(home_fast, 'sports_data', load)
    monkeypatch.setattr(home_fast, 'sports_statuses', Mock(return_value={'a': 'Ready'}))
    monkeypatch.setattr(home_fast, 'sports_history', lambda day: [])
    monkeypatch.setattr(home_fast, 'sports_ads', Mock(return_value=[{'title': 'Test'}]))
    render = Mock()
    monkeypatch.setattr(brief, 'render', render)
    st = Mock(session_state={'sports_cave_current_user': user})
    st.fragment.return_value = lambda fn: fn
    wait = caches[0].wait
    def release_on_wait(key, timeout):
        render.assert_not_called()
        if leave:
            st.session_state['current_page'] = 'Orders'
        release.set()
        return wait(key, timeout)
    monkeypatch.setattr(caches[0], 'wait', release_on_wait)
    try:
        home_fast.sports_panel(st, user, today)
        if leave:
            render.assert_not_called()
        else:
            snapshot = render.call_args.kwargs['snapshot']
            assert snapshot['ad_picks'] == [{'title': 'Test'}]
            assert snapshot['statuses'] == {'a': 'Ready'}
            home_fast.sports_statuses.assert_called_once()
            home_fast.sports_ads.assert_called_once()
        st.rerun.assert_not_called()
    finally:
        release.set()
        for cache in caches:
            cache.close()
