"""Offline refresh tests. All Google results are synthetic."""
from threading import Event
from unittest.mock import Mock

import pytest

import seo_fast as fast
from tests.test_auto_editions_jobs import database


SCOPE = ('/test', 'Australia', 28, 'search', 'property')
SAVED = dict(url='/test', market='Australia', days=28, query='search', identity='property',
             clicks=4, impressions=10, sessions=7, ecommercePurchases=1, purchaseRevenue=18,
             checked='2026-12-10T12:00:00+00:00', start='2026-11-10', end='2026-12-07')


def test_saved_display_precedes_google_and_simultaneous_reads_share_work():
    started, release = Event(), Event()
    write = Mock()

    def refresh():
        started.set()
        assert release.wait(5)
        return dict(SAVED, clicks=0, sessions=0, ecommercePurchases=0, purchaseRevenue=0)

    load = Mock(side_effect=refresh)
    cache = fast.Dashboard(read=lambda key: SAVED, write=write)
    try:
        assert cache.request(SCOPE, 'today', load)['pending']
        assert started.wait(3)
        for _ in range(5):
            response = cache.request(SCOPE, 'today', load)
            assert response['pending'] and response['data'] == SAVED
            response['data']['clicks'] = -1
    finally:
        release.set()
        cache.pool.shutdown()
    final = cache.request(SCOPE, 'today', load)
    assert not final['pending'] and final['data']['clicks'] == 0
    load.assert_called_once()
    write.assert_called_once()
    assert write.call_args.args[1] == final['data']


@pytest.mark.parametrize('change', [dict(identity='other'), dict(query='other'), dict(days=7),
                                    dict(url='other'), dict(market='United Kingdom'), dict(sessions=None)])
def test_never_display_another_selection_or_incomplete_saved_result(change):
    cache = fast.Dashboard(read=lambda key: dict(SAVED, **change), write=Mock())
    cache.request(SCOPE, 'today', Mock(side_effect=RuntimeError()))
    cache.pool.shutdown()
    result = cache.request(SCOPE, 'today', Mock())
    assert result['data'] is None and result['note'] and not result['pending']
    cache.write.assert_not_called()


def test_incomplete_refresh_keeps_last_complete_period_and_retries_on_date_change():
    cache = fast.Dashboard(read=lambda key: SAVED, write=Mock(), workers=1)
    cache.request(SCOPE, 'today', lambda: dict(SAVED, sessions=None, clicks=90, end='today'))
    cache.pool.submit(lambda: None).result(timeout=3)
    result = cache.request(SCOPE, 'today', Mock())
    assert result['data'] == SAVED and 'incomplete' in result['note']
    assert cache.request(SCOPE, 'tomorrow', lambda: dict(SAVED, clicks=8))['pending']
    cache.pool.shutdown()
    cache.write.assert_called_once()
    assert cache.request(SCOPE, 'tomorrow', Mock())['data']['clicks'] == 8


def test_refresh_uses_only_google_reports(monkeypatch):
    import seo_overview
    import seo_phase1
    audit, companion = Mock(), Mock()
    monkeypatch.setattr('seo_technical_audit.run_background_audit', audit)
    monkeypatch.setattr('seo_companion_audit.audit', companion)
    reports = Mock()
    reports.connection.return_value = {'ga4_property_id': '123', 'gsc_site_url': 'example'}
    reports.gsc.return_value = [{'date': str(seo_phase1.period()[1]), 'clicks': 1, 'impressions': 4}]
    reports.ga4.return_value = {'rows': [{'metrics': {'sessions': 2}}]}
    overview = seo_overview.read_google(reports, '', 'Australia', 28)
    assert (overview['clicks'], overview['sessions']) == (1, 2)
    audit.assert_not_called()
    companion.assert_not_called()


def test_storage_outage_does_not_block_live_results():
    failure = Mock(side_effect=RuntimeError())
    cache = fast.Dashboard(read=failure, write=failure)
    cache.request(SCOPE, 'today', lambda: SAVED.copy())
    cache.pool.shutdown()
    result = cache.request(SCOPE, 'today', Mock())
    assert result['data']['clicks'] == 4 and 'memory' in result['note']


def test_detail_filters_and_account_scopes_do_not_mix():
    state = {}
    key = ('GSC', 'AU', ('query',))
    reads = fast.ReportReads(state, 'first', 0)
    assert reads.fetch(key, lambda: [1]) is None
    reads.waiting[0].result(timeout=3)
    cached = fast.ReportReads(state, 'first', 1)
    assert cached.fetch(key, lambda: [2]) == [1]
    assert cached.fetch(('GSC', 'UK', ('query',)), lambda: [3]) is None
    assert fast.ReportReads(state, 'second', 1).fetch(key, lambda: [4]) is None
    cached.waiting[0].result(timeout=3)
    assert fast.ReportReads(state, 'first', 1).fetch(key, Mock()) == [2]


def test_saved_report_survives_restart_and_older_writes(database, monkeypatch):
    import google_seo
    import home_seo_report
    import seo_blog_ideas
    import supabase_backend as db
    jobs, cur = database
    monkeypatch.setattr(db, 'connect', jobs.connect)
    monkeypatch.setattr(db, '_run_read_operation', lambda name, read: (read(cur), {}))
    prefetch = Mock()
    monkeypatch.setattr(fast, 'dashboard', prefetch)
    cur.execute('CREATE TABLE app_settings(key text PRIMARY KEY, value jsonb, updated_at timestamptz)')
    cur.execute('''CREATE TABLE seo_google_connections(workspace_key text, connected_at timestamptz,
        updated_at timestamptz, disconnected_at timestamptz, gsc_site_url text, ga4_property_id text,
        ga4_property_currency text, encrypted_refresh_token text)''')
    cur.execute("INSERT INTO seo_google_connections VALUES (%s, now(), now(), NULL, 'test', '123', 'AUD', 'private')",
                (google_seo.GOOGLE_SEO_WORKSPACE_KEY,))
    fast._persist(home_seo_report.KEY, {'opportunities': []})
    fast._persist(seo_blog_ideas.KEY, {'current': {'ideas': []}})
    context = fast._load_index()
    assert context['edition'] == {'opportunities': []} and context['ideas'] == {'ideas': []}
    assert context['connection']['ga4_property_id'] == '123'
    assert 'encrypted_refresh_token' not in context['connection']
    prefetch.assert_called_once()
    assert prefetch.call_args.args[-3:] == ('Australia', 28, '')
    fast._persist('snapshot', SAVED)
    fast._persist('snapshot', dict(SAVED, checked='2026-11-02', clicks=8))
    assert fast._saved('snapshot') == SAVED


def test_archive_loads_headlines_without_full_reports(database, monkeypatch):
    import seo_daily_ui
    import supabase_backend as db
    jobs, cur = database
    monkeypatch.setattr(db, 'read_connection', jobs.connect)
    cur.execute('CREATE TABLE app_settings(key text PRIMARY KEY, value jsonb)')
    cur.execute("""INSERT INTO app_settings VALUES
        ('seo_daily_report:2026-12-01', '{"date":"2026-12-01","summary":"Saved","full":"large"}'),
        ('seo_daily_report:2026-12-02', '{"date":"2026-12-02","summary":"Latest"}'),
        ('other', '{}')""")
    rows = seo_daily_ui._archive_headings()
    assert [r['summary'] for r in rows] == ['Latest', 'Saved']
    assert rows[1] == dict(key='seo_daily_report:2026-12-01', day='2026-12-01', summary='Saved')


def test_project_reads_skip_migrations_and_use_read_pool():
    from unittest.mock import MagicMock
    import seo_blog_workflow
    backend = MagicMock()
    store = seo_blog_workflow.PostgresBlogProjectStore(backend)
    store.list_projects(owner_id='reader')
    store.list_shopify_targets()
    backend.connect.assert_not_called()
    assert backend.read_connection.call_count == 2
    cursor = backend.read_connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    assert 'owner_id=%s' in cursor.execute.call_args_list[0].args[0]
    assert all(call.args[0].strip().startswith('SELECT') for call in cursor.execute.call_args_list)
