"""Disposable loopback PostgreSQL and mocked Shopify/Resend only."""
from copy import deepcopy
from datetime import timedelta
import os
import unittest
import uuid
from unittest.mock import Mock,patch
from crm_automation_definition import new_flow,validate,email_step,status
from crm_automation_store import AutomationStore
from crm_automation_runtime import enter,advance,process_event,render
from crm_automation_home_data import counts,rows,delivery_summary,step_metrics
from crm_engine import Engine
from crm_logic import now,recipient_hash,date
from tests.crm_db_fixture import connect
from tests.test_crm import ADMIN
from tests.test_crm_send_flow import LIVE,CFG
from tests.test_crm_simple_editor import document
# Load the recipient helper before setUp patches its imported Shopify authority.
# Otherwise an initial lazy import can retain a test mock across other suites.
import crm_test_recipient


class DefinitionTests(unittest.TestCase):
    def test_no_artificial_email_limit_and_unique_duplicate_ids(self):
        flow=new_flow();flow['emails']=[email_step(document(),i*60) for i in range(60)]
        self.assertEqual(len(validate(flow)['emails']),60)
        flow['emails'][1]['step_id']=flow['emails'][0]['step_id']
        with self.assertRaises(ValueError):validate(flow)
    def test_invalid_rules_delays_trigger_and_reentry_fail_closed(self):
        for field,value in (('trigger','fake'),('reentry_days',1),('rules',[{'field':'email','condition':'is','value':'private'}])):
            f=new_flow();f[field]=value
            with self.assertRaises(ValueError):validate(f)
        for delay in (-1,1.5,True,365*86400+1):
            f=new_flow();f['emails'][0]['delay_seconds']=delay
            with self.assertRaises(ValueError):validate(f)


@unittest.skipUnless(os.getenv('CRM_TEST_POSTGRES')=='1','Disposable PostgreSQL required')
class NativeAutomationTests(unittest.TestCase):
    def test_claimed_send_rechecks_rescheduled_deadline_before_submission(self):
        a=self.published();j=self.enroll(a);advance(self.engine,self.due(j))
        receipt=self.store.q('SELECT * FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)
        claimed=self.store.claim_send(send_id=receipt['id'])
        self.store.q("UPDATE crm_automation_enrollments SET next_due_at=now()+interval '1 hour' WHERE id=%s",(j['id'],))
        self.assertIsNone(self.store.begin_send(claimed,'fixture',claimed['recipient_hash']))
        self.provider.send.assert_not_called()

    def test_two_workers_cannot_claim_or_send_the_same_due_step(self):
        from concurrent.futures import ThreadPoolExecutor
        a=self.published();j=self.enroll(a);advance(self.engine,self.due(j))
        receipt=self.store.q('SELECT * FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims=list(pool.map(lambda _:AutomationStore(connect).claim_send(send_id=receipt['id']),range(2)))
        self.assertEqual(sum(c is not None for c in claims),1)
        self.store.q("UPDATE crm_marketing_sends SET lease_until=now()-interval '1 second' WHERE id=%s",(receipt['id'],))
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _:self.engine.send_one(send_id=receipt['id']),range(2)))
        self.provider.send.assert_called_once()

    def test_flow_retry_known_rejection_reuses_receipt_and_never_replays_uncertain(self):
        from email_service import EmailDeliveryError
        a=self.published();j=self.enroll(a);advance(self.engine,self.due(j))
        self.provider.send.side_effect=EmailDeliveryError('Rejected fixture',status_code=422)
        self.engine.send_one()
        receipt=self.store.q('SELECT * FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)
        self.assertEqual(receipt['status'],'FAILED')
        self.store.retry_delivery(ADMIN,a['id'],receipt['id'])
        self.provider.send.side_effect=lambda *a,**k:str(uuid.uuid4())
        self.engine.send_one()
        accepted=self.store.q('SELECT * FROM crm_marketing_sends WHERE id=%s',(receipt['id'],),True)
        self.assertEqual(accepted['status'],'ACCEPTED');self.assertEqual(accepted['idempotency_key'],receipt['idempotency_key'])
        with self.assertRaises(ValueError):self.store.retry_delivery(ADMIN,a['id'],receipt['id'])
        self.store.q("UPDATE crm_marketing_sends SET status='UNCERTAIN',provider_email_id=NULL WHERE id=%s",(receipt['id'],))
        with self.assertRaises(ValueError):self.store.retry_delivery(ADMIN,a['id'],receipt['id'])

    def test_short_wait_respects_smart_sending_without_stopping_sequence(self):
        a=self.published();j=self.enroll(a);advance(self.engine,self.due(j))
        with patch('crm_workspace_store.WorkspaceRecords.frequency_blocked',return_value=True):self.engine.send_one()
        receipt=self.store.q('SELECT * FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)
        self.assertEqual(receipt['status'],'PENDING');self.assertEqual(receipt['error_code'],'smart_sending_deferred')
        self.assertGreater(date(receipt['due_at']),now());self.provider.send.assert_not_called()

    def test_resume_spreads_overdue_enrollments_and_preserves_32_sent_receipts(self):
        a=self.published();template=a['steps'][0]
        self.store.q('''INSERT INTO crm_automation_enrollments(automation_id,shopify_customer_id,trigger_shopify_id,trigger_key,trigger_at,steps,next_due_at)
          SELECT %s,'fixture-history-'||i,'fixture-history-'||i,'fixture-history-'||i,now(),%s::jsonb,now()-interval '1 day' FROM generate_series(1,32) i''',
          (a['id'],__import__('json').dumps(a['steps'])))
        self.store.q('''INSERT INTO crm_marketing_sends(idempotency_key,shopify_customer_id,recipient_hash,template_id,template_version,enrollment_id,step_index,status,provider_email_id)
          SELECT 'history:'||id,shopify_customer_id,'fixture',%s,%s,id,0,'ACCEPTED','fixture-'||id FROM crm_automation_enrollments WHERE automation_id=%s''',
          (template['template_id'],template['template_version'],a['id']))
        before=self.store.q('SELECT id,steps FROM crm_automation_enrollments WHERE automation_id=%s ORDER BY id',(a['id'],))
        self.store.lifecycle(ADMIN,a['id'],'pause');self.store.lifecycle(ADMIN,a['id'],'resume')
        self.assertEqual(self.store.q('SELECT id,steps FROM crm_automation_enrollments WHERE automation_id=%s ORDER BY id',(a['id'],)),before)
        self.assertEqual(step_metrics(self.store,a['id'])[0]['sent'],32)
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_automation_enrollments WHERE automation_id=%s AND next_due_at<=now()',(a['id'],),True)['n'],5)

    def test_flow_builder_disabled_removed_steps_keep_existing_publication_history(self):
        a=self.published(delays=(0,86400));j=self.enroll(a);old=deepcopy(j['steps'])
        flow=deepcopy(a['config']['draft']);flow['emails'].pop(0)
        flow['emails'].append(email_step(document(),3600));flow['emails'][-1]['enabled']=False
        a=self.store.save_flow(ADMIN,a['id'],a['name'],flow,a['config']['revision'])
        a=self.store.publish(ADMIN,a['id'],a['config']['revision'],env=LIVE)
        self.assertEqual(len(a['steps']),1)
        advance(self.engine,self.due(j));self.engine.send_one()
        self.provider.send.assert_not_called()  # Removed email cannot send; next email retains its delay.
        current=self.store.q('SELECT * FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)
        self.assertEqual(current['current_step'],1)
        self.assertEqual([s['step_id'] for s in current['steps']],[s['step_id'] for s in old])
        advance(self.engine,self.due(j));self.engine.send_one()
        self.provider.send.assert_called_once()
        self.assertEqual(step_metrics(self.store,a['id'])[0]['sent'],1)

    def test_new_checkout_defaults_do_not_change_existing_flow_or_send_history(self):
        a=self.store.create(ADMIN,'abandoned');self.created.append(str(a['id']))
        self.assertEqual([s['delay_seconds'] for s in a['config']['draft']['emails']],[7200,86400,172800])
        self.assertEqual(len({s['step_id'] for s in a['config']['draft']['emails']}),3)
        self.assertEqual(a['status'],'DRAFT')
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_automation_enrollments WHERE automation_id=%s',(a['id'],),True)['n'],0)

    def test_native_winback_polling_dedup_and_purchase_exit(self):
        from tests.crm_publication_fixture import ready
        ready(self.store)
        a=self.published('win_back');self.customer['numberOfOrders']=1
        self.customer['lastOrder']={'id':'gid://shopify/Order/100','createdAt':(now()-timedelta(days=181)).isoformat()}
        self.shop.customers.return_value={'nodes':[deepcopy(self.customer)],'pageInfo':{'hasNextPage':False}}
        self.clock=now()+timedelta(seconds=1)
        from crm_automation_runtime import reconcile
        reconcile(self.engine,a)
        self.store.set_state('reconcile:inactive:'+str(a['id']),{})
        reconcile(self.engine,a)
        journeys=self.store.q('SELECT * FROM crm_automation_enrollments WHERE automation_id=%s',(a['id'],))
        self.assertEqual(len(journeys),1)
        self.customer['lastOrder']['createdAt']=now().isoformat()
        advance(self.engine,self.due(journeys[0]));self.provider.send.assert_not_called()

    def test_legacy_checkout_send_test_cannot_send_sample_fallback(self):
        from tests.test_crm_checkout_preview_fallback import PreviewFallbackTests
        from crm_campaign_send import send_test
        from tests.crm_fixtures import TestRecipientShop
        a=self.store.create(ADMIN,'abandoned','Legacy preview-only fixture');self.created.append(str(a['id']))
        doc=PreviewFallbackTests().legacy_document();flow=deepcopy(a['config']['draft'])
        flow['emails']=[email_step(doc,0)];a=self.store.save_flow(ADMIN,a['id'],a['name'],flow,1)
        self.store.step_id=flow['emails'][0]['step_id'];self.store.preview_shop=Mock()
        self.store.preview_shop.abandoned_preview.side_effect=RuntimeError('Synthetic unavailable')
        wire=Mock();wire.post.return_value=Mock(status_code=200,json=lambda:{'id':str(uuid.uuid4())})
        editor=self.store.draft(a['id']);operation=str(uuid.uuid4())
        from tests.test_crm_customer_test import fixture,USER
        self.store.preview_shop,_,_,_=fixture();self.store.preview_shop.recent_test_checkouts.return_value={'nodes':[],'pageInfo':{'hasNextPage':False}}
        with self.assertRaisesRegex(ValueError,'No matching'):
            send_test(self.store,USER,editor,'internal@example.test',operation,env=LIVE,session=wire)
        wire.post.assert_not_called()
        saved=self.store.flow(a['id']);self.assertEqual(saved['config']['draft']['emails'][0]['document']['middle_sections'],doc['middle_sections'])
        with self.assertRaisesRegex(ValueError,'Unresolved'):self.store.publish(ADMIN,a['id'],saved['config']['revision'],env=LIVE)

    def test_dynamic_checkout_publication_worker_recipient_isolation_and_recovered_stop(self):
        from tests.test_crm_abandoned_checkout import checkout,native_document
        a=self.store.create(ADMIN,'abandoned','Dynamic checkout local fixture');self.created.append(str(a['id']))
        flow=deepcopy(a['config']['draft']);flow['emails']=[email_step(native_document(),0)]
        a=self.store.save_flow(ADMIN,a['id'],a['name'],flow,1)
        a=self.store.publish(ADMIN,a['id'],a['config']['revision'],env=LIVE)
        bound=checkout(71);bound['customer']['id']=self.customer['id'];bound['createdAt']=(self.clock-timedelta(hours=2)).isoformat()
        self.shop.checkout.return_value=deepcopy(bound);self.shop.orders.return_value={'nodes':[]}
        j=enter(self.engine,a,self.customer['id'],bound['id'],'dynamic-cart-71',self.clock+timedelta(seconds=1))
        advance(self.engine,self.due(j));self.engine.send_one()
        self.provider.send.assert_called_once();sent=self.provider.send.call_args
        self.assertIn('/checkouts/71/',str(sent));self.assertNotIn('/checkouts/1/',str(sent))
        self.shop.abandoned_preview.assert_not_called()
        saved=self.store.flow(a['id']);self.assertEqual(saved['config']['draft']['emails'][0]['document'],flow['emails'][0]['document'])
        second=checkout(72);second['customer']['id']=self.customer['id'];second['createdAt']=bound['createdAt']
        self.customer['id']='gid://shopify/Customer/'+str(uuid.uuid4().int%10**12)
        self.customer['email']=uuid.uuid4().hex+'@example.test';second['customer']['id']=self.customer['id']
        self.shop.checkout.return_value=second
        j=enter(self.engine,a,self.customer['id'],second['id'],'dynamic-cart-72',self.clock+timedelta(days=31))
        second['completedAt']=now().isoformat();self.shop.checkout.return_value=second
        advance(self.engine,self.due(j));self.engine.send_one()
        self.provider.send.assert_called_once()
        self.assertEqual(self.store.q('SELECT status FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)['status'],'RECOVERED')

    def test_dynamic_checkout_manual_test_recipient_owned_links_without_draft_data(self):
        from tests.test_crm_abandoned_checkout import checkout,native_document
        from crm_campaign_send import send_test
        from tests.crm_fixtures import TestRecipientShop
        a=self.store.create(ADMIN,'abandoned','Checkout test local fixture');self.created.append(str(a['id']))
        flow=deepcopy(a['config']['draft']);flow['emails']=[email_step(native_document(),0)]
        a=self.store.save_flow(ADMIN,a['id'],a['name'],flow,1);self.store.step_id=flow['emails'][0]['step_id']
        from tests.test_crm_customer_test import fixture,USER
        self.store.preview_shop,cart,customer,evidence=fixture()
        editor=self.store.draft(a['id']);operation=str(uuid.uuid4());wire=Mock()
        wire.post.return_value=Mock(status_code=200,json=lambda:{'id':str(uuid.uuid4())})
        with patch('crm_resend_marketing._audit',return_value=True),patch('crm_test_checkout.contact_record',return_value=evidence):
            send_test(self.store,USER,editor,'internal@example.test',operation,env=LIVE,session=wire)
            send_test(self.store,USER,editor,'internal@example.test',operation,env=LIVE,session=wire)
        wire.post.assert_called_once();self.store.preview_shop.recent_test_checkouts.assert_called_once_with(after=None)
        self.store.preview_shop.abandoned_preview.assert_not_called()
        payload=wire.post.call_args.kwargs['json'];self.assertNotIn('Recovery action disabled',payload['html'])
        self.assertIn('/checkouts/83/',str(payload));self.assertIn('A$199.50',payload['html'])
        saved=self.store.flow(a['id'])['config']['draft']['emails'][0]['document']
        self.assertNotIn('/checkouts/83/',str(saved));self.assertTrue(any(s['type']=='abandoned_checkout_products' for s in saved['middle_sections']))

    def setUp(self):
        self.store=AutomationStore(connect);self.clock=now();self.created=[]
        from tests.crm_publication_fixture import ready
        ready(self.store)
        self.addCleanup(lambda:self.store.q("UPDATE crm_automations SET status='PAUSED' WHERE id=ANY(%s::uuid[])",(self.created,)))
        self.guard=patch('requests.sessions.Session.request',side_effect=AssertionError('External network forbidden'))
        self.guard.start();self.addCleanup(self.guard.stop)
        self.env=patch.dict(os.environ,LIVE);self.env.start();self.addCleanup(self.env.stop)
        self.settings=patch.object(self.store,'render_settings',return_value=deepcopy(CFG));self.settings.start();self.addCleanup(self.settings.stop)
        self.customer={'id':'gid://shopify/Customer/'+str(uuid.uuid4().int%10**12),'email':uuid.uuid4().hex+'@example.test',
          'firstName':'Fixture','emailMarketingConsent':{'marketingState':'SUBSCRIBED','consentUpdatedAt':self.clock.isoformat()},
          'defaultAddress':{'countryCodeV2':'AU'},'numberOfOrders':0,'lastOrder':None,
          'unsubscribeUrl':'https://example.test/unsubscribe/fixture'}
        self.shop=Mock();self.shop.customer.side_effect=lambda *a,**k:deepcopy(self.customer)
        self.shop.orders.return_value={'nodes':[]}
        self.shop.checkout.return_value={'id':'gid://shopify/AbandonedCheckout/123','customer':deepcopy(self.customer),
            'createdAt':self.clock.isoformat(),'updatedAt':self.clock.isoformat(),'completedAt':None,
            'abandonedCheckoutUrl':'https://fixture.myshopify.com/checkouts/fixture-token/recover',
            'lineItems':{'nodes':[{'title':'Fixture artwork','quantity':1}]}}

        self.provider=Mock();self.provider.suppressed.return_value=False;self.provider.send.side_effect=lambda *a,**k:str(uuid.uuid4())
        from crm_resend import Config
        self.engine=Engine(self.store,self.shop,self.provider,Config(LIVE),clock=lambda:self.clock)
        self.native_url=patch('crm_native_unsubscribe.native_unsubscribe_url',return_value='https://example.test/unsubscribe/fixture')
        self.native_url.start();self.addCleanup(self.native_url.stop)
    def published(self,kind='welcome',delays=(0,)):
        a=self.store.create(ADMIN,kind,'Automation '+uuid.uuid4().hex)
        self.created.append(str(a['id']))
        flow=deepcopy(a['config']['draft']);flow['emails']=[email_step(document(),d) for d in delays]
        if kind=='abandoned':
            for step in flow['emails']:step['document']['custom_html']+='<a href="SC_CHECKOUT_RECOVERY_URL">Return to checkout</a>'
        for s in flow['emails']:s['document']['copy_reviewed']=True
        a=self.store.save_flow(ADMIN,a['id'],a['name'],flow,1)
        return self.store.publish(ADMIN,a['id'],a['config']['revision'],env=LIVE)
    def enroll(self,a,key=None):
        self.clock=now()+timedelta(seconds=1)
        return enter(self.engine,a,self.customer['id'],self.customer['id'],key or str(uuid.uuid4()),self.clock)
    def due(self,j):
        self.store.q('UPDATE crm_automation_enrollments SET next_due_at=%s WHERE id=%s',(now()-timedelta(seconds=1),j['id']))
        self.clock=now()+timedelta(seconds=1)
        return self.store.q('SELECT * FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)
    def test_publish_freezes_versions_and_does_not_enqueue_or_enroll(self):
        before=self.store.q('SELECT count(*) n FROM crm_marketing_sends',one=True)['n']
        a=self.published(delays=(0,86400));self.assertEqual(a['status'],'ACTIVE')
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_marketing_sends',one=True)['n'],before)
        j=self.enroll(a);old=deepcopy(j['steps']);flow=deepcopy(a['config']['draft']);flow['emails'][1]['document']['content']['subject']='New version'
        saved=self.store.save_flow(ADMIN,a['id'],a['name'],flow,a['config']['revision'])
        newer=self.store.publish(ADMIN,a['id'],saved['config']['revision'],env=LIVE)
        self.assertEqual(newer['config']['published_version'],2)
        self.assertEqual(self.store.q('SELECT steps FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)['steps'],old)
        content=self.store.template(old[1]['template_id'],old[1]['template_version'])
        self.assertNotEqual(content['document']['content']['subject'],'New version')
    def test_future_only_idempotency_once_and_rules(self):
        a=self.published();past=date(a['activated_at'])-timedelta(seconds=1)
        self.assertIsNone(enter(self.engine,a,self.customer['id'],self.customer['id'],'historic',past))
        j=self.enroll(a,'source-event');self.assertIsNotNone(j)
        self.assertIsNone(self.enroll(a,'source-event'));self.assertIsNone(self.enroll(a,'another-event'))
        other=self.published();f=deepcopy(other['config']['draft']);f['rules']=[{'field':'market','condition':'is','value':'NZ'}]
        other=self.store.save_flow(ADMIN,other['id'],other['name'],f,other['config']['revision']);other=self.store.publish(ADMIN,other['id'],other['config']['revision'],env=LIVE)
        self.assertIsNone(self.enroll(other))
    def test_pause_prevents_entry_claim_and_submission_resume_preserves_wait(self):
        a=self.published(delays=(0,86400));j=self.enroll(a);advance(self.engine,self.due(j))
        receipt=self.store.q('SELECT * FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)
        self.store.lifecycle(ADMIN,a['id'],'pause')
        self.assertIsNone(self.enroll(a));self.assertIsNone(self.store.claim_send())
        self.store.lifecycle(ADMIN,a['id'],'resume')
        self.assertIsNotNone(self.store.claim_send())
        self.assertEqual(self.store.flow(a['id'])['status'],'ACTIVE')

    def test_resume_due_claim_uses_database_clock_despite_application_skew(self):
        a=self.published(delays=(0,86400));j=self.enroll(a);advance(self.engine,self.due(j))
        # Deterministic reproduction of the intermittent immediate-claim failure:
        # lifecycle used Python time while queue claims use PostgreSQL now().
        with patch('crm_automation_store.now',return_value=now()+timedelta(seconds=2)):
            self.store.lifecycle(ADMIN,a['id'],'pause')
            self.store.lifecycle(ADMIN,a['id'],'resume')
        self.assertIsNotNone(self.store.claim_send())
    def test_step_progression_delay_restart_and_duplicate_execution(self):
        a=self.published(delays=(0,3600));j=self.enroll(a);j=self.due(j)
        advance(self.engine,j);advance(self.engine,j)
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)['n'],1)
        self.assertTrue(self.engine.send_one());self.provider.send.assert_called_once()
        from crm_resend import Config
        restarted=Engine(AutomationStore(connect),self.shop,self.provider,Config(LIVE),clock=lambda:self.clock)
        advance(restarted,self.due(j));fresh=self.store.q('SELECT * FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)
        self.assertEqual(fresh['current_step'],1);self.assertGreater(date(fresh['next_due_at']),self.clock)
        advance(restarted,fresh)
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)['n'],1)
        advance(restarted,self.due(j))
        # Age the first receipt in this disposable database so the initial
        # and locked Smart Sending checks both see an expired restriction.
        self.store.q("UPDATE crm_marketing_sends SET first_submitted_at=now()-interval '8 days' WHERE enrollment_id=%s AND status='ACCEPTED'",(j['id'],))
        self.assertTrue(restarted.send_one())
        advance(restarted,self.due(j))
        self.assertEqual(self.provider.send.call_count,2)
        state=self.store.q('SELECT status,stop_reason FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)
        self.assertEqual(state,{'status':'ACTIVE','stop_reason':'awaiting_published_stage'})
    def test_unsubscribe_and_suppression_before_due_step_blocks_transport(self):
        for suppress in (False,True):
            a=self.published();j=self.enroll(a);advance(self.engine,self.due(j))
            if suppress:self.store.suppress(recipient_hash(self.customer['email']),self.customer['id'],'manual_unsubscribe','fixture')
            else:self.customer['emailMarketingConsent']['marketingState']='UNSUBSCRIBED'
            self.engine.send_one();self.provider.send.assert_not_called()
            self.customer['emailMarketingConsent']['marketingState']='SUBSCRIBED'
    def test_abandoned_checkout_completed_stops_remaining_steps(self):
        a=self.published('abandoned');j=self.enroll(a);self.shop.checkout.return_value={'completedAt':now().isoformat()}
        advance(self.engine,self.due(j));self.provider.send.assert_not_called()
        self.assertEqual(self.store.q('SELECT status FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)['status'],'RECOVERED')
    def test_archive_delete_tombstone_preserves_receipts(self):
        a=self.published();j=self.enroll(a)
        with self.assertRaises(ValueError):self.store.lifecycle(ADMIN,a['id'],'delete')
        self.store.lifecycle(ADMIN,a['id'],'pause');self.store.lifecycle(ADMIN,a['id'],'archive');self.store.lifecycle(ADMIN,a['id'],'delete')
        self.assertTrue(self.store.q('SELECT 1 FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True))
        self.assertNotIn(str(a['id']),[str(r['id']) for r in rows(self.store)])
    def test_optimistic_save_and_invalid_publication(self):
        a=self.store.create(ADMIN);f=deepcopy(a['config']['draft']);f['emails'][0]['document']=document()
        a=self.store.save_flow(ADMIN,a['id'],a['name'],f,1)
        f['emails'][0]['document']['content']['subject']='Changed'
        with self.assertRaises(ValueError):self.store.save_flow(ADMIN,a['id'],a['name'],f,1)
        with self.assertRaises(ValueError):self.store.publish(ADMIN,a['id'],a['config']['revision'],env={**LIVE,'CRM_MARKETING_ENABLED':'false'})
    def test_shared_templates_have_same_identity_and_native_snapshots_hidden(self):
        from crm_campaign_store import CampaignStore
        campaign=CampaignStore(connect);t=campaign.save_design(ADMIN,'Shared '+uuid.uuid4().hex,document())
        self.assertIn(str(t['id']),[str(r['id']) for r in self.store.html_library()])
        t2=self.store.save_design(ADMIN,'From automation '+uuid.uuid4().hex,document())
        self.assertIn(str(t2['id']),[str(r['id']) for r in campaign.html_library()])
        a=self.published()
        self.assertNotIn(str(a['steps'][0]['template_id']),[str(r['id']) for r in self.store.templates()])
    def test_verified_events_and_30day_denominator(self):
        a=self.published();j=self.enroll(a);advance(self.engine,self.due(j));self.engine.send_one()
        s=self.store.q('SELECT * FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)
        for event in ('email.delivered','email.clicked','email.opened','email.bounced'):
            self.store.q('INSERT INTO crm_delivery_events(event_id,provider_id,event_type,occurred_at,send_id) VALUES(%s,%s,%s,now(),%s)',(str(uuid.uuid4()),s['provider_email_id'],event,s['id']))
        data=step_metrics(self.store,a['id'])[0]
        self.assertEqual([data[k] for k in ('sent','delivered','opened','clicked','bounced')],[1]*5)
        summary=delivery_summary(self.store,(now()-timedelta(seconds=1),now()+timedelta(seconds=1)))
        self.assertGreater(summary['sent_emails'],0);self.assertGreater(float(summary['bounce_rate']),0)

    def test_signed_welcome_event_requires_new_consent_and_is_idempotent(self):
        a=self.published();self.clock=now()+timedelta(seconds=1)
        self.customer['emailMarketingConsent']['consentUpdatedAt']=self.clock.isoformat()
        event={'topic':'customers_email_marketing_consent/update','related_customer_id':self.customer['id'],'occurred_at':self.clock.isoformat(),'normalized':{'consent_state':'SUBSCRIBED','consent_updated_at':self.clock.isoformat()}}
        process_event(self.engine,event,[a]);process_event(self.engine,event,[a])
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_automation_enrollments WHERE automation_id=%s',(a['id'],),True)['n'],1)
        other=self.published();event['occurred_at']=(self.clock+timedelta(minutes=10)).isoformat()
        process_event(self.engine,event,[other])
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_automation_enrollments WHERE automation_id=%s',(other['id'],),True)['n'],0)

    def test_post_purchase_paid_authority_and_unrelated_event(self):
        a=self.published('post_purchase');self.clock=now()+timedelta(seconds=1)
        order={'id':'gid://shopify/Order/1234','createdAt':self.clock.isoformat(),'customer':{'id':self.customer['id']},'fullyPaid':True,'cancelledAt':None}
        self.shop.order.return_value=order
        event={'topic':'orders/paid','object_id':order['id'],'occurred_at':self.clock.isoformat()}
        process_event(self.engine,{**event,'topic':'segments/update'},[a])
        self.assertFalse(self.store.q('SELECT id FROM crm_automation_enrollments WHERE automation_id=%s',(a['id'],)))
        process_event(self.engine,event,[a]);process_event(self.engine,event,[a])
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_automation_enrollments WHERE automation_id=%s',(a['id'],),True)['n'],1)

    def test_abandoned_reconciliation_is_future_bounded_and_pagination_closed(self):
        from crm_automation_runtime import reconcile
        a=self.published('abandoned');self.clock=now()+timedelta(hours=2)
        from crm_webhooks import receive_shopify
        with patch.dict(os.environ,{'SHOPIFY_STORE_DOMAIN':'fixture.myshopify.com'}):
            receive_shopify(self.store,'checkouts/create',uuid.uuid4().hex,{'token':'native-checkout-token','customer':{'id':self.customer['id']},'created_at':(self.clock-timedelta(hours=1,minutes=1)).isoformat()},self.clock-timedelta(hours=1,minutes=1))
        self.shop.checkouts.return_value={'nodes':[{'id':'gid://shopify/AbandonedCheckout/1','createdAt':(self.clock-timedelta(hours=1,minutes=1)).isoformat(),'customer':{'id':self.customer['id']},'completedAt':None}], 'pageInfo':{'hasNextPage':False,'endCursor':None}}
        self.shop.checkouts.return_value['nodes'][0]['abandonedCheckoutUrl']='https://fixture.myshopify.com/checkouts/native-checkout-token/recover'
        self.store.set_state('checkout-auto-start-v2',{'started_at':str(a['activated_at'])})
        from crm_checkout_analytics import details
        self.shop.checkout.return_value=self.shop.checkouts.return_value['nodes'][0]
        self.shop.checkout.return_value['lineItems']={'nodes':[{'title':'Fixture artwork','quantity':1}]}
        with patch.dict(os.environ,{'SHOPIFY_STORE_DOMAIN':'fixture.myshopify.com'}):
            details(self.store,self.shop.checkout.return_value)
            reconcile(self.engine,a)
        self.shop.checkouts.assert_not_called()
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_automation_enrollments WHERE automation_id=%s',(a['id'],),True)['n'],1)
        newer=self.published('abandoned');self.shop.checkouts.return_value={'nodes':[],'pageInfo':{'hasNextPage':True,'endCursor':None}}
        with patch.dict(os.environ,{'SHOPIFY_STORE_DOMAIN':'fixture.myshopify.com'}):reconcile(self.engine,newer)
        self.shop.checkouts.assert_not_called()

    def test_global_email_templates_and_test_transport_have_no_campaign_draft(self):
        from crm_campaign_send import send_test
        from tests.crm_fixtures import TestRecipientShop
        a=self.store.create(ADMIN);f=deepcopy(a['config']['draft']);f['emails'][0]['document']=document()
        a=self.store.save_flow(ADMIN,a['id'],a['name'],f,1);self.store.step_id=f['emails'][0]['step_id']
        editor=self.store.draft(a['id']);operation=str(uuid.uuid4());wire=Mock()
        wire.post.return_value=Mock(status_code=200,json=lambda:{'id':str(uuid.uuid4())})
        before=self.store.q('SELECT count(*) n FROM crm_campaign_drafts',one=True)['n']
        user={**ADMIN,'email':'internal@example.test'}
        with patch('crm_resend_marketing._audit',return_value=True),patch('crm_shopify.Shopify',return_value=TestRecipientShop()),patch('crm_flow_preview.hydrate',side_effect=lambda state,store,doc,**kw:(doc,{})):
            first=send_test(self.store,user,editor,'internal@example.test',operation,env=LIVE,session=wire)
            second=send_test(self.store,user,editor,'internal@example.test',operation,env=LIVE,session=wire)
        self.assertEqual(first['message_id'],second['message_id']);wire.post.assert_called_once()
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_campaign_drafts',one=True)['n'],before)
        receipt=self.store.q('SELECT * FROM crm_internal_tests WHERE id=%s',(operation,),True)
        self.assertIsNone(receipt['campaign_id']);self.assertEqual(str(receipt['automation_id']),str(a['id']))
        self.assertEqual(str(receipt['automation_step_id']),self.store.step_id)

    def test_size_guard_and_tracking_share_production_renderer(self):
        from crm_campaign_content import render_campaign
        from crm_tracking import send_identity
        from crm_automation_definition import production_document
        a=self.published();content=self.store.template(a['steps'][0]['template_id'],1)
        identity=str(uuid.uuid4());s={'id':identity}
        doc=production_document(content['document']);doc['campaign_key']='auto_'+identity.replace('-','')
        actual=render(content,s,'https://example.test/unsubscribe/fixture')
        expected=render_campaign(doc,CFG,unsubscribe_url='https://example.test/unsubscribe/fixture',production=True,campaign_id=identity,send_id=send_identity(identity))
        self.assertEqual(actual['html'],expected['html']);self.assertIn(send_identity(identity),actual['html'])
        oversized=deepcopy(content);oversized['document']['custom_html']='<p>'+'x'*94700+'</p>'
        with self.assertRaises(ValueError):render(oversized,s,'https://example.test/unsubscribe/fixture')

    def test_canonical_order_attribution_preserves_automation_and_step_identity(self):
        from crm_campaign_attribution import record
        from crm_tracking import campaign_link,send_identity
        from tests.test_crm_production_v2 import order_fixture
        from crm_automation_home_data import orders_summary
        a=self.published();j=self.enroll(a);advance(self.engine,self.due(j));self.engine.send_one()
        s=self.store.q('SELECT * FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)
        order=order_fixture('unused',self.customer['id'],now()+timedelta(minutes=2))
        url=campaign_link('https://www.sportscaveshop.com/products/fixture','auto_'+str(s['id']).replace('-',''),'product',test=False,campaign_id=str(s['id']),send_id=send_identity(s['id']))
        order['customerJourneySummary']['lastVisit']={'occurredAt':(now()+timedelta(minutes=1)).isoformat(),'landingPage':url}
        match=record(self.store,order);self.assertEqual(match['method'],'SHOPIFY_UTM_EXACT')
        row=self.store.q('SELECT * FROM crm_order_attribution WHERE shopify_order_id=%s',(order['id'],),True)
        self.assertIsNone(row['campaign_id']);self.assertEqual(row['evidence']['automation_id'],str(a['id']))
        self.assertEqual(row['evidence']['journey_id'],str(j['id']));self.assertEqual(row['evidence']['step_id'],a['steps'][0]['step_id'])
        order['customerJourneySummary']={'ready':False};record(self.store,order)
        saved=self.store.q('SELECT * FROM crm_order_attribution WHERE shopify_order_id=%s',(order['id'],),True)
        self.assertEqual(saved['evidence'],row['evidence'])
        self.assertGreater(orders_summary(self.store,(now()-timedelta(days=30),now()+timedelta(hours=1)))['orders'],0)

    def test_selected_step_saves_do_not_overwrite_other_emails_or_campaign_drafts(self):
        a=self.published(delays=(0,86400));flow=a['config']['draft']
        before=self.store.q('SELECT count(*) n FROM crm_campaign_drafts',one=True)['n']
        first=deepcopy(flow['emails'][0]['document'])
        self.store.step_id=flow['emails'][1]['step_id'];editor=self.store.draft(a['id'])
        editor['document']['content']['subject']='Only email two changes'
        self.store.save(ADMIN,a['name'],editor['document'],a['id'],editor['version'])
        current=self.store.flow(a['id'])['config']['draft']['emails']
        self.assertEqual(current[0]['document'],first)
        self.assertEqual(current[1]['document']['content']['subject'],'Only email two changes')
        self.store.step_id=flow['emails'][0]['step_id']
        self.assertEqual(self.store.draft(a['id'])['document'],first)
        self.assertEqual(self.store.q('SELECT count(*) n FROM crm_campaign_drafts',one=True)['n'],before)

    def test_pause_between_due_query_and_advance_preserves_journey(self):
        a=self.published();j=self.due(self.enroll(a))
        self.store.lifecycle(ADMIN,a['id'],'pause')
        advance(self.engine,j)
        current=self.store.q('SELECT * FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)
        self.assertEqual(current['status'],'ACTIVE')
        self.assertFalse(self.store.q('SELECT 1 FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True))
        self.provider.send.assert_not_called()

    def test_publish_paused_preserves_remaining_wait_and_frozen_journey(self):
        a=self.published(delays=(86400,));j=self.enroll(a)
        before=date(j['next_due_at']);old=deepcopy(j['steps'])
        self.store.lifecycle(ADMIN,a['id'],'pause')
        # Pause/resume uses the database clock; do not compare host-clock skew.
        resumed_at=date(self.store.q('SELECT now() AS at',one=True)['at'])
        row=self.store.flow(a['id']);row['config']['paused_at']=(resumed_at-timedelta(hours=2)).isoformat()
        self.store.q('UPDATE crm_automations SET config=%s::jsonb WHERE id=%s',(__import__('json').dumps(row['config']),a['id']))
        self.store.publish(ADMIN,a['id'],row['config']['revision'],env=LIVE)
        current=self.store.q('SELECT * FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)
        self.assertEqual(self.store.flow(a['id'])['status'],'PAUSED')
        self.assertEqual(date(current['next_due_at']),before)
        self.store.lifecycle(ADMIN,a['id'],'resume')
        current=self.store.q('SELECT * FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True)
        self.assertGreaterEqual(date(current['next_due_at']),before+timedelta(hours=2))
        self.assertEqual(current['steps'],old)

    def test_reentry_cooldown_remains_serialized_after_completion(self):
        a=self.published();flow=deepcopy(a['config']['draft']);flow['reentry_days']=7
        saved=self.store.save_flow(ADMIN,a['id'],a['name'],flow,a['config']['revision'])
        a=self.store.publish(ADMIN,a['id'],saved['config']['revision'],env=LIVE);j=self.enroll(a)
        self.store.q("UPDATE crm_automation_enrollments SET status='COMPLETED' WHERE id=%s",(j['id'],))
        self.assertIsNone(enter(self.engine,a,self.customer['id'],self.customer['id'],'too-early',self.clock+timedelta(days=6)))
        self.assertIsNotNone(enter(self.engine,a,self.customer['id'],self.customer['id'],'new-event',self.clock+timedelta(days=8)))
        self.assertIsNone(enter(self.engine,a,self.customer['id'],self.customer['id'],'duplicate-active',self.clock+timedelta(days=9)))

    def test_safe_entry_submission_logs_exclude_personal_data_and_content(self):
        a=self.published()
        with self.assertLogs('crm_automation_runtime',level='INFO') as captured:
            j=self.enroll(a);advance(self.engine,self.due(j));self.engine.send_one()
            advance(self.engine,self.store.q('SELECT * FROM crm_automation_enrollments WHERE id=%s',(j['id'],),True))
        logs=' '.join(captured.output)
        for private in (self.customer['email'],self.customer['firstName'],self.customer['unsubscribeUrl']):self.assertNotIn(private,logs)
        for label in ('automation_id=','journey_id=','step_id=','provider_message_id=','sent_at='):self.assertIn(label,logs)

    def test_pause_after_claim_holds_pending_without_transport(self):
        a=self.published();j=self.enroll(a);advance(self.engine,self.due(j))
        original=self.store.claim_send
        def claim(**kwargs):
            row=original(**kwargs);self.store.lifecycle(ADMIN,a['id'],'pause');return row
        with patch.object(self.store,'claim_send',side_effect=claim):self.engine.send_one()
        self.provider.send.assert_not_called()
        self.assertEqual(self.store.q('SELECT status FROM crm_marketing_sends WHERE enrollment_id=%s',(j['id'],),True)['status'],'PENDING')

    def test_empty_submission_cohort_shows_unknown_bounce_rate(self):
        summary=delivery_summary(self.store,(now()-timedelta(days=400),now()-timedelta(days=370)))
        self.assertEqual(summary['sent_emails'],0);self.assertIsNone(summary['bounce_rate'])


if __name__=='__main__':unittest.main()
