# Orders performance acceptance and release handoff

Task `20261207-c7345632`, owner `codex-orders-phase1-20261207-01a24dd4`.
The four-phase implementation remains local and uncommitted. This document does
not authorise committing, merging, deploying or changing production configuration.

## Resulting behaviour

The listing selects 50 immutable units in PostgreSQL before hydrating orders,
allocations and compact statuses. Counts run separately. Full QA, PSD/JPG links
and framed-certificate review resources load for the opened drawer. Frame reads
use batches and preserve the existing paid-line, customer and certificate checks.

The browser prefetches one next page after idle time. A memory cache holds at most
three compact pages for 15 seconds, with a 512 KiB serialized UTF-16 budget and
256 KiB per entry. It is scoped to account, session, permissions, query and filter.
Full reviews never enter it. Cached navigation displays immediately and obtains a
fresh server window before publishing its version or enabling review controls.
Selections, pinned reviews and older parent acknowledgements remain tied to their
exact unit identities. An unchanged poll replaces no table rows.

Navigation cancels background requests and ignores obsolete completions. Hidden
or offscreen views pause reads; slow connections/save-data skip speculation. A
failed request keeps useful rows and offers Retry. Expired cursors offer Latest
orders, explicitly restarting at page one without clearing selected identities.
There are two concurrent page builds per application process; excess requests
return 503 with a one-second retry hint instead of waiting in another queue.
Counts remain independent. All slots release after success or failure.

## Reproduce local acceptance

Run from the assigned task worktree:

```powershell
python -B scripts/check_orders_performance.py `
  --pglite 'C:\Dev\SportsCaveWorktrees\.studio\runtime\20261123-e25ef29e\test-db\node_modules\@electric-sql\pglite\dist\index.js' `
  --evidence .local/phase4-evidence/gate
```

The gate runs focused Python/PostgreSQL, JavaScript and topology checks with a
credential-free child environment and synthetic home directory. It refuses local
provider configuration, requires PGlite, rejects skipped checks and binds results
to the actual changed-file hashes before and after testing. It starts no Sports
Cave application, worker, browser preview, external monitoring service or scheduler.
The disposable loopback database fixture is the only database used.

The scale scenario traverses all 200 pages of 5,000 two-line orders: 10,000 units,
including older filtered statuses. It checks for missing/duplicate units, compact
payloads below 128 KiB, no file/full-review reads and server retention capped at
24 windows/1,200 units. Local samples are in `.local/phase4-evidence/scale.json`.
The synthetic ASGI HTTP logs are `.local/phase4-evidence/server-synthetic.log`.
These are local fixtures and timings, not production traffic or browser paint.

Failure coverage includes source outages and recovery with the same cursor,
independent count failures, session rotation, a changed cursor secret, admission
pressure, slot release after exceptions, obsolete replies, review load errors,
1,000 navigation bursts/3,000 requests and 100 failed-navigation/retry cycles.

## Operational signals and targets

| Signal | Initial acceptance target | Where to inspect |
|---|---|---|
| Initial visible listing, uncached navigation | Browser p95 under 2.5 s | Isolated browser acceptance, then authorised production observation |
| Cached page visible after click | Browser p95 under 100 ms | Isolated browser acceptance; synchronous state transition is tested locally |
| Successful page API | p95 under 1,500 ms by request purpose | `ORDERS_HTTP` and `Server-Timing` |
| Compact listing body | At most 128 KiB for fixture/representative compact pages | `ORDERS_HTTP bytes`, excluding opened full review |
| Counts | p95 under 2,000 ms; never block listing | `ORDERS_COUNTS` |
| Page request errors | At most 1% during representative observation | `ORDERS_HTTP` failures plus `ORDERS_FEED deferred` |
| Identity/selection correctness | No missing, duplicated or cross-account units | PostgreSQL traversal and interaction tests |
| Browser/server retention | Three cached pages / 24 server windows | Contract and scale checks |

These are project targets, not a claim that browser or production acceptance has
passed. At least 30 successful samples are required for an evaluated request
purpose. Observe initial, next, previous, filter and refresh separately; frequent
fast polls must not conceal slow clicks. Review/file errors and count errors
need investigation even when the table remains usable.

`ORDERS_PAGE` logs index, hydration, summary, review and total durations, counts
of units/changed rows/pinned units, and review errors. `ORDERS_HTTP` adds request
purpose, opened-review flag, body bytes and complete server duration. Browser
developer tools expose `orders_page`, `orders_index`, `orders_hydrate`,
`orders_summary` and `orders_review` in Server-Timing. These added signals omit
customer names/emails, search text, row identities, cookies and signed cursors.
Existing database diagnostics retain their own behaviour.

Analyse an exported text log locally:

```powershell
python -B scripts/report_orders_performance.py `
  --input .local/phase4-evidence/server-synthetic.log `
  --output .local/phase4-evidence/monitor-summary.json
```

The same command can read an authorised production log export later. It performs
no network access and configures no live alerts. Nonzero exit means a target was
missed or there were insufficient samples. Read stage distributions to distinguish
index/DB work, source hydration, summary presentation and opened-review resources.

## Release readiness and rollback

Local results and file hashes are recorded in `.local/phase4-evidence/results.json`
and the gate report. The task remains **Tested**, with integration readiness false
while uncommitted. Required before release:

1. Review the combined change and explicitly authorise a commit/integration.
   Compare against the actual release base; this task starts at
   `cd6399878f0b9186436b9cc660957b5f382ba619`. The previously inspected live source
   had unrelated `Separating numbered copies` handling in `orders_prodigi_grid.py`;
   preserve it during integration and recheck the current production diff.
2. Run the focused gate against the exact committed candidate. Resolve new failures.
   Known baseline exceptions: 21 legacy loading/source assertions and one canonical
   file-link assertion fail identically on the untouched base. The latter is
   explicitly deselected in the focused gate, with baseline evidence retained;
   it must not be mistaken for a new failure or silently reported as passing.
3. Meet the Developer Studio preview-safety prerequisites and run isolated desktop
   and mobile browser acceptance on synthetic data. This task's preview remains
   disabled. Verify paint latency, scroll/focus, Next/Previous, all filters, drawer
   opening/closing, selections, restart recovery and hidden-tab resumption.
4. Obtain explicit release authorisation. Preserve the existing canonical Render
   service `sports-cave-os` (`srv-d8kl4on7f7vs73dvavv0`) and its supporting services.
   This work changes no `render.yaml`, database schema or production environment.
   If a Blueprint ever changes, run topology validation and inspect its preview.
5. After the authorised deployment, observe representative traffic with the above
   targets and check errors, read capacity, CPU/memory and pool diagnostics. Verify
   actions still recheck current authority and paid/owner/line/certificate guards.

Cursors are signed with a process-local secret. Restarts invalidate old cursors;
Latest orders is the tested recovery path. Before adopting multiple web processes
or instances, validate shared cursor signing or routing as a separate change.
Client cancellation does not guarantee that a running database query has stopped;
existing bounded read leases/timeouts and the page admission limit provide bounds.
The 5,000-order traversal demonstrates result size and correctness; it does not
establish production concurrency capacity or linear database cost at arbitrary
history sizes. Counts and status classification still examine eligible history.

If an authorised release regresses latency, errors, identities or action safety,
use the existing service's previous known-good deploy/candidate after approval.
Do not recreate the primary service or fall back to hydrating full order history
on every click. These changes require no database rollback. Re-run the focused
gate and repeat browser/production acceptance before another release attempt.
