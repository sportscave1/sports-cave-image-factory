# Product Uploads room review

This change applies to newly armed version 2 staff uploads. It requires a matching browser extension, native host and server. The operator must verify the current upload in its original chat. No model receives a recovery prompt or source. No background service searches for a replacement PSD.

## When a room stops

Only an explicit failure on the current finished generation turn without an image creates a review request. Missing markers, pending images, approvals and unknown outcomes cannot prove a failure. Existing outputs are preserved. A refusal before the last room keeps the job on hold even after placement because another ordinary generation turn would attach the source again. Do not restart the job to clear this hold.

## Local review on the paired PC

1. Open the current request under `%LOCALAPPDATA%\SportsCave\Companion\ProductUploadRooms\<nonce>\request.json`. Match job, package, room, filename, scene, camera, PSD file ID and revision against the original upload. If any identity, rights, policy decision or intended use is unclear, leave it held. A refusal is never permission to process the material.
2. Only for an independently allowed use, supply the exact approved revision as `source.psd` and a reviewed `empty.png` beside the request. Use an independently sourced square RGB plate of 1024–4096 pixels with the correct scene and angle, black empty opening and glass highlights. Exclude artwork, people, likenesses, logos and product text. Nonstandard output requirements need manual review.
3. From the installed MockupStudio folder run `python review_product_room.py <request.json>` using the full quoted request path. The reviewer must confirm every check. Companion verifies the PSD checksum, detects the opening and uses the shared processor lock and Photoshop perspective and glazing routine. An uncertain placement stays held. Never delete its intent or a processor lock to force a retry.
4. Inspect the exact WebP in the request's placement folder. Verify artwork, frame edges, perspective, glass, scene, orientation, dimensions and filename. Confirm the same request is still current. After QA, run `python review_product_room.py <request.json> --sync-root <Dropbox-root>`. The root must map the full reserved Dropbox path to the existing WEBP folder. Delivery refuses different existing bytes. Repeat only to reconcile an interrupted transfer of identical approved bytes.
5. The server checks the remote revision, hash, size, decoded WebP and original PSD. Message four requires three completed rooms, the verified core files and exact replacement pins. Normal Shopify checks and mapping continue to apply. Review scratch copies under the site's local artwork retention procedure.

## Release checks

The automated tests simulate Photoshop and cloud providers. Before release, reconcile concurrent native host changes, verify the exact candidate on an idle workstation and complete an isolated Product Uploads smoke test through Photoshop. Do not install over a shared active host or replay live jobs.

Verify installed file hashes and check for a fresh authenticated `product_upload_queue_last_poll` with `room_recovery` equal to 1 after activation. The extension version alone cannot distinguish this update. The poll indicates browser capability only. It never authorizes a placement or substitutes for native testing or output QA.
