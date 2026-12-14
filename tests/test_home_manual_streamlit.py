"""Exercise the real Streamlit sanitizer and fragment remount with synthetic data."""
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest


@pytest.fixture
def home_url():
    pytest.importorskip("playwright.sync_api")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    fixture = Path(__file__).with_name("home_refresh_fixture.py")
    process = subprocess.Popen([
        sys.executable, "-B", "-m", "streamlit", "run", str(fixture),
        "--server.address", "127.0.0.1", "--server.port", str(port), "--server.headless", "true",
    ], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        for _ in range(60):
            try:
                with urlopen(url + "/_stcore/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(.2)
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_manual_form_after_streamlit_mount(home_url):
    pw = pytest.importorskip("playwright.sync_api")
    url = home_url
    saved = []

    def handle(route):
        if route.request.method == "POST":
            data = route.request.post_data_json
            saved.append(dict(data, id="synthetic", revision=1))
            return route.fulfill(json=dict(draft=saved[0], drafts=saved, queued=False))
        route.fulfill(json=dict(drafts=saved))
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.route("**/ops/home/manual-designs", handle)
        page.goto(url + "/?manual=1")
        page.get_by_label("5. Add a new design", exact=True).click(timeout=15000)
        page.get_by_label("Design / subject title").fill("Synthetic")
        page.get_by_label("Moment or hook").fill("Final")
        page.get_by_role("combobox", name="Market").select_option("Canada")
        page.get_by_label("Details", exact=True).fill("Line one\nLine two")
        page.get_by_text("Save draft", exact=True).click()
        pw.expect(page.get_by_label("6. Add a new design", exact=True)).to_be_visible()
        assert saved[0]["title"] == "Synthetic" and saved[0]["action"] == "create"
        page.get_by_text("5. Synthetic (Canada)", exact=True).click()
        pw.expect(page.get_by_text("Final", exact=False).first).to_be_visible()
        page.reload()
        pw.expect(page.get_by_text("5. Synthetic (Canada)", exact=True)).to_be_visible()
        assert len(saved) == 1
        browser.close()


def test_ad_preview_after_streamlit_mount(home_url):
    from tests.test_ads_status_reliability_browser import status
    pw = pytest.importorskip("playwright.sync_api")
    products = [dict(id="id::" + key, name="Same title", sport="Basketball", country="USA")
                for key in ("999", "gid://shopify/Product/101", "102", "gid://shopify/Product/102")]
    posts = []

    def intercept(route):
        if route.request.method == "POST":
            posts.append(route.request.post_data_json)
            return route.fulfill(json={"ok": True})
        if "ad-quick-add" in route.request.url:
            return route.fulfill(json=dict(products=products, countries=["USA", "Canada"],
                                           sports=["Basketball"]))
        route.fulfill(json=status())

    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.route("**/api/staff-product-uploads/**", intercept)
        page.route("**/ops/home/manual-designs", lambda route: route.fulfill(json=dict(drafts=[])))
        page.route("**/ops/home/manual-ads", lambda route: route.fulfill(json=dict(drafts=[])))
        page.goto(home_url + "/?manual=1&ads=1")
        table = page.locator(".sc-legends + .sc-home-ads")
        buttons = table.get_by_role("button", name="Add to Queue")
        pw.expect(buttons).to_have_count(5, timeout=15000)
        pw.expect(page.locator(".sc-legends > article")).to_have_count(4)
        pw.expect(page.locator("#sc-os-ads-card")).to_be_visible()
        for width in (1440, 820, 390, 320):
            page.set_viewport_size(dict(width=width, height=900))
            assert table.evaluate("e=>e.scrollWidth<=e.clientWidth")
        table.locator("summary").first.press("Space")
        pw.expect(table.locator(".sc-brief-body").first).to_be_visible()
        field = page.locator("#sc-ad-product")
        for i in (1, 2):
            buttons.nth(i).press("Enter")
            pw.expect(page.locator("#sc-ad-message")).to_contain_text("No unique")
            pw.expect(field).to_have_value("")
            page.locator("#sc-os-ads-close").click()
        buttons.first.press("Enter")
        pw.expect(field).to_be_focused()
        pw.expect(field).to_have_attribute("data-selected-product", products[1]["id"])
        pw.expect(page.locator("#sc-ad-country")).to_have_value("Canada")
        pw.expect(page.locator("#sc-ad-sport")).to_have_value("Basketball")
        pw.expect(page.locator("#sc-ad-type")).to_have_value("Instant Experience")
        assert not posts
        page.locator("#sc-ad-submit").click()
        pw.expect(page.locator("#sc-ad-message")).to_have_text("Added to Ads queue")
        assert len(posts) == 1 and posts[0]["product"] == products[1]["id"]
        field.fill("Unfinished search")
        page.locator("#sc-os-ads-close").click()
        buttons.first.click()
        pw.expect(field).to_have_value("Unfinished search")
        assert len(posts) == 1
        browser.close()
