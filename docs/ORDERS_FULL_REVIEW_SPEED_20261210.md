# Full edition review latency

Task 20261210-df851daf; owner codex-full-review-speed-20261210.
The user explicitly requested a much faster full panel and a live release.

## Remaining bottlenecks

The first release still took 6.35 seconds for the complete review. Its production
trace spent 3.02 seconds finding supplier-group identities, 0.30 seconds hydrating
source rows, 0.57 seconds rereading summaries, 1.46 seconds resolving file links,
and 0.85 seconds reading full QA. Independent reads ran sequentially. A cold image
preview could additionally transfer the large print original before resizing it.

## Focused changes

- Scope the materialized order index to the allocation's current supplier group
  before expanding lines, certificates and statuses. Preserve the original
  canonical-unit, permission, search, duplicate and paid-certificate predicates.
  A server-bound order seed also covers manual marketplace editions.
- Use a process-wide pool of four workers for independent read-only QA, sibling
  summaries, PSD mappings and JPG links. Each operation owns its database lease;
  jobs finish or fail before the request ends. Full QA is read only for the
  opened unit, once, and its fresh customer-hold flags feed the existing presenter.
- Use a bounded provider thumbnail for cold Dropbox artwork previews, verifying
  the archive first and matching the returned file ID and revision. Recheck
  allocation/access after transfer. Retain the existing immutable proof cache.
  Full-resolution proof and download paths retain their existing byte checks.

No schema, production configuration, supplier write, allocation, submission,
reset, background automation or service identity is changed.

## Evidence

Read-only EXPLAIN ANALYZE on the authoritative production database measured the
old group query at 1601.152 ms and the scoped query at 89.474 ms. The scoped orders
CTE contained one relevant order. This excludes application/network/image time;
end-to-end completion must be measured after deployment.

Disposable PGlite tests check scope, canonical manual assignments, supplier
siblings, current holds, file failure, unchanged rows and permission isolation.
Thread synchronization tests prove all four independent reads overlap. Preview
contracts reject changed revisions, oversized responses, revoked access and any
attempt to transfer a print original for a thumbnail. Existing full-download,
Orders, browser and topology regression suites are also run.


## Cold artwork follow-up

Live release c7267001 returned full QA in 1.95–2.46 seconds, but cold artwork
added 3.80–4.35 seconds after QA. This did not meet the full-panel objective.
The follow-up retains only the saved job ID and output digest in the existing
compact summary projection, so clicking an edition starts its authenticated
preview concurrently with the full QA request. It never loads unselected artwork.
The same decoded image element survives full QA rendering on desktop and mobile.

The thumbnail response itself includes the original file metadata. Its original
ID, revision, size, content hash and approved root now pass the exact existing
archive fence against that response, avoiding a redundant provider metadata call.
Fresh account/allocation checks before and after the transfer remain unchanged.
Warm cache requests still verify the archive; full-resolution downloads are unchanged.


## Review admission under refresh load

Live clicks intermittently encountered HTTP503 orders_busy while both listing
slots were occupied by 7–8 second polling reads. The automatic retry made the
complete panel take longer despite the 2.2-second review response itself.
Reserve separately bounded review slots, retaining both listing slots and the
unchanged database pool limits. No query/access/data freshness checks are skipped.
Pause speculative next-page prefetch while a review is open; explicit navigation
and background freshness polling retain their existing behavior.

Identical concurrently running review requests now share one fresh read. The
key includes the full actor and request (including revisions); results are
isolated per caller and removed immediately on success/failure. Two distinct
review reads are permitted independently of listing admission, with the same
underlying DB connection limit. This avoids duplicate visibility/rerender events
forcing retry delays without caching any completed QA or authorization state.
