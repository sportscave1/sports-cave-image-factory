"""Exercise the real Streamlit sanitizer and fragment remount with synthetic data."""
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest


def test_manual_form_after_streamlit_mount():
    pw = pytest.importorskip("playwright.sync_api")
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
    finally:
        process.terminate()
        process.wait(timeout=10)
