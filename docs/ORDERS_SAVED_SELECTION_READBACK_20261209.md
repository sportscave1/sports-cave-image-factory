# Saved artwork after a sibling product selection

The Messi item in SC3702 stopped at readback after its Save permit was consumed.
Its baseline still contained a blank Ronaldo item, while Ronaldo's separate
product selection and artwork Save had already been verified. The remaining
business difference was `items[4].sku`. Existing sibling verification advanced
only artwork and fit, so the legitimate product selection stranded Messi.
Fresh supplier readback also showed that Messi had no attached artwork. The
earlier business mismatch hid this missing-Save result.

Post-Save readback now checks the existing unique sibling product receipt before
advancing that sibling's product fields. It requires an independently permitted
and verified blank-to-mapped selection, the original blank item, current source
and variant validation, and the exact selected SKU. Existing artwork readback
then independently verifies the sibling's original asset bytes and full-image
fit. The original upload baseline and consumed Save permit remain unchanged.

The existing read-only recovery loop also considers these product-field
differences. Eligibility grants only another verification attempt; it cannot
issue a Save, upload, reset, create an order, or bypass submission QA. Customer,
shipping, quantity, charges, source identity and pinned currencies remain strict.
If readback confirms no artwork, the existing bounded missing-Save recovery
uses the same sibling proofs. It still requires two identical empty supplier
observations at least 30 seconds apart and verifies any reusable library JPG's
metadata and bytes before atomically retiring the old token. Only then may the
same item receive one fresh, single-use handoff. Delayed or unexpected artwork
prevents this recovery.

Prodigi's current v5 asset list omits `url`; the existing reusable-JPG path
therefore raised `KeyError` even when its metadata matched. When the list omits
the URL, recovery now GETs only that exact validated asset ID, rejects a
different echoed identity or missing original, and verifies the original bytes
with the existing supplier-host and checksum checks. Unavailable or mismatching
originals leave the consumed permit fenced and recovery deferred.

Synthetic regression coverage in `test_prodigi_saved_readback_incident.py`
exercises immediate completion and recovery of a stranded receipt, plus failed
selection proofs, source and asset changes, and business changes. These tests
already belong to the required complete Orders release gate.

## Beckham source repair

The mapped Beckham PSD had two image layers and no editable text. The edition
number was baked into its embedded JPEG. This was a source-format failure;
Companion correctly refused to assign a new number to the flattened artwork.

A staged native Photoshop repair retained both original layers, restored the
editable Cinzel-Medium number from the matching layered master, and added a
plaque limited to its actual badge bounds. Native renders prove zero changed
pixels outside the number field. The repaired PSD passes normal role detection,
retains its tagged sRGB profile, 7016 x 4961 canvas and 300 dpi resolution, and
renders the allocated #091/100. The original PSD backup is retained outside
Dropbox. The existing mapped file identity is preserved; normal replacement,
durable preparation, technical checks and numbered-JPG generation must pass
before supplier preparation proceeds. No allocation or certificate is changed.
