# Scheduled publishing and Design Studio delivery — 11 December 2026

## Verified findings

- Restored the hosted-home-brief-reliability checkout at its original path from
  `refs/codex/snapshots/9d08cc1aee840bdd49ce719137dd8f7a542da178`
  (`4163bed69fa7b4482cf0037a03ea4a21a37c22b4`). Its Git status is clean.
  The daily-brief-upgrade checkout also exists and is clean at `16125f0c`.
- Enabled `core.longpaths=true` in the shared repository and global Git settings.
  The archived checkouts now materialize successfully, including the historical
  accidental PowerShell-command filename. No archived history was rewritten.
- Canonical Render app is live at `983b912ea242f4f96d7cf293d3aa79cffbf1d54e`,
  deploy `dep-dcdbbcdg1s2s73ddg89g`. This exact revision is the repair baseline.
- Today's Sports, Meta and Design Refresh publications are verified and match
  their submissions. The hosted worker also completed SEO. Logs show Meta at
  05:00, Design Refresh at 05:16 and Sports at 05:29 Sydney; reconciliation was
  ready through the 06:30 deadline. This does not verify artwork generation.
- Sports and Weekly Priorities were configured as flexible schedules. Sports
  recorded starts tens of minutes after 04:45. They now use exact scheduling at
  the original 04:45 daily and 08:00 Monday Sydney times; all other times remain.
- The retired local browser publishers remain paused. Their intentional November
  replacement is cloud submission plus the durable hosted publisher.
- At diagnosis, daily designs had continued entering the queue. All four December 9 jobs lacked
  file receipts and report failed master access in their source conversations.
  All four December 10 jobs have verified file receipts after recovery.
- At diagnosis, December 11 had one design: Jake Oettinger, job
  `7644d4fd-8aca-51de-ab35-521e4e244c48`. It stopped at Dropbox upload with
  `UNREGISTERED_FILE_REFERENCE`, then an object/string binding error. It has no
  verified Review PSD/JSON pair. The displayed recovery ZIP link did not yield
  a download. Do not call it recovered or regenerate its completed artwork.

## Applied schedule changes

Existing cloud tasks only; no duplicates were created:

- Sports `6acd50574138819183312cae91cdf0ce`: exact 04:45 Sydney, next Dec 12.
- Weekly `6ad1f8b7cf148191a4271778844a6532`: exact Monday 08:00, next Dec 14.
- Recovery `6afb69e132d48190974e805b87d304a0`: preserve existing audit times;
  additionally inspect design receipts, missing queue rows, disabled generation
  and stale Companion heartbeat. Supports a read-only fallback to the existing
  production queue tables when the installed connector lacks new status fields.
- SEO `6b011973b3d08190af28d06510046585`: bounded publication readback before
  closeout, preserving accepted reports and avoiding duplicate submission.

## First release deployed

User authorized commit, push and deployment on 11 December. PR #108 merged as
`80a14f234c4172edf4df30fa5be1526380dbfd26`; canonical web deployment
`dep-dcdh8jmtlv9c73eq6vf0` and worker deployment
`dep-dcdh8jmtlv9c73eq71ig` are live. Live Sports status reports the new delivery
health independently of publication status.

- Sports publication status adds `design_delivery`: expected/delivered counts,
  pending/active work, missing/failed transfers, user deferrals/cancellations and
  the paired desktop's last heartbeat. It does not read tokens or call Dropbox.
- Failed status reads report unavailable rather than implying delivery success.
- Morning reconciliation separately saves design delivery readiness and attention
  flags, retaining the existing meaning of brief publication readiness.
- The hosted worker ingests published recommendations even without a desktop poll.
  It uses the existing singleton lock and deterministic queue identities. It does
  not claim work, change receipts, retry failed generation, or enable a queue.
- Shared New/Edit/Refresh prompts follow the runtime's actual upload schema,
  distinguishing local paths from Library IDs, sandbox links and file objects.
  They preserve originals, check unknown outcomes before retrying, and require
  registered recovery attachments instead of assuming typed links are downloads.
- Regression workflow includes delivery health coverage.

## Original artwork recovery and transfer follow-up

The four December 9 originals were recovered from their saved conversations
using the revision-verified master archive already in project Sources. No
completed artwork was regenerated. Hischier delivered through its runtime;
de Minaur, Nabokov and Green/Idun required the existing Files chunk uploader
after the external Dropbox adapter rejected registered files. Oettinger's
original PSD was recovered from its registered Library archive and transferred
unchanged (265,425,134 bytes; SHA-256
`7f8a057e750caa2a1cfed47099b90cf999eb5acbcb4229cda57609d313c920a6`).
All five PSD/JSON pairs have independently verified Dropbox identities and
revisions. The normal queue scanner reconciled their deliveries automatically.
Creative/source limitations remain in their original manual-review notes.

Phar Lap's old edit was reconciled to the exact original PSD already published
under product `10176601555251`, preserving its newer published revision and the
original sidecar ownership. No product or ad was changed by this recovery.

Skubal's original failed handoff occurred before prompt submission. Its one
guarded retry was automatically claimed and submitted by the existing Companion.
Research, generation and PSD assembly ran without manual intervention. The same
external upload-contract failure then reproduced. Its completed original is
preserved for testing the direct transfer; it has not been regenerated.

`design_delivery_upload.py` adds a first-party route using the existing Files
chunk manager. Newly claimed new-design jobs receive a 48-hour signed capability
bound to their current output receipt. It can create one bounded PSD/JSON pair
in Review only. It grants no listing, download, product update, publishing or
queue-control access. Cancelled/deferred jobs, retired attempts, conflicting
descriptors and mismatching existing files fail closed. Four-MiB uploads resume
from acknowledged offsets; provider size/content-hash readback and the exact
saved sidecar establish delivery. Existing-product edits/refreshes are excluded.
Completed queue state remains owned by the ordinary receipt scanner.

## Validation

88 focused Python tests passed with disposable PGlite; 22 companion Node tests
passed. Render topology validation and `git diff --check` passed. One existing
Starlette/httpx deprecation warning is unrelated. No production credentials or
customer records were used in those tests.

The follow-up adds real chunk-manager tests against disposable PostgreSQL for
capability expiry/tampering/revocation, receipt identity, original-file conflicts,
resuming after lost HTTP outcomes, restarting a lost process session, idempotent
receipt writes and HTTP body limits. The regression workflow includes this suite.

Live status now reports December 11 expected=1, delivered=1, incomplete=0 and
ready=true, with a recent Companion heartbeat. This proves today's recovered
receipt arrived; the direct-transfer release still requires a live source-runtime
upload before claiming that replacement path works end to end. The next actual
overnight schedule has not yet occurred. Exact scheduling and bounded recovery
improve reliability; external services and the paired desktop can still fail.

## Live network result and Companion 1.7.80

The live source-runtime test did not transfer bytes: its Python environment
cannot resolve the app hostname. The first-party endpoint itself authorized
the job correctly from this host, and the web/worker/webhook services are live
at `7021d84e65f656ed3c934f1b1c2c8f9545e1ca23` after PR #109. Do not equate
that successful deployment with a successful cloud-runtime upload.

Companion 1.7.80 adds the browser transport for this exact limitation. The paired
server response supplies only recent, non-retired new-design attempts and their
scoped grants. It reads original file links in the bound, finished assistant
response, validates the matching Library JSON receipt, downloads the original
PSD under the browser's existing ChatGPT session, and uploads bounded chunks
through the first-party endpoint. It verifies both saved receipts before storing
a local completion journal. It never generates another image or publishes a
product. Existing host permissions are unchanged. Temporary transfer tabs close
after the bounded operation. Uncertain outcomes resume from acknowledged bytes.

Status now exposes a separate transport heartbeat/version; merely being online
does not establish that the installed Companion can transfer artwork. A recent
active upload is reported as active rather than a stopped failure.

129 Python checks (including synthetic browser originals and package dependency
closure), a final real-SQL status regression, and 27 Node checks passed. This
validates the implementation in isolation, not activation in the user's browser.
Browser security policy blocks automation of Edge's extension settings. The
updated existing Companion must be installed/reloaded manually before its live
automatic transfer can be verified. Skubal's exact original is preserved as that
pending live verification: 257,723,968 bytes; SHA-256
`db6849bb1e2ba230fb1dc167ad63b0a2d7266e60f764c5f5a182728a2d846b9c`;
Dropbox content hash
`b46f9f2ac4cd516fd68a21de4603c5ec34e06abdec3f479343ec9843c5b71873`.
