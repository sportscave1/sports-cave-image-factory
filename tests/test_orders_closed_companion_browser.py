"""Real header rendering with synthetic, read-only responses."""
import json

import pytest
from playwright.sync_api import sync_playwright, expect
from test_orders_notification_recovery_browser import SOURCE, SIDEBAR, config, fixture


@pytest.mark.parametrize('width', [1440, 390])
def test_closed_companion_is_crossed_out_and_has_no_error_or_notification(width):
    settings = config(staffUploadProgress=True)
    html = SOURCE.replace('__SPORTS_CAVE_TOP_BAR_CONFIG__', json.dumps(settings))
    html = html.replace('<body>', '<body>'+SIDEBAR)
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width':width,'height':900})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        def respond(route):
            assert route.request.method == 'GET'
            url = route.request.url
            if url == 'http://fixture.test/':
                return route.fulfill(body=html, content_type='text/html')
            if '/api/staff-product-uploads/status' in url:
                return route.fulfill(json={'jobs':[], 'online':True, 'queues':{'orders':{
                    'enabled':True,'online':True,'waiting':0,'automation_enabled':True,
                    'jobs':[{'id':'3607','title':'#SC3607 · Synthetic artwork',
                        'label':'Refunded','state':'complete','percent':100,
                        'crossed_out':True,'can_restart':False}]}}})
            if url.endswith('/order-status'):
                return route.fulfill(json={'ok':True,'action_required_count':0,'badge_label':''})
            return route.fulfill(json={'ok':True,'notifications':[]})
        page.route('**/*', respond)
        try:
            page.goto('http://fixture.test/')
            expect(page.locator('#sc-os-orders-stage')).to_have_text('Refunded')
            expect(page.locator('#sc-os-orders-status')).to_have_attribute('data-state','complete')
            expect(page.locator('#sc-os-orders-title')).to_have_css('text-decoration-line','line-through')
            expect(page.locator('#sc-os-orders-notification-count')).to_have_count(0)
            if width >= 768:
                page.locator('#sc-os-orders-status summary').click()
                expect(page.locator('#sc-os-orders-list strong')).to_have_css('text-decoration-line','line-through')
            else:
                # The existing mobile rotation shows active work only.
                expect(page.locator('#sc-os-orders-card')).not_to_be_visible()
            expect(page.locator('#sc-os-orders-list button')).to_have_count(0)
            page.locator('#sc-os-notifications').click()
            expect(page.locator('#sc-os-notifications-panel')).to_contain_text('No new notifications')
            assert errors == []
        finally:
            browser.close()


def test_refund_clears_an_already_open_notification_panel_on_status_refresh():
    notices = [{'title':'Old certificate failure for #SC3607', 'subtitle':'Orders', 'route_key':'orders'}]
    with fixture(count=1, notifications=notices) as (page, state):
        page.locator('#sc-os-notifications').click()
        expect(page.locator('#sc-os-notifications-panel')).to_contain_text('Old certificate failure')
        state['count'] = 0
        state['notifications'] = []
        page.clock.run_for(31000)
        expect(page.locator('#sc-os-notifications-panel')).to_contain_text('No new notifications')
        expect(page.locator('#sc-os-orders-notification-count')).to_have_count(0)
