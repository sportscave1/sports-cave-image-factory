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
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            # This exact Popen is the fixture's own synthetic server.
            process.kill()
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


def test_direct_ad_after_streamlit_mount(home_url):
    from tests.test_ads_status_reliability_browser import status
    pw = pytest.importorskip("playwright.sync_api")
    posts, pending = [], []

    def intercept(route):
        if route.request.method == "POST":
            posts.append(route.request.post_data_json)
            pending.append(route)
            return
        route.fulfill(json=dict(drafts=[]))

    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.route("**/api/staff-product-uploads/**", lambda r: r.fulfill(json=status()))
        page.route("**/ops/home/manual-designs", lambda route: route.fulfill(json=dict(drafts=[])))
        page.route("**/ops/home/manual-ads", intercept)
        page.goto(home_url + "/?manual=1&ads=1")
        table = page.locator(".sc-legends + .sc-home-ads")
        buttons = table.get_by_role("button", name="Add to Queue")
        pw.expect(buttons).to_have_count(5, timeout=15000)
        pw.expect(page.locator(".sc-legends > article")).to_have_count(4)
        for width in (1440, 820, 390, 320):
            page.set_viewport_size(dict(width=width, height=900))
            assert table.evaluate("e=>e.scrollWidth<=e.clientWidth")
        table.locator("summary").first.press("Space")
        pw.expect(table.locator(".sc-brief-body").first).to_be_visible()
        assert not posts
        buttons.first.dblclick()
        pw.expect(buttons.first).to_be_disabled()
        pw.expect(table).to_contain_text("Adding to Ads queue")
        assert len(posts) == 1 and set(posts[0]) == {"action", "pick"}
        pending.pop().abort()
        pw.expect(table).to_contain_text("Queue status unknown")
        buttons.first.press("Enter")
        pw.expect(buttons.first).to_be_disabled()
        pw.expect(table).to_contain_text("Adding to Ads queue")
        assert posts == [posts[0], posts[0]]
        pending.pop().fulfill(json=dict(id="synthetic", pick=posts[0]["pick"]))
        pw.expect(table).to_contain_text("Added to Ads queue")
        pw.expect(buttons.first).to_be_disabled()
        pw.expect(buttons).to_have_count(5)
        pw.expect(page.locator("#sc-ad-product")).not_to_be_visible()
        browser.close()


def test_unchanged_sports_brief_stays_visible_through_refresh_and_reload(home_url):
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1800, "height": 1000})
            page.route("**/api/staff-product-uploads/**", lambda route: route.fulfill(json={}))
            page.route("**/ops/home/**", lambda route: route.fulfill(json=dict(drafts=[])))
            page.goto(home_url + "/?ads=1")
            heading = page.get_by_role("heading", name="Sports Updates", exact=False)
            for width in (1800, 390):
                page.set_viewport_size({"width": width, "height": 1000})
                pw.expect(heading).to_be_visible(timeout=15000)
                pw.expect(page.locator(".sc-daily-summary")).to_be_visible()
                page.locator(".sc-full-brief").click()
                # Multiple 300 ms fragment ticks and 500 ms cache refreshes,
                # with identical data throughout (including on a warm reload).
                page.wait_for_timeout(2200)
                pw.expect(heading).to_be_visible()
                pw.expect(page.locator(".sc-sports-full[open]")).to_have_count(1)
                page.keyboard.press("Escape")
                pw.expect(page.locator(".sc-daily-summary")).to_be_visible()
                pw.expect(page.locator(".sc-meta-brief")).to_have_count(1)
                pw.expect(page.locator('[data-testid="stException"]')).to_have_count(0)
                if width == 1800:
                    page.reload()
        finally:
            browser.close()
