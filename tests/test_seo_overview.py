"""Synthetic reports only. Exercise the same scoped GoogleReports path as the OS."""
from datetime import date, timedelta
import re
from unittest.mock import patch

import pytest

from google_direct_reporting import GoogleReports
import seo_overview as overview
import seo_navigation as nav
import os_accounts

CRICKET = overview.COLLECTIONS['Cricket collection']


def test_daily_priority_is_scoped_to_a_market_and_page_and_never_filters_ga4():
    edition = {'opportunities': [
        {'url': CRICKET, 'market': 'US', 'query': 'cricket prints'},
        {'url': CRICKET + '/', 'market': 'AU', 'query': 'cricket posters'},
        {'url': CRICKET, 'market': 'AU', 'query': 'cricket gifts'},
    ]}
    priorities = overview.priority_queries(edition, 'Australia')
    assert priorities == {'Cricket collection': 'cricket posters'}
    assert not overview.priority_queries(edition, 'All markets')
    gsc, landing = overview.filters(CRICKET, 'Australia', priorities['Cricket collection'])
    assert gsc['extra_filters'][-1] == {'dimension': 'query', 'operator': 'equals', 'expression': 'cricket posters'}
    all_gsc, all_landing = overview.filters(CRICKET, 'Australia')
    assert len(all_gsc['extra_filters']) == 1
    assert landing == all_landing


def test_collection_filters_allow_locales_and_parameters_only_on_the_selected_page():
    gsc, ga = overview.filters(CRICKET, 'Australia')
    assert gsc['market'] == 'Australia'
    assert ('countryId', 'EXACT', 'AU') in ga
    field, match, path = ga[-1]
    assert (field, match) == ('landingPagePlusQueryString', 'FULL_REGEXP')
    for suffix in ['/collections/cricket', '/collections/cricket/?a=b', '/en-au/collections/cricket?x=1']:
        assert re.fullmatch(path, suffix)
        assert re.match(gsc['extra_filters'][0]['expression'], 'https://www.sportscaveshop.com' + suffix)
    for suffix in ['/collections/cricket-shirts', '/collections/cricket/products/bat']:
        assert not re.fullmatch(path, suffix)
        assert not re.match(gsc['extra_filters'][0]['expression'], 'https://sportscaveshop.com' + suffix)
    assert overview.filters('', 'All markets')[1] == ()


class Reports(GoogleReports):
    def __init__(self, broken):
        super().__init__(connection_store=object())
        self.broken = broken
        self.calls = []

    def _read_connection(self):
        return dict(gsc_site_url='sc-domain:fixture.test', ga4_property_id='fixture', ga4_property_currency='USD')

    def gsc(self, start, end, dimensions, filters):
        self.calls.append(('search', start, end, dimensions))
        if self.broken == 'search':
            raise RuntimeError('Synthetic failure')
        return [dict(date=str(start), clicks=2, impressions=10),
                dict(date=str(end), clicks=0, impressions=100)]

    def ga4(self, prop, contract, start, end, *, filters):
        self.calls.append(('ga4', start, end, contract.dimensions))
        if self.broken == 'ga4':
            raise RuntimeError('Synthetic failure')
        return {'currency': 'AUD', 'rows': [{'metrics': {
            'sessions': '15', 'ecommercePurchases': '1', 'purchaseRevenue': '213.60'}}]}


@pytest.mark.parametrize('broken', ['', 'search', 'ga4'])
def test_bounded_comparison_and_partial_failure(broken):
    reports = Reports(broken)
    with patch('streamlit.session_state', {}), patch('streamlit.warning') as warning:
        data = overview.snapshot(reports, CRICKET, 'Australia', 28)
    assert warning.call_count == int(bool(broken))
    start, end = date.fromisoformat(data['start']), date.fromisoformat(data['end'])
    assert sorted(reports.calls) == [('ga4', start, end, ()), ('search', start-timedelta(days=28), end, ('date',))]
    assert overview.formatted(data, 'clicks') == ('—' if broken == 'search' else '0')
    assert overview.formatted(data, 'purchaseRevenue') == ('—' if broken == 'ga4' else 'A$213.60')
    if broken != 'search':
        assert sum(data['previous']) == 2 and data['impressions'] == 100
        assert 'data:image/svg+xml' in overview.trend(data)


def test_new_routes_have_independent_keys_and_inherit_only_seo_access():
    for route in (*nav.SEO_MENU_ROUTES, nav.SEO_CRAWL_ROUTE):
        key = os_accounts.page_key_for_route(route)
        assert os_accounts.PAGE_BY_KEY[key]['route'] == route
        assert os_accounts.can_access_page({'role': 'worker', 'page_permissions': ['seo']}, route)
        assert not os_accounts.can_access_page({'role': 'worker', 'page_permissions': ['analytics']}, route)
