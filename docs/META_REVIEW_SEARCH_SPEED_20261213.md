# Meta Review campaign search speed

Baseline: `a46df968f68f3b0e58d5498498a77b0dbd9dafea`.
Owned task: `20261212-2472d426`, `codex-speed-20261213-search`.

The loaded annual campaign catalogue repeats sport, market and player words.
The existing fuzzy search recomputed identical token/word ratios for every row.
A populated 1,000-campaign profile performed 24,250 SequenceMatcher comparisons;
word maxima accounted for most of the measured CPU work.

Reuse token/word ratios within one search, capped at 4,096 entries. Reuse each
query token's matcher on cache misses. Matching argument order, thresholds,
tie-breaking, normalisation, row identity and five-result limit stay unchanged.
Clearing a query still returns every input row. No cache or matcher survives a
search invocation; edits and account changes require no invalidation.

Seven alternating paired samples in the reviewed network-isolated Docker preview:

| Workload | Baseline median | Candidate median |
| --- | ---: | ---: |
| Warm 1,000-row typo search | 145.177 ms | 14.136 ms |
| Cold normalisation, same search | 155.651 ms | 21.471 ms |
| Real Streamlit search update, five samples | 184.112 ms | 48.648 ms |
| Unique 1,000-row vocabulary, no reuse | 34.655 ms | 36.398 ms |

The representative search saves 131.041 ms (90.26%); the full synthetic UI update
saves 135.464 ms (73.58%). These are synthetic server/UI measurements, not
production provider or browser-network gains. The unique-vocabulary stress case
adds 1.744 ms (5.03%); the initial universal 1 ms overhead target was not met.
This remains an explicit limitation. Small 0/1/10-row workloads stay within 1 ms.

Acceptance uses `scripts/benchmark_campaign_search.py --baseline <exported-file>`
inside the existing reviewed Docker preview, with `/tmp/source` on PYTHONPATH.
Export the baseline from the exact Git object, never from another mutable branch.
The benchmark checks cold/warm paired timing, all output rows, Unicode and seeded
varied catalogues, missing names, ties, edits, separate accounts, 30 concurrent
comparisons and a 20-call soak. AppTest exercises all rows, typo/no-match/clear,
sort and refresh, with no search-triggered provider reads or popup dispatches.
Existing focused search/live tests and the normal offline validator remain required.
Desktop/mobile actual-app screenshots use frozen synthetic time; compare complete
text and layout, allowing only <=2/255 JPEG raster variation on <0.02% of pixels.
Screenshots and raw fixtures remain local.

The only runtime change is `meta_review_search.py`. Its only application caller
is Meta Review's loaded campaign list. Trusted current-main transitive protection
must pass for the exact candidate. No UI, provider dispatch, upload, Companion,
prompt, worker, database, schema, permission or configuration changes are included.
The installed protected release launcher is mandatory for eventual publication.

Production release is withheld while protected work is active and continuity
cannot be established: aggregate-only read on 13 December found seven generating
Ads jobs with a fresh update, one upload at stage 5 and two waiting uploads.
Do not pause, restart or edit these jobs to make a deployment possible. Retain the
candidate, rerun acceptance against fresh main and recheck continuity before release.
