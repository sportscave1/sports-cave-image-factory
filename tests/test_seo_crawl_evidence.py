"""Local-only regressions for pagination, complete evidence, restarts and coverage."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from streamlit.testing.v1 import AppTest

import seo_broken_links as links
import seo_companion as jobs
import seo_companion_audit as audit
import seo_link_evidence as evidence
from tests.test_seo_companion import Crawler, ORIGIN, TARGET, job, pages, storage, read, OWNER
from tests.test_auto_editions_jobs import database  # noqa: F401


def storefront(n):
    data = pages()
    data[ORIGIN + '/'] = (200, '')
    data[ORIGIN + '/collections/v8-supercars-wall-art'] = (200, '')
    data[ORIGIN + '/sitemap_pages_1.xml'] = (200, '<urlset>' + ''.join(
        f'<url><loc>{ORIGIN}/pages/page-{i}</loc></url>' for i in range(n)) + '</urlset>')
    for i in range(n):
        data[ORIGIN + '/pages/page-' + str(i)] = (200, f'<a href="{TARGET}">Cricket 🏏</a>' * 2
                                                 + f'<a href="{TARGET}#buy">Offer</a>')
    return data


def test_store_scale_complete_even_with_a_missing_page_and_broken_redirect():
    data = storefront(4311)
    report = links.LinkReport()
    report.redirects([{'path': '/old', 'target': TARGET}])

    class Fixture(Crawler):
        def fetch_step(self, url):
            if url == ORIGIN + '/old':
                return audit.CrawlResponse(301, {'Location': TARGET}, '', url)
            return super().fetch_step(url)

    result = audit.audit(job(), crawler=Fixture(data), report=report)
    assert result['coverage_complete'] and result['remaining_sources'] == 0
    assert len(result['pages']) == len(report.checks) == 4316
    assert result['missing_pages'] == result['broken_redirects'] == 1
    assert result['redirect_inventory_complete']
    assert len(result['links']) == 8622
    assert '8622 matching' in result['proposals'][-1]['before']
    packed = json.loads(json.dumps(evidence.pack(result)))
    assert evidence.expand(packed) == result
    assert evidence.page(packed, 34)[-1] == result['links'][-1]
    assert len(json.dumps(packed)) < len(json.dumps(result)) / 2
    packed['link_blocks_v1'].pop()
    with pytest.raises(ValueError):
        evidence.expand(packed)


def test_resume_keeps_every_link_and_rechecks_uncertain_responses():
    data = storefront(590)
    first = links.LinkReport()
    first.redirects([])
    checkpoints = []
    audit.audit(job(), crawler=Crawler(data), report=first, max_pages=410, checkpoint=checkpoints.append)
    state = json.loads(json.dumps(checkpoints[-1]))
    assert evidence.count(state) > 500
    legacy = links.LinkReport()
    legacy.resume({**evidence.expand(state), 'links': evidence.expand(state)['links'][:500]})
    assert not legacy.parsed
    second = links.LinkReport()
    second.redirects([])
    second.resume(state)
    result = audit.audit(job(), crawler=Crawler(data), report=second)
    assert result['coverage_complete'] and result['reused_pages'] == 400
    assert len(result['links']) == 1180
    assert len({(r['source_url'], r['anchor']) for r in result['links']}) == 1180


def test_denial_and_partial_inventory_do_not_overwrite_newer_paths(monkeypatch):
    prior = links.LinkReport()
    prior.redirects([{'path': '/old', 'target': '/stale'}, {'path': '/extra', 'target': '/more'}])
    first = {'nodes': [{'path': '/old', 'target': '/new'}], 'pageInfo': {'hasNextPage': True, 'endCursor': 'next'}}
    request = Mock(side_effect=[({'urlRedirects': first}, 'version'), RuntimeError('ACCESS_DENIED secret')])
    monkeypatch.setattr('shopify_sync.graphql_request', request)
    report = links.LinkReport()
    report.redirects(links.saved_redirects())
    report.fallback(prior.inventory())
    assert not report.inventory_complete and request.call_count == 2
    assert report.saved == {ORIGIN + '/old': ORIGIN + '/new', ORIGIN + '/extra': ORIGIN + '/more'}
    assert 'read_online_store_navigation' in str(report.gaps) and 'secret' not in str(report.gaps)
    config = Path('shopify_customer_account/shopify.app.toml').read_text(encoding='utf-8')
    assert 'read_online_store_navigation' in config and 'write_online_store_navigation' not in config


@pytest.mark.parametrize('more,cursor', [(None, None), (True, 'loop')])
def test_bad_pagination_is_never_treated_as_complete(more, cursor, monkeypatch):
    page = {'nodes': [{'path': '/old', 'target': '/new'}], 'pageInfo': {'hasNextPage': more, 'endCursor': cursor}}
    request = Mock(return_value=({'urlRedirects': page}, 'version'))
    monkeypatch.setattr('shopify_sync.graphql_request', request)
    report = links.LinkReport()
    report.redirects(links.saved_redirects())
    assert report.gaps and not report.inventory_complete and request.call_count <= 2


def test_unverified_page_still_reports_partial_and_connection_failure_is_retried():
    crawler = Crawler(storefront(1))
    original = crawler.fetch_step
    failed = []
    def fetch(url):
        if url.endswith('/page-0'):
            failed.append(url)
            raise requests.ConnectionError()
        return original(url)
    crawler.fetch_step = fetch
    report = links.LinkReport()
    report.redirects([])
    result = audit.audit(job(), crawler=crawler, report=report)
    assert len(failed) == 2 and not result['coverage_complete']
    assert any('could not be verified' in g for g in result['gaps'])


def test_durable_evidence_review_and_ui_pagination(storage, monkeypatch):
    jobs.configure(OWNER, True)
    claimed = jobs.claim()
    report = links.LinkReport()
    report.redirects([])
    result = audit.audit(job(), crawler=Crawler(storefront(360)), report=report)
    jobs._checkpoint(claimed, result=result, report=report)
    stored = read(jobs.PREFIX + claimed['id'])['result']
    assert evidence.expand(stored)['links'] == result['links']
    jobs.review(OWNER, claimed['id'], '1', 'Changes requested', jobs.revision(stored))
    snapshot = jobs.snapshot()
    assert len(snapshot['reviews']) == 1
    monkeypatch.setattr(jobs, 'snapshot', lambda: snapshot)
    app = AppTest.from_string("import seo_companion_ui as ui; ui.results({'id':'owner','role':'admin','email':'owner@example.test','session_version':1})").run()
    assert not app.exception
    app.number_input[0].set_value(3).run()
    assert not app.exception
    table = next(frame.value for frame in app.dataframe if 'source_url' in frame.value.columns)
    assert len(table) == 220 and table.iloc[-1]['source_url'] == result['links'][-1]['source_url']
