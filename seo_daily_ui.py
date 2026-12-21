"""SEO destinations. Read only the selected report or editor."""
from html import escape
import json
from pathlib import Path

import streamlit as st

import home_seo_report as report
import os_accounts
import seo_navigation as nav
import seo_overview as overview
import seo_phase1 as model
import seo_phase1_ui as ui
import seo_workspace as workspace
from sports_sales_calendar import sydney_date


TECHNICAL = [
    ('Crawling & indexing', 'Check sitemaps, robots.txt, noindex rules and Search Console coverage for key pages.'),
    ('Broken links & redirects', 'Fix the source link in Shopify. Redirect an old URL only to a relevant replacement.'),
    ('Canonicals & duplicates', 'Check that similar URLs point to the right main page.'),
    ('Site structure & internal links', 'Keep products and collections easy to reach, including on personalised homepages.'),
    ('Speed & mobile usability', 'Check real load times and mobile layouts for regressions.'),
    ('Product schema & Shopping', 'Compare markup with Merchant Center by variant and market. Check disapprovals, price, currency and stock.'),
    ('Page errors & HTTPS', 'Investigate repeated failures and links that still use HTTP.'),
    ('Hreflang', 'Check that each language and country points to the right regional page.'),
]
CONTENT = [
    ('Collections', 'Match broad searches such as “cricket wall art” to an existing collection first.'),
    ('Products', 'Match a specific search to an available edition. Check the title, description and product facts.'),
    ('Internal links', 'Keep headings and key links stable. Place personalised suggestions below the main content.'),
    ('Blog ideas', 'Answer real discovery questions and link to a relevant collection or edition.'),
]
BACKLINKS = [
    ('Prospects', 'Shortlist relevant sports gift guides, club publications and collector newsletters.'),
    ('Outreach', 'Prepare individual pitches for approval. Avoid bulk emails and automated link posting.'),
    ('Live links', 'Verify the published URL and review referral visits alongside the link.'),
    ('Directories & forums', 'Keep accurate listings up to date. Contribute only when it helps the discussion.'),
]


def edition():
    if not model.local_mode():
        import seo_fast
        context = seo_fast.display_index()
        if context is None:
            return None
        return context['edition']
    return {}


def checklist(rows):
    st.html('<div class="seo-checks">' + ''.join(
        f'<div><strong>{escape(label)}</strong><span>{escape(detail)}</span></div>'
        for label, detail in rows) + '</div>')


def links(navigate, *routes):
    for col, route in zip(st.columns(len(routes)), routes):
        with col:
            overview.go(navigate, route, nav.SEO_NAV_LABELS[route])


def view(options, key):
    return st.segmented_control('View', options, default=options[0], key='seo-section-' + key,
                                label_visibility='collapsed') or options[0]


def opportunity(row, saved, user, store, index):
    st.link_button(row['url'], row['url'])
    checklist([('Evidence', row['evidence']), ('Availability', row['availability']),
               ('Proposed action', row['action'])])
    if st.button('Add to SEO plan', key=f'seo-daily-plan-{index}'):
        state = ui.load_analytics_state(store)
        if state is not None:
            _, added = model.create_task(state, title=row['action'], target=row['url'], query=row['query'],
                intent='daily-seo-opportunity', evidence={'explanation': row['evidence'], 'availability': row['availability']},
                context={'market': row['market'], 'report_date': saved['date'], 'start': saved['period_start'],
                         'end': saved['period_end']}, actor=user)
            if added:
                ui.save(store, state, user)
            st.success('Saved to the plan.' if added else 'This opportunity is already in the plan.')


def queue(user, store):
    saved = edition()
    st.subheader('Search opportunity queue')
    if saved is None:
        st.caption('Loading the saved review…')
        return
    if not saved:
        st.info('Awaiting the next daily search review.')
        return
    st.caption(f"Daily review · {saved['date']} · all markets · {saved['period_start']} – {saved['period_end']}")
    rows = saved.get('opportunities') or []
    if saved['date'] != str(sydney_date()):
        st.info('Awaiting today’s review. Previous suggestions are in Reports.')
    elif rows:
        row = rows[0]
        st.write(f"**{row['market']} · {row['query']}**")
        opportunity(row, saved, user, store, 0)
    else:
        st.info('No page change recommended in this review.')


def tracking(reports):
    if model.local_mode():
        connection, saved = reports.connection() if reports else {}, {}
    else:
        import seo_fast
        context = seo_fast.display_index()
        if context is None:
            st.caption('Loading saved tracking details…')
            return
        connection, saved = context['connection'], context['edition']
    st.caption('Selected properties identify the data sources. The latest daily review lists any gaps in coverage.')
    checklist([('Search Console', (connection or {}).get('gsc_site_url') or 'No property available'),
               ('GA4', (connection or {}).get('ga4_property_id') or 'No property available')])
    if saved:
        gaps = saved['source_gaps']
        st.subheader(f"Source gaps · {len(gaps)}")
        st.caption(f"Reported {saved['date']} · all markets")
        if gaps:
            checklist([(f'Gap {n}', gap) for n, gap in enumerate(gaps, 1)])
        else:
            st.write('The daily review reported no source gaps.')
    else:
        st.info('No daily coverage report is available.')
    checklist([('Google visibility', 'Search Console measures impressions and clicks.'),
               ('Organic orders', 'GA4 reports landing page purchases. Check Shopify for the sales record.'),
               ('Paid traffic', 'Use Meta for paid campaign context only.')])


def reports_page(user, store, reports, navigate):
    tab = view(['Daily report', 'Search analytics', 'Crawl tables', 'Companion results', 'Strategy'], 'reports')
    if tab == 'Search analytics':
        ui.analytics(user, store, reports, background=True)
    elif tab == 'Crawl tables':
        audit(user)
    elif tab == 'Companion results':
        if not model.local_mode():
            from seo_companion_ui import results
            results(user)
        else:
            st.info('Companion results are unavailable offline.')
        if navigate and os_accounts.can_access_page(user, 'Upload Companion'):
            if st.button('Open Companion'):
                navigate('Upload Companion')
                st.rerun()
    elif tab == 'Strategy':
        st.write(report.STRATEGY)
    else:
        saved = edition()
        if saved is None:
            st.caption('Loading the saved daily report…')
        else:
            st.html(report.compact_html(saved, sydney_date()))
        if saved:
            st.subheader('Next action')
            st.write(saved['next_action'])
            for i, row in enumerate(saved['opportunities']):
                with st.expander(row['market'] + ' · ' + row['query']):
                    opportunity(row, saved, user, store, i)
            st.download_button('Download daily report', json.dumps(saved, ensure_ascii=False, indent=2),
                               file_name='seo-' + saved['date'] + '.json', mime='application/json')
        links(navigate, nav.SEO_PLAN_ROUTE, nav.SEO_REVIEW_ROUTE, nav.SEO_HISTORY_ROUTE)


def audit(user):
    if model.local_mode():
        st.info('Saved crawl results are unavailable offline.')
    else:
        import seo_page
        seo_page._render_seo_health(user, background=True)


def backlinks_summary(store):
    try:
        if hasattr(store, 'outreach_summary'):
            import seo_fast
            rows = seo_fast.panel('outreach', store.outreach_summary)
        else:
            rows = workspace.active_records(store.load(), 'outreach_records')
    except workspace.SEOStoreError as error:
        st.warning(str(error))
    else:
        if rows is not None:
            for col, status, name in zip(st.columns(3), ('Qualified', 'Outreach Draft', 'Live'),
                                         ('Qualified prospects', 'Draft pitches', 'Live backlinks')):
                col.metric(name, sum(r.get('status') == status for r in rows))
    checklist(BACKLINKS)


def render(user, store, reports, navigate, *, route):
    import seo_page
    st.html(Path(__file__).with_name('seo_overview.css'))
    if route == nav.SEO_OVERVIEW_ROUTE:
        if model.local_mode():
            overview.render(user, store, reports, navigate, edition())
        else:
            import seo_fast
            if hasattr(store, 'outreach_summary'):
                seo_fast.PANELS.read('outreach', store.outreach_summary)
            seo_fast.PANELS.read('archive', _archive_headings)
            context = seo_fast.display_index()
            if context is None:
                st.html('<div class="seo-section-title">SEO Overview</div>')
                st.caption('Opening saved figures…')
                links(navigate, nav.SEO_TECHNICAL_ROUTE, nav.SEO_CONTENT_ROUTE, nav.SEO_LINKS_ROUTE)
                links(navigate, nav.SEO_RESEARCH_ROUTE, nav.SEO_TRACKING_ROUTE, nav.SEO_REPORT_CENTER_ROUTE)
                links(navigate, nav.SEO_BLOG_ROUTE, nav.SEO_BROKEN_LINKS_ROUTE, nav.SEO_CRAWL_ROUTE)
                links(navigate, nav.SEO_PLAN_ROUTE, nav.SEO_REVIEW_ROUTE, nav.SEO_HISTORY_ROUTE)
            else:
                overview.render(user, store, reports, navigate, context['edition'], context=context)
        return
    with st.container(key='seo-section'):
        title, back = st.columns([4, 1], vertical_alignment='center')
        label = nav.SEO_NAV_LABELS[route]
        title.html(f'<div class="seo-section-title" role="heading" aria-level="1">{escape(label)}</div>')
        with back:
            overview.go(navigate, nav.SEO_OVERVIEW_ROUTE, 'SEO Overview', icon=':material/arrow_back:')
        if route == nav.SEO_BROKEN_LINKS_ROUTE:
            from seo_broken_links_ui import render_report
            return render_report()
        if route == nav.SEO_CRAWL_ROUTE:
            return audit(user)
        if route == nav.SEO_TECHNICAL_ROUTE:
            st.caption('Review daily. Prioritise broken pages and checkout paths. Group minor warnings for weekly review.')
            choice = view(['Checklist', 'Crawl tables', 'Technical tasks', 'Internal links'], 'technical')
            if choice == 'Checklist':
                checklist(TECHNICAL)
                links(navigate, nav.SEO_TRACKING_ROUTE, nav.SEO_REPORT_CENTER_ROUTE)
                return
            if choice == 'Crawl tables':
                return audit(user)
            if choice == 'Technical tasks':
                route = nav.SEO_HEALTH_ROUTE
        elif route == nav.SEO_CONTENT_ROUTE:
            choice = view(['Opportunities', 'Page mapping', 'Internal links', 'Drafts', 'Blog projects'], 'content')
            if choice == 'Opportunities':
                queue(user, store)
                checklist(CONTENT)
                links(navigate, nav.SEO_RESEARCH_ROUTE, nav.SEO_PLAN_ROUTE, nav.SEO_REVIEW_ROUTE)
                return
            if choice in ('Drafts', 'Blog projects'):
                route = nav.SEO_REVIEW_ROUTE if choice == 'Drafts' else nav.SEO_BLOG_ROUTE
        elif route == nav.SEO_LINKS_ROUTE:
            choice = view(['Overview', 'Prospects & outreach', 'Citations'], 'backlinks')
            if choice == 'Overview':
                return backlinks_summary(store)
        elif route == nav.SEO_RESEARCH_ROUTE:
            st.caption('4:00 am SEO review · 4:45 am sports brief · Sydney time')
            queue(user, store)
            checklist([('Demand', 'Use sports news and trends to find questions. Check Search Console for buying intent.'),
                       ('Availability', 'Verify the relevant edition in Shopify before proposing a change.')])
            links(navigate, nav.SEO_KEYWORDS_ROUTE, nav.SEO_LANDING_PAGES_ROUTE, nav.SEO_PLAN_ROUTE)
            evidence = st.session_state.get('seo-phase1-scan-evidence')
            if evidence and st.button('Evaluate loaded search opportunities'):
                state = ui.load_analytics_state(store)
                if state is not None:
                    count = model.scan(state, evidence['rows'], evidence['context'], actor=user)
                    ui.save(store, state, user)
                    st.success(f'Scan completed. {count} new plan items.')
            return
        elif route == nav.SEO_TRACKING_ROUTE:
            tracking(reports)
            if not model.local_mode() and os_accounts.is_admin(user):
                seo_page._render_data_connections_admin(user)
            return
        elif route == nav.SEO_REPORT_CENTER_ROUTE:
            return reports_page(user, store, reports, navigate)

        if route == nav.SEO_HISTORY_ROUTE and not model.local_mode():
            import seo_fast
            from workspace_display_cache import user_scope
            _archive()
            st.subheader('Activity')
            bundle = seo_fast.panel(('history', user_scope(user)), lambda: _history_data(user, store))
            if bundle is not None:
                _history(user, *bundle)
            return
        state = ui.load_analytics_state(store)
        if state is None:
            return
        destination, initial = model.destination(route)
        if destination == nav.SEO_PLAN_ROUTE:
            active = [r for r in state['plan_items'] if r.get('status') in model.ACTIONABLE and
                      (not r.get('admin_only') or os_accounts.is_admin(user))]
            st.caption(f"{len(active)} active · {sum(r.get('status') == 'Ready for review' for r in active)} ready for review"
                       f" · {sum(r.get('work_type') == 'Technical fix' for r in active)} technical priorities")
            ui.plan(user, state, store, navigate, initial)
        elif destination == nav.SEO_REVIEW_ROUTE:
            ui.review(user, state, store, initial)
        elif destination == nav.SEO_HISTORY_ROUTE:
            _history(user, state)
        elif route == nav.SEO_LINKS_ROUTE:
            if choice == 'Citations':
                seo_page._render_citations(store, state, user)
            else:
                seo_page._render_outreach(store, state, user)
        elif route == nav.SEO_CONTENT_ROUTE and choice == 'Page mapping':
            seo_page._render_keywords(store, state, user)
        elif route in (nav.SEO_TECHNICAL_ROUTE, nav.SEO_CONTENT_ROUTE) and choice == 'Internal links':
            seo_page._render_internal_linking(store, state, user)


def _archive_headings():
    import supabase_backend as db
    with db.read_connection() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT key, value->>'date' AS day, left(value->>'summary', 100) AS summary
            FROM app_settings WHERE starts_with(key, %s) ORDER BY key DESC LIMIT 30
        """, (report.HISTORY,))
        return list(cur.fetchall())


def _archive():
    import seo_fast
    import supabase_backend as db
    st.subheader('Daily reports')
    editions = seo_fast.panel('archive', _archive_headings)
    if editions == []:
        st.caption('No archived editions yet.')
    for item in editions or []:
        key = item['key']
        archive = st.expander(f"{item['day']} · {item['summary']}", key=key, on_change='rerun')
        if archive.open:
            with archive:
                edition = seo_fast.panel(('edition', key), lambda k=key: db.get_app_setting(
                    k, default={}, pooled=True, ensure_schema_first=False))
                if edition is not None:
                    st.json(edition)


def _history_data(user, store):
    import supabase_backend as db
    from types import SimpleNamespace
    state = store.load()
    events, errors = model.read_saved_events(SimpleNamespace(connect=db.read_connection),
                                             actor_id=user.get('id') or '', admin=os_accounts.is_admin(user))
    return ({'workspace_events': state['workspace_events'] + events,
             'plan_items': [dict(id=r['id'], admin_only=True) for r in state['plan_items'] if r.get('admin_only')]},
            errors)


def _history(user, state, errors=()):
    if errors:
        st.caption('Unavailable history sources include ' + ', '.join(errors) + '.')
    ui.history(user, state, loaded=True)
