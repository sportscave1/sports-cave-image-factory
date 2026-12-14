# Manual Home designs

Home displays the four daily design positions unchanged. The owner can expand
the next **+ New** row, fill all four fields and save. Expand a saved title to
review its hook and multiline details or edit it. Save never queues a job.
Manual entries have no verified product handle, so Create Ad stays on eligible
daily entries. Ad navigation and publication do not touch drafts.

The owner dashboard uses GET and same-origin POST at
`/ops/home/manual-designs`. Read returns `drafts` in stored order. POST accepts
`action=create` and the fields below, `action=update` with id, revision and the
four replacement fields, or `action=enqueue` with id and revision only. Stale
edits return 409. Reload Home to check changes from other sessions.

## Dot

The existing connected tool inventory lacks manual draft actions. After release,
refresh the Sports Cave CRM connector tools and obtain separate owner OAuth consent
for `designs:draft` on the existing hosted connector. No existing token or brief
permission authorizes this operation. Only use it on explicit request.

1. Call `create_home_design_draft` with `request_id` (fresh UUID), `title`
   (1–160 characters), `hook` (1–400), `market` (Australia, USA or Canada)
   and `details` (1–10000). Reuse the UUID and exact fields on retry.
2. Check `queued=false` and `draft.id`. Call `get_home_design_drafts` with
   `{}` and match that id and all fields in `drafts`. If uncertain, report
   the outcome as unknown and check Home before starting another request.

These actions cannot edit, queue, publish or create ads. The dashboard and CRM
both check active owner access. Existing scheduled brief inputs are unchanged.

## Storage and recovery

No migration or Blueprint sync. One locked JSON array in
`app_settings.home_manual_designs_v1` (the setting key is `home_manual_designs_v1`)
keeps the list separate from dated editions. Queueing locks the desktop then
the setting, checks the revision, inserts the ordinary Design Studio job with
the stable draft UUID and reads back the matching manual receipt before removing
one item in the same transaction. A persisted Pending job is accepted. A missing
receipt rolls back the transaction. A lost HTTP response leaves the visible row
until reconciliation. Retry the same row to read the receipt without restarting
the job, or reload Home. Reverting the feature commit hides the list without
deleting saved data or undoing accepted jobs.

Run `python -B -m pytest -q tests/test_home_manual_designs.py` with the existing
disposable PGlite fixture, Chrome and Playwright. The tests use synthetic data.
For live verification inspect the deployment revision and health, then open
owner Home and check the row numbering without submitting anything.
