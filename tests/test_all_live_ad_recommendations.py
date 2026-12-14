import json
from datetime import date
from unittest.mock import MagicMock
import pytest
import home_meta_morning_brief as meta
import home_brief_opportunities as opportunities
from home_brief_calendar import ScheduleEvent
from tests.test_brief_opportunity_upgrade import ad
from tests.test_auto_editions_jobs import database  # noqa: F401

TODAY = date(2026,11,19)


def row():
    return dict(ad(),sport_summary='Live basketball creates a timely collector opportunity.',
                secondary_product=dict(ad(), product_title='Another Star Wall Art',
                    product_url='https://www.sportscaveshop.com/products/another-star',
                    ad_coverage='not_found_in_reviewed_ads',
                    ad_coverage_evidence='No exact product match in the reviewed active and paused ads. Unmapped canvas destinations remain unknown.'))


def test_inventory_outage_allows_one_verified_secondary_enrichment():
    from daily_brief_worker import contract_upgrade
    prior=dict(ad_format_version=3,ad_recommendations=[dict(ad(),secondary_reason='Inventory unavailable.')])
    enriched=dict(ad_format_version=3,ad_recommendations=[row()])
    assert contract_upgrade('meta',prior,enriched)
    assert not contract_upgrade('meta',enriched,enriched)
    assert not contract_upgrade('meta',prior,prior)


def test_secondary_is_distinct_and_requires_explicit_review_evidence():
    parsed=meta._ad_recommendations([row()],all_live=True)
    assert parsed[0]['secondary_product']['product_title']=='Another Star Wall Art'
    value=row(); value['secondary_product']['product_url']=value['product_url']
    with pytest.raises(ValueError,match='different'):
        meta._ad_recommendations([value],all_live=True)
    value=row(); value['secondary_product'].pop('ad_coverage_evidence')
    with pytest.raises(ValueError,match='coverage evidence'):
        meta._ad_recommendations([value],all_live=True)
    with pytest.raises(ValueError,match='sport_summary'):
        meta._ad_recommendations([ad()],all_live=True)


def test_all_live_coverage_does_not_silently_omit_sports(monkeypatch):
    events=[ScheduleEvent(s,('USA',),s+' season',date(2026,1,1),date(2026,12,31),'https://example.test')
            for s in ('NBA','NFL','Ice Hockey','Baseball','NASCAR','Golf')]
    monkeypatch.setattr(opportunities,'live_events',lambda _:events)
    with pytest.raises(ValueError,match='every Live'):
        opportunities.validate_ad_products([ad()],TODAY,require_all=True)
    gaps=[dict(sport=e.sport,market='USA',event_title=e.title,sport_summary='Live season.',unavailable_reason='No suitable live product verified.') for e in events]
    connection=MagicMock()
    monkeypatch.setattr(opportunities,'connect',connection)
    opportunities.validate_ad_products(meta._ad_recommendations(gaps,all_live=True),TODAY,require_all=True)


def test_verified_home_picks_filter_before_cap_and_keep_rank(monkeypatch):
    import home_ad_recommendations as home
    rows, products = [], []
    for event in opportunities.live_events(TODAY):
        if event.sport in {r['sport'] for r in rows}:
            continue
        idx = len(rows)
        market = {'Football':'UK', 'NBA':'USA'}.get(event.sport, 'AUS' if 'AUS' in event.markets else 'CA')
        handle = f'pick-{idx}'
        url = f'https://www.sportscaveshop.com/products/{handle}'
        rows.append(dict(ad(), sport=event.sport, market=market, event_title=event.title,
                         product_url=url, collection_url=f'https://www.sportscaveshop.com/collections/{handle}'))
        products.append(dict(handle=handle, online_store_url=url, title=ad()['product_title'],
                             status='ACTIVE', shopify_product_id=f'gid://shopify/Product/{100+idx}',
                             raw_json=dict(collections=[dict(handle=handle, title=event.sport)])))
    value = dict(date=str(TODAY), report_date='2026-11-18', roas=None, orders=None, actions=[],
                 summary='All live sports reviewed.', recommendations=[], ad_recommendations=rows)
    monkeypatch.setattr(meta, 'get_app_setting', lambda *a, **kw: value)
    connection = MagicMock()
    monkeypatch.setattr(home, 'connect', connection)
    cursor = connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    products[0]['shopify_product_id'] = None
    products[2]['status'] = 'DRAFT'
    cursor.fetchall.return_value = [*products, products[4]]
    picks = home.saved_picks(TODAY)
    assert len(picks) == 5
    assert [p['sport'] for p in picks] == [rows[i]['sport'] for i in (1, 5, 6, 7, 8)]
    assert {p['market'] for p in picks} == {'USA', 'CA', 'AUS'}
    assert '5. Test Star' in home.table_html(picks, True)
    cursor.fetchall.return_value = products[:4]
    assert [p['product_id'] for p in home.saved_picks(TODAY)] == ['101']
    cursor.fetchall.return_value = []
    assert not home.saved_picks(TODAY)


def test_saved_secondary_is_a_distinct_verified_canadian_pick(database, monkeypatch):
    import home_ad_recommendations as home
    from home_brief_calendar import shop_product_handle
    jobs, sql = database
    main = row()
    main['market'] = main['secondary_product']['market'] = 'CA'
    saved = dict(date=str(TODAY), report_date='2026-11-18', roas=None, orders=None, actions=[],
                 summary='Live basketball.', recommendations=[], ad_format_version=3, ad_recommendations=[main])
    monkeypatch.setattr(meta, 'get_app_setting', lambda *a, **kw: saved)
    monkeypatch.setattr(home, 'connect', jobs.connect)
    sql.execute('''CREATE TABLE shopify_products(shopify_product_id text,handle text,title text,
                   status text,online_store_url text,raw_json jsonb)''')
    for pid, item in enumerate([main, main['secondary_product']], 1):
        sql.execute('INSERT INTO shopify_products VALUES (%s,%s,%s,%s,%s,%s::jsonb)',
                    (str(pid), shop_product_handle(item['product_url']), item['product_title'],
                     'ACTIVE', item['product_url'], json.dumps(dict(collections=[dict(handle='nba',title='NBA')]))))
    picks = home.saved_picks(TODAY)
    assert [p['product_id'] for p in picks] == ['1', '2']
    markup = home.table_html(picks, True)
    assert markup.count('data-ad-country="Canada"') == 2
    assert 'Secondary trial' in markup and main['secondary_product']['ad_coverage_evidence'] in markup


def test_same_day_four_product_edition_upgrades_to_all_live_once(database,monkeypatch):
    import daily_brief_worker as worker
    import supabase_backend as db
    import os_accounts
    jobs,sql=database
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)')
    owner=dict(email='owner@example.test',role='admin',session_version=1)
    for key in os_accounts.REPORTING_OWNER_ENV_KEYS:
        monkeypatch.setenv(key,owner['email'])
    for module in (worker,meta,db,opportunities):
        monkeypatch.setattr(module,'connect',jobs.connect)
        if hasattr(module,'sydney_date'):
            monkeypatch.setattr(module,'sydney_date',lambda:TODAY)
    monkeypatch.setattr(os_accounts.DEFAULT_STORE,'get_user',lambda _:owner)
    monkeypatch.setattr(os_accounts,'can_access_page',lambda *_:True)
    monkeypatch.setattr(os_accounts,'can_access_reporting',lambda *_:True)
    monkeypatch.setattr(meta,'account_roas',lambda *_:None)
    monkeypatch.setattr(meta,'device_orders',lambda *_:None)
    value=dict(date=str(TODAY),report_date='2026-11-18',roas=None,orders=None,actions=[],summary='Review live sports.',recommendations=[],ad_recommendations=[])
    claims=dict(sub='owner',version='1')
    worker.enqueue('meta',value,claims)
    assert worker.process_one() and worker.status('meta')['format_version']==2
    seen=set(); rows=[]
    for e in opportunities.live_events(TODAY):
        if e.sport in seen: continue
        seen.add(e.sport)
        market=next(m for m in ('AUS','USA','UK') if m in e.markets or 'ALL' in e.markets)
        rows.append(dict(sport=e.sport,market=market,event_title=e.title,sport_summary='Live season reviewed.',unavailable_reason='No suitable catalogue product verified in this synthetic review.'))
    value=dict(value,ad_format_version=3,ad_recommendations=rows)
    worker.enqueue('meta',value,claims)
    assert worker.process_one()
    state=worker.status('meta')
    assert state['verified'] and state['format_version']==3 and state['matches_submission']
    with pytest.raises(ValueError,match='already exists'):
        worker.enqueue('meta',dict(value,summary='A conflicting correction.'),claims)
