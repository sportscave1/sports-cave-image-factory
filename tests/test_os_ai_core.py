import copy
from datetime import datetime, timezone
from decimal import Decimal
import os
import unittest
from unittest.mock import Mock, patch
from os_ai.common import AIError, DEFAULT_CONFIG, period, redacted
from os_ai.data import BusinessTools, sales_metrics, advertising_metrics
from os_ai.automation import seed, validate_config, due
from os_ai.security import Access

ADMIN = {"id": "11111111-1111-4111-8111-111111111111", "role": "admin", "is_active": True, "account_status": "active", "session_version": 1}
WORKER = {"id": "22222222-2222-4222-8222-222222222222", "role": "worker", "is_active": True, "account_status": "active", "session_version": 1,
          "page_permissions": ["ai_assistant", "orders"]}
class Users:
    def __init__(self):
        self.rows = {ADMIN["id"]: copy.deepcopy(ADMIN), WORKER["id"]: copy.deepcopy(WORKER)}
    def get_user(self, key):
        return self.rows.get(str(key))

def fixture_response(content="Observed facts: fixture. Recommendations: review the supporting records."):
    return {"status": "completed", "model": "fixture-model", "output": [{"type": "message", "content": [{"type": "output_text", "text": content}]}],
            "usage": {"input_tokens": 10, "output_tokens": 10}}

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"SPORTS_CAVE_AI_ENABLED":"1"}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_sydney_spring_day_is_23_hours(self):
        p = period("2026-10-04", "2026-10-04", clock=datetime(2026,11,2,tzinfo=timezone.utc))
        self.assertEqual((datetime.fromisoformat(p["end_utc"])-datetime.fromisoformat(p["start_utc"])).total_seconds(),23*3600)

    def test_sydney_autumn_day_is_25_hours(self):
        p = period("2026-04-05", "2026-04-05", clock=datetime(2026,11,2,tzinfo=timezone.utc))
        self.assertEqual((datetime.fromisoformat(p["end_utc"])-datetime.fromisoformat(p["start_utc"])).total_seconds(),25*3600)

    def test_range_and_future_are_rejected(self):
        for start, end in (("2026-01-01","2026-05-01"),("2026-02-02","2026-01-01"),("2099-01-01","2099-01-01")):
            with self.assertRaises(ValueError):
                period(start,end)

    def test_currencies_and_weighted_aov(self):
        rows = [{"currency":"AUD","market":"AU","financial_status":"paid","total_price":"100"},
                {"currency":"AUD","market":"NZ","financial_status":"paid","total_price":"200"},
                {"currency":"USD","financial_status":"paid","total_price":"90"}]
        result = sales_metrics(rows)["by_currency"]
        self.assertEqual(result[0]["order_total_revenue"],Decimal("300"))
        self.assertEqual(result[0]["aov"],Decimal("150"))
        self.assertEqual(result[1]["order_total_revenue"],Decimal("90"))
        self.assertIsNone(result[0]["refund_amount"])

    def test_bad_amounts_are_missing_not_zero(self):
        result = sales_metrics([{"currency":"AUD","financial_status":"paid","total_price":"NaN"}])["by_currency"][0]
        self.assertIsNone(result["order_total_revenue"])
        self.assertIsNone(result["aov"])

    def test_partial_currency_coverage_blocks_misleading_comparison(self):
        from os_ai.brief import comparisons
        partial = sales_metrics([{'currency':'AUD','financial_status':'paid','total_price':'830.30'},
                                 {'currency':'','financial_status':'paid','total_price':''}])
        complete = sales_metrics([{'currency':'AUD','financial_status':'paid','total_price':'473.00'}])
        self.assertTrue(partial['financial_coverage_incomplete'])
        self.assertEqual(partial['unknown_currency_orders'],1)
        wrap=lambda metrics: {'sources':{'sales':{'metrics':metrics}}}
        rows=comparisons(wrap(partial),wrap(complete),wrap(complete))
        self.assertTrue(all(r['preceding_day_change_percent'] is None for r in rows))
        self.assertIn('Partial financial coverage',partial['missing'][-1])

    def test_unknown_ad_currency_does_not_report_money_or_ratios(self):
        result=advertising_metrics([{'account_id':'a','spend':120,'purchases':3,'purchase_value':300}])['by_account'][0]
        self.assertIsNone(result['spend'])
        self.assertIsNone(result['cpa'])
        self.assertIsNone(result['attributed_roas'])
        self.assertEqual(result['purchases'],3)

    def test_cancelled_and_test_orders_excluded(self):
        result = sales_metrics([{"cancelled_at":"today","financial_status":"paid","total_price":"100"},
                                {"test_order":True,"financial_status":"paid","total_price":"100"}])
        self.assertEqual(result["excluded_orders"],2)
        self.assertEqual(result["by_currency"],[])

    def test_ad_ratio_uses_sum_and_zero_is_unavailable(self):
        row = {"account_id":"a","currency":"AUD","timezone_name":"Australia/Sydney","spend":"60","purchases":"3","purchase_value":"180","impressions":500,"clicks":20}
        summary = advertising_metrics([row,row])["by_account"][0]
        self.assertEqual(summary["cpa"],Decimal("20"))
        self.assertEqual(summary["attributed_roas"],Decimal("3"))
        row.update(spend=0,purchases=0)
        self.assertIsNone(advertising_metrics([row])["by_account"][0]["cpa"])

    def test_permission_checked_before_every_query(self):
        users = Users()
        tools = BusinessTools(Mock(), Access(users))
        tools._sales = Mock(return_value={"metrics":{}})
        tools.call(WORKER["id"],"sales",{})
        users.rows[WORKER["id"]]["page_permissions"] = ["ai_assistant"]
        with self.assertRaises(PermissionError):
            tools.call(WORKER["id"],"sales",{})
        tools._sales.assert_called_once()
        with self.assertRaises(PermissionError):
            tools.call(WORKER["id"],"advertising",{})

    def test_session_and_removed_account_fail_closed(self):
        users=Users(); access=Access(users)
        with self.assertRaises(PermissionError):
            access.user(WORKER["id"],session_version=2)
        users.rows[WORKER["id"]]["is_active"]=False
        with self.assertRaises(PermissionError):
            access.user(WORKER["id"])

    def test_unknown_arguments_no_sql_or_url_escape(self):
        tools=BusinessTools(Mock(),Access(Users()))
        for args in ({"sql":"SELECT *"},{"url":"https://example.test"},{"tenant":"other"},{"limit":1000000}):
            with self.assertRaises(ValueError):
                tools.call(ADMIN["id"],"sales",args)

    def test_redaction_and_thresholds_are_not_invented(self):
        self.assertEqual(redacted({"email":"private@example.test","note":"private@example.test"}),{"note":"[email omitted]"})
        for kind in ("daily_brief","stale_followups","advertising_anomaly","sync_failure"):
            self.assertFalse(seed(kind)["enabled"])
            self.assertTrue(seed(kind)["dry_run"])
        cfg=seed("stale_followups");cfg["enabled"]=True
        with self.assertRaises(ValueError):validate_config(cfg)
        cfg=seed("advertising_anomaly");cfg["enabled"]=True
        with self.assertRaises(ValueError):validate_config(cfg)

    def test_eight_am_schedule_across_dst(self):
        cfg=seed("daily_brief");cfg["enabled"]=True
        self.assertFalse(due(cfg,datetime(2026,10,3,20,59,tzinfo=timezone.utc)))
        self.assertTrue(due(cfg,datetime(2026,10,3,21,0,tzinfo=timezone.utc)))
        self.assertFalse(due(cfg,datetime(2026,4,4,21,59,tzinfo=timezone.utc)))
        self.assertTrue(due(cfg,datetime(2026,4,4,22,0,tzinfo=timezone.utc)))

    def test_ad_comparisons_keep_account_currency_and_timezone_separate(self):
        from os_ai.brief import comparisons
        def snapshot(spend, zone='Australia/Sydney'):
            return {'sources': {'advertising': {'metrics': {'by_account': [
                {'account_id':'a','currency':'AUD','timezone_name':zone,'spend':spend,'purchases':0}]}}}}
        rows=comparisons(snapshot(120),snapshot(60),snapshot(100,'America/Los_Angeles'))
        spend=next(r for r in rows if r['metric']=='spend')
        self.assertEqual(spend['preceding_day_change_percent'],100)
        self.assertIsNone(spend['same_weekday_last_week'])

    def test_recorder_analysis_excludes_input_values_and_cannot_execute(self):
        from os_ai.recorder import analyse
        task={'version':1,'name':'Review','inputs':[],'steps':[
            {'action':'navigate','value':'https://example.com/private-path'},
            {'action':'fill','locator':{'by':'label','value':'Product name'},'value':'Private customer content'}]}
        ai=Mock();store=Mock();access=Mock()
        ai.generate.return_value=fixture_response('{"steps":[{"index":1,"classification":"browser","suggestion":"","reason":"Manual review"},{"index":2,"classification":"browser","suggestion":"","reason":"Manual review"}]}')
        analyse(ADMIN['id'],task,store,access,ai)
        context=str(ai.generate.call_args)
        self.assertNotIn('private-path',context)
        self.assertNotIn('Private customer content',context)
        self.assertNotIn('Product name',context)
        self.assertFalse(store.create.call_args.args[2]['playback_tested'])
        task['steps'][1]['locator']['value']='Password'
        with self.assertRaises(ValueError):analyse(ADMIN['id'],task,store,access,ai)

    def test_existing_home_task_writer_preserves_human_audit_hook(self):
        from dashboard_task_write import create_in_transaction
        conn=Mock();conn.execute.return_value.fetchone.return_value={'id':'fixture','title':'Task'}
        conn.cursor.return_value.__enter__=Mock(return_value='cursor')
        conn.cursor.return_value.__exit__=Mock(return_value=False)
        audit=Mock()
        result=create_in_transaction(conn,'Task','Category',metadata={'date':datetime(2026,1,1)},audit_writer=audit)
        self.assertEqual(result['id'],'fixture')
        self.assertEqual(conn.execute.call_count,1)
        self.assertEqual(audit.call_args.args,('cursor',))
        self.assertEqual(audit.call_args.kwargs['event_type'],'task_added')
