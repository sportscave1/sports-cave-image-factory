# Recovery of a revised mapped edition source

SC3621, allocation 1073, edition 62, was stopped before JPG generation. Its
approved preparation pinned the October Dropbox revision, while the same mapped
PSD had a November revision. Fresh authenticated metadata showed the same file
ID and content hash. The strict source-revision check correctly refused to use
the old preparation; no supplier artwork was uploaded from that stale pin.

The recovery gap had two parts. The existing source-update queue deliberately
excluded catalogue designs with priority zero, even when a new allocated order
needed that design. JPG admission then turned the source error into a terminal
generic Repair journal, so it never attempted recovery again. Discovery already
had the current file metadata, and Companion was connected and idle.

The repair queues the existing pinned-source replacement workflow. It retains
the prior approved generation and issued number until native preparation,
independent pixel checks, durable uploads and technical validation complete.
Revision equality is still required by `confirmed_job`, even when the source
bytes are identical. No approval or upload receipt is copied or invented.

Order intake now recognises only the typed source-change error. Under existing
administrator authority, it revalidates one assigned, valid ordinary allocation
and its unique existing mapping before and after a fresh external metadata read.
It honours mapping holds, manual cancellation, owned leases and existing supplier
preparations. It promotes only the selected design and delegates to the existing
replacement guards, rolling back priority if those guards cannot queue work.
An already queued or active replacement for that exact source is reused.

The journal stays Repairing while that source is being prepared. Fresh JPG
generation still runs all existing source, layout and allocation checks before
fulfilment. A legacy generic Repair is rechecked only when its separate active
failure record proves the exact known source-revision error. Other review states
are preserved. No desktop protocol, source PSD, mapping or issued allocation is
changed by this code.

Restarting the affected source exposed a second error in the earlier memory
optimisation. Production uses Pillow 10.4, while the development environment
used Pillow 12.2. Explicitly closing a PNG inside its own image context caused
Pillow 10's context exit to close an already-closed sentinel, raising
`Operation on closed image`. The valid locally prepared package was retained.
Image verification and rendering now use `contextlib.closing` so each decoded
image is released once, without that extra image-context exit. This preserves
bounded strip comparison and every pixel/profile proof. Tests reproduce the
production cleanup contract, including a genuine mismatched-pixel rejection.

Regression coverage uses synthetic mappings, orders and disposable PGlite. It
includes deferred designs, unchanged and changed source bytes, duplicate queue
requests, native claims, metadata-read races, stale inventory, supplier work,
certificate frames, cancellation, holds, permissions and manual source states.
The Orders QA release gate includes source recovery and compositor/package
verification, and runs when those compositor files change. Deployment
uses the existing canonical services after the required checks and fresh owner
release authorisation.
