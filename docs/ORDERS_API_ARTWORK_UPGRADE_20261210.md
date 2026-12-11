# Existing Shopify order API artwork upgrade

The previous live adapter deliberately refused artwork PATCH operations pending
imported-order acceptance. Routine uploads used the supplier image editor and
then inferred the original through library metadata and rendered-image URLs.
Temporary files, changing picker controls and sibling verification dependencies
made that boundary fragile.

## Scope and rollout

`orders_api_artwork:v1` controls admission. The owner first selects an existing,
unsubmitted Shopify allocation in Companion > Orders queue and starts a canary.
Its normal explicit Reset preserves the supplier order/item, archived JPG and
edition. Browser upload admission skips that allocation while the API worker
prepares it. The canary must pass exact original-byte readback and existing
dashboard QA before automatic admission enables for other eligible items.

After activation, newly admitted wall-art requests discover their existing
Shopify-imported order and enter `API artwork waiting` directly. They do not
request a browser artwork handoff. This also covers grouped orders and requests
whose numbered JPG is still generating. Automatic intake and API recovery run
from the existing server worker; the desktop remains necessary for the existing
product-selection and final dashboard QA stages. Framed certificates retain
their specialised verified workflow.

An absent imported order/line or a transient supplier lookup failure before any
write preserves the original request, source and owner authority in a durable
backoff. It retries without Reset or minting another replacement permission.
Ambiguous matches, changed sources, customer holds and auth/configuration errors
still stop safely. Both preflight and API upload backoff honour a longer supplier
`Retry-After`, preventing retries from ignoring a rate-limit cooldown.

Existing browser operations finish through their original fences. Only an
explicit rejected item PATCH may enter the verified-original compatibility
attachment described below; uncertain writes never acquire another Save.
Framed certificates retain their specialised
workflow. Product selection, shipping, branding, tax, whole-order QA, certificate
delivery and authorised submission retain their existing paths and safeguards.

Companion 1.7.78 negotiates API image QA through both the ordinary request and
durable outbox. API-ingested images need not have a dashboard editor tile or
quality badge. Their image quality uses the existing archive checks: original
layout/number pixel proofs, current source identity, final JPG PPI against the
supplier's physical print area and recommended DPI, RGB JPEG encoding, colour
profile, output pixels and exact saved bytes. The browser still pins the exact
item, product and frame and checks shipping/inserts/tax. It reports `Verified
original` for this path, never a fabricated supplier `Excellent` rating. Server
QA independently validates the bound quality proof; a client flag cannot approve
an image. Insufficient final JPG resolution, source/edition changes, invalid
encoding or colour profiles still block approval. Native source PPI is recorded
as an advisory, preserving the existing live final-JPG production policy. This
does not claim that upscaling creates native detail. The separate legacy strict
native-resolution approval retains its default. Versioned API proofs invalidate
the earlier stricter cached result. Older companions cannot claim these API QA plans.

The supplier adapter supports only artwork ingestion and PATCH of one existing
item. It has no create-order, submit, resume, payment or cancellation operation.
The supplier must report an editable draft or supported unpaid edit window,
without charges or production history.
Existing artwork replacement requires an unchanged owner Reset authorisation.

## Checkpoints and verification

The operation pins allocation, order/item IDs, source SHA-256, prior target assets
and business state. Separate committed phases precede original ingestion and
item PATCH. Complete supplier-library reconciliation resolves a lost ingestion
response; routine successful operations use the pinned asset ID without scans.
The original must be ready and match JPEG type, dimensions and complete archived
bytes before attachment. The PATCH sends only the retained `assetId`, default
print area and explicit `fitPrintArea`; it cannot crop or modify other items.
Independent saved-order readback pins the retained original and hashes the actual
order image bytes. Download wrappers and signed storage paths may differ; both
files must match the archived checksum. API-ingested assets can omit dimensions
even when ready. In that case the same complete-byte read parses the bounded JPEG
header and checks its actual dimensions, without decoding print-sized pixels.
Explicit conflicting metadata still blocks the update. Source and business state
are rechecked after downloads.

A ready supplier asset can briefly return original bytes that do not yet match.
API checksum mismatches retain the exact asset/checkpoint and retry reads without
another ingestion or PATCH. At least three mismatches spanning two minutes stop
automatic writes; no mismatched file is approved. The same protection covers
saved-image readback after PATCH. A narrowly identified pre-PATCH failure from
the earlier release can enter this recovery once, preserving its existing asset.
Other failures and already-started browser work are not re-admitted by this rule.

Readback now requests cache revalidation on both the original wrapper and its
allowlisted storage redirect. Mismatches retain bounded, redacted evidence:
HTTP status, media type, declared/received byte counts and completed-body hashes.
The journal preserves failed observations and the later successful match. It
contains no response bodies, headers, URLs or access tokens. A differing declared
length on an unencoded response can defer verification before downloading the
wrong-sized body. Missing/null optional asset size still requires full byte proof.
The old generic checksum error did not retain enough data to distinguish a short
response from a different complete body; do not retroactively claim which occurred.

Companion1.7.79 handles the supplier's alternative Inserts card: an explicit
availability warning can replace the count/name summary even though saved inserts
remain in its dialog. That notice triggers immediate dialog inspection rather
than waiting for a summary that cannot satisfy the parser. The reader pins the
exact insert control, scrolls/focuses it and uses the normal pointer/click sequence.
It opens only the read-only inspection dialog, at most twice, reads actual saved
names, and cancels. It never assigns a set or saves inserts. Button, open, names
and close failures are distinguished and use the existing bounded pre-permit
recovery after independent source/order checks. Missing inserts still block QA.

An uncertain item update is read back before any retry. A repeated identical
assignment is permitted only after two independent observations, at least sixty
seconds apart, still prove the original unchanged target. It cannot create or
submit another order. An external target change, source change, customer hold,
charge, shipment, product or recipient change stops mutation.

The existing durable reconciliation worker dispatches an independent API queue,
so slow legacy recovery scans cannot starve a ready API canary. Per-order leases
serialize artwork mutations, renew during slow I/O, and expire after three
minutes following a process crash. Every checkpoint uses compare-and-set and
checks lease ownership in a short transaction; remote calls do not hold DB locks.
Transient failures remain queued with bounded exponential backoff. Reset and
Prepare cannot discard an unresolved API receipt. Individual API images do not
depend on sibling artwork verification; final whole-order QA still checks all.

## Validation

### 11 December: imported order in an edit window

SC3717 stopped before ingestion because API preflight required `draft` even
though admission and dashboard QA already accepted unpaid editable pause windows.
The supplier dashboard showed Paused and an active six-hour edit countdown.
API preparation now uses the same existing editable-state gate as admission,
including its action, issues, charges, shipments and all production-history
checks. It rechecks that gate after ingestion and again after attachment.
No resume, create or replacement-order operation was added. The initial safe
status/actions decision is retained with its policy in the API checkpoint.

A guard failure previously saved backoff counters before creating an API intent.
Those counters could be mistaken for an existing checkpoint on retry. Only the
known scheduler-only keys may now initialise an operation; any partial identity
or unknown checkpoint remains blocked. A narrow one-time recovery identifies the
old draft-only error and no-intent shape. All identity, source and owner-authority
checks run again before any supplier write. Other failures are not re-admitted.

Offline coverage includes paused/resumable imports, genuine holds, expiry into
production between reads, production history, charges, shipments, unknown
checkpoints and the durable worker's one-time recovery. Live completion evidence
must be checked separately after deployment.

The resumed SC3717 proved a further supplier limit: its API state was `on_hold`
with `resume`, `update` and `cancel` actions and no blocking issue, but the item
PATCH returned an explicit HTTP409 after successful ingestion and original-byte
verification. An order-level update action does not prove item-artwork support.
Do not represent this order as a successful API item update.

Companion1.7.82 negotiates a narrow compatibility path for that rejection. The
same retained API original, source and unchanged target are independently proved
again, then the existing guarded browser editor selects its exact library ID.
It skips uploading a file. A server-side single Save permit and saved transform/
original-byte readback remain mandatory; final API print-quality and dashboard
QA checks still run. Unknown, charged, progressed or changed orders remain
blocked. A timeout or unacknowledged PATCH cannot enter this fallback.
The prior exact HTTP409 receipt can reconcile into it without repeating PATCH.
Older companions never receive this new plan. No resume or order creation was
added, and Prodigi's existing edit-window countdown is preserved.

The live rollout exposed an older worker consuming the generic browser waiting
status and issuing another rejected PATCH. The compatibility handoff now has a
distinct `Awaiting API original attachment` queue state that older artwork
workers cannot select. A previously proved fallback whose status was overwritten
by that overlap can reconcile the same original after its explicit rejection;
it does not receive permission for another API PATCH. SQL tests cover the overlap.

The new negotiated capability must also survive the durable handoff outbox's
explicit header allowlist. A full poll/plan/deliver/acknowledge/permit test now
checks this route, old-client isolation and one-use Save authority. A contract
test requires every capability consumed by inline planning to be forwarded by
the durable layer, preventing future silently dropped handoff features.

Final QA then found SC3717's legacy numbered export was7016x4961 for A1, about
212PPI, despite the original Shopify product preview being14032x9922. Saved
artwork and an existing paused supplier order were therefore insufficient to
claim successful numbered-print QA; the tax stage had not yet run.

Future unsubmitted orders now bind a proportional final-export profile into a
new immutable job identity when the approved composite is below the configured
SKU raster requirements. The same existing lossless master/number patch is
composed first, then enlarged with Lanczos before the existing JPEG100/4:4:4,
ICC and300DPI encoding. The master, original proofs and previous archives remain
unchanged. Native resolution remains an explicit advisory; no extra source
detail or supplier approval is claimed. Certified outputs are not resized.
Submitted/fulfilled legacy job identities are preserved; already-admitted new
exports retain their own identity through completion.

Only the exact verified, unsubmitted low-resolution QA failure can queue this
same-master correction. A source, allocation, edition or other quality change
cannot enter it. After the new export is Ready, the existing fully guarded Reset
archives old receipts and authorises replacement on the same supplier item.
It cannot discard uncertain Saves, charges, production or submission intent.
The final quality and saved-tax-declaration checks remain mandatory.

The corrected SC3717 export was Ready at11340x8018. Its first supplier original
read at01:37:40UTC returned HTTP200 image/jpeg with Content-Length0, against the
44814834-byte archive. The same asset matched full size and SHA256 on the next
read at01:38:46UTC; no ingestion was repeated. This proves temporary empty
readback for this observation, not the cause of every historical checksum error.

Companion1.7.83 addresses another supplier representation: an API-ingested
original can remain labelled -1x-1px in the dashboard library despite successful
full-byte/JPEG verification. Only a negotiated API-original fallback with its
exact retained image ID may select that explicit placeholder. Wrong positive
dimensions, mixed/duplicate metadata, wrong IDs and ordinary uploads stay blocked.
The loaded editor must independently show the correct archive dimensions before
the server's single Save permit; saved original and transform QA remain required.
An interrupted pre-permit attachment can retire only an unused token after fresh
unchanged-business/source/asset verification, at most three times. It reuses the
same API asset and preserves every ingestion/PATCH receipt. Permitted Saves,
submission, changed business state and changed assets cannot enter that recovery.

Offline tests cover acknowledged and lost ingestion/PATCH responses, process
restart from committed state, requests that never reached the supplier, delayed
library visibility, competing workers, a Reset during PATCH, changed source and
business state, failed byte verification, and canary activation waiting for QA.
They assert the same order/item identities and the absence of submission.
The new suites are included in the existing Orders release gate.

Real imported-order acceptance and rollout evidence must be recorded separately
from synthetic tests. A queued canary is not proof of a successful API update.
