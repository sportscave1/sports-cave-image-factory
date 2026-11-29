# Prodigi page recovery — Companion 1.7.56

SC3551's stored history on 25 November 2026 (Sydney) identifies two pre-Save
failures. The image picker first timed out waiting for the uploaded image. Its
existing empty-item recovery then encountered an unresponsive previous content
script. After waking that tab, `prodigiWaitForPage` threw “The woken order page
did not expose its identity” before the caller could use its fresh-tab fallback.
The server's upload recovery allowlist also omitted that exact error, leaving
the order in Needs review. The generic finish message conflated an unused Save
permit with a changed supplier order.

The stored Save permit was unused, the business-field difference list was empty,
product selection had passed verification, and no submission was recorded. The
live supplier tab was still displaying the image picker with “Uploading…”. This
evidence establishes the application recovery failure; it does not establish
why the supplier's original upload stopped progressing.

The Companion now treats a missing previous document identity as bounded page
unavailability. It preserves that old tab and opens one fresh context only for
an already authorised product, empty-item, full-Reset or saved-order QA handoff.
It checks the original owned tab ID before replacement and checks current
ownership and destination immediately before an ordinary refresh. Failed fresh
pages cannot create a tab loop. Working responsive pages keep their existing
reload, upload and QA paths.

The server recognises the old missing-identity failure, allowing affected
orders to recover through the existing independent source, item, empty-slot,
business-state and unused-permit checks. It retires the previous token and keeps
the receipt history. Changed drafts, used Save permits, submissions and unknown
errors remain blocked. The pre-Save readiness message describes an unchanged
draft only after those saved-state checks succeed. No payment, submission,
edition allocation, customer messaging or infrastructure behaviour changes.

Offline coverage is included in `scripts/check_orders_release.py`, including
the frozen/missing/unidentified content-script cases, exhausted fresh context,
ownership/navigation/sign-in races, legacy receipt recovery, source/order
changes, and used-permit rejection. PostgreSQL cases use disposable PGlite and
synthetic orders; live orders must never be used as failure fixtures.

On 29 November, One-Two Finish exposed a separate lost-handoff case: the server
had committed an unused browser claim, but no progress record existed for that
claim. The stale-page check required matching progress, so a response lost before
the first browser acknowledgement could remain in Browser uploading indefinitely.
The evidence does not distinguish a lost response from a worker interruption.

A claim older than five minutes can now recover when progress is absent or
belongs to an older generation. Recent or malformed telemetry prevents recovery.
Every retry still independently checks the source, unchanged supplier business
state, empty assets and unused Reset/product authority. Its old token is retired
atomically; a late callback cannot obtain Save permission. Used Save permits,
sign-in waits, submissions and write intents are excluded. Three replacement
handoffs are allowed; persistent missing acknowledgements yield the item for
review so other queue work can continue. This server change works with 1.7.67
without another browser reload.

The delivery path also ran multiple supplier reconciliation passes before
returning a claimed plan. Those slow reads can exceed the MV3 fetch response
window (30 seconds, per Chrome's service-worker lifecycle documentation), leaving
the server with an unused claim that the browser never received. For Companion
1.7.67 and newer, poll now claims ready work first and schedules reconciliation
and idle preparation in one bounded background pass. Idle polls never create a
late handoff after preparation; the next poll claims the prepared work. The
existing optimistic stage checks and durable supplier permits still arbitrate
concurrent activity. Offline transport tests block reconciliation while verifying
the handoff response has already arrived, and cover single-flight/error release.
