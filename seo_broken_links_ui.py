"""Read-only view of the latest storefront link audit."""
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

import streamlit as st

from seo_broken_links import ORIGIN, read_report
from seo_phase1 import local_mode


def local_time(value):
    if not value:
        return '—'
    return datetime.fromisoformat(value).astimezone(ZoneInfo('Australia/Sydney')).strftime('%d %b %Y, %H:%M')


def link(url):
    if not url:
        return '—'
    if not url.startswith(ORIGIN + '/'):
        return escape(url)
    return f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer">{escape(url[len(ORIGIN):])}</a>'


def evidence(sources):
    pages, other = [], []
    for item in sources:
        if item.startswith(ORIGIN + '/'):
            if 'sitemap' in item.split('?')[0] and '.xml' in item:
                other.append('Sitemap · ' + link(item))
            else:
                pages.append(link(item))
        else:
            prefix, _, path = item.partition(ORIGIN)
            other.append(escape(prefix) + (link(ORIGIN + path) if path else ''))
    if not pages and len(other) == 1:
        return other[0]
    labels = []
    if pages:
        labels.append(f'{len(pages):,} linking page' + ('s' if len(pages) != 1 else ''))
    if other:
        suffix = 'other source' if pages else 'source'
        labels.append(f'{len(other):,} {suffix}' + ('s' if len(other) != 1 else ''))
    return ('<details><summary>' + ' · '.join(labels) + '</summary><ul>'
            + ''.join('<li>' + item + '</li>' for item in pages + other) + '</ul></details>')


def table(rows):
    body = []
    for row in rows:
        status = ' · '.join(str(v) for v in (row['status'], row['reason']) if v)
        body.append(f"""<tr><td>{link(row['url'])}</td>
            <td><strong>{escape(status)}</strong></td>
            <td>{evidence(row['sources'])}</td><td>{link(row['final'])}</td>
            <td>{local_time(row['checked'])}</td></tr>""")
    return """<style>
        .sc-links {overflow:auto;max-height:68vh;border:1px solid #ded8cf;border-radius:10px}
        .sc-links table {width:100%;min-width:920px;table-layout:fixed;border-collapse:separate;border-spacing:0}
        .sc-links th,.sc-links td {padding:12px 14px!important;text-align:left;vertical-align:top;
           font-size:14px;line-height:1.45;overflow-wrap:anywhere;border:0!important;border-bottom:1px solid #ede9e1!important}
        .sc-links th {position:sticky;top:0;background:#f7f4ee;color:#433a2a;z-index:1}
        .sc-links tr:hover {background:#fbfaf7}
        .sc-links a,.sc-links summary {color:#26587b!important;cursor:pointer;text-decoration:underline;text-underline-offset:3px}
        .sc-links summary {font-weight:600}
        .sc-links ul {margin:10px 0 0;padding-left:14px;max-height:300px;overflow:auto}
        .sc-links li {font-size:14px;margin:6px 0}
        </style><div class="sc-links"><table aria-label="Storefront link findings">
        <thead><tr><th style="width:26%">Broken URL</th><th style="width:13%">HTTP status</th>
        <th style="width:24%">Where it was found</th><th style="width:23%">Final destination (if redirected)</th>
        <th style="width:14%">Last checked</th></tr></thead><tbody>""" + ''.join(body) + '</tbody></table></div>'


@st.cache_data(ttl=30, max_entries=1, show_spinner=False)
def _latest():
    return read_report()


def render_report():
    if local_mode():
        st.info('Saved link checks are unavailable offline.')
        return
    try:
        report = _latest()
    except Exception:
        st.warning('Could not load the saved link report. Try again later.')
        return
    if not report:
        st.info('No link report has been saved yet.')
        return
    rows = report['rows']
    state = 'Last run' if report['finished'] else 'Run in progress since'
    stamp = local_time(report['finished'] or report['started'])
    st.caption(f"{state} {stamp} Sydney time · {report['maps']:,} sitemaps · "
               f"{report['redirects']:,} saved Shopify redirects · Read only")
    groups = {'404 / 410': 'missing', 'Redirect failures': 'redirect', 'Unverified': 'unknown'}
    counts = {label: sum(row['kind'] == kind for row in rows) for label, kind in groups.items()}
    for col, (label, count) in zip(st.columns(4), {'Pages checked': report['pages'], **counts}.items()):
        col.metric(label, f'{count:,}')
    with st.expander(f"Coverage gaps ({len(report['gaps'])}) · {report['discovered']:,} URLs discovered"):
        for gap in report['gaps']:
            st.text(gap)
        st.caption('Public storefront HTML and navigation only. Private pages, external destinations, '
                   'media files and links added only by JavaScript are outside the crawl.')
    if not rows:
        st.info('No issues found in the URLs checked so far.')
        return
    view, search = st.columns([3, 2], vertical_alignment='bottom')
    options = ['Confirmed', *groups]
    selected = view.radio('Findings', options, horizontal=True, index=0 if counts['404 / 410'] or counts['Redirect failures'] else 3,
                          label_visibility='collapsed')
    query = search.text_input('Filter URLs', placeholder='Search URLs or sources', label_visibility='collapsed').strip().lower()
    visible = [r for r in rows if (r['kind'] != 'unknown' if selected == 'Confirmed' else r['kind'] == groups[selected])
               and (not query or any(query in url.lower() for url in [r['url'], r['final'], *r['sources']]))]
    if visible:
        st.caption(f'{len(visible):,} URLs on www.sportscaveshop.com · Expand a source count for the full list. '
                   'Redirects show the destination status. All times are in Sydney time.')
        if len(visible) > 25:
            from seo_page import _paginated_rows
            visible = _paginated_rows(visible, key='seo-broken-links')
        st.html(table(visible))
    else:
        st.info('No URLs match this view.')
