# Upload polling admission and reconnect

Task `20261130-cbf96bb9`, owner `codex-upload-waiting-20261130-19982b2d`.
The user authorised diagnosis, improved upload reliability and a live release.

Production evidence on 30 November: Cutter Gauthier and Broc Feeney uploads were
still at stage 0, no active upload existed, upload starts were enabled, and the
paired desktop's shared heartbeat was six seconds old. Render logged HTTP 503
for `/api/staff-product-uploads/tick` and “Companion polling is busy; retry the
saved event shortly.” Upload claims shared two process-local admission slots
with unrelated design, ads and order work. The general desktop heartbeat could
therefore appear healthy while upload polling made no progress. This proves
poll-admission failures; it does not prove every waiting interval had that cause.

Changes:

- Upload claims have a dedicated single admission slot, using the existing
  transaction-local lock/statement deadlines and existing claim locks. Shared
  workflows retain their original capacity. The slot covers only the claim
  transaction, never Photoshop, Dropbox, Shopify or mapping work.
- A successful authenticated upload poll records its own heartbeat in the
  existing `app_settings` table. Read-only status distinguishes a paused queue,
  an offline desktop, a connected desktop with stale upload polling, and a queued
  job waiting for the upload slot. No new table or migration is required.
- The Upload queue page uses the existing paired extension's supported wake
  bridge immediately and every 30 seconds while visible. It restores the existing
  alarm and requests the existing queue tick. It sends no prompt, token or product
  data, creates no separate uploader, and grants no new permissions. Same-argument
  rerenders do not create duplicate timers; mode changes and page unload dispose
  of the timer. Original enqueue wakes remain one-shot.

The backend still controls play/pause, actor pairing, exact task ownership,
single-job claims, dispatch identity, uncertain send receipts and publication/
mapping verification. Waking a paused queue does not enable starts. No job is
marked complete merely because the wake bridge responds. An asleep/offline
computer, revoked pairing or unavailable provider still requires recovery and
must not be reported as successful processing.

Validation: 49 focused Python tests passed across staff queue, queue controls and
gallery; the final heartbeat/admission cases passed again after fixture cleanup.
Two Node tests execute the actual gallery component with synthetic messages and
clocks, covering repeat wakes, no overlapping wake, hidden pages, disposal and
one-shot compatibility. JavaScript syntax, diff checks and Render topology pass.
All tests use synthetic data and disposable PGlite; no production credentials
or live artwork are used in development. The existing installed extension's
`os:wake` protocol is reused, so this release requires no extension installation.
