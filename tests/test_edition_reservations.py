"""Disposable PostgreSQL tests. No Shopify, certificate or fulfilment I/O."""
from concurrent.futures import ThreadPoolExecutor
import os
import unittest
from unittest.mock import patch
import uuid

import edition_cursor_overrides as edits
import edition_ops
import edition_versions
import shopify_sync
import supabase_backend as backend
from tests import test_edition_versions as fixture


class ReservationInputTests(unittest.TestCase):
    def test_strict_list_and_canonical_display(self):
        self.assertEqual(edits.format_numbers(edits.parse_reserved("99, 088", 99)), "088, 099")
        for text in ("0", "000", "0001", "-1", "+1", "1.0", "1e1", "#088", "1,", ",2",
                     "1, ,2", "1 2", "1,001", "088, 88", "100", "abc"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                edits.parse_reserved(text, 99)

    def test_clearing_a_cell_does_not_release_a_hold(self):
        old = dict(edition_total=100, reserved="088")
        with patch.object(backend, "connect") as connect, self.assertRaisesRegex(ValueError, "Manage holds"):
            edits.save_reservations(dict(old, reserved=""), old, None, None)
        connect.assert_not_called()


@unittest.skipUnless(os.getenv("EDITION_TEST_POSTGRES") == "1", "Disposable PostgreSQL required")
class ReservationTests(unittest.TestCase):
    setUp = fixture.EditionVersionTests.setUp
    tearDown = fixture.EditionVersionTests.tearDown
    q = fixture.EditionVersionTests.q
    allocate = fixture.EditionVersionTests.allocate
    create = fixture.EditionVersionTests.create

    def row(self):
        product = backend.list_edition_products_read_only(handles=[self.handle], limit=1)[0]
        self.assertFalse(product["allocation_blocked"], product.get("allocation_integrity_issue"))
        return edition_ops._row_from_supabase_product(product)

    def save(self, text, original=None, request=None, actor=None, release=(), issue=(), **changes):
        original = original or self.row()
        return edits.save_reservations(dict(original, reserved=text, **changes), original,
            request or str(uuid.uuid4()), actor or self.actor, release=release, issue=issue)

    def counters(self):
        row = self.row()
        return tuple(row[key] for key in ("edition_next_number", "edition_sold_count", "edition_remaining"))

    def test_single_multiple_crossing_replay_and_final_unit(self):
        edits.require_schema()
        self.save("088")
        self.assertEqual(self.counters(), (1, 0, 99))
        self.save("099,088")
        self.assertEqual(self.row()["reserved"], "088, 099")
        self.assertEqual(self.counters(), (1, 0, 98))
        self.assertFalse(self.q("SELECT id FROM edition_orders WHERE edition_run_id=%s", (self.old,)))
        line = "55" + str(self.product)
        units = self.allocate(line, quantity=97)
        self.assertEqual([u["allocation"]["edition_number"] for u in units],
                         [n for n in range(1, 99) if n != 88])
        self.assertEqual(self.counters(), (100, 97, 1))
        with self.assertRaisesRegex(RuntimeError, "limit reached"):
            self.allocate(quantity=2)
        self.assertEqual(self.counters(), (100, 97, 1))
        self.assertEqual(self.allocate()[0]["allocation"]["edition_number"], 100)
        self.assertEqual(self.counters(), (101, 98, 0))
        with self.assertRaisesRegex(RuntimeError, "sold out"):
            self.allocate()
        self.assertFalse(any(u["was_created"] for u in self.allocate(line, quantity=97)))
        self.assertEqual(self.counters(), (101, 98, 0))

    def test_release_reopens_skipped_number_and_issue_never_reopens(self):
        self.save("002,004", edition_total=4)
        self.allocate(quantity=2)
        self.assertEqual(self.counters(), (5, 2, 0))
        old = self.row()
        request = str(uuid.uuid4())
        for _ in range(2):
            self.save("002", old, request, issue=[4])
        self.assertEqual(self.counters(), (5, 3, 0))
        self.assertEqual(self.row()["manually_issued"], "004")
        self.save("", release=[2])
        self.assertEqual(self.counters(), (2, 3, 1))
        with self.assertRaisesRegex(RuntimeError, "already issued|capacity"):
            self.save("004")
        self.assertEqual(self.allocate()[0]["allocation"]["edition_number"], 2)
        self.assertEqual(self.counters(), (5, 4, 0))
        self.assertEqual(len(self.q("SELECT * FROM edition_version_audit WHERE run_id=%s AND actor_id=%s",
                                    (self.old, self.actor))), 3)
        with self.assertRaisesRegex(RuntimeError, "immutable"):
            self.q("DELETE FROM edition_version_audit WHERE run_id=%s", (self.old,))

    def test_concurrent_orders_across_channels_variants_and_duplicate_delivery(self):
        self.save("001,003,006", edition_total=9)
        self.assertEqual(self.counters(), (2, 0, 6))
        def allocate(i):
            channel = ("shopify", "etsy", "ebay")[i % 3]
            key = str(self.product * 100 + i)
            return self.q("""SELECT allocate_edition_line_units_atomic(
                %s,%s,%s,%s,1,%s,%s,%s,%s) AS unit""",
                (channel, key, key, self.gid, key, "#TEST", key, str(i % 2)))[0]["unit"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            deliveries = list(pool.map(allocate, [0,1,2,3,4,5,1,3]))
        self.assertEqual(sorted(d["allocation"]["edition_number"] for d in deliveries if d["was_created"]),
                         [2,4,5,7,8,9])
        self.assertEqual(len({d["allocation"]["id"] for d in deliveries}), 6)
        self.assertEqual(self.counters(), (10, 6, 0))

    def test_racing_admin_and_buyer(self):
        row = self.row()
        with ThreadPoolExecutor(max_workers=2) as pool:
            hold = pool.submit(self.save, "001", row)
            sale = pool.submit(self.allocate)
            number = sale.result()[0]["allocation"]["edition_number"]
            if number == 1:
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    hold.result()
                self.assertEqual(self.counters(), (2, 1, 99))
            else:
                self.assertEqual(hold.result()["reserved"], "001")
                self.assertEqual(number, 2)
                self.assertEqual(self.counters(), (3, 1, 98))

    def test_stale_edit_repair_override_and_invalid_sql(self):
        old = self.row()
        with self.assertRaisesRegex(RuntimeError, "administrator"):
            self.save("088", actor=str(uuid.uuid4()))
        self.save("088")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.save("099", old)
        with self.assertRaisesRegex(RuntimeError, "changed"):
            edits.save(self.handle, run_id=self.old, expected_next=1, next_number=88,
                       request_id=str(uuid.uuid4()), actor_id=self.actor)
        with self.assertRaisesRegex(RuntimeError, "outstanding reservations"):
            self.create()
        row = self.row()
        for held, release in (([2,2,88],[]), ([0,88],[]), ([101,88],[]), ([],[]), ([],[88,2])):
            with self.assertRaisesRegex(RuntimeError, "duplicate|unissued"):
                self.q("""SELECT save_edition_reservations(%s,%s,%s,1,100,1,100,
                    %s::int[],%s::int[],ARRAY[]::int[],%s,%s)""",
                    (self.handle,self.old,row["reservation_revision"],held,release,str(uuid.uuid4()),self.actor))
        self.assertEqual(self.counters(), (1, 0, 99))

    def test_cancellation_and_tombstones_never_free_numbers(self):
        unit = self.allocate()[0]["allocation"]
        self.q("UPDATE edition_orders SET status='cancelled' WHERE id=%s", (unit["id"],))
        self.q("""INSERT INTO edition_allocation_tombstones(source_channel,external_order_id,
            external_line_item_id,unit_ordinal,shopify_product_gid,former_edition_number,repair_key,edition_run_id)
            VALUES ('etsy',%s,'line',1,%s,3,'fixture',%s)""", (self.handle,self.gid,self.old))
        for text in ("001","003"):
            with self.assertRaisesRegex(RuntimeError, "already issued"):
                self.save(text)
        self.save("002")
        self.assertEqual(self.counters(), (4, 1, 97))
        self.save("", release=[2])
        self.assertEqual([r["allocation"]["edition_number"] for r in self.allocate(quantity=2)], [2,4])
        self.assertEqual(self.counters(), (5, 3, 96))

    def test_legacy_cursor_stays_independent_and_hold_cannot_be_bypassed(self):
        edits.save(self.handle, run_id=self.old, expected_next=1, next_number=87,
                   request_id=str(uuid.uuid4()), actor_id=self.actor)
        self.save("088,099")
        self.assertEqual(self.counters(), (87, 0, 12))
        self.assertEqual([u["allocation"]["edition_number"] for u in self.allocate(quantity=2)], [87,89])
        self.assertEqual(self.counters(), (90, 2, 10))
        self.save("099",release=[88])
        self.assertEqual(self.counters(), (88, 2, 11))
        self.assertEqual(self.allocate()[0]["allocation"]["edition_number"], 88)
        self.assertEqual(self.counters(), (90, 3, 10))

    def test_existing_orders_are_preserved_and_released_number_is_mirrored(self):
        first = self.allocate()[0]["allocation"]
        self.save("002,009")
        self.allocate(quantity=2)
        self.save("009",release=[2])
        row = backend.get_product_edition_metafield_payload(self.handle,ensure_schema_first=False)
        self.assertFalse(row["allocation_blocked"])
        self.assertEqual((row["next_edition_number"],row["remaining_count"]),(2,96))
        self.assertEqual(self.q("SELECT * FROM edition_orders WHERE id=%s",(first["id"],))[0]["edition_number"],1)
        with self.assertRaisesRegex(RuntimeError,"already issued"):
            self.save("003,009")
        self.assertEqual(self.allocate()[0]["allocation"]["edition_number"],2)
        self.assertEqual(self.counters(), (5,4,95))

    def test_shopify_mirror_failure_verified_retry_and_issue(self):
        self.save("002,004", edition_total=4)
        with patch.object(shopify_sync, "sync_complete_product_edition_metafields", side_effect=RuntimeError("offline")):
            with self.assertRaisesRegex(RuntimeError, "offline"):
                backend.sync_product_edition_metafields(self.handle,ensure_schema_first=False)
        self.q("UPDATE edition_runs SET sync_retry_at=now() WHERE id=%s", (self.old,))
        self.assertIn(self.handle, edition_versions.pending(50))
        for sold, left, cursor in [(0,2,1),(1,2,1),(3,0,5),(3,1,4)]:
            if sold == 1:
                self.save("004",issue=[2])
            elif left == 0:
                self.allocate(quantity=2)
            elif left == 1:
                self.save("",release=[4])
            with patch.object(shopify_sync, "sync_complete_product_edition_metafields",return_value={}) as sync:
                backend.sync_product_edition_metafields(self.handle,ensure_schema_first=False)
            self.assertTrue(sync.call_args.kwargs["verify"] and sync.call_args.kwargs["compare"])
            inputs = shopify_sync.complete_product_edition_metafield_inputs(sync.call_args.args[0])
            values = {field["key"]:field["value"] for field in inputs}
            for key in ("remaining_count","edition_remaining"):
                self.assertEqual(values[key], str(left))
            self.assertEqual(values["edition_sold_count"], str(sold))
            self.assertEqual(values["edition_next_number"], str(cursor))
            self.assertEqual(values["is_sold_out"], str(left==0).lower())
            self.assertEqual(values["edition_label"], "Original")
            self.assertNotIn("held_numbers", values)
            self.assertNotIn(self.handle, edition_versions.pending(50))
