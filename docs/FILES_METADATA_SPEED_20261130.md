# Files metadata preparation â€” 30 November 2026

Owned Studio task `20261129-8272d47c`, owner `codex-speed-20261130-files`.
Reviewed baseline: `b257cd7dbbb10d7c20744493417b3b3d8b08d8b9`.

## Problem and selection

Fresh seven-area ranking is retained in the automation work-selection ledger.
Files is an unreviewed independent workflow; recent Orders, Inbox, Reviews and
companion repairs have active owners. Completed daily repairs remain on cooldown.
Routes are actual `/files-window` and `/api/files-list`; the OS also has its
separate Streamlit Files view, which this repair does not change.

A network-none Docker fixture supplies 2,000 synthetic image metadata records.
The real list_files endpoint prepares a 1,523,860-byte response in about 94 ms.
Baseline profile: 8,000 suffix extractions, 6,000 timestamp formatter calls and
12,000 strftime calls per response. Two labels repeatedly parse/convert/format
the same modification time; kind/type/tooltip repeatedly parse the same suffix.
The fixture excludes Dropbox/network latency and customer data. It measures
server CPU preparation, not provider transfer or overall production readiness.

## Phases and acceptance

1. Diagnose populated real API and profile; retain five comparable samples.
2. Reuse the suffix and modified display/tooltip calculations within each row.
   Retain helper entry points and original Unicode uppercasing. Add no persistent
   cache, concurrency, dependency, query, provider request or storage write.
3. Compare every response byte and broad per-row output, including folders,
   legacy timestamps, DST folds, case-sensitive Unicode suffixes and invalid
   timezone fallback. Target >=20% median server preparation reduction. Preserve
   all paths, permission checks, identities, revisions, thumbnail URLs and labels.
   Run focused Files access/upload/preview/cache/cursor/error/recovery tests,
   three-thread repeated reads and a bounded 20-call soak. Use actual standalone
   HTML, authenticated routes, all 2,000 records usable, last-item search and
   Properties, three retained browser sessions, reload/unmount and exact desktop/
   mobile PNG parity. Browser gains are reported only if supported by samples.
4. Commit only reviewed implementation, tests, harness and this document. Re-run
   isolated acceptance on that exact clean commit; use normal speed_release.py,
   current-main fence and existing Render auto-deploy. Verify terminal deploy SHA,
   health and read-only live Files workflow, then publish the immutable daily ID.

## Reversibility and behaviour

Only metadata calculation internals change. Existing formatting wrappers remain;
root/path authorization and fresh account checks are untouched. Original suffix
is used for uppercase labels (casefolding before uppercase can alter Unicode).
Rollback can revert the focused commit under the same current-main/release gates.
No schema/configuration/infrastructure/extension changes, original downloads,
provider writes or shared/customer data deletion are involved.

## Cleanup and storage

Selected-source audit flags RedirectResponse as a possible unused import. It is
retained: no deletion is needed for the measured repair and exports may be used
outside direct call sites. No assets, dependencies or features removed.
Aggregate review: 12 Speed reports/61,818 bytes before publication; SEO details
254,345,216 bytes and snapshots 81,428,480 bytes unchanged; onboarding audit
120,291,328 bytes/32,566 estimated rows; audit_logs 100,311,040 bytes. Size/growth
alone does not establish waste. No table/index/record/retention changes.

## Results

Precommit acceptance-7: five full API samples per revision, median 94.922 to
65.467 ms, 29.455 ms / 31.03% less server preparation time. Response bytes remain
identical (1,523,860). CPU medians 94.655 to 65.461 ms. No provider/network time
is included, no data cache is added, and first-use browser samples are retained.
Three actual browser sessions per revision reach all 2,000 usable records:
569.533/243.352/235.376 versus 493.123/202.736/200.735 ms. Properties interactions
339.867/180.222/211.206 versus 252.863/177.822/247.258 ms are mixed; no general
interaction or production gain claimed. Both desktop/mobile PNGs are identical.
1,848 broad row comparisons, three-thread repeated reads, twenty full API reads,
and 70 isolated API tests pass with zero skips. All 121 selected Files tests,
including installer/source assertions, pass in the normal offline environment.
Installer packaging requires native files intentionally absent from preview;
it is not bypassed or given a synthetic passing replacement in the container.

Harness setup failures are retained: unavailable pytest (replaced with existing
unittest classes), Windows path separators, unrelated native/source references,
wrong route constant and a reload assertion that ignored intentional persisted
search. These were test prerequisites; production logic was not changed for them.

Exact committed acceptance, normal release and live verification must still pass.
The first normal offline release gate stopped before pushing: an existing
recovery-cache test rewrote equal-length bytes within one Windows timestamp tick
and expected a stat-signature change. Reproduced independently (5 passed/1 failed).
Its deliberate same-size mid-read mutation now explicitly advances mtime by one
second. The fail-closed assertion and recovery check remain; no recovery runtime
or release-gate logic is changed. The complete gate must pass again.
Raw logs and frames remain under ignored output/files-speed, outside the compact
daily report. The daily report records the final exact revision and outcomes.
