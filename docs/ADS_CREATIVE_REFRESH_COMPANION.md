# Meta Review creative refresh companion

Studio task: `20261208-b9034833`; owner:
`codex-refresh-companion-20261208-eb668c29`.

The Instant Experience Apply to Creative Refresh action now archives the selected
winner using the existing handoff and adds a standalone creative-refresh job to
the existing Ads queue. It uses the current Creative Refresh prompt builder,
winning copy, verified Edition Ops product and market, without a second Submit.
Other formats retain their existing manual Creative Refresh handoff.

The same paired Edge companion opens the existing Meta Ads ChatGPT project in a
background tab. Refresh jobs paste the actual archived winning banner through
the existing verified WebP attachment mechanism. The original archive remains
unchanged; its decoded pixels are transferred losslessly. The independently
verified canonical product image retains the product-accuracy role required by
the existing refresh prompt. It does not replace the winner's creative direction.

Refresh uses the existing three cover filenames, one matching copy pair per
cover, ad_copy.csv, receipt validation, targeting and paused Meta posting. The
delivery wrapper follows the refresh prompt's own footer rules. Normal ads keep
their existing prompt, reference and send behavior. No Meta publisher, targeting,
database schema or Render configuration changes are required.

The queue uses the same pause/play controls, single active slot, account access
checks and durable posting identity. Repeated Apply clicks, new browser sessions
and changing report metrics return the same refresh job for the same selected
winner/copy/product/market. The queue title identifies Creative Refresh.

Companion 1.7.71 advertises support for the winner attachment. An older desktop
waits with an explicit update-needed status instead of submitting a prompt without
the banner. The desktop patch only attaches a reference for creative-refresh jobs;
normal ad sends retain their previous behavior.

Local acceptance uses disposable PostgreSQL, mocked providers, Streamlit AppTest
and extension tests. Coverage includes the actual Apply action, archived image
integrity and lossless transfer, cross-session deduplication, prompt preservation,
shared scheduling, older-desktop gating, one send after restart, three original
cover/copy imports and the existing paused posting request. Provider HTTP and
production databases are blocked in the Python acceptance process.

Results: 99 focused Python tests passed (plus their subtests), covering the new
refresh, normal queues/posting and Meta Review UI; 50 extension tests passed.
Another 31 creative-resolution tests passed. Three older DynamicRefreshTests
assert the superseded carousel/attachment contract and fail identically with the
original HEAD versions of every changed production module loaded. Their baseline
and current JUnit/log evidence is retained under
`C:/Dev/SportsCaveWorktrees/.studio/runtime/20261208-b9034833`.
The normal ad delivery wrapper also matched original HEAD byte-for-byte for
Australia, USA and UK. Render topology validation passed.

Release and live acceptance remain outstanding. Repository AGENTS.md requires
fresh explicit authorization before committing, pushing or deploying. The live
acceptance case is the user-selected Redemption at Adelaide – Broc Feeney winner:
Apply once, verify the queue and actual winner attachment, collect three JPEGs
and matching CSV, then verify the existing Posting receipt and three PAUSED Meta
ads. Do not activate the ads. Retain the task worktree and local changes for review.
