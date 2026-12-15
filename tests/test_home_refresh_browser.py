"""Run against the isolated home_refresh_fixture on port 18893."""
from playwright.sync_api import sync_playwright, expect


def test_repeated_home_refresh_replaces_panels():
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        try:
            page=browser.new_page()
            page.goto('http://127.0.0.1:18893')
            expect(page.get_by_role('button',name='Retry Sports Updates')).to_have_count(0)
            expect(page.locator('.sc-daily-summary')).to_have_count(1, timeout=10000)
            for width in (1600,390):
                page.set_viewport_size(dict(width=width,height=1000))
                initial=page.locator('.sc-daily-summary').inner_text()
                for _ in range(5):
                    page.wait_for_timeout(700)
                    expect(page.locator('.sc-daily-summary')).to_have_count(1)
                    expect(page.locator('.sc-meta-brief')).to_have_count(1)
                    expect(page.locator('[data-testid="stException"]')).to_have_count(0)
                    expect(page.get_by_role('button',name='Retry Sports Updates')).to_have_count(0)
                expect(page.locator('.sc-daily-summary')).not_to_have_text(initial)
                page.get_by_role('button',name='Full rerun',exact=True).click()
            expect(page.locator('.sc-legends')).to_have_count(1)
        finally:
            browser.close()
