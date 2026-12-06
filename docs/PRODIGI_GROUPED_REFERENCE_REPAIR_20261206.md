# Grouped-copy reference recovery — 6 December 2026

Monitored recovery confirmed both grouped orders could use their fresh single-use
Add permit and independently read back exactly one new blank item. The next step
revealed another error in the 5 December workflow: it attempted to PATCH the new
item's `merchantReference` to `SC-unit-<allocation>`. Prodigi's current
[v5 item update contract](https://www.prodigi.com/print-api/docs/) has no such
update field. The stopped SC3654 intent never matched the expected reference.
The workflow correctly refused to repeat an uncertain edit.

Supplier-created items already expose their own references. Preserve these and
pin each unique existing reference, exact item ID, allocation, ordinal, original
source hash and supplier root in the existing audited binding. Send only the
documented `quantity: 1` change for the original grouped line. Reject absent,
blank or duplicate supplier references before any quantity write. The adapter
now rejects every item-reference PATCH, including the old SC-unit form.

An old reference intent can be retired only if it exactly names a recorded new
copy and a fresh independent read proves the complete supplier draft unchanged
from the saved intent. Preserve the old intent and failure in history. Customer
holds, source/allocation changes, artwork, reset, submission and quantity intents
remain fenced. No Add is replayed and no quantity intent is retired. The normal
one-use quantity edit and independent readback still run afterwards. A blocked
draft does not prevent examining the next eligible stopped reference intent.

Two integration regressions failed against the previous release: the supplier
contract rejected its reference PATCH, and the actual durable dispatcher could
not recover the stopped intent. New checks also cover concurrent Reset, changed
source/business state, retained unique references, missing/duplicate references,
and loss of the quantity acknowledgement. These use synthetic providers and
disposable PostgreSQL. Live quantity readback and per-edition uploads remain
required after release; passing these tests alone does not establish fulfilment.
