"""Synthetic provider checks and loopback-only campaign recovery."""
import os
from threading import Event
import unittest
from urllib.parse import unquote
import uuid

from crm_logic import recipient_hash
from crm_resend_batch import BatchError
from tests import test_crm_batch_dispatch as batch


api = batch.ApiTests()


class FirstWindowTests(unittest.TestCase):
    def test_all_suppression_pages_and_unsubscribe_by_address(self):
        session, transport = api.provider([
            api.response(data={'data': [{'id': 'a', 'email': 'a@example.test'}], 'has_more': True}),
            api.response(data={'data': [{'email': 'b@example.test'}], 'has_more': False}),
            api.response(data={'data': [{'id': 'c', 'email': 'c@example.test', 'unsubscribed': True}], 'has_more': True}),
            api.response(data={'email': 'd+1@example.test', 'unsubscribed': True}),
            api.response(404, {'name': 'not_found', 'message': 'Contact not found.'}),
        ])
        blocked, limit = transport.first_window()
        self.assertEqual(limit, 4)
        self.assertEqual(session.request.call_args_list[1].kwargs['params']['after'], 'a')
        blocked.update(transport.contact_stops([{'to': [x+'@example.test']} for x in ('d+1', 'e')]))
        self.assertEqual(blocked, {recipient_hash(x+'@example.test') for x in ('a', 'b', 'c', 'd+1')})
        self.assertTrue(session.request.call_args_list[3].args[1].endswith('/contacts/d%2B1%40example.test'))

    def test_ambiguous_contact_never_clears(self):
        for response in (api.response(404, {'name': 'not_found', 'message': 'Cannot GET /contacts'}),
                         api.response(404, None), api.response(429), TimeoutError(),
                         api.response(data={'email': 'other@example.test', 'unsubscribed': False}),
                         api.response(data={'email': 'a@example.test', 'unsubscribed': 'false'})):
            with self.subTest(response=response):
                _, transport = api.provider([response])
                with self.assertRaises(BatchError):
                    transport.contact_stops([{'to': ['a@example.test']}])


@unittest.skipUnless(os.getenv('CRM_TEST_POSTGRES') == '1', 'Disposable PostgreSQL required')
class FirstDispatch(unittest.TestCase):
    queue = batch.DispatchTests.queue
    tearDown = batch.DispatchTests.tearDown
    states = batch.DispatchTests.states
    sends = batch.DispatchTests.sends

    def setUp(self):
        batch.DispatchTests.setUp(self)
        self.engine.campaign_wake = Event()
        self.checked, self.submitted, self.keys = [], [], []
        self.fail_check = False
        self.scans = 0
        _, self.provider.batch_transport = api.provider(self.request)

    def request(self, method, url, **kwargs):
        if method == 'POST':
            self.keys.append(kwargs['headers']['Idempotency-Key'])
            self.submitted.extend(m['to'][0] for m in kwargs['json'])
            data = {'data': [{'id': str(uuid.uuid4())} for _ in kwargs['json']]}
        elif url.endswith('/suppressions'):
            data = {'data': [], 'has_more': False}
        elif url.endswith('/contacts'):
            if kwargs['params'].get('after'):
                self.scans += 1
                data = {'data': [{'email': self.checked[0], 'unsubscribed': True}], 'has_more': False}
            else:
                data = {'data': [{'email': 'example@example.test', 'unsubscribed': False,
                                  'id': 'cursor'}], 'has_more': True}
        else:
            self.checked.append(unquote(url.rsplit('/', 1)[-1]))
            data = {'email': 'wrong@example.test' if self.fail_check else self.checked[-1],
                    'unsubscribed': len(self.checked) == 1}
        return api.response(data=data, headers={'ratelimit-limit': '2', 'ratelimit-remaining': '1',
                                               'ratelimit-reset': '1'})

    def test_first_group_checks_each_recipient_then_resumes_full_scan(self):
        campaign = self.queue(12)
        self.assertTrue(batch.dispatch(self.engine))
        self.assertEqual(len(self.checked), 8)
        self.assertEqual(self.submitted, self.checked[1:])
        self.assertEqual(self.scans, 0)
        self.assertTrue(batch.dispatch(self.engine))
        self.assertEqual(self.scans, 1)
        self.assertFalse(batch.dispatch(self.engine))
        self.assertNotIn(self.checked[0], self.submitted)
        self.assertEqual(len(set(self.submitted)), 11)
        self.assertEqual(len(self.submitted), 11)
        self.assertEqual([r['status'] for r in self.sends(campaign)].count('BLOCKED'), 1)

    def test_failed_check_has_no_attempt_and_recovers_same_key_with_complete_scan(self):
        campaign = self.queue(8)
        self.fail_check = True
        with self.assertRaises(BatchError):
            batch.dispatch(self.engine)
        self.assertFalse(self.submitted)
        frozen = self.states(campaign)[0]['value']
        self.assertEqual(frozen['attempt_count'], 0)
        self.assertTrue(all(r['first_submitted_at'] is None for r in self.sends(campaign)))
        self.assertTrue(batch.dispatch(self.engine))
        self.assertFalse(batch.dispatch(self.engine))
        self.assertEqual(self.keys, [frozen['idempotency_key']])
        self.assertEqual(self.scans, 1)
        self.assertNotIn(self.checked[0], self.submitted)
        self.assertEqual(len(set(self.submitted)), 7)
