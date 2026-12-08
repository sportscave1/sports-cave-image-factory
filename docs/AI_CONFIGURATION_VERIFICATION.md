# AI configuration and verification — updated 6 November 2026

Task `20261101-d2835a7c`; owner `codex-ai-20261102-01a19909`. Local uncommitted changes only.
Production access during this follow-up was **read-only**. No deploy, migration, provider business write, recharge change, or scheduled policy activation occurred.
The user authorised a full local preview and read-only hosting/source checks for this follow-up.
See [deployment checklist](AI_DEPLOYMENT_CHECKLIST.md) and [implementation guide](AI_ASSISTANT_AUTOMATION.md).

## Outstanding-check completion — 6 November 2026

This follow-up retained the already accepted model/usage, synthetic assistant UI and full-shell workspace evidence below. It made **no OpenAI requests**, repeated no paid acceptance test, and added no application features. The numerical report uses actual read-only business sources; synthetic preview/restore tests remain separately labelled.

Final local read-only checks: web health HTTP 200; AI disabled and zero enabled policies in all four verification databases; no active jobs; preview/probe usage unchanged and real-reconciliation usage empty. Evidence: `.tmp-ai-verification/final-local-state-20261106.json`. Studio static/syntax/secret checks and `git diff --check` pass. No production flags or paid-recharge settings were changed.

| Check | Status and evidence |
|---|---|
| Developer → AI, Assistant, Daily Brief, Automations, Activity | **Completed locally.** Retained full-app evidence below; settings/assistant follow-up on 6 November. No new UI code change requires repeating it. Cosmetic text/card limitations remain documented. |
| Local secrets, Sol model and recorded usage | **Completed previously.** No new request or secret change. IDs are required by this implementation; exact local/Render locations below. |
| Migration compatibility and recoverable local backup | **Completed locally.** Restored the saved synthetic preview dump into new disposable PostgreSQL 17.6 database `ai_restore_20261106`, then replayed the SHA-reviewed migration. Row counts and hashes of all 16 restored tables were unchanged, including eight synthetic orders and the accepted assistant usage record. All three private tables retain RLS; anon/authenticated cannot access the schema. Evidence: `.tmp-ai-verification/backup-restore-20261106.json`. This is not a full production backup/restore rehearsal. |
| Yesterday's real numerical brief | **Completed with explicit source gaps.** Actual application readers/calculations and saved report for 5 November reconcile to independent SQL; eight specific order IDs also checked directly against Shopify. Details below. |
| Saved-report cache, duplicate generation and numerical fallback | **Completed.** Three reopens and same-key retry retain the report ID; disabled AI and genuinely absent credentials preserve numbers, with a traceable new regeneration version. Zero transport calls and zero usage rows. |
| Scheduler requirements, duplicate prevention and Sydney DST | **Completed locally; production endurance pending.** Retained native concurrent scheduler/claim tests, 23/25-hour day tests and 08:00 transition tests. Existing worker is sufficient; no new hosting service is required. |
| Existing reporting regression | **Completed investigation.** Exact unchanged starting-revision failure reproduced; independent Daily Brief pipeline does not import the affected page. Evidence below. |
| Deployment and rollback plan | **Completed plan only.** Live web/worker metadata refreshed read-only on 6 November; both now run `64ed998a7e5f26fefd2d559fc2d7bb1873e24832`. No production AI schema exists. No environment values, schedules or deployments were changed. |
| Complete financial acceptance | **Blocked by upstream data.** Six of eight OS orders have blank financial fields; Meta latest stored day is 26 June. Full provider day coverage, refund events and attribution remain unverified. |
| Release acceptance | **Pending authorisation and prerequisites.** Current-revision integration, full production backup restore, trusted-role privileges, migration, matching web/worker release, manual report acceptance and browser-closed/restart observation. No production action is authorised. |

### Current real Daily Brief: 5 November

Reporting interval: **5 November 00:00–6 November 00:00 Australia/Sydney**,
UTC **[4 November 13:00, 5 November 13:00)**. Captured 6 November 08:38:59 AEDT; report generated 08:43:09 AEDT.
The 51 exact bounded application queries across eight days returned 559 rows in read-only transactions against the existing Supabase project.
No customer identities, addresses, email bodies or notes were fetched. Real evidence and report are outside the development preview's mounted directories:
`C:\Dev\SportsCaveWorktrees\.studio\runtime\20261101-d2835a7c\reconciliation-20261106`.
Only isolated `ai_reconciliation_20261106`, never preview database `ai_acceptance`, stores this report.

- Eight eligible OS orders. Two populated AUD totals sum to **425.45 AUD** (subset AOV 212.725 AUD); six have no amount/currency. Financial comparisons are correctly suppressed.
- A read-only Shopify query for those same eight IDs returns **1,908.85 AUD** total (AOV 238.60625 AUD for those IDs). All are PAID, within the reporting interval, and shop/presentment currencies agree at AUD. Both populated ledger amounts match exactly; six missing amounts account for the 1,483.40 AUD difference. These external values were not silently substituted into the persisted OS report.
- This was a specific-ID provider check, **not proof of complete provider day coverage**. Lifetime refunds for these eight orders are zero; that does **not** establish zero refunds occurring yesterday across all store orders. OS refund-event amounts/net revenue remain unavailable.
- Seven-day stored order counts, 30 October–5 November: **4, 8, 5, 3, 3, 7, 8**. Same weekday last week: four. All days have incomplete financial coverage. Fresh results supersede historical snapshots; do not combine amounts captured on different days.
- Fifteen ordered units across six products; 356 current edition records (50 examples retained). Product net revenue and returned units are unavailable.
- No Meta base-grain rows for this reporting period. Fresh global metadata confirms latest reporting day **26 June**, latest sync **26 June 07:47:02 UTC**, latest logged attempt **13 September**, status **error**. Account currency/timezone are null; historical attribution window is unknown. Spend, purchases, CPA, ROAS and creative ranking are **unavailable, not zero**. Meta-attributed value must remain separate from store order totals.
- CRM: 17 accepted sends; 17 sent, 17 delivered, 32 opened, three clicked events. Counts are events, not unique customers. Last send update 5 November 12:31:46 UTC precedes day close; complete source coverage is unverified. No stored open support follow-ups; a complete sales-deal pipeline is unavailable.
- Operations: 51 **current** exceptions (32 Error, eight Needs Edition Setup, four Needs product mapping, four Sold Out, two Cancelled, one Needs Edition), not 51 new failures yesterday.

Sales latest stored sync is 5 November 11:45:58 UTC, before period close. Recent rows alone do not establish complete provider coverage.
Across these eight rows, only two inspected raw REST amount fields and no GraphQL amount fields are present. The blank ledger columns are a persisted source gap, not merely a report formatting issue. Root cause/backfill was not changed.

Report ID: `08cc11d2-98b8-4bf8-a57f-c362c7b524c2`; missing-credentials regeneration:
`7089925e-9397-4006-b138-beaf00ba8e1f`. Source SHA256:
`92eded7694e51322bd8878696a594e20227f84f4f5447e170ee24947717022c5`.
Files: `daily-brief-2026-11-05.json`, `DAILY_BRIEF_2026-11-05.md`, `backend-evidence.json`, `query-plan.json`, `shopify-financial-evidence.json`, `freshness-evidence.json` in the private directory above. Do not commit raw business evidence.
The readable report is a numerical report with verification notes, not generated AI commentary.

**Source-repair follow-up:** the user subsequently authorised the investigation and plan. [SOURCE_DATA_REPAIR_PLAN.md](SOURCE_DATA_REPAIR_PLAN.md) records confirmed lightweight-order overwrites, the failed Meta deleted-object filter, live-page/cache versus persisted-data separation, and a failure path that erases Meta account metadata. The audit found 586 of 690 stored orders incomplete. Five synthetic reproductions and read-only evidence support a staged repair plan; no repair or resync was performed. Local implementation is the next decision; production release/backfill requires separate approval.

## Manual assistant UI verification — 6 November 2026

The user selected **synthetic preview records**, not the retained real business snapshot.
`OPENAI_TEST_MODEL=gpt-6.1-sol` is now saved in the existing restricted local secret file; all other secret-file entries were verified unchanged.
The actual assistant does **not** use that variable: its model is `body.model` in `ai_acceptance.os_ai_private.records`, `scope='sports-cave'`, `kind='config'`, `dedup_key='global'`.
That shared Developer → AI setting is now `gpt-6.1-sol`, confirmed through the settings UI. Unrelated settings were preserved.
The disposable preview database was empty after its runtime reset; its existing test schema/account were restored before configuration.

The real OS login, AI Assistant page and **Ask assistant** button created one conversation and queued one job.
A guarded, one-shot local runner invoked the existing `Jobs.claim` and `worker.process` path for that exact assistant job.
The ordinary permission checks and `BusinessTools.sales` read the local PostgreSQL source with a read-only transaction. No source adapter or simulated model response was substituted.
The web preview remained isolated, without provider credentials. Only the one-shot runner received the local OpenAI secrets; it never started the normal worker loop or scheduler.
Generation was temporarily enabled solely for `assistant`, with concurrency one, one request/minute, 4,096 input/2,000 output limits and a 6,096-token ceiling. The original limits/feature switches were restored in `finally`, keeping the newly saved Sol model.

Question: eligible orders, order-total revenue, AOV, exclusions, freshness and refund limitations for **5 November 2026, Australia/Sydney**, explicitly labelled synthetic and read-only.
The interval was `[2026-11-04 13:00 UTC, 2026-11-05 13:00 UTC)`.
Eight synthetic source rows included two outside the interval; six were retrieved, of which cancelled/test/unpaid records excluded three.

| Currency | Eligible orders | Order-total revenue | AOV | Refund-status orders |
|---|---:|---:|---:|---:|
| AUD | 2 | 300.00 | 150.00 | 1 |
| USD | 1 | 50.00 | 50.00 | 0 |

Independent SQL aggregation, the stored tool snapshot and the actual model answer agree.
The answer keeps currencies separate, identifies the sync time (5 November 14:00 UTC), disclaims complete source coverage, and correctly marks refund amounts/net revenue unavailable rather than zero.
No actions were proposed or executed. This is **synthetic source verification with a real model**, not production financial reconciliation.

One real generation returned `gpt-6.1-sol`, HTTP 200: **838 input + 420 output = 1,258 tokens**.
The completed local usage row matches provider usage and request ID `req_6486fffe18c94880af0ccb22961c34ef`.
The answer appeared in the UI and survived reload/navigation/reopening; the database still contains exactly one assistant usage row.
Final checks: AI disabled, every feature switch off, zero enabled automation policies, zero active jobs, zero action proposals/executions, all eight source rows unchanged.
No application code, production settings, schedules, live campaigns, recharge, commits, pushes or deployments changed.

Evidence: `.tmp-ai-verification/manual-assistant-ui-result.json`, `manual-assistant-fixture-expected.json`, `manual-assistant-answer.png` and `run_manual_assistant_ui_job.py`.
The disposable PostgreSQL data directory is tmpfs. A local dump retaining this verified configuration/conversation/usage is saved outside Git at
`C:\Dev\SportsCaveWorktrees\.studio\runtime\20261101-d2835a7c\preview\ai-acceptance-manual-test-20261106.sql`;
restore that backup to the disposable database after a reset rather than assuming the settings survive container shutdown.

Remaining limits: no real-business assistant answer has been accepted; ordinary recurring/background operation remains disabled.
Developer → AI correctly reports no credentials in the web preview because secrets were limited to the one-shot runner. This is not a permanently enabled assistant service.
Existing answer rendering shows Markdown syntax as plain text; at the narrow embedded-browser width, some metric cards truncate visually. The full answer/source values were inspected through the UI accessibility tree and reconciled with PostgreSQL; no unrelated UI redesign was made.

**Separate ChatGPT-to-OS plugin:** not implemented in this checkout. Repository/server-route inspection found no ChatGPT-facing MCP server, Actions OpenAPI schema, plugin manifest or connector registration.
`crm_prompt_ui.py` is a manual ChatGPT prompt helper, not an authenticated ChatGPT-to-OS bridge. A separate authenticated integration exposing the approved business tools still needs building and registration; none was added during this configuration task.

## Connection follow-up — 6 November 2026

### Latest result: identity checked and generation succeeded

At 08:17 AEDT on 6 November (21:17 UTC on 5 November), one bounded support capture succeeded with `gpt-6.1-sol`.
The OpenAI dashboard showed **Sports Cave → Default project → Sports Cave OS Render**, Active, permissions **All**.
The local key's visible prefix/suffix matched the dashboard's masked identifier; the full key is not displayed by the dashboard, so a full byte-for-byte comparison against that UI was unavailable.
The local organisation and project IDs exactly matched their dashboard settings. The private credential fingerprint was unchanged from the preceding Sol probe.

The fresh model-list request and actual application token-count/generation requests used identical Authorization, OpenAI-Organization and OpenAI-Project values, checked privately at the transport boundary.
Base URL: `https://api.openai.com/v1`. Model listing: `GET /models`; token counting: `POST /responses/input_tokens`; generation: `POST /responses`.
All returned HTTP 200. The exact model ID `gpt-6.1-sol` appeared in the model list, was sent in generation, and was returned by the provider.
Redirects and environment proxy settings were disabled; normal TLS verification remained enabled.
The endpoint/model combination agrees with [official model documentation](https://developers.openai.com/api/docs/models/gpt-6.1-sol).

Provider usage was **20 input + 5 output = 25 total tokens**. An independent read-only PostgreSQL check confirms the completed `connection_test` row has those same values and the same provider request ID:
`req_ef54d0dfc0144a15abd49093e54e72f4`.
Model-list request ID: `a819b15f-b582-43f6-8d05-9599a7ecfc40`; input-count request ID: `req_f5f76abaa1494568ae61050bfc99af23`.
Request IDs are suitable for [OpenAI support diagnostics](https://developers.openai.com/api/reference/overview#debugging-requests).
There was exactly one generation attempt and no retry. The earlier HTTP 403 did not reproduce; its underlying cause is not established.
No current error body exists to capture. Earlier failure evidence is retained rather than represented as a current failure.

The provider echoed the project ID exactly. Its organisation response-header string did not equal the configured ID; that raw header was not retained, so its representation was not resolved by this capture.
The organisation configuration match is established against the dashboard and outbound request headers, not a claim about the response-header representation or remaining API credits.

The local secret file still selects `gpt-6-luna`; this test used a temporary explicit Sol override and did not edit it.
AI was switched off afterward; independent database checks show zero enabled local policies and zero active jobs.
Six usage records are retained: five earlier failures and this one completion. No production settings, automations, recharge, commits, pushes or deployments were changed.
No application code was changed for this capture. Sanitised evidence is in `.tmp-ai-verification/openai-support-2026-11-06.json`; the one-shot capture script is in the same ignored directory.
No further connection retry is required to establish Sol generation; business-data commentary and rollout acceptance remain separate work.

### Earlier result after text-model access was enabled

On 6 November, the same locally configured credentials successfully listed `gpt-6-luna`, `gpt-6.1-sol` and `gpt-image-2` (HTTP 200).
The local secret file still selects `gpt-6-luna`. One bounded application connection test used that setting; a second used an explicit `--model gpt-6.1-sol` override without modifying the secret file.
For **both models**, `/v1/responses/input_tokens` returned HTTP 200, but `/v1/responses` returned HTTP 403 with provider code `model_not_found`.
Model-list visibility is now confirmed, but successful generation remains **unverified**. These results do not establish the underlying project/key permission or entitlement problem.

Read-only database verification confirms two new failed `connection_test` records, one for each model, both classified `model_unavailable`.
Each records zero input, output and accounted tokens; five failed attempts are now retained in total. No provider generation-usage object was returned, so these local records are not a provider billing or credit-balance check.
AI is disabled after the probes, with zero enabled local workflow policies and zero active local jobs.
No production schedules, live write policies, billing/recharge settings or deployments were changed. No business data was sent.

Evidence: `.tmp-ai-verification/project-model-ids-2026-11-06-enabled.json`,
`connection-probe-2026-11-06-enabled.json`, `connection-probe-2026-11-06-sol.json`
and `connection-verification-2026-11-06-models-enabled.json`.

Next action: verify that the **same local key's project and organisation** permit Responses generation/inference with these models, including any restricted key permissions.
Both models are already listed, so repeating the allow-list change alone is not a verified remedy.
If those permissions already permit generation, ask OpenAI support to investigate the HTTP 403 `model_not_found` rejection for these listed models.
Do not share secret values; the model IDs, endpoint, error code and attempt timestamps above/in the evidence are sufficient to describe the failure.
After access is corrected, rerun one bounded test before proceeding with AI reports.
[Official project/model/key settings](https://help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform).

### Earlier result after local credentials were configured

The local credentials are now populated. Real OpenAI model-list requests authenticate successfully (HTTP 200).
The selected model is `gpt-6-luna`; the configured project/key returns only `gpt-image-2` in its model list.
The actual application token-count request succeeds, but generation at `/v1/responses` returns HTTP 403 with provider code `model_not_found`.
Therefore a working text-model connection is **not verified**. No successful generation or provider generation-usage object was returned.

Three bounded application attempts are persisted in the disposable `ai_connection` database as failed, with zero input, output and accounted tokens each.
The additional diagnostics were model-list reads and token counts; none generated text or images.
The last diagnostic captures the exact endpoint rejection. Original usage/audit records are retained, including their original generic `credentials` classification.
The shared error handler now correctly classifies HTTP 403 `model_not_found` as `model_unavailable`; all 14 provider contract tests pass, including the new failure-path regression.

Post-test read-only database verification confirms AI generation disabled, zero enabled local workflow policies and zero active local jobs.
No production settings, schedules, live write policies, billing/recharge settings or deployments were changed.
Evidence: `.tmp-ai-verification/connection-verification-2026-11-06.json`, `connection-probe-2026-11-06-diagnostic.json`,
`project-model-ids-2026-11-06.json` and `connection-error-contracts-2026-11-06.log`.

Next action: use an API project/key with access to a text-capable Responses model within the intended credited organisation,
check project **Limits → Model usage** and the key's Responses permissions, then set `OPENAI_TEST_MODEL` to that accessible model ID in the local secret file.
The current image-model listing does not prove which models the credit allowance covers. No purchase or permission expansion was attempted.
[Official project/model/key settings](https://help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform).

### Earlier attempt, before local configuration

The user confirmed that credentials were configured in **Render**, not in the local probe file.
At that time the local file contained four blank entries; process/user/machine OpenAI variables and the task's local environment files were also absent.
The configured Render connector provides no secret-read or remote-command capability, and no local Render CLI/API credentials are configured.
No secret values were displayed or retrieved from Render. No environment update or deploy was attempted.

The disposable PostgreSQL metering database and loopback relay were restored successfully.
That earlier bounded probe exited before provider access with `blocked`.
Evidence: `.tmp-ai-verification/connection-probe-2026-11-06.json`.
The user subsequently populated the local file; the latest result above supersedes this initial configuration blocker.
Production schedules/live write policies were not enabled or modified. No API credits were consumed by this attempt.

## Configuration reference and remaining setup

Local setup and its one-request acceptance are already complete. Steps 1–3 retain the configuration/recovery instructions; do not rerun the paid probe merely to complete this checklist.

1. Select the OpenAI organisation containing the activated API credits and a project in that organisation. Check its credits, model permissions and recharge setting yourself; none of these account settings can be established from an application token estimate.
2. For the isolated **local connection probe**, edit this existing ACL-restricted file outside Git:
   `C:\Dev\SportsCaveWorktrees\.studio\runtime\20261101-d2835a7c\ai-secrets.env`.
   Populate `OPENAI_API_KEY`, `OPENAI_ORG_ID`, `OPENAI_PROJECT_ID` and `OPENAI_TEST_MODEL` directly in your editor. Never send their values through chat.
3. Run from this task worktree:
   `.\.venv-ai\Scripts\python.exe tests/run_os_ai_connection_probe.py`.
   It uses a fixed loopback database named `ai_connection`, the actual shared gateway, no business context, a 2,048-token ceiling, 256 input/256 output maximum, concurrency one and one request per minute. One token-count request precedes the minimal generation. It records actual usage and disables its local configuration afterward. Do not repeatedly run an uncertain or failed generation without inspecting its safe result.
   To test an explicitly selected model without editing the secret file, append `--model gpt-6.1-sol`; omit this option to use the file's `OPENAI_TEST_MODEL`.
4. Local credentials, saved Sol probe/assistant settings, real Sol generation and provider usage are verified. One manual assistant UI question passed against synthetic records. Credit availability/balance and real-business commentary quality remain **unverified**; this does not enable schedules or accept the full rollout.
5. Correct/reconcile the upstream order ledger's missing amount/currency fields and stale Meta data before accepting full financial comparisons. No upstream resync or correction was performed because production mutation is outside this turn.
6. Integrate with the newer live revision, then perform an explicitly authorised deployment using the linked checklist. Keep all schedules and live write policies disabled until manual reconciliation passes.

**Organisation/project IDs:** This implementation requires all three environment variables; `os_ai.service.credentials()` sends both headers and rejects missing IDs. A project-scoped key normally supplies its own project context to OpenAI; the provider describes explicit headers for multiple organisations and legacy user keys. Thus the IDs are required **by this application**, even when normally optional for your project-scoped key. Do not invent IDs. [Official authentication reference](https://developers.openai.com/api/reference/overview).

The gateway reads server process environment variables. It does not read an API key from a browser field or directly from Streamlit secrets. The existing web app loads a local `.env`, but the parent worker does not; relying on web-only dotenv loading would leave worker calls unconfigured. For this verification, use the dedicated probe file, not the credential-free full-app preview. Future local server/worker processes must receive the same variables through their process environment.

## Full-app preview and safety

Open [local Sports Cave OS](http://127.0.0.1:18769/?page=ai_daily_brief).
Disposable credentials: username `preview-admin`, password `Local-AI-fixture-2026!`.
This is a fabricated account, not a production credential. Do not use production logins.

The actual Starlette/Streamlit application, navigation, login, account database and AI pages run in Docker.
Unrelated mail/edition lifecycle consumers are disabled only in the test bootstrap.
The web and PostgreSQL containers attach solely to an internal Docker network; an external TCP connection returned ENETUNREACH (101).
A fixed ingress relay exposes only 127.0.0.1 ports 18769 (app) and 15469 (disposable PostgreSQL).
There are no provider credentials in the app container. The source is mounted read-only; writable runtime files live outside the worktree.
No real business rows were inserted into the preview database `ai_acceptance`.
The current preview runtime is Python 3.12.15 / PostgreSQL 17.6. The reused runtime image lacked `psycopg_pool`; the dependency already declared in requirements was installed into its isolated dependency directory.

| Workspace | Actual browser check |
|---|---|
| Developer → AI | Authenticated settings render; disabled features/zero ceiling; Test Connection returns a safe missing-configuration error; failure persists after reload |
| AI Assistant | Create/reopen conversation, source/date selection, enqueue, cancel; separate processed request fails visibly with `disabled` and remains in history |
| AI Daily Brief | Generate button queues a durable job; actual isolated worker completes a saved numerical report; browser displays commentary unavailable, Sydney dates, source limits and links; explicit regeneration preserves and links the prior version |
| Automations | Four workflows render; daily schedule reads 08:00, disabled, dry; explicit dry check completes without AI/action writes |
| Activity History | Automations → Activity → Activity and running requests shows completed dry check/report, cancelled assistant and failed assistant; audit/draft/alert/history panels render |

The browser preview is **synthetic UI verification**, not real financial verification.
Evidence screenshots are in ignored `.tmp-ai-verification/daily-brief-preview.jpg` and `activity-preview.jpg`.
The later 6 November manual follow-up above demonstrates one real Sol answer against synthetic sales records.

Preview helpers are `tests/ai_preview_bootstrap.py`, `ai_preview_seed.py`, `ai_preview_proxy.py` and `ai_preview_run_job.py`.
The last helper runs one job only in the guarded isolated container; it does not start the normal CRM supervisor.
The normal preview's worker gate stays off and all workflow policies remain disabled.
Stop only these named local containers when finished:
`docker stop sports-cave-ai-ingress-20261101-d2835a7c sports-cave-ai-web-20261101-d2835a7c sports-cave-ai-db-20261101-d2835a7c`.
The PostgreSQL data directory is tmpfs; stop discards its databases. Exported evidence files remain available.

## Historical real read-only Daily Brief — 1 November

Actual production source reads used the established Supabase project `ceyzbfpuwuuxaiqwiltz`, in read-only transactions.
The exact application reader queries (51 distinct bounded queries across eight days) returned 556 rows at 2026-11-01 22:27:55 UTC / 2 November 09:27:55 Sydney.
No contacts, email bodies, customer notes or full raw order payloads were retrieved for the brief.

The application `BusinessTools`, Decimal metrics, comparisons and `Briefs.generate` processed those captured query results.
No fabricated business rows or mock successful AI responses were involved.
Source data did not enter the full-app preview: only the separate loopback `ai_reconciliation` database contains the saved real source snapshot/report.
Its owner is a local verification identity; this run is not evidence of production UI authentication or source-provider completeness.

Artifacts (ignored/private; do not commit business evidence):
- `.tmp-ai-verification/backend-evidence.json`: exact read-only query results.
- `.tmp-ai-verification/query-plan.json`: query provenance.
- `.tmp-ai-verification/daily-brief-2026-11-01.json`: persisted application report, source hash and verification results.
- `.tmp-ai-verification/DAILY_BRIEF_2026-11-01.md`: readable reconciliation.

Reporting interval: 1 November 00:00–2 November 00:00 Australia/Sydney, inclusive start/exclusive end.
UTC bounds: 31 October 13:00–1 November 13:00 (AEDT, UTC+11).

Five eligible orders: three populated AUD orders sum to **830.30 AUD**, their subset AOV **276.7667 AUD**.
Two orders lack amount and currency; complete revenue/AOV are unavailable.
The prior day has eight eligible orders, only two with populated AUD totals (473.00 AUD); 25 October has ten orders with no populated totals.
No currency conversion is assumed. All three populated current-day orders lack market metadata; the other two have AU market metadata, which is not a currency.
No eligible order carries a refund status in this period, but refund dollars/net revenue remain unavailable because refund events/amounts are not consistently stored.

Eight ordered units across four products reconcile to source lines. Product net revenue and returned units are unavailable.
Meta has no base-grain rows for the requested dates; the latest stored day is 26 June, last sync 26 June 07:47 UTC.
Spend, purchases, CPA, attributed ROAS and creative ranking are unavailable, **not zero**.
Meta account daily dates cannot be assumed to equal Sydney dates; attribution windows are not reliably stored.

CRM: six accepted sends, one blocked send; events include six sent, six delivered, twelve opened and two clicked. Event counts are not unique customers.
No open support-follow-up records are stored; complete inbox coverage is unverified.
Operations: 51 current non-assigned line statuses (32 Error, eight Needs Edition Setup, four Needs product mapping, four Sold Out, two Cancelled, one Needs Edition); these are current statuses, not 51 newly arising failures yesterday.
There are 349 current edition records; the report retains at most 50 examples.
No ads sync log rows exist for yesterday; the latest logged sync is 13 September. This is not a connectivity test.

## Fixes made during verification

- Disabled/default AI configuration now returns a typed failure before provider access; an unset model produces a typed model error, preserving numerical fallback.
- Missing sales amounts/currencies now produce explicit coverage warnings. Currency-group percentage comparisons are suppressed when either day has incomplete financial coverage, preventing an apparent growth claim from changing data coverage.
- The AI migration is appended to the deployment manifest, preserving existing migration order and position-dependent legacy handling.
- The native database test adapter handles non-row-returning SQL and PostgreSQL's permission exception correctly. This changes test compatibility, not production permissions.
- No features, live provider actions, campaigns or customer messages were added or executed.

## Verification evidence

- `tests/run_os_ai_checks.py`: **60/60 passed**, fabricated PGlite data, mocked provider, isolated Streamlit AppTest. Log: `.tmp-ai-verification/focused-final.log`.
- `tests/run_os_ai_native_checks.py`: **25/25 passed**, PostgreSQL 17.6 / Python 3.12.15; independent connections exercise overlapping usage reservations, concurrent scheduler enqueue and job claims. Log: `.tmp-ai-verification/native-final.log`.
- Python 3.12 core/provider contract tests: **30/30 passed**; HTTP responses in these contract tests are mocks.
- AI migration applied to populated disposable PostgreSQL, reapplied twice, existing source sentinel unchanged; RLS/public-role denial, private record ownership, approvals, atomic audit rollback and job recovery pass.
- Real report: three cached reads and a same-key retry return the same version with zero provider requests/unchanged usage. Disabled AI and genuinely missing credentials both retain numbers; explicit regeneration links a new version. `tests/run_ai_real_reconciliation.py`.
- Sydney spring/fall days cover 23/25 hours. Schedule due-time, same-date dedup, policy-version invalidation, bounded retries and cancellation pass. A native scheduled internal-task workflow completes against synthetic records.
- SHA-reviewed migration checks, topology guard and whitespace check pass.
- Six existing migration-connection/dependency/verification tests pass. Live read-only metadata confirms PostgreSQL 17.6, both referenced anon/authenticated roles, and no existing AI schema; production DDL was not run.
- Selected regressions: **46/47 pass**. The existing reporting assertion still fails, documented below.
- Live web health returned HTTP 200 in the original verification. On 6 November, read-only Render metadata shows both web and worker live on `64ed998a7e5f26fefd2d559fc2d7bb1873e24832`; see the refreshed deployment checklist.
- A real bounded Sol generation succeeded with provider usage independently reconciled to the local usage row and request ID. Business-data commentary, exact credit entitlement/balance, full-provider financial reconciliation, production restart endurance, and local desktop playback remain unverified.

## Baseline regression evidence

`WeeklyReportingContractTests.test_reporting_tables_are_paginated_and_detail_driven`
expects `list_activity_entries_page` in `reporting_page.py`.

`tests/verify_ai_baseline_regression.py` extracts the exact test method and source from unchanged starting revision
`6e2805d058713cc64cfa70e7a85ee23ea66db7e1` and executes that method:
one test, one identical assertion failure, zero errors.
The working reporting file equals that source; normalized SHA256:
`0179b224affe7b6dd6188b286a56d3c3a57d859f4ecbd8a4b43771ea74bda74a`.
Full evidence: `.tmp-ai-verification/baseline/failure.log` and `summary.json`.
This proves the assertion predates the AI change; it does not prove all behaviour on the legacy Reporting page is correct.
No `os_ai` module imports that page. The separate Daily Brief pipeline passes native database, real-data and full-app checks.

## AI credits

Real connection tests, assistant responses and enabled brief commentary/legacy planning/ad review/SEO/recorder interpretation consume API usage.
Retrieval, Decimal arithmetic, schedules, dry checks, saved-report reads, numerical fallback, deduplication and internal deterministic steps do not.
No verified dollar pricing is configured; token estimates/reservations are not an OpenAI credit balance.
Paid recharge was not enabled or changed; its existing account state was not inspected.
