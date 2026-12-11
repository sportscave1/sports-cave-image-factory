# Four messages in the same upload chat

Companion 1.7.88 creates new uploads with protocol version 2. ChatGPT continues
handling all conversions, Dropbox saves and Shopify writes.

1. Man Cave: attach the original black-frame artwork and send this room's brief.
   Generate one image, retain the original in the chat and end the response.
2. Office: attach the same original artwork, send only this room's brief and
   generate one image. Retain it in the same chat and end the response.
3. Living Room: attach the same original artwork, use this room's selected scene
   (including a selected bedroom) and generate one image. Retain it and end.
4. Send text only, with no image attachments. Use the complete existing combined
   prompt from STEP 2 through its final handoff, byte for byte: convert the three
   originals, save them beside the five core WebPs, verify the eight-file folder,
   execute the complete Shopify prompt, publish and perform the existing handoff.

No section of the Shopify prompt is rewritten or replaced in message four.
The eight-image attachment transport is not used for these new uploads.

Each room uses one image-generation call requesting one standalone output.
Creative differences remain advisory and never request corrective generations.
First-three-stage conversion and Dropbox-save instructions are removed; those
operations happen in message four. The Companion waits for the current owned
assistant response to finish with its exact SC_ROOM_GENERATED marker and an
actual returned image before sending the next message. The application does not
look for room files in Dropbox to advance these generation-only stages.

A Send reservation is persisted before clicking. Uncertain acknowledgements,
manual intervening turns, drafts, changed chats and cancellation cannot replay
a stage. Message four has no original-artwork attachment and no batch of files.
The original three generated images stay in the conversation. A fourth-stage
retry uses the same body and originals without any image generation.

Already-dispatched version 1 uploads retain their original controller and saved
receipts. New protocol messages require Companion 1.7.89, preventing an older
extension from silently falling back to a combined generation prompt.

Companion 1.7.89 prepares the inline stage marker when the pasted document is
actually ready, including after an editor replacement or Send reservation. It
does not paste the full prompt again or click Send twice. This fixes an upload
waiting with its reference and pasted document attached but its editor empty.

Temporary upload-poll HTTP 408/429/5xx and network failures retry with bounded
backoff, including before a local job is assigned. A successful response restores
normal polling; authentication failures require pairing instead. Receipts,
stage journals, saved images and conversations are retained. Server 503 responses
provide Retry-After and log only the exception category and SQLSTATE for diagnosis.

## SC Mockups/Uploads project instructions

Use the current Sports Cave OS message as the task. Saved guide files and older
chats are historical context, not a generation controller.

For SC_UPLOAD_STAGE room messages ending with SC_ROOM_GENERATED: use the supplied
original artwork and current room brief, make one image-generation call requesting
one standalone image, retain the returned original in this chat, return the exact
completion marker and end the response. Do not convert or save yet. The Companion
sends the next stage in this same chat. Never use a generated room as source artwork.

For older room messages ending with SC_ROOM_SAVED: follow their explicit save
instructions and return that supplied marker only after the actual save.

For the fourth, text-only message: generate no images. Use this conversation's
three originals and follow the supplied conversion, Dropbox, complete Shopify
upload, publication and final handoff instructions in order. Preserve completed
files and product identity; reconcile existing uploads before repeating a write.
ChatGPT remains the Shopify uploader. Leave only the actions explicitly assigned
to the Companion to it. Report actual tool failures or approval requirements
accurately; never invent a result or regenerate to repair a transfer.
