# Meta Review country-delivery aggregation

`build_ads` previously scanned all country-delivery rows for each included ad.
At 1,000 ads and 3,000 delivery rows this performs three million identity checks
before the unchanged market classifier can evaluate matching rows.

Build a local identity index once, only after an ad passes campaign/market filters.
Preserve string identity matching, duplicate delivery rows, original object/order,
positive-spend market rules, benchmark/peer/winner decisions and all creative data.
The index is discarded at return: edits and account switches are immediately visible.
No provider requests, database operations, caches, permissions, async behavior,
queues, UI, retention or operational data change.

The separate campaign-search repair remains unchanged. This is a distinct root
cause measured in campaign detail construction, not a revisit of fuzzy search.

Acceptance runs in the existing reviewed network-isolated Docker preview:

```powershell
python -B scripts/verify_meta_country_build.py --id <owned-id> --owner <owner> --baseline <exact-main>
```

It runs 113 surrounding/targeted contracts, seven alternating small/large build
pairs, varied complete-output/market/winner/table comparisons, malformed-input
parity, 30 concurrent account fixtures and 40 repeated calls. The actual campaign
renderer retains 1,000 ads and 1,001 winner choices, including last-ad selection.
Fresh browser contexts measure desktop/mobile readiness. Same-size PNG comparisons
require zero changed pixels and identical nonempty visible text; no masks or
tolerance. A viewport round trip redraws initial/rerun dataframe canvases equally.

Initial measured medians: multi-campaign build 280 to 86 ms; single-campaign build
576 to 382 ms; actual populated campaign renderer 711 to 522 ms. Exact-commit
samples and visual/release evidence remain in local `output/daily-speed`; the
compact immutable daily report carries final measurements and verified release
status. These are synthetic measurements, not a production latency claim.

Automatic publication must use the installed protected launcher, its trusted
two-tree dependency guard and the normal exact-commit validator. Protected
upload/Companion sources and their dependencies must remain byte-identical.
Rollback is the single country-index hunk. No schema or data rollback is needed.
