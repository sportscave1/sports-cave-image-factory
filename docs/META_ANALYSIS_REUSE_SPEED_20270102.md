# Meta Review live-range recommendation reuse

Current live campaign reads provide one RANGE aggregate per ad. `build_ads`
sets recent to the same metrics object and previous to None, then evaluated
the same recommendation twice. A 500-ad populated isolated baseline made
1,000 calls; recommendation analysis accounted for 77% of profiled build time.

The page now performs the second fatigue analysis only when there is a previous
period or a distinct recent metrics object. Historical period comparisons retain
their existing analysis. The recommendation engine, rules, peer lists, winner
selection, creative identity, provider reads, cache freshness and UI are unchanged.
There is no persistent result cache or cross-account reuse.

Acceptance compares exact current-main outputs and rendered campaign tables,
winner choices, access contracts, historical fatigue, rule variants, failures,
concurrent invocations and bounded soak in the reviewed offline preview. Seven
paired populated campaign builds/renders and strict desktop/mobile frames are
required before release. Synthetic fixtures and raw evidence remain local.

Reversal restores the second analysis call; no data migration is involved.
