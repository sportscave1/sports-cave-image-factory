# Upload pricing protection — 30 November 2026

Task `20261130-379d8217`, owner `codex-pricing-01a22a0b-20261130`.
User explicitly authorised investigation, correcting the affected live prices,
and pushing the upload fix live. Release base: current canonical live commit
`5b29833c0152f030b155147914e889590b881cc7`, fast-forwarded into this task only.

## Findings

Chautauqua (`gid://shopify/Product/9376016105779`, handle
`chautauqua-horse-racing-art`) had Black/Oak/White XL prices of AUD349 and
Large compare-at prices of AUD349. Five independent active standard wall-art
listings (James Harden, Without a Fight, Black Caviar, LeBron James and Latrell
Mitchell) consistently returned AUD339 for those fields through live Admin reads.
The other fourteen size/price combinations matched.

The current code's default ladder already contains AUD339. However, the upload
generator exported a numeric reference matrix even for existing products, allowed
saved variant prices to override the default matrix, carried saved pricing
clauses into the final prompt, and advertised a six-price exception alongside
preservation instructions. That permits stale copied/saved values to become
mutation inputs. The original external upload transcript was not available;
the exact individual tool call that wrote AUD349 is not proven.

## Live correction

One `productVariantsBulkUpdate`, with partial updates disabled, changed exactly
six fields on the above product: three XL `price` values and three Large
`compareAtPrice` values, AUD349 to AUD339. Inputs omitted every other field.
A fresh independent read of all sixteen variants confirmed exactly these six
differences, unchanged variant IDs and unchanged other prices/RRPs. No other
products, price lists, currencies, inventory, media or edition counters were
modified by the correction.

## Prevention

- Copied and automatic upload instructions no longer export numeric prices,
  calculated discounts or RRPs from cached metadata/default tables.
- Saved pricing clauses and the old implicit pricing-update flag cannot supply
  prices to the exported brief. Other custom clauses and SKU/inventory settings
  retain their existing scope.
- Existing products, full refreshes, retries and Smart Upload's recovered-existing
  branch require a fresh exact-product price baseline, omit price fields from
  mutations, preserve variants and Markets, and independently verify readback.
  They must report concurrent differences, never restore stale baseline prices.
- New products require fresh matching live-store pricing with source IDs and
  readback. Missing or conflicting evidence leaves creation unfinished rather
  than falling back to a numeric default.

The execution surface is an external prompt-driven uploader, so this strengthens
its instructions and removes stale inputs; it is not a server-side proxy that
can intercept every Shopify mutation. Previously copied ChatGPT messages remain
unchanged: new runs must copy/generate the current prompt.

Validation: focused offline upload/prompt/Smart workflow regression suite,
Render topology invariant and whitespace checks. Production release uses the
existing canonical service; no Blueprint or infrastructure changes are needed.
