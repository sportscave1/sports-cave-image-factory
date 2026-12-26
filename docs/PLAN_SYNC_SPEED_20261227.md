SEO Plan saved draft reconciliation, 27 December 2026

SharedSEOStore.load reconciles every linked Plan draft against saved blog records.
The previous implementation scanned the draft list once per Plan reference,
including repeated string splitting inside the search predicate. A populated
1,000-draft/1,000-task baseline took about 62 ms for the actual store load and
80 ms for actual Plan selection reruns in the isolated synthetic preview.

Build one first-match draft index lazily within each reconciliation. Keep legacy
matching and exceptions when saved IDs are malformed. Rebuild every call so
edits, reorderings, deletions and duplicate first-match semantics stay current.
No shared cache, database query/write, source workflow, retry, provider,
permission, visual or task action changes are included.

Acceptance: seven paired exact-revision full store loads and real Streamlit Plan
selections, at least 15% lower populated store-load median, improved renderer
median, less than 1 ms added small-workload overhead; complete state/output
parity, malformed/duplicate/missing/import/freshness contracts, independent
session concurrency and bounded soak, nonadmin visibility, read failures,
desktop/mobile cold contexts and zero changed screenshot pixels.

The scripts refuse execution outside the reviewed network-isolated Docker
preview. Synthetic backend connections accept SELECT only. Fixtures, raw timing
logs and frames remain local. Release uses the installed protected launcher,
fresh exact main, normal offline checks and existing Render auto-deployment.
Reverting the single reconciliation hunk restores the previous scan; no schema
or operational data migration is needed. Article Review's revision reuse repair
is unchanged and remains on its own cooldown. No gain is claimed for provider,
network or production interactive latency.
