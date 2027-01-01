"""Recommendation reuse retains current live decisions and historical fatigue."""
import copy
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import benchmark_meta_analysis_reuse as bench
import ads_meta_review_page as page


class AnalysisReuse(unittest.TestCase):
    def test_current_range_calls_once_per_ad(self):
        h=bench.fixture(40,campaign_size=40)
        with patch.object(page.analysis,'analyse',wraps=page.analysis.analyse) as analyse:
            result=page.build_ads(h,'0')
        self.assertEqual(len(result),40)
        self.assertEqual(analyse.call_count,40)

    def test_historical_fatigue_still_runs(self):
        h=bench.fixture(1)
        h.pop('country_delivery')
        h['daily']=[]
        for day in range(8):
            h['daily'].append(dict(ad_id='0',date=f'2026-12-{day+1:02}',raw=dict(
                spend='100',impressions='1000',reach='100',inline_link_clicks='40' if day<4 else '5',
                actions=[dict(action_type='purchase',value='4' if day<4 else '1')],
                action_values=[dict(action_type='purchase',value='500')],frequency='10')))
        with patch.object(page.analysis,'analyse',wraps=page.analysis.analyse) as analyse:
            actual=page.build_ads(h)
        self.assertEqual(analyse.call_count,2)
        self.assertIsNotNone(actual[0]['previous'])
        self.assertEqual(actual[0]['decision']['label'],'REFRESH CREATIVE')

    def test_exact_baseline_across_rules_and_live_edits(self):
        baseline=bench.load('/tmp/source/analysis_reuse_baseline.py')
        for rules in ({},{'META_REVIEW_TARGET_CPA':'50','META_REVIEW_TARGET_ROAS':'3'},
                      {'META_REVIEW_MIN_PURCHASES':'8','META_REVIEW_HIGH_PURCHASES':'15'}):
            with patch.dict(os.environ,rules):
                for size in (0,1,30):
                    h=bench.fixture(size,campaign_size=30);saved=copy.deepcopy(h)
                    self.assertEqual(baseline.build_ads(h),page.build_ads(h))
                    self.assertEqual(h,saved)
                    if size:
                        h['daily'][0]['raw']['spend']='10000'
                        self.assertEqual(baseline.build_ads(h),page.build_ads(h))

    def test_failed_analysis_is_not_hidden(self):
        with patch.object(page.analysis,'analyse',side_effect=ValueError('synthetic failure')):
            with self.assertRaisesRegex(ValueError,'synthetic failure'):
                page.build_ads(bench.fixture(1))


if __name__=='__main__':unittest.main()
