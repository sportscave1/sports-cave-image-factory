# Companion upload recovery cooldown repair

SC3618 (allocation 1070) already had a verified numbered JPG. Its supplier
editor timed out at orientation before a Save permit was consumed. Upload
recovery deferred its independent checks, storing only `retry_at` inside
`upload_recovery`. The expired-handoff recovery later verified the unchanged
empty item and retired its unused browser receipt, but retained that cooldown.
The next claim interpreted the nonempty dictionary as complete recovery proof,
then rejected its absent source, business-state and empty-slot evidence as a
changed draft. The recorded error described a bookkeeping failure as a supplier
change.

Cooldowns now use `upload_retry_at`, separate from the evidence that authorises
recovery. Deferral preserves every existing recovery proof unchanged. Recovery
reads both current cooldowns and legacy timestamps. After independently proving
the source, exact supplier item, empty slots and unused receipt, the existing
owner-resume and expired-editor paths retire the exact legacy cooldown-only
shape. Substantive, incomplete or changed proof is retained and continues to
fail its normal checks. Used Save permits and submissions are never replayed.

Regression tests reproduce deferral followed by expired-editor recovery, owner
resume, legacy cooldowns, unchanged substantive proofs, changed source/order
fields, consumed permits, submissions and malformed substantive recovery.
They use synthetic supplier orders and disposable PGlite. The server-side fix
uses the existing Companion protocol and requires no desktop extension update.

The affected live unit was rechecked through the existing owner request path
only after fresh source/order checks proved the same supplier order and item
were still empty and unsubmitted. Its existing JPG, allocation and supplier
target were retained. No manual supplier payment was performed.

Validation commands:

```text
python -m pytest tests/test_prodigi_upload_recovery.py -q
python -m pytest tests/test_prodigi_browser.py tests/test_prodigi_handoff_recovery.py tests/test_prodigi_preparation.py tests/test_orders_execution.py tests/test_orders_execution_groups.py tests/test_companion_poll_transaction.py tests/test_prodigi_stage.py -q
python scripts/validate_render_topology.py
```

Required Orders QA CI must pass before this approved release is merged and
deployed to the existing canonical services. No Render Blueprint change is
needed.
