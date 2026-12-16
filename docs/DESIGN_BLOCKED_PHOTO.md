# Blocked Design Studio exports

The fallback is for a completed image-generation rejection on a paired Design Studio export job. The normal chat, a delivered pair, an active transfer, a streaming response, a cancellation and a generic network error do not request a new Photoshop proof. The ordinary job ZIP takes priority. The separately signed protected protocol retains its own verification requirements.

## Approval

Use the existing [source approval process](DESIGN_PROTECTED_HANDOFF_STATUS.md) on the paired PC. Match the exact queue output UUID and job title. The local source must be an independently approved 2835 × 2004 opaque RGB PNG with identity and usage rights verified. A reference in a prompt or an arbitrary photo in Dropbox cannot establish approval.

When approval is missing, the job displays **Approved photo needed · review** and the queue continues. After verifying and staging the exact source, use **Recover** on the held job. This repeats delivery without asking for another athlete image. **Source PSD needs review** means the approved source, master, layout or saved layers could not be verified. Preserve the originals and check them before recovering.

## Photoshop and Review

The native host checks the approved PNG hash and opens a private copy of the pinned layered collector master. It places the complete photograph as a locked embedded Smart Object. The surrounding mount, background and type are separate layers. For edits, the host requires the exact locally synced Review PSD, matching Dropbox hash, approved embedded photo and compatible editable background. Unsupported layouts are held for review.

A verified local proof is retained alongside the approved source for byte-identical delivery retries. The original approval and source must remain available. The normal Companion transfer binds the JSON and PSD to the same output. Review confirms both revisions before completion. A fallback proof still needs creative review. No publication step is included.

## Desktop rollout

Stage the design host using `scripts/install_design_host.ps1 -Stage <new-directory>` and verify it against the existing paired extension. Keep the previous host for rollback. Update only the design changes in `composer.js` and `design-delivery.js`. On split installations apply the same delivery changes to `group-design-delivery.js` without replacing the split wrappers. Use the Design Studio group's own reload control when safe. The default creative prompts and send journal are unchanged.
