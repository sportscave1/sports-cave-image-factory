# Existing production recovery

An order can enter Prodigi production outside a successful Companion handoff.
Previously, its old preparation failure remained visible because passive status
tracking required a Companion submission receipt. Reset correctly refused to
edit a production order, leaving no way to reconcile that stale failure.

The status worker now performs one bounded read of an eligible stopped order.
Reset uses the same observation path if its supplier read already shows
production, partial shipping, shipping or completion. Both paths require the
saved supplier order/item, Shopify order/line reference, single-unit quantity,
mapped SKU/frame and an attached image. A concurrent Reset or worker advance
invalidates a passive observation.

The previous record is archived. A distinct `observed_external` submission
receipt and supplier-wide fence prevent another upload or submission. The UI
shows the real supplier status and removes Reset. Existing artwork and supplier
settings are untouched. Later status reads must retain the pinned identity and
artwork assets. Drafts, holds, unknown references and missing artwork remain
unresolved; network failures retain the original failure with a bounded backoff.

This observation does not prove the numbered image bytes or historic automatic
QA. It clears no checks as passed, issues no Save permit, and cannot start a
certificate upload or mark the OS order Complete. The customer certificate
remains unconfirmed unless the existing independent flow already confirms it.

Companion remains 1.7.69: this is a server/status presentation correction and
requires no additional extension reload. Offline regression tests cover Reset,
passive discovery, wrong/ambiguous identity, a changed source, racing recovery,
submission fences, outages and the prohibition on repeat submit/certificate.

## Independent certificate recovery

SC3604's Bathurst One-Two Finish, allocated 34/100, reached production through
this observation path with no certificate record. Tracking correctly excluded
supplier replay, but no independent job picked up the missing certificate.

The submission worker now also drains a separate certificate-only phase, even
if its normal submission check fails. An active authorised owner is required.
One durable lease shared with status tracking reserves each eligible external
production unit. Fresh GET readback must match the pinned supplier item, order
reference and assets. The current allocation must retain its exact order/line,
product, variant, ordinal and edition identity and remain valid and uncancelled.
The selected certificate row must match that allocation before the existing
idempotent PDF/account upload runs. A fresh allocation check precedes completion;
compare-and-set persistence protects any intervening workflow change.

Only confirmed PDF and account/metafield sync marks the certificate Complete.
Supplier status remains independently In production/Submitted; historical print
QA remains unconfirmed and no QA dispatch row or check is manufactured. Passive
tracking remains GET-only. Failed uploads back off; interrupted leases expire and
retry through the same certificate job without repeating supplier fulfilment.
The Orders certificate column uses this independent completion receipt and the
existing authenticated certificate viewer. No extension reload is required.
