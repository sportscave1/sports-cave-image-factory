# Unacknowledged grouped QA delivery recovery

Order SC3626 has four separately numbered units on one existing Prodigi draft.
Read-only production inspection found verified artwork/full-image-fit receipts,
but all four units had stopped with `execution.qa.RetryExhausted`. Their shared
final QA receipt had `started=false`, no shipping permit, and no execution lease
matching its claim. Three earlier unused QA claims had consumed the same retry
counter. The live draft showed four Excellent images, Express shipping and the
saved packing slip/sticker. No artwork reset is needed to recover this failure.

Execution recovery now distinguishes a matching durable browser acknowledgement
from an unreceived handoff. An unreceived claim does not consume the executed-QA
budget. A separate delivery counter imposes exponential cooldowns up to five
minutes; QA admission honours the cooldown on every sibling. The next claim
receives a fresh token and still must pass the ordinary browser QA and single-use
shipping permit. Recovery itself grants no supplier write or QA approval.

The legacy exhausted state is considered once under the new retry policy, only
when its current claim is unacknowledged and unused. Fresh source/allocation,
verified artwork, exact supplier draft and unchanged shipping checks remain
mandatory for every sibling. Hidden, submitted, sign-in-waiting or mismatched
groups stop. A consumed permission remains uncertain; acknowledged retries
retain the existing budget. The old token is retired atomically with all sibling
updates; the history records delivery versus execution and the prior counter.

Synthetic PGlite regressions cover the four-unit failure shape using grouped
fixtures, delivery cooldowns, fresh-token resumption, actual acknowledged retry
accounting, legacy exhaustion and changed address/shipping/artwork/source,
hidden/submitted siblings and consumed permits. Existing optimistic-stage tests
cover concurrent preparation changes. No production data or credentials are
loaded into tests. No schema, Render topology or desktop protocol change is
required.

Focused validation:

```text
python -m pytest tests/test_orders_execution.py tests/test_orders_execution_groups.py tests/test_prodigi_dashboard_qa.py tests/test_prodigi_order_group.py tests/test_prodigi_stage.py tests/test_orders_reconciliation.py tests/test_orders_fast_handoffs.py -q
python scripts/validate_render_topology.py
git diff --check
```

Release uses the existing required Orders QA CI and canonical Render services.
Live recovery must be observed through fresh QA, one supplier submission and
actual production/certificate confirmation; a queued state is not completion.

## Live delivery follow-through

The first release cleared all four exhausted states through the native guarded
recovery. The next production poll measured 26,198 ms and again had no matching
desktop acknowledgement: the desktop's existing poll deadline is 25,000 ms.
The expensive grouped source/order claim was committing after its HTTP client
had stopped waiting. Separating retry budgets prevented permanent stranding, but
the slow claim also needed to leave the HTTP response path.

Modern lease-capable desktops now schedule that claim in a fenced background
planner. The next authenticated poll retrieves a short-lived durable outbox plan
instead of repeating supplier/source checks. Lost responses return the same
token until browser acknowledgement, expiry, or a changed preparation. Plans are
bound to the paired credential digest and negotiated capabilities. Each sibling
receipt must still match; acknowledgement, Reset, consumed permission, sign-in
waits, hidden/submitted units and stale tokens prevent redelivery. The existing
permit independently revalidates source and supplier state before any write.
No QA success is inferred from delivery or acknowledgement.

The existing app_settings table is RLS-enabled with no browser-role policies;
the plan remains in the server-only store. No schema or security-policy change
is made. Planner ownership and heartbeat survive service restarts without
allowing an expired planner to publish. Synthetic HTTP tests hold supplier/source
planning open while confirming the poll returns immediately. PGlite tests cover
lost responses, acknowledgement, scope changes, stale ownership, reset/submitted
siblings, disabled access and a supplier change before the permit.

The full release gate includes these cases. Its job budget increases from 25 to
35 minutes because the first 999-case Python run took 22 minutes 23 seconds,
plus email, browser tests and setup. All assertions, per-command timeouts and
the no-skips requirement are retained.
