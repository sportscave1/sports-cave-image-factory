# Recovery & Fix

Companion → Recovery & Fix shows the last Sydney heartbeat, five independent feeds,
open incidents, and the last 20 outcomes. Administrators can pause new fixes
without pausing the underlying queues. An already submitted push cannot be recalled.

The Windows task SportsCave-RecoveryFix runs as the signed-in desktop user.
It contacts only the existing Sports Cave OS app every 20 seconds, plus release
checks. No extension update or new Render service is needed for monitoring.
Windows sleep, network loss, or signing out interrupts polling. After 90 seconds
the page shows the monitor as offline. A missing feed cannot verify completion.

## Detection

* New explicit failures are eligible on the first successful poll. The first
  installation ignores historical failures older than ten minutes. Active work
  is observed even when it started earlier.
* A confirmed Ads “Needs attention” stall is eligible on the first poll.
  Ads already observed the same message and saved conversation for three
  minutes. An ordinary generation in progress keeps its normal timeout.
* Persistent error signals get 60 seconds. Disconnected desktops with work get
  90 seconds. The available head of an idle queue gets three minutes.
* Unchanged running checkpoints get ten minutes for Uploads, twenty for
  Designs and Ads, and thirty for Auto Editions. Heartbeats alone do not reset
  these timers. Transfer percentages and real step changes do.
* Manual holds, moderation, user cancellations, approvals, and scheduled
  backoff are respected. A queue pause stops new fixes for that lane.
  One Codex investigation runs at a time. An ambiguous dispatch times out for
  inspection instead of launching a second copy.

## Orders

Orders reports the allocation number, processing stage and recognised technical
errors. The existing signed Windows poll checks for failures independently of
the browser header. A capable desktop opens an isolated Codex investigation. For a reproducible
software defect it can prepare a local repair and synthetic regression for review.
The controller never publishes an Orders repair or retries an order.
Repeated writes of the same failure do not open duplicate investigations.
Normal supplier readback delays use the existing retry schedule. A diagnostic
cannot reset a draft, repeat an upload, approve artwork, submit, pay or release
code. Check the order journal for the final supplier and certificate receipts.

## Staged Ads recovery

For a confirmed stall the desktop asks Codex for a read-only diagnosis. A
signed resume decision allows Edge to inspect the original job for up to
15 minutes. Only messages 2–4 with a proven failure before reserving Send
can proceed. Edge requires the original tab, saved chat, previous completed
image and stage journal. It checks the editor again at the Send boundary.
If a refresh kept just the exact generated instruction for an image, Edge
can rebuild the missing files from the saved stage. Edits, partial attachments,
unconfirmed sends, visible dialogs and rejected images block this path.

The installed split companion loads the Ads journal from
`group-upload-stages.js`. Keep its tab ownership and other local adaptations
when updating it from `upload-stages.js`. Refreshing the Ads worker alone
does not replace an already running chat content script. A worker waits for
the chat to report support before touching a restored draft. Verify recovery
by checking subsequent messages and the original posting receipt. A Codex
decision by itself does not indicate completion.

## Repair boundary

The server sends a bounded history with job IDs, times, stage, progress,
recognised diagnostic phrases and codes. It omits prompts, titles, URLs,
unfiltered provider text, and credentials. The desktop activates Codex and
submits the report via its CLI in Sports Cave OS AI worktree. The controller
assigns a new Studio checkout and asks Codex to edit only that checkout.
It keeps the normal sandbox and requires a new regression, focused tests,
topology and Studio checks, a matching tested Git tree, a current incident
and unchanged live and main revisions. Only listed workflow modules and
focused new tests may ship automatically. The controller never force-pushes.
A failed check leaves the worktree for review.

Only the live revision reported by the application permits post-release
recovery. The controller may invoke the matching Edge extension's Reload
button when the monitored browser queues and Orders are idle. It backs up
changed files and rejects drift. It does not restart Edge or click Send.
A guarded retry can retrieve design delivery from its original chat,
resume a reconciled upload mapping, observe the same ad posting or collect
from the saved ad chat, or invoke an existing mapped preparation repair.
Unsupported resets and uncertain submissions need review. Only the original
queue's completion state closes a job as verified.

## Release checks and desktop handoff

The desktop starts Codex with the AI project and a dedicated Studio checkout.
It sends the case through standard input. The CLI uses a standalone environment
so a desktop test cannot inherit another session's runtime handles. Normal
sandbox restrictions remain active. A launch receipt records the Windows
request. The structured Codex answer records the outcome.

Staged design edits awaiting revision verification need review. Their PSD and
JSON receipts do not confirm replacement. They cannot trigger an automatic
replacement or block an unrelated idle Edge update. The report extracts HTTP
codes from explicit status markers and ignores bare transfer byte counts.

The controller serializes signed calls. It retries temporary gate failures
with fresh signatures and checks main and the live revision before pushing.
After a lost Git response it reads the remote branch before trying again.
For an unchanged running job flagged for inactivity, a wording change alone
can reset the detection timer without invalidating a tested release. The
stricter retry gate still applies. The local release.json records tested,
pushed and live milestones. A live
revision and a completed customer workflow are separate outcomes.

On this desktop the extension uses split workers. Before pushing an Edge fix
the controller checks the active filename, applies only uniquely matching
changes and runs a syntax check on the adapted file. It checks the job,
revision, browser queues and Orders again before installation. It backs up
the original files and invokes Reload only for the matching extension ID,
name and version. If the checks time out or the installed code conflicts,
the incident stays open for inspection. An Edge invocation receipt confirms
the request. Queue completion still requires the original job receipt.

## Isolated live exercise

A fresh local request bound to a specific deployed commit can exercise the
signed handoff once. The controller reproduces an invalid completion decision
in memory. The synthetic incident goes through detection and Codex in a new
Studio checkout. Only two new test files are eligible for the exercise push.
The controller independently checks the corrected behaviour before publishing.
The fixture paths must be absent at the start, so the completed exercise cannot
be replayed over existing files. It never retries a customer job.

The exercise starts a separate, unpaired Edge profile. It copies the installed
extension source, binds the copy to its own directory ID, and adds a one-use
startup check. After runtime.reload(), a second worker must confirm the nonce.
No pairing data is copied. This verifies extension restart in isolation and
does not operate the paired profile's Reload button.

## Operations

The Windows account's %LOCALAPPDATA%/SportsCave/RecoveryFix directory contains
health.json, the DPAPI-protected private key, the offline PGlite test dependency,
and one local receipt directory per incident. Keep these local. Rotate or revoke
the device by replacing or removing the enrolled public key in recovery_companion.py
and releasing the change. No other companion uses this key. The signed endpoint
rejects expired and replayed requests. Its state is stored in two app_settings
keys, recovery_fix:v1 and recovery_fix:enabled.

To stop the monitor, disable and stop only SportsCave-RecoveryFix in Windows
Task Scheduler. Retain the installed runtime and receipts. Pause fixes before
maintenance. Check for an in-flight release before stopping a process.
Re-enable and start the same task to resume. Never manually replay a receipt.
