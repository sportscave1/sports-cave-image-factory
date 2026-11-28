# Orders and issued-certificate resilience

Task 20261128-40fbabea; owner codex-companion-recovery-20261129. User explicitly
approved implementation, live publication and recovery on 29 November Sydney time.
The task starts from deployed 8b8fc898 and excludes other worktrees' unfinished work.

Changes: preserve Shopify company in every order address query; recognise exact
legacy reference dimensions; align the outer pre-Save watchdog with the ten-minute
page window; retain full failure messages in history; reconcile nullable initial
supplier prices; continue read-only saved-upload recovery with exponential backoff
without granting another Save. Product selection readback uses the same bounded backoff instead of a permanent two-read cutoff; Select is never replayed. Companion manifest 1.7.61 retains all permissions.

Unchanged preflight source failures can resume only when the complete original
fingerprint matches again and no browser/product/write/submission/reset authority
exists. A reviewed sign-in wait can retire an unused artwork handoff only after fresh source, empty slot and complete supplier business checks; the old token is revoked. Artwork dependencies newly marked Cloud Ready can re-enter admission.
Real source/address/edition changes and uncertain side effects remain fenced.

Framed certificates are matched to the owner-bound request, exact frame product
and variant, independently of obsolete singleton environment configuration. A
bounded paid-mirror reconciler repairs missed fanout through the existing handler, including a crash after the request becomes ordered but before its unit is created. Cancelled/refunded mirror state cannot be hidden by an older raw webhook payload.
Certificate SKUs bypass ordinary edition allocation; original issued certificate
number and source remain authoritative. No existing ledger allocation is deleted.

Offline validation and live receipts belong in the task's Studio runtime evidence.
Live release, extension activation and individual order completion require actual
verification; passing fixtures alone do not establish any of those outcomes.
