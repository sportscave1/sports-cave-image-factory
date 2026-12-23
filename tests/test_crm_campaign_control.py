"""Operational and recovery regressions using synthetic recipients only."""
from datetime import timedelta
import os
from threading import Event
import unittest
from unittest.mock import patch
import uuid

from crm_campaign_controls import schedule_projection
from crm_campaign_dispatcher import run_once
from crm_campaign_progress import read_progress, summarize
from crm_campaign_report import figures, report_csv
from crm_campaign_watch import CHECKPOINT, FAULT, MAX_FAILURES, retry_checks
from crm_logic import now
from tests import test_crm_batch_dispatch as batch
from tests.test_crm import ADMIN


def test_schedule_forecast_counts_all_buckets_and_never_includes_later_expiry():
    from crm_campaign_schedule import due
    from tests.test_crm_campaign_v8 import timing
    schedule = timing(day='2099-10-10')
    at = due(schedule,schedule['timezone']).timestamp()
    summary = dict(eligible=100,excluded={'smart_sending':7},smart_release=dict(
        first=at-5,last=at+1,total=7,buckets=[[at+i,1] for i in range(-5,2)]))
    assert schedule_projection(summary,schedule)==(106,6)
    assert summary['eligible']==100
    assert schedule_projection(summary,dict(schedule,time_basis='recipient_local')) is None
    assert schedule_projection(summary,dict(schedule,timezone='bad/timezone')) is None
    del summary['smart_release']['buckets']
    assert schedule_projection(summary,schedule) is None


def test_eta_skips_future_waves_retries_and_stalled_dispatch():
    at=now()
    base=dict(status='SENDING',counts=dict(PENDING=200,ACCEPTED=100),
              worker_started_at=at-timedelta(seconds=10),last_accepted_at=at,
              dispatcher=dict(completed=at,enabled=True),last_progress_at=at)
    row=summarize(base)
    assert row['rate']==10 and 19<=(row['eta']-at).total_seconds()<22
    for changes in [dict(latest_due_at=at+timedelta(hours=2)),dict(dispatcher={}),
                    dict(batch_retry_at=at+timedelta(minutes=3)),dict(dispatch_fault={'paused':True})]:
        assert summarize(dict(base,**changes))['eta'] is None
    old=at-timedelta(minutes=15)
    assert summarize(dict(base,status='PREPARING',last_progress_at=old))['stalled']
    assert not summarize(dict(base,last_progress_at=old,batch_retry_at=at+timedelta(minutes=4)))['stalled']
    assert summarize(dict(base,dispatcher=dict(completed=old,enabled=True)))['worker_alert']


def test_operational_report_renders_without_auto_resume():
    from streamlit.testing.v1 import AppTest
    from tests.test_crm_send_progress import STATUS_SCRIPT, ID
    app=AppTest.from_string(STATUS_SCRIPT)
    app.session_state['row']=dict(id=ID,status='SENDING',counts={'PENDING':50,'ACCEPTED':100},
        delivered=76,bounced=3,undelivered=1,server_now=now(),dispatcher={},
        dispatch_fault=dict(reason='worker',paused=True,attempts=5))
    app.run()
    assert not app.exception
    assert app.session_state['query_count']==1
    assert any('dispatch check' in msg.value for msg in app.warning)
    assert len(app.get('download_button'))==1
    assert not any('Resume' in b.label for b in app.button)


@unittest.skipUnless(os.getenv('CRM_TEST_POSTGRES')=='1','Disposable PostgreSQL required')
class ControlTests(unittest.TestCase):
    setUp=batch.DispatchTests.setUp
    tearDown=batch.DispatchTests.tearDown
    queue=batch.DispatchTests.queue
    sends=batch.DispatchTests.sends

    def owner(self):
        token=str(uuid.uuid4())
        self.addCleanup(self.store.release,token)
        self.engine.campaign_wake=Event()
        return token

    def test_verified_event_counts_and_export(self):
        from crm_webhooks import receive_resend
        campaign=self.queue(4)
        owner=self.owner()
        self.assertTrue(run_once(self.engine,owner))
        rows=self.sends(campaign)
        for index,event in [(0,'delivered'),(0,'delivered'),(0,'opened'),(0,'opened'),(1,'opened'),(1,'delivered'),(1,'bounced'),(2,'failed')]:
            receive_resend(self.store,uuid.uuid4().hex,dict(type='email.'+event,created_at=now().isoformat(),
                data=dict(email_id=rows[index]['provider_email_id'])))
        report=read_progress(self.store,[campaign],details=True)[str(campaign)]
        counts=figures(report)
        self.assertEqual([counts[k] for k in ('Submitted','Delivered','Bounced','Other failures','Awaiting receipt')],[4,1,1,1,1])
        csv=report_csv(report)
        self.assertIn('Bounced,1',csv)
        self.assertIn('Unique opens,1',csv)
        self.assertNotIn(rows[0]['provider_email_id'],csv)
        self.assertNotIn('example.test',csv)
        self.assertTrue(self.store.state(CHECKPOINT)['completed'])

    def test_no_false_completion_isolated_failure_and_guarded_recovery(self):
        owner=self.owner()
        campaign=self.queue(2)
        send_id=self.store.q('SELECT campaign_send_id FROM crm_campaigns WHERE id=%s',(campaign,),True)['campaign_send_id']
        key=FAULT+str(send_id)
        before=self.store.state(CHECKPOINT)
        def fail():
            with patch.object(self.transport,'suppressed_hashes',side_effect=TimeoutError('secret')):
                with self.assertRaises(TimeoutError):run_once(self.engine,owner)
        fail()
        self.assertEqual(self.store.state(CHECKPOINT),before)
        other=self.queue(1)
        self.assertTrue(run_once(self.engine,owner))
        self.assertEqual(self.sends(other)[0]['status'],'ACCEPTED')
        self.assertTrue(all(r['status']=='PENDING' for r in self.sends(campaign)))
        def advance():
            entry=self.store.state(key)
            entry['retry_at']=(now()-timedelta(seconds=1)).isoformat()
            self.store.set_state(key,entry)
        for _ in range(MAX_FAILURES-1):
            advance()
            fail()
        fault=self.store.state(key)
        self.assertTrue(fault['paused'])
        self.assertNotIn('secret',str(fault))
        self.assertFalse(retry_checks(self.store,ADMIN,campaign,send_id,fault['token']))
        advance()
        self.assertFalse(run_once(self.engine,owner))
        self.assertFalse(retry_checks(self.store,ADMIN,campaign,send_id,'wrong'))
        self.assertTrue(retry_checks(self.store,ADMIN,campaign,send_id,fault['token']))
        self.assertFalse(retry_checks(self.store,ADMIN,campaign,send_id,fault['token']))
        self.assertEqual(len(self.transport.calls),1)
        self.assertTrue(run_once(self.engine,owner))
        self.assertFalse(run_once(self.engine,owner))
        self.assertEqual(len(self.transport.calls),2)
        self.assertTrue(all(r['attempts']==1 for r in self.sends(campaign)))
