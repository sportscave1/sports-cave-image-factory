import json
import os
import unittest
from unittest.mock import Mock, patch

import reviews_shopify_summary as cache


class ReviewSummaryTests(unittest.TestCase):
    def setUp(self):
        self.sync = cache.SummarySync()
        self.store = Mock(connect=None)
        self.store.q.return_value = {'published': 2, 'published_rating': 9}
        self.client = Mock()
        self.client.return_value.query.side_effect = self.request
        self.field = None
        self.writes = []
        self.conflict = False

    def request(self, query, variables, capability, fresh):
        self.assertTrue(fresh)
        if query == cache.READ:
            return {'shop': {'id': 'gid://shopify/Shop/1', 'myshopifyDomain': cache.DOMAIN,
                             'metafield': self.field}}
        self.assertEqual(query, cache.WRITE)
        item, = variables['fields']
        self.assertEqual(item['ownerId'], 'gid://shopify/Shop/1')
        self.assertEqual((item['namespace'], item['key']), ('sports_cave', 'public_review_summary'))
        self.assertEqual(item['compareDigest'], self.field['compareDigest'] if self.field else None)
        if self.conflict:
            return {'metafieldsSet': {'userErrors': [{'code': 'STALE_OBJECT'}], 'metafields': []}}
        self.writes.append(json.loads(item['value']))
        self.field = {**item, 'compareDigest': 'v' + str(len(self.writes))}
        return {'metafieldsSet': {'userErrors': [], 'metafields': [self.field]}}

    def run_at(self, now):
        self.sync.tick(self.store, now, self.client)

    def test_published_changes_only_and_corrections(self):
        self.run_at(0)
        self.run_at(1)
        self.run_at(15)
        self.assertEqual(self.client.return_value.query.call_count, 2)
        for i, (count, total) in enumerate([(3, 14), (3, 13), (2, 8), (0, 0)]):
            self.store.q.return_value = {'published': count, 'published_rating': total}
            self.run_at(30 + i * 15)
        self.assertEqual(self.writes, [{'count': 2, 'average': 4.5},
                                      {'count': 3, 'average': 14/3},
                                      {'count': 3, 'average': 13/3},
                                      {'count': 2, 'average': 4.0},
                                      {'count': 0, 'average': None}])

    def test_restart_reconciliation_and_repair(self):
        self.run_at(0)
        self.sync = cache.SummarySync()
        self.run_at(25)
        self.assertEqual(len(self.writes), 1)
        self.field = None
        self.run_at(930)
        self.assertEqual(self.writes, [self.writes[0]] * 2)

    def test_conflict_and_outage_preserve_last_success(self):
        self.run_at(0)
        self.store.q.return_value = {'published': 3, 'published_rating': 13}
        self.conflict = True
        self.run_at(15)
        self.assertEqual(self.sync.last, self.writes[0])
        self.client.side_effect = TimeoutError()
        self.run_at(30)
        self.assertEqual(len(self.writes), 1)
        self.client.side_effect = None
        self.conflict = False
        self.run_at(45)
        self.assertEqual(len(self.writes), 1)
        self.run_at(60)
        self.assertEqual(self.writes[-1]['count'], 3)

    def test_fresh_data_after_read_and_no_blank_overwrites(self):
        self.store.q.side_effect = [self.store.q.return_value, {'published': 4, 'published_rating': 20},
                                    None, {'published': 2, 'published_rating': 11}, TimeoutError()]
        for t in (0, 15, 30, 45):
            self.run_at(t)
        self.assertEqual(self.writes, [{'count': 4, 'average': 5}])

    def test_wrong_shop_and_local_calls_never_write(self):
        self.client.return_value.query.side_effect = None
        self.client.return_value.query.return_value = {'shop': {'myshopifyDomain': 'other.myshopify.com'}}
        self.run_at(0)
        self.assertIsNone(self.sync.last)
        self.assertEqual(self.client.return_value.query.call_count, 1)
        with patch.object(cache._sync, 'tick') as sync, patch.dict(os.environ, {}, clear=True):
            cache.tick(self.store)
            os.environ['RENDER_SERVICE_ID'] = cache.WORKER
            cache.tick(Mock(connect=object()))
            sync.assert_not_called()
            cache.tick(self.store)
            sync.assert_called_once()
