# Blocked Design Studio exports

The fallback is for a completed image-generation rejection on a paired Design Studio export job. The normal chat, a delivered pair, an active transfer, a streaming response, a cancellation and a generic network error do not request a new Photoshop proof. The ordinary job ZIP takes priority. The separately signed protected protocol retains its own verification requirements.

## Approval

For a photographic composition, use the existing [source approval process](DESIGN_PROTECTED_HANDOFF_STATUS.md) on the paired PC. Match the exact queue output UUID and job title. The local source must be an independently approved 2835 × 2004 opaque RGB PNG with identity and usage rights verified. A reference in a prompt or an arbitrary photo in Dropbox cannot establish approval.

Without a matching verified photo, a new design automatically uses an editable typography-only composition on a copy of the pinned collector master. The receipt records that no photo was used. No additional approval is needed for delivery. A missing or mismatched photo never authorizes a substitute or another generation attempt.

For edits the host uses only the selected, revision-matched local Review copy. It can recolor a solid, opaque Background | charcoal layer without a separately staged photo. It checks the visible foreground, embedded artwork, plaque and editable number after saving. A missing or changed source, unsafe layout or failed verification stops that delivery, leaving the queue free. A failed edit is never replaced with a new typography design.

## Photoshop and Review

The native host checks the approved PNG hash and opens a private copy of the pinned layered collector master. When a photo is approved, it places the complete photograph as a locked embedded Smart Object. The surrounding mount, background and type are separate layers.

A verified local proof is retained under the local design source directory for byte-identical delivery retries. Photographic retries require the original approval and source. The normal Companion transfer binds the JSON and PSD to the same output. Review confirms both revisions before completion. Delivery needs no manual sign-off and grants no publication approval. No publication step is included.

## Desktop rollout

Stage the design host using `scripts/install_design_host.ps1 -Stage <new-directory>` and verify it against the existing paired extension. Keep the previous host for rollback. Update only the design changes in `composer.js` and `design-delivery.js`. On split installations apply the same delivery changes to `group-design-delivery.js` without replacing the split wrappers. Use the Design Studio group's own reload control when safe. The default creative prompts and send journal are unchanged.
