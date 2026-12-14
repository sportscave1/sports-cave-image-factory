# Protected Home designs · Companion 1.7.114

The approved-title release was PR #135. This separate design protocol is off by default. It requires the exact client version, a paired desktop, the registered native host, an independently provisioned Ed25519 public key on the server, and a matching signed approval for one future job. No migration, queue replay or automatic publication is required.

## Release boundaries

- The 1.7.114 download builds on the repository's 1.7.113 package. The installed 1.7.112 also differs from 1.7.113 in Ads and upload scripts. Keep the running package intact until its owner has cleared that transition and the worker is idle. Do not mix package versions.
- Registering a native host grants the allowed Edge extension access to a local process. Obtain explicit approval for that access and confirm the matched version and extension ID first. The per-user installer is scripts/install_design_host.ps1. Stage builds in an empty directory for verification. Registration is separate. It pins the existing Companion origin and launches the fixed design host. Keep signing.key private. Configure only its public verification key as SC_DESIGN_PROTECTED_PUBLIC_KEY on the canonical service after a matched acceptance test.
- Test a disposable, authorised source through the paired extension and private Library before enabling normal work. Never use existing jobs to prove delivery. A missing server key keeps ordinary new jobs on the legacy path. Clients 1.7.112 and 1.7.113 continue with their existing workflow. An already enrolled job cannot be sent with a mismatched approval.
- For rollback, stop new approvals, let enrolled jobs finish, remove the public key and revert the matched client and server change if necessary. Retain signed records and completed files.

## One approved source per job

The trusted operator verifies identity, rights and availability of the exact source in the Studio project before queueing. Use design_protected_source.py with the future Home draft UUID or design recommendation identity, exact title, subject, original PNG, safe source reference and rights notes. The three required confirmations must be true. Do not use an unverified file, a synthetic likeness, an expiring secret URL or a chat-supplied approval. The approval is single-job. Create the matching job within one hour. Preserve the approval until delivery is verified, then archive approved.json separately before the next approval. The program never uploads the original to ChatGPT.

The supported input is one unrotated 2835 × 2004 opaque RGB PNG, already positioned for the canvas, with a separate full-size grayscale mask and background-only RGB plate. Each returned PNG is bounded at 24 MiB. The 18 November designs-canvas.psd is pinned by SHA-256. Do not substitute the Auto Editions print template. A changed master requires fresh validation. Multiple subjects, arbitrary scaling and additional layouts are outside this protocol.

The short prompt asks for the exact three job-named Library files. The native host rechecks the local photo, mask and plate hashes, original layer pixels, protection and mask, rendered composite, hidden template layers, plaque, editable number, geometry, profile, resolution and guides. Photoshop reopens a private copy and closes only that copy. The host signs the Dropbox content hash, size and exact Review metadata digest. The server selects a free PSD and JSON pair, persists that binding, uses create-only uploads and rereads both revisions. The normal queue scanner checks both identities again. New signed sidecars omit review verdicts and notes. Verified pairs show Delivered to Dropbox. Source permissions remain independently recorded. Older signed receipts retain their explicit flags. Update the server and Companion delivery script before the native helper.

## Reproduction

Run the focused queue, delivery, protected handoff and photo pytest modules with the disposable PGlite fixture, plus test_design_delivery_companion.cjs and test_morning_design_companion.cjs. On the supported workstation, SC_TEST_NATIVE_DESIGN=1 enables the two test_attested_upload cases using the read-only master, synthetic NFL and tennis stand-ins, native Photoshop, disposable SQL and a fake Dropbox provider. No production queue is exercised.
