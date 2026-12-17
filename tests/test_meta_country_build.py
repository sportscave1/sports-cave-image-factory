from copy import deepcopy
import unittest
from unittest.mock import patch
import ads_meta_review_page as page


def history():
    return dict(daily=[], creatives=[], adsets=[], currency='AUD',
                ads=[dict(ad_id='1'), dict(ad_id='2')], country_delivery=[])


class CountryBuildTests(unittest.TestCase):
    def test_country_is_positive_delivery_not_targeting(self):
        h = history()
        h['country_delivery'] = [dict(ad_id='1',country='au',spend='12'),
                                 dict(ad_id='1',country='US',spend=0),
                                 dict(ad_id='1',country='GB',spend=-3)]
        ads = page.build_ads(h)
        self.assertEqual([a['benchmark']['country'] for a in ads], ['AU','UNKNOWN'])

    def test_duplicate_and_mixed_rows_survive(self):
        h = history()
        h['country_delivery'] = [dict(ad_id='1',country='AU',spend='12'),
                                 dict(ad_id=1,country='US',spend='1')]
        before = deepcopy(h)
        self.assertEqual(page.build_ads(h)[0]['benchmark']['country'], 'MIXED')
        self.assertEqual(h, before)

    def test_missing_country_is_unknown(self):
        h = history(); h['country_delivery'] = [dict(ad_id='1',spend=4)]
        self.assertEqual(page.build_ads(h)[0]['benchmark']['country'], 'UNKNOWN')

    def test_empty_and_legacy_history(self):
        h = history(); h.pop('country_delivery')
        self.assertEqual([a['benchmark']['country'] for a in page.build_ads(h)], ['UNKNOWN']*2)
        h['ads'] = []
        self.assertEqual(page.build_ads(h), [])

    def test_filtered_ads_do_not_evaluate_supplemental_rows(self):
        h = history(); h['country_delivery'] = [None]
        self.assertEqual(page.build_ads(h,campaign_id='other'), [])
        self.assertEqual(page.build_ads(h,market='GB'), [])

    def test_failure_preserves_history(self):
        h = history(); h['country_delivery'] = [None]; before = deepcopy(h)
        with self.assertRaises(AttributeError): page.build_ads(h)
        self.assertEqual(h,before)

    def test_edits_and_account_switch_are_immediate(self):
        h = history(); h['country_delivery'] = [dict(ad_id='1',country='AU',spend=5)]
        self.assertEqual(page.build_ads(h)[0]['benchmark']['country'],'AU')
        h['country_delivery'][0]['country'] = 'US'
        self.assertEqual(page.build_ads(h)[0]['benchmark']['country'],'US')
        other = history()
        self.assertEqual(page.build_ads(other)[0]['benchmark']['country'],'UNKNOWN')

    def test_matching_rows_keep_identity_and_order(self):
        h = history(); first = dict(ad_id=1,country='AU',spend=1)
        second = dict(ad_id='1',country='US',spend=2)
        h['country_delivery'] = [first,dict(ad_id='other',country='GB',spend=9),second]
        with patch.object(page.benchmarks,'market',wraps=page.benchmarks.market) as market:
            page.build_ads(h)
        matched = market.call_args_list[0].args[0]
        self.assertIs(matched[0],first); self.assertIs(matched[1],second)


if __name__ == '__main__': unittest.main()
