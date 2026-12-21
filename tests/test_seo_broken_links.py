"""Synthetic storefront graph, Shopify pagination, saved report and Streamlit checks."""
import json
from unittest.mock import Mock

import pytest
import requests
from streamlit.testing.v1 import AppTest

import seo_broken_links as links
import seo_broken_links_ui as ui
import seo_companion_audit as audit
from seo_technical_audit import CrawlResponse
from tests.test_seo_companion import Crawler, ORIGIN, job, pages


def fixture():
    data = pages()
    data[ORIGIN + '/sitemap.xml'] = (200, '''<sitemapindex>
        <sitemap><loc>/sitemap_products_1.xml</loc></sitemap>
        <sitemap><loc>/en-gb/sitemap_blogs_1.xml</loc></sitemap>
        <sitemap><loc>/unreadable.xml</loc></sitemap></sitemapindex>''')
    data[ORIGIN + '/sitemap_products_1.xml'] = (200, '''<urlset xmlns:xhtml="urn:xhtml">
        <url><loc>/products/live</loc><xhtml:link rel="alternate" href="/en-gb/products/live"/></url>
        <url><loc>/products/dead</loc></url></urlset>''')
    data[ORIGIN + '/en-gb/sitemap_blogs_1.xml'] = (200, '<urlset><url><loc>/en-gb/blogs/news/post</loc></url></urlset>')
    data[ORIGIN + '/products/live'] = (200, '''<a href="/products/dead?utm_medium=web">dead</a>
        <a href="/products/dead#x">dead</a><a href="/slow">slow</a>
        <a href="/en-gb/account">avoid</a><a href="/blocked">blocked</a>''')
    data[ORIGIN + '/en-gb/products/live'] = (200, '<nav><a href="/products/dead">dead</a></nav>')
    data[ORIGIN + '/en-gb/blogs/news/post'] = (200, '<a href="../../pages/editorial">More</a>')
    data[ORIGIN + '/en-gb/pages/editorial'] = (200, '<a href="/products/dead">dead</a>')
    data[ORIGIN + '/products/dead'] = (410, '')
    data[ORIGIN + '/blocked'] = (403, '')
    data[ORIGIN + '/saved-live'] = (200, '')
    edges = {'/old': '/via', '/via': '/products/dead', '/cycle': '/again', '/again': '/cycle',
             '/external': 'https://other.test/page', '/no-location': '', '/allowed': '/products/live',
             '/slow-chain': '/slow', '/excluded': '/pages/private'}

    class Graph(Crawler):
        def fetch_step(self, url):
            path = url.removeprefix(ORIGIN)
            if path == '/slow':
                raise requests.Timeout()
            if path in edges:
                self.visited.append(url)
                return CrawlResponse(301, {'Location': edges[path]}, '', url)
            return super().fetch_step(url)

    report = links.LinkReport()
    report.redirects([{'path': path, 'target': target} for path, target in edges.items()]
                     + [{'path': '/saved-live', 'target': '/products/dead'}])
    crawler = Graph(data)
    return report, crawler


def run(**kwargs):
    report, crawler = fixture()
    audit.audit({**job(), 'targets': []}, crawler=crawler, report=report, **kwargs)
    return report.snapshot(), crawler


def test_sitemap_graph_collects_all_sources_even_after_target_was_seen():
    report, crawler = run()
    rows = {r['url']: r for r in report['rows']}
    url = ORIGIN + '/products/dead'
    assert len(rows) == len(report['rows'])
    assert crawler.visited.count(url) == 1
    assert rows[url]['kind'] == 'missing' and rows[url]['status'] == 410
    assert {ORIGIN + path for path in ['/products/live', '/en-gb/products/live', '/en-gb/pages/editorial',
                                        '/sitemap_products_1.xml']} <= set(rows[url]['sources'])
    assert not any('/account' in v or 'other.test' in v or '/private' in v for v in crawler.visited)
    assert report['maps'] == 3 and any('unreadable' in gap for gap in report['gaps'])
    assert report['pages'] > 0 and report['finished']
    json.dumps(report)


def test_redirects_resolved_by_destination_and_uncertain_results_separate():
    snapshot, _ = run()
    rows = {r['url'].removeprefix(ORIGIN): r for r in snapshot['rows']}
    for path in ('/old', '/via', '/saved-live'):
        assert rows[path]['kind'] == 'redirect' and rows[path]['status'] == 410
        assert rows[path]['final'] == ORIGIN + '/products/dead'
        assert 'Shopify redirect' in rows[path]['sources']
    for path in ('/cycle', '/again', '/no-location'):
        assert rows[path]['kind'] == 'redirect'
    for path in ('/slow', '/blocked', '/external', '/slow-chain', '/excluded'):
        assert rows[path]['kind'] == 'unknown'
    assert rows['/slow-chain']['reason'] == 'Timeout'
    assert rows['/blocked']['status'] == 403
    assert '/allowed' not in rows and '/products/live' not in rows


def test_budget_and_api_failure_report_gaps_not_false_success(monkeypatch):
    snapshot, _ = run(max_pages=1)
    assert snapshot['pages'] == 1 and any('unchecked' in gap for gap in snapshot['gaps'])
    graph = links.LinkReport()
    graph.redirects([{'path': '/apps/private', 'target': '/products/dead'}, {'path': '/a', 'target': '/a'}])
    assert ORIGIN + '/products/dead' in graph.sources
    graph.record(ORIGIN + '/a', 200)
    assert graph.snapshot()['rows'][0]['reason'] == 'Saved loop'
    request = Mock(side_effect=RuntimeError('secret'))
    monkeypatch.setattr('shopify_sync.graphql_request', request)
    other = links.LinkReport()
    other.redirects(links.saved_redirects())
    other.fallback(graph.inventory())
    assert not other.inventory_complete and other.saved == graph.saved
    assert len(other.gaps) == 2 and 'secret' not in json.dumps(other.snapshot())


def test_read_only_shopify_pagination(monkeypatch):
    def fetch(query, variables):
        assert 'mutation' not in query and 'urlRedirects' in query
        more = not variables['after']
        return {'urlRedirects': {'nodes': [{'path': '/one' if more else '/two', 'target': '/'}],
                                 'pageInfo': {'hasNextPage': more, 'endCursor': 'second'}}}, 'version'
    monkeypatch.setattr('shopify_sync.graphql_request', fetch)
    assert [r['path'] for r in links.saved_redirects()] == ['/one', '/two']


def test_public_requests_use_one_session_throttle_retry_and_robots():
    session = Mock(headers={})
    session.request.side_effect = [Mock(status_code=429, headers={'Retry-After': '18'}),
                                   Mock(status_code=200, headers={}, iter_content=lambda size: [b'<p>OK</p>'])]
    sleeper = Mock()
    client = audit.PublicCrawler(session, request_interval_seconds=0, sleeper=sleeper, max_attempts=1)
    client.robots = audit.Robots(['User-agent: *', 'Disallow: /pages/no'])
    with pytest.raises(ValueError):
        client.fetch_step(ORIGIN + '/pages/no')
    assert client.fetch_step(ORIGIN + '/').text == '<p>OK</p>'
    sleeper.assert_called_once_with(18)
    assert session.request.call_count == 2
    for call in session.request.call_args_list:
        assert call.args[0] == 'GET' and not call.kwargs['allow_redirects']


def test_submenu_saved_only_grouped_and_filterable(monkeypatch):
    report, _ = run()
    monkeypatch.setattr(ui, 'local_mode', lambda: False)
    monkeypatch.setattr(ui, 'read_report', lambda: report)
    network = Mock(side_effect=AssertionError('UI requested network'))
    monkeypatch.setattr(requests.Session, 'request', network)
    app = AppTest.from_string('''
import seo_phase1_ui as ui
import seo_navigation as nav
ui.render({'role': 'admin', 'id': 'fixture'}, nav.SEO_BROKEN_LINKS_ROUTE)
''').run()
    assert not app.exception
    html = next(h.proto.body for h in app.html if 'Broken URL' in h.proto.body)
    assert all(label in html for label in ('HTTP status', 'Where it was found', 'Final destination', 'Last checked'))
    assert '<details>' in html and '/en-gb/pages/editorial' in html and 'Timeout' not in html
    app.radio[0].set_value('Unverified').run()
    assert any('Timeout' in h.proto.body for h in app.html)
    app.text_input[0].set_value('no-such-source').run()
    assert app.info and not app.exception and not network.called


def test_submenu_reads_only_its_saved_key(monkeypatch):
    getter = Mock(return_value={'rows': []})
    monkeypatch.setattr('supabase_backend.get_app_setting', getter)
    assert links.read_report() == {'rows': []}
    getter.assert_called_once_with(links.REPORT_KEY, default={}, ensure_schema_first=False, pooled=True)


def test_complete_source_list_and_escaped_display():
    report = links.LinkReport()
    for i in range(550):
        report.discover('/gone?utm_campaign=summer#item', ORIGIN + f'/pages/{i}')
    report.record(ORIGIN + '/gone', 404)
    rows = report.snapshot()['rows']
    assert len(rows) == 1 and len(rows[0]['sources']) == 550
    assert '550 linking pages' in ui.table(rows)
    assert '<script>' not in ui.link(ORIGIN + '/<script>')


def test_lease_change_cannot_replace_saved_report(monkeypatch):
    from contextlib import nullcontext
    import seo_companion
    cur = Mock()
    cur.fetchone.return_value = {'value': {'lease': 'newer'}}
    conn = Mock()
    conn.cursor.return_value = nullcontext(cur)
    monkeypatch.setattr(seo_companion, 'connect', lambda: nullcontext(conn))
    with pytest.raises(InterruptedError):
        seo_companion._checkpoint({'id': 'today', 'lease': 'old'}, result={}, report=links.LinkReport())
    assert cur.execute.call_count == 1 and 'SELECT' in cur.execute.call_args.args[0]


def test_saved_report_round_trip_reuses_repeated_sources(monkeypatch):
    snapshot, _ = run()
    packed = links.pack_report(snapshot)
    assert len(packed['source_urls']) == len(set(packed['source_urls']))
    assert all(isinstance(i, int) for row in packed['rows'] for i in row['sources'])
    monkeypatch.setattr('supabase_backend.get_app_setting', lambda *a, **kw: json.loads(json.dumps(packed)))
    assert links.read_report() == snapshot


def test_challenge_defers_siblings_but_retries_after_other_work():
    data = pages()
    report = links.LinkReport()
    for path in ('/collections', '/collections/v8-supercars-wall-art', '/en-gb/collections/b', '/collections/c'):
        report.discover(path, 'Storefront')
        data[ORIGIN + path] = (200, '')
    crawler = Crawler(data)
    fetch = crawler.fetch_step
    def challenge_once(url):
        if url == ORIGIN + '/collections' and url not in crawler.visited:
            crawler.visited.append(url)
            return CrawlResponse(429, {'cf-mitigated': 'challenge'}, '', url)
        return fetch(url)
    crawler.fetch_step = challenge_once
    audit.audit({**job(), 'targets': []}, crawler=crawler, report=report,
                clock=lambda: 200 if ORIGIN + '/pages/editorial' in crawler.visited else 0)
    assert crawler.visited.count(ORIGIN + '/collections') == 2
    assert crawler.visited.index(ORIGIN + '/collections/c') > crawler.visited.index(ORIGIN + '/pages/editorial')
    assert not any('/collections' in row['url'] for row in report.snapshot()['rows'])


def test_sitemap_locales_are_not_starved_by_navigation():
    report, crawler = fixture()
    audit.audit({**job(), 'targets': []}, crawler=crawler, report=report)
    assert crawler.visited.index(ORIGIN + '/en-gb/products/live') < crawler.visited.index(ORIGIN + '/blocked')


def test_long_retry_after_halts_without_misclassifying():
    report, crawler = fixture()
    crawler.fetch_step = Mock(return_value=CrawlResponse(429, {'Retry-After': '600'}, '', ORIGIN + '/'))
    audit.audit({**job(), 'targets': []}, crawler=crawler, report=report)
    crawler.fetch_step.assert_called_once()
    assert report.snapshot()['rows'][0]['kind'] == 'unknown'
    assert any('extended pause' in gap for gap in report.gaps)


def test_crawler_auth_is_pinned_and_never_saved(monkeypatch):
    auth = {'Signature': 'test-only', 'Signature-Input': 'test;expires=4102444800'}
    monkeypatch.setenv('SEO_CRAWLER_AUTH', json.dumps(auth))
    session = Mock(headers={})
    session.request.return_value = Mock(status_code=301, headers={'Location': 'https://example.org/'})
    client = audit.PublicCrawler(session)
    report = links.LinkReport()
    url = report.discover('/abc', 'test')
    assert not report.response(url, client.fetch_step(url))
    assert session.request.call_args.kwargs['headers'] == {**auth, 'Signature-Agent': '"https://shopify.com"'}
    assert 'Signature' not in session.headers and 'test-only' not in json.dumps(report.snapshot())
    for path in ('https://example.org/', '/en-gb/checkout'):
        with pytest.raises(ValueError):
            client.fetch_step(path)
    assert session.request.call_count == 1
    for invalid in ('invalid', '{}', json.dumps({**auth, 'Signature-Input': 'test;expires=1'}),
                    json.dumps({**auth, 'Signature': 'test-only\r\nX: bad'})):
        monkeypatch.setenv('SEO_CRAWLER_AUTH', invalid)
        with pytest.raises(ValueError, match='crawler access'):
            audit.PublicCrawler(session)


def test_429_on_sitemap_and_product_respects_cooldown_without_technical_client_retry():
    session = Mock(headers={})
    limited = Mock(status_code=429, headers={'Retry-After': '60'})
    ok = Mock(status_code=200, headers={}, text='ok', url=ORIGIN + '/sitemap.xml', iter_content=lambda size: [b'ok'])
    session.request.side_effect = [limited, ok, limited, limited, ok]
    elapsed = [0]
    def sleep(seconds):
        elapsed[0] += seconds
    c = audit.PublicCrawler(session, clock=lambda: elapsed[0], sleeper=sleep)
    assert c.fetch_page(ORIGIN + '/sitemap.xml').status_code == 200
    assert c.fetch_step(ORIGIN + '/products/test').status_code == 200
    assert elapsed[0] >= 180 and c.stats['rate_limits'] == 3
    assert c.request_interval_seconds > 1
    assert c.stats['total_storefront_requests'] == 5


def test_previous_unknowns_checked_once_and_blocked_pages_stay_visible():
    data = pages()
    data[ORIGIN + '/products/previous'] = (200, '<a href="/pages/new">New</a>')
    crawler = Crawler(data)
    report = links.LinkReport()
    base = crawler.fetch_step
    def blocked(url):
        if url.endswith('/collections'):
            return CrawlResponse(200, {'Cf-Mitigated': 'challenge'}, 'verify', url)
        return base(url)
    crawler.fetch_step = blocked
    audit.audit({**job(), 'targets': [], 'recheck': ['/products/previous'] * 2 + ['/checkout']},
                crawler=crawler, report=report)
    rows = {row['url']: row for row in report.snapshot()['rows']}
    assert crawler.visited.count(ORIGIN + '/products/previous') == 1
    assert rows[ORIGIN + '/pages/new']['status'] == 404
    assert rows[ORIGIN + '/collections']['kind'] == 'unknown'
    assert rows[ORIGIN + '/collections/v8-supercars-wall-art']['status'] is None
    assert ORIGIN + '/checkout' not in crawler.visited


def test_transient_failures_resume_in_same_queue_and_discover_new_links():
    data = pages()
    client = Crawler(data)
    fetch = client.fetch_step
    pending = {ORIGIN + '/collections', ORIGIN + '/pages/editorial'}
    def transient(url):
        if url in pending:
            pending.remove(url)
            if url.endswith('editorial'):
                raise requests.Timeout
            return CrawlResponse(503, {}, '', url)
        return fetch(url)
    client.fetch_step = transient
    report = links.LinkReport()
    audit.audit({**job(), 'targets': []}, crawler=client, report=report)
    assert report.checks[ORIGIN + '/collections'][0] == 200
    assert report.checks[ORIGIN + '/pages/editorial'][0] == 200
    assert not pending


def test_collection_product_paths_beyond_old_limit_remain_distinct_and_bounded():
    report = links.LinkReport()
    for i in range(audit.REPORT_URL_LIMIT):
        url = report.discover(f'/collections/c{i // 500}/products/item-{i % 500}', 'Collection')
        assert url
        report.record(url, 404 if i == 3501 else 200)
    assert not report.discover('/products/extra', 'Overflow')
    result = report.snapshot()
    assert result['pages'] == audit.REPORT_URL_LIMIT
    assert [r['url'] for r in result['rows']] == [ORIGIN + '/collections/c7/products/item-1']
    assert any('Discovery limit' in gap for gap in result['gaps'])


def test_restart_reuses_parsed_html_and_keeps_edges_but_rechecks_redirects():
    report, crawler = fixture()
    result = audit.audit({**job(), 'targets': []}, crawler=crawler, report=report)
    saved = json.loads(json.dumps(report.checkpoint(result['links'])))
    restored, fresh = fixture()
    restored.resume(saved)
    resumed = audit.audit({**job(), 'targets': []}, crawler=fresh, report=restored)
    assert resumed['reused_pages'] > 0
    assert ORIGIN + '/products/live' not in fresh.visited
    assert ORIGIN + '/old' in fresh.visited and ORIGIN + '/products/dead' in fresh.visited
    assert ORIGIN + '/products/live' in restored.sources[ORIGIN + '/products/dead']
    assert {r['url'] for r in restored.snapshot()['rows']} == {r['url'] for r in report.snapshot()['rows']}
    saved['started'] = '2000-01-01T00:00:00+00:00'
    expired = links.LinkReport()
    expired.resume(saved)
    assert not expired.checks


def test_resume_checkpoint_preserves_pending_navigation():
    report = links.LinkReport()
    data = pages()
    for i in range(210):
        url = report.discover('/products/' + str(i), 'test')
        data[url] = (200, '<a href="/products/later">more</a>')
    history = []
    audit.audit({**job(), 'targets': []}, crawler=Crawler(data), report=report, max_pages=201,
                checkpoint=history.append)
    assert len(history) == 1
    other = links.LinkReport()
    other.resume(history[0])
    fresh = Crawler(data)
    audit.audit({**job(), 'targets': []}, crawler=fresh, report=other)
    assert ORIGIN + '/products/later' in fresh.visited
    assert len(other.sources[ORIGIN + '/products/later']) == 210
