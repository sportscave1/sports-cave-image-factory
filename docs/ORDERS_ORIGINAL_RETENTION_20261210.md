# Original retention and failed fulfilment handoffs

Seven new units (allocation IDs 1187–1193, orders SC3713 and SC3714) stopped
after successful numbered-JPG generation. Five already had saved artwork in
their existing supplier drafts; two were still empty. Two older attention
badges are separate deliberate holds: shipping review for SC3365 and an Inbox
customer request for SC3689. An older cancelled supplier order, SC3607, also
remains excluded from automatic resubmission.

## Cause and evidence

The supplier picker exposed an unchecked **Also save to library** checkbox
(`save-to-library-checkbox`). The companion previously attached the file without
checking this control. These five uploads therefore produced temporary
transform URLs rather than persistent image-library assets. A complete read of
the 1,486 account assets found none of their unique receipt filenames.

Each saved source was a supplier transform with a 24-character identifier. Its
redirect pointed into the supplier's exact temporary Azure storage account.
That object's metadata named its original temporary JPEG; every original
returned HTTP 404. The surviving transformed JPEG had different encoded bytes.
Neither matching dimensions nor this metadata can establish the archived JPG's
checksum. Repeating the old asset lookup could never verify those files.

The temporary Azure redirect includes a versioned read-only SAS query (`st`,
`se`, `sp=r`, `sv`, `sr=b`, `sig`, and optional `versionId`). Recovery keeps
that exact signed URL and validates its fields in addition to the fixed host
and temporary UUID path. It rejects duplicate, unknown, write-permission or
malformed parameters before fetching storage. A bare-URL-only validator was
found to refuse the real redirect and was corrected using this observed shape.

On the six-item draft, independently saved items then required each other's
successful readback. The initial missing-original failure caused the subsequent
`Changed sibling artwork has not passed its own Save verification` failures.

## Change

Companion 1.7.77 advertises retained-original support. Every new supported live
artwork plan requires the picker checkbox to be positively checked before
upload, and again immediately before dispatching the file. Selection captures
the persistent original's UUID from the exact named tile and matching supplier
thumbnail. Current tiles have positional labels (`image-library-tile-0`), so
their identity comes from the identical original UUID on every rendered
thumbnail, with exact caption and dimension checks. Legacy UUID-labelled tiles
must also agree with their thumbnails. A temporary ID, ambiguous state or
missing control stops before Save.
When automatic attachment closes the picker before a tile is observed, the
server instead reads the complete library for one exact handoff filename,
GETs that canonical original UUID and applies the same fresh metadata and
complete-byte verification. Missing, duplicate or changed originals cannot
consume the permit. No browser identity hint is itself proof.
The capability is retained in the durable handoff outbox and its desktop scope,
so slow background planning cannot silently downgrade the required Save check.

The Save endpoint accepts this identity only for an ordinary artwork handoff.
The server independently GETs that asset and verifies its filename, byte count,
JPEG MIME type, dimensions and complete archived SHA-256.
The individual asset GET omits `sizeBytes` in the actual supplier schema.
Its original-file stream therefore supplies the authoritative byte count as
well as SHA-256; an explicitly returned conflicting size still stops Save.
The same rule applies to subsequent readback of a pinned original: a missing
GET size requires a successful complete original read and cannot fall back to
metadata-only verification. Existing saved artwork reconciles without replaying
its already consumed Save.
Saved receipts stopped by the older missing-size metadata check are eligible
for backed-off read-only reconciliation only with their canonical retained UUID,
pre-Save retained checksum, and companion checksum matching the archived source.
Fresh readback still verifies the entire source, draft, placement and original
bytes. This migration grants no additional Save or submission authority, and
does not convert a checksum mismatch into an automatic retry.
The same retained proof permits read-only recovery while a sibling's product or
Save verification is pending, so a temporary dependency stop cannot strand an
already saved item after the sibling completes. It grants no repeat Save.
It rechecks source, draft and execution ownership after the download, then consumes the existing
single-use permit. The pinned asset identity also removes repeated full-account
library scans from that upload's later readbacks.

Recovery of a previously saved temporary image requires an explicit owner
Reset. It must be at least two minutes beyond its consumed Save, with unchanged
source/checksum, full-image placement, no submission/certificate completion,
and supplier provenance proving the temporary original has expired. The final
reset transaction rechecks the precise image and full business state, preserves
the old unverified receipt, and authorises replacement of that same unpaid draft
item. Expiry alone never marks artwork verified or grants a new Save. Charged,
submitted, shipped, customer-held, changed or unrelated items retain their gates.

The incident recovery uses existing allocations and archived JPGs. It creates no
replacement supplier orders or new edition numbers. The normal whole-order QA
and submission workflow remains responsible for completion.

## Validation

Synthetic tests exercise the temporary default and React state transition,
retained tile identity, exact-byte verification before Save, source/draft changes
during that verification, single-use permits, rejected cross-kind receipts,
trusted-storage provenance, expired versus present originals, explicit reset
history, and concurrent business changes. The tests run offline with disposable
PGlite state; production diagnostic reads are separate from these tests.

The isolated task starts from live revision
`105088038f4343af6bbff602a992cde1a15f924a`, preserving the earlier sibling
readback, execution, submission, recipient and review-speed repairs.
