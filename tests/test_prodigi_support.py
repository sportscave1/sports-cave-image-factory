"""Prodigi draft handoff with synthetic mail only; never submits email."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest
import uuid

import support_email_page as page
from support_email_compose import default_settings, new_draft
from support_email_links import PRODIGI_SUPPORT_EMAIL, PRODIGI_SUPPORT_URL
from support_email_smtp import SendRegistry, SMTPConfiguration
from support_email_workspace import Workspace
from tests.email_v2_fixtures import CONFIG, USER, MailboxFixture, fixture_smtp


class ProdigiSupportTests(unittest.TestCase):
    def setUp(self):
        self.mail = MailboxFixture(3)
        self.smtp = fixture_smtp()
        self.state = {"initial_load_pending": True}
        self.workspace = Workspace(self.state, USER, CONFIG, SMTPConfiguration(password="fixture"),
                                   imap=self.mail, smtp=self.smtp, registry=SendRegistry())
        for name, value in [("load_email_settings", (default_settings(), None)), ("audit", None)]:
            mocked = patch("support_email_store." + name, return_value=value)
            mocked.start()
            self.addCleanup(mocked.stop)
        blocked = patch("supabase_backend.connect", side_effect=AssertionError("No production database"))
        blocked.start()
        self.addCleanup(blocked.stop)

    def apply(self, params):
        with patch.object(page, "st", SimpleNamespace(query_params=params)):
            page._apply_compose_request(self.workspace, 7)

    def test_link_opens_prefilled_draft_before_any_mailbox_reads_and_never_sends(self):
        params = {"page": "email", "email_compose": "prodigi"}
        self.apply(params)
        self.assertEqual(params, {"page": "email"})
        self.assertEqual(self.state["view"], "compose")
        self.assertEqual(self.state["draft"]["to"], PRODIGI_SUPPORT_EMAIL)
        self.assertEqual(self.state["draft"]["mode"], "new")
        self.assertEqual(self.state["navigation_epoch"], 7)
        self.assertEqual(self.mail.calls, [])
        self.smtp.submit.assert_not_called()
        self.assertEqual(self.workspace.model()["prodigi_support_url"], PRODIGI_SUPPORT_URL)

    def test_initial_mail_load_and_repeated_link_echo_preserve_edits(self):
        self.apply({"email_compose": "prodigi"})
        draft = self.state["draft"]
        draft.update(to="edited@example.test", html="<p>Please help with this order.</p>")
        self.workspace.handle({"id": str(uuid.uuid4()), "action": "load_initial_mailbox"})
        self.apply({"email_compose": "prodigi"})
        self.assertIs(self.state["draft"], draft)
        self.assertEqual(self.state["view"], "compose")
        self.assertEqual(draft["to"], "edited@example.test")
        self.assertIn("Please help", draft["html"])
        self.smtp.submit.assert_not_called()

    def test_first_saved_draft_contains_the_support_recipient(self):
        self.workspace.durable = Mock()
        self.apply({"email_compose": "prodigi"})
        self.workspace.durable.save_draft.assert_called()
        self.assertTrue(all(call.args[-1]["to"] == PRODIGI_SUPPORT_EMAIL
                            for call in self.workspace.durable.save_draft.call_args_list))
        self.smtp.submit.assert_not_called()

    def test_other_query_values_do_nothing_and_ordinary_new_mail_stays_blank(self):
        for target in [None, "", "other", "pro@prodigi.com", "prodigi&send=true"]:
            self.apply({"email_compose": target})
        self.assertNotIn("draft", self.state)
        self.assertEqual(self.mail.calls, [])
        self.workspace.handle({"id": str(uuid.uuid4()), "action": "compose", "mode": "new"})
        self.assertEqual(self.state["draft"]["to"], "")

    def test_unresolved_send_keeps_the_existing_draft(self):
        draft = new_draft(CONFIG.address)
        draft["to"] = "existing@example.test"
        self.state.update(draft=draft, send_result={"status": "unknown"})
        params = {"email_compose": "prodigi"}
        self.apply(params)
        self.assertIs(self.state["draft"], draft)
        self.assertEqual(draft["to"], "existing@example.test")
        self.assertNotIn("prodigi_compose_opened", self.state)
        self.smtp.submit.assert_not_called()

    def test_real_streamlit_fragment_consumes_link_and_preserves_draft_after_load(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_string('''
from unittest.mock import patch
import streamlit as st
import support_email_page as page
from support_email_workspace import Workspace
from support_email_smtp import SendRegistry, SMTPConfiguration
from tests.email_v2_fixtures import CONFIG, USER, MailboxFixture, fixture_smtp

st.session_state['navigation_epoch'] = 1
st.session_state['current_page'] = 'Email'
mailbox = st.session_state.setdefault('fixture_mail', MailboxFixture(3))
def workspace(state, user, config, smtp):
    return Workspace(state, user, config, smtp, imap=mailbox, smtp=fixture_smtp(), registry=SendRegistry())
def component(**kwargs):
    st.session_state['fixture_model'] = kwargs['model']
    return st.session_state.pop('fixture_event', None)
with (patch.object(page, 'load_configuration', return_value=CONFIG),
      patch.object(page, 'load_smtp_configuration', return_value=SMTPConfiguration(password='fixture')),
      patch.object(page, 'Workspace', side_effect=workspace),
      patch.object(page, 'get_component', return_value=component)):
    page.render_page(USER)
''')
        app.query_params["email_compose"] = "prodigi"
        app.run()
        self.assertFalse(app.exception)
        self.assertNotIn("email_compose", app.query_params)
        self.assertEqual(app.session_state["fixture_model"]["draft"]["to"], PRODIGI_SUPPORT_EMAIL)
        draft = app.session_state["support_email_workspace"]["draft"]
        draft["html"] = "<p>Preserve this support request.</p>"
        app.session_state["fixture_event"] = {"id": str(uuid.uuid4()), "action": "load_initial_mailbox"}
        app.run()
        self.assertFalse(app.exception)
        model = app.session_state["fixture_model"]
        self.assertEqual(model["view"], "compose")
        self.assertEqual(model["draft"]["id"], draft["id"])
        self.assertEqual(model["draft"]["html"], "<p>Preserve this support request.</p>")

    def test_performance_fixture_renders_the_actual_orders_heading(self):
        from pathlib import Path
        from streamlit.testing.v1 import AppTest

        fixture = Path(__file__).parent / "fixtures" / "page_loading_measurement.py"
        app = AppTest.from_file(str(fixture)).run(timeout=15)
        app.radio[0].set_value("Orders").run(timeout=15)
        self.assertFalse(app.exception)
        self.assertTrue(any("Request support" in entry.value for entry in app.markdown))
        self.assertEqual(len(app.dataframe[0].value), 50)


if __name__ == "__main__":
    unittest.main()
