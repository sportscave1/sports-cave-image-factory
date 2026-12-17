# Existing Shopify draft route — 17 December 2026

## Decision

Keep the numbered variant connected to Shopify, keep its Prodigi product and frame selected, and leave its default image blank. [Prodigi's personalisation guide](https://www.prodigi.com/shopify-print-on-demand-app/support/review-your-order/) describes this as an order requiring attention until artwork is supplied and the order is submitted. This avoids introducing an independent order creator. The dashboard label alone does not prove the API status.

This is a sandbox result and a proposed configuration. No live listing, order or pause setting was changed. No production worker was deployed.

## Direct sandbox tests from the existing Render service

Fixture setup used three synthetic recipient orders with submit=false and no artwork. The test harness then operated on those exact IDs. All started in draft status with no charges. All items used GLOBAL-CFP-A2. Each edition was a distinct synthetic numbered JPEG. No customer information or live orders were used for test inputs.

| Case | Original and final supplier order ID | Original item IDs | Final contents |
| --- | --- | --- | --- |
| Single | 76418856188411392 | 76418856645051392 | One black frame, 001 |
| Two lines | 76418855795212288 | 76418855822443008 and 76418855840268800 | One black frame, 002 and one natural frame, 003 |
| Two copies on one line | 76418855798850560 | 76418855830846976 | Original black frame, 002 and same-order item 76418884568645120, black frame, 003 |

* Both the blank single and the partially filled two-line draft exposed submit as an allowed action. Both sandbox submit attempts returned HTTP 400 submit_failed. Both records remained editable. Never rely on the action list as proof of completeness.
* Attaching by PATCH to the original items returned HTTP 200. The grouped case used POST /orders/{id}/items with the second asset and a distinct reference, then one PATCH setting the original quantity to one and attaching its own asset. The add returned HTTP 201. The order temporarily contained three physical units with an empty original line. Never submit during that interval. No second order was created in this sequence.
* After all edits, each order still had draft status. The attachment statuses were NotYetDownloaded. Sports Cave's prodigi_browser.verify_file downloaded each actual order attachment and matched its length and SHA-256 to its independently generated JPEG. File lengths were 312796, 312363 and 314156 bytes. The verifier rejected a deliberately swapped digest even with the correct byte count.
* Checks covered saved line references, SKU, colour, fitPrintArea, quantity, recipient, shipping, draft state, exact file, stable item and asset IDs and one supplier record per reference. All five files passed twice before successful submission.
* Each final submit returned HTTP 200. Each independent order GET showed in_production with the expected lines. Searches after submission each returned exactly one record with the original ID.

## Boundaries for implementation

The sandbox calls ran as an isolated test harness on Render, not the unattended production worker. They do not establish how a Shopify import is exposed to v5 or whether an imported order preserves Shopify tracking after a new item is added. The synthetic order references were controlled. A six-hour countdown was not simulated. The existing live grouped-copy workflow still requests a Companion add operation in prodigi_units.plan.

Use only existing-order lookups and exact, editable draft IDs. A missing or ambiguous import must never trigger order creation. Preserve all unrelated lines. Verify every physical unit against the authoritative Shopify cart and current allocation, including its approved source and assigned number. Require shipping, insert, tax and quality checks before release. Never infer proof from a certificate, filename, upload response or supplier action list.

Persist intent before adding an item or submitting. Read back on timeout or restart. Never blindly retry a line addition, and never release a partially split order. Require an unambiguous matching added line before reducing the original quantity. Do not let the Companion and Render modify the same draft concurrently.

Before live rollout, verify a blank listing imports as an editable draft without a timed release, remains a draft after the final upload, and can be submitted once by the worker. Verify mixed carts and Shopify tracking for split quantities. The connected sales channel is shared with production even when using sandbox order keys, per the [Prodigi API specification](https://www.prodigi.com/print-api/docs/openapi.yml).

## Historical Shopify evidence and rollout boundary

On 17 December 2026 we compared exact Shopify references and the OS saved pre-upload slots with the supplier's own status histories. The seven orders below were in draft beyond six hours. Times are elapsed from supplier creation to the first on_hold event. The saved slot observations were made during preparation, so they do not establish the contents of every slot at the instant of import.

| Order | Physical units | First on_hold | Submitted by Prodigi |
| --- | ---: | ---: | ---: |
| SC3690 | 1 | 12.331 h | 18.335 h |
| SC3681 | 1 | 24.814 h | 26.703 h |
| SC3685 | 1 | 9.920 h | 15.923 h |
| SC3659 | 4 | 30.342 h | 36.342 h |
| SC3697 | 6 | 6.409 h | 12.411 h |
| SC3744 | 2 | 8.753 h | 11.658 h |
| SC3746 | 2 | 8.135 h | 14.138 h |

SC3690 still had no saved artwork at the browser claim over 12 hours after import. SC3746 already had both API originals verified within 22 minutes. The prefilled comparison SC3751 entered on_hold in seconds. The first hold corresponded to the Sports Cave submission attempt on each of the seven drafts. Five spent about six hours on hold. SC3681 and SC3744 left that state earlier. Never calculate release eligibility from an elapsed time.

### Render integration

The earlier sandbox-only limitation above describes the initial experiment. The new worker runs on the existing order-tracking clock with SPORTS_CAVE_NUMBERED_DRAFT_SINCE set to a timezone-aware Shopify creation cutoff. Existing owner submission, API artwork and release guard settings must still be active. The worker does not create orders or alter store mappings. It independently wakes existing artwork jobs and runs the same saved-order checks before handing off to the existing submission and certificate workflow. The worker uses a quote only when it can verify the already selected shipping method, exact insert types, source proof and complete numbered group. Otherwise Companion retains its normal role.

US declarations remain on the Companion path. None of the 17 US draft preparation records checked included the explicit declaration field in the supplier order. Never infer a declaration from an estimated tax amount. A prefilled, unselected, mixed or unverified order cannot qualify for cloud-only release. A prefilled order may still have a native timed hold. Do not remove the existing Companion protection for these orders.

Quantity expansion is limited to an existing sole blank quantity-two line with both allocations present. An empty extra item was rejected in sandbox. Test draft 76419238815877632 accepted a separately numbered original on the new line, a quantity-only edit to the old line, then attachment on the old line. Both hashes passed, the final count was two, and the reference resolved to one order after submission. The worker commits the item-add intent before sending it, checks the saved bytes and quantity, and never repeats an uncertain supplier edit. If a structural intent is unresolved, reconcile the same draft before taking action. Never duplicate it or reset the cutover to recover it.
