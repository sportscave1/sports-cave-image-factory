# Product Quiz catalogue classification

The catalogue compiler repeatedly normalised each product title while matching
39 curated athlete identities. Reuse the title identity within each call. No
cross-call cache, matching rules, eligibility, aliases, provider calls, publishing,
UI, access, queues or shared protected dependencies change.

At base 3272390945b0d6a67a627de38adbb25acc207a47, 500 populated synthetic
products took median 429.923 ms; the candidate took 308.303 ms across seven
alternating pairs (121.620 ms / 28.29% lower CPU compilation latency). Initial
independent baseline samples were 419.769, 414.643 and 412.397 ms. Provider,
storage and network latency are excluded; no live responsiveness gain is claimed.

The isolated acceptance harness exercises 0/1/10/500 products, 90 varied title,
alias and exclusion cases, malformed inputs, edits, 30 concurrent calls and a
600-call soak. All public/private catalogue fields must match the exact baseline.
Existing quiz contracts cover access, privacy, atomic publication/revert, failure
handling, selling policy, API ingestion and SQL analytics. Populated storefront
search/results/restart must preserve desktop/mobile pixels and result text.

Run with the configured preview Python from the owned task:

```powershell
python -B scripts/verify_quiz_classification.py --id <task-id> --owner <owner> --baseline 3272390945b0d6a67a627de38adbb25acc207a47
```

The harness uses the existing reviewed Docker boundary with synthetic data,
loopback-only networking and no host credentials or mounts. Raw fixtures,
profiles and screenshots stay in ignored output/daily-speed. It stops its own
preview in finally. The source remains unchanged outside the one title reuse.
No code/assets/data deletion is justified; no storage writes are removed or
retention changed. Revert the title reuse to reverse the runtime optimisation.

Publication requires the installed protected launcher, current-main fence,
normal offline checks and safe continuity of protected in-flight work. A passing
benchmark is not deployment approval. At preparation, a Companion job has
automatic Meta recovery scheduled with one waiting job; continuity remains an
external release prerequisite. No automatic queue or provider repair is in scope.
