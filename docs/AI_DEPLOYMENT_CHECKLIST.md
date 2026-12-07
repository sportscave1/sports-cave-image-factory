# AI deployment checklist — prepared, not authorised or executed

> **12 November candidate scope.** Existing Planner, Ads Final Review and SEO retain their current OpenAI integration. The shared limits and kill switch apply to the new AI workspaces. References below to migrating existing callers describe the original Studio patch.

Use with [verification evidence](AI_CONFIGURATION_VERIFICATION.md).
No additional service, database, Redis instance, cron job or paid plan has been created.

## Observed hosting, refreshed 6 November 2026

Confirmed workspace: Nathan’s workspace (`tea-cut91gtsvqrc73e5acs0`).

| Component | Existing service | Current configuration |
|---|---|---|
| Primary web | `sports-cave-os` / `srv-d8kl4on7f7vs73dvavv0` | Standard, Oregon, one instance; `python sports_cave_server.py`; health `/_stcore/health` |
| Shared worker | `sports-cave-seo-worker` / `srv-d9ujm9navr4c73amurgg` | Starter, Oregon, one instance; `python sports_cave_worker.py` |
| Other supporting services | Existing webhook receiver and SEO daily sync | Unchanged; no AI secrets/worker duplication required |

Both build with `pip install -r requirements.txt`; both auto-deploy from main.
Both currently run commit `64ed998a7e5f26fefd2d559fc2d7bb1873e24832` (4 November).
Recorded live web deploy: `dep-dbmegs95efls73e3trrg` (finished 5 November 20:38 UTC).
Recorded live worker deploy: `dep-dblcdgm7bikc73ah4kjg` (finished 4 November 05:48 UTC).
These are the observed prior artifacts, not a promise they will still be current at release; refresh immediately before an authorised deployment.
Task base is `6e2805d058713cc64cfa70e7a85ee23ea66db7e1`: **do not deploy this old-base task directly**.
Preserve and reconcile intervening production changes in an authorised integration candidate.

The web currently has pre-deploy command `python run_migrations.py --only 20260901_os_repair_requests.sql`.
It does not include the AI migration. The existing web startup executes the SHA-reviewed deployment manifest before listening, which will include the AI migration.
Review the existing pre-deploy command in the release candidate; do not replace it blindly or run all historical migrations.

Earlier 2 November worker metrics sampled across one hour: about 204–205 MiB used / 512 MiB limit, 0.040–0.049 CPU units.
This is an idle/background baseline, not a load test with AI running.
No new fixed hosting charge is required by the implementation. Existing plans remain billed; AI tokens, database growth and any later approved capacity upgrade may add cost.
Do not create or upgrade hosting automatically. [Render workers](https://render.com/docs/background-workers), [pricing](https://render.com/pricing).

## Before any production action

- [x] Local Sol model, real generation, actual usage and synthetic assistant UI accepted. Do not repeat the paid probe for this checklist.
- [ ] Account owner confirms remaining credit entitlement/balance and keeps recharge disabled. Application usage is not a credit balance.
- [ ] Complete the separately authorised stages in [source repair/backfill plan](SOURCE_DATA_REPAIR_PLAN.md), then reconcile missing Shopify values, provider coverage, fresh Meta insights/timezone/attribution, refunds and real commentary. The source-repair release must include the webhook writer; an AI web-only release does not stop the financial overwrite.
- [x] Local source repair foundation and financial-only dry run completed; [focused verification and exact release gates](SOURCE_DATA_REPAIR_VERIFICATION.md). These source repairs add no migration or paid service. Their deployment and data canaries are not authorised; the AI migration remains a separate deployment requirement.
- [x] Follow-up trusted Render preflight and local financial apply/audit/rollback preparation completed: [three-service candidate and canary gates](SOURCE_DATA_CANARY_PREPARATION.md), [exact read-only commands](RENDER_READ_ONLY_PREFLIGHT.md). Source-only release must include the existing webhook writer and exclude unrelated AI work. No candidate SHA exists yet; updated six-order manifest remains review-only.
- [ ] Obtain explicit authorisation to commit/integrate. Reconcile task changes with the verified current production revision; rerun combined tests and full-app preview on the exact candidate.
- [ ] Record the exact candidate SHA and previous web/worker deploy IDs. Obtain separate explicit production release/migration authorisation.
- [ ] Review [canonical topology](RENDER_SERVICE_TOPOLOGY.md); run `python scripts/validate_render_topology.py`.
- [ ] No Blueprint change is required. If any later Blueprint sync is proposed, inspect its preview and reject creation of another primary application.
- [x] Restore the local synthetic preview dump and replay the new migration in disposable PostgreSQL 17.6: all 16 table fingerprints unchanged, private RLS/public-role denial preserved.
- [ ] Confirm a recoverable **production** database backup and retention before release. Test restoration into an appropriately secured staging environment; never put live customer data into the development preview. The completed synthetic restore does not meet this production gate.
- [x] Read-only live metadata confirms PostgreSQL 17.6, both anon/authenticated roles, and absence of `os_ai_private` as of 6 November.
- [ ] Confirm the actual trusted server role's schema-creation privileges and compatible production connection path without exposing its credentials.

## Database

- [ ] Review `migrations/20261101213735_os_ai_automation.sql` and its SHA
  `aeb74ccce8f04c74b75293b3ca976f3f4a2a341b4a86a4eafbfcdd87208d6c49`.
  It creates three new tables/indexes in `os_ai_private`, enables RLS, revokes public/anon/authenticated access, and does not alter existing business tables.
- [ ] Run `python run_migrations.py --only 20261101213735_os_ai_automation.sql --check` and `python run_migrations.py --deploy --check` on the candidate.
- [ ] The authorised migration path is the existing web startup manifest. If a separately authorised advance migration is chosen, use only
  `python run_migrations.py --only 20261101213735_os_ai_automation.sql` in the trusted server environment.
- [ ] Verify the tracking row, three tables, indexes, RLS and role grants afterward. Check existing business row counts and application reads remain unchanged.
- [ ] Verify the combined deployment manifest on the candidate against a restored staging copy. The local checks exercised the new migration, not a full production restore of every historical migration.

## Environment and service rollout

In Render → Nathan’s workspace → each **existing** web/worker service → **Environment**, add:
`OPENAI_API_KEY` as a server secret, `OPENAI_ORG_ID`, `OPENAI_PROJECT_ID`.
Use the same API project on both; preserve the existing database and all unrelated secrets.
Do not put these values in Git, a frontend field, a public URL or a chat.
Model and token controls are stored in Developer → AI; `OPENAI_TEST_MODEL` is only used by the local probe.
The user reports the Render secret is already configured; its value was not retrieved or changed.
Verify presence on each existing service at authorised release time rather than replacing it.
For local probes, the existing restricted file is
`C:\Dev\SportsCaveWorktrees\.studio\runtime\20261101-d2835a7c\ai-secrets.env`;
it is already configured. This implementation requires `OPENAI_ORG_ID` and
`OPENAI_PROJECT_ID` as well as the key, even for a project-scoped key. The
credential-free synthetic web preview deliberately does not load this file.

- [ ] Stage only after production authorisation. Render **Save only** stores values for a later deploy; a normal deployment applies them. A restart reuses an existing deploy snapshot and should not be relied upon to activate new values. [Environment docs](https://render.com/docs/configure-environment-variables), [deploy docs](https://render.com/docs/deploys).
- [ ] First release: `SPORTS_CAVE_AI_ENABLED=0` on both; `SPORTS_CAVE_AI_WORKER_ENABLED=0` on both. Durable AI config and all four policies default disabled/zero-ceiling/dry.
- [ ] Deploy the exact approved candidate to the existing web, preserving its start command and health check. Verify migration completion before turning on the worker.
- [ ] Deploy the same candidate to the existing worker, preserving its start command and operational CRM supervisor.
- [ ] Verify web/worker live SHAs match the candidate and ordinary login, Orders, CRM, Ads and Edition Ops still load under approved read-only smoke checks.
- [ ] Then enable `SPORTS_CAVE_AI_ENABLED=1` on both and `SPORTS_CAVE_AI_WORKER_ENABLED=1` on the worker only, using an authorised configuration deploy.
- [ ] In Developer → AI set the locally accepted `gpt-6.1-sol` (recheck project access at release), explicit token/rate/concurrency limits, enable generation and Connection test only. One production-path acceptance request requires its own authorised rollout; verify recorded model/token usage before enabling Assistant/Brief. Do not rerun the already accepted local probe.
- [ ] Open Developer → AI diagnostics: fresh worker heartbeat, no scheduler error; verify queued manual job reaches completed and Activity shows its saved report.
- [ ] Confirm usage ceiling/failure handling and cached reopening. A token ceiling must accommodate one maximum-input-plus-output reservation. No API balance is inferred.
- [ ] Keep all production schedules and write policies disabled until manual source reconciliation is signed off.

## Scheduler acceptance

There is no new cron service: an opt-in thread in the existing continuously running worker polls jobs every five seconds and schedules every thirty seconds.
The browser can be closed. The worker needs the same database, API project environment and deployed code as the web.
No local helper, browser session, Redis or persistent disk is required.
Native local evidence covers competing scheduler processes, one winning claim,
same-Sydney-date deduplication, permission/policy-version rechecks, 23/25-hour
reporting days and 08:00 across both DST transitions. This is not evidence of
production worker uptime. The live environment values are not exposed by the
read-only service metadata connector; no claim is made that its secret/flag
values were inspected. The AI schema and task code are not deployed there.

- [ ] Retain the 08:00 `Australia/Sydney` schedule. It is 21:00 UTC on the previous day during AEDT, 22:00 UTC during AEST; do not hard-code a UTC cron.
- [ ] After acceptance, explicitly enable only the daily brief policy and clear dry-run. Test once with browser closed, inspect the saved source/report and verify one job per owner/workflow/Sydney date.
- [ ] Confirm worker restart recovery and stale-heartbeat alerting operationally. Database leases are 90 seconds, heartbeat every 15 seconds, max three safe attempts; uncertain assistant jobs pause instead of replay.
- [ ] Today's missed due time catches up after restart. Earlier missed dates need manual reports; no automatic backfill is implemented.
- [ ] Monitor memory, CPU, database connections, backlog, scheduler error and provider usage before considering any upgrade.
- [ ] Stale CRM/ad anomaly workflows stay off until the owner supplies intervals/thresholds and approves bounded internal actions. No automatic advertising spend changes are supported or enabled.

## Rollback

- [ ] Disable AI generation in Developer → AI; disable affected workflow policies and cancel pending jobs. This blocks new work; an already submitted API request may still consume tokens.
- [ ] If the application UI is unavailable, perform an authorised configuration deploy setting both AI rollout/worker flags to 0. Preserve ordinary existing CRM/SEO settings.
- [ ] Roll the existing web and worker back to the recorded compatible prior artifacts above (refresh IDs before release); coordinate with main auto-deploy so it does not immediately redeploy the faulty candidate. Dashboard rollback disables auto-deploy for that service; API rollback does not. Verify each service explicitly.
- [ ] Check rollback environment snapshots: Render reuses the old deploy environment, while dashboard settings retain their current values. Ensure the selected artifacts cannot reactivate AI workers; do not assume rollback reverses database/data changes.
- [ ] Keep the additive AI schema and audit/report/usage records. Application rollback does not reverse database migrations. Do not drop the schema or restore an old database over newer business writes.
- [ ] Compare health, login and ordinary business reads; verify AI worker no longer consumes jobs. Reconcile uncertain provider outcomes and retain usage/audit history.
- [ ] Only if a database repair is actually needed, prepare a separate reviewed recovery from the validated backup with an explicit data-loss assessment and authorisation.
[Render rollback behaviour](https://render.com/docs/rollbacks).
