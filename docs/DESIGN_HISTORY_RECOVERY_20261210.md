# Historical Design Studio recovery — 10 December 2026

The original 17 stopped jobs were audited individually against saved chats,
Dropbox file identities, JSON handoffs and existing product mappings. A stopped
job is not evidence that its generation failed or that another product is needed.

## Queue defects corrected

- Receipt scanning excluded stopped jobs after one day. Late deliveries now remain
  eligible, excluding explicit cancellations and deferrals; scans remain bounded.
- Multiple edits sharing a source PSD overwrote each other in the receipt lookup.
  New edits carry their own job ID and selected source ID/revision. Replacement
  validates and preserves these fields; ambiguous legacy edits are not guessed.
- Repeated scans downloaded unchanged JSON repeatedly. A bounded cache reuses only
  exact freshly listed ID/revision/path/size identities, returns copies and never
  caches failures. Canonical PSD and JSON binding verification remains mandatory.

## Individual findings and recovery checkpoints

| Job (prefix) | Edition | Finding / checkpoint |
| --- | --- | --- |
| 96abf266 | Federer, The Art of Timing | JSON survives; its exact PSD ID is absent. Do not substitute another Federer edition. |
| 135b00c3 | Peter Storey | Failed composer handoff; same edition as 428c59e3. Recover only one artifact. |
| 2c7a31ea | Paul Langmack, True Blue | Later exact edition exists and is published. Reconciled to its verified stable PSD ID; no regeneration. |
| 5a9d4a21 | Joe Namath | Brief explicitly avoids duplicating existing Broadway Joe. Reconciled to verified existing published PSD. |
| 428c59e3 | Peter Storey | Generation output was moderation-blocked. No retry; preserved photographic-proof file has expired from chat storage. |
| d1c5c5c0 | Connor McDavid | Original chat correctly prevented duplicating The Heart of Oil Country. Reconciled to existing published PSD. |
| a9506019 | Messi, At Last edit | Finished staged PSD/JSON exist; canonical replacement was not completed. Selected source revision still matches. |
| 03704919 | Wings of Greatness refresh | Never submitted. Another staged edit changes the edition to Rise, Philly and must not be treated as this refresh. |
| 287dca6c | Jordan quote edit | Provisional photographic edit existed locally; selected source PSD now missing. No repeat generation. |
| a4fbdcbb | LeBron quote edit | Completed staged PSD/JSON exist. Actual edition-number change/render/restore check was explicitly unverified. |
| aa81f6d8 | Silver & Soul edit | Rejected generation, then disconnected workspace. Source is now a later published revision; preserve it. |
| 6a6b028a | Dougie Cochrane | Never generated; original chat stopped at demand research. |
| f19b2516 | Six for the King edit | Chat records a completed canonical replacement; queue receipt did not reconcile. |
| dc098ab7 | Same Jordan PSD, Rare Air edit | Staged result exists. Current canonical revision is later than selected source; do not overwrite newer work. |
| 840e843b | Allan Moffat edit | Completed staging, number test documented; blocked by former 150 MiB server limit. Current limit is 1 GiB. |
| c142f5a6 | Leeds, The Wait at the Bridge | No former generation; resumed original chat once with original receipt. Delivery verification pending. |
| f7babc08 | Nikhil Chaudhary, The MCG Chase | No former generation; resumed once. Assembled PSD verified in chat; Dropbox readback pending. |

The three published-edition reconciliations preserve the original database row,
prompt and recovery evidence under `design_history_recovery:20261210:<job-id>` in
app_settings. Updates required the exact original prompt hash, stopped state and
empty delivery path. No original JSON receipt was forged or reassigned, and no
Shopify product or ad was created.

## Validation

128 isolated Python contracts passed using disposable PGlite and a scrubbed
environment; 22 Node companion contracts passed. Canonical Render topology
validation passed. CI includes the historical recovery and replacement tests.

This report distinguishes diagnosis from verified recovery. Pending checkpoints
must not be represented as completed deliveries or print approval.

## Legacy collector compatibility

The LeBron quote PSD uses original smart-object layer 226 (`Generative Fill 5`)
and editable number 227 (`#041/100`), rather than the newer SC_EDITION names.
Replacement now supports an explicit `collector_source_layers` map in staging
JSON, only with a valid edit receipt bound to the selected source ID/revision.
Both names and non-negative distinct IDs must match actual visible layers in
the selected original and staging; the legacy plaque must remain a smart object.
Original number text, layer IDs, plaque kind, alignment, dimensions/profile,
backup, revision-checked write and readback requirements still apply. No fuzzy
layer-name matching or replacement of original collector assets is allowed.

The first recovery release is live as `eb5248cf620ffb3c9a8075c5b15ed00512643ff8`
([PR 79](https://github.com/sportscave1/sports-cave-image-factory/pull/79)), Render
deploy `dep-dcd226gjo6nc7394ilcg`. Health returned 200. Its historical scanner
automatically reconciled Federer, Leeds and Cochrane after their exact bound
Review handoffs arrived. Federer was restored under its unchanged file ID and
verified from downloaded bytes and saved PSD composite. The newer Jordan
`Rise When It Matters` PSD was preserved; its stale JSON was rebound and both
older edits explicitly reconciled as superseded, with original rows audited.
