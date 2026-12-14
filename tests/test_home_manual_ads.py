"""OS Home through the existing Ads route, backed only by disposable PostgreSQL."""
from uuid import uuid4

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

import ads_companion_quick_add as quick
import ads_page
import design_publish_ad as ads
import files_upload_api
import home_manual_ads as manual
import home_morning_brief_publish as api
import os_accounts
from test_ads_companion_queue import ROW, USER, queued_store, store, database, no_provider_network
from test_home_manual_streamlit import home_url
from tests.test_ads_status_reliability_browser import status

PATH = "/ops/home/manual-ads"
PICKER = "/api/staff-product-uploads/ad-quick-add"
ORIGIN = {"origin": "http://testserver"}


def test_manual_selection_rejects_conflicting_durable_ids():
    short = dict(identity="id::123", row=ROW, label="Collector Tribute")
    gid = dict(short, identity="id::gid://shopify/Product/123")
    with pytest.raises(ValueError, match="unique"):
        manual.product([short, gid], short["identity"])
    with pytest.raises(ValueError, match="unique"):
        manual.product([dict(short, row=dict(ROW, shopify_product_id="456"))], short["identity"])


@pytest.fixture
def client(queued_store, monkeypatch):
    monkeypatch.setattr(manual, "connect", queued_store)
    monkeypatch.setattr(api, "_request_user", lambda *a, **kw: USER)
    monkeypatch.setattr(files_upload_api, "_request_user", lambda *a, **kw: USER)
    monkeypatch.setattr(os_accounts, "is_reporting_owner", lambda user: user == USER)
    monkeypatch.setattr(os_accounts, "can_access_reporting", lambda user: user == USER)
    monkeypatch.setattr(ads_page, "load_edition_ops_product_rows", lambda: [ROW])
    quick._RECORDS.invalidate()
    routes = [Route(path, fn, methods=methods) for path, fn, methods in api.ROUTES]
    routes.append(Route(PICKER, quick.route, methods=["GET", "POST"]))
    with TestClient(Starlette(routes=routes)) as test:
        yield test
    quick._RECORDS.invalidate()


def test_owner_draft_and_atomic_queue_acceptance(client, monkeypatch):
    def post(path, **data):
        return client.post(path, headers=ORIGIN, json=data)

    data = dict(action="create", request_id=str(uuid4()), product="id::123", market="Canada")
    assert client.post(PATH, json=data).status_code == 403
    assert post(PATH, **dict(data, market="UK")).status_code == 400
    assert post(PATH, **dict(data, product="label::Collector Tribute")).status_code == 400
    assert post(PATH, **dict(data, product="id::999")).status_code == 400
    first = post(PATH, **data).json()["draft"]
    assert post(PATH, **data).json()["drafts"] == [first]
    second = post(PATH, **dict(data, request_id=str(uuid4()))).json()["draft"]
    reference = dict(id=first["id"], revision=1)
    assert post(PATH, action="enqueue", **reference).status_code == 400
    update = dict(action="update", product=data["product"], market="Canada", details="New angle", **reference)
    edited = post(PATH, **update).json()["draft"]
    body = dict(product="id::123", sport="Baseball", country="Canada", type="Instant Experience",
                request_id=str(uuid4()), home_draft=reference)
    assert post(PICKER, **body).status_code == 409
    reference["revision"] = 2
    assert post(PICKER, **dict(body, country="USA")).status_code == 409
    with monkeypatch.context() as patch:
        patch.setattr(manual, "_save", lambda *args: 1/0)
        assert post(PICKER, **body).status_code == 503
    assert not ads.dashboard()["jobs"]
    assert client.get(PATH).json()["drafts"] == [edited, second]
    receipt = post(PICKER, **body).json()
    assert receipt["home_draft"] == dict(**reference, job_id=receipt["id"])
    assert post(PICKER, **body).json()["id"] == receipt["id"]
    assert post(PICKER, **dict(body, request_id=str(uuid4()))).status_code == 409
    assert post(PICKER, **dict(body, home_draft=dict(id=second["id"], revision=1))).status_code == 409
    assert post(PATH, **data).status_code == 409
    assert client.get(PATH).json()["drafts"] == [second]
    assert len(ads.dashboard()["jobs"]) == 1
    monkeypatch.setattr(os_accounts, "is_reporting_owner", lambda _: False)
    assert client.get(PATH).status_code == post(PATH, **data).status_code == post(PICKER, **body).status_code == 403


def test_real_home_to_ads_panel(home_url, client, queued_store):
    pw = pytest.importorskip("playwright.sync_api")
    posts, held = [], []
    def handle(route):
        req = route.request
        path = req.url.removeprefix(home_url)
        if path == PATH and req.method == "GET" and not held:
            held.append(route)
            return
        if path not in (PATH, PICKER):
            return route.fulfill(json=status())
        if path == PICKER and req.method == "POST":
            posts.append(req.post_data_json)
            if len(posts) == 1:
                return route.fulfill(status=503, json={"error":"Synthetic rejection"})
            if len(posts) == 2:
                return route.fulfill(json={"id": "other-job", "home_draft": {"job_id": "unrelated"}})
        response = client.request(req.method, path, headers=ORIGIN, content=req.post_data)
        route.fulfill(status=response.status_code, json=response.json())

    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page(viewport=dict(width=390,height=860))
        page.set_default_timeout(8000)
        page.route("**/api/staff-product-uploads/**", handle)
        page.route("**/ops/home/manual-ads", handle)
        page.route("**/ops/home/manual-designs", lambda r: r.fulfill(json=dict(drafts=[])))
        page.goto(home_url + "/?manual=1&ads=1")
        table = page.locator(".sc-home-ads")
        manual_rows = table.locator("article[data-id]")
        add = table.locator(".sc-manual-new")
        pw.expect(table.locator(":scope > article")).to_have_count(5,timeout=15000)
        pw.expect(add.locator("form")).to_have_count(0)
        for n in (6,7):
            page.get_by_label(f"{n}. Add a new ad").press("Enter")
            field = add.get_by_role("combobox", name="Product")
            pw.expect(field).to_be_focused()
            if n == 6:
                held[0].fulfill(json={"drafts":[]})
            field.fill("Tribute")
            pw.expect(add.get_by_role("option", name="Collector Tribute · 123")).to_be_visible()
            field.press("ArrowDown")
            field.press("Enter")
            add.get_by_label("Market").select_option("Canada")
            if n == 6:
                add.get_by_label("Details (optional)").fill("Angle <img>\nSecond line")
            add.get_by_text("Save draft", exact=True).click()
            pw.expect(manual_rows).to_have_count(n-5)
        # A replacement morning edition must not take the owner drafts with it.
        with queued_store() as conn, conn.cursor() as cur:
            cur.execute("""INSERT INTO app_settings(key,value,updated_at)
                           VALUES ('home_meta_morning_brief','{"ad_recommendations":[]}'::jsonb,now())""")
        page.reload()
        pw.expect(manual_rows).to_have_count(2,timeout=15000)
        manual_rows.first.locator("summary").click()
        pw.expect(manual_rows.first).to_contain_text("Angle <img>")
        assert table.evaluate("e => e.scrollWidth <= e.clientWidth")
        manual_rows.first.get_by_text("Edit", exact=True).click()
        editor = manual_rows.first.locator("form")
        pw.expect(editor.get_by_role("option", name="Collector Tribute · 123")).to_be_visible()
        editor.get_by_label("Details (optional)").fill("Revised angle")
        editor.get_by_text("Save draft", exact=True).click()
        pw.expect(manual_rows.first).to_have_attribute("data-revision","2")
        drafts = client.get(PATH).json()["drafts"]
        assert drafts[0]["details"] == "Revised angle"
        preview = manual_rows.first.get_by_role("button", name="Add to Queue")
        preview.click()
        pw.expect(page.locator("#sc-ad-product")).to_have_value("Collector Tribute")
        pw.expect(page.locator("#sc-ad-country")).to_have_value("Canada")
        page.locator("#sc-os-ads-close").click()
        assert not posts and client.get(PATH).json()["drafts"] == drafts
        page.once("dialog", lambda d: d.accept())
        preview.click()
        pw.expect(page.locator("#sc-ad-product")).to_be_focused()
        page.locator("#sc-ad-submit").click()
        pw.expect(page.locator("#sc-ad-message")).to_have_text("Synthetic rejection")
        pw.expect(manual_rows).to_have_count(2)
        page.locator("#sc-ad-submit").click()
        pw.expect(page.locator("#sc-ad-message")).to_contain_text("receipt unconfirmed")
        pw.expect(manual_rows).to_have_count(2)
        page.locator("#sc-ad-submit").click()
        pw.expect(page.locator("#sc-ad-message")).to_have_text("Added to Ads queue")
        pw.expect(manual_rows).to_have_count(1)
        assert posts[0] == posts[1] == posts[2]
        assert posts[0]["home_draft"] == {"id":drafts[0]["id"], "revision":2}
        assert client.get(PATH).json()["drafts"] == drafts[1:]
        pw.expect(manual_rows.locator("summary")).to_contain_text("6. Collector Tribute")
        pw.expect(table.locator(":scope > article")).to_have_count(5)
        pw.expect(page.get_by_label("7. Add a new ad")).to_be_visible()
        page.locator("#sc-os-ads-close").click()
        page.once("dialog", lambda d: d.accept())
        manual_rows.first.get_by_role("button", name="Add to Queue").click()
        pw.expect(page.locator("#sc-ad-product")).to_be_focused()
        page.locator("#sc-ad-country").select_option("USA")
        page.locator("#sc-ad-submit").click()
        pw.expect(page.locator("#sc-ad-message")).to_have_text("Added to Ads queue")
        assert len(posts) == 4 and "home_draft" not in posts[-1]
        assert client.get(PATH).json()["drafts"] == drafts[1:]
        browser.close()
