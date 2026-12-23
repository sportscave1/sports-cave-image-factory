# Reporting archive CSV projection

The Sent Reports page calls `get_archive` for its HTML preview, followed by
`archive_csv` for its download. The latter performed a second `SELECT *`,
transferring HTML/text snapshots and decoding staff JSON that the download never
uses. Both helpers retain their independent access and schema checks.

Phases:

1. Establish current deployed caller and owned task; reproduce against exact
   main a2f2912fee51540dace846ffc5df72a4d2889aef in the reviewed isolated Docker
   preview. A synthetic 25-staff, 5,000-activity archive contains 347,811 HTML
   bytes, 427,808 CSV bytes and 689,710 staff-JSON bytes. Seven unchanged-source
   samples establish a roughly 25 ms local PostgreSQL archive-plus-download
   workflow. These are synthetic workload measurements, not production timings.
2. Select only CSV filename/content for the second read. Preserve full default
   reads, byte-identical UTF-8 BOM downloads, fallback names, current permissions,
   missing-row errors, schema failures, parameter binding and fresh reads. No
   cache, query-count, schema, storage-retention, delivery or UI changes.
3. Repeat paired 0/10/5,000-activity reads, populated actual Streamlit readiness,
   access/failure/freshness tests, concurrency and soak, and strict desktop/mobile
   visual parity. Target at least 10% lower populated database workflow time,
   lower selected payload, and no material empty/small regression. Stop on any
   parity failure. Review cleanup and aggregate storage; delete no operational data.
4. Bind acceptance to the clean exact commit, fresh main and trusted guard.
   Use only the installed protected launcher, existing Render topology and fenced
   non-force publication. Verify terminal deployment/CI, revisions, health and
   permitted read-only Reporting behaviour. Revert the focused projection to roll
   back; no data migration is required.

Whole-OS selection and ownership evidence live in the local selection ledger.
Orders and shared upload dependencies remain read-only. Marketplace selector and
Meta country aggregation are completed/live and remain on cooldown.
