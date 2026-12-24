# Saved article review revision reuse

The deployed Blog > Article review panel calls `seo_phase1.valid_decision`.
Each matching review-history row previously serialized the same full article
again. The lookup now derives its existing revision once, lazily after the first
matching row exposes a revision. It still scans all history and selects the last
matching decision. Separate calls observe all record/history edits. No persistent
cache, hash-format change, provider call, database write, retry or UI change.

Run `scripts/verify_seo_review_speed.py --id <owned task> --owner <owner>
--baseline <exact base SHA>` for network-isolated acceptance. It measures seven
paired complete lookup workloads and the actual Article review renderer with
200 synthetic articles and 20 history entries per article. Warm rendering uses
already loaded synthetic state; network/provider/database latency is excluded.
Fresh desktop/mobile contexts verify controls and strict pixel/text parity.
Existing private-proof, owner/conflict and decision tests execute with synthetic
local persistence inside the isolated container. No live decision is saved.

The old Worker summary is no longer a navigation target. Its aggregate timings
are not evidence of a deployed workflow gain. Lookup batch timings are reported
separately from the deployed single-selected-article renderer. Raw fixture data,
logs and frames remain local. Revert the focused valid_decision hunk to undo.
