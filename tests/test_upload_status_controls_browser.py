"""Real header, synthetic HTTP: chat navigation and cancellation races."""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright, expect


def test_chat_link_and_cancel_receipt_survive_a_stalled_and_stale_poll(tmp_path):
    source = (Path(__file__).parents[1] / 'components/sports_cave_top_bar/index.html').read_text(encoding='utf8')
    key = '00000000-0000-0000-0000-000000000001'
    chat = 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b/c/00000000-0000-0000-0000-000000000002'
    job = dict(id=key, dispatch_id=key, title='Five Times the Standard – Alex de Minaur Wall Art',
               stage=5, label='ChatGPT submitted · waiting for live publication and PSD mapping',
               percent=93, detail='Waiting for verified publication', chat_url=chat, updated_at='fixture-before',
               cancellable=True, cancelled=False, restartable=False)
    payload = dict(online=True, jobs=[job], queues=dict(upload=dict(enabled=True,waiting=0,display=True)))
    config = dict(appName='Sports Cave OS', filesEnabled=True, uploadScope='fixture-owner',
                  staffUploadProgress=True, currentRouteKey='dashboard', revision='upload-controls',
                  searchIndex=[], navigationRouteLabels={}, navigationRouteKeys={})
    html = source.replace('__SPORTS_CAVE_TOP_BAR_CONFIG__', json.dumps(config))
    reads, posts, held, errors = [], [], [], []
    hold = {'status':False, 'cancel':True, 'fail':False}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        try:
            page = browser.new_page(viewport={'width':1280,'height':900})
            page.clock.install()
            page.on('pageerror', lambda error: errors.append(str(error)))

            def respond(route):
                url = route.request.url
                if url == 'http://fixture.test/':
                    route.fulfill(body=html, content_type='text/html')
                elif '/api/staff-product-uploads/status' in url:
                    reads.append(url)
                    if hold['status']:
                        held.append(route)
                    else:
                        route.fulfill(json=payload)
                elif '/api/staff-product-uploads/cancel' in url:
                    posts.append(route.request.post_data_json)
                    if hold['cancel']:
                        held.append(route)
                    else:
                        route.fulfill(status=409, json={'error':'This upload changed. Refresh its status.'})
                else:
                    route.fulfill(json={})

            page.route('**/*', respond)
            page.goto('http://fixture.test/')
            expect(page.locator('#sc-os-staff-upload-title')).to_have_text(job['title'])
            page.locator('#sc-os-staff-upload-summary').click()
            expect(page.get_by_role('link', name='See chat', exact=True)).to_have_attribute('href', chat)
            expect(page.get_by_role('link', name='See chat', exact=True)).to_have_attribute('target', '_blank')
            # A fresh display timestamp must preserve existing row controls.
            page.evaluate("window.originalUploadRow=document.querySelector('#sc-os-staff-upload-list article')")
            payload['checked_at'] = 'new-display-read'
            page.evaluate("document.dispatchEvent(new CustomEvent('sc-design-edit-queued'))")
            expect(page.locator('#sc-os-staff-upload-stage')).to_contain_text('ChatGPT submitted')
            assert page.evaluate("window.originalUploadRow===document.querySelector('#sc-os-staff-upload-list article')")
            job.update(stalled=True, label='Needs attention · Living Room stalled')
            page.evaluate("document.dispatchEvent(new CustomEvent('sc-design-edit-queued'))")
            expect(page.locator('#sc-os-staff-upload-stage')).to_contain_text('Living Room stalled')
            expect(page.locator('#sc-os-staff-uploads')).to_have_attribute('data-stalled','true')
            expect(page.locator('#sc-os-staff-uploads')).to_have_attribute('data-stage','5')
            job.update(stalled=False, label='ChatGPT submitted')
            page.evaluate("document.dispatchEvent(new CustomEvent('sc-design-edit-queued'))")
            expect(page.locator('#sc-os-staff-uploads')).to_have_attribute('data-stalled','false')
            page.evaluate("window.cancelHints=[];document.addEventListener('sc-upload-cancelled',event=>cancelHints.push(event.detail))")
            hold['status'] = True
            page.evaluate("document.dispatchEvent(new CustomEvent('sc-design-edit-queued'))")
            page.wait_for_function('true')  # Flush the synthetic request to the route handler.
            cancel = page.get_by_role('button', name='Cancel upload: '+job['title'], exact=True)
            cancel.click()
            expect(page.locator('#sc-os-staff-upload-stage')).to_have_text('Cancelling…')
            expect(cancel).to_be_disabled()
            assert len(posts) == 1
            stopped = dict(job, stage=7, label='Cancelled', cancelled=True, cancellable=False,
                           restartable=True, percent=0, updated_at='fixture-cancelled', detail='Cancelled by user.')
            post = next(route for route in held if route.request.method == 'POST')
            post.fulfill(json={'job':stopped})
            # No status response has completed: the action receipt alone must
            # remove Cancel and show the confirmed result.
            expect(cancel).to_have_count(0)
            expect(page.locator('#sc-os-staff-upload-stage')).to_have_text('Cancelled')
            assert page.evaluate('cancelHints') == [{'dispatch_id':key}]
            hold['status'] = False
            for route in held:
                if route.request.method == 'GET':
                    route.fulfill(json=payload)  # Deliberately stale, still stage 5.
            page.evaluate("document.dispatchEvent(new CustomEvent('sc-design-edit-queued'))")
            expect(page.locator('#sc-os-staff-upload-stage')).to_have_text('Cancelled')
            expect(page.get_by_role('link', name='See chat', exact=True)).to_have_attribute('href', chat)
            page.screenshot(path=str(tmp_path / 'upload-cancelled.png'))
            # An explicit restart is a different attempt. Old overrides and old
            # conversation links must not hide its real status.
            job = dict(job, dispatch_id='00000000-0000-0000-0000-000000000003',
                       stage=0, label='Queue paused', chat_url='', detail='Restart queued · waiting to start')
            payload['jobs'] = [job]
            payload['queues']['upload'].update(enabled=False, waiting=1)
            page.evaluate("document.dispatchEvent(new CustomEvent('sc-design-edit-queued'))")
            expect(page.locator('#sc-os-staff-upload-stage')).to_contain_text('Paused · waiting to start')
            expect(page.get_by_role('link', name='See chat', exact=True)).to_have_count(0)
            expect(cancel).to_be_enabled()
            # Rejected cancellation restores a usable button and never emits a
            # stop hint for the new attempt.
            hold['cancel'] = False
            cancel.click()
            expect(page.get_by_role('alert')).to_contain_text('This upload changed.')
            expect(cancel).to_be_enabled()
            assert page.evaluate('cancelHints') == [{'dispatch_id':key}]
            assert not errors
        finally:
            browser.close()


def test_automatic_poll_shows_approval_and_error_without_refresh():
    import time
    source = (Path(__file__).parents[1] / 'components/sports_cave_top_bar/index.html').read_text(encoding='utf8')
    config = dict(appName='Sports Cave OS', filesEnabled=True, uploadScope='transition-test',
                  staffUploadProgress=True, currentRouteKey='dashboard', revision='automatic-status',
                  searchIndex=[], navigationRouteLabels={}, navigationRouteKeys={})
    html = source.replace('__SPORTS_CAVE_TOP_BAR_CONFIG__', json.dumps(config))
    job = dict(id='upload', dispatch_id='dispatch', title='Artwork', stage=5, phase='placement',
               checkpoint=2, label='2/3 Office · Companion placement', updated_at='2026-12-18T02:00:00Z')
    history = dict(id='old', stage=6, title='Older upload', phase='complete', label='Done',
                   updated_at='2026-12-17T00:00:00Z')
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        try:
            page = browser.new_page(viewport={'width':1600,'height':750})
            def respond(route):
                if route.request.url=='http://fixture.test/':
                    route.fulfill(body=html, content_type='text/html')
                elif '/api/staff-product-uploads/status' in route.request.url:
                    route.fulfill(json=dict(online=True, upload_polling=True, checked_at=time.time(),
                        upload_report_at=time.time(), display_state='ready', jobs=[history, job],
                        queues=dict(upload=dict(enabled=True, waiting=0, display=True))))
                else:
                    route.fulfill(json={})
            page.route('**/*', respond)
            page.goto('http://fixture.test/')
            stage = page.locator('#sc-os-staff-upload-stage')
            expect(stage).to_have_text(job['label'])
            expect(page.locator('#sc-upload-notices .sc-upload-notice')).to_have_count(0)
            for phase, label in [('approval','Approval needed · see chat'), ('error','Shopify · needs attention')]:
                start = time.monotonic()
                job.update(phase=phase,label=label,stage=7 if phase=='error' else 5)
                expect(stage).to_have_text(label, timeout=3500)
                print('Observed',phase,round(time.monotonic()-start,2),'seconds')
                expect(page.locator('#sc-upload-notices .sc-upload-notice').filter(has_text=label)).to_have_count(1)
            expect(page.locator('#sc-os-staff-upload-title')).to_have_text('Artwork')
        finally:
            browser.close()
