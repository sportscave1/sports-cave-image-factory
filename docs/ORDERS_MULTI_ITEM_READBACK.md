# Prodigi multi-item verification

## Findings from 17 December 2026

The two-print order took 15 minutes 37 seconds from Shopify creation to supplier submission. The records showed two distinct numbered files bound to two different items in one submission. The supplier's six-hour editing window began after submission and is independent of these delays.

- The browser reported the stage immediately after clicking Select. Its completion test required both a closed catalogue and a matching row. The original tab still showed the catalogue and the image editor together when inspected, then caught up with the current order. That state can keep the old test waiting even when the correct product has been saved. Only the later server check establishes the saved state. It succeeded 133.6 seconds after the permit. The exact supplier save time is unknown.
- The supplier asset records reported ready. Both original-file responses returned HTTP 200 with JPEG content type and a declared length of zero. Verification stopped at the headers. The same asset IDs matched the archived SHA-256 digests on the next pass, 52.6 and 52.7 seconds later. The observations are consistent with a delay between metadata readiness and file availability. They do not identify the supplier's internal cause or the earliest possible successful read.
- In the 14-day sample, six of 27 multi-item product-selection records had this post-click timeout. All six subsequently verified. Of 19 multi-item API originals, 17 recorded a zero-length response and all 17 later verified. The denominators differ because some imported items already have a product selected. Single-item orders also exhibited both behaviours.

## Local changes

1. Companion 1.7.118 looks for the exact supplier item, SKU and frame even when the catalogue remains visible. The page stops waiting after 12 seconds. If the page timer freezes, the worker hands off after 20 seconds from observing the post-click signal. These timers cover only the wait after selecting an existing item.
2. The server independently checks the saved product. A newly finished, leased selection still showing the identical blank can receive two extra reads with delays of 2 and 5 seconds. A changed item or order still requires the usual checks. These reads cannot click Select or issue another permit.
3. A verified selection wakes the artwork scheduler for that exact item. The SQL query applies the target before the 20-row queue limit. The regular scheduler remains the fallback if the worker is busy.
4. A first zero-length JPEG response before attachment gets two short rechecks of the same retained asset, after 2 seconds and then 5 more seconds. The worker records each observation, rechecks ownership, and validates the complete bytes and saved order. A persistent empty response returns to the existing backoff and review process. A nonempty mismatch, rate limit or changed asset never qualifies for the fast retries.

The existing per-order locks, item checks, final grouped QA, submission guard, edit window and certificate timing remain in place. No customer data or supplier credentials are needed to run the synthetic tests.

## Release verification

The server changes and Companion update require separate activation. The code is based on the deployed revision `45074b1a`. After an authorised release, compare the time from selection permit to verification, the initial empty response to the first matching read, and total time to submission. Verify each production item against its own archived file and check for exactly one submission per supplier order. A timer change alone cannot establish an end-to-end speed improvement.
