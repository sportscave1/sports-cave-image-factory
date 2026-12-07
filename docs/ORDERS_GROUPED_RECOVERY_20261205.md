# Grouped orders and pre-Save upload recovery — 5 December 2026

Task `20261205-cc8ca56f`, base `cd6399878f0b9186436b9cc660957b5f382ba619`.
The user requested diagnosis, companion hardening and safe requeue without
monitoring each customer's fulfilment to completion. This continues their
explicit instruction to commit and release the companion hardening.

## Diagnosis

Production receipts, allocation identities and read-only supplier UI inspection
identified two independent failures:

| Orders / allocations | Evidence | Cause |
| --- | --- | --- |
| SC3654: 1109/1110, editions 63/64; SC3659: 1117/1118, editions 65/66 | Two valid allocation ordinals share one original Shopify line. The supplier imports that line as one item with quantity two. The first allocation fails quantity validation; the second fails the one-allocation-per-item reservation. | The companion lacked a workflow to separate an imported quantity line before assigning individual numbered JPGs. The existing validation correctly prevented printing two identical edition numbers. |
| SC3656: 1112, edition 8; SC3659: 1116, edition 72 | Ten-minute supplier image-upload timeout, stage `uploaded`, `browser.started=false`, no artwork write or submission intent. Later sibling product selection/artwork passed independent verification. The saved upload baseline still contains those siblings' unselected products and empty artwork. | Pre-Save recovery demanded equality with the entire old order. Legitimate sibling progress made that equality permanently false; recovery deferred for fifteen minutes repeatedly. |
| SC3656: 1113; SC3659: 1119 | Own artwork and item QA verified; state `Waiting for order`. | These items are waiting correctly for their blocked siblings and fresh whole-order QA. They do not need another upload. |
| SC3607: 1057 | Supplier cancelled; Shopify financial status REFUNDED. Current Orders refund projection is `Refunded`, `closed=true`, `blocked=true` (checked 5 December). | Legitimately closed order. Preserve the cancellation/refund guards; do not recreate, requeue or pay it. |

The persisted timeout identifies the supplier upload stage, but does not identify
the upstream network/service reason that its upload stalled. No evidence shows
that an artwork Save was permitted on allocations 1112 or 1116. Do not describe
the provider's underlying outage as diagnosed from that timeout alone.

## Repair

Pre-Save recovery now advances only separately verified sibling product/image
changes. It re-reads each sibling's current source and mapping and verifies its
original uploaded bytes and asset identity. Only valid supplier-calculated quote
pairs may change before a new claim. Claim and the one-use Save permit still pin
the entire new supplier response, including current amounts. A completed unit
split can advance only its audited item structure; later sibling artwork still
requires its own independent verification. Deferred checks retain a bounded
reason and changed field paths, without customer/provider field values.

Quantity lines with two through ten current numbered allocation ordinals can be
separated on the same unpaid editable draft, provided the original grouped item
is blank and no copy has a prior supplier operation or customer hold. The
existing paired `merge-add` protocol adds one exact blank SKU/frame per extra
copy. The server proves each new item independently. It records one durable
intent before each new item's reference edit and the original quantity edit.
Those API PATCH bodies contain only `merchantReference` or `quantity: 1`;
artwork, editor data and metadata are omitted and preserved. Lost acknowledgements
only trigger readback. Temporary read timeouts, rate limits and server outages
retain the exact intent for later readback rather than creating a permanent
failure or sending another edit. An unused pre-permit token can be retired after fresh
unchanged-draft verification, with bounded retries and backoff.

Structural repairs serialize per supplier root. Admission rechecks sibling
receipts under the preparation/browser locks only after external reads finish;
an intervening claim discards admission. Pending structure is enrolled in each
ordinary artwork/product/QA claim and permit's optimistic commit boundary, so
an unused older handoff cannot race the repair. Unavailable readbacks back off
per repair and cannot starve another supplier root.

Only after all item IDs, references, ordinals and the unchanged total quantity
are verified are the original preparations returned to `Queued`. Their original
source snapshots stay immutable. Existing upload, Save, whole-order QA and
submission fences handle each individually numbered copy. Pending separation
blocks Reset; completed bindings survive a subsequent guarded Reset or retry.

Prodigi v5's current specification documents draft item quantity/reference
updates and preservation of omitted artwork/editor fields:
[official OpenAPI specification](https://www.prodigi.com/print-api/docs/openapi.yml).
The existing companion's Add product behavior was verified in the supplier UI
and offline browser tests. No extension files or installed version are replaced.

## Validation and release

All development tests use synthetic suppliers, allocations and a disposable
local PGlite database. They cover quantity two/three, exact per-copy uploads and
single-use Save permits, lost Add/PATCH acknowledgements, uncertain operations,
source/address/SKU/frame/quantity changes, invalid bindings, customer holds,
queue starvation, verified sibling progress and unchanged final permit fences.
The release gate includes these suites and existing consolidation/reset tests.

No schema, Render topology, owner activation setting, payment flow, Shopify
order or customer automation configuration is changed. Release follows the
existing reviewed `main` auto-deploy on the canonical services. Runtime release
and requeue receipts are retained in the task's ignored local evidence directory.
Verify release health and accepted recovery; do not wait for all customer orders
to complete.

### Live admission follow-up

PR46 deployed successfully, but live admission did not create repair jobs. A
guarded server trace identified `IdleInTransactionSessionTimeout` at the first
database read following supplier discovery. Independent checks on both affected
drafts passed the source, quantity, address and product guards. The planning
transaction had remained idle during external supplier reads, exceeding the
existing eight-second limit.

Numbered repair admission, Add claims/permits/readbacks and quantity/reference
readbacks now use short planning transactions and a final optimistic commit.
Every observed allocation, sibling receipt, capability and owner setting is
rechecked under the merge, preparation and browser locks. External reads and
the already single-use PATCH remain outside those transactions. A concurrent
Reset, claim or owner pause discards the pending result. The database timeout
is unchanged. Sources are shared only within one independent verification
phase, reducing repeated order/mapping reads without retaining a stale cache.

The follow-up full gate reached 1,192 passing tests out of 1,218 collected before
its thirty-minute Python limit, with no failing test recorded. Its retained
output reached the last consolidation suite. Allow forty minutes for that full
Python run and fifty for the enclosing job; all suites, timeout failure handling
and no-skips requirements remain mandatory. Email, Node and topology passed in
the timed-out run. Re-run the full gate on the final revision before release.

### SC3659 expired handoff follow-up

Allocation1116's `Browser uploading` label represented an unused handoff claimed
at05:33UTC, rather than an active upload. More than four hours later it still
had `started=false`, no Save/write/submission intent and no current execution
lease. The only lease belonged to its older upload attempt. Earlier reporting
treated the issued handoff as active work.

Ordinary preconfigured-item recovery could issue this handoff without a
product-selection or Reset receipt, but expired-editor recovery required one
of those receipts before retiring it. A synthetic regression reproduced that
exact missing transition. The stale label then blocked numbered-copy admission.

Expired, lease-required, unused artwork handoffs now receive fresh source,
supplier identity, empty-slot and independently verified sibling checks. Their
token retirement and copy-repair admission commit together. A renewed lease,
changed source or consumed Save discards that transition. Unseparated copies
take priority over new sibling claims. An upload recovery proof can advance
through a completed audited split before a fresh claim. The next Save still
pins the complete current response and remains single-use. No current lease is
revoked and no artwork Save or production completion is inferred from a label.
