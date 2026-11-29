# Review count refresh repair — 29 November 2026

The public OS widget and summary endpoint both returned 212 published reviews, including the newest Carol review. The live theme still rendered the saved 211 snapshot. Since the 27 November instant-mirror release, the product header only changed when the lower lazy gallery fetched its feed; visitors at the product title could therefore see an obsolete count indefinitely.

The existing widget now shares one summary-only updater per page, started when it connects. It refreshes the header and widget summary without loading gallery photos, repeats after 60 seconds while visible, catches up on visibility return, preserves the snapshot on failure and retries, and stops after the last widget disconnects. Existing gallery loading, styling, badges, moderation and collection transport are preserved. The current initial-HTML snapshot/histogram is 212 / 4.82, with 186 five-star reviews. New totals are supplied by OS, so the snapshot no longer prevents automatic updates. An offline visitor can still see the saved snapshot.

## “Amazing” investigation

All three new reviews have Shop app provenance. Shopify Flow's latest original Shop Review Published trigger input and output both contain Carol's body as `Amazing`, before the metaobject write. The active action maps `body | default: '' | json`, with no preset wording. All three private inbox entries contain `Amazing` and match the public OS feed. The import copies the provided body; it does not generate review text. Sports Cave's native title and body fields start empty. No `Amazing` default exists in its review code. No customer review was edited or deleted. This evidence establishes Shop as the upstream source; it does not establish whether customers typed the word or selected a suggestion in the third-party Shop app.

## Validation and release

Focused browser tests pass for canonical and exact minified release: immediate refresh above the fold, automatic future count changes, failure/retry, hidden-tab pause/resume, shared multiple-widget requests, teardown and unchanged original title/star styling. The three offline Shop decoder tests pass. Shopify validation accepts all three generated files when supplied with the actual live breadcrumbs and locale dependencies. Render topology and diff checks pass.

Live theme: 190889230643. Publish only the three files under `shopify/reviews/releases/20261129-auto-sync/`, using explicit filters and nodelete. Original files are retained outside Git in the task's temporary evidence directory. The downloaded live widget matches the prior canonical source after normalizing equivalent logical-assignment syntax; this release adds only the summary updater. No backend behavior or service configuration changes are required.
