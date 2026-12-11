# September 24 upload room prompts restored

Owner instruction: restore the working September 24 three-room workflow and
remove creative-quality publication blocks. The automatic ChatGPT upload now
uses the three historical image_factory.LIFESTYLE_PROMPT_SPECS at commit 8ff097ca:
Man Cave (2198 characters), Office (2222), Living Room (2552). Historical source
strings are retained verbatim and pinned by SHA256 regression checks.

The execution copy binds the original supplied product for every call instead
of chaining through the last generated room. It preserves source orientation
rather than forcing every product to landscape. These are reference/geometry
safeguards; September's room, wall, lighting, glass and camera wording is restored.
One standalone room per call, three rendering jobs per new attempt. All three
returned images continue to conversion, saving and Shopify; creative differences
are advisory and cannot emit a generation blocker. Actual missing files, failed
provider writes and tool safety/approval decisions still require honest handling.

The V6 master, room randomization, saved bedroom substitutions and later shared
collector/physical-rule expansions are excluded from this automatic handoff.
The restored image-generation section is about 11k characters including the
three prompts and execution instructions, replacing the later expanded generation master in the observed Atley handoff. Each visual call is below
2800 characters. Current Dropbox, Shopify identity/publication, PSD mapping,
Companion readiness and automatic Speed protection remain in place. Earlier
saved files are retained. No new rendering or product write is executed by this
repair itself.

## What changed since September

- September 24: three independent default prompts in image_factory.py. Office
  and Living Room directly specified their rooms, different walls and angles.
  The later Product Uploads master/automatic handoff modules did not yet exist.
- October 8 onward: scene variations and camera selections, including bedroom
  choices in the Living Room delivery slot.
- October 19: Product Uploads V6 master and unified automatic generation.
- October 21: shared collector/man-cave styling across all three rooms.
- November 16–18: integrated Dropbox/ChatGPT/Shopify/Companion handoff, original
  attachment transfer and recovery/checkpoint orchestration.
- November 17: shared photographic, glass and no-plants/greenery creative rules.
- December 10–11: mandatory visual-review pending states and a three-render
  budget made aesthetic failures block publication. Prior-attempt inventories
  added recovery work; those were removed in PR120 before this restoration.

This is a comparison with repository defaults. Historical live saved overrides
and the exact provider/model configuration on September 24 are not available.

## Observed Atley failure

The fresh attempt produced three separate generation IDs but three lounge-like
images. The first request returned an explicit non-empty-prompt validation
message before rendering; its bounded retry then returned an image. The later
outgoing provider prompt/reference arguments were not recorded, so their exact
cause cannot be established from the checkpoint. The stored handoff did contain
separate Office and bedroom instructions. The publication stop was conclusively
caused by our mandatory creative-QA instructions, not a moderation rejection.
Tests of text composition cannot prove the next provider output's room quality.
