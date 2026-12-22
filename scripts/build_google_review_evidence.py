"""Minimize an offline Merchant Center download or the original Judge.me archive."""
import argparse
import csv
import hashlib
import io
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

DEST = Path(__file__).resolve().parents[1] / "google_product_reviews"
ARCHIVE_SHA = "cc99850aaf3aae5cf158a27f41c147b6bf1aafa474ae5c4c2542e0c84d2e4b5c"


def provenance(path):
    # Only this specific export is covered by the merchant's incentive confirmation.
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ARCHIVE_SHA:
        raise ValueError("Expected the original November 2026 published Judge.me export.")
    sources = {}
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
        key = hashlib.sha256(row["metaobject_handle"].encode()).hexdigest()
        sources[key] = {"source": row["source"], "product": row["product_id"]}
        if row["source"] == "new-rre-flow":
            sources[key]["incentivized"] = False
    return sources


def catalog(rows):
    products = {}
    for row in rows:
        if (row["channel"], row["feed label"], row["brand"]) != ("Online", "AU", "Sports Cave"):
            continue
        offer = row["id"]
        match = re.fullmatch(r"shopify_AU_(\d+)_(\d+)", offer)
        if not match:
            continue
        product, variant = match.groups()
        link = urlsplit(row["link"])
        if (row["item group id"] != offer.rsplit("_", 1)[0]
                or row["merchant item id"] != "gid://shopify/ProductVariant/" + variant
                or parse_qs(link.query).get("variant") != [variant]
                or link.scheme != "https" or link.netloc != "www.sportscaveshop.com"
                or not re.fullmatch(r"/products/[a-z0-9-]+", link.path)):
            raise ValueError("Inconsistent Merchant Center identifiers or link for " + offer)
        url = link._replace(query="", fragment="").geturl()
        entry = products.setdefault(product, {"url": url, "offers": {}})
        if entry["url"] != url or offer in entry["offers"]:
            raise ValueError("Ambiguous Merchant Center mapping for " + offer)
        entry["offers"][offer] = row["sku"]
    if not products:
        raise ValueError("No Sports Cave online offers in report.")
    return products


def merchant(path):
    with ZipFile(path) as archive:
        name, = archive.namelist()
        report = re.fullmatch(r"products_(\d{4}-\d\d-\d\d)_\d\d-\d\d-\d\d.tsv", name)
        if not report:
            raise ValueError("Expected a Merchant Center All products TSV download.")
        with archive.open(name) as stream:
            rows = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig"), delimiter="\t")
            return {"as_of": report[1], "products": catalog(rows)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("merchant", "provenance"))
    parser.add_argument("file", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = (merchant if args.kind == "merchant" else provenance)(args.file)
    output = args.output or DEST / (args.kind + ".json")
    if output.resolve() == args.file.resolve():
        parser.error("Choose a separate output path.")
    output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
