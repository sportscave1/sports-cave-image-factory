# Upload companion reliability — 10 December 2026

Task `20261210-upload-resilience`, owner `codex-upload-resilience-20261210`.
Base: freshly fetched main `eb5248cf620ffb3c9a8075c5b15ed00512643ff8`.

## Diagnosis

Read-only inspection reproduced the user's queue: Back to the Brickyard — Colton
Herta at stage 1 (12%), The First Two — Atley Calvert and Among the Immortals —
Evgeni Malkin queued behind it. The existing upload page had no sport destination
selected. Its source-bound, locally synced JSON identifies IndyCar for both sport
and league, and revision `016623ee7eed109000000036d367e13`, matching the page.
The live folder selector offers Motorsport Wall Art but no IndyCar folder.

`render_selector` previously required an exact sport match. Automatic generation
requires a selected destination, so this supported sport could silently stall
before preparation. The extension returned immediately when its workflow tab
existed, regardless of progress. The page also logged WebSocket disconnects;
these show another recovery gap, but are not needed to explain the blank sport
selection. No server log access or claim of a server-side exception was made.

## Changes

- Prefer a unique exact sport folder. When a supported motorsport discipline has
  no exact folder, use a unique existing Motorsport folder. Never choose another
  discipline or create a directory. Preserve manual selections and original JSON.
- An unattended upload with no verified destination reports an actionable
  failure and releases its stage-1 queue slot. Retain the source/intake and saved
  exports; a manual upload still allows normal destination selection.
- Report real processing stage/count changes. Return the durable progress
  checkpoint from authenticated queue polls. Unchanged observations do not
  manufacture progress or extend the existing server timeout.
- Reload only the exact owned OS preparation tab after 2, then 4, then 8 minutes
  without progress, with at most three attempts per unchanged checkpoint.
  Persist recovery state across extension worker restarts. Re-read assignment
  and receipt before recovery. Never replay a ChatGPT handoff, including an
  uncertain send, or any stage-4-or-later upload. Old servers without a checkpoint
  retain their existing behavior.

## Validation

- 45 Python tests and 98 subtests passed across destination recovery, motorsport
  integration, background jobs and taxonomy.
- 47 tests passed against disposable local PostgreSQL (PGlite), covering the
  staff queue and queue controls: claims, stable progress, pause/resume,
  cancellations, next-job admission, publication verification and mapping.
- 27 Node checks passed across stalled-tab recovery, worker restart, concurrent
  wake hints, cancellation, uncertain sends, message deadlines, origin scope,
  reference verification and worker lifetime.
- Four broader destination/save UI fixture failures were reproduced by loading
  the unchanged baseline `product_upload_sport.py` in a fresh test process:
  `test_one_top_selection_drives_sport_and_save`,
  `test_id_rename_refresh_and_missing_folder_never_fallback`,
  `test_new_upload_clears_selection_without_default`, and
  `test_compact_save_retains_explicit_numbered_collision_retry`.
  The same four fail before and after this change; they are not claimed passing.

No production credentials or live provider writes were used in tests.

## Release state

The user explicitly authorized deployment, the installed companion update, and
live upload recovery on 10 December 2026: "yes deploy and fix and push live".
Companion release candidate: 1.7.74, preserving the existing 1.7.73 package and
permissions. Deployment and per-upload verification are in progress; the earlier
119-check result covers the local repair before release packaging.

After authorization, release the three changed Python modules and the companion
worker change together, assign the next extension version against the current
installed package, and resume the retained source-bound upload. Check the
complete saved WebP package, live listing, and original PSD mapping before
reporting each queued upload complete. Provider outages and revoked access
cannot be guaranteed away; these changes remove the demonstrated silent stall
and add bounded recovery without duplicate sends.
