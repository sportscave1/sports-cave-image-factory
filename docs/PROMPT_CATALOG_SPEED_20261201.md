# Prompt catalogue read performance

Owned Studio task `20261130-5225c4b2`, owner
`codex-speed-20261201-prompts`. Reviewed main base
`a61ff6f7a13943aa2666679c8b3aaa586c843775`; the approved Studio registry
base remains unchanged. All work is isolated in this task worktree.

## Problem and acceptance plan

The administrator Prompts page calls `catalog()` on each search, selection and
editor rerun; release status also reads it. The populated versioned catalogue has
104 entries and 402,277 UTF-8 bytes of prompt text. The initial network-isolated
Docker profile attributes 106 of 118 ms to 22 repeated AST parses, including the
719 KB Ads module. Five initial baseline reads took
168.137/155.795/116.909/113.605/114.375 ms. These measure local source extraction,
not network, GitHub history, provider calls or browser rendering.

1. Diagnose the populated real catalogue and rank at least five independent areas.
   Prefer this actionable repeated CPU work over fresh owner-led Orders/upload
   releases, unchanged completed repairs and storage growth without proven waste.
2. Reuse extracted immutable `(symbol, text)` tuples for identical source content.
   Bound the process cache to 32 entries; retain no AST. Read every file each time.
   Preserve output ordering, text, keys, placeholders, source freshness, release
   stale-content checks, admin access, editor state, actions and visual design.
3. Compare at least three cold and five warm samples at exact revisions. Target
   at least 50% less warm extraction CPU/time, identical complete output, retained
   cache below 8 MB and less than 200 KB growth across 30 repeat reads. Record cold
   cost separately. Exercise same-size edits with restored timestamps, deletion,
   recreation, alternate roots, malformed source/read failure recovery and three
   concurrent readers. No TTL, cached errors or stale-source fallback.
4. Exercise the actual Streamlit Prompts page in network-none Docker with the
   versioned prompt sources and synthetic admin state, disconnected publishing,
   three browser sessions per revision, complete category content, search,
   selection, unsaved edits, category changes, reload, access denial and desktop/
   mobile pixel parity. Source-only fixtures contain no production data/secrets.
5. Commit only reviewed implementation/tests/docs/harness, rerun acceptance on
   the exact clean commit, run normal offline release validation, fence current
   main, push under the standing Speed authority and verify existing Render
   terminal deployment SHA plus read-only live workflow. If main advances,
   reconcile and retest. Do not repush already-live repairs or change services.

Reversal is a focused source revert after equivalent release checks. This does
not change schemas, provider transports, writes, permissions, UI or dependencies.
The cache is process-local and exact-content-keyed; it is not a catalogue snapshot.
Concurrent first misses may independently parse but never share mutable ASTs.
Each caller receives a fresh list of frozen Prompt records. Existing parsing and
file errors propagate, and the following successful read retries normally.

## Cleanup and storage

The selected-source audit found no unused-import candidates. No code, assets,
tests, migrations, recovery mechanisms or dependencies are removed. Existing
dynamic callers, exports and route registration remain intact.

Read-only aggregate metadata: onboarding audit 122,839,040 bytes / 35,035 estimated
rows; audit logs 102,178,816 bytes; SEO details 254,345,216 bytes and snapshots
81,428,480 bytes unchanged. Growth alone does not prove redundant writes. This
repair performs no database writes/queries, persistent caching, data deletion,
retention/index/schema change or generated-artifact duplication. The existing
Speed report namespace retains its bounded 90-day policy; raw evidence is local.

Exact measurements and verification outcomes are retained under
`output/prompts-speed/` and summarised in the immutable daily report only after
the acceptance and release gates complete.
