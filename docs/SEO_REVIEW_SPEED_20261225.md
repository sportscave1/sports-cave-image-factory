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

Current-main Home CI separately failed its manual-form browser contract. The
unchanged failure was reproduced offline. The manual scenario supplied an old
brief lacking four design recommendations, so its fifth Add control never
mounted. The synthetic fixture now uses the existing current-schema edition
and captures its mode before background reads. Its intentional first-read
failure remains. The exact test-owned server is killed only after normal
termination exceeds its existing ten-second cleanup deadline. All selectors,
interaction deadlines, single-save and reload assertions remain intact. Home,
Design and Companion runtime files are unchanged. The affected three browser
contracts run inside the same isolated acceptance; bundled Chromium replaces
only the installed browser channel for that environment.
