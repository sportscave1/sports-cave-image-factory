# Upload companion recovery — 7 December 2026

Task: `20261207-upload-recovery`; owner: `codex-upload-recovery-20261207`.

## Observed live state

Both Twice at the Top – Joaquín Niemann Wall Art and Answer the Call – Roman
Kopylov Wall Art remain queued. The live Upload queue shows zero running, two
waiting, queue playing, desktop online, and no recent upload polling. Opening
Companion Queues → Upload queue returned “Desktop notified” but did not restore
polling during observation. Neither artwork has been verified as published or
mapped. No queued request was cancelled, reset, duplicated or marked complete.

The specific live exception remains unconfirmed. Render has no selected
workspace; its access workflow requires confirmation of Nathan's workspace before
reading service logs. A question is pending. Browser automation cannot open the
extension management page, so no extension reload or update was attempted through
an alternate browser surface.

## Local changes

- Restore the paired Upload alarm on worker evaluation, including MV3 restarts
  that do not emit startup or installation events. Restoration alone starts no job.
- Wake Uploads from visible OS pages every 30 seconds and on visibility/network
  recovery; release the page timer on navigation and restore after page-cache return.
- Coalesce cross-tab wake hints, authenticate the existing top-frame OS origin,
  and retain the existing single-tick guard and server claim authority.
- Read upload receipts independently of Orders health. Preserve interrupted
  sending as uncertain and never automatically resend the prompt.
- Save safe diagnostics for HTTP authentication failures, server failures,
  transport failures and checkpoint reads. Show fresh/stale upload diagnostics
  in the existing browser connection panel without logging credentials or content.

These changes address demonstrated recovery gaps, not a proven explanation for
this particular live outage. They cannot guarantee that providers never fail.

## Validation

67 offline Node checks passed across upload recovery, cancellation, deadlines,
origin validation, worker lifetime, reference verification, reconnect, queue wake,
Designs, Orders and Inbox fixtures. Includes missing-alarm restoration, concurrent
wakes, unpaired profiles, Orders health read failures, repeated HTTP failure
recovery and retained uncertain receipts.

An expanded check found two separate limitations:

- `test_companion_status_polling.cjs` expects 15-second idle polling but the
  unchanged base uses 4 seconds. Reproduced with both files extracted from HEAD.
- `test_staff_lightweight_ui.cjs` could not run because Playwright is not installed
  in this worktree. It covers unchanged PSD-open UI.

No live preview, production deployment, Git commit or push was performed. The
installed extension reports 1.7.70 while this approved source base is 1.7.69.
Integrate with the current companion changes before packaging; do not replace
the installed extension with an older full package.

## Remaining work

Read the live upload poll errors after workspace confirmation, resolve the actual
cause, integrate and validate the repair against the current extension, then
recover both queued jobs through their existing receipts. Verify each complete
Dropbox package, live listing and original PSD mapping before reporting success.
