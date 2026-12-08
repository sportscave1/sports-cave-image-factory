"""Selected-message outage recovery with synthetic mail and no network access."""
from copy import deepcopy
import json
import threading
import unittest
import uuid
from unittest.mock import Mock, patch

from support_email_provider import MailboxError
from tests import test_email_inbox_reliability as inbox
from tests import test_support_email_v2 as v2


INTERRUPTED = 'Connection interrupted. Reconnecting automatically.'


class BodyRecoveryTests(unittest.TestCase):
    setUp = v2.WorkspaceTests.setUp
    event = v2.WorkspaceTests.event

    def fail_body(self, code='deferred', retry_after=45):
        thread = self.state['threads'][3]
        with patch.object(self.imap, 'read_message', side_effect=MailboxError(
                INTERRUPTED, code=code, retry_after=retry_after)):
            self.event('open_thread', thread_key=thread['thread_key'])
        return self.state['active_message']

    def test_backoff_is_a_waiting_body_and_clicks_do_not_extend_it(self):
        key = self.fail_body()
        model = self.w.model()
        row = next(m for m in model['messages'] if m['key'] == key)
        self.assertTrue(row['body_waiting'])
        self.assertFalse(row['body_loading'] or row['body_error'])
        self.assertNotIn(INTERRUPTED, json.dumps(model, default=str))
        deadline = self.state['load_retry_at']
        with patch.object(self.imap, 'read_message', side_effect=AssertionError('Backoff must prevent another read')):
            for thread in self.state['threads'][:3]:
                self.event('open_thread', thread_key=thread['thread_key'])
        self.assertEqual(self.state['load_retry_at'], deadline)
        self.assertEqual(self.state['body_retry'], self.state['active_message'])

    def test_selected_body_recovers_without_waiting_for_folders_or_index(self):
        key = self.fail_body('timeout')
        before = deepcopy(self.w.model()['threads'])
        self.state['load_retry_at'] = 0
        with patch.object(self.imap, 'discover_folders', side_effect=AssertionError('Optional folders')), \
             patch.object(self.imap, 'list_headers', side_effect=AssertionError('Optional index')):
            self.event('reconnect')
        model = self.w.model()
        row = next(m for m in model['messages'] if m['key'] == key)
        self.assertTrue(row['expanded'])
        self.assertFalse(row['body_waiting'] or row['body_error'])
        self.assertFalse(model['notice'] or model['recovery']['state'])
        self.assertEqual(model['threads'], before)
        self.smtp.submit.assert_not_called()

    def test_cached_content_remains_readable_during_backoff(self):
        thread = self.state['threads'][0]
        self.event('open_thread', thread_key=thread['thread_key'])
        cached = deepcopy(self.w.model()['messages'])
        self.fail_body()
        with patch.object(self.imap, 'read_message', side_effect=AssertionError('Cached body must not reconnect')):
            self.event('open_thread', thread_key=thread['thread_key'])
        self.assertEqual(self.w.model()['messages'], cached)

    def test_authentication_and_tls_errors_remain_actionable(self):
        for code in ('authentication', 'tls', 'select'):
            with self.subTest(code=code):
                self.state.update(recovery_state='', load_retry_at=0)
                key = self.fail_body(code)
                model = self.w.model()
                row = next(m for m in model['messages'] if m['key'] == key)
                self.assertFalse(row['body_waiting'])
                self.assertTrue(row['body_error'])
                self.assertEqual(model['recovery']['state'], 'stopped')
                with patch.object(self.imap, 'read_message', side_effect=AssertionError('Terminal errors require attention')):
                    self.event('reconnect')

    def test_navigation_cancels_the_old_body_retry(self):
        old = self.fail_body()
        self.event('open_thread', thread_key=self.state['threads'][0]['thread_key'])
        new = self.state['active_message']
        self.assertNotEqual(new, old)
        self.assertEqual(self.state['body_retry'], new)
        self.state['load_retry_at'] = 0
        self.event('reconnect')
        self.assertEqual(self.w.model()['active_message'], new)
        self.assertFalse(self.state.get('body_retry'))


class AsyncBodyRecoveryTests(unittest.TestCase):
    setUp = inbox.InboxReliability.setUp
    ready = inbox.InboxReliability.ready

    def event(self, action, **values):
        self.w.handle({'id': str(uuid.uuid4()), 'action': action, **values})

    def test_future_failure_retries_once_and_readiness_delivers_the_body(self):
        self.ready()
        self.w.load(defer_body=True)
        original = self.mail.read_message
        gates = [threading.Event(), threading.Event()]
        for gate in gates:self.addCleanup(gate.set)
        calls = []

        def load(message):
            attempt = len(calls)
            calls.append(message['uid'])
            if not gates[attempt].wait(3):raise AssertionError('Test gate did not open')
            if attempt == 0:raise MailboxError(INTERRUPTED, code='deferred', retry_after=30)
            return original(message)

        with patch.object(self.mail, 'read_message', side_effect=load):
            self.event('open_thread', thread_key=self.w.state['threads'][0]['thread_key'])
            key = self.w.state['active_message']
            gates[0].set()
            for future, _ in list(self.reads.jobs.values()):
                try:future.result(timeout=3)
                except MailboxError:pass
            self.event('load_visible_body', message_key=key)
            self.assertEqual(self.w.state['body_retry'], key)
            self.assertEqual(self.w.model()['recovery']['state'], 'waiting')
            self.w.state['load_retry_at'] = 0
            with patch.object(self.facade, 'discover_folders', side_effect=AssertionError('Unnecessary folders')):
                self.event('reconnect')
            self.assertEqual(self.w.state['body_pending'], key)
            self.assertEqual(self.w.model()['recovery']['state'], '')
            self.assertTrue(self.w.model()['messages'][0]['body_loading'])
            gates[1].set()
            for future, _ in list(self.reads.jobs.values()):future.result(timeout=3)
            self.event('load_visible_body', message_key=key)
        row = next(m for m in self.w.model()['messages'] if m['key'] == key)
        self.assertTrue(row['expanded'])
        self.assertFalse(row['body_loading'] or row['body_waiting'] or row['body_error'])
        self.assertNotIn(INTERRUPTED, json.dumps(self.w.model(), default=str))
        self.assertEqual(len(calls), 2)


if __name__ == '__main__':unittest.main()
