# SEO saved-work reconciliation

`SharedSEOStore.load` reads up to 1,000 growth tasks and 1,000 recommendations,
then links them to the existing Plan. Even when every source was already linked,
`import_saved_work` scanned the Plan for each source. On baseline
`8017b3a3551ff0e3b05de6cfa96a6159d0b1f6ff`, three isolated reconciliations of
2,000 linked sources took 134.810, 136.234 and 139.172 ms. The profiler counted
2,003,000 generator comparisons.

The reconciler now counts source references once per call. It updates those counts
when a deterministic task ID rebinds an older reference, retaining duplicate links
on other rows. The existing draft-ID fallback and task creation remain unchanged.
No lookup survives a call, so edited or deleted links are visible immediately.
Task order, source namespaces, closed-source deduplication, timestamps, event
order, visibility and approval rules retain their existing behavior. Database
queries, writes, provider calls, UI and retention are unchanged.

Acceptance runs only inside the existing reviewed Docker preview, with no network,
production credentials or customer data:

```powershell
python -B scripts/verify_seo_saved_work.py --id <owned-task> --owner <owner> --baseline <exact-main-sha>
```

The harness executes the existing SEO and real PostgreSQL integration contracts,
plus identity/rebinding regressions. It compares seven alternating samples at
0/2/20/2,000 linked sources, full PostgreSQL workspace loads, 70 varied complete
states, initial linking, partial failures, concurrent independent workspaces and
a bounded soak. The actual Plan renderer must retain all 2,000 task choices,
25-row pagination, task details and filters. Desktop/mobile browser captures must
be pixel-identical and show populated content without page errors.

Budgets: at least 50% lower reconciliation median and 20% lower full-load median
at 2,000 sources; at most 1 ms fixed overhead on the smaller fixtures. Browser
measurements are reported separately from server load and CPU work. This repair
does not claim faster Google/provider requests, fewer database queries or a
populated production speed gain. Raw samples, profiles, PNGs and synthetic state
stay in the owned task's ignored `output/daily-speed` folder. The immutable daily
report records exact-commit results and actual publication status.

Rollback requires reverting the single runtime change; no schema, stored data,
cache format, feature or migration needs to be reversed.
