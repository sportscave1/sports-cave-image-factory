# Google Product Ratings export

In **Reviews → Overview**, click **Export Google Product Reviews**. Each click
checks access and reads the entire OS review, reward and product snapshot in
one SELECT. Table filters, cached pages and star ratings do not control selection.
The audit lists the original sources and assigns one primary exclusion per row.
**Download validated XML** serves the exact checked bytes only after both
[Google’s 50-review minimum](https://support.google.com/merchants/answer/6098512?hl=en)
and [schema 2.5](https://developers.google.com/product-review-feeds/schema/) pass.
There is no public feed endpoint, upload, scheduled job, review update or
Google Customer Reviews setting change.

## Read-only audit on 22 December 2026

The 214 published records comprise 209 Judge.me archive imports and five
subsequent Shop app reviews. The full query also found five archived internal
tests. All 209 original handles matched the OS identity set. The archive's
source column distinguishes reviews requested by Sports Cave from reviews
copied through Judge.me. A verified buyer badge alone does not establish
ownership.

| Original source | Published | Eligible | Primary exclusions |
| --- | ---: | ---: | --- |
| Judge.me request flow | 38 | 20 | 17 draft products, 1 Kobe review attached to 50/50 – Shohei Ohtani |
| Etsy via Judge.me | 17 | 0 | 16 syndicated product reviews, 1 store review |
| Shop via Judge.me | 14 | 0 | 14 syndicated product reviews |
| Shop app | 5 | 0 | 5 syndicated product reviews |
| Judge.me import wizard | 132 | 0 | 132 store reviews |
| Google Business via Judge.me | 5 | 0 | 5 store reviews |
| Judge.me reviews page | 3 | 0 | 3 store reviews |
| **Total** | **214** | **20** | **194 excluded** |

The 194 exclusions sum to 141 store reviews, 35 syndicated product reviews,
17 inactive products and one conflicting product. Across all statuses the
total is 219 checked, 199 excluded. There were no additional spam or
duplicate exclusions. The review mentioning Kobe was withheld without
reassignment. Content review identified this mismatch and the exporter
checks it on every run. Product and variant checks cannot infer every possible
subject mismatch in new free text.

The eligible set includes 19 five-star reviews and one four-star review on
18 products. No low-rating threshold applies. The merchant confirmed that
none of the 38 original request-flow reviewers were offered incentives.
The 20 eligible reviews matched the original text, ratings, timestamps and
products and 288 verified online offers. The in-memory XML passed the XSD.
**30 more eligible reviews are needed.** No customer XML was saved or submitted.

## Evidence and refresh

- `google_product_reviews/provenance.json` maps SHA-256 hashes of original
  handles to source and original product ID. Only the 38 confirmed request
  records include an incentive decision. Regenerate with
  `python scripts/build_google_review_evidence.py provenance <original.csv>`
  using the exact private export described in [the migration report](REVIEWS_MIGRATION_REPORT.md).
  Keep that CSV outside Git. Unrecognized imports are withheld. The existing
  merchant verification list confirms purchases. Native reviews must be
  order-bound and verified. Native media rewards are rating-independent.
  Missing media reward evidence, cancellations and conflicting claims are held.
- `google_product_reviews/merchant.json` contains 6,791 exact online AU Shopify
  offer IDs across 427 products from Sports Cave Merchant Center account
  `705475729`. The report was downloaded on 22 December 2026. Repeated local
  and translated copies are omitted. Each click rechecks product ID, URL,
  variant ID and SKU against the current OS catalog. Embedded product variants
  are used when the variants table has no entries for the product.
- Merchant Center is a dated reference, not queried live. To include new
  offers or remove retired ones, download **Products → All products → Download
  products** in that account. Run
  `python scripts/build_google_review_evidence.py merchant <products.zip> --output <merchant.json>`
  outside the live app. Review the report date and coverage. Set
  `GOOGLE_REVIEW_MERCHANT_CATALOG` to the trusted server-side JSON path or
  refresh the bundled file by omitting `--output`. An unreadable configured
  file blocks generation. The button shows the report date. Do not submit
  a partial catalog as a replacement for a previously submitted full feed.
- `google_product_reviews/product_reviews.xsd` is Google's
  [published XSD](https://www.google.com/shopping/reviews/schema/product/2.5/product_reviews.xsd)
  retrieved on 22 December 2026, SHA-256
  `8632ce08ecb56da2fa8e5c84da7167981d8703c239ba331e4616f0bb8e147a75`.
  Validation runs offline with lxml. Recheck the official schema when updating
  the integration.

Review IDs use the original Judge.me handle or the permanent native review UUID
with a provider prefix. Native token hashes, reviewer identities, email addresses,
order references, private media and merchant replies are omitted. The exporter
holds text containing likely contact or order details. Staff should review any
future qualifying file before manual submission.
