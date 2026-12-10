# Batched Edition status repair history reads

The Edition Ops status batch looked up the latest repair separately for each
product. With the existing product/time and event/time indexes, a populated
400-product, 45,000-event synthetic history caused 400 bitmap intersections and
sorts. Repair identity uses journal ID, while the latest checkpoint uses time;
the existing checkpoint lookup was already efficient.

The status reader now groups repair IDs once and retrieves each selected detail
through its primary key. A lateral lookup bounds detail retrieval and avoids the
planner scanning the complete detail history again. The single-product detail
path retains its existing indexed lookup. Requested identities, output ordering,
deduplication, missing rows and current repair-state updates retain their behavior.
The intake-only manifest uses an explicit SELECT field in both query paths.

There is no migration, index, cache-freshness, provider, write, permission, queue,
retention or UI change. Audit records remain necessary recovery/ownership evidence.

Measured against baseline `3bcbcf372a3b0b236c339f2ed2221a41f9063142` in the
reviewed network-isolated Docker preview, using private PostgreSQL and generated
data only. One representative seven-sample trial measured the complete
400-product status projection and JSON serialization at median 114.861 to
24.404 ms (90.457 ms / 78.75% less). This excludes production network/provider
latency. The real onboarding component, backed by its real summary handler,
rendered all 400 choices and selected product 400 in three sessions per width:
desktop median 227.939 to 171.782 ms; mobile 243.632 to 137.491 ms. Desktop and
mobile screenshots had zero changed pixels. Refresh retained selection.

Seven paired SQL samples covered 1, 10, 400 and 1,000 requested identities, with
identical raw outputs. Five paired samples covered empty, sparse, dense all-repair
and 100,000-event histories. Dense history improved materially over the rejected
first candidate; its final SQL overhead was about 0.5 ms, with no claimed gain
for that workload. Singleton overhead was about 0.1 ms. Acceptance allows up to
1 ms fixed overhead in these cheap cases while requiring at least 25% lower
400-product workflow latency. Larger mixed histories show the meaningful gain.

The first unbounded detail-join candidate regressed dense history by about 11 ms
and was rejected. The final bounded lookup was remeasured before release.

Validation includes ID/time ordering disagreement, multiple products, duplicate
identities, in-place state changes, missing repair records, intake projection,
seven state transitions, three concurrent readers with ten full comparisons each,
and the existing access, signing, stale response, technical verification,
cancellation and recovery contracts. All 128 focused isolated tests passed; the
legacy host-native benchmark is explicitly deselected because this acceptance
supplies populated measurements inside the approved boundary. Synthetic policy
registries and ICC profiles are generated locally; production registries, source
identities, credentials and customer data are not exported into these tests.

Release requires repeating focused tests and populated workflow/visual acceptance
at the exact focused commit, normal offline validation, a current-main fence,
existing Render terminal deployment/SHA checks and read-only live verification.
Raw fixtures, logs, screenshots and plans remain local. The compact immutable
daily report retains the resumed 10 December claim ID rather than creating a
duplicate run. Live latency is reported separately and is not inferred from the
synthetic gain. Rollback follows the normal focused release process.
