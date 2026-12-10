# Edition review loading

Task: 20261210-b53a98f7. Owner: codex-edition-speed-20261210.
The user explicitly requested a focused speed fix and a live release.
Production baseline: 6cea8bc326314c1e90708af8dec665c39f2c4b50.

## Diagnosis and change

Read-only production logs showed open-review feed requests taking 7.7-10.3 seconds,
including 1.7-3.5 seconds selecting the page, 2.7-4.0 seconds hydrating it, roughly
0.9 seconds building summaries, and 2.0-2.4 seconds building review details. The
browser abandons a request after eight seconds, explaining the stuck loading view.

Explicit review clicks now use purpose=review. A server window bound to the account,
session, permissions, query, filter and signed cursor supplies table membership.
Only the current supplier group is reselected and hydrated from current source
truth. Full QA and file resources still load only for the clicked unit. Missing
windows fall back to the ordinary listing path. Normal navigation, polling and
write validation retain their existing behavior.

The browser sends existing row revisions, so unchanged rows are omitted from the
response and retain their DOM. The drawer shows product/edition facts immediately,
while action controls remain unavailable until full detail loading succeeds.
Previously pinned sibling groups are dropped, keeping the response bounded.
No schema, migrations, supplier writes, service topology or runtime settings change.

## Validation

Disposable PGlite integration contracts cover one-order hydration, unchanged-row
revisions, fresh customer holds, file-read failures, supplier siblings outside the
visible page, bounded pin retention and account/query/permission isolation.
JavaScript contracts cover detail-purpose requests, delta merging, rapid clicks,
late responses, retries, selection and cache isolation. Synthetic Edge browser
checks cover desktop/mobile navigation and immediate facts during delayed review.
Topology validation confirms the canonical primary service remains unchanged.
These are local correctness checks; production latency requires post-release logs.
