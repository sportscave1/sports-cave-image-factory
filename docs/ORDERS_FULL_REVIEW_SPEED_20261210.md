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
