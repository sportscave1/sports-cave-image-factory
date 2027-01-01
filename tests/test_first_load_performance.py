"""First-load regressions. Synthetic rows and isolated SQL only."""
from concurrent.futures import Future
from threading import Barrier
from unittest.mock import patch

import pytest

from tests.test_orders_database_pagination import database, sql, seed


def test_feed_uses_identical_keys_without_category_work(sql):
    import orders_listing as listing

    cur, _ = sql
    seed(cur, 112)
    cur.execute("""UPDATE edition_orders SET shopify_line_item_id='112' WHERE id=112;
        UPDATE shopify_order_lines SET shopify_line_item_id='' WHERE shopify_order_id='gid://shopify/Order/000111';
        UPDATE edition_orders SET shopify_order_id='000111' WHERE id=111;
        UPDATE shopify_order_lines SET shopify_line_item_id='110' WHERE shopify_line_item_id='gid://shopify/LineItem/110'""")
    actor = {'id':'owner', 'admin':True}
    for query in ('', '#SYN11'):
        cursor = None
        while True:
            full = listing.select_page(actor, query, cursor=cursor)
            light = listing.select_page(actor, query, cursor=cursor, feed=True)
            assert light['keys'] == [{k:v for k,v in r.items() if k!='category'} for r in full['keys']]
            if not cursor and not query:
                assert [k['aid'] for k in light['keys'][:3]] == ['112','111','110']
            cursor = full['page_info']['next_cursor']
            if not cursor:
                break
    assert 'prodigi_dispatch_rows' not in listing._IDENTITIES_SQL
    assert 'prodigi_dispatch_rows' in listing.INDEX_SQL


def test_mismatched_summary_is_never_attached_to_another_order():
    import orders_display_reads as reads

    pending = Future()
    pending.set_result(([('1','original')], {'1':{'status':'Complete'}}, {}))
    rows = [dict(edition_order_id='1',shopify_order_id='changed')]
    with patch.object(reads, '_read_statuses', return_value=['fresh']) as fetch:
        assert reads.payload(rows, [{}], permitted=True, summary=True, pending=pending) == ['fresh']
        fetch.assert_called_once_with(rows, True, [{}])
    assert reads.start_summary([{'aid':'1','order_id':'2'}], False) is None


@pytest.mark.parametrize('endpoint,params,first', [
    ('campaigns', {'fields':'metadata'}, 1000),
    ('insights', {'level':'campaign'}, 500),
    ('insights', {'level':'campaign','breakdowns':'country'}, 1000),
])
def test_meta_page_budget_and_retry_from_first_cursor(endpoint, params, first):
    import meta_review_live as live
    if endpoint == 'campaigns':
        params['fields'] = live.CAMPAIGN_FIELDS
    calls = []
    def fetch(path, query):
        calls.append((query['limit'], query.get('after')))
        if query['limit'] == first:
            if query.get('after'):
                raise live.meta.MetaAdsApiError('Please reduce the amount of data')
            return {'data':[{'id':'discard'}], 'paging':{'next':'unused','cursors':{'after':'next'}}}
        return {'data':[{'id':'retained'}]}
    reader = live.Reader({'configured':True})
    with patch.object(reader, 'get', side_effect=fetch):
        assert reader.pages('act_123/'+endpoint,params) == [{'id':'retained'}]
    assert calls[:2] == [(first,None),(first,'next')]
    assert calls[2][0] < first and calls[2][1] is None
    assert live.meta.REPORT_SESSION.get() is None


def test_reporting_parallel_reads_preserve_sections_and_period():
    import reporting_page as p
    from streamlit.testing.v1 import AppTest
    barrier = Barrier(3, timeout=8)
    def today(*args):
        barrier.wait()
        return dict(staff=[], attention=[], report_date='2026-11-01', summary=dict(
            total_actions=1, staff_with_activity=1, active_staff_count=1,
            daily_execution_completed=0, daily_execution_outstanding=1, attention_count=0))
    def empty(*args, **kwargs):
        barrier.wait()
        return {}
    with (patch.object(p.os_accounts, 'can_access_reporting',return_value=True),
          patch.object(p.os_accounts, 'can_view_activity_log',return_value=True),
          patch.object(p, '_load_today_snapshot',side_effect=today),
          patch.object(p.sports_cave_dashboard,'load_twelve_week_progress',side_effect=empty),
          patch.object(p.sports_cave_dashboard,'list_daily_execution_history_page',side_effect=empty) as history,
          patch.object(p.sports_cave_dashboard,'build_reporting_staff_week_snapshot',return_value={}),
          patch.object(p.sports_cave_dashboard,'list_human_work_entries_page',return_value={}),
          patch.object(p.reporting_store,'schema_status',return_value={'ready':True}) as schema,
          patch.object(p.reporting_store,'today_delivery_status',return_value={}),
          patch.object(p.reporting_store,'list_archives',return_value=[]),
          patch.object(p.reporting_store,'list_delivery_history',return_value=[]),
          patch.object(p.daily_activity_digest, 'send_test_daily_digest') as send):
        app = AppTest.from_string("import reporting_page as p\np.render_page({'id':'test'})",default_timeout=15).run()
        assert not app.exception and not app.error
        assert [s.value for s in app.subheader] == [
            'Today','Staff Summary','Twelve Week Progress','Daily Execution History',
            'Staff Weekly Activity','Human Work Records','Sent Reports','Delivery Health','Test Email']
        app.radio[0].set_value('Last 7 days').run()
        assert not app.exception and not app.error
        assert history.call_count == schema.call_count == 2
        _, start, end = history.call_args.args
        assert (end-start).days == 6
        send.assert_not_called()
