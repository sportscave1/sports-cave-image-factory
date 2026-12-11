# Companion 1.7.86 — submit subsequent stages in the owned chat

## Observed failure

Atley dispatch `63817155-61bc-4124-bc98-9f69ca7cc795` generated one Man Cave
image and saved it to Dropbox. The server confirmed its actual file receipt.
The Companion prepared the Office prompt and original artwork in the same chat,
but did not click the enabled Send button. Browser health reported:
"The companion could not reserve this submission."

This places the observed failure at the Companion's pre-Send permit boundary,
before ChatGPT receives the second prompt. No image-prompt change fixes this
boundary. The live rejection did not expose the individual failing condition.

## Change

The old permit required an exact match between MessageSender.url and the stored
conversation URL. A regression simulation reproduces the rejection when the
message context still names the initial project page or the same chat without
its display slug. Both variants failed before this correction.

For subsequent staged messages only, read the current URL of the exact owned
tab and require it to match the stored conversation URL. Accept a sender
context naming the original upload project or that same conversation. Retain
the top-frame, exact tab, exact stage, cancellation and durable Send checks.
The original Send-button click and acceptance checks remain unchanged. Initial
submissions, room prompts, original attachments and the Shopify prompt are
unchanged. This is a local fix, not a verified live recovery yet.

## Verification

- 85 Node upload/Companion checks passed, including three sequential rooms and
  the Shopify follow-up, project/canonical sender variants, wrong chat/tab/frame,
  cancellation and lost acknowledgements.
- The package completeness pytest passed.
- Updated the upload recovery test fixture to load the existing upload-stages
  module; its missing import also failed against the unchanged release worker.
- The separately selected `test_composer_search_focus.cjs` fails on its existing
  missing `mobileSearchButton` fixture variable, including against the unchanged
  release. It is outside this upload fix and is not counted as passing.

## Release and current attempt

Version 1.7.86 is prepared locally. No installed extension, live project
instructions, production records, Shopify products or saved images were changed
by this fix. Commit/push/release require fresh explicit approval under AGENTS.md.
Do not restart the initial generation merely to submit an already prepared
Office draft. After an approved release, reconcile the existing stage and chat
before resuming the trial; preserve the confirmed Man Cave output.
