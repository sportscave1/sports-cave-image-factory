# Companion and Orders follow-on release — 1.7.68

The owner authorised all four implementation phases, focused and combined tests,
publication to the existing production topology, and a bounded acceptance check.
Individual supplier uploads are not monitored to completion for this release.

## Execution acknowledgement and diagnosis

Negotiated plans require an explicit durable browser acknowledgement before
download/execution and before any Save, Select or shipping permit can commit.
Leases renew independently of best-effort diagnostic progress. Final permit
validation reads the current lease under the existing commit lock; heartbeat
updates cannot invalidate an otherwise unchanged planning read. Grouped QA uses
the primary item's execution lease for every sibling. A consumed uncertain
permit is reconciled or isolated, never blindly reissued.

Progress has a bounded durable desktop outbox, HTTP failure detection and retry.
Retired progress cannot block newer work. Queue transport failures have bounded
codes and retry timestamps; Orders exposes acknowledgement, last worker contact,
failure code and recovery time. Poll latency and recovery-category timings are
available in the existing authenticated metrics endpoint without customer data.

## Durable recovery and fair admission

Eight recovery categories are scheduled in the existing server-side app_settings
job store. Each has a lease owner, renewal, independent backoff and safe completion
fence. One failed category does not skip the rest. Restarted server workers resume
persisted tasks through the existing Auto Editions loop. Pairing and actor access
are rechecked before execution. No service or infrastructure identity is added.

Older valid paid allocations have a durable sweep cursor independent of the recent
75-order history window. Existing preparations, active failures, invalidated,
cancelled, refunded and completed work are excluded; request-time source/refund
checks remain authoritative. QA considers a bounded set of eligible candidates
instead of letting an unclaimable first row monopolise admission.

## Bounded transfer and Orders presentation

Browser claims issue the pinned capability without the unused legacy poll-time
JPG copy/MD5. The download and Save boundary still verify exact SHA256 and source.
Cache hits stream hashing and copying in one pass outside the shared lock; active
readers are pinned during eviction. A separately leased task can warm one waiting
JPG, capped at 128 MiB within the existing disposable cache budget.

Orders keeps the existing canonical 5,000-order metadata history on the server.
Only 50 table units, plus the requested open review's bounded sibling group, are
enriched and transmitted for each page. Filter totals use the same category rules
as the grid. Selection survives page changes; old responses cannot replace a newer
requested page. A row outside current results remains read-only. The underlying
metadata history read is still bounded to 5,000 orders; this release does not claim
an unlimited-history database projection or a measured production speedup.

## Release assurance

The central offline gate includes the previously omitted empty-Reset-Save suite
and the new execution, grouped-permit, durable scheduler, backlog, pagination,
prefetch and cache tests. Browser tests cover acknowledgement/retirement,
transport failures and outbox recovery across worker restarts. Existing fault
soaks, certificate identities, customer holds, supplier write fences, image
selection and submission checks remain required. Packaging verifies every runtime
import, including orders-execution.js. Existing extension permissions are retained.

Performance targets are acceptance goals, not guarantees for third-party upload
or network time. Browser activation requires the installed 1.7.68 release; legacy
clients retain their existing guarded flow until reloaded. Release and live
acceptance evidence is recorded in the task's external Studio runtime directory.
