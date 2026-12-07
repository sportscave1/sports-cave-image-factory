# Source-data repairs — local verification, 6 November 2026

**Later same-day follow-up:** the actual OS credential preflight now succeeds, the unwired financial apply/audit/rollback handler has 17 passing synthetic PostgreSQL tests, and the six-order manifest has been refreshed from OS credentials. See [canary preparation and exact release gates](SOURCE_DATA_CANARY_PREPARATION.md) and [read-only Render procedure/results](RENDER_READ_ONLY_PREFLIGHT.md). No production write or release occurred. Earlier captures/test results below are retained as dated evidence.

Task `20261101-d2835a7c`, owner `codex-ai-20261102-01a19909`; current task worktree and branch verified before editing. Base remains `6e2805d058713cc64cfa70e7a85ee23ea66db7e1`. Existing uncommitted AI work is preserved. No commit, push, deployment, production write/backfill/resync, provider permission change or AI activation occurred.

## Completed locally

| Files changed in this follow-up | Result |
|---|---|
| `shopify_sync.py`, new `shopify_order_financials.py` | Lightweight reads include `totalPriceSet.shopMoney.amount/currencyCode`. Normalization distinguishes absent, incomplete, invalid and complete pairs; zero is a valid amount. |
| `supabase_backend.py` | Upserts replace financial columns/raw financial keys only with a complete valid pair whose source timestamp is not older. The source timestamp cannot move backwards across repeated stale deliveries. Existing local shipping/refund/workflow overrides remain protected. Failed/empty Meta account reads cannot clear metadata; sparse/blank currency/timezone values preserve the previous values and raw keys. |
| New `meta_reporting_contract.py`, `meta_review_live.py`, `meta_review_sync.py` | Shared non-deleted status policy. A GET-only reporting collector validates account/currency/timezone, completed account-calendar dates, row grain/identity and all pagination before any save. `sync_reporting` is an explicit manual persistence entry point. |
| `meta_review_store.py` | Account lock and superseded-run guard; atomic replacement of only the completely fetched account/day base rows plus metadata and success marker. Partial fetch/storage failure preserves prior data. Complete empty results remove only the scoped base rows; other accounts and breakdowns remain. A failure after a successful commit cannot overwrite its success marker. |
| `ads_intelligence_page.py`, `os_ai/data.py` | Existing Ads Intelligence → Sync Performance now refreshes the daily tables consumed by Daily Brief; the missing-data instruction points to that action. Meta Review's live refresh remains a cache refresh. No recurring reporting job was added or enabled. |
| New `shopify_financial_repair.py`, `scripts/preview_order_financial_repair.py` | Exact-ID financial proposal with before-images, provider/ledger timestamps, protected-row fingerprints and stable operation hash. Offline preview cannot apply changes, overwrite existing evidence or invoke the normal order/edition pipeline. |
| New `scripts/check_source_read_access.py` | Read-only OS-credential preflight. Reports Shopify installed-app read scopes/requested and served version; Meta validated account/day sample or sanitized error/status/subcode/trace. No database, schema or log writes. |
| New `tests/test_source_data_repairs.py`, `tests/run_source_repair_checks.py`; updated `tests/test_shopify_sync.py`, `tests/test_meta_review.py`, `tests/meta_review_sql_fixture.py` | Focused synthetic contracts, actual PostgreSQL temporary-table checks, accurate GraphQL response fixtures and corrected lightweight-query expectation. |
| `docs/SOURCE_DATA_REPAIR_PLAN.md`, this document, `docs/AI_IMPLEMENTATION_CHECKLIST.md`, `docs/AI_DEPLOYMENT_CHECKLIST.md` | Implementation status, evidence, remaining setup and release/canary boundaries. |

These changes use existing tables and connections. **No new database migration, worker, paid service or scheduler is required for the source-repair foundation.** The separate, earlier AI migration is unchanged and still requires its own release approval.

The reporting collector requests `level=ad`, daily grain, no breakdown, `use_unified_attribution_setting=true`, and explicit `action_report_time=impression`. It persists those parameters, account currency/timezone, date bounds, capture time and configured API version in raw source provenance and the success log. Exact per-adset attribution windows are **not returned by this query** and remain unknown; do not infer 7-day click/1-day view. The configured Meta version is not claimed as a verified response-served version.

Sync Performance's base refresh uses 1–31 **completed account-calendar days**, excluding today. Daily aggregates cannot be rebucketed into Sydney days if the verified account timezone differs. Existing country/age/platform flows are unchanged. Refreshing saved source rows does not regenerate cached Daily Brief versions: explicit later regeneration is required, with AI off for numerical reconciliation.

## Synthetic verification

No real customer records or production credentials were loaded into the development preview. Native SQL checks use temporary tables in the fixed disposable PostgreSQL 17.6 database at `127.0.0.1:15469/ai_restore_20261106`. Provider responses are mocks. Tests run in a subprocess with credentials removed and AI flags off.

Final command (Python 3.14 local virtual environment):

```powershell
.\.venv-ai\Scripts\python.exe tests/run_source_repair_checks.py `
  tests.test_source_data_repairs tests.test_shopify_sync `
  tests.test_meta_review.SyncTests `
  tests.test_meta_review_live.LiveReadTests `
  tests.test_meta_review_live.NormalizationTests `
  tests.test_meta_review_live.CacheTests tests.test_meta_review_v3 `
  tests.test_ads_intelligence_page tests.test_os_ai_core
```

**258 run: 224 passed, 34 existing skips, zero failures/errors.** The skipped tests are marked retired unsafe allocator tests; they are not counted as passed. The 23 new source-repair tests all pass. Log: `.tmp-ai-verification/source-repair/final-focused.log`.

Coverage includes omitted/null/invalid fields, numeric/string zero, explicit complete currency changes, repeated and out-of-order snapshots, local overrides, exact-ID/missing/duplicate/conflicting dry-run sources, identical dry-run repetition, Meta unsupported deleted filters, partial pagination, completed dates across both Sydney DST transitions, wrong account/date/grain rejection, empty complete results, account/day repeat safety, storage rollback followed by recovery, and success-marker protection after lost acknowledgement.

The actual Daily Brief authorised reader consumes the newly persisted synthetic row and returns AUD 20 spend, 2 purchases, AUD 100 attributed value, CPA 10 and ROAS 5 in Australia/Sydney. A synthetic country breakdown with spend 999 is excluded. This is integration verification against fabricated data, **not reconciliation of current real Meta performance**.

All three generated/edited Shopify operations validate against the pinned Admin GraphQL **2026-04** schema: lightweight order query, narrow financial query and current-app scopes query. The validator warns that the pre-existing `Customer.email` field is deprecated; replacing unrelated customer projection is outside this repair. Validation does not expand permissions or establish the OS credential's current scopes. Logs: `*-validation.json` in the same ignored directory. [Order fields and historical-access documentation](https://shopify.dev/docs/api/admin-graphql/2026-04/objects/Order).

The original five synthetic reproductions against exact deployed source are retained in `reproduction-results.json`: omitted money, blank normalization, financial overwrite, failed-account metadata overwrite and deleted-filter abort. They establish the original defects independently of the corrected tests.

An initial combined suite showed 10 Meta UI failures. All **11 LivePageTests pass in isolated processes** for both current code and unchanged starting-revision modules; page and test source equal HEAD. Evidence: `ui-current.json/log`, `ui-starting_revision.json/log` and `check_ui_baseline.py`. Treat the combined-run issue as test-process interference pending isolation in CI, not evidence of a confirmed application regression. The earlier unrelated weekly-reporting assertion failure and its unchanged-baseline proof remain documented in [AI configuration verification](AI_CONFIGURATION_VERIFICATION.md); it does not run in the Daily Brief path.

Topology validation and `git diff --check` pass. This is local acceptance, not a combined Python 3.12 production-candidate certification; rerun on the exact integrated release candidate.

## Earlier real read-only six-order proposal (superseded for current review)

Fresh captures on **6 November 09:32 AEDT**:

- Live ledger: `2026-11-05T22:32:15.753399+00:00`, transaction explicitly read-only.
- Shopify narrow financial response returned by `2026-11-05T22:32:18+00:00`; its later file-recording timestamp is separately recorded.
- All six ledger amount/currency and normalized raw financial fields remain blank. Provider `updatedAt` equals the stored remote timestamp for each order.
- Proposed amounts: **252.05, 252.05, 252.05, 305.10, 305.10, 117.05 AUD**, total **1,483.40 AUD**. No pair was written. Exact IDs and per-order timestamps are in the private review below.
- Rebuilding the proposal from those same captures produces an identical document and operation hash `d03b92b44eeee27c16c549d2e7386f838b5a4cea87450ed77012bbce29645486`.

Private evidence, outside the app preview/worktree:

`C:\Dev\SportsCaveWorktrees\.studio\runtime\20261101-d2835a7c\source-repair-20261106\implementation`

Review `SIX_ORDER_DRY_RUN.md` and `financial-dry-run.json`; supporting files are `ids.json`, `ledger-capture.json` and `provider-capture.json`. These are actual read-only source records, not synthetic test values. They do not establish whole-day order coverage, refund-event totals or net revenue. The unchanged earlier two-order subtotal is separate prior evidence, not reread during this six-ID check.

Protection: an approved future apply may update only the approved financial columns and matching raw keys plus agreed audit/update fields. Keep edition allocation/counters, fulfilment, order lines, customer fields, workflow/refund/shipping overrides and broad sync timestamps unchanged. The fingerprint covers all other order-row data. The follow-up handler now tests transactional repair journaling, related-table preservation, conditional apply and field-scoped rollback locally. Production review/approval remains pending; no handler is wired to the app or executed in production.

## Access checks and blockers

- **Verified:** connected Shopify app `Shopify ChatGPT MCP App` reports `read_orders` and `read_all_orders`; the six-ID read succeeded. No permissions were changed. This credential context is different from the OS integration; the connector did not expose its served API version.
- **Resolved in follow-up:** local production credentials remain absent as intended. The Render connector still lacks remote execution, but the existing authenticated primary Web Shell allowed the standalone no-DB probe to use actual OS environment credentials internally. Both checks succeeded; [exact repeat procedure and sanitised results](RENDER_READ_ONLY_PREFLIGHT.md). No secrets were exported and no production app code was imported.
- **Verified in follow-up:** OS Shopify read_orders/read_all_orders and requested/served 2026-04; Meta account/Insights sample HTTP 200, requested/served v26.0, AUD/Australia-Sydney. The sample is incomplete and does not refresh source tables.
- **Pending:** full account/day coverage and actual attribution settings/Ads Manager comparison, then approval of the reporting persistence canary. No account setting changed; no sync was invoked.

At final local verification, AI generation is off, enabled workflows = 0 and active jobs = 0 in all four retained local databases. Usage counts are unchanged (acceptance 1, connection 6 including prior failures, restored preview 1, real-reconciliation 0). No OpenAI request or paid-recharge change was made. Evidence: `post-implementation-safety.json`.

## Exact release and canary gates — not authorised

1. **Prepare/review a current-base candidate:** obtain the trusted read-only preflight results, integrate just these repairs onto a separately verified current production base, preserve newer production changes and rerun Python 3.12/full integration checks. This older AI task must not be released wholesale. Commit/push/deploy need fresh explicit approval; none is implied by local implementation.
2. **Approve a concrete release:** name the reviewed candidate SHA, affected existing services and maintenance window. Include canonical `sports-cave-os`, `sports-cave-os-webhooks` (the active order reconciliation writer), and any existing worker importing the repaired writer; verify all applicable writers run the same candidate before money correction. Preserve service identities, settings and AI-off flags. No new service, schema migration or automatic resync is proposed for this source-only release. Record backups/previous artifact IDs and smoke checks first.
3. **Review the now-prepared Shopify canary:** the financial-only conditional apply/journal/rollback handler, atomic failure/lost-ack synthetic tests and refreshed OS-credential manifest are documented in [canary preparation](SOURCE_DATA_CANARY_PREPARATION.md). The present review manifest is outside the five-minute execution freshness limit; recapture and obtain exact approval before any authorised apply.
4. **Approve exactly six Shopify changes:** sign off refreshed IDs, before/after amounts/currencies, source timestamps, manifest hash, allowed fields, audit/rollback and execution window. Abort on changed provider state, mismatched before-images/fingerprints or incomplete reads. No broad order resync or edition workflow. Verify the two other orders and related tables remain unchanged, then observe an ordinary already-running reconciliation cycle without manually triggering one.
5. **Approve Meta separately:** after read-only preflight and matched Ads Manager comparison, approve one verified account-calendar day, explicit account ID, currency/timezone and attribution convention, captured row set/hash and before-image backup. Only then call the reporting persistence entry point. Confirm spend/purchases/value and row coverage before extending the range. Daily Brief regeneration remains numerical until sources are reconciled; schedules and live actions remain off.
6. **Rollback:** before a write, abort cleanly. After a committed canary, reconcile the durable audit first; restore only approved fields/rows whose after-image still matches, never whole records/database over later business work. Do not restore the defective lightweight writer and assume corrected amounts are safe. Any writer pause is operationally consequential and needs explicit approval. Source and data rollback are separate actions.

No additional hosting cost is proposed. Read-only diagnostics/backfills use provider API limits and existing compute/database capacity; none of this work uses AI credits. The separate ChatGPT-to-OS plugin was not built or changed.
