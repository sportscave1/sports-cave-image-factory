# Verified original attachment for Publish + ad

Herta's published upload and PSD mapping completed. Its ad chat verified Dropbox
metadata, but the execution environment could not resolve the original download
host. No covers were generated until the exact verified original was attached.

New Publish + ad preparation records the pinned black-frame file's exact path,
ID, revision, byte size and Dropbox content hash. The server reads those original
bytes through the authenticated Dropbox provider, bounds the body, verifies its
content hash and single-image WebP format, and sends the existing paired-desktop
attachment payload with a SHA-256 transport check. It neither converts nor
resizes the original, creates a shared link, nor stores image bytes in settings.

Companion 1.7.78 attaches this product original through the existing verified
reference protocol before Send. The server requires its explicit capability
before opening a newly prepared attachment-based prompt. Older companions wait
for an update rather than sending a prompt that falsely claims an attachment.
Existing send journals prevent replay, and already submitted legacy chats keep
their existing delivery behavior. Creative Refresh retains its separate winner
reference and unchanged workflow.

The attachment-repair composer also recognises the current Ask ChatGPT textbox.
The old selector recognised only prompt-textarea and Work with ChatGPT, so a
valid repair could remain ready forever on the current UI. The existing exact
chat, job and repair markers, one-shot send permit, empty-draft and attachment
checks still apply; no other user's text or reference is replaced.

The prompt accepts the matching attachment as the product reference and avoids
an unnecessary external-host download. Each cover's focused call uses the actual
original reference, with other scenes and workflow instructions excluded and
actual call inputs retained locally for diagnosis. Saved scene assignments, copy, JPEG/CSV
delivery, targeting, original ad/posting identities and paused Meta completion
checks are unchanged. No permissions, schema or infrastructure change is needed.
