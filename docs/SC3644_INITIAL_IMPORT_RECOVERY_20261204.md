# SC3644 initial-import artwork recovery

Studio task `20261203-c82976fe`, owner
`codex-sc3644-companion-20261204`. User-facing date: 4 December 2026, Sydney.

## Diagnosis and recovery

The live allocation is 1099, Called Shot – Babe Ruth, edition 036/100,
Unframed / M. The saved request matched existing supplier order
75825622452666880 and item 75825622454734848. Its original history contained
only `requested` and `existing_item_matched`. There was no browser receipt,
product-selection receipt, artwork write intent, Reset generation or submission.

The supplier page independently showed an already selected GLOBAL-FAP-A3 and
existing artwork at import. The saved blocker was exactly:
`Existing supplier artwork requires an explicit full Reset.` This was an
intentional replacement guard, not evidence of an interrupted companion Save.
It does not prove who configured the sales-channel product/image mapping.

Under the user's explicit repair/requeue instruction, the existing Orders review
Reset action was used for this exact allocation. The UI confirmed:
`Reset queued. Starting product verification, artwork upload and all QA again.`
The same supplier order/item and allocated edition were retained. No further
completion monitoring was performed. No other blocked order was reset.

## Prospective hardening

New preparation requests made by the owner of an enabled automatic Orders flow
capture that exact owner decision, allocation, job and identity. For a first
handling of a single identified item with one existing default image, preparation
pins a one-use replacement through the existing Reset authorisation contract.
This lets the already supported Companion replacement editor handle an imported
image instead of stopping at the blank-item guard.

Authority must remain enabled with the same actor and decision timestamp during
preparation, browser claim and Save. Supplier item identity, source bytes,
business fields and old artwork are still checked at the usual claim/Save
boundaries. Save consumes the existing durable permit once. Generating the scope
does not write to the supplier, submit an order or mark any QA check passed.

This policy covers only new requests. Existing failures, prior product/upload or
document attempts, multi-item orders, consolidated orders, framed certificates,
missing image URLs, charged/production orders and changed customer-request holds
retain the existing manual Reset/reconciliation paths. An ordinary retry keeps
the original source and replacement pins; it cannot grant new permission or
adopt a later manual image edit. Explicit full Reset remains available under its
own owner checks even when automatic processing is disabled.

## Validation and release status

Tests use synthetic orders and disposable local PGlite with provider networking
blocked. Coverage includes imported and empty items, exact one-use Save, older
desktop capability gating, owner revocation at all three boundaries, source and
supplier changes, prior side effects, legacy requests and explicit Reset.
The new suite is included in the existing Orders release gate.

Results:

- Final new regression suite: 41 passed on the assigned Studio base and again on a
  disposable copy of committed `origin/main`
  `265f81f033014b66fb11840e734ed690516382db` with this focused patch.
  This includes a new customer hold after preparation and before claim/Save.
- Preparation/browser/Reset/submission/Orders/release-gate run: 205 passed,
  one pre-existing failed login assertion. Its failure reproduces on an exact
  unchanged-base copy: the older test forbids the already included sign-in
  content script. No affected source/test/manifest was changed by this task.
  The corresponding newer committed test passes. The older full run is not
  claimed green and that unrelated test is retained unchanged.
- Browser/Orders companion: 62 passed. Topology and changed Python syntax passed.
- Logs and compatibility-copy details are retained under
  `.local/sc3644-checks/` in this task worktree. No live customer record is used
  as a test fixture.

This is a server-side preparation/permit change. The installed Companion 1.7.70
already supports the replacement plan; no extension permission or installation
change is required. The initial Studio
base is 2938186a21758a75ff461bef59e755c53c944b4d. No unrelated worktree source was
copied or changed. Compatibility with the newer commit above was checked in a
disposable copy containing only the focused changes; the task's original base and
branch were retained. No service, Blueprint, production
setting, customer message or payment is changed by this hardening.

On 4 December 2026 the owner explicitly authorised committing and releasing this
focused hardening, and requested that SC3644 not be monitored to completion.
Release uses the existing main-branch auto-deploy path after integration and the
required Orders QA check. The task worktree and release evidence are retained.
