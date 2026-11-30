"""Live Shopify pricing authority for generated upload instructions; no I/O."""

EXISTING_PRICE_PROTECTION = """EXISTING PRODUCT — LIVE PRICE LOCK
The exact existing Shopify product's current live prices are authoritative. Before updating it, read every variant ID, selected options, selling price and compare-at/RRP directly from Shopify; record this fresh baseline, including null/blank compare-at values and currency/Market context. Saved upload metadata, copied prompts, reference tables, pricing_update flags and Full Standardisation are not pricing authority.
For every existing-product update, retry and recovered existing-design branch, omit price and compareAtPrice (and REST price/compare_at_price) from all mutation inputs, including nested variants in productSet. Do not resend baseline prices: omission prevents overwriting a concurrent live price change. Preserve all existing variant IDs and market/price-list prices; do not delete/recreate variants or replace them with a new-product matrix. If a required variant is missing, leave pricing untouched and report it for a separate explicit pricing workflow.
After the update, freshly read the same variant IDs and verify prices/RRPs against the baseline. If any price differs, report the exact difference and re-read for concurrent changes; do not restore cached prices or claim price verification passed. A separate price change requires a new explicit instruction specifying the affected variants and live source/amounts; this upload never grants it. This live price lock takes precedence over every saved or new-product pricing instruction."""

NEW_PRODUCT_LIVE_PRICING = """NEW PRODUCT — VERIFY LIVE PRICES
Before creation, read live Sports Cave standard wall-art prices/RRPs for the same Frame/Size and currency/Market. Record source product/variant IDs, values and blanks. Never use cached prices or defaults. If the source cannot be verified or matching live prices disagree, leave creation unfinished and report it. Read back created prices/RRPs against that source. An existing listing always uses the live price lock."""


def without_saved_pricing(lines):
    """Saved template clauses cannot reintroduce pricing into an upload."""
    import re
    return [line for line in lines if not re.search(
        r'price|pricing|\brrp\b|\bsaving\b|discount|(?:A?\$|AUD)\s*\d|'
        r'\b(?:Black|Oak|White|Unframed)\s*\|\s*(?:XL|L|M|S)\s*\|\s*\d', str(line), re.I)]
