"""Synthetic Companion, disposable Postgres and Streamlit tests. No live connections."""
from datetime import date, timedelta
import json
from unittest.mock import Mock

import pytest

import seo_blog_ideas as ideas
from tests.test_auto_editions_jobs import database  # noqa: F401

FRIDAY = date(2026, 12, 25)


def row(name="Warne"):
    return dict(format="collector guide", title=f"How to frame a {name} edition",
                question=f"Which frame suits a {name} print?",
                evidence="GSC, 18–24 Dec 2026 · 34 clicks for frame sizing, up from 12.",
                target_title="Cricket wall art", target_url="https://www.sportscaveshop.com/collections/cricket",
                available=True, gsc_query="cricket frame sizing")


def edition(*rows, day=FRIDAY):
    return {"destination": "seo_blog", "operation": "replace", "date": str(day),
            "source_gaps": [], "ideas": list(rows)}


@pytest.fixture
def stored(database, monkeypatch):
    jobs, sql = database
    sql.execute("CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz)")
    monkeypatch.setattr(ideas, "connect", jobs.connect)
    monkeypatch.setattr(ideas, "sydney_date", lambda: FRIDAY)
    return sql


def test_first_run_only_then_normal_friday(stored, monkeypatch):
    monday = FRIDAY - timedelta(days=4)
    monkeypatch.setattr(ideas, "sydney_date", lambda: monday)
    initial = dict(edition(row(), day=monday), operation="initial")
    assert ideas.deliver(initial) == ideas.deliver(initial)
    monkeypatch.setattr(ideas, "sydney_date", lambda: monday + timedelta(days=1))
    with pytest.raises(ValueError, match="Initial"):
        ideas.deliver(dict(edition(row("Lara"), day=monday + timedelta(days=1)), operation="initial"))
    assert ideas.current()["date"] == str(monday)
    monkeypatch.setattr(ideas, "sydney_date", lambda: FRIDAY)
    assert ideas.deliver(edition(row("Smith")))["current"]["ideas"] == [row("Smith")]


def test_replace_rank_replay_conflict_exclusions_and_empty_review(stored, monkeypatch):
    sql = stored
    sql.execute("INSERT INTO app_settings(key,value) VALUES ('home_seo_daily_report','{}')")
    rows = [row(n) for n in ("Warne", "Lara", "McGrath", "Ponting", "Waugh")]
    value = edition(*rows)
    assert not ideas.current()
    first = ideas.deliver(value)
    assert first["current"]["ideas"] == rows
    assert ideas.deliver(value) == first
    assert ideas.deliver(ideas.CONTEXT)["current"] == ideas.current()
    with pytest.raises(ValueError, match="different"):
        ideas.deliver(edition())
    assert ideas.current() == first["current"]
    week2 = FRIDAY + timedelta(days=7)
    monkeypatch.setattr(ideas, "sydney_date", lambda: week2)
    with pytest.raises(ValueError, match="repeated"):
        ideas.deliver(edition(dict(row("New"), title=rows[0]["title"].upper()+"!"), day=week2))
    with pytest.raises(ValueError, match="repeated"):
        ideas.deliver(edition(row("New"), row("New"), day=week2))
    assert ideas.current() == first["current"]
    sql.execute("CREATE TABLE seo_blog_projects_v2(title text, workspace_key text, updated_at timestamptz)")
    sql.execute("INSERT INTO seo_blog_projects_v2 VALUES (%s,'sports-cave',now())", (row("Saved")["title"],))
    with pytest.raises(ValueError, match="repeated"):
        ideas.deliver(edition(row("Saved"), day=week2))
    ideas.deliver(edition(row("Smith"), day=week2))
    assert ideas.current()["ideas"] == [row("Smith")]
    assert len(ideas.deliver(ideas.CONTEXT)["exclusions"]) == 5
    week3 = week2 + timedelta(days=7)
    monkeypatch.setattr(ideas, "sydney_date", lambda: week3)
    with pytest.raises(ValueError, match="repeated"):
        ideas.deliver(edition(rows[2], day=week3))
    ideas.deliver(edition(day=week3))
    assert ideas.current()["ideas"] == []
    assert ideas.deliver(ideas.CONTEXT)["project_titles"] == [row("Saved")["title"]]
    sql.execute("SELECT value FROM app_settings WHERE key='home_seo_daily_report'")
    assert sql.fetchone()["value"] == {}


@pytest.mark.parametrize("change", [
    {"format": "roundup"}, {"available": False}, {"available": 1},
    {"title": "Best cricket posters"}, {"question": ""}, {"evidence": "Trending"},
    {"target_url": "https://sportscaveshop.com@evil.example/products/cricket"},
    {"target_url": "https://sportscaveshop.com/blogs/news"}, {"title": "Email customer@example.com"},
    {"target_url": "https://sportscaveshop.com/products/../admin"}, {"gsc_query": None},
])
def test_reject_unusable_ideas(change):
    with pytest.raises(ValueError):
        ideas._validate(edition({**row(), **change}), FRIDAY)


def test_timely_stories_need_both_sports_and_audience_evidence():
    story = dict(row(), format="timely sports story")
    for evidence in (story["evidence"], "Sports Updates, 24 Dec 2026 · a new record"):
        with pytest.raises(ValueError):
            ideas._validate(edition(dict(story, evidence=evidence)), FRIDAY)
    story["evidence"] = "Sports Updates on 24 Dec highlighted the milestone. " + story["evidence"]
    assert ideas._validate(edition(story), FRIDAY)["ideas"] == [story]


def test_friday_and_size():
    with pytest.raises(ValueError):
        ideas._validate(edition(*[row(str(i)) for i in range(6)]), FRIDAY)
    for other in [FRIDAY - timedelta(days=1), FRIDAY + timedelta(days=7)]:
        with pytest.raises(ValueError):
            ideas._validate(edition(row(), day=other), FRIDAY)
    saturday = FRIDAY + timedelta(days=1)
    with pytest.raises(ValueError):
        ideas._validate(edition(row(), day=saturday), saturday)


def test_connector_guard_and_readback(stored, monkeypatch):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    import chatgpt_crm_mcp as mcp
    import seo_daily_context

    monkeypatch.setenv("SPORTS_CAVE_HOSTED_BRIEFS", "1")
    key = b"synthetic-private-report-key"
    monkeypatch.setattr(mcp, "_key", lambda: key)
    monkeypatch.setattr(mcp, "_active_owner", lambda claims, page: page != "ads_google")
    monkeypatch.setattr(mcp.briefs, "enqueue", Mock(side_effect=AssertionError("Home must not be called")))
    monkeypatch.setattr(mcp, "growth_report", lambda day: {})
    monkeypatch.setattr(mcp.briefs, "status", lambda kind: {})
    monkeypatch.setattr(seo_daily_context, "context", lambda day: {})
    client = TestClient(Starlette(routes=[Route(mcp.MCP_PATH, mcp.mcp, methods=["POST"])]))

    def call(args, name="submit_daily_home_brief", scope=mcp.PUBLISH_SCOPE):
        access = mcp._seal(key, "access", {"sub": "owner", "version": "1", "scope": scope,
                                         "iss": mcp.ISSUER, "aud": mcp.RESOURCE})
        return client.post(mcp.MCP_PATH, headers={"Authorization": "Bearer " + access}, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args}})

    growth = call({"date": "2026-11-19"}, "get_growth_analytics", mcp.GROWTH_SCOPE)
    assert growth.json()["result"]["structuredContent"]["seo_blog_ideas_enabled"]
    args = {"kind": "meta", "edition": edition(row())}
    assert call(args, scope=mcp.GROWTH_SCOPE).json()["result"]["isError"]
    assert call(args).json()["result"]["structuredContent"]["current"]["ideas"] == [row()]
    context = call({"kind": "meta", "edition": ideas.CONTEXT}).json()["result"]["structuredContent"]
    assert context["destination"] == "seo_blog" and context["current"] == ideas.current()
    monkeypatch.setattr(mcp, "_active_owner", lambda claims, page: page != "seo_blog")
    assert call(args).status_code == 401
    mcp.briefs.enqueue.assert_not_called()


def test_blog_route_starts_saved_research_from_ranked_idea(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("SEO_PHASE1_MODE", "local")
    fixture = json.dumps(edition(row(), row("Lara")))
    app = AppTest.from_string("""
import streamlit as st
import json, seo_navigation, seo_phase1_ui, seo_workspace
class Store:
    def load(self):
        return st.session_state['state']
    def save(self, state):
        st.session_state['state'] = state
if 'state' not in st.session_state:
    st.session_state['state'] = seo_workspace.default_state()
    st.session_state['state']['settings']['weekly_blog_ideas'] = json.loads(%r)
seo_phase1_ui.render({'role':'admin','id':'fixture','display_name':'Editor','is_active':True},
                     seo_navigation.SEO_BLOG_ROUTE, store=Store())
""" % fixture, default_timeout=20).run()
    assert not app.exception
    buttons = [button for button in app.button if button.label == "Start brief"]
    assert len(buttons) == 2
    buttons[1].click().run()
    assert not app.exception
    projects = app.session_state["state"]["blog_projects"]
    assert len(projects) == 1 and projects[0]["title"] == row("Lara")["title"]
    assert projects[0]["brief"]["target_url"] == row()["target_url"]
    assert row("Lara")["question"] in projects[0]["prompt_1"]
    assert row("Lara")["evidence"] in projects[0]["prompt_1"]
    assert projects[0]["brief"]["publication_preference"] == "Draft"
