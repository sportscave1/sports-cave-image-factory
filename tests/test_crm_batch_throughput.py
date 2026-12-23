"""No network provider. Real SQL runs only against the disposable loopback fixture."""
from copy import deepcopy
from datetime import timedelta
import os
import threading
import time
import unittest
from unittest.mock import patch
import uuid

import crm_campaign_dispatch as batches
from crm_campaign_dispatcher import run_once
from crm_logic import now
from crm_resend_batch import BatchError, Gate
from tests import test_crm_batch_dispatch as fixture
from tests.crm_db_fixture import Connection


class PacingTests(unittest.TestCase):
    def test_other_response_can_extend_a_waiting_call(self):
        gate=Gate()
        gate.observe({'ratelimit-limit':'5','ratelimit-remaining':'4'},200)
        self.assertEqual(gate.concurrency,2)
        gate.next=11
        def throttle(_):
            self.assertFalse(gate.lock.locked())
            gate.observe({'retry-after':'90'},429)
        with patch('crm_resend_batch.time.monotonic',return_value=10), patch('crm_resend_batch.time.sleep',throttle):
            with self.assertRaises(BatchError) as caught:gate.wait()
        self.assertEqual(caught.exception.retry_after,90)
        self.assertEqual(gate.concurrency,1)


@unittest.skipUnless(os.getenv('CRM_TEST_POSTGRES')=='1','Disposable PostgreSQL required')
class ThroughputTests(unittest.TestCase):
    setUp=fixture.DispatchTests.setUp
    tearDown=fixture.DispatchTests.tearDown
    queue=fixture.DispatchTests.queue
    states=fixture.DispatchTests.states
    sends=fixture.DispatchTests.sends

    def test_3000_distinct_recipients_bounded_parallelism_and_database_cost(self):
        campaign=self.queue(3000)
        owner=str(uuid.uuid4())
        self.addCleanup(self.store.release,owner)
        self.engine.campaign_wake=threading.Event()
        statements=[]
        base=Connection.execute
        original=self.transport.send
        lock=threading.Lock()
        active=peak=0
        def track(conn,sql,args=()):
            statements.append(sql.strip().split()[0])
            return base(conn,sql,args)
        def simulate(messages,key):
            nonlocal active,peak
            with lock:
                active+=1
                peak=max(active,peak)
            try:
                time.sleep(.075)
                return original(messages,key)
            finally:
                with lock:active-=1
        self.transport.send=simulate
        with patch.object(Connection,'execute',track):
            for _ in range(12):
                if not run_once(self.engine,owner):break
            else:self.fail('Campaign never drained')
        rows=self.sends(campaign)
        self.assertEqual(len(rows),3000)
        self.assertEqual(len({r['recipient_hash'] for r in rows if r['status']=='ACCEPTED'}),3000)
        self.assertEqual(len({r['provider_email_id'] for r in rows}),3000)
        self.assertEqual(len(self.transport.calls),30)
        self.assertEqual(len(self.transport.receipts),30)
        self.assertEqual(peak,2)
        self.assertLess(len(statements),700)
        self.assertLess(statements.count('BEGIN'),175)

    def test_receipt_outage_commits_sibling_then_replays_only_original_key(self):
        campaign=self.queue(101)
        commit=batches.commit_outcome
        def fail_first(conn,key,state):
            commit(conn,key,state)
            if state['batch_index']==0:raise RuntimeError('simulated rollback')
        with patch.object(batches,'commit_outcome',fail_first):
            with self.assertRaises(RuntimeError):batches.dispatch(self.engine)
        first,second=[r['value'] for r in self.states(campaign)]
        self.assertEqual((first['status'],second['status']),('SUBMITTING','ACCEPTED'))
        self.assertEqual(sum(r['status']=='ACCEPTED' for r in self.sends(campaign)),1)
        batches.dispatch(self.engine)
        retried=[m for k,m in self.transport.calls if k==first['idempotency_key']]
        self.assertEqual(len(retried),2)
        self.assertEqual(retried[0],retried[1])
        self.assertEqual(len(self.transport.calls),3)
        self.assertEqual(len(self.transport.receipts),2)
        self.assertTrue(all(r['status']=='ACCEPTED' for r in self.sends(campaign)))

    def test_delayed_failure_cannot_replace_accepted_receipts(self):
        campaign=self.queue(2)
        original=batches.finish
        late=[]
        def capture(engine,key,state,*args):
            late.append((engine,key,deepcopy(state)))
            original(engine,key,state,*args)
        with patch.object(batches,'finish',capture):batches.dispatch(self.engine)
        with self.assertRaisesRegex(ValueError,'Stale batch'):
            original(*late[0],None,BatchError(503),100)
        self.assertEqual(self.states(campaign)[0]['value']['status'],'ACCEPTED')
        self.assertTrue(all(r['status']=='ACCEPTED' for r in self.sends(campaign)))

    def test_rate_limit_pauses_unsent_waves_across_restart(self):
        campaign=self.queue(201)
        send_id=self.store.q('SELECT campaign_send_id FROM crm_campaigns WHERE id=%s',(campaign,),True)['campaign_send_id']
        key=f'sports-cave/{send_id}/batch/0'
        self.transport.errors[key]=BatchError(429,90)
        batches.dispatch(self.engine)
        replacement=fixture.Engine(self.store,self.shop,self.provider,self.config)
        self.assertFalse(batches.dispatch(replacement))
        self.assertEqual(len(self.transport.calls),2)
        first=self.states(campaign)[0]['value']
        first['retry_at']=(now()-timedelta(seconds=1)).isoformat()
        self.store.set_state('campaign-batch:'+str(send_id)+':0',first)
        batches.dispatch(replacement)
        self.assertEqual(len(self.transport.calls),4)
        self.assertEqual(len(self.transport.receipts),3)
        self.assertTrue(all(r['status']=='ACCEPTED' for r in self.sends(campaign)))

    def test_late_consent_change_blocks_last_wave(self):
        campaign=self.queue(202)
        last=self.sends(campaign)[-1]
        send=self.transport.send
        def change(messages,key):
            if key.endswith('/0'):
                customer=last['shopify_customer_id']
                self.store.webhook('shopify',uuid.uuid4().hex,'customers_email_marketing_consent/update',customer,customer,now())
            return send(messages,key)
        self.transport.send=change
        batches.dispatch(self.engine)
        rows=self.sends(campaign)
        self.assertEqual(rows[-1]['status'],'BLOCKED')
        self.assertEqual(sum(r['status']=='ACCEPTED' for r in rows),201)
        self.assertEqual(sum(len(group) for _,group in self.transport.calls),201)

    def test_expired_snapshot_is_rechecked_before_next_wave(self):
        campaign=self.queue(101)
        self.transport.concurrency=1
        original=self.transport.send
        def delayed(messages,key):
            result=original(messages,key)
            self.engine.clock=lambda:now()+timedelta(minutes=2)
            return result
        self.transport.send=delayed
        with patch('crm_campaign_send.eligible_pairs',return_value=set()) as verify:
            batches.dispatch(self.engine)
        verify.assert_called_once()
        self.assertEqual(len(self.transport.calls),1)
        self.assertEqual(self.sends(campaign)[-1]['status'],'BLOCKED')

    def test_temporary_failure_keeps_payload_and_key_until_recovery(self):
        campaign=self.queue(2)
        send_id=self.store.q('SELECT campaign_send_id FROM crm_campaigns WHERE id=%s',(campaign,),True)['campaign_send_id']
        key=f'sports-cave/{send_id}/batch/0'
        self.transport.errors[key]=BatchError(503,45)
        batches.dispatch(self.engine)
        self.assertFalse(batches.dispatch(self.engine))
        manifest=self.states(campaign)[0]['value']
        self.assertEqual(manifest['status'],'RETRY')
        manifest['retry_at']=(now()-timedelta(seconds=1)).isoformat()
        self.store.set_state('campaign-batch:'+str(send_id)+':0',manifest)
        batches.dispatch(self.engine)
        self.assertEqual(len(self.transport.calls),2)
        self.assertEqual(self.transport.calls[0],self.transport.calls[1])
        self.assertTrue(all(r['status']=='ACCEPTED' and r['attempts']==2 for r in self.sends(campaign)))
