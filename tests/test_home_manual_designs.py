"""Synthetic Home and CRM entry points against disposable PostgreSQL."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

import chatgpt_crm_mcp as mcp
import home_manual_designs as manual
import home_morning_brief_publish as api
import home_sports_morning_brief as sports
import morning_design_queue as queue
import os_accounts
from home_morning_brief_actions import brief_html
from test_brief_opportunity_upgrade import edition, TODAY
from test_morning_design_queue import database, store  # noqa: F401

PATH = "/ops/home/manual-designs"
ORIGIN = {"origin": "http://testserver"}
OWNER = {"email": "owner@example.test", "role": "admin"}


@pytest.fixture
def client(store, monkeypatch):
    for key in os_accounts.REPORTING_OWNER_ENV_KEYS:
        monkeypatch.setenv(key, OWNER["email"])
    monkeypatch.setattr(api, "_request_user", lambda *a, **kw: OWNER)
    routes = [Route(path, fn, methods=methods) for path, fn, methods in api.ROUTES]
    routes.append(Route(mcp.MCP_PATH, mcp.mcp, methods=["POST"]))
    return TestClient(Starlette(routes=routes))


def fields(title="First"):
    return dict(request_id=str(uuid4()), title=title, hook="Final whistle", market="Canada",
                details="First line\nSecond line <img src=x onerror=alert(1)>")


def test_conflict_and_atomic_receipt(client, store, monkeypatch):
    cur, _ = store
    def post(**data):
        return client.post(PATH, headers=ORIGIN, json=data)

    data = fields()
    assert client.post(PATH, json=data).status_code == 403
    assert client.post(PATH, headers={"origin":"https://other.test"}, json=data).status_code == 403
    assert post(action="create", **dict(data, market="UK")).status_code == 400
    first = post(action="create", **data).json()["draft"]
    assert post(action="create", **data).json()["draft"] == first
    assert post(action="create", **dict(data, title="Changed")).status_code == 409
    second = post(action="create", **fields()).json()["draft"]
    assert second["id"] != first["id"]
    target = dict(action="enqueue", id=first["id"], revision=1)
    updated = post(action="update", **dict(first, title="Revised")).json()["draft"]
    assert post(**target).status_code == 409
    target["revision"] = 2
    with monkeypatch.context() as patch:
        patch.setattr(manual, "_receipt", lambda *a: None)
        assert post(**target).status_code == 503
    with monkeypatch.context() as patch:
        patch.setattr(queue, "insert_suggestion", lambda *a, **kw: 1/0)
        assert post(**target).status_code == 503
    cur.execute("SELECT * FROM morning_design_jobs")
    assert cur.fetchall() == []
    assert client.get(PATH).json()["drafts"] == [updated, second]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: post(**target).json(), range(2)))
    assert sorted(r["added"] for r in results) == [False, True]
    assert post(**target).json() == dict(added=False, job_id=first["id"], stage="Pending", drafts=[second])
    assert client.get(PATH).json()["drafts"] == [second]
    cur.execute("SELECT * FROM morning_design_jobs")
    job, = cur.fetchall()
    assert job["title"] == "Revised" and 'primary_market = "CAN"' in job["prompt"]
    assert first["details"] in job["prompt"] and first["hook"] in job["prompt"]
    monkeypatch.setattr(api, "_request_user", lambda *a, **kw: {"role":"staff"})
    assert client.get(PATH).status_code == post(**target).status_code == 403


def test_connector_draft_only(client, store, monkeypatch):
    key = b"test-connector-secret"
    monkeypatch.setenv("SPORTS_CAVE_HOSTED_BRIEFS", "1")
    monkeypatch.setattr(mcp, "_key", lambda: key)
    monkeypatch.setattr(os_accounts.DEFAULT_STORE, "get_user", lambda _: OWNER)
    monkeypatch.setattr(os_accounts, "can_access_page", lambda *_: True)

    def call(name, arguments, scope=mcp.DRAFT_SCOPE):
        access = mcp._seal(key, "access", {"sub":"owner", "version":"1", "scope":scope,
                                          "iss":mcp.ISSUER, "aud":mcp.RESOURCE})
        return client.post(mcp.MCP_PATH, headers={"Authorization":f"Bearer {access}"}, json={
            "jsonrpc":"2.0", "id":1, "method":"tools/call",
            "params":{"name":name, "arguments":arguments}})

    data = fields()
    name = "create_home_design_draft"
    assert call(name, data, mcp.PUBLISH_SCOPE).json()["result"]["isError"]
    assert call(name, data, mcp.SPORTS_SCOPE).json()["result"]["isError"]
    result = call(name, data).json()["result"]["structuredContent"]
    assert result["queued"] is False
    assert call("get_home_design_drafts", {}).json()["result"]["structuredContent"] == {
        "drafts":[result["draft"]]} == client.get(PATH).json()
    assert call("submit_daily_home_brief", {"kind":"sports","edition":{}}).json()["result"]["isError"]
    monkeypatch.setattr(os_accounts, "can_access_page", lambda *_: False)
    assert call(name, fields()).status_code == 401
    store[0].execute("SELECT * FROM morning_design_jobs")
    assert not store[0].fetchall()


def test_panel_and_new_edition(client, store):
    pw = pytest.importorskip("playwright.sync_api")
    cur, _ = store
    def publish(day):
        value = edition()
        value["date"] = day.isoformat()
        for i, item in enumerate(value["design_recommendations"]):
            item["title"] = f"Daily {day.day}-{i}"
            item["product_url"] = f"https://sportscaveshop.com/products/test-{i}"
        value = sports.parse_edition(json.dumps(value), day)
        cur.execute("INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (sports.SETTING_KEY,json.dumps(value)))
        return brief_html(value, editions=[value], today=day, allow_ads=True)

    html = publish(TODAY)
    lost = False
    failed_read = False
    def serve(route):
        nonlocal lost, failed_read
        req = route.request
        if req.url == "https://home.test/":
            return route.fulfill(content_type="text/html", body=html)
        assert req.url.startswith("https://home.test/ops/")
        if not failed_read and req.method == "GET":
            failed_read = True
            return route.fulfill(status=503, json={"error":"Unavailable"})
        response = client.request(req.method, req.url.removeprefix("https://home.test"),
                                  headers=ORIGIN, content=req.post_data)
        if lost:
            lost = False
            return route.abort()
        route.fulfill(status=response.status_code, content_type="application/json", body=response.text)

    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width":375, "height":780})
        page.set_default_timeout(4000)
        page.route("**/*", serve)
        page.goto("https://home.test/")
        rows = page.locator(".sc-manual article")
        headings = rows.locator("summary")
        pw.expect(headings).to_have_text(["5. +"])
        assert "Loading manual designs" not in html and "5. Add a new design" in html
        pw.expect(rows.last.locator("form")).to_be_hidden()
        pw.expect(rows.last.get_by_text("Retry", exact=True)).to_be_hidden()
        headings.last.click()
        pw.expect(rows.last.get_by_text("Save draft")).to_be_disabled()
        rows.last.locator('[name="title"]').fill("Preserved")
        rows.last.get_by_text("Retry", exact=True).click()
        pw.expect(rows.last.get_by_text("Save draft")).to_be_enabled()
        pw.expect(rows.last.locator('[name="title"]')).to_have_value("Preserved")
        assert client.get(PATH).json() == {"drafts":[]}
        headings.last.click()
        for title in ["Alpha", "Beta", "Gamma"]:
            new = rows.last
            new.locator("summary").click()
            for field, value in fields(title).items():
                if field == "market":
                    new.locator("select").select_option(value)
                elif field != "request_id":
                    new.locator(f"[name={field}]").fill(value)
            new.get_by_text("Save draft").click()
            pw.expect(headings).to_have_count(["Alpha","Beta","Gamma"].index(title)+2)
        html = publish(TODAY + timedelta(days=1))
        page.reload()
        pw.expect(headings).to_have_text(["5. Alpha (Canada)", "6. Beta (Canada)", "7. Gamma (Canada)", "8. +"])
        pw.expect(rows.first.locator(".sc-brief-copy")).to_be_hidden()
        headings.first.click()
        pw.expect(rows.first.locator(".sc-brief-copy")).to_contain_text(fields()["details"])
        assert not rows.locator("img").count()
        assert page.locator(".sc-manual").evaluate("e => e.scrollWidth <= e.clientWidth")
        auto = page.locator(".sc-legends > article")
        page.evaluate("""() => {
          window.receipts = [];
          document.addEventListener('sc-design-edit-queued', e => receipts.push(e.detail.id));
        }""")
        for i in range(4):
            row = auto.nth(i)
            assert row.locator("summary").inner_text().startswith(f"{i+1}. Daily 20-{i}")
            assert f"test-{i}" in row.get_by_text("Create Ad").get_attribute("href")
            with page.expect_response("**/enqueue") as result:
                row.get_by_text("Add to Queue").click()
            assert result.value.json()["added"]
            pw.expect(row.get_by_text("Accepted", exact=True)).to_be_disabled()
            pw.expect(row.locator(".sc-brief-status")).to_contain_text("Job accepted")
        assert len(page.evaluate("receipts")) == 4
        assert len(client.get(PATH).json()["drafts"]) == 3
        lost = True
        rows.nth(1).get_by_text("Add to Queue").click()
        pw.expect(page.locator(".sc-manual > [role=status]")).to_contain_text("unknown")
        assert len(page.evaluate("receipts")) == 4
        pw.expect(headings).to_have_count(4)
        rows.nth(1).get_by_text("Add to Queue").click()
        pw.expect(headings).to_have_text(["5. Alpha (Canada)", "6. Gamma (Canada)", "7. +"])
        for count in [2, 1]:
            rows.first.get_by_text("Add to Queue").click()
            pw.expect(headings).to_have_count(count)
        pw.expect(headings).to_have_text(["5. +"])
        assert len(set(page.evaluate("receipts"))) == 7
        cur.execute("SELECT * FROM morning_design_jobs")
        assert len(cur.fetchall()) == 7
        browser.close()
