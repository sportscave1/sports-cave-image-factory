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
