# Blocked Design Studio exports

The fallback is for a completed image-generation rejection on a paired Design Studio export job. The normal chat, a delivered pair, an active transfer, a streaming response, a cancellation and a generic network error do not request a new Photoshop proof. The ordinary job ZIP takes priority. The separately signed protected protocol retains its own verification requirements.

## Approval

For a photographic composition, use the existing [source approval process](DESIGN_PROTECTED_HANDOFF_STATUS.md) on the paired PC. Match the exact queue output UUID and job title. The local source must be an independently approved 2835 × 2004 opaque RGB PNG with identity and usage rights verified. A reference in a prompt or an arbitrary photo in Dropbox cannot establish approval.

Without a matching verified photo, a new design automatically uses an editable typography-only composition on a copy of the pinned collector master. The receipt records that no photo was used. No additional approval is needed for delivery. A missing or mismatched photo never authorizes a substitute or another generation attempt.

For edits the host uses only the selected, revision-matched local Review copy. Existing numbered designs retain the solid, opaque Background | charcoal path. A missing or changed source, unsafe layout or failed verification stops that delivery, leaving the queue free. A failed edit is never replaced with a new typography design.

## Unnumbered scene edits

For a confirmed unpublished draft with one visible, full-canvas embedded scene, a completed image rejection can hand off an empty setting. The Design chat creates only the setting in a separate generation, uploads `<output>.background.png` into Companion Exports and reports its SHA-256 on the final blocked line. The server binds the digest to the same output and edit snapshot. A missing announced PNG waits for sync. A mismatched digest stops processing. When no setting was announced, the host uses the pinned generated studio backdrop. The ordinary completed ZIP still wins.

Photoshop masks a duplicate of the original Smart Object, preserves the other visible title and signature elements and imports the plaque and editable number from a private copy of the pinned master. Both ends verify the hidden source archive, placed image hashes, title, badge and placement. The replacement process also rechecks the original revision, draft status, dimensions and profile. The proof stays flagged for review because a background cannot resolve changes to the subject.

For an older held job, the operator can stage the generated setting privately under `DesignSources/scene-<output>/` using the exact Dropbox source content hash as the stem of `.background.png` and `.sha256` (lowercase SHA-256 of that PNG). An optional `.keep.json` contains a polygon of original pixel coordinates to include in the subject mask. These local assets never supply a replacement subject. Use Retry delivery on the original job after the updated server and native host are both installed. The existing browser protocol requires no extension reload for this change.

## Photoshop and Review

The native host checks the approved PNG hash and opens a private copy of the pinned layered collector master. When a photo is approved, it places the complete photograph as a locked embedded Smart Object. The surrounding mount, background and type are separate layers.

A verified local proof is retained under the local design source directory for byte-identical delivery retries. Photographic retries require the original approval and source. The normal Companion transfer binds the JSON and PSD to the same output. Review confirms both revisions before completion. Delivery needs no manual sign-off and grants no publication approval. No publication step is included.

## Desktop rollout

Stage the design host using `scripts/install_design_host.ps1 -Stage <new-directory>` and verify it against the existing paired extension. Keep the previous host for rollback. The extension must already forward stage 5 fallback requests in the design delivery worker. The send journal is unchanged.
