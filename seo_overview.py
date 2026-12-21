"""Read-only overview. GoogleReports owns credentials, caching and rate limits."""
from datetime import timedelta
from base64 import b64encode
from html import escape
import math
import re
from urllib.parse import urlsplit

import streamlit as st

import seo_navigation as nav
import seo_phase1 as model
import seo_workspace as workspace

MARKETS = {'Australia': 'AU', 'United States': 'US', 'United Kingdom': 'UK', 'All markets': 'All'}
COLLECTIONS = {name + ' collection': url for _, name, url in workspace.INTERNAL_LINK_TARGETS
               if '/collections/' in url}
COLLECTIONS['All pages'] = ''
METRICS = (
    ('Google clicks', 'clicks', 'M5 3l15 11-7 1 4 6-3 2-4-7-5 4z'),
    ('Organic visits', 'sessions', 'M2 21h20M4 21V12h4v9m2 0V8h4v13m2 0V3h4v18'),
    ('Organic orders', 'ecommercePurchases', 'M2 3h3l3 14h12l2-10H6M10 21a1 1 0 1 1-2 0 1 1 0 1 1 2 0m10 0a1 1 0 1 1-2 0 1 1 0 1 1 2 0'),
    ('Organic revenue', 'purchaseRevenue', 'M13 12a5.5 2.5 0 1 1-11 0 5.5 2.5 0 1 1 11 0v8a5.5 2.5 0 0 1-11 0v-8m0 4a5.5 2.5 0 0 0 11 0M22 5a6 2.5 0 1 1-12 0 6 2.5 0 1 1 12 0v11q0 3-9 2M10 5v4m3 2q9 1 9-2m-9 6q9 1 9-2'),
)


def priority_queries(edition, market):
    """The first matching daily recommendation sets the search scope for each page."""
    queries = {}
    for row in edition.get('opportunities', []):
        if row['market'] == MARKETS[market]:
            queries.setdefault(urlsplit(row['url']).path.rstrip('/'), row['query'])
    return {page: queries[urlsplit(url).path] for page, url in COLLECTIONS.items()
            if url and urlsplit(url).path in queries}


def filters(url, market, query=''):
    search = {'market': market, 'search_type': 'web'}
    landing = model.filters_for_ga4(market, 'All devices')
    if url:
        # Include localised paths and query strings, exclude similarly named collections.
        path = r'(/[a-z]{2}(-[a-z]{2})?)?' + re.escape(urlsplit(url).path) + r'/?([?].*)?'
        search['extra_filters'] = [{'dimension': 'page', 'operator': 'includingRegex',
                                    'expression': r'^https://(www\.)?sportscaveshop\.com' + path + '$'}]
        if query:
            search['extra_filters'].append({'dimension': 'query', 'operator': 'equals', 'expression': query})
        landing += (('landingPagePlusQueryString', 'FULL_REGEXP', path),)
    return search, landing


def read_google(reports, url, market, days, query=''):
    """Compute a compact display result, with no Streamlit calls on worker threads."""
    from google_direct_reporting import GoogleReports
    from seo_phase1_ui import _OVERVIEW_READS

    start, end = model.period(days)
    prior = start - timedelta(days=days)
    data = dict(start=str(start), end=str(end), market=market, url=url, days=days, query=query)
    if reports is None:
        return data
    connection = reports.connection() or {}
    prop = connection.get('ga4_property_id')
    search, landing = filters(url, market, query)
    parallel = isinstance(reports, GoogleReports)
    if parallel:
        reports = reports.for_request(connection)
    requests = {}
    if connection.get('gsc_site_url'):
        requests['Search Console'] = lambda: reports.gsc(prior, end, ('date',), search)
    if prop:
        contract = model.ga4_contract('Google organic')
        requests['GA4'] = lambda: reports.ga4(prop, contract, start, end, filters=landing)
    # A single dated search result covers both periods. GA4 returns one totals row.
    if parallel:
        requests = {k: _OVERVIEW_READS.submit(fn).result for k, fn in requests.items()}
    results = {}
    for source, fn in requests.items():
        try:
            results[source] = fn()
        except Exception:
            data.setdefault('errors', []).append(source)
    rows = results.get('Search Console') or []
    for label, first in [('current', start), ('previous', prior)]:
        dates = [str(first + timedelta(days=i)) for i in range(days)]
        by_date = {r['date']: r for r in rows if dates[0] <= r['date'] <= dates[-1]}
        if by_date:
            data[label] = [int(by_date.get(d, {}).get('clicks', 0)) for d in dates]
            if label == 'current':
                data.update(clicks=sum(data[label]), impressions=sum(int(r['impressions']) for r in by_date.values()))
    ga = results.get('GA4') or {}
    quality = ga.get('quality_status') or (ga.get('quality') or {}).get('status')
    if ga.get('rows') and quality != 'Unavailable' and ga.get('complete', True):
        for field in ('sessions', 'ecommercePurchases', 'purchaseRevenue'):
            data[field] = ga['rows'][0]['metrics'].get(field)
        data['currency'] = ga.get('currency') or ga.get('metadata', {}).get('currency') or connection.get('ga4_property_currency')
        if quality == 'Qualified':
            data['qualified'] = True
    return data


def snapshot(reports, url, market, days, query=''):
    """Synchronous adapter for offline fixtures and injected development reports."""
    data = read_google(reports, url, market, days, query)
    for source in data.get('errors', []):
        st.warning(f'{source} is unavailable for this request.')
    return data


def formatted(data, key):
    value = model.number(data.get(key))
    if value is None:
        return '—'
    if key == 'purchaseRevenue':
        code = data.get('currency') or ''
        prefix = {'AUD': 'A$', 'USD': 'US$', 'GBP': '£'}.get(code, code + ' ')
        return f'{prefix}{value:,.2f}'
    return f'{value:,.0f}'


def graphic(viewbox, body):
    # st.html strips inline SVG elements. Keep these local, non-scripted images.
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{viewbox}" preserveAspectRatio="none">{body}</svg>'
    return '<img alt="" src="data:image/svg+xml;base64,' + b64encode(svg.encode()).decode() + '">'


def trend(data):
    from datetime import date
    days = data['days']
    start = date.fromisoformat(data['start'])
    series = [('previous', '#cecdca'), ('current', '#c69423')]
    present = [(name, colour) for name, colour in series if data.get(name)]
    if not present:
        return f'<div class="seo-plot seo-missing">No Search Console trend available for {start} – {data["end"]}.</div>'
    peak = max(max(data[name]) for name, _ in present)
    step = max(1, math.ceil(peak / 3))
    lines = []
    legend = []
    for name, colour in present:
        points = ' '.join(f'{i*1000/(days-1):.2f},{132-v*44/step:.2f}' for i, v in enumerate(data[name]))
        lines.append(f'<polyline points="{points}" stroke="{colour}" fill="none" stroke-width="2.6" '
                     'stroke-linejoin="round" vector-effect="non-scaling-stroke"/>')
        legend.insert(0, f'<span style="--series:{colour}">{name.title()} {days} days (Google clicks)</span>')
    ticks = ''.join(f'<span style="bottom:{i*100/3}%"><i>{step*i:,}</i></span>' for i in range(4))
    spacing = math.ceil(days/14)
    indexes = list(range(0, days-spacing, spacing)) + [days-1]
    labels = ''.join(f'<span style="left:{i*100/(days-1):.2f}%">{(start+timedelta(days=i)).day} '
                     f'{(start+timedelta(days=i)):%b}</span>' for i in indexes)
    description = ' · '.join(f'{k} period {sum(data[k])} clicks' for k, _ in present)
    return f'''<div class="seo-plot"><div class="seo-legend"><strong>Google clicks trend</strong>{''.join(legend)}</div>
        <div class="seo-graph" role="img" aria-label="{description}">{ticks}
        {graphic('0 0 1000 132', ''.join(lines))}
        <div class="seo-dates">{labels}</div></div></div>'''


def metric_icon(path):
    return graphic('0 0 24 24', f'<path d="{path}" stroke="#835c09" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.55"/>')


def performance(data, status=''):
    cards = ''.join(f'''<div>{metric_icon(path)}
        <div>{label}<strong>{escape(formatted(data, key))}</strong></div></div>''' for label, key, path in METRICS)
    notes = []
    if data.get('qualified'):
        notes.append('GA4 flagged sampling, privacy thresholds or grouped results.')
    if 'clicks' not in data:
        notes.append('Search Console has no current data.')
    elif 'previous' not in data:
        notes.append('No previous Search Console series.')
    if 'sessions' not in data:
        notes.append('GA4 has no landing data for this selection.')
    scope = f"“{escape(data['query'])}”" if data.get('query') else 'all searches'
    st.html(f'''<div class="seo-kpis">{cards}</div><div class="seo-note">Search Console counts clicks for {scope}.
        GA4 measures organic visits, orders and revenue by landing page. Orders cannot be assigned to individual queries.
        <b>{' '.join(notes)}</b></div>{trend(data)}
        <div class="seo-freshness" role="status">{escape(status)}</div>''')


def go(navigate, route, label, **kwargs):
    # Route in the widget callback so the next run goes straight to the destination.
    st.button(label, key='seo-go-' + nav.SEO_PAGE_KEYS[route], width='stretch',
              on_click=navigate, args=(route,) if navigate else None, **kwargs)


def selection(edition):
    with st.container(key='seo-filters'):
        target, country, period = st.columns([3.7, 1, 1.12])
        options = {'Market': tuple(MARKETS), 'Period': (28, 7, 14, 90),
                   'Page': ('Cricket collection', *(k for k in COLLECTIONS if k != 'Cricket collection'))}
        saved = st.session_state.setdefault('seo-selection', {})

        def choose(col, label, fmt, icon):
            values = options[label]
            selected = saved.get(label)
            value = col.selectbox(label, values, index=values.index(selected) if selected in values else 0,
                                  format_func=fmt, icon=icon, key='seo-filter-' + label.lower(),
                                  label_visibility='collapsed')
            saved[label] = value
            return value

        market = choose(country, 'Market', str, {'Australia': '🇦🇺', 'United States': '🇺🇸',
                        'United Kingdom': '🇬🇧'}.get(st.session_state.get('seo-filter-market', saved.get('Market', 'Australia')),
                                                    ':material/public:'))
        days = choose(period, 'Period', lambda d: f'Last {d} days', ':material/calendar_today:')
        queries = priority_queries(edition, market)
        suffix = ' · All searches'
        options['Page'] = tuple(option for page in options['Page']
                                for option in ((page, page + suffix) if page in queries else (page,)))
        page = choose(target, 'Page', lambda p: f'{MARKETS[market]} · {p}', ':material/layers:')
    return page.removesuffix(suffix), market, days, queries.get(page, '')


@st.dialog('Review baseline')
def baseline(data, page, user, store):
    from seo_phase1_ui import load_analytics_state, save
    st.subheader(page)
    if data['url']:
        st.link_button('Open collection', data['url'])
    st.caption(f"{data['market']} · {data['start']} – {data['end']}")
    if data['query']:
        st.text(f"Search Console query · {data['query']}")
        st.caption('GA4 totals cover the full collection for this market.')
    for label, key, _ in METRICS:
        st.write(f'{label} · **{formatted(data, key)}**')
    st.write('Review one approved change after 14 and 28 days. Compare clicks and organic orders against this baseline.')
    if any(data.get(key) is None for _, key, _ in METRICS):
        st.info('A full baseline needs both Search Console and GA4 data.')
    elif st.button('Save baseline to plan', type='primary'):
        state = load_analytics_state(store)
        if state is not None:
            _, added = model.create_task(state, title=f"Baseline · {page} · {data['market']} · {data['end']}",
                target=data['url'], query=data['query'], work_type='Other', intent=f"baseline-{data['market']}-{data['days']}-{data['end']}",
                evidence={k: v for k, v in data.items() if k not in ('current', 'previous', 'identity')},
                context={'review_days': [14, 28]}, actor=user)
            if added:
                save(store, state, user)
            st.success('Baseline saved to your SEO plan.' if added else 'This baseline is already in your plan.')


def render(user, store, reports, navigate, edition, *, context=None):
    with st.container(key='seo-home', gap=None):
        with st.container(key='seo-head'):
            title, health, report = st.columns([4, 1.4, .72], vertical_alignment='center')
            title.html('<div class="seo-title" role="heading" aria-level="1">SEO Overview</div>')
            count = len(edition.get('source_gaps', []))
            badge = f" · {count} source gap{'s' if count != 1 else ''}" if edition else ' · Awaiting report'
            with health:
                go(navigate, nav.SEO_TRACKING_ROUTE, 'Tracking health' + badge, icon=':material/layers:')
            with report:
                go(navigate, nav.SEO_REPORT_CENTER_ROUTE, 'Reports', icon=':material/bar_chart:', type='primary')
        page, market, days, query = selection(edition)
        metrics = st.empty()
        st.html('<div class="seo-act">Where to act</div>')
        with st.container(key='seo-actions', gap=None):
            st.html('<div class="seo-header"><b>Page</b><b>What changed</b><b>Next action</b></div>')
            with st.container(key='seo-row'):
                name, change, action = st.columns([3, 4, 3], vertical_alignment='center')
                name.html(f'<div>{escape(page)}</div>')
                detail = change.empty()
                with action:
                    review = st.button('Review baseline', type='primary', key='seo-baseline')
        with st.container(key='seo-cards'):
            for col, (route, icon, subtitle) in zip(st.columns(3), [
                (nav.SEO_TECHNICAL_ROUTE, 'settings', 'Review audit'),
                (nav.SEO_CONTENT_ROUTE, 'article', 'Review opportunities'),
                (nav.SEO_LINKS_ROUTE, 'link', 'Review prospects'),
            ]):
                with col:
                    go(navigate, route, f'**{route}**  \n{subtitle}', icon=f':material/{icon}:')
        with st.container(key='seo-links'):
            routes = (nav.SEO_RESEARCH_ROUTE, nav.SEO_BLOG_ROUTE, nav.SEO_BROKEN_LINKS_ROUTE,
                      nav.SEO_CRAWL_ROUTE, nav.SEO_PLAN_ROUTE, nav.SEO_REVIEW_ROUTE, nav.SEO_HISTORY_ROUTE)
            for col, route in zip(st.columns(len(routes)), routes):
                with col:
                    go(navigate, route, nav.SEO_NAV_LABELS[route], type='tertiary')
        status = ''
        if context is None:
            data = snapshot(reports, COLLECTIONS[page], market, days, query)
        else:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            import seo_fast
            def latest():
                return seo_fast.dashboard(reports, context['connection'], COLLECTIONS[page], market, days, query)
            result = latest()
            data = result['data']
            if result['pending']:
                def changed():
                    new = latest()
                    return not new['pending'] or (data is None and new['data'] is not None)
                seo_fast.poll_until(changed)
            else:
                def expired():
                    current = seo_fast.index()['value']
                    if not current or current != context:
                        return True
                    new = latest()
                    return new['pending'] or new['data'] != data
                seo_fast.poll_until(expired, interval=60)
            if not data:
                metrics.info(result['note'] or 'Preparing the first report for this selection in the background…')
                detail.html('<div>Awaiting data</div>')
                return
            if data.get('checked'):
                stamp = datetime.fromisoformat(data['checked']).astimezone(ZoneInfo('Australia/Sydney'))
                status = f"Through {data['end']} · Checked {stamp:%d %b %H:%M} Sydney"
            progress = 'Refreshing in background…' if result['pending'] else result['note']
            status = ' · '.join(filter(None, (status, progress)))
        with metrics.container():
            performance(data, status)
        detail.html(f"<div>{formatted(data, 'impressions')} impressions · {formatted(data, 'clicks')} clicks</div>")
        if review:
            baseline(data, page, user, store)
