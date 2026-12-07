# Retained Companion speed work: current-main integration

The owner authorised publishing all unpublished Speed optimisation work on
8 December and confirmed that the separate AI assistant implementation is outside
scope. The daily 1am Sydney automation now explicitly requires this reconciliation
and tested GitHub/Render delivery, with failed safety gates retained honestly.

The existing daily repairs, including Morning Brief validation `0bd27a4b`, were
already in main and live on the primary, webhook service and SEO worker. Historical
Files V6 and Auto Editions V18 commits have equivalent separately published
commits (`7a51be7f` and `5c975544`). Original source task labels alone did not prove
unpublished code. No stale branch was bulk merged and no AI changes were selected.

The remaining implementation was retained in task `20261118-348cad3f`. It is
reconciled into owned RELEASE task `20261207-09bda566` from current main, preserving
the original owner's worktree. Later production fixes remain authoritative:
the 90-second renewable technical lease/heartbeat, immutable streaming publisher,
recovery fences, bounded image validation and checksum-verified cache are retained.

## Integrated behaviour

- The import checkpoint reserves the exact technical verification job in the same
  database transaction. A competing worker cannot steal the freshly imported work.
- One bounded local verification slot retains private links (copy fallback) to
  the already validated assets. The durable upload acknowledgement no longer
  holds the HTTP request open throughout technical verification. Completion still
  requires all original source, receipt, byte, pixel, ICC and ownership fences.
- Process loss, a full local slot or snapshot failure uses the existing durable
  recovery queue. Current leases remain 90 seconds with the existing heartbeat;
  no old five-minute lease implementation replaces production recovery.
- The companion retains accepted-but-verifying receipts and polls at most one per
  recovery scan, without re-uploading the package or starving normal work. Stale
  identity and failed verification retain files for review. Failed/idle transfer
  sessions are discarded without automatically replaying POST requests.
- Cloud verification obtains one fresh scoped folder inventory. Partial listings
  use exact-file reads for omitted assets; missing/ambiguous files and outages
  fail closed. Every file still matches ID, revision, path, size, checksum,
  geometry and ICC. Fresh publication may populate the existing bounded byte
  cache; cache copies are verified again before use.

The strict immutable publishing optimisation was already released in `99afad1d`;
its newer retries, conflict handling and streaming implementation are retained.
No schema, service, provider settings, quality/encoder/Photoshop generation input,
permission or customer data changes are required. Source deployment publishes the
helper package code; it does not silently replace an already installed Windows
helper. Older clients retain the server's durable completion path.

## Acceptance and release gates

Use the reviewed network-isolated Docker runtime, private PostgreSQL, synthetic
PNG/ICC assets and loopback transports. Required checks cover reservation races,
expired ownership, interruption/recovery, identity changes, complete/partial
inventories, outage/corrupt-cache rejection, original pixels/ICC, bounded workers,
private temporary-file lifetime, no duplicate transfers and current header UI.
The Windows DPAPI configuration contract is separately executed on Windows with
only a synthetic credential and a private pytest temporary directory.

Earlier broad historical checks reproduced nine failures on untouched main:
two adapter-specific privilege exception assertions, two obsolete display-cache
fixtures and five old manual Bulk Review fixtures. These are not new application
regressions. The privilege assertions are adapted to accept PostgreSQL's exact
permission-denied type as well as the legacy adapter. The selected verification
path uses native PostgreSQL and current display/header contracts; all broader
outcomes remain in local evidence and are not described as passes.

Measure five paired complete publication/verification workflows over the same
101 synthetic assets, actual image/ICC/hash validation and a labelled 10ms per
provider-call simulator. Compare cold and warm verification independently. Require
identical provider/source bytes, at most three upload workers, improved median
and no weakened validation. Simulated provider delay is not a live speed claim.

Release only the clean exact tested commit via `scripts/speed_release.py`, fencing
current main and preserving all existing Render identities and suspensions.
Verify terminal live SHAs, health and relevant read-only status views. Never send
real provider writes, restart processing, pair a helper or activate a queue as a
test. Today's immutable daily report is not rewritten or duplicated by this
separately requested catch-up release.

Local acceptance before the exact-commit rerun: 379 selected isolated tests and
eight subtests passed, including actual desktop/mobile header browser contracts;
the one platform-specific DPAPI test was deselected in Linux and passed separately
on Windows. Every preparation generation input remains byte-identical to main.
The five paired simulator trials used 101 assets / 8,811,175 bytes. Complete
publication plus verification median fell from 2676.457 to 495.706 ms (81.48%
less), cold verification from 2257.087 to 1240.185 ms (45.05%), and warm
verification from 1026.288 to 12.294 ms (98.80%). Publication/verification source
and provider bytes match; uploads remain 101 and concurrency remains at most
three. Combined verification removes 101 metadata reads and 101 redundant
downloads after publication, replacing them with one fresh inventory. Cold
verification still downloads every asset. These results include simulated 10ms
provider latency and do not establish live Dropbox or production completion gains.
