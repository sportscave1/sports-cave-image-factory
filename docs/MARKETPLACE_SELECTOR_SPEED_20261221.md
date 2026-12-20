# Marketplace staff listing selector

The deployed administrator route calls marketplace_page.render_page, whose
Listings tab formats every listing label through a fresh scan of the same list.
At the store's existing 600-row bound, that is 180,300 identity comparisons per
rerun. A lookup local to each render removes the repeated scans. The first row
for each ID still supplies the label; duplicate options and ordering remain.
The selected listing is still freshly read through review_listing before any
detail, media or moderation action. No query, cache, permission, provider,
public catalogue, publication or UI changes are made.

Plan: measure all 600 options ready and opening the last listing; build a local
first-match index; compare complete labels/detail identities/input preservation,
status changes, immediate edits, failures and non-admin denial; repeat strict
desktop/mobile comparison; release only the exact committed candidate through
the installed protected launcher and verify existing Render plus live route.
Budget: at least 10% reduction in populated selector CPU, improved real render
median, no material small-list overhead or functional/visual differences.

The reviewed isolated fixture exercises real render_listings and Streamlit
selectors with synthetic store responses. It leaves all 600 options available,
opens listing 599, changes status and restores the list. Seven pairs, 80 varied
datasets, duplicate IDs,30 concurrent inputs and40 repeated calls check parity.
Store failures and administrator access have explicit contracts. Strict PNG
checks use fresh contexts; no masking/tolerance. Local raw results live under
output/daily-speed. This does not claim faster public photo loading or a matched
populated production gain. Rollback is the focused selector hunk.
