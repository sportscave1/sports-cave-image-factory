Latest owner correction: restore the November 24 creative master and composition.
September was a mistaken date and that replacement has been reversed. See
[the November restoration record](UPLOAD_PROMPT_RESTORE_NOVEMBER24_20261211.md).
Earlier details below are history where superseded by that record.

# Upload recovery and automatic Speed protection

Slow ChatGPT project loading previously exhausted an 18-second readiness window
and was labelled a sign-in failure. Companion now waits up to 90 seconds, reports
explicit sign-out/existing-conversation states separately, and can refresh only
its same completed pre-send project tab once. It never refreshes a conversation
or replays a sending/uncertain request. Cancellation remains checked while waiting.

Marked image-tool briefs now contain each card's complete physical requirements
instead of unresolved references to shared blocks outside the request. The
compiled visual contract, selected room/camera/wall and authored requirements stay
inside that single-room brief. The original image must be explicitly bound to
each actual tool call. The three rendering slots,
existing unified generation workflow, approved creative settings, eight WebPs,
Shopify publication and PSD mapping remain the same. No extra quality-correction
renders are authorised. External image quality still needs the owner's queued
canary; passing prompt tests does not prove correct image pixels.

Owner correction after the Atley canary: every new upload attempt, including a
restart, now generates three fresh room images first. The previous inventory,
old-checkpoint search and cross-attempt render budget caused the observed delay
and are removed. Generation no longer waits for Dropbox/Shopify history checks.
Original-reference binding, distinct saved room/wall/camera settings and the
three-call limit within an attempt remain. Shopify identity is resolved later,
at its upload step, to avoid duplicate listings.

Restart rotates tokens and archives durable receipts in restart history. A new
attempt reserves a fresh numbered output destination through the existing core
export flow, leaving earlier files intact. Reconnects within a running attempt
still must not replay an uncertain generation request.

Automatic Speed publication now has a fail-closed Git-tree guard. Both base and
candidate import graphs protect upload/design/Companion roots and transitive
local Python dependencies, along with prompts, helpers and relevant configuration.
Deletion, rename, new dependency and gate changes are covered. There is no
boolean evidence override. Shared code requiring a functional change needs a
separately authorised repair task. This conservative scope intentionally rejects
some otherwise legitimate automatic optimisations.

The exact-commit release helper loads its guard from the reviewed base, not the
candidate. An installed protected release launcher fetches current main first,
so older Speed worktrees cannot silently use their older unguarded entry point.
Automatic release commits require `Speed-Optimisation: true`; CI recognises that
provenance (and named Speed PR branches) and independently runs the base guard.
These are operational release gates; they do not restrict an administrator who
deliberately uses a different publication path or alter GitHub branch settings.

Validation includes real temporary Git repositories for direct/transitive edits,
deletions, renames, new dependencies, syntax errors and gate self-modification;
browser fixtures for slow readiness, same-tab recovery, cancellation and single
Send; synthetic PostgreSQL queue/save recovery and image-handoff contracts.
Six unrelated pre-existing cases (retired prompt prose, old fixed prices, a
case-sensitive publication phrase and an obsolete unchanged-receipt expectation
after folder replacement) were reproduced with the exact pre-change runtime.
The focused recovery and guard suites passed; wider-suite failures are retained
as baseline findings, rather than reported as passing. No live image, provider
write, backlog restart or product publication
was performed as a test. The owner will supply a new queued product for the live
generation canary.
