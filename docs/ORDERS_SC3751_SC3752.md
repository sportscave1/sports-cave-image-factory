# SC3751 and SC3752 incident diagnosis

17 December 2026, Sydney time. The evidence comes from saved preparation failures, onboarding audits, technical checks, individual product receipts and execution leases. No supplier operation was issued during diagnosis.

## SC3751, edition 054

The product was already under repair before the order arrived. A previous profile error was followed by a technical verification failure against a retained layout. The current mapping and new preparation agree on the PSD identity. The active wildcard layout still points to the previous file, with a different revision, content hash and preparation hash. The existing approval is an automatic test approval. There was no completed replacement record that would permit the old layout to be retired.

The user-requested product repair was parked on 16 December with an infinite next check, before the order existed. It had no allocation. Order intake stopped with PreparationBlocked at 03:55 on 17 December. The PSD queued label could therefore persist indefinitely. There was no Prodigi submission attempt for this allocation.

The first refresh fix found the replacement audit but verification on 17 December still rejected the earlier TEST evidence. The old file used a legacy RGB workflow, while the replacement used the later sRGB policy. Changes 5ee2583b and 2a5cd4bf check the exact refresh audit and historical colour membership when retiring an old layout. They require the same ICC fingerprint and keep the current policy for the new file.

The worker now gives an audited, failed refresh one technical retry under the updated colour checks, including automatically admitted repairs. Active Companion diagnoses retain ownership. The normal source, evidence, colour, edition limit, actor and mapping checks still apply. Product-wide JPG work schedules valid allocations with active preparation failures ahead of historical sales. No product IDs or file hashes are added to the exception list.

## SC3752, editions 085 and 086

The quantity split succeeded. Edition 086 passed item QA using the API original and correctly waited for the remaining unit. Edition 085 still needed its blank supplier item configured before artwork could be attached. Product selection uses the paired browser even with API artwork enabled.

The server issued the Select permit at 05:54:47. The matching Companion 1.7.116 execution lease reached product-readback, the stage after the click. At 06:09:43 the 15-minute browser watchdog reported interruption. Independent readback still showed no SKU. The evidence cannot distinguish a supplier-side save failure from an interrupted browser request. The worker dropped the detailed progress stages and reported product, which the recovery handler ignored. An old lease could continue to occupy one of two recovery slots.

The v5 OrderItemUpdateRequest schema at https://www.prodigi.com/print-api/docs/openapi.yml permits attributes and assets but omits sku and catalogueVariantId. Adding and deleting lines would break the imported item identity. The existing line therefore still needs the dashboard.

The Companion now activates the verified worker tab before requesting a permit and clicks the exact connected, enabled control synchronously with the last colour and identity check. The previous async handoff allowed a re-render to detach the button. A synthetic test reproduces this race. The incident records cannot prove it occurred on this particular order. The worker preserves selection progress and wakes a stalled owned tab once. The server reconciles late saves without a second selection. Only an expired matching post-click lease with a documented browser or control timeout, unchanged unpaid multi-item draft and two matching blank observations at least 30 seconds apart can retire the old token for one fresh selection. The new claim and permit recheck the saved identity. This grants no Add, artwork, payment or submit authority.

## Release scope

The 16 December change 0eb2be41 expanded quantity checks and verified draft originals before submission. Neither incident failed those checks. The server and Companion 1.7.117 require separate release and activation. Local tests use synthetic orders and disposable Postgres. They cannot confirm a live PSD revalidation, supplier persistence or fulfilment.
