"""Attachment-write deadlines on disposable native PostgreSQL; SMTP is mocked."""
from contextlib import contextmanager
from copy import deepcopy
import os
from pathlib import Path
import random
import unittest
from unittest.mock import Mock, patch
import uuid

from support_email_compose import build_mime, default_settings, make_attachment, new_draft
from support_email_durable import DraftConflict, DurableRegistry, MailStore


def connect():
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    from psycopg.rows import dict_row

    dsn = os.environ["LOCAL_EMAIL_SEND_TEST_DSN"]
    config = conninfo_to_dict(dsn)
    if (config.get("host") not in {"127.0.0.1", "localhost"}
            or not config.get("dbname", "").startswith("email_send_fixture")):
        raise ValueError("Only the disposable loopback email fixture is permitted")
    return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=3)


@unittest.skipUnless(os.getenv("LOCAL_EMAIL_SEND_TEST_DSN"), "Disposable native email PostgreSQL required")
class AttachmentWrites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with connect() as conn:
            conn.execute("""DO $$ BEGIN
                IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon; END IF;
                IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated; END IF;
                END $$""")
            migration = Path(__file__).resolve().parents[1] / "migrations" / "20261006063028_support_email_durable_delivery.sql"
            conn.execute(migration.read_text(encoding="utf-8"))
            # Model an attachment upload/write exceeding the old two-second cap.
            # This function and trigger exist only in this disposable database.
            conn.execute("""CREATE OR REPLACE FUNCTION fixture_slow_attachment_write() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                    IF pg_column_size(NEW.payload)>524288 THEN PERFORM pg_sleep(2.2); END IF;
                    RETURN NEW;
                END $$;
                DROP TRIGGER IF EXISTS fixture_attachment_delay ON support_email_outbox;
                CREATE TRIGGER fixture_attachment_delay BEFORE INSERT ON support_email_outbox
                    FOR EACH ROW EXECUTE FUNCTION fixture_slow_attachment_write();
                DROP TRIGGER IF EXISTS fixture_attachment_delay ON support_email_drafts;
                CREATE TRIGGER fixture_attachment_delay BEFORE INSERT ON support_email_drafts
                    FOR EACH ROW EXECUTE FUNCTION fixture_slow_attachment_write();""")

    def setUp(self):
        self.mailbox = "fixture-" + uuid.uuid4().hex + "@example.test"
        self.actor = "synthetic-actor"
        self.draft = new_draft(self.mailbox)
        self.draft.update(to="supplier@example.test", subject="Synthetic damaged frame",
                          html="<p>Synthetic support request. No customer data.</p>")
        self.draft["attachments"] = [make_attachment("synthetic-photo.jpg", random.Random(5).randbytes(2_600_000))]
        self.operation = self.draft["operation_id"]
        self.mime = build_mime(self.draft, self.mailbox, "Fixture", default_settings()["signatures"])
        self.store = MailStore(connect=connect)
        self.provider = Mock()
        self.provider.submit.return_value = {"status": "accepted"}

    def test_timed_out_attachment_can_be_prepared_and_sent_exactly_once(self):
        import psycopg

        legacy = MailStore(connect=connect)
        # Reproduce the former coordination-only deadline, using real cancellation.
        with patch.object(legacy, "_payload_transaction", side_effect=lambda *args: legacy.transaction()):
            with self.assertRaises(psycopg.errors.QueryCanceled):
                DurableRegistry(legacy).submit(self.operation, self.mailbox, self.mime, self.provider)
        self.assertFalse(self.store.get_receipt(self.mailbox, self.operation))
        self.provider.submit.assert_not_called()

        registry = DurableRegistry(self.store)
        prepared = registry.prepare(self.operation, self.mailbox, self.mime, actor=self.actor)
        self.assertEqual(prepared["transport_status"], "queued")
        result = registry.submit_prepared(self.operation, self.mailbox, self.provider, mime=self.mime)
        self.assertEqual(result["status"], "accepted")
        registry.submit_prepared(self.operation, self.mailbox, self.provider, mime=self.mime)
        self.provider.submit.assert_called_once()
        self.assertEqual(self.provider.submit.call_args.args[0]["bytes"], self.mime["bytes"])
        self.assertEqual(self.store.get_receipt(self.mailbox, self.operation)["status"], "accepted")

    def test_attachment_draft_remains_readable_and_revision_fence_still_applies(self):
        self.store.save_draft(self.mailbox, self.actor, self.draft)
        stale = deepcopy(self.draft)
        self.draft["subject"] = "A later synthetic edit"
        self.store.save_draft(self.mailbox, self.actor, self.draft)
        restored = self.store.restore_draft(self.mailbox, self.actor, self.draft["id"])
        self.assertEqual(restored["attachments"][0]["data"], self.draft["attachments"][0]["data"])
        with self.assertRaises(DraftConflict):
            self.store.prepare(self.mailbox, self.operation, self.mime, actor=self.actor, saved_draft=stale)
        self.assertFalse(self.store.get_receipt(self.mailbox, self.operation))
        self.provider.submit.assert_not_called()

    def test_large_write_settings_do_not_escape_the_transaction(self):
        connection = connect()

        @contextmanager
        def shared():
            yield connection

        try:
            store = MailStore(connect=shared)
            with store._payload_transaction("x" * 1_000_000, "outbox") as cur:
                cur.execute("SHOW statement_timeout")
                self.assertGreater(int(cur.fetchone()["statement_timeout"].rstrip("s")), 2)
                cur.execute("SHOW lock_timeout")
                self.assertEqual(cur.fetchone()["lock_timeout"], "2s")
            row = connection.execute("SHOW statement_timeout").fetchone()
            self.assertEqual(row["statement_timeout"], "0")
            connection.rollback()
            with store.transaction() as cur:
                cur.execute("SHOW statement_timeout")
                self.assertEqual(cur.fetchone()["statement_timeout"], "2s")
        finally:
            connection.close()

    def test_a_locked_draft_still_fails_quickly_without_queueing_mail(self):
        import psycopg

        self.store.save_draft(self.mailbox, self.actor, self.draft)
        locker = connect()
        try:
            locker.execute("UPDATE support_email_drafts SET updated_at=now() WHERE draft_id=%s", (self.draft["id"],))
            with self.assertRaises(psycopg.errors.LockNotAvailable):
                self.store.prepare(self.mailbox, self.operation, self.mime, actor=self.actor, saved_draft=self.draft)
        finally:
            locker.rollback()
            locker.close()
        self.assertFalse(self.store.get_receipt(self.mailbox, self.operation))
        self.provider.submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
