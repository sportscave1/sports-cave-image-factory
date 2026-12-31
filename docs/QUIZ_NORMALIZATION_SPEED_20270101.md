# Catalogue normalization reuse

Current-main 8cf8231c populated 500-product catalogue compilation made 120,000
normalization calls. The isolated baseline median was about 304 ms; profiling
attributed 0.758 of 1.022 profiled seconds to normalization. This is distinct from
the 15 December title-scan repair. Provider, storage and browser time are excluded.

1. Preserve classification, public/review ordering, duplicate handling, aliases,
   exclusions, URLs, edition eligibility, digest and publication behavior.
2. Reuse normalization of exact strings at most 200 characters long during one
   synchronous catalogue compilation. Retain at most 512 entries, release them
   on normal return or exception, and isolate concurrent/nested contexts.
   Custom objects and string subclasses retain the original evaluation path.
3. Execute seven alternating exact-source baseline/candidate comparisons for
   0/1/10/500 rows, varied data, edits, malformed inputs, failure/retry, concurrency,
   bounded soak and allocation measurements in the reviewed Docker boundary.
   Require at least 25% lower median 500-row compilation and less than 1 ms added
   fixed overhead for small cases. Prove identical public/private results and
   strict desktop/mobile storefront frames using fresh contexts.
4. Release only after exact clean-candidate normal checks and trusted two-tree
   protected-workflow guard. Reverting the two runtime hunks is sufficient to
   remove reuse. No database, provider, shared runtime, storefront design, prompt,
   upload or Companion behavior changes are intended or authorized here.

Per-compilation reuse is a bounded allocation tradeoff, not a memory-reduction
claim. Raw synthetic evidence stays local under output/daily-speed.
