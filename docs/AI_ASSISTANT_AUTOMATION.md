# Integrated AI assistant and automation

> **12 November candidate scope.** Existing Planner, Ads Final Review and SEO retain their current OpenAI integration. The shared limits and kill switch apply to the new AI workspaces. References below to migrating existing callers describe the original Studio patch.

Implemented locally in Studio task `20261101-d2835a7c`, based on
`6e2805d058713cc64cfa70e7a85ee23ea66db7e1`. No commit, deployment, production
migration or external business write was performed. The 6 November follow-up made
real bounded OpenAI test requests; the latest Sol generation succeeded and its
25-token provider usage reconciles to the local database. Earlier rejected attempts
are retained in the dated verification results. AI remains disabled after testing.
The subsequent manual OS assistant UI test uses saved Sol settings and user-selected
synthetic data; its 1,258-token response reconciles to source records and recorded usage.
A separate ChatGPT-to-OS plugin is not implemented in this checkout.
See [implementation checklist](AI_IMPLEMENTATION_CHECKLIST.md).
Configuration follow-up: [verified results and remaining setup](AI_CONFIGURATION_VERIFICATION.md),
[concrete deployment/rollback checklist](AI_DEPLOYMENT_CHECKLIST.md).

## Application architecture and access

The existing Streamlit application (`app.py`) owns all four new workspaces.
Starlette (`sports_cave_server.py`), signed account sessions (`sc_auth.py`),
active account/page permissions (`os_accounts.py`), and the server-only
PostgreSQL connection (`supabase_backend.connect`) remain the application foundation.
No separate application, web service, database account or public AI endpoint is added.

`os_ai/service.py` is the shared OpenAI gateway, including the existing planning,
ad-review and SEO callers. `os_ai/data.py` owns bounded read-only queries and
Decimal calculations. `os_ai/actions.py` owns validated internal writes and exact
approvals. `os_ai/jobs.py`, `automation.py` and `worker.py` provide durable jobs in
an optional thread of the existing `sports_cave_worker.py` supervisor.

This OS is a **single-business deployment**, not a multi-tenant SaaS application.
Existing source tables have no general tenant key. New private records have a
fixed server scope and an owner; callers cannot supply a tenant or SQL query.
Conversations, reports, drafts, alerts and jobs are owner-scoped. Global settings
and usage are administrator-only. Account status and source page permissions are
rechecked for every tool and execution. Historical answers are blocked after
their source permissions are revoked. Session versions are checked on page load.
Only AI Assistant is assignable to workers; the other new pages require an admin.

The additive `os_ai_private` schema has RLS enabled and no public Data API policies;
`anon`, `authenticated` and `PUBLIC` have no schema/table privileges. Access is
through the trusted existing server connection. A future multi-business deployment
would require tenant isolation throughout the existing business schema first.

## Where to use it

| Location | Behaviour |
|---|---|
| Developer → AI | Connection test/status, project model discovery, model ID, feature switches, shared token ceiling, rate/concurrency limits, kill switch, usage and worker diagnostics |
| AI Assistant | Saved conversations, suggested questions, explicit source/period selection, background requests, cancellation, evidence and supporting workspace links; action preview/approval controls |
| AI Daily Brief | Generate Report Now, saved immutable snapshots, explicit new versions, comparisons/trends, source freshness and schedule controls |
| Automations | Four versioned workflows, configurable policies, dry runs, activity/results, internal alerts, drafts, audits and recorder assessment |
| Home → CRM follow-ups | Tasks created by the action catalogue and stale-follow-up workflow |

The assistant uses selected authorised sources, not unrestricted autonomous tool
selection. Model text cannot execute actions. Its text is rendered without HTML
or remote images; supporting links come from code. The action form shows validated
parameters before a separate approval and execution. Drafts stay in the AI
workspace for review/manual transfer to the established editors.

## Source map and metric definitions

| Source | Available evidence and source permission | Explicit limits |
|---|---|---|
| Shopify order ledger | Orders permission; currency/market order totals, order count, AOV, refund-status counts, order IDs | Ledger coverage is not proven complete; refund amounts/event dates are not consistently stored |
| Product/edition ledger | Edition Ops permission; ordered product units, edition totals/status/cursor | Ordered units are not net of returns; cursor is not sold units; product net revenue unavailable |
| Meta insights/accounts | Meta Review permission; spend, purchases, CPA, attributed revenue/ROAS, campaign/ad rankings | Base-grain rows only; account timezone; historical attribution window unknown; no Google Ads reader |
| Support CRM | Email permission; open follow-up statuses, assigned internal user IDs, update time | No message bodies, contacts or notes; no existing sales-deal pipeline |
| CRM activity | CRM Reports permission; send-status counts and customer-event counts | Test sends excluded; events are not unique customer counts or a conversion attribution model |
| Operations | Worker Health permission; order-line allocation exceptions | Does not claim complete operational monitoring |
| Integration history | Worker Health permission; recorded outcomes in `ads_sync_logs` | Only logged sources; no invented connectivity check or inferred successful sync |

Store order-total revenue is the sum of eligible stored `total_price` values,
including the order's tax/shipping/discount treatment, **before refund deductions**.
Cancelled, test and unpaid orders are excluded. Paid, partially paid, partially
refunded and refunded orders remain eligible: this is order value, not cash
collected. AOV is total eligible order value divided by eligible order count.
Refund-status counts do not represent refund dollars; refund amount and net
revenue remain unavailable. Missing amount/currency invalidates the affected group's monetary total;
populated currency subsets remain labelled incomplete when other orders have missing currency.
Financial coverage warnings suppress currency-group percentage comparisons across incomplete days;
unknown Meta currency also suppresses its monetary totals and ratios.
Currencies are never combined or converted.

Meta CPA is summed spend / summed attributed purchases. Attributed ROAS is summed
purchase value / summed spend. A zero denominator is unavailable. These are
platform-attributed metrics, separate from store revenue. Ad rankings show observed
ROAS and sample sizes, not statistical significance or profitability. Daily Meta
aggregates cannot be rebucketed from an account timezone to Sydney; labels and
limitations retain that distinction. No profitability target is supplied by code.

Sales and advertising comparisons use `(current - previous) / previous * 100`,
with missing/zero baselines unavailable. Accounts, currencies and timezones must
match. The daily brief defaults to yesterday's completed Sydney calendar day,
the preceding day, the same weekday last week and a seven-day trend. CRM and edition
metadata are current snapshots, not historical reconstructions.

Readers accept only start/end dates, bounded to 1–31 completed days. Queries stop
at 10,001 rows and refuse oversized sources instead of presenting partial totals.
Detail examples have explicit caps. Model context uses aggregate evidence and at
most ten items per list, with truncation indicators; full authorised snapshots
remain in the saved record. Email/credential patterns are redacted, and source
strings are untrusted data. Imported text cannot change tool permissions or policies.
Freshness timestamps and unverified coverage remain visible, including when data
is empty, delayed or missing. Links open existing workspaces; record IDs are shown
where existing deep-link routing is unavailable.

## Actions, schedules and recovery

Supported actions: create Home CRM task, update existing support status, save a
customer-message draft, save an advertising draft, and save an internal alert.
Advice, draft-only, exact approval and explicitly configured automatic policies
have separate checks. Approved source state is locked and rechecked; changes
invalidate the approval. Writes, verification and success audit are one database
transaction. Existing Home task creation retains its human-activity audit hook;
automated tasks do not count as human work. No automated rollback is claimed.

General campaign status/budget changes have no reviewed suitable backend handler.
Live customer sending, ad publication, product publication and edition allocation
retain their established workflows and are not exposed as AI actions. Thus there
is no external action to blindly retry. Future provider handlers must add exact
approval, provider-specific reconciliation and uncertain-outcome handling before
being admitted to the catalogue.

All four workflows begin **disabled and dry**. Daily brief defaults to 08:00
Australia/Sydney. Stale CRM requires an explicit interval. Advertising alerts
require an account, currency, metric threshold and minimum purchase sample.
Sync alerts poll newly recorded failed/error sync events since the saved policy
version; they do not register new webhooks. Internal live execution requires the
listed action policy and per-run cap. No automatic advertising spend changes exist.

The worker runs without a browser, polls jobs every five seconds and schedules
every thirty seconds. A per-owner queue cap is ten pending jobs. Advisory locks,
unique keys, job leases and a heartbeat prevent duplicate schedules and concurrent
execution of the same workflow/conversation. A repeated Sydney date does not create
another scheduled run. After downtime, today's due schedule catches up; older
missed days are not automatically backfilled. The default 08:00 avoids the DST
transition hour; a custom skipped local time runs at the next available tick.

Jobs have at most three safe attempts; assistant generations are never retried
after an expired lease because the provider may have completed them. Paused/failed
jobs stay visible. Cancellation is checked between steps; an already submitted
provider call may still consume tokens. Explicit brief regeneration creates a new
linked record. A numerical snapshot is saved before commentary and returned on
retry/reopen without another AI request. AI failures retain numbers and explain
unavailable commentary. Deterministic workflows do not require AI credentials.

## Credentials and authorised hosting rollout

These are remaining operator steps, not actions performed by this implementation.
Production changes require fresh explicit authorisation under repository rules.

1. In the OpenAI API platform, select the organisation holding the activated credits,
   create/select its project, and create a server project key. Check that project's
   model permissions and billing/credit state there. Connecting a key imports no
   ChatGPT conversations, memory or subscription features. Do not paste the key into
   chat, source, frontend fields or logs.
2. In Render, use the **existing** `sports-cave-os`
   (`srv-d8kl4on7f7vs73dvavv0`) → Environment and existing
   `sports-cave-seo-worker` (`srv-d9ujm9navr4c73amurgg`) → Environment. Set secret
   `OPENAI_API_KEY` and server values `OPENAI_ORG_ID`, `OPENAI_PROJECT_ID` for the
   same project on both. Keep existing database/other integration secrets intact.
   Choose **Save only** while preparing an authorised release; a normal deploy is
   needed to activate environment changes (a restart may retain the prior environment snapshot). Never put production secrets into a
   development preview.
3. Review/commit/integrate only with authorisation, then deploy the exact reviewed
   revision to the existing web and worker. Preserve the web start command
   `python sports_cave_server.py` and worker `python sports_cave_worker.py`.
   Actual Render commands and current live SHAs were inspected read-only in the follow-up;
   see the deployment checklist and reconfirm before rollout. No Blueprint or `render.yaml` change is needed. Always
   run the topology guard and inspect any Blueprint preview before a separately
   authorised sync; reject creation of another primary service.
4. Apply `migrations/20261101213735_os_ai_automation.sql` through the SHA-reviewed
   runner. It is included in `DEPLOYMENT_MIGRATIONS`, so the existing migration-aware
   web startup applies it before opening its port. A separately authorised targeted
   operation can use `python run_migrations.py --only 20261101213735_os_ai_automation.sql`.
   Do not run an untargeted historical migration replay. Start the AI worker only
   after the schema exists and both processes run the same revision.
5. Set `SPORTS_CAVE_AI_ENABLED=1` on web and worker. Set
   `SPORTS_CAVE_AI_WORKER_ENABLED=1` on the worker only. Keep normal existing worker
   settings. Without both worker gates, new requests remain queued; Developer → AI
   shows the worker's last heartbeat and scheduler error. Flags default off.
6. As admin, open Developer → AI. Choose an accessible Responses model using
   **List project models** (accessibility does not prove Responses compatibility).
   Configure a deliberate positive rolling token ceiling large enough for one
   input/output reservation; enable generation and **Connection test**. Press
   **Test Connection**. Only a successful actual response marks the current
   key/org/project/model combination verified. Then enable selected features.
7. Generate a manual brief first and compare the stored snapshot with Orders,
   Meta Review and CRM. Keep internal write policies disabled while reviewing
   dry-run results. Enable the daily brief schedule explicitly when satisfied.

No cost estimate is shown without verified model pricing. This application cannot
read your current OpenAI credit balance. The token ceiling covers all shared callers
and concurrent reservations in a rolling 24-hour window. Each attempt reserves
maximum input plus output; exact provider usage replaces it on completion.
Uncertain outcomes keep the full reservation. Three-minute reservation leases release
concurrency, not the 24-hour charge. Requests count input tokens before generation,
have 15/40-second total count/generation deadlines and five-second connect timeout.
Only explicit temporary 429 rejections with a short Retry-After get one retry.
Credential, model, exhausted-credit and uncertain-response failures have distinct
safe errors. No purchase or recharge is attempted.

The AI kill switch blocks new generations across old and new features. Numerical
reporting, ordinary OS pages and configured deterministic internal workflows remain
available. Disable each workflow or the worker environment gate to stop automation.
Existing planning/ad-review/SEO AI now also requires this shared configuration;
legacy model/key aliases do not bypass the common ceiling.

## Recorder and credit use

The existing recorder, locator-based browser runner, native helper and device relay
remain unchanged. The new review-only bridge validates exported workflows, excludes
input values, URLs, local paths and screenshots, then accepts only typed catalogue
suggestions. Edited review copies are saved separately and never become executable
commands automatically. Existing pause/cancel/takeover and fail-closed session/layout
checks remain required. Offline helpers, locked PCs and missing applications do not
trigger broader permissions or repeated uncertain submissions. Local browser/native
playback and these failure scenarios still require acceptance on an isolated local
machine; they were not tested here.

Questions, daily briefs, stale follow-ups, advertising alerts and sync-failure alerts
no longer need the recorder. AI credits are used by connection tests, assistant
answers, optional brief commentary, recorder analysis and enabled legacy planning,
ad-review and SEO generation. Source retrieval, calculations, saved-history reads,
schedules, conditions, dry runs, approvals, internal writes and alerts use ordinary
code. A manual regeneration is a new optional AI generation; reopening is not.

## Local verification and remaining acceptance

On 2 November 2026, 60 focused tests passed, including synthetic PostgreSQL source
queries, atomic action/audit rollback, owner/scope isolation, RLS denial, permissions,
exact approvals, usage reservations, source limits, DST, provider failures,
cancellation, event deduplication, recorder redaction, four isolated Streamlit page
renders, and a schedule → worker → verified internal CRM task workflow.

The broader regression harness runs 47 selected existing contracts: 46 pass and
one pre-existing assertion fails in
`WeeklyReportingContractTests.test_reporting_tables_are_paginated_and_detail_driven`.
It expects `list_activity_entries_page` in unchanged `reporting_page.py`; the
starting HEAD lacks that string and the working file equals HEAD. No unrelated
reporting change was made to mask this failure.

Reproduce with an isolated Python environment satisfying `requirements.txt`:

```powershell
npm --prefix tests/fixtures/ai ci
python tests/run_os_ai_checks.py
python tests/run_os_ai_regressions.py
python run_migrations.py --only 20261101213735_os_ai_automation.sql --check
python run_migrations.py --deploy --check
python scripts/validate_render_topology.py
git diff --check
```

The harness uses fabricated data in memory-only PGlite, a loopback fixture token,
allowlisted environment and mock provider responses. Its single database backend
serialises transactions: it validates SQL and reservation logic but does **not**
prove PostgreSQL lock contention by itself. The follow-up added 25 passing native
PostgreSQL 17.6 tests with independent concurrent connections, using Python 3.12.15.
Production restart/soak acceptance remains pending. Actual business data was then
queried read-only and reconciled outside the synthetic preview; missing order fields
and stale advertising data prevent complete financial acceptance.

The user subsequently requested a full-app preview. It was verified in a guarded,
credential-free Docker environment with synthetic data and external egress blocked;
all AI pages and worker-to-report/activity integration were exercised. Remaining
acceptance: real-business commentary and complete upstream financial coverage,
authorised migration/deployment on an integrated current revision, worker uptime
across production restarts, and local playback. Detailed evidence and limitations
are in [configuration verification](AI_CONFIGURATION_VERIFICATION.md).

The 6 November follow-up accepted real Sol generation/usage and one synthetic
assistant UI answer without enabling recurring operation. A fresh 5 November
real numerical brief was reconciled read-only outside the preview; six of eight
ledger orders lack financial fields that Shopify holds, and Meta is stale.
The local synthetic backup was restored and its migration replay preserved all
16 table fingerprints. No further paid requests or new features were added.

First recommended real-world trial: manually generate yesterday's **read-only daily
brief**, reconcile each currency/account with source pages, then enable its 08:00
schedule. Trial stale CRM follow-ups in dry mode after choosing your follow-up
interval; only then authorise bounded internal task creation.

## Official references used

- [Responses API](https://developers.openai.com/api/reference/python/resources/responses/methods/create)
  and [input token counting](https://developers.openai.com/api/reference/python/resources/responses/subresources/input_tokens/methods/count)
- [OpenAI API authentication](https://developers.openai.com/api/reference/overview),
  [API errors](https://developers.openai.com/api/docs/guides/error-codes),
  [ChatGPT API credits](https://developers.openai.com/api/docs/guides/chatgpt-api-credits)
- [Render environment variables](https://render.com/docs/configure-environment-variables)
- [PostgreSQL locks](https://www.postgresql.org/docs/current/explicit-locking.html)
  and [Supabase RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)
