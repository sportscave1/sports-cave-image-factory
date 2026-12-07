# Kobe/Jordan two-cover recovery — 22 November 2026

Studio task: `20261122-c31774ad`, owner `codex-two-cover-20261122-4ddef75e`.
The user requested investigation and completion with the two available covers,
then explicitly authorised the existing Render web shell recovery. No application
release, commit or push was authorised by this request.

## Findings

The current ChatGPT job is `1393d861-2ba9-5088-aa02-1a354e551ef7` and its
existing Posting submission is `35bd2065-9a47-5eac-86df-5030665b18c1`.
The image provider rejected `collector-hallway.jpg` with `moderation_blocked`.
The successful originals are `architectural-wall.jpg` and `man-cave.jpg`, with
matching original CSV routes `premium_scarcity_front` and `premium_scarcity_left`.
The application correctly selected an explicit two-ad package. The prompt was
not the reason this particular Posting run stopped.

The durable Posting checkpoint stopped at 04:39:12 UTC (15:39 Sydney) with
one verified PAUSED ad and a pending `create_canvas` intent for route 2.
Meta had created that Canvas, but its ID was absent from the saved intent.
The exact reason the acknowledgement was lost was not established. The queue
continued scheduling reconciliation without performing that reconciliation.

Meta returned two Canvases with the same name. The current Canvas
`[original identifier retained privately]` independently matched all three ordered element receipts:
`[original identifier retained privately]`, `[original identifier retained privately]`, `[original identifier retained privately]`.
The older same-name Canvas had different elements and was excluded. Parent
ownership, PAUSED parent state and the existing PAUSED ad were also checked.

The existing campaign is `[original identifier retained privately]`, ad set `[original identifier retained privately]`,
and the already-created ad is `[original identifier retained privately]`. The recovery retained these
IDs and the original request fingerprint. It did not regenerate either image.

Resuming exposed another independent read-back error: Meta omitted
`enhance_cta` from the first existing creative. Every other required enhancement
and artwork-protection setting matched. Meta's official API solution notes that
ineligible OPT_IN enhancements are removed from the returned configuration:
https://github.com/facebookincubator/catalogue-of-api-solutions/blob/main/solutions/creative/ai-creative-enhancer.md
The linked developer guide returned HTTP 429 during inspection; the official
repository reference was available. Omission does not prove that the optional
enhancement is enabled. The correction reports it as unavailable, accepts that
one optional omission, and retains strict checks for explicit conflicting values,
every other required feature, actual CTA, copy, image, destination and PAUSED state.

Ads Manager separately rejected the first ad under Prohibited Commercial
Practices, citing public-figure/brand imagery. Creating a paused pair does not
resolve that advertising-policy rejection or establish delivery approval.

## Recovery and local changes

The operator restored only the positively identified Canvas acknowledgement in
the original ledger, under row locks, an expired-lease check, exact checkpoint
and fingerprint guards, queue identity checks and cancellation checks. Its
before-image and read-only Meta evidence are retained in `app_settings` under
`meta_posting_canvas_recovery:<submission-id>:<operation-key>`.

`meta_posting_canvas_recovery.py` provides a preview-first operator recovery
with an exact preview hash, full original body-ID matching, duplicate-name
handling and a transactionally retained before-image. It performs no Meta writes.
Normal Posting remains responsible for completion of the original request.

The optional-CTA correction was applied only inside the authorised recovery
process. The persistent code correction remains local pending release approval.
The local queue label now distinguishes Meta reconciliation from missing-cover
review and clearly reports a completed two-ad package. Local Posting progress
also reports the actual creative count while preserving route journal identity.

## Validation

Synthetic tests use fake Meta clients and disposable PGlite, without production
credentials or customer data. They cover lost acknowledgement recovery, exact
element matching, duplicate historical names, changed checkpoints, active
leases, audit persistence/rollback, unchanged request identity, two-cover copy
mapping, retry idempotency and the narrow optional-CTA omission.

The ordinary three-ad requirement remains the default. No ad activation, budget
change, source-template modification or Render topology change is part of this
task.

## Verified live result

The original Posting submission is `COMPLETE` with two independently confirmed
PAUSED ads, and the original companion job and its recovery state are complete.
The first ad ID remains `[original identifier retained privately]`; the second is
`[original identifier retained privately]`. The recovered route reused Canvas `[original identifier retained privately]`.
The request fingerprint, campaign and ad set were retained.

A subsequent independent Meta GET returned configured status PAUSED for both.
The first ad's effective status was DISAPPROVED; the second's was PENDING_REVIEW.
Neither ad was activated. The completion receipt is visible in the OS queue,
although the deployed badge still prioritises the missing third cover's provider
review. The local label correction addresses that ambiguity.

Two newer same-product jobs were separately waiting in the queue at completion.
They were not processed, cancelled or changed by this recovery.

Final focused command: `python -m pytest -q tests/test_meta_posting_canvas_recovery.py
tests/test_ads_two_cover_completion.py tests/test_ads_auto_recovery.py
tests/test_ads_partial_delivery.py tests/test_meta_posting.py
tests/test_meta_posting_jobs.py tests/test_meta_posting_repair.py
tests/test_meta_posting_progress.py tests/test_meta_collection_template_copy.py`,
with the installed disposable `AUTO_EDITIONS_TEST_PGLITE` runtime:
**256 passed, 54 subtests passed**. Studio static, syntax, secret-pattern,
infrastructure and whitespace checks also passed. Source corrections remain
uncommitted and undeployed in the assigned task worktree.
