# Companion delivery failure — 6 December 2026

Studio task `20261205-2f9ba02e`, owner `codex-companion-orders-20261206-a0f95`.
The task was registered at base `cd639987`. After explicit release authorization,
its branch was advanced to already released `44d6d8b776e711314c79adefb9c7cef096540bee`
and only this repair was reapplied. The dependency patch and an owned pre-alignment
stash backup are retained in `.local/companion-recovery/` and Git respectively.
No other task's unfinished changes were copied or edited.

## Verified production findings

The installed desktop reports Companion 1.7.70. Product execution last
acknowledged at 02:53 UTC on 5 December; artwork at 04:44; QA at 04:46.
Later affected product claims have `started=false`, no client stage/error and
no matching execution acknowledgement. Three such lost attempts permanently
exhausted the product retry budget. Artwork 1124 and 1128 retain independently
verified expired-unused recovery proofs but were stopped by the same budget.

SC3654 allocations 1109/1110 and SC3659 allocations 1117/1118 stopped before
the Add permit, after repeated pre-permit loading failures. Other SC3659 items
correctly wait for those copies. SC3662's Curry allocation 1122 has a distinct
PSD preparation blocker; its saved formatting error dates to 18 October, and
its automatic repair request has been `Needs help` since 21 November.

The 5 December grouped-copy change added another slow claim before the
synchronous handoff response. Current idle polls take about 20–24 seconds,
close to the installed desktop's 25-second HTTP limit. Claims were committed
without reaching desktop execution. Requeueing alone did not establish recovery.
No claim is made that supplier catalogue contents or the user's source PSDs
caused these undelivered requests.

## Local repair

All leased current-companion handoff planning runs outside the HTTP poll.
A server-only durable outbox retains the exact original plan, bound to the
paired credential and browser capabilities. Expired planning owners cannot
publish. Accepted, consumed, changed, hidden, sign-in-held or submitted work
cannot be redelivered. Existing fresh-source checks and single-use Select,
Save and Add permits remain authoritative.

Product recovery counts acknowledged executions separately from undelivered
requests and can recover unchanged legacy exhausted blanks. A one-time guarded
transition restores the specific retired unused artwork proofs and stopped
unused copy Adds after fresh source, allocation and supplier checks. It retains
the old failure and counter evidence. Changed or uncertain operations remain
stopped. No edition, certificate, supplier order or customer hold is invented.

Validation so far: 171 delivery/QA/scheduling/product/handoff compatibility tests,
9 product delivery recovery tests, and 17 stopped-copy/artwork recovery tests
passed with synthetic providers and disposable local PostgreSQL. No tests were
skipped. Seventy-one existing Node browser-worker checks also passed. The
slow-planning regression returned the HTTP response in 90 ms while
planning remained blocked, then delivered its retained result. Topology and
whitespace checks passed. Further release and runtime evidence belongs in the
task's ignored local evidence folder.

## Original pre-release acceptance requirements

This original checkpoint did not claim a production fix or completed orders. The owner
explicitly authorized commit, push, merge, deployment and monitored recovery
on 6 December after reviewing the local repair and its test results.
After release, verify one real unit through product selection, exact numbered
artwork, complete QA and the configured fulfilment flow before accepting more
of the same failure class. Verify grouped separation independently and resolve
the Curry source preparation separately. Preserve refunded/cancelled orders,
existing permissions, the sole primary Render service and all original artwork.

## First monitored release

The owner-authorized delivery change merged as `c4571bc2` after required CI run
`47578323520` passed email, Python, Node and topology without skipped suites.
All three existing active Render services became live on that exact revision.
Live polls fell from about 21–22 seconds to about 5.5 seconds. New order SC3670
allocation 1133 acknowledged product execution at 23:09 UTC, the first observed
product acknowledgement since the previous failure. This is evidence of delivery,
not yet evidence of completed supplier QA or fulfilment.

Monitoring also exposed a missing integration: the one-time artwork and copy
recovery hooks were present in the legacy recovery path, while current leased
desktops execute `orders_reconciliation.execute`. Connect the same guarded
helpers to that durable upload/merge dispatcher. New tests seed the actual retired
artwork and stopped-copy states, enter through the current dispatcher, retain
capability and source fences, and prove no supplier write or old-token replay.
Both tests failed against the first release before this correction.

## QA delivery follow-up

Monitoring an original recovered order found QA could be claimed without a
matching desktop acknowledgement while later product work proceeded. The general
delivery planner still called the older QA outbox, nesting two delivery windows.
Current leased HTTP polls always enter the general outbox. Its background planner
can therefore claim QA directly and retain that single current plan, keeping
the existing capabilities, QA lease, fresh source checks and one-use permits.
Legacy inline clients continue to claim QA directly as before.

A regression rejects any nested QA delivery poll inside this planner and failed
before the correction. A companion check proves the leased HTTP path still
uses the general outbox and never performs slow QA planning in the request.

## Grouped item binding follow-up

Both grouped orders added one blank item with a unique supplier reference.
The v5 item update contract does not support editing that reference. PR 52
retains the existing references, sends only the original quantity change, and
independently reads back the exact quantities before binding each edition.
SC3659 completed that structural workflow without a repeated Add or PATCH.

Live read-only diagnosis then confirmed its stored snapshot still matched the
binding hash and the complete business source was unchanged. Only `shipping`
differed: the Orders display had added an address suffix. The binding validator
had compared the complete display string even though normal source checks
already compare the shipping service separately from the full recipient address.

Use that existing business-source comparison only after proving the saved record
still owns the exact binding and its original snapshot hash. Retain the original
bound snapshot during a normal preparation retry. Apply the same check to
consolidated bindings; real address, service, artwork, allocation and supplier
item changes continue to stop. No source approval, supplier edit or submission
guard is relaxed. Two synthetic regressions failed before this correction.

## Older XL export recovery

SC3662's Kobe item independently reported `Good` in the supplier dashboard.
Its retained export is 8859 × 6264 pixels from the unchanged 2953 × 2088 source;
the configured owner raster floor for its A1 SKU is 11340 × 8016. The existing
geometry planner applies that floor to future preparations without changing or
stretching the PSD, and supplier quality remains a separate required check.

Ordinary Retry protects successful preparations. Add an explicit operator-only
option to the retained replacement workflow: it requires the exact current
source and checkpoint, a matching retained manifest, and a Cloud Ready record
with no active lease, order-image operation, approval or reset cancellation.
The source pin avoids filename rematching after display titles change. Existing
mapping, layout, assets, allocations and certificates remain retained while the
normal native preparation, pixel proofs and upload validation run. The default
failed-repair path retains its original eligibility rules. No API route accepts
the new option and no automatic reprocess is enabled.

## Expired Save readback recovery

Curry's saved image independently showed Excellent, but its execution lease
expired after Save permission. The first guarded readback did not commit a
result. That left the durable expiry message without a browser completion stage;
the normal saved-upload recovery query excluded that state, so no later readback
could finish verification automatically.

Recognize that exact existing expiry state in the current saved-upload recovery
entry point. Require the consumed Save, its leased claim, no verification or
recorded failure, and the existing retry cooldown. Reuse the full original-byte,
source and supplier-state verification. This never retires the spent permit or
grants another Save. A regression entering through the actual recovery path
failed before the correction; changed authority and real failures stay blocked.

## Waiting for a known failed sibling

Live recovery exposed repeated whole-order QA for SC3662: Curry and Jordan
passed, while Kobe retained a verified quality failure. After five minutes the
passed receipt expired before submission checked the failed sibling. That
refreshed all three items and used another browser turn without resolving the
known failure.

Exclude a ready submission candidate while a visible sibling in the same exact
supplier order remains Needs QA with a verified dashboard result. Preserve those
receipts until the blocker advances. The existing source, supplier, whole-order
freshness and one-submission checks still run once it does. Passive submitted
order and certificate reconciliation remain eligible. An actual tick regression
failed before the correction; focused checks also prove an independent ready
order proceeds and a repaired group still requires fresh whole-order QA.

## Submission interrupted during deployment

SC3659's four saved images independently showed Excellent and passed grouped
QA. Its original primary instance `nsjp9` recorded the one-order submission
intent at 02:25:38 UTC while Render was retiring it. That instance shut down
at 02:25:55 and exited at 02:25:57, after the replacement was already live.
The durable intent correctly prevented another automatic POST. Fresh supplier
inspection and subsequent normal API readback still showed the same draft.

Distinguish preflight from a possibly started supplier POST. New intents get a
claim identity; before POST, atomically recheck that identity, every sibling,
the current owner setting, fresh QA and the original order fence, then commit
the spent marker. An expired unspent preflight can retain its historical receipt
and original fence while it enters fresh whole-order QA. A marked POST is never
automatically replayed. Failed dependency reads back off and yield to other work.
Lost commit acknowledgements retain the conservative spent state. Retired workers
cannot restore old receipts or publish over a newer grouped claim.

Old unmarked intents cannot enter automatic recovery. An explicit internal
administrator review additionally requires the exact old intent, at least fifteen
minutes of settlement, expired leases, two independent unchanged supplier/source
reads, a draft that permits submission, no charges, shipments, issues or accepted
history, and the complete verified group. The old receipts remain archived and the
same supplier-order fence is retained. The browser then performs fresh full QA
before that fence can be consumed once. No API route accepts the legacy-review
flag, and there is no new order, artwork upload, payment-setting or pause override.

The supplier documents idempotency for creation and support tickets, and states
that other operations do not act on that header. A Submit request must therefore
retain its conservative uncertainty boundary. See the primary
[Prodigi v5 contract](https://www.prodigi.com/print-api/docs/).

At 02:46 UTC SC3662's replacement Kobe output was saved with Excellent quality;
all three items passed final QA and confirmed submission on the configured hold.
Its new preparation `de27fc8e` is 11340 x 8018 from the unchanged 2953 x 2088
source, with 101 asset receipts and the required independent pixel proofs. The
new numbered JPG is 38,839,613 bytes. SC3659 is the remaining monitored order at
this checkpoint. Full current release and operational acceptance are recorded
in the task's ignored evidence after the final gate and monitored recovery.

## Concurrent sibling readback correction

Live monitoring after the final submission-boundary release caught a second write race: the grouped status publisher selected sibling JSON before a guarded review committed, then wrote its older rows afterwards. The leader retained recovery 51d977eb-83ff-4de3-bf41-6df062e3ba70 while three siblings reverted to the archived intent. Supplier submission never occurred; all saved artwork and the immutable review record/fence remained available.

Two actual-publisher interleaving regressions reproduced the overwrite for both legacy and new protocol receipts and failed before correction. Grouped status now saves only if the entire JSON still equals its selected version, and it requires matching intent, actor and claim. Two additional legacy-identity regressions also failed before correction and pass with the exact-identity guard.

A narrowly scoped administrator resume_review operation can finish that recorded partial review. It requires its original leader, actor, unexpired marker, archived receipts, unchanged pending fence, two fresh source/draft reads matching the original proof, and no active QA, hidden/completed unit, confirmed/attempted submission or changed ownership. It retains history and the same order/fence, then requires fresh whole-order QA and the normal one-use submission boundary. It never writes artwork or calls supplier Submit itself.

The initial 39 recovery checks and nine final extra checks pass. The broader local suite and a new full release gate are still required. New SC3673 passed all QA and submitted through the new durable submission boundary at approximately 03:43 UTC. Only SC3659 remains unresolved at this checkpoint; no order or payment is represented as completed physical fulfilment.

## Shared preparation write boundary and settled QA review

Further live monitoring caught another stale writer after the status-publisher correction: at04:36:18 the native planner claimed all four SC3659 items in one unstarted QA batch; at04:36:32 an older preparation pass overwrote allocation1119 back to Awaiting dashboard QA and erased its receipt. The other three remained unstarted. No supplier submission occurred. SC3675 independently passed QA and submitted while this legacy group remained protected.

The preparation worker now uses complete-record conditional persistence for ordinary, artwork-intent and document-intent writes. A lost comparison returns the newer record without marking it failed or restoring old QA state. The manual recheck path uses the same rule. The actual preparation/batch-claim interleaving and manual-recheck interleaving both failed before their corrections and pass afterwards; hidden/reset variants also preserve newer state.

Recovery now admits independently verified saved groups directly to dashboard QA, retaining the existing full-QA activation guard, instead of waiting for an idle preparation pass. An explicit administrator refresh_review can renew the original recorded pending review only after two new unchanged source/draft proofs. It refuses supplier POST intents/attempt markers, charged/accepted/changed orders, unknown review states and consumed or unsettled QA permits. A settled unstarted partial QA batch is archived and its old token retired; the same order, original intent archive and unique fence remain. The renewed marker has a new bounded expiry and all items must pass a new native QA batch. This operation never uploads artwork or submits an order itself.

The first expanded recovery run passed66 cases with one assertion expecting the wrong refusal type: the retired token correctly raised PermissionError rather than ValueError. The test now accepts those specific denial types and continues through fresh QA and one guarded submission. The next focused run passed71 checks135.27s without skips; broader preparation/submission/group/status/full-QA/document checks passed133 in113.93s. Four final worker/manual-entry cases passed6.83s. Final committed checks and the full gate remain required before release. The gate now includes the existing preparation, full-QA and document suites for the shared persistence change.
