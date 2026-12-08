"""Each intentional capture crosses the real API/SQL/worker path with mock Dropbox."""
import json
import os
import uuid
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import wall_preview_crm_api as api
import wall_preview_crm_store as store
import wall_preview_archive as worker
from wall_preview_identity import capture_folder
from tests import test_wall_preview_archive_recovery as recovery
from tests import test_wall_preview_crm_v2 as fixture


class FolderTests(unittest.TestCase):
    def test_identity_product_and_session_separation(self):
        root = '/Sportscave Team Folder'
        row = {'session_id': str(uuid.uuid4()), 'product_id': '123', 'product_handle': 'kobe-vs-jordan',
               'customer_email': 'nathan-baker@live.com.au'}
        first = capture_folder(row, root, '03_ASSETS/11 Wall Preview Inbox')
        self.assertIn('/nathan-baker@live.com.au/kobe-vs-jordan-', first)
        self.assertNotEqual(first, capture_folder(dict(row, product_id='456'),root,'03_ASSETS/11 Wall Preview Inbox'))
        anon = dict(row, customer_email='')
        self.assertIn('/Anonymous/'+row['session_id']+'/', capture_folder(anon,root,'inbox'))
        self.assertNotEqual(capture_folder(anon,root,'inbox'),capture_folder(dict(anon,session_id=str(uuid.uuid4())),root,'inbox'))


@unittest.skipUnless(os.getenv('CRM_TEST_POSTGRES') == '1', 'Disposable loopback PostgreSQL required')
class CaptureTests(unittest.TestCase):
    setUpClass = classmethod(fixture.DatabaseTests.setUpClass.__func__)
    setUp = recovery.RecoveryTests.setUp
    tearDown = fixture.DatabaseTests.tearDown
    put = recovery.RecoveryTests.put
    move = recovery.RecoveryTests.move
    read = recovery.RecoveryTests.read
    fail = recovery.RecoveryTests.fail

    def capture(self, product='123', color='red', email='collector@example.test', event_id=None, permission=None, subscribed=True, signup=False):
        from datetime import datetime, timezone
        params = {'client_preview_id':event_id or str(uuid.uuid4()), 'session_id':self.data['session_id'],
                  'capture_mode':'save_event','downloaded_at':datetime.now(timezone.utc).isoformat(),'finished_composite':'1','product_id':product,'variant_id':'456',
                  'product_handle':'product-'+product,'product_title':'Product '+product,
                  'product_url':'https://sportscaveshop.com/products/product-'+product,
                  'customer_email':email,'customer_name':'', 'unit':'cm'}
        if permission is not None:
            params.update(image_reuse_allowed='1' if permission else '0', reuse_consent_source='wall_preview_download_checkbox')
        if signup:
            params['signup_requested']='1'
        identity = dict(self.data['identity'],customer_email=email,customer_name='',identity_source='email_capture',
                        shopify_customer_id='gid://shopify/Customer/42' if subscribed else '',
                        email_marketing_state='SUBSCRIBED' if subscribed else 'NOT_SUBSCRIBED')
        with patch.object(api.identity,'resolve',return_value=identity):
            response = api.save(SimpleNamespace(query_params=params),fixture.jpeg(color),'image/jpeg',{})
        self.assertEqual(response.status_code,200,response.body)
        return json.loads(response.body)

    def drain(self):
        while worker.tick():
            pass

    def test_identified_same_product_every_image_retained_latest_is_newest(self):
        rows = [self.capture(color=color) for color in ('red','green','blue')]
        self.drain()
        self.assertEqual(len(self.files),3)
        self.assertEqual(len({r['preview_id'] for r in rows}),3)
        self.assertEqual(self.files[self.read(rows[-1]['preview_id'])['dropbox_path']]['image'],fixture.jpeg('blue'))
        with self.Adapter() as cur:
            cur.execute('SELECT id FROM wall_previews ORDER BY received_at DESC LIMIT 1')
            self.assertEqual(str(cur.fetchone()['id']),rows[-1]['preview_id'])
            cur.execute("SELECT count(*) n FROM wall_preview_events WHERE event_name='WallPreviewStarted'")
            self.assertEqual(cur.fetchone()['n'],0)  # Saving again does not invent another open.

    def test_multiple_products_and_return_to_first(self):
        rows=[self.capture(product=p) for p in ('1','2','3','4','1')]
        self.drain();self.assertEqual(len(self.files),5)
        self.assertEqual(len({self.read(r['preview_id'])['customer_folder'] for r in rows}),4)

    def test_rapid_identical_saves_and_exact_request_retry(self):
        rows=[self.capture() for _ in range(12)]
        retry=self.capture(event_id=rows[0]['client_preview_id'])
        self.assertTrue(retry['duplicate']);self.assertEqual(retry['preview_id'],rows[0]['preview_id'])
        self.drain();self.assertEqual(len(self.files),12)
        self.capture(event_id=rows[0]['client_preview_id']);self.assertFalse(worker.tick())

    def test_failed_save_does_not_block_new_capture_or_recovery(self):
        first=self.capture()
        with patch.object(worker,'_upload',side_effect=RuntimeError('mock Dropbox outage')):
            self.assertTrue(worker.tick(first['preview_id']))
        self.assertFalse(self.read(first['preview_id'])['dropbox_file_id'])
        second=self.capture();self.drain();self.assertEqual(len(self.files),1)
        self.fail(first['preview_id'])
        again=self.capture(event_id=first['client_preview_id'])
        self.assertEqual(again['preview_id'],first['preview_id'])
        self.drain();self.assertEqual(len(self.files),2)
        self.assertTrue(self.read(second['preview_id'])['dropbox_file_id'])

    def test_reused_event_cannot_replace_product_or_image(self):
        first=self.capture()
        with self.assertRaises(AssertionError):
            self.capture(product='other',event_id=first['client_preview_id'])
        self.drain();self.assertEqual(len(self.files),1)

    @patch.dict(os.environ,{'WALL_PREVIEW_AUTOMATION_ENABLED':'1'})
    def test_enrolled_once_per_customer_product_and_purchase_cancels_all(self):
        first=self.capture(permission=True)
        self.capture(color='green')
        self.drain()
        self.assertEqual(len(self.files),2)
        self.assertFalse(self.read(first['preview_id'])['marketing_permission'])
        with self.Adapter() as cur:
            cur.execute('''SELECT kind,state,EXTRACT(EPOCH FROM (due_at-
                (p.attribution->>'downloaded_at')::timestamptz))/3600 AS hours
                FROM wall_preview_email_jobs j JOIN wall_previews p ON p.id=j.preview_id''')
            self.assertEqual({j['kind']:int(float(j['hours'])) for j in cur.fetchall()},{'24h':24,'48h':48,'7d':168})
        order={'id':789,'email':'collector@example.test','line_items':[{'product_id':999}]}
        self.assertEqual(store.correlate_order(order),0)
        order['line_items']=[{'product_id':123,'variant_id':987}]
        self.assertEqual(store.correlate_order(order),2)  # Different variant, same product; no preview properties.
        with self.Adapter() as cur:
            cur.execute('SELECT DISTINCT state,reason FROM wall_preview_email_jobs')
            self.assertEqual(cur.fetchall(),[{'state':'suppressed','reason':'purchased'}])

    @patch.dict(os.environ,{'WALL_PREVIEW_AUTOMATION_ENABLED':'1'})
    def test_archive_without_subscription_and_queue_pending_signup(self):
        private=self.capture(subscribed=False)
        pending=self.capture(subscribed=False,signup=True)
        self.drain()
        self.assertEqual(len(self.files),2)
        self.assertFalse(self.read(private['preview_id'])['marketing_permission'])
        with self.Adapter() as cur:
            cur.execute('SELECT DISTINCT preview_id FROM wall_preview_email_jobs')
            self.assertEqual([str(r['preview_id']) for r in cur.fetchall()],[pending['preview_id']])

    @patch.dict(os.environ,{'WALL_PREVIEW_AUTOMATION_ENABLED':'1'})
    def test_worker_sends_preview_and_product_then_stops_after_purchase(self):
        from unittest.mock import Mock
        import wall_preview_email as delivery

        first=self.capture()
        pid=first['preview_id']
        with self.Adapter() as cur:
            cur.execute("UPDATE wall_preview_email_jobs SET due_at=now()-interval '1 minute' WHERE kind='24h'")
        provider=Mock()
        with patch.object(delivery,'Config'),patch.object(delivery,'configured',return_value=True), \
             patch.object(delivery,'followup_eligibility',return_value=('https://shopify.example/unsubscribe','')), \
             patch.object(delivery,'Resend',return_value=provider):
            self.assertTrue(delivery.tick())
            mail=provider.send.call_args.args[1]
            self.assertEqual(mail['subject'],'Ready to make it yours?')
            self.assertIn('/wall-preview/',mail['html'])
            self.assertIn('/products/product-123?variant=456',mail['html'])
            self.assertIn('Unsubscribe',mail['html'])
            store.correlate_order({'id':99,'customer':{'id':42},'line_items':[{'product_id':123}]})
            with self.Adapter() as cur:
                cur.execute("UPDATE wall_preview_email_jobs SET due_at=now()-interval '1 minute' WHERE preview_id=%s",(pid,))
            self.assertFalse(delivery.tick())
            self.assertEqual(provider.send.call_count,1)


class PurchaseFallbackTests(unittest.TestCase):
    def test_paid_matching_product_detected_on_next_order_line_page(self):
        from datetime import datetime, timezone
        from unittest.mock import Mock
        from wall_preview_email import purchased_product

        since=datetime(2026,11,10,tzinfo=timezone.utc)
        shop=Mock()
        first_page={'nodes':[{'product':{'id':'gid://shopify/Product/999'}}],
                    'pageInfo':{'hasNextPage':True,'endCursor':'next'}}
        order={'id':'gid://shopify/Order/22','createdAt':'2026-11-11T00:00:00Z',
               'cancelledAt':None,'fullyPaid':True,'lineItems':first_page}
        shop.orders.return_value={'nodes':[order],'pageInfo':{'hasNextPage':False}}
        shop.line_page.return_value={'nodes':[{'product':{'id':'gid://shopify/Product/123'}}],
                                     'pageInfo':{'hasNextPage':False}}
        self.assertTrue(purchased_product(shop,'gid://shopify/Customer/42','123',since))
        self.assertFalse(purchased_product(shop,'gid://shopify/Customer/42','456',since))
