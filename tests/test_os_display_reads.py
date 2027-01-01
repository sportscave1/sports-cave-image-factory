"""Offline regression tests for page reads. No production connections or credentials."""
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest
import database_read_pool as reads
import meta_ads_client as meta
import meta_review_live as live
import supabase_backend as db


def test_display_leases_never_cache_results_or_run_mutations():
    import product_upload_api as api
    from product_upload_intake import Intakes
    from uuid import uuid4
    pool = MagicMock()
    conn = pool.connection.return_value.__enter__.return_value
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.side_effect = [{'state': 'preparing'}, {'state': 'ready'}]
    key = str(uuid4())
    with patch.object(db, '_database_url_with_ssl', return_value='fixture'), \
         patch.object(reads, 'pool', return_value=pool) as get:
        store = Intakes(api.connect)
        assert store.read(key, 'actor')['state'] == 'preparing'
        assert store.read(key, 'actor')['state'] == 'ready'
        assert get.call_args.kwargs['display'] is True
        assert pool.connection.call_count == 2
        assert cur.execute.call_args.args[1] == (key, 'actor')
        assert all(call.args[0].startswith('SELECT ') for call in cur.execute.call_args_list)


def test_companion_timeout_settings_are_transaction_local_and_failure_rolls_back():
    from companion_read_connection import read_connection
    pool = MagicMock()
    conn = pool.connection.return_value.__enter__.return_value
    with patch.object(db, '_database_url_with_ssl', return_value='fixture'), \
         patch.object(reads, 'pool', return_value=pool):
        with pytest.raises(ValueError):
            with read_connection(db.connect) as leased:
                assert leased is conn
                raise ValueError('synthetic query failure')
    assert conn.transaction.return_value.__exit__.call_args.args[0] is ValueError
    sql = conn.cursor.return_value.__enter__.return_value.execute.call_args.args[0]
    assert 'SET LOCAL statement_timeout' in sql and 'SET LOCAL lock_timeout' in sql


def test_alternate_database_factory_stays_local():
    connection = object()
    @contextmanager
    def alternate():
        yield connection
    with patch.object(reads, 'pool', side_effect=AssertionError('unexpected pool')):
        with reads.display_connection(alternate, transaction=True) as active:
            assert active is connection


def test_crm_display_reads_use_pool_writes_keep_original_connection():
    from crm_store import Store, display_query
    store = Store()
    with patch.object(store, 'db') as lease:
        display_query(store, 'SELECT 1', one=True)
        lease.assert_called_once_with(display=True)
        lease.reset_mock()
        store.q('UPDATE example SET value=%s', ('synthetic',))
        lease.assert_called_once_with()


def test_crm_automation_keeps_its_own_read_scope():
    from crm_automation_store import AutomationStore
    from crm_store import Store, display_query
    store = AutomationStore()
    with patch.object(Store, 'db') as lease:
        with store.display_read_scope():
            display_query(store, 'SELECT 1', one=True)
        lease.assert_called_once_with()


def test_meta_breakdowns_reuse_transport_and_preserve_cursors_and_row_order():
    calls = []
    def fake(path, params):
        calls.append((params['limit'], params.get('after'), meta.REPORT_SESSION.get()))
        payload = {'data': [{'id': str(len(calls))}]}
        if len(calls) == 1:
            payload['paging'] = {'next': 'unused', 'cursors': {'after': 'page2'}}
        return payload
    reader = live.Reader({'configured': True})
    with patch.object(reader, 'get', side_effect=fake):
        result = reader.pages('fixture/insights', {'breakdowns':'country'})
    assert result == [{'id':'1'}, {'id':'2'}]
    assert calls[0][0:2] == (500, None) and calls[1][0:2] == (500, 'page2')
    assert calls[0][2] is not None and calls[0][2] is calls[1][2]
    assert meta.REPORT_SESSION.get() is None


def test_meta_small_page_fallback_restarts_and_does_not_duplicate_partial_results():
    reader = live.Reader({'configured': True})
    calls = []
    def fetch(path, params):
        calls.append((params['limit'], params.get('after')))
        if len(calls) == 1:
            return {'data':[{'id':'partial'}], 'paging':{'next':True, 'cursors':{'after':'cursor'}}}
        if len(calls) == 2:
            raise meta.MetaAdsApiError('Please reduce the amount of data')
        return {'data':[{'id':'complete'}]}
    with patch.object(reader, 'get', side_effect=fetch):
        assert reader.pages('fixture/campaigns', {}) == [{'id':'complete'}]
    assert calls == [(250,None),(250,'cursor'),(100,None)]


def test_meta_rate_limit_never_triggers_small_page_retry():
    reader = live.Reader({'configured': True})
    error = meta.MetaAdsApiError('reduce the amount', status_code=429, error_code=4)
    with patch.object(reader, 'get', side_effect=error) as request:
        with pytest.raises(meta.MetaAdsApiError):
            reader.pages('fixture/campaigns', {})
    assert request.call_count == 1
    assert meta.REPORT_SESSION.get() is None

def test_inbox_panel_only_loads_when_open_and_queue_stays_selected():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string("""
import streamlit as st
from unittest.mock import patch
import upload_companion_page as page
def inbox(user):
    st.write("Inbox opened")
with (patch('os_accounts.can_access_page', return_value=True),
      patch.object(page, 'visible', return_value=True),
      patch('product_upload_gallery.render'),
      patch.object(page, 'render_design_queue', side_effect=lambda user: st.write("Designs open")),
      patch('inbox_companion_ui.controls', side_effect=inbox)):
    page.render_page({'id':'fixture','role':'admin'})
""")
    for opened in (False, True, False):
        if len(app.expander):
            app.session_state['companion-inbox-panel'] = opened
        app.run(timeout=20)
        assert not app.exception
        labels = [m.value for m in app.markdown]
        assert ('Inbox opened' in labels) == opened
        assert 'Designs open' in labels


def test_inbox_batches_flags_even_if_multiple_requests_share_an_order(monkeypatch):
    import os_accounts
    import inbox_companion as inbox
    import inbox_companion_ui as panel
    import streamlit as st
    user = {'id':'fixture'}
    jobs = [{'value':dict(order_name='fixture', shopify_order_id=str(n % 20),
                          state='review', key=str(n))} for n in range(25)]
    connection = MagicMock()
    cur = connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cur.fetchall.side_effect = [jobs, [{'key':inbox.FLAG+'7','value':dict(blocking=True,request='7')}]]
    monkeypatch.setenv('SPORTS_CAVE_INBOX_AUTH_SERVERS','fixture')
    with (patch.object(inbox, 'available', return_value=True),
          patch.object(inbox.prep, 'connect', connection),
          patch.object(inbox, 'read', return_value={}) as read,
          patch.object(panel, 'certificate_controls'),
          patch.object(os_accounts, 'is_admin',return_value=True),
          patch.object(os_accounts, 'can_access_page',return_value=True),
          patch.object(st,'write'), patch.object(st,'caption'),
          patch.object(st,'toggle',return_value=False),
          patch.object(st,'button',return_value=False) as button):
        panel.controls(user)
    assert read.call_count == 1
    assert cur.execute.call_count == 2
    assert len(cur.execute.call_args.args[1][0]) == 20
    assert button.call_count == 1 and button.call_args.kwargs['key']=='inbox-review-7'
