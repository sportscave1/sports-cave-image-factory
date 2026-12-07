# Integrated AI and automation implementation

Task: `20261101-d2835a7c`; owner: `codex-ai-20261102-01a19909`.
Local-only changes. The follow-up authorises read-only production source/hosting checks and an isolated full-app preview. No commits, deployment, production mutation or live provider writes authorised.

## Progress

- [x] Verify Studio task ownership, branch and clean starting worktree.
- [x] Inspect Streamlit/Starlette app, account permissions, PostgreSQL, worker, existing AI calls and recorder.
- [x] Phase 1: shared AI service, Developer → AI, durable usage reservations, limits, diagnostics, credential setup.
- [x] Phase 2: bounded permission-checked business readers, deterministic metrics, persistent assistant.
- [x] Phase 3: saved numerical/AI daily briefs, Sydney schedule, versions and failure visibility.
- [x] Phase 4: internal action catalogue, exact approvals, verification, audit and deduplication; unsupported provider writes explicitly unavailable.
- [x] Phase 5: four versioned policies, schedules/observed sync events, dry runs, cancellation, internal alerts; all defaults disabled.
- [x] Phase 6: recorder assessment and safe editable review interface; preserve existing capture/playback; no AI-driven replay.
- [x] Phase 7 local checks: 60 focused tests pass; 25 native PostgreSQL checks pass; 46/47 selected existing regressions pass, with the unchanged baseline assertion executed and reproduced.
- [x] Document source/metric definitions, hosting setup, rollout and acceptance gaps in [AI_ASSISTANT_AUTOMATION.md](AI_ASSISTANT_AUTOMATION.md).
- [x] Real OpenAI connection and Sol model/usage acceptance; no credentials requested in chat.
  - 6 November 08:17 AEDT: dashboard confirms the named key is Active with All permissions; its masked identifier matches locally, and organisation/project IDs match exactly. One generation using `gpt-6.1-sol` succeeds (HTTP 200), returning the same model and 20 input/5 output tokens. Independent database verification reconciles the 25-token completion and provider request ID. No retry; five earlier failures retained. This initial Sol override was subsequently saved in both local settings, as recorded below. AI off again, zero enabled policies/active jobs. No application-code change, production change, commit, push or deploy. See the dated verification for comparison limits and sanitised support evidence.
  - Corrected the generic credential error for forbidden models; 14 provider contract tests pass. See the dated connection verification evidence.
- [x] Isolated full-shell browser preview of all AI workspaces, cancellation, numerical brief and workflow Activity.
- [x] Save Sol in the local secret file and actual Developer → AI database setting, preserving unrelated settings. One authenticated UI assistant question against user-selected synthetic sales passes independent source reconciliation; provider/database usage agree at 838 input + 420 output tokens. Reload/reopen makes no new request. Generation/features restored off; no scheduler or actions. Disposable database backup retained outside Git.
- [x] Native PostgreSQL 17.6 migration replay, preserved existing source row, concurrent independent connection reservations/schedulers/job claims.
- [x] Restore saved synthetic preview backup into a separate disposable database; migration replay preserves all 16 table fingerprints, private RLS and public-role denial (6 November).
- [x] Actual read-only source brief generated and reconciled; complete financial acceptance remains blocked by missing order amounts/currencies and stale Meta data.
- [x] Refresh yesterday's real brief for 5 November: 51 bounded queries/559 rows outside preview; independent SQL and eight direct Shopify ID checks. OS known subtotal 425.45 AUD versus Shopify 1,908.85 AUD for the same eight IDs: six persisted amounts/currencies missing. Full provider day/refund-event coverage unverified; Meta latest day 26 June. No backfill or production mutation.
- [x] Saved report cache and disabled/unavailable-AI numerical fallbacks verified without provider calls.
- [x] Actual Render topology/worker requirements checked; concrete deployment/backup/rollback checklist prepared.
- [x] Refresh live web/worker revision and rollback IDs on 6 November; both run `64ed998a7e5f26fefd2d559fc2d7bb1873e24832`. Keep current task isolated; reconcile newer production changes before any release.
- [x] Investigate upstream gaps read-only and prepare [source repair/backfill plan](SOURCE_DATA_REPAIR_PLAN.md): 586 incomplete stored orders, confirmed lightweight overwrite, Meta persistence/filter/failed-metadata issues, five synthetic reproductions, exact six-order proposed canary. No production repair, resync or application-code edit performed.
- [x] Subsequent authorised local source repairs: lightweight financial projection, missing/zero/stale pair guards, non-deleted Meta reads, atomic completed-day reporting refresh through existing Sync Performance, failure-preserving account metadata and dry-run-only six-order tooling. See [verification](SOURCE_DATA_REPAIR_VERIFICATION.md): 224 passed / 34 pre-existing skips; 11 isolated Meta UI checks pass; three Shopify queries validate. No production apply, resync or OpenAI request.
- [x] Actual OS credentials checked in the existing Render Web Shell: Shopify read_orders/read_all_orders and served 2026-04 verified; Meta account/one-row Insights sample HTTP 200, served v26.0, AUD/Australia-Sydney. No secrets exported, DB writes or sync. [Exact commands/results](RENDER_READ_ONLY_PREFLIGHT.md).
- [x] Unwired financial-only apply/audit/rollback/reconciliation handler and refreshed six-order OS-credential dry run; 17 native synthetic canary tests plus 6 standalone-preflight tests pass. [Candidate/services/approval gates](SOURCE_DATA_CANARY_PREPARATION.md). No candidate commit/SHA or production execution.
- [ ] Current-production-base source-only integration, exact-candidate acceptance and separately approved release/financial/Meta canaries. Complete real-data reconciliation remains pending.
- [ ] Business-data AI commentary acceptance, credit entitlement/balance confirmation and complete upstream financial reconciliation.
- [ ] Local recorder playback acceptance (outside this configuration-only follow-up).
- [ ] Authorised review/commit/integration, database migration and web/worker release; none performed.
- [ ] User-configured business thresholds and explicitly enabled bounded policies; live writes remain disabled.
- Separate ChatGPT-to-OS plugin is not present in this repository; internal assistant and manual prompt helpers do not provide that external integration.

## Architecture and boundaries

- `app.py`: existing Streamlit navigation; `sports_cave_server.py`: Starlette routes.
- `os_accounts.py` / `sc_auth.py`: active account, role, page permissions and session-version checks. Single business deployment; existing business tables are not tenant-scoped.
- `supabase_backend.connect`: existing server-only PostgreSQL connection; additive reviewed SQL migrations in `run_migrations.py`.
- `sports_cave_worker.py`: existing supervised background process; keep canonical Render topology unchanged.
- Existing AI callers: `planning_ai.py`, `ads_final_review.py`, `seo_growth_intelligence.py`.
- Business sources: Shopify order/line ledger, Meta daily insight/account tables, CRM automation/send records, edition ledger, sync logs. Availability and completeness must be explicit.
- `task_recorder/`: validated locator-based Playwright runner, credential filtering, local helper and hosted device relay. No automatic desktop replay is authorised by this implementation.

## Verification constraints / external setup

- No production credentials or customer data in the development preview. Read-only business reconciliation is stored separately. The isolated minimal Sol connection probe succeeded; this does not enable AI in the full-app preview or production.
- Use a project in the organisation holding activated API credits; configure secrets in Render, never in chat or browser fields.
- User explicitly requested this full-app preview; it runs with synthetic accounts/data, no provider credentials, disabled unrelated business lifecycles and an egress-blocked Docker network. Live read-only reconciliation is separate from the preview.
- Live database migration and app/worker deployment require separate authorisation. A minimal real API probe is authorised once its local secret file is populated.
- Business thresholds and bounded write policies remain unconfigured/disabled until explicitly supplied.

## Local verification evidence

- `python tests/run_os_ai_checks.py`: 60 passed, synthetic PGlite database, mock provider, isolated AppTest. Includes scheduled worker → verified CRM task.
- `tests/run_os_ai_native_checks.py`: 25 passed on PostgreSQL 17.6 / Python 3.12.15, including concurrent scheduler/claim winners and usage reservations.
- `python tests/run_os_ai_regressions.py`: 46 passed / 1 baseline failure. `reporting_page.py` equals HEAD and lacks the string expected by `test_reporting_tables_are_paginated_and_detail_driven`.
- `python run_migrations.py --only 20261101213735_os_ai_automation.sql --check`: passed, no connection.
- `python run_migrations.py --deploy --check`: SHA-reviewed manifest passed, no connection.
- `python scripts/validate_render_topology.py`: passed; canonical primary untouched.
- `git diff --check`: passed.
- Logs retained in this task worktree's ignored `.tmp-ai-checks.log` / `.tmp-ai-regressions.log`.
- PGlite serialises transactions; the additional native PostgreSQL run exercises independent concurrent connections. Production soak/restart tests remain pending. Real AI output is not simulated as an accepted connection.
- Full follow-up results, credentials and blockers: [AI_CONFIGURATION_VERIFICATION.md](AI_CONFIGURATION_VERIFICATION.md). Release steps: [AI_DEPLOYMENT_CHECKLIST.md](AI_DEPLOYMENT_CHECKLIST.md).
