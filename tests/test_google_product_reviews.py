"""Offline checks. All reviews, customers, offers and ratings are synthetic."""
from copy import deepcopy
from hashlib import sha256
import inspect
import os
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from lxml import etree
import pytest

import google_product_reviews as feed
from reviews_store import ReviewsStore
from scripts.build_google_review_evidence import catalog

URL = "https://www.sportscaveshop.com/products/fixture"
OFFER = "shopify_AU_101_202"
VARIANT = "gid://shopify/ProductVariant/202"
CATALOG = {"as_of": "2026-12-22", "products": {
    "101": {"url": URL, "offers": {OFFER: "X", "shopify_AU_101_203": "Y"}}}}


def review(n=1, **changes):
    return dict({
        "id": f"00000000-0000-4000-8000-{n:012d}", "source": "sports_cave",
        "source_store_id": "", "source_review_id": f"native-purchase:private-{n}",
        "source_fingerprint": None, "author_key": f"hash-{n}", "metadata": {},
        "status": "PUBLISHED", "review_type": "PRODUCT", "rating": n % 5 + 1,
        "created_at": "2025-06-12T01:02:03+10:00", "title": "Print & frame",
        "body": "Mixed <opinions> — café", "verified_purchase": True, "order_bound": True,
        "product_id": "gid://shopify/Product/101", "handle": "fixture", "product_handle": "fixture",
        "product_url": URL, "catalog_status": "ACTIVE", "canonical_url": URL, "catalog_title": "Fixture",
        "variants": {VARIANT: "X", "gid://shopify/ProductVariant/203": "Y"},
        "shop_alias": False, "test_author": False, "has_media": False, "reward_status": None,
        "email": "private@example.invalid", "order_id": "private-order", "reviewer_name": "private-name"
    }, **changes)


def sample(n):
    return [review(i) for i in range(n)]


def test_boundary_privacy_stars_escaping_and_original_dates():
    rows = sample(50)
    rows[3].update(has_media=True, reward_status="SENT")
    before = deepcopy(rows)
    audit = feed.build(rows[:49], {}, CATALOG)
    assert audit.xml is None and "1 more" in audit.issue and audit.validated
    result = feed.build(rows, {}, CATALOG)
    assert result.eligible == 50 and result.incentivized == 1 and result.xml
    assert rows == before and b"private" not in result.xml and b"hash-" not in result.xml
    doc = etree.fromstring(result.xml)
    etree.XMLSchema(etree.parse(str(feed.SCHEMA))).assertValid(doc)
    assert doc.findtext("version") == "2.5"
    assert doc.findtext("publisher/name") == "Sports Cave"
    assert len(doc.findall("reviews/review")) == 50
    assert len(set(doc.xpath("//review_id/text()"))) == 50
    assert doc.xpath("//overall/text()") == list("12345") * 10
    assert doc.xpath("//reviewer/name[@is_anonymous='true']/text()") == ["Anonymous"] * 50
    first = doc.find("reviews/review")
    assert first.findtext("review_timestamp") == "2025-06-11T15:02:03Z"
    assert first.findtext("content") == rows[0]["body"]
    assert first.findtext("title") == rows[0]["title"]
    assert first.findtext("review_url") == "https://www.sportscaveshop.com/pages/reviews"
    assert first.findtext("products/product/product_url") == URL
    assert first.xpath(".//offer_id/text()") == [OFFER, "shopify_AU_101_203"]
    assert first.xpath(".//sku/text()") == ["X", "Y"]
    assert doc.xpath("//is_incentivized_review/text()").count("true") == 1
    assert feed.build(rows, {}, CATALOG).xml == result.xml


@pytest.mark.parametrize("changes,reason", [
    ({"status": "SPAM"}, "Spam"), ({"metadata": {"spam": True}}, "Spam"),
    ({"status": "PENDING"}, "Unpublished"), ({"status": "ARCHIVED"}, "Unpublished"),
    ({"test_author": True}, "Internal"), ({"body": "Internal test only"}, "Internal"),
    ({"review_type": "STORE"}, "Not a product"), ({"shop_alias": True}, "Unsupported"),
    ({"source": "shop_app"}, "Unsupported"), ({"source": "csv"}, "Unconfirmed"),
    ({"source": "judgeme"}, "Unconfirmed"), ({"source_store_id": "other"}, "Unconfirmed"),
    ({"verified_purchase": False}, "Purchase"), ({"order_bound": False}, "Purchase"),
    ({"source_review_id": None}, "Missing"), ({"rating": 0}, "Invalid rating"),
    ({"metadata": {"date_known": False}}, "Missing"), ({"created_at": "2999-01-01T00:00:00Z"}, "Missing"),
    ({"title": "", "body": ""}, "No review"), ({"title": "Me@example.com"}, "Possible"),
    ({"body": "My order #SC12345 arrived"}, "Possible"),
    ({"metadata": {"sentiment_conditioned": True}}, "Incentive tied"),
    ({"has_media": True}, "Incentive unconfirmed"), ({"reward_status": "CANCELLED"}, "Incentive unconfirmed"),
    ({"reward_status": "SENT", "metadata": {"is_incentivized_review": False}}, "Incentive unconfirmed"),
    ({"catalog_status": "DRAFT"}, "Missing or inactive"), ({"canonical_url": URL + "?order=12"}, "No canonical"),
    ({"product_handle": "other"}, "Conflicting"), ({"metadata": {"product_hints": {"product_id": "202"}}}, "Conflicting"),
    ({"body": "So happy I bought a Kobe", "catalog_title": "50/50 – Shohei Ohtani Wall Art"}, "Kobe"),
    ({"variants": {VARIANT: "other"}}, "No verified"), ({"variants": {}}, "No verified"),
])
def test_exclusion(changes, reason):
    result = feed.build([review(**changes)], {}, CATALOG)
    assert result.eligible == 0 and result.xml is None and sum(result.reasons.values()) == 1
    assert next(iter(result.reasons)).startswith(reason)


def test_original_sources_do_not_inherit_provider_ownership_or_disclosure(monkeypatch):
    legacy = "aaaaaaaa-1111-2222-3333-444444444444"
    handle = "review-" + legacy
    key = sha256(handle.encode()).hexdigest()
    entry = {"source": "new-rre-flow", "product": "101", "incentivized": False}
    row = review(51, source="judgeme", source_review_id=handle, source_store_id=feed.SHOP,
                 verified_purchase=False, order_bound=False, rating=1)
    monkeypatch.setattr(feed, "IMPORTED_VERIFIED", {legacy: True})
    result = feed.build([row] + sample(49), {key: entry}, CATALOG)
    assert result.included["Judge.me request"] == 1 and result.xml
    assert ET.fromstring(result.xml).findtext("reviews/review/review_id") == "judgeme:" + handle
    for source in ("etsy", "shop-app", "wizard", "unknown"):
        assert not feed.build([row], {key: dict(entry, source=source)}, CATALOG).eligible
    for changes in ({"product": "102"}, {"incentivized": None}):
        assert not feed.build([row], {key: dict(entry, **changes)}, CATALOG).eligible
    assert not feed.build([dict(row, source_store_id="foreign")], {key: entry}, CATALOG).eligible


def test_duplicates_and_shared_short_text():
    rows = sample(49)
    rows += [review(50, source_review_id=rows[0]["source_review_id"]),
             review(51, author_key=rows[1]["author_key"])]
    audit = feed.build(rows, {}, CATALOG)
    assert audit.eligible == 49 and audit.reasons == {"Duplicate review": 2} and audit.xml is None


def test_actual_xsd_failure_and_missing_validator_block_download(monkeypatch):
    rows = sample(50)
    xml = feed._serialize([(r, {OFFER: "X"}, False) for r in rows])
    monkeypatch.setattr(feed, "_serialize", lambda accepted: xml.replace(b"2.5</version>", b"2.4</version>"))
    result = feed.build(rows, {}, CATALOG)
    assert result.eligible == 50 and result.xml is None and "validation failed" in result.issue
    monkeypatch.setattr(feed, "_serialize", lambda accepted: xml)
    monkeypatch.setattr(feed, "SCHEMA", feed.BASE / "missing.xsd")
    assert feed.build(rows, {}, CATALOG).xml is None


def test_streamlit_removes_the_previous_download_after_reaudit():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string("""
from unittest.mock import Mock
import streamlit as st
from reviews_page import google_export
from tests.test_crm import ADMIN
from tests.test_google_product_reviews import sample
store = Mock()
store.google_review_rows.side_effect = lambda user: sample(st.session_state.get("n", 50))
google_export(store, ADMIN)
""").run(timeout=10)
    assert not app.exception and not app.get("download_button")
    # Streamlit 1.68 reruns only the fragment on click, outside the page script.
    with patch.object(feed, "export", side_effect=lambda s, u: feed.build(s.google_review_rows(u), {}, CATALOG)):
        app.button(key="rv_google_export").click().run(timeout=10)
        assert not app.exception and len(app.get("download_button")) == 1
        app.session_state["n"] = 49
        app.button(key="rv_google_export").click().run(timeout=10)
        assert not app.exception and app.warning and not app.get("download_button")


def test_full_select_rechecks_permission_and_ignores_table_filters():
    store = ReviewsStore()
    with patch("reviews_store.require", side_effect=PermissionError), patch.object(store, "_read_query") as query:
        with pytest.raises(PermissionError):
            store.google_review_rows({})
        query.assert_not_called()
    with patch("reviews_store.require"), patch.object(store, "_read_query", side_effect=[[], ["fresh"]]) as query:
        assert store.google_review_rows({}) == []
        assert store.google_review_rows({}) == ["fresh"]
        sql = query.call_args.args[1].upper()
        assert sql.strip().startswith("SELECT") and " LIMIT " not in sql and " OFFSET " not in sql
        assert "LEFT JOIN SHOPIFY_PRODUCTS" in sql and "SC_REVIEW_REWARDS" in sql


def test_ui_rebuilds_and_cannot_reuse_success_on_failure():
    import reviews_page as page
    store = Mock()
    store.google_review_rows.side_effect = [sample(50), sample(49), RuntimeError("secret")]
    user = {"id": "staff"}
    with patch.object(page, "st") as ui, patch.object(page, "require"), patch.object(
            feed.json, "loads", side_effect=[{}, CATALOG, {}, CATALOG]):
        run = inspect.unwrap(page.google_export)
        ui.columns.return_value = [ui.container(), ui.container()]
        ui.button.return_value = False
        run(store, user)
        store.google_review_rows.assert_not_called()
        ui.button.return_value = True
        run(store, user)
        assert ui.download_button.call_args.kwargs["data"] == feed.build(sample(50), {}, CATALOG).xml
        run(store, user)
        ui.warning.assert_called_once()
        run(store, user)
        ui.error.assert_called_once()
        ui.download_button.assert_called_once()
        run(store, user, Mock(side_effect=PermissionError))
        assert store.google_review_rows.call_count == 3


def test_catalog_requires_exact_merchant_evidence():
    row = {"channel": "Online", "feed label": "AU", "brand": "Sports Cave", "id": OFFER,
           "merchant item id": VARIANT, "item group id": "shopify_AU_101",
           "link": URL + "?variant=202&country=AU", "sku": "X"}
    assert catalog([row]) == {"101": {"url": URL, "offers": {OFFER: "X"}}}
    for changes in ({"id": "101"}, {"link": URL + "?variant=303"}, {"item group id": "shopify_AU_404"},
                    {"merchant item id": "202"}, {"channel": "Local"}):
        with pytest.raises(ValueError):
            catalog([dict(row, **changes)])


@unittest.skipUnless(os.getenv("CRM_TEST_POSTGRES") == "1", "Disposable PostgreSQL required")
class GoogleExportDatabaseTests(unittest.TestCase):
    def test_full_refresh_and_zero_mutations(self):
        from tests.crm_db_fixture import connect
        from tests.test_crm import ADMIN
        store = ReviewsStore(connect)
        store.q("""CREATE TABLE IF NOT EXISTS shopify_products(shopify_product_id text PRIMARY KEY,
                 title text, handle text, status text, image_url text, online_store_url text)""")
        store.q("""CREATE TABLE IF NOT EXISTS shopify_variants(shopify_variant_id text PRIMARY KEY,
                 shopify_product_id text, sku text)""")
        store.q("ALTER TABLE shopify_products ADD COLUMN IF NOT EXISTS raw_json jsonb")
        pid = "gid://shopify/Product/101"
        store.q("INSERT INTO shopify_products VALUES(%s,'Frame','fixture','ACTIVE','',%s)", (pid, URL))
        store.q("INSERT INTO shopify_variants VALUES(%s,%s,'X')", (VARIANT, pid))
        store.q("""INSERT INTO sc_reviews(source, source_review_id, product_id, customer_id, order_id,
                  reviewer_name, rating, body, status, verified_purchase, dedupe_key)
                  SELECT 'sports_cave', 'private-'||i, %s, 'customer-'||i, 'order-'||i,
                  'Collector', 1, 'Frame arrived broken', 'PUBLISHED', true, 'fixture-'||i
                  FROM generate_series(1,51) i""", (pid,))
        try:
            before = store.q("SELECT * FROM sc_reviews ORDER BY id")
            first = feed.build(store.google_review_rows(ADMIN), {}, CATALOG)
            assert first.eligible == 51 and first.xml
            assert store.q("SELECT * FROM sc_reviews ORDER BY id") == before
            store.q("DELETE FROM shopify_variants WHERE shopify_product_id=%s", (pid,))
            store.q("""UPDATE shopify_products SET raw_json=jsonb_build_object('variants',
                     jsonb_build_array(jsonb_build_object('id',%s::text,'sku','X')))
                     WHERE shopify_product_id=%s""", (VARIANT, pid))
            assert feed.build(store.google_review_rows(ADMIN), {}, CATALOG).xml == first.xml
            store.q("UPDATE sc_reviews SET status='SPAM' WHERE source_review_id IN ('private-1','private-2')")
            second = feed.build(store.google_review_rows(ADMIN), {}, CATALOG)
            assert second.eligible == 49 and second.xml is None and second.reasons["Spam"] >= 2
        finally:
            store.q("UPDATE sc_reviews SET status='ARCHIVED' WHERE product_id=%s", (pid,))
