"""Keep one public Shopify summary in sync with the OS published totals."""
import json
import logging
import os
import time

from crm_shopify import Shopify

WORKER = 'srv-d9ujm9navr4c73amurgg'
DOMAIN = 'sportscave-nb.myshopify.com'
READ = '''query ReviewCache {
  shop {
    id myshopifyDomain
    metafield(namespace:"sports_cave",key:"public_review_summary") { type value compareDigest }
  }
}'''
WRITE = '''mutation SetReviewCache($fields:[MetafieldsSetInput!]!) {
  metafieldsSet(metafields:$fields) {
    metafields { key value }
    userErrors { code }
  }
}'''
LOG = logging.getLogger(__name__)
LOG.setLevel(logging.INFO)


def published(store):
    row = store.q("""SELECT published, published_rating
        FROM sc_review_totals WHERE scope='all' AND EXISTS (
          SELECT 1 FROM sc_review_settings
          WHERE key='display' AND value->'enabled'='true'::jsonb
        )""", one=True)
    if not row:
        return None
    count, total = row['published'], row['published_rating']
    if type(count) is not int or type(total) is not int or not 0 <= count <= total <= count * 5:
        raise ValueError('Invalid review totals')
    return {'count': count, 'average': total / count if count else None}


class SummarySync:
    def __init__(self):
        self.due = self.verify = 0
        self.last = None
        self.backoff = 15

    def tick(self, store, now, client=Shopify):
        if now < self.due:
            return
        self.due = now + 15
        try:
            data = published(store)
            if data is None or (data == self.last and now < self.verify):
                return
            api = client()
            api.optional_deadline = time.monotonic() + 7
            shop = api.query(READ, {}, 'review-cache-read', fresh=True)['shop']
            if shop['myshopifyDomain'] != DOMAIN:
                raise ValueError('Unexpected review store')
            field = shop['metafield']
            if field is not None and field['type'] != 'json':
                raise ValueError('Unexpected summary type')
            # Read again after obtaining the digest to fence overlapping deployments.
            data = published(store)
            if data is None:
                return
            if field is None or json.loads(field['value']) != data:
                item = {'ownerId': shop['id'], 'namespace': 'sports_cave',
                        'key': 'public_review_summary', 'type': 'json',
                        'value': json.dumps(data, separators=(',', ':')),
                        'compareDigest': field['compareDigest'] if field else None}
                result = api.query(WRITE, {'fields': [item]}, 'review-cache-write', fresh=True)['metafieldsSet']
                if result['userErrors'] or len(result['metafields'] or []) != 1:
                    raise ValueError('Review cache write rejected')
                saved = result['metafields'][0]
                if saved['key'] != item['key'] or json.loads(saved['value']) != data:
                    raise ValueError('Unexpected review cache response')
                LOG.info('review_summary_synced count=%d', data['count'])
            else:
                LOG.info('review_summary_verified count=%d', data['count'])
            self.last, self.verify, self.backoff = data, now + 900, 15
        except Exception as exc:
            self.verify = 0
            self.due = now + self.backoff
            self.backoff = min(300, self.backoff * 2)
            LOG.warning('review_summary_sync_failed type=%s', type(exc).__name__)


_sync = SummarySync()


def tick(store):
    if os.environ.get('RENDER_SERVICE_ID') == WORKER and store.connect is None:
        _sync.tick(store, time.monotonic())
