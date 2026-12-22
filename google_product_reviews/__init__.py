"""Staff-only, full Google Product Ratings snapshots. No writes or network calls."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from xml.etree import ElementTree as ET

from reviews_model import product_gid
from reviews_widget import EXCLUDED, IMPORTED_VERIFIED, CONFIRMED_IMPORT_IDS

BASE = Path(__file__).resolve().parent
SHOP = "sportscave-nb.myshopify.com"
MINIMUM = 50
SCHEMA = BASE / "product_reviews.xsd"
SOURCES = {"new-rre-flow": "Judge.me request", "shop-app": "Shop via Judge.me",
           "etsy": "Etsy via Judge.me", "wizard": "Judge.me import wizard",
           "google-business": "Google Business via Judge.me", "all-reviews-page": "Judge.me reviews page"}
PRIVATE = re.compile(
    r"@|https?://|www\.|(?:\d[\s().+-]*){8,}|#\s*\d{4,}|"
    r"\b(?:order|invoice|tracking|shipment|confirmation)\s*(?:number|no\.?|id|ref)?\s*[:#-]?\s*[a-z-]*\d+",
    re.I)
TEST = re.compile(r"\b(?:qa|internal (?:test|review)|test (?:review|submission|order)|do not publish|dummy review|lorem ipsum)\b"
                  r"|^(?:test(?:ing)?\s*)+[.!]*$", re.I)


@dataclass
class Audit:
    as_of: str
    totals: Counter = field(default_factory=Counter)
    included: Counter = field(default_factory=Counter)
    reasons: Counter = field(default_factory=Counter)
    published: int = 0
    incentivized: int = 0
    validated: bool = False
    issue: str = ""
    xml: bytes | None = None

    @property
    def eligible(self):
        return sum(self.included.values())


def _origin(row, archive):
    meta = row["metadata"]
    key = hashlib.sha256((row["source_review_id"] or "").encode()).hexdigest()
    if row["source"] == "shop_app":
        return "Shop app", {}
    if row["shop_alias"] or meta.get("shop_app") or meta.get("syndicated"):
        return "Syndicated", {}
    if row["source"] == "judgeme":
        entry = archive.get(key, {})
        return SOURCES.get(entry.get("source"), "Unconfirmed Judge.me import"), entry
    if row["source"] == "sports_cave":
        return "Sports Cave", {}
    return "Unknown / CSV", {}


def _reason(row, source, entry):
    meta = row["metadata"]
    title, body = row["title"].strip(), row["body"].strip()
    if row["status"] == "SPAM" or meta.get("is_spam") or meta.get("spam"):
        return "Spam"
    if (row["test_author"] or any(meta.get(k) for k in ("qa", "test", "internal", "is_test"))
            or TEST.search(title) or TEST.search(body)):
        return "Internal / QA"
    if row["status"] != "PUBLISHED":
        return "Unpublished"
    if row["review_type"] != "PRODUCT":
        return "Not a product review"
    if source in ("Shop app", "Shop via Judge.me", "Etsy via Judge.me", "Google Business via Judge.me", "Syndicated"):
        return "Unsupported syndicated review"
    if not row["source_review_id"] or not row["source_review_id"].strip():
        return "Missing original review ID"
    if source == "Judge.me request":
        if row["source_store_id"] != SHOP:
            return "Unconfirmed store ownership"
        if row["source_review_id"].endswith(EXCLUDED):
            return "Hidden on storefront"
        if product_gid(entry["product"]) != row["product_id"]:
            return "Original product differs from OS"
        if not (IMPORTED_VERIFIED.get(row["source_review_id"][-36:]) is True
                or str(row["id"]) in CONFIRMED_IMPORT_IDS):
            return "Purchase unconfirmed"
    elif source == "Sports Cave" and row["source_store_id"] in ("", SHOP):
        if not row["verified_purchase"] or not row["order_bound"]:
            return "Purchase unconfirmed"
    else:
        return "Unconfirmed source or ownership"
    if type(row["rating"]) is not int or not 1 <= row["rating"] <= 5:
        return "Invalid rating"
    if not body and not title:
        return "No review text"
    if PRIVATE.search(title + " " + body):
        return "Possible contact or order details"
    if not meta.get("date_known", True) or not _timestamp(row["created_at"]):
        return "Missing or invalid original date"
    if meta.get("sentiment_conditioned"):
        return "Incentive tied to rating"
    if row["catalog_status"] != "ACTIVE" or not product_gid(row["product_id"]):
        return "Missing or inactive product"
    handle = row["handle"] or ""
    url = row["canonical_url"]
    if (not re.fullmatch(r"[a-z0-9-]+", handle)
            or url != "https://www.sportscaveshop.com/products/" + handle):
        return "No canonical product URL"
    hints = meta.get("product_hints") or {}
    if (row["product_handle"] not in ("", handle) or row["product_url"] not in ("", url)
            or hints.get("product_id") and product_gid(hints["product_id"]) != row["product_id"]
            or hints.get("product_handle") and hints["product_handle"] != handle
            or hints.get("product_url") and hints["product_url"] != url):
        return "Conflicting product references"
    product = (row["catalog_title"] or "") + " " + handle
    if re.search(r"\b(?:shohei|ohtani)\b", product, re.I) and re.search(
            r"\b(?:kobe|bryant|mamba)\b", title + " " + body, re.I):
        return "Kobe review on Ohtani product"
    return ""


def _timestamp(value):
    try:
        at = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        if at and at.tzinfo and at <= datetime.now(timezone.utc):
            return at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        pass
    return None


def _incentive(row, entry):
    explicit = row["metadata"].get("is_incentivized_review", entry.get("incentivized"))
    if "incentivized" in entry and explicit is not entry["incentivized"]:
        return None
    reward = row["reward_status"]
    if reward:
        if explicit is False or reward == "CANCELLED":
            return None
        return True
    if type(explicit) is bool:
        return explicit
    # Native rewards are only offered for media. Absence of a payout is not
    # evidence that a media reviewer wasn't offered one.
    if ("is_incentivized_review" not in row["metadata"]
            and row["source"] == "sports_cave" and not row["has_media"]):
        return False
    return None


def _offers(row, products):
    pid = row["product_id"].rsplit("/", 1)[-1]
    mapping = products.get(pid)
    if not mapping or mapping["url"] != row["canonical_url"]:
        return {}
    variants = row["variants"] or {}
    sku_hint = (row["metadata"].get("product_hints") or {}).get("product_sku")
    result = {}
    for offer, sku in mapping["offers"].items():
        match = re.fullmatch(r"shopify_AU_(\d+)_(\d+)", offer)
        if match and match[1] == pid and (not sku_hint or sku_hint == sku):
            variant = "gid://shopify/ProductVariant/" + match[2]
            if variant in variants and (variants[variant] or "") == sku:
                result[offer] = sku
    return result


def _keys(row):
    yield ("os", str(row["id"]))
    yield ("provider", row["source"], row["source_review_id"])
    if row["source_fingerprint"]:
        yield ("fingerprint", row["source_fingerprint"])
    if row["author_key"]:
        content = " ".join((row["body"] or row["title"]).casefold().split())
        yield ("copy", row["author_key"], row["product_id"], row["rating"], content)


def _serialize(accepted):
    feed = ET.Element("feed")
    child = ET.SubElement
    child(feed, "version").text = "2.5"
    child(child(feed, "publisher"), "name").text = "Sports Cave"
    reviews = child(feed, "reviews")
    for row, offers, incentive in accepted:
        review = child(reviews, "review")
        # Native source keys can be token hashes or derived from order details.
        identity = row["source_review_id"] if row["source"] == "judgeme" else str(row["id"])
        child(review, "review_id").text = row["source"] + ":" + identity
        child(child(review, "reviewer"), "name", is_anonymous="true").text = "Anonymous"
        child(review, "review_timestamp").text = _timestamp(row["created_at"])
        if row["title"].strip() and row["body"].strip():
            child(review, "title").text = row["title"]
        child(review, "content").text = row["body"] if row["body"].strip() else row["title"]
        child(review, "review_url", type="group").text = "https://www.sportscaveshop.com/pages/reviews"
        child(child(review, "ratings"), "overall", min="1", max="5").text = str(row["rating"])
        product = child(child(review, "products"), "product")
        ids = child(product, "product_ids")
        skus = sorted(set(offers.values()) - {""})
        if skus:
            parent = child(ids, "skus")
            for sku in skus:
                child(parent, "sku").text = sku
        child(child(ids, "brands"), "brand").text = "Sports Cave"
        parent = child(ids, "offer_ids")
        for offer in sorted(offers):
            child(parent, "offer_id").text = offer
        child(product, "product_url").text = row["canonical_url"]
        child(review, "is_verified_purchase").text = "true"
        child(review, "is_incentivized_review").text = "true" if incentive else "false"
    ET.indent(feed)
    return ET.tostring(feed, encoding="UTF-8", xml_declaration=True)


def _validate(xml, count):
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    schema = etree.XMLSchema(etree.parse(str(SCHEMA), parser))
    root = etree.fromstring(xml, parser)
    schema.assertValid(root)
    if len(root.findall("reviews/review")) != count:
        raise ValueError("Incomplete review feed")


def build(rows, archive, catalog):
    audit = Audit(catalog["as_of"])
    accepted, seen = [], set()
    for row in rows:
        source, entry = _origin(row, archive)
        audit.totals[source] += 1
        audit.published += row["status"] == "PUBLISHED"
        reason = _reason(row, source, entry)
        if not reason:
            offers = _offers(row, catalog["products"])
            incentive = _incentive(row, entry)
            keys = set(_keys(row))
            if keys & seen:
                reason = "Duplicate review"
            elif not offers:
                reason = "No verified Merchant Center offer"
            elif incentive is None:
                reason = "Incentive unconfirmed or conflicting"
            else:
                seen.update(keys)
                audit.included[source] += 1
                audit.incentivized += incentive
                accepted.append((row, offers, incentive))
        if reason:
            audit.reasons[reason] += 1
    if audit.eligible < MINIMUM:
        audit.issue = f"Google requires {MINIMUM} eligible reviews. {MINIMUM - audit.eligible} more needed."
    if not accepted:
        return audit
    try:
        xml = _serialize(accepted)
        _validate(xml, audit.eligible)
    except Exception:
        # Validator messages can contain customer text. Never return invalid bytes.
        audit.issue = (audit.issue + " Google XML 2.5 validation failed. Check the schema, validator and review text.").strip()
        return audit
    audit.validated = True
    if audit.eligible >= MINIMUM:
        audit.xml = xml
    return audit


def export(store, user):
    rows = store.google_review_rows(user)
    archive = json.loads((BASE / "provenance.json").read_text(encoding="utf-8"))
    path = Path(os.environ.get("GOOGLE_REVIEW_MERCHANT_CATALOG") or BASE / "merchant.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    return build(rows, archive, catalog)
