# Sequential room generation

Companion 1.7.85 uses four separate messages in the same owned SC Mockups/Uploads
chat. The original five product exports and the existing Shopify upload prompt
are unchanged. ChatGPT still converts/saves the room images and performs every
Shopify write. The application only reads the current room's exact Dropbox
metadata before the Companion sends the next message.

1. Man Cave: original black-frame attachment + this room's resolved brief; one
   image call; convert/save this output, return its actual receipt, end response.
2. Office: reattach the original black frame, send only the Office brief; one
   image call; convert/save, return receipt, end response.
3. Living Room: repeat with its own saved room selection, including an authored
   bedroom selection when applicable; one image call; convert/save, end response.
4. Existing Dropbox eight-file verification, Shopify upload and publication
   prompt, followed by the existing Companion PSD/Edition Ops handoff.

The November 24 creative master remains unchanged in storage. The staged
compiler retains product, photography, glass, physical scale and authored scene
requirements while removing the old automatic three-card controller, unrelated
room libraries and quality-regeneration workflow from each dispatched message.
Creative differences are advisory. Technical failures and actual provider
safety/approval decisions remain accurately pending.

Only new staff handoffs enter this protocol. Dispatched legacy jobs retain their
original protocol. Every send has a durable journal written before clicking
Send. A lost acknowledgement is reconciled against that exact stage marker in
the same chat; it is never permission to repeat generation. A manual user turn,
another chat, unsent draft, cancellation or unexpected stage prevents a follow-up.
Completed images remain in Dropbox. Changing jobs retires large local prompt and
reference data while retaining a non-replay journal.

No images, Shopify writes or live trial are part of development tests.
Release requires publishing the application changes and installing/reloading the
packaged Companion together. Older companions receive an update message and
cannot silently fall back to the full multi-room prompt for a staged job.
The existing Speed-work protection covers product_upload* and every Companion
file, including these new modules.

## Local validation

- 87 disposable PostgreSQL/prompt/package/queue/mapping tests passed.
- 48 November 24 master, Shopify prompt, scene execution and Speed protection
  tests passed.
- 100 Companion tests passed, including the new sequential controller, actual
  composer code in DOM fixtures, uncertain sends, cancellation, legacy uploads,
  design delivery and ad delivery.
- Python compilation, JavaScript syntax and git whitespace checks passed.
- A distributable Companion 1.7.85 ZIP was built locally. Its background imports,
  including upload-stages.js, are included in the package test.

These are offline provider simulations and disposable database tests. The user
will start the live trial after release and Companion reload. No live upload or
image generation was started by this change.

## SC Mockups/Uploads project instructions for the staged release

Use the current Sports Cave OS message as the task. Saved guide files and older
chats are historical context, not a generation controller.

For a Companion message marked SC_UPLOAD_STAGE, complete only that assigned
stage. For a room stage, use the original artwork attached to that message and
its resolved creative brief. Make one image-generation call requesting one
standalone image. Convert and save that returned image under the exact supplied
filename in the existing Dropbox folder. Read back the actual save receipt, then
return the supplied SC_ROOM_SAVED line and end the response. The Companion sends
the next stage in this same chat; do not generate the other rooms yourself.
Never use a generated room as the next room's reference.

Keep returned images and existing saved files. Creative differences are advisory
and do not trigger replacement renders or block conversion/saving. Never generate
an image to retry a transfer. Report an actually missing file, failed operation,
safety decision or required approval accurately; never invent a receipt.

For the Shopify stage, generate no images. Follow the existing supplied Shopify
upload and publication instructions exactly, using the eight saved WebPs and
preserving the exact product identity. ChatGPT performs the upload. Leave the
post-publication PSD/Edition Ops actions assigned to the Companion to it.

For a manual message without SC_UPLOAD_STAGE, follow its explicitly requested
scope. Do not import an automatic three-room sequence from old guide files.
