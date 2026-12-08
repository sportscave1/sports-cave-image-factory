"""Native Streamlit workspaces inside the existing Sports Cave OS shell."""
import copy
import json
import uuid
from datetime import date, timedelta
from .common import AIError, SYDNEY, dumps, enabled, now, period, text
from .security import Access
from .store import Store
from .service import Service
from .jobs import Jobs
from .data import TOOLS, BusinessTools
from .assistant import Assistant
from .brief import Briefs
from .actions import Actions, CATALOGUE, UNAVAILABLE, MODES
from .automation import Automations, WORKFLOWS

ROUTES = ("AI Settings", "AI Assistant", "AI Daily Brief", "AI Automations")

def show_json(st, value):
    st.json(json.loads(dumps(value)), expanded=False)

def evidence(st, snapshot):
    st.caption("Reporting period: " + snapshot["period"]["start"] + " to " + snapshot["period"]["end"] + " · Australia/Sydney")
    sales = snapshot.get('sources', {}).get('sales', {}).get('metrics', {})
    for values in sales.get('by_currency', []):
        cols = st.columns(3)
        currency = values['currency']
        cols[0].metric('Order-total revenue · ' + currency, values['order_total_revenue'] if values['order_total_revenue'] is not None else 'Unavailable')
        cols[1].metric('Orders · ' + currency, values['orders'])
        cols[2].metric('Average order value · ' + currency, values['aov'] if values['aov'] is not None else 'Unavailable')
    ads = snapshot.get('sources', {}).get('advertising', {}).get('metrics', {})
    if ads.get('by_account'):
        st.caption('Meta attributed performance · account reporting timezone, not necessarily Sydney')
        st.dataframe(json.loads(dumps(ads['by_account'])), hide_index=True, use_container_width=True)
    for name, source in snapshot.get("sources", {}).items():
        with st.expander(name.title() + " · " + source["status"]):
            st.link_button("Open supporting workspace", TOOLS[name]["link"])
            if source.get("freshness"):
                st.caption("Freshness: " + dumps(source["freshness"]))
                if source['freshness'].get('last_sync_before_period_close'):
                    st.warning('The latest stored sync predates this reporting period’s close. Data may be delayed or incomplete.')
            for message in source.get("missing", []):
                st.warning(message)
            show_json(st, source)

def render_page(user):
    import streamlit as st
    from page_presentation import inject_compact_page
    inject_compact_page(st)
    route = str(st.query_params.get("page") or st.session_state.get("selected_page") or "AI Assistant")
    if route not in ROUTES:
        route = "AI Assistant"
    render(st, user, route)

def render(st, user, route):
    if not enabled():
        st.info("AI workspaces are not enabled on this service. Ordinary OS features remain available.")
        return
    owner = str((user or {}).get("id") or "")
    access, store = Access(), Store()
    try:
        access.user(owner, session_version=(user or {}).get("session_version", 1))
        access.require(owner, route, admin=route in {"AI Settings", "AI Automations"})
        st.title({"AI Settings": "AI", "AI Automations": "Automations"}.get(route, route))
        if route == "AI Settings":
            settings(st, owner, store)
        elif route == "AI Assistant":
            assistant_page(st, owner, store, access)
        elif route == "AI Daily Brief":
            briefs_page(st, owner, store, access)
        else:
            automations_page(st, owner, store, access)
    except (AIError, ValueError, PermissionError) as exc:
        st.error(str(exc))
    except Exception:
        st.error("This AI workspace could not load. Check Developer → AI diagnostics; other OS pages remain available.")

def settings(st, owner, store):
    service = Service(store)
    status = service.status()
    config = status["config"]
    st.caption("Server-side OpenAI connection for the assistant, briefs and recorder analysis.")
    if status['connection'].get('state') == 'verified':
        st.success('Real connection test succeeded at ' + status['connection']['tested_at'] + '. Current credit balance is unknown.')
    elif status['connection'].get('state') == 'failed':
        st.warning('Last connection test failed: ' + status['connection']['error_code'])
    else:
        st.info("Credentials configured; connection not yet verified." if status["credentials_configured"] else
                "Not configured. Add OPENAI_API_KEY, OPENAI_ORG_ID and OPENAI_PROJECT_ID in the existing Render service's Environment settings.")
    st.caption("Choose the organisation holding your activated API credits. No ChatGPT conversations, memory or subscription features are imported.")
    if st.button('List project models'):
        st.session_state['ai_project_models'] = service.models()
    if st.session_state.get('ai_project_models'):
        with st.expander('Models accessible to this project'):
            st.write(st.session_state['ai_project_models'])
            st.caption('The model list includes other API types. Choose a text/vision Responses model and use Test Connection to verify compatibility.')
    if st.button("Disable OS AI generation", type="primary"):
        config["enabled"] = False
        store.save_config(config, owner)
        st.success("AI disabled. New generation requests are blocked; in-flight requests may still consume tokens.")
        st.rerun()
    with st.form("ai-config"):
        updated = copy.deepcopy(config)
        updated["enabled"] = st.checkbox("Enable AI generation", value=config["enabled"])
        updated["model"] = st.text_input("Responses API model ID", value=config["model"],
            help="Enter a text/vision Responses model available to this API project. Test Connection verifies compatibility.")
        cols = st.columns(3)
        for index, (key, label) in enumerate((("daily_token_limit", "Rolling 24-hour token ceiling"),
                ("max_input_tokens", "Maximum input tokens per request"), ("max_output_tokens", "Maximum output tokens per request"),
                ("requests_per_minute", "Requests per minute"), ("concurrency", "Concurrent requests"))):
            updated[key] = int(cols[index % 3].number_input(label, min_value=0, value=int(config[key]), step=1))
        st.caption("Zero usage ceiling blocks requests. Reservations include concurrent calls and uncertain outcomes. This is not an OpenAI credit balance.")
        for feature in ("assistant", "brief", "recorder", "connection_test"):
            updated["features"][feature] = st.checkbox(
                feature.replace("_", " ").title(), value=config["features"][feature], key="ai-feature-" + feature,
            )
        if st.form_submit_button("Save AI settings"):
            store.save_config(updated, owner)
            st.success("Settings saved.")
            st.rerun()
    if st.button("Test Connection"):
        with st.spinner("Making a small real Responses request…"):
            result = service.test(owner)
        store.create("connection_test", owner, {"tested_at": now().isoformat(), **result})
        st.success(result["message"])
    for test in store.list("connection_test", owner, limit=3):
        st.caption("Historical successful test: " + str(test["created_at"]) + " · " + str(test["body"].get("model")))
    st.caption(status["cost_note"])
    with st.expander("Usage and diagnostics", expanded=True):
        show_json(st, {"usage_last_24_hours": status["usage"], "requests": status["recent_requests"], 'worker': status['worker']})
    st.link_button("OpenAI project settings", "https://platform.openai.com/settings/organization/projects")

def job_activity(st, owner, store):
    # Streamlit polls only this small section. The durable worker runs with the browser closed.
    @st.fragment(run_every="5s")
    def panel():
        rows = Jobs(store).list(owner)
        with st.expander("Activity and running requests", expanded=any(r["status"] in {"queued", "running"} for r in rows)):
            st.caption("Requests run in the existing OS worker. Cancel stops between steps; an in-flight AI call may still use tokens. Refresh this page when a job completes.")
            for row in rows[:15]:
                cols = st.columns([5, 1])
                cols[0].write(f"{row['kind']} · {row['status']} · {row['created_at']}")
                if row["error_code"]:
                    cols[0].warning("Stopped: " + row["error_code"])
                if row["status"] in {"queued", "running"} and cols[1].button("Cancel", key="cancel-" + str(row["id"])):
                    Jobs(store).cancel(owner, row["id"])
                    st.rerun(scope="fragment")
                if row["result"]:
                    show_json(cols[0], row["result"])
    panel()

def assistant_page(st, owner, store, access):
    assistant = Assistant(store, access)
    left, right = st.columns([1, 3])
    with left:
        if st.button("New conversation", use_container_width=True):
            row = assistant.create(owner)
            st.session_state["ai_conversation"] = str(row["id"])
            st.rerun()
        conversations = []
        for conversation in store.list('conversation', owner):
            if all(access.visible(owner, TOOLS[source]['route']) for message in conversation['body']['messages'] for source in message.get('sources', [])):
                conversations.append(conversation)
        ids = [str(r["id"]) for r in conversations]
        labels = {str(r["id"]): r["body"]["title"] for r in conversations}
        if ids:
            selected = st.session_state.get("ai_conversation")
            selected = st.selectbox("Conversations", ids, index=ids.index(selected) if selected in ids else 0,
                                    format_func=lambda value: labels[value])
            st.session_state["ai_conversation"] = selected
        else:
            selected = None
        st.caption("Suggested questions")
        for item in ("How did yesterday's sales compare?", "Which ads need a closer review?", "What CRM follow-ups need attention?"):
            st.write(item)
    with right:
        if selected:
            row = assistant.read(owner, selected)
            for message in row["body"]["messages"]:
                with st.chat_message(message["role"]):
                    # Model text cannot add remote image requests or arbitrary executable HTML.
                    st.text(message["text"])
                    if message.get("snapshot"):
                        evidence(st, message["snapshot"])
            with st.form("assistant-question"):
                question = st.text_area("Ask about your business", max_chars=2000)
                available = [name for name, spec in TOOLS.items() if access.visible(owner, spec["route"])]
                sources = st.multiselect("Business sources", available, default=available[:2])
                yesterday = now().astimezone(SYDNEY).date() - timedelta(days=1)
                cols = st.columns(2)
                start = cols[0].date_input("From", value=yesterday, max_value=yesterday)
                end = cols[1].date_input("To", value=yesterday, max_value=yesterday)
                if st.form_submit_button("Ask assistant"):
                    question = text(question, 2000)
                    period(start, end)
                    if not sources:
                        raise ValueError("Select at least one source.")
                    for source in sources:
                        access.require(owner, TOOLS[source]["route"])
                    Jobs(store).enqueue(owner, "assistant", {"conversation_id": selected, "question": question,
                        "sources": sources, "dates": {"start": start.isoformat(), "end": end.isoformat()}},
                        "ask:" + str(uuid.uuid4()), concurrency_key="conversation:" + selected)
                    st.success("Question queued. The answer will be saved to this conversation.")
        else:
            st.info("Create a conversation to ask questions using your authorised business data.")
    job_activity(st, owner, store)
    with st.expander("Prepare an action"):
        action_form(st, owner, store, access)

def briefs_page(st, owner, store, access):
    st.caption("Yesterday's completed Sydney day, preceding day, same weekday last week, and seven-day trends. Stored source coverage may be incomplete.")
    yesterday = now().astimezone(SYDNEY).date() - timedelta(days=1)
    selected_date = st.date_input("Reporting day", value=yesterday, max_value=yesterday)
    if st.button("Generate Report Now", type="primary"):
        Jobs(store).enqueue(owner, "brief", {"date": selected_date.isoformat()}, "manual:" + str(uuid.uuid4()))
        st.success("Report queued. Its numerical snapshot is saved even when AI commentary is unavailable.")
    reports = store.list("report", owner)
    if reports:
        ids = [str(r["id"]) for r in reports]
        labels = {str(r["id"]): f"{r['body']['period']['start']} · {r['created_at']}" for r in reports}
        choice = st.selectbox("Saved reports and versions", ids, format_func=lambda value: labels[value])
        row = Briefs(store, access).read(owner, choice)
        body = row["body"]
        st.caption("Generated: " + body["generated_at"] + " · version record: " + choice)
        if body.get("previous_report_id"):
            st.caption("Regenerated from: " + body["previous_report_id"])
        if body["commentary_status"] == "available":
            st.text(body["commentary"])
        else:
            st.warning("AI commentary unavailable: " + body["commentary_error"] + ". Numerical evidence is retained.")
        evidence(st, body["snapshot"])
        with st.expander("Comparisons and seven-day trends"):
            show_json(st, {"comparisons": body["comparisons"], "trend": body["seven_day_trend"], "missing": body["missing"]})
        if st.button("Regenerate as a new version"):
            Jobs(store).enqueue(owner, "brief", {"date": body["period"]["start"], "previous_report_id": choice},
                                "regenerate:" + str(uuid.uuid4()))
            st.success("New version queued. This saved report will remain unchanged.")
    if access.visible(owner, "AI Automations"):
        with st.expander("Schedule controls · default 08:00 Australia/Sydney"):
            workflow_form(st, owner, store, access, only="daily_brief")
    job_activity(st, owner, store)

def action_form(st, owner, store, access):
    actions = Actions(store, access)
    available = [name for name, spec in CATALOGUE.items() if access.visible(owner, spec["route"])]
    if not available:
        st.info("No actions are available to this account.")
        return
    name = st.selectbox("Action", available, format_func=lambda name: CATALOGUE[name]["name"])
    spec = CATALOGUE[name]
    st.caption(spec["purpose"] + " " + spec["preconditions"])
    with st.form("action-proposal"):
        mode = st.selectbox("Execution mode", ["advice", "drafts", "approval"], index=2,
            help="Automatic mode is available only through an explicitly enabled automation policy.")
        values = {}
        for field, description in spec["fields"].items():
            if field == "status":
                values[field] = st.selectbox("Status", ["Needs Reply", "Waiting on Customer", "Waiting on Sports Cave", "Resolved"])
            elif field == "body":
                values[field] = st.text_area("Draft / alert text", max_chars=2000 if name == "internal_alert" else 8000)
            else:
                values[field] = st.text_input(field.replace("_", " ").title(), help=description)
        if st.form_submit_button("Prepare exact action preview"):
            actions.propose(owner, name, values, mode=mode)
            st.success("Preview saved. Review the exact parameters below.")
    for row in store.list("action", owner, limit=10):
        body = row["body"]
        if not access.visible(owner, CATALOGUE[body["action"]]["route"]):
            continue
        with st.expander(CATALOGUE[body["action"]]["name"] + " · " + body["status"]):
            show_json(st, body)
            if body["mode"] == "approval" and body["status"] == "proposed":
                if st.button("Approve these exact parameters", key="approve-" + str(row["id"])):
                    actions.approve(owner, row["id"], body["parameters_hash"])
                    st.rerun()
            if body["status"] == "approved" or (body["mode"] == "drafts" and body["status"] == "proposed"):
                if st.button("Execute approved action" if body["mode"] == "approval" else "Save draft", key="execute-" + str(row["id"])):
                    actions.execute(owner, row["id"])
                    st.success("Internal result verified and audited.")
                    st.rerun()
    with st.expander("Unavailable actions"):
        show_json(st, UNAVAILABLE)

def workflow_form(st, owner, store, access, only=None):
    automations = Automations(store, access)
    rows = automations.initialise(owner)
    if only:
        rows = [r for r in rows if r["body"]["kind"] == only]
    for row in rows:
        current = row["body"]
        kind = current["kind"]
        with st.expander(WORKFLOWS[kind]["label"], expanded=only is not None):
            cfg = copy.deepcopy(current)
            with st.form("workflow-" + str(row["id"])):
                cfg["enabled"] = st.checkbox("Enabled", value=current["enabled"])
                cfg["dry_run"] = st.checkbox("Dry run (no AI calls or action writes)", value=current["dry_run"])
                st.caption("Owner: " + owner + " · Version: " + str(row["version"]) + " · Trigger: " + current["trigger"])
                cfg["time"] = st.text_input("Sydney time (HH:MM)", value=current["time"])
                cfg["max_actions_per_run"] = int(st.number_input("Maximum internal actions per run", min_value=1, max_value=100, value=current["max_actions_per_run"]))
                allowed = st.checkbox("Authorise this workflow's listed internal actions", value=bool(current["allowed_actions"]))
                cfg["allowed_actions"] = WORKFLOWS[kind]["actions"] if allowed else []
                st.caption("Permitted operations: " + (", ".join(WORKFLOWS[kind]["actions"]) or "Generate and save a report only"))
                if kind == "stale_followups":
                    days = st.text_input("Follow-up interval in days (required)", value=str(current["followup_days"] or ""))
                    cfg["followup_days"] = int(days) if days else None
                if kind == "advertising_anomaly":
                    cfg["account_id"] = st.text_input("Meta account ID", value=current["account_id"])
                    cfg["currency"] = st.text_input("Account currency", value=current["currency"])
                    cfg["anomaly_metric"] = st.selectbox("Metric", ["spend", "cpa", "attributed_roas"], index=["spend", "cpa", "attributed_roas"].index(current["anomaly_metric"]))
                    threshold = st.text_input("Your alert threshold", value=str(current["threshold"] or ""))
                    cfg["threshold"] = threshold or None
                    samples = st.text_input("Your minimum purchase sample (zero allowed)", value="" if current["minimum_purchases"] is None else str(current["minimum_purchases"]))
                    cfg["minimum_purchases"] = int(samples) if samples else None
                if st.form_submit_button("Save new workflow version"):
                    automations.save(owner, row["id"], row["version"], cfg)
                    st.success("Workflow version saved.")
                    st.rerun()
            if kind != "sync_failure" and st.button("Run dry check", key="dry-" + str(row["id"])):
                Jobs(store).enqueue(owner, "automation", {"automation_id": str(row["id"]), "version": row["version"], "force_dry": True},
                                    "dry:" + str(uuid.uuid4()), concurrency_key="automation:" + str(row["id"]))
                st.success("Dry check queued.")

def automations_page(st, owner, store, access):
    schedules, history, actions, recorder = st.tabs(["Workflows", "Activity", "Action catalogue", "Recorder assessment"])
    with schedules:
        workflow_form(st, owner, store, access)
    with history:
        job_activity(st, owner, store)
        for kind in ("alert", "draft", "audit", "automation_version"):
            with st.expander(kind.replace("_", " ").title()):
                show_json(st, store.list(kind, owner))
    with actions:
        action_form(st, owner, store, access)
    with recorder:
        from .recorder import render
        render(st, owner, store, access)
