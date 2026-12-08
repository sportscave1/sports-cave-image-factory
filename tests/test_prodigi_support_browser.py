"""Actual mail component and Orders heading, with every request fulfilled offline."""
from contextlib import contextmanager
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import sync_playwright, expect

import orders_page
import support_email_page
from support_email_compose import default_settings
from support_email_smtp import SendRegistry, SMTPConfiguration
from support_email_workspace import Workspace
from tests.email_v2_fixtures import CONFIG, USER, MailboxFixture, fixture_smtp

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "components" / "support_email"


def mail_model(compose=False):
    mailbox, smtp = MailboxFixture(3), fixture_smtp()
    workspace = Workspace({}, USER, CONFIG, SMTPConfiguration(password="fixture"),
                          imap=mailbox, smtp=smtp, registry=SendRegistry())
    with (patch("support_email_store.load_email_settings", return_value=(default_settings(), None)),
          patch("support_email_store.load_metadata", return_value={}),
          patch("support_email_store.audit"),
          patch("supabase_backend.connect", side_effect=AssertionError("No live database"))):
        if compose:
            with patch.object(support_email_page, "st", SimpleNamespace(query_params={"email_compose": "prodigi"})):
                support_email_page._apply_compose_request(workspace, 1)
            assert mailbox.calls == []
        else:
            workspace.load(defer_body=True, essential_only=True)
        model = workspace.model()
    smtp.submit.assert_not_called()
    return model


@contextmanager
def fixture(width, route_name):
    errors, requests = [], []
    captured = Mock()
    with patch.object(orders_page, "st", captured):
        orders_page._render_orders_heading()
    heading = captured.markdown.call_args.args[0]
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(viewport={"width": width, "height": 900})
        context.on("weberror", lambda event: errors.append(str(event.error)))

        def respond(route):
            request = route.request
            parsed = urlparse(request.url)
            requests.append(request.url)
            assert parsed.netloc == "fixture.test", "External request forbidden"
            assert request.method == "GET", "Provider writes forbidden"
            if parsed.path.startswith("/component/"):
                name = Path(parsed.path).name
                assert name in {"index.html", "style.css", "mail.js", "mail_tools.js", "draft_journal.js"}
                mime = "text/html" if name.endswith(".html") else "text/css" if name.endswith(".css") else "text/javascript"
                route.fulfill(content_type=mime, body=(COMPONENT / name).read_text(encoding="utf-8"))
            elif parse_qs(parsed.query).get("page") == ["orders"]:
                style = (ROOT / "orders_page.css").read_text(encoding="utf-8")
                route.fulfill(content_type="text/html", body=(
                    '<style>body{margin:0;font:14px Arial}*{box-sizing:border-box}'
                    '[data-testid="stVerticalBlock"]{display:flex;flex-direction:column;gap:16px}</style>' + style
                    + '<div data-testid="stMainBlockContainer"><div data-testid="stVerticalBlock">'
                    '<div data-testid="stFragment"><div data-testid="stVerticalBlock">'
                    '<div data-testid="stElementContainer"><div data-testid="stMarkdownContainer">'
                    + heading + '</div></div><div data-testid="stElementContainer">'
                    '<input class="st-key-orders_search_text" aria-label="Search orders"></div></div></div></div></div>'
                ))
            else:
                compose = parse_qs(parsed.query).get("email_compose") == ["prodigi"]
                model = json.dumps(mail_model(compose)).replace("<", "\\u003c")
                route.fulfill(content_type="text/html", body=(
                    '<style>html,body{margin:0;height:100%;overflow:hidden}iframe{width:100%;height:100%;border:0}</style>'
                    '<iframe src="/component/index.html" sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox"></iframe>'
                    '<script>window.events=[];window.SportsCaveTopBar={};const model=' + model + ';'
                    'addEventListener("message",e=>{const f=document.querySelector("iframe");'
                    'if(e.source!==f.contentWindow)return;'
                    'if(e.data.type==="streamlit:componentReady")f.contentWindow.postMessage({type:"streamlit:render",args:{model}},location.origin);'
                    'if(e.data.type==="streamlit:setComponentValue")events.push(e.data.value);});</script>'
                ))

        context.route("**/*", respond)
        page = context.new_page()
        page.goto("http://fixture.test/os?page=" + route_name)
        try:
            yield page, requests, errors
        finally:
            context.close()
            browser.close()


@pytest.mark.parametrize("width", [1440, 768, 390, 320])
@pytest.mark.parametrize("route_name", ["orders", "email"])
def test_support_opens_new_os_tab_without_growing_layout(width, route_name):
    with fixture(width, route_name) as (page, requests, errors):
        if route_name == "orders":
            link = page.get_by_role("link", name="Request support", exact=True)
            host, selector = page, ".orders-heading"
            assert link.evaluate("n=>getComputedStyle(n.closest('[data-testid=stVerticalBlock]')).gap") == "8px"
        else:
            host = page.frame_locator("iframe")
            link = host.get_by_role("link", name="Support", exact=True)
            expect(host.get_by_role("button", name="Search filters", exact=True)).to_be_visible()
            selector = ".topbar"
        expect(link).to_be_visible()
        expect(link).to_have_attribute("target", "_blank")
        expect(link).to_have_attribute("rel", "noopener noreferrer")
        box = host.locator(selector)
        before = box.evaluate("n=>({height:n.clientHeight,scroll:n.scrollHeight,width:n.clientWidth,scrollWidth:n.scrollWidth})")
        assert before["scroll"] <= before["height"] + 1, before
        assert before["scrollWidth"] <= before["width"] + 1, before
        with page.expect_popup() as opened:
            link.click()
        popup = opened.value
        composer = popup.frame_locator("iframe")
        expect(composer.locator("#draft-to")).to_have_value("pro@prodigi.com")
        expect(composer.locator("#editor")).to_be_visible()
        expect(composer.get_by_role("button", name="Send", exact=True)).to_be_enabled()
        assert "page=" + route_name in page.url
        assert any("page=email&email_compose=prodigi" in url for url in requests)
        assert not popup.evaluate("events.some(e=>e.action==='send')")
        # Removing just this link recovers the previous row height exactly.
        link.evaluate("n=>n.remove()")
        after = box.evaluate("n=>n.clientHeight")
        assert before["height"] == after
        assert not errors
