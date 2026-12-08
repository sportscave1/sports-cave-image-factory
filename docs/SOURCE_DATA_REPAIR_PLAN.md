# Shopify financial fields and Meta reporting — investigation and repair plan

Prepared 6 November 2026. Task `20261101-d2835a7c`, owner `codex-ai-20261102-01a19909`.
**Local repairs and dry-run tooling are now implemented under the user's follow-up authorisation. No production write, resync, commit, push, deployment, permission expansion or AI activation was performed.**
See [implementation and verification](SOURCE_DATA_REPAIR_VERIFICATION.md) for the tested changes, fresh six-order proposal and remaining release gates. The investigation below records the original deployed defects.

Later same-day status: [trusted Render preflight](RENDER_READ_ONLY_PREFLIGHT.md) passed using actual OS credentials. [Financial canary preparation](SOURCE_DATA_CANARY_PREPARATION.md) now includes the unwired locally tested apply/audit/rollback handler, refreshed six-order manifest and exact three-service release gates. No production action is authorised.

## Decision

Repair the ingestion paths **before** backfilling records, otherwise subsequent lightweight order reads can erase repaired values again.
Use a small source-repair candidate based on the then-current production revision; do not deploy this older AI worktree wholesale.
The first backfill should cover only the six financially incomplete orders in the 5 November brief.
Keep historical Shopify recovery, Meta reporting persistence and recurring scheduling as separately reviewed stages.

## Evidence and scope

The exact deployed source inspected is `64ed998a7e5f26fefd2d559fc2d7bb1873e24832`.
Read-only Render verification confirms the webhook receiver also runs this revision:
`sports-cave-os-webhooks` / `srv-d9146onlk1mc739nrm7g`,
deploy `dep-dblcdgm7bikc73ah4l1g`. Web/worker deployments were recorded in [the deployment checklist](AI_DEPLOYMENT_CHECKLIST.md).
No checkout, service identity or production branch was changed.

Read-only Supabase audit at 6 November 09:00–09:02 AEDT:
**690 stored orders; 585 missing amount, 586 missing currency, 586 missing either**.
One row has an amount but no currency; do not infer its currency or pair it with an assumed AUD value.
These counts cover stored orders, not necessarily eligible sales or complete provider history.

| Processed month | Stored orders | Missing amount | Missing currency |
|---|---:|---:|---:|
| June 2026 | 142 | 106 | 106 |
| July | 80 | 23 | 23 |
| August | 128 | 119 | 119 |
| September | 127 | 127 | 127 |
| October | 188 | 187 | 188 |
| November to capture | 25 | 23 | 23 |
| **Total** | **690** | **585** | **586** |

For 5 November Sydney, the saved real brief contains eight eligible orders:
two populated AUD rows total 425.45; six have blank amount/currency.
The previous direct Shopify read returned 1,908.85 AUD for **those same eight IDs**, of which the missing six account for 1,483.40.
This is not a whole-store completeness claim or a refund-event total.

Comparison of two retained **real, read-only** snapshots confirms three 1 November orders held a combined 830.30 AUD at the 2 November capture and have blank amounts at the 6 November capture.
Individual writer attribution is unavailable; do not claim a particular worker execution erased those three rows.

## Shopify: confirmed mechanism

1. [`ORDERS_LIGHT_QUERY`, deployed line 1622](https://github.com/sportscave1/sports-cave-image-factory/blob/64ed998a7e5f26fefd2d559fc2d7bb1873e24832/shopify_sync.py#L1622) omits `totalPriceSet`. The full, safe and by-ID queries include it.
2. [`normalize_order`, line 3535](https://github.com/sportscave1/sports-cave-image-factory/blob/64ed998a7e5f26fefd2d559fc2d7bb1873e24832/shopify_sync.py#L3535) maps an absent money object to empty `total_price` and `currency`.
3. [`_upsert_order`, line 14833](https://github.com/sportscave1/sports-cave-image-factory/blob/64ed998a7e5f26fefd2d559fc2d7bb1873e24832/supabase_backend.py#L14833) unconditionally replaces both financial columns and the normalized financial fields in raw JSON.
4. The regular/latest-created/backfill paid-order fetch paths all request `lightweight=True` (deployed backend lines 17416, 17441, 17464).
5. The existing webhook reconciliation worker calls this pipeline. Four sampled completion logs between 6 November 07:31 and 08:50 AEDT show 100 examined orders per run and four/five updated rows. This is runtime evidence of ongoing reconciliation, not a replay initiated by this investigation.

**Synthetic reproduction:** extracted the exact deployed financial normalizer/upsert, inserted a fabricated 123.45 AUD order into a local PostgreSQL temporary table, then applied its lightweight snapshot. Both columns and normalized raw amount became blank. The transaction was rolled back. Display-only helpers were stubbed; the financial function/SQL were unchanged. No provider request was made.

The mechanism is confirmed and explains observed loss. It does not prove every one of the 586 incomplete records has the same origin.

### Local repair scope — foundation implemented, production apply pending

The query, pair-preservation and reporting fixes below are implemented locally. The original financial utility remains dry-run-only. A separate unwired financial canary handler now implements conditional apply, existing-table audit and field-scoped rollback, tested only on synthetic local records. Current-base review, deployment and all production execution remain pending separate authorisation.

| Location | Change | Required acceptance |
|---|---|---|
| `shopify_sync.py` lightweight query | Include `totalPriceSet.shopMoney.amount/currencyCode` using the deployed API version and existing query shape. | Query schema validation; payload projection/normalization test; full/light/safe/by-ID paths agree. |
| Normalizer and `supabase_backend._upsert_order` | Distinguish omitted money from supplied values. Replace amount/currency together only when both are valid provider values; preserve previously valid pairs on partial snapshots. Preserve the matching normalized raw financial pair as well. | Missing/null/blank fields cannot erase a valid pair; explicit string zero remains zero; legitimate complete updates still work; no market-to-currency inference. |
| Existing writers | Audit webhook, periodic, manual and by-ID ingestion callers for the same rule. Avoid whole-payload replacement to repair money. | Synthetic webhook → reconciliation sequence preserves money; unrelated customer/order/line/edition fields remain unchanged. |
| Financial-only repair utility | Prepare a dry-run-first, explicit-ID operation with a signed-off manifest, before-images, conditional updates and durable audit. | It cannot call edition allocation, certificate creation, customer messaging, product metafield writes or broad order resync. |

Do not use `sync_latest_paid_orders_to_supabase` as a financial repair shortcut: its downstream processing includes edition allocation and product metafield/certificate work.
Do not use `backfill_missing_shopify_order_details` as-is: it selects missing contact/shipping/variant details, calls `ensure_schema()` even in dry run, and can persist customers/lines. It is not scoped to missing financial pairs.

### Concrete Shopify backfill sequence

1. **Local preparation:** implement the guarded ingestion changes and financial-only utility on an isolated current-production-base candidate; run synthetic tests and an actual local temporary-table replay. No live data in development preview.
2. **Read-only manifest refresh:** using the authorised server integration, fetch only the six explicit immutable order IDs, their money pair and provider update timestamp. Verify shop identity, matching IDs, Decimal amounts, currencies, and current ledger before-images. Never fetch customer addresses/notes for this job. Record requested and served API versions.
3. **Reviewable canary:** the private proposal at
   `C:\Dev\SportsCaveWorktrees\.studio\runtime\20261101-d2835a7c\source-repair-20261106\proposed-canary-manifest.json`
   lists the six exact IDs and previously observed proposed values. It is **not executable or approved**.
   Its SHA256 is `1253a3506ad33f0c410bff740e740fbd6cef88b89e492b0ec71342b1a4d237fe`.
   Refresh it immediately before any approval; prior snapshots are not safe unconditional update instructions.
4. **Separate production approval:** approve the exact repair candidate, affected existing services, migration requirements (if any), six-row manifest and maintenance timing. Deploy the ingestion protection to every service that writes order snapshots before applying money corrections. The webhook receiver is essential; patching only the primary web would leave the active writer unchanged.
5. **Apply only after that approval:** in one bounded transaction, lock/recheck each selected row and compare its captured update timestamp plus financial before-image. Stop on a conflicting writer/provider change. Update only `total_price`, `currency`, matching financial keys in `raw_json`/`raw`, and the agreed update/audit fields. Preserve all other JSON, local workflow/refund/shipping overrides, order lines, allocations and counters. Do not make broad `synced_at` claims from a financial-only refresh; retain separate financial observation time in the repair audit.
6. **Duplicate/uncertain outcome handling:** journal run ID, manifest hash and before/after hashes transactionally. Re-running an already applied identical manifest is a verified no-op. On connection loss, inspect the journal and final financial state before retrying; never re-run the normal order pipeline.
7. **Acceptance:** the two previously complete rows stay byte-for-byte financially unchanged; six pairs match a fresh provider read; all eight total 1,908.85 AUD only if the provider values still match the earlier snapshot. No unrelated data changes. Observe an ordinary already-running reconciliation cycle and verify it does not erase the repaired values. Do not trigger an extra resync as a test.
8. **Extend only after canary acceptance:** first cover the Daily Brief comparison window **29 October–5 November**, then separately review the remaining incomplete inventory by immutable IDs in batches of at most 50. The observed inventory is 586 incomplete pairs, so a full-inventory run needs at least 12 ID batches before retries; actual scope must be refreshed. Stop for missing provider records, unavailable scopes, mismatched shop/currency or partial responses.
9. **Historical access:** the application uses configurable `SHOPIFY_API_VERSION` (source default 2026-04). Confirm the actual OS integration's order-read scopes and served version; the connected Shopify plugin is a different credential context. Access to orders older than 60 days requires the appropriate all-orders approval/scope. Do not add write permissions for this read-only provider fetch. [Official Order scope/version reference](https://shopify.dev/docs/api/admin-graphql/2026-04/objects/Order).

Order totals are before returns; this repair does not reconstruct refund-event dates, net revenue, missing whole orders or product-level net revenue. Full provider coverage and refunds need separate reconciliation before claiming complete sales.

## Meta: three distinct findings

**Persisted sync failure.** Latest log is `ads_sync_logs.id=6`, 13 September 01:14 UTC, zero rows fetched/upserted:
HTTP 400, code 100, subcode 1815001, “Cannot request deleted objects”.
Provider trace ID: `AHQS8HvGN-pZwWbc9umGlaC`.
[`meta_review_sync.sync`, deployed line 62](https://github.com/sportscave1/sports-cave-image-factory/blob/64ed998a7e5f26fefd2d559fc2d7bb1873e24832/meta_review_sync.py#L62)
requests `DELETED` in campaign, adset and ad collections. The initial campaign call is outside its optional-field fallback and aborts before daily data is saved.
A synthetic reader returning that exact failure confirms the existing path stops before `save_sync`.

**Stored reporting is not the current live page.**
The current `meta_review_live.py` uses ACTIVE/PAUSED/ARCHIVED, excludes deleted objects, and fetches reports into bounded session/process caches.
The Meta Review **Refresh From Meta** button invalidates that cache and reruns live reads; it does not call the persisted sync.
No production call to `meta_review_sync.sync` was found in the inspected current source.
The legacy **Ads Intelligence → Sync Performance** flow still writes the stored tables. Therefore a working live Meta Review display does not imply fresh data for the Daily Brief.
There is no established recurring Meta reporting-table refresh wired into the inspected worker.

**Failed reads can erase account metadata.**
The July log (id 5) has HTTP 400/code 200 “API access blocked” for all fetch stages.
The legacy flow catches the failed account read as `{}` and still calls
[`save_meta_ads_sync`, deployed line 24854](https://github.com/sportscave1/sports-cave-image-factory/blob/64ed998a7e5f26fefd2d559fc2d7bb1873e24832/supabase_backend.py#L24854).
That method upserts an account based on its fallback ID even when the account response is empty, replacing currency/timezone/raw metadata.
The actual account has null currency/timezone, empty raw JSON, and update/sync time 7 July 06:18:10 UTC, inside that failed run.
The exact deployed SQL reproduces metadata erasure in a synthetic temporary table.
The timestamp/state are consistent with that mechanism; the prior account values were not recovered.

Stored Meta facts: **70 daily rows covering 20–26 June**, latest row sync 26 June 07:47 UTC.
The single stored account is `[original identifier retained privately]`.
No matching “Meta Review sync failed” web log appeared in the bounded 5 November 14:00–22:03 UTC search; this is not proof of working API access.
The current token/access permission state is **unverified**. The July access error is historical, not evidence that credentials are still invalid today.

### Concrete Meta repair/backfill sequence

1. **Read-only preflight in the existing trusted environment:** inspect only configured presence and requested/served API version; issue bounded GETs for the configured account identity, currency/timezone and one completed-day Insights sample. Use existing server credentials without exporting them. Capture sanitized errors, provider trace IDs and granted reporting access. Do not assume the source default `v26.0` equals the deployed environment override.
2. **Keep preflight truly read-only:** neither the normal sync functions nor the existing “Test Meta Connection” UI are suitable here without review—the latter writes an error log on failure. The Render connector does not provide a secret-safe remote execution interface; current provider access was not tested in this investigation. A narrowly scoped trusted diagnostic or user-run existing GET-only client path is the permitted next provider check, with all database writes disabled.
3. **Local repairs:** share the already-working non-deleted status policy with any persisted reporting reader; validate account identity and money/timezone fields before saving. A failed account or Insights fetch must preserve previous successful state and freshness. Treat failure, genuinely empty results and incomplete pagination as distinct states. Keep prior rows on unsupported/partial responses.
4. **Reuse persistence with an explicit bounded entry point:** prepare a reporting-only daily backfill path around the existing client/store. It should not depend on downloading every creative or optional asset breakdown before saving required commercial data. Use per-account/date locking, bounded pagination/timeouts and an atomic successful source snapshot/log marker. Do not repurpose live Meta Review's aggregate session cache as daily rows.
5. **Initial manifest:** account `[original identifier retained privately]`, one completed **account-calendar day** corresponding to 5 November after timezone verification, `level=ad`, daily grain, no breakdown. Include an account metadata correction only from a validated account response. Record request parameters, API version, coverage, fetched time and source row keys. Review and approve this manifest before any database write.
6. **Attribution agreement:** preserve the existing live report's `use_unified_attribution_setting=true` where supported; retrieve/document the applied adset attribution settings and an explicit action reporting-time choice before applying. Compare the same purchase action definition, period and attribution in Ads Manager. Do not invent 7-day-click/1-day-view settings. Persist those semantics with the successful source snapshot; unknown historical settings remain unknown. The official SDK exposes these parameters; it does not prove which settings this account uses. [Meta's official Insights SDK definition](https://github.com/meta/facebook-python-business-sdk/blob/main/facebook_business/adobjects/adaccount.py).
7. **Timezone/currency:** label Meta daily data in its verified account timezone and currency. If that timezone differs from Australia/Sydney, do not rebucket daily aggregates or describe them as Sydney-day totals. Preserve distinct store and platform-attributed revenue, and separate account/currency totals.
8. **Separately authorised write:** save the validated one-day base dataset and metadata transactionally with before-images. Duplicate reruns reconcile the same keys; never combine base rows with country/platform breakdown rows. The existing daily key is `(date, ad_id, country, placement)`; preserve its grain and reject account/ID mismatches.
9. **Acceptance and expansion:** compare spend, purchases and attributed value against the provider with identical parameters, then compute CPA/ROAS in Decimal code. Recheck raw purchases/action types, account totals versus summed ad data, pagination and stored row counts. Only after that accept the comparison window 29 October–5 November. Broader June–November history is optional and needs a separately bounded scope; do not run “Available Meta history” as the first repair.
10. **Recurring freshness later:** after manually reconciled writes, design/approve a deterministic reporting refresh in the existing worker, ordered before the 08:00 Sydney brief and respecting account-day completion. No new hosting service is inherently required. Do not enable it, or AI commentary/automations, during repair planning.

For later revised conversion data, use an approved refresh window based on the actual attribution settings. Upsert alone may retain rows that disappeared from a newer complete result; define bounded replacement/reconciliation for an account/day only after complete pagination, with before-images. Never delete historical rows because a request failed or returned an ambiguous partial result.

## Tests, acceptance and rollback

**Original investigation evidence:**
- Five synthetic assertions reproduced omitted money, blank normalization, financial overwrite, failed-account metadata overwrite and deleted-filter abort.
- Real saved snapshots independently establish loss of three previously populated financial pairs.
- Read-only live audit quantified the 586 incomplete orders and dated Meta errors/freshness.
- Current deployed code and webhook runtime evidence were inspected; no application functions connected to production were executed.
- Local reproduction used temporary tables and rollback, zero provider calls, zero permanent data changes. No AI request was made.

**Acceptance requirements (local results linked above; production acceptance pending):**
- Financial pair preservation, zero values, explicit complete updates, duplicate snapshots, fresh-vs-stale provider versions and conflicting writers.
- Exact-ID/dry-run restrictions, before-image conflicts, rerun no-op and lost-acknowledgement reconciliation.
- Financial-only repair cannot call any edition, certificate, messaging or live provider mutation handler.
- Meta failure preserves metadata/history; unsupported deleted filters absent; pagination timeout/partial/empty datasets correctly distinguished.
- Atomic account/day persistence, unchanged unrelated breakdowns/accounts, source coverage/attribution provenance, currency separation, dates across Sydney DST.
- Re-run relevant existing Shopify/Meta tests on the exact integrated candidate; do not deploy based only on this diagnostic reproduction.

**Rollback:**
- Abort uncommitted batches. For committed repairs, restore only manifest-listed fields/keys whose current after-hash still matches the repair; stop on concurrent changes. Never restore the whole production database over later orders.
- Keep audit/before-image evidence. Do not blindly restore old raw JSON over newer workflow/refund/shipping data.
- Reverting the code to this defective lightweight writer can erase corrected values again. Prefer a forward fix; if a writer must be paused, obtain specific approval because ordinary order operations are affected.
- Meta rollback restores only the scoped account/day rows and metadata before-images with the same concurrency checks; no ad status/budget/provider changes are involved.
- AI flags, schedules and live actions remain disabled throughout.

No new paid service is proposed. Provider reads consume API rate limits; backfills use existing database/worker capacity and storage. These operations do not need OpenAI credits.

## Remaining decisions and exact next step

**Local implementation, synthetic verification and the trusted OS server-credential preflight are complete.** Review a source-only release candidate integrated onto the current production base. Do not deploy this older AI worktree wholesale.
The new six-order proposal and exact remaining release/canary gates are in [SOURCE_DATA_REPAIR_VERIFICATION.md](SOURCE_DATA_REPAIR_VERIFICATION.md). The proposal does not authorise release or backfill.
Before a production apply, review fresh manifests and separately authorise the exact code release, affected services and data changes.
Current Meta account/Insights access and the OS Shopify integration's historical order scope are now verified. Full-day coverage/attribution reconciliation and production repair remain separate pending gates.
No key needs to be supplied in chat.

Private evidence directory (outside the development preview):
`C:\Dev\SportsCaveWorktrees\.studio\runtime\20261101-d2835a7c\source-repair-20261106`.
Files: `source-audit.json/sql`, `metadata-audit.json`, `runtime-log-summary.json`,
`historical-overwrite-evidence.json`, `reproduction-results.json`, `proposed-canary-manifest.json`.
Exact deployed code extracts and reproduction script are in ignored
`.tmp-ai-verification/source-repair/`; do not commit private business evidence.
