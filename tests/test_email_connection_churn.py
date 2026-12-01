"""Synthetic transport/recovery contracts; no production access or mail writes."""
import unittest
from unittest.mock import Mock, patch

from support_email_provider import ImapProvider
from support_email_read_connection import ReadConnectionSlot
from tests.test_support_email import CONFIG
from tests.test_email_connection_recovery import Wire
from tests import test_support_email_v2 as v2


class Timer:
    def __init__(self, delay, callback):
        self.delay, self.callback = delay, callback
    def start(self): pass
    def cancel(self): pass


class ConnectionChurnTests(unittest.TestCase):
    def test_minute_polls_reuse_one_login_until_absolute_lifetime(self):
        now = [0]
        factory = Mock(side_effect=lambda *a, **k: Wire())
        provider = ImapProvider(CONFIG, connection_factory=factory, reuse_reads=True)
        provider._read_slot.clock = lambda: now[0]
        provider._read_slot.timer_factory = Timer
        self.addCleanup(provider.close_read_connections)
        for moment in range(0, 900, 60):
            now[0] = moment
            with provider._connection('INBOX', '500'): pass
        self.assertEqual(factory.call_count, 1)
        first = provider._read_slot.idle
        self.assertFalse(first.closed)
        now[0] = 900
        with provider._connection('INBOX', '500'): pass
        self.assertEqual(factory.call_count, 2)
        self.assertTrue(first.closed)

    def test_quiet_mailbox_still_releases_idle_socket(self):
        closed = Mock()
        slot = ReadConnectionSlot(closed, timer=Timer, clock=lambda: 0)
        with slot.lock:
            slot.take()
            wire = object()
            slot.keep(wire)
            self.assertEqual(slot.timer.delay, 90)
            slot.timer.callback()
        closed.assert_called_once_with(wire)
        self.assertIsNone(slot.idle)

    def test_tls_and_reads_receive_full_timeout_after_address_fallback(self):
        from support_email_transport import connect_tls
        raw, context = Mock(), Mock()
        with patch('support_email_transport.connect_tcp', return_value=raw):
            self.assertIs(connect_tls('fixture.invalid', 993, 8, context), context.wrap_socket.return_value)
        raw.settimeout.assert_called_once_with(8)
        context.wrap_socket.assert_called_once_with(raw, server_hostname='fixture.invalid')


class ReaderRecoveryTests(unittest.TestCase):
    setUp = v2.WorkspaceTests.setUp
    event = v2.WorkspaceTests.event

    def test_successful_body_clears_interruption_on_fetch_and_cache_hit(self):
        from support_email_workspace import reference_key
        self.event('open_thread', thread_key=self.state['threads'][0]['thread_key'])
        message = self.state['conversation'][0]
        key = reference_key(message)
        self.state.setdefault('body_errors', {})[key] = 'Connection interrupted.'
        self.w._body(message)  # Already cached successful content.
        self.assertNotIn(key, self.state['body_errors'])
        self.w.bodies.remove_where(lambda _: True)
        self.state['body_errors'][key] = 'Connection interrupted.'
        self.w._body(message)
        self.assertNotIn(key, self.state['body_errors'])


if __name__ == '__main__':
    unittest.main()
