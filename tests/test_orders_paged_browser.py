"""Actual Orders iframe; all requests fulfilled by synthetic Playwright routes.

No app startup, credentials, customer data, workers or external HTTP calls.
"""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import json

import pytest
from playwright.sync_api import sync_playwright,expect
from tests.test_orders_feed_browser import row,ROOT
from orders_feed import signature


@contextmanager
def fixture(width,with_preview=False):
    state=dict(hold_review=False,hold=False,pending=[],fail=False,expired=False,requests=[],scope='synthetic-account-session')
    errors=[];events=[]
    def result(body):
        number=body['page'];kind=body['filter'];rows=[]
        for i in range(number*50+1,min(121,number*50+50)+1):
            fresh=row(i);fresh.update(details_loaded=False,pinned=False,psd='',jpg='')
            fresh['review']={k:v for k,v in fresh['review'].items() if k not in ('items','preview','proof_url')}
            if with_preview:fresh['review']['preview']='/synthetic-proof/'+str(i)+'.png'
            rows.append(fresh)
        opened=body.get('opened','')
        if opened:
            current=next((r for r in rows if r['id']==opened),None)
            if current:current.update(details_loaded=True,review={**current['review'],'items':[]})
        info=dict(page=number,page_size=50,filter=kind,total=None,counts=None,has_next=number<2,
            cursor='cursor-'+str(number),next_cursor='cursor-'+str(number+1) if number<2 else None,
            previous_cursor='cursor-'+str(number-1) if number else None)
        return dict(rows=rows,order=[r['id'] for r in rows],removed=[],page_info=info,
            version=signature([number,kind,opened,[(r['id'],r['revision']) for r in rows]]),delayed=False)
    initial=result(dict(page=0,filter='all',opened=''))
    args=dict(rows=initial['rows'],page_info=initial['page_info'],selected=[],active=True,
        feed=dict(paged=True,scope=state['scope'],query='',version=initial['version']))
    with sync_playwright() as runtime:
        browser=runtime.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport=dict(width=width,height=1000))
        page.on('pageerror',lambda error:errors.append(str(error)))
        def respond(route):
            url=route.request.url
            assert url.startswith('http://fixture.test/'),url
            path=url.split('fixture.test',1)[1]
            if path=='/':
                route.fulfill(content_type='text/html',body='<iframe style="width:100%;height:950px;border:0" src="/component/index.html"></iframe>')
            elif path.startswith('/component/'):
                name=path.split('/')[-1].split('?')[0]
                assert name in ('index.html','grid-core.js','repair.js','live.js','page-cache.js','paged.js')
                route.fulfill(content_type='text/html' if name.endswith('html') else 'text/javascript',body=(ROOT/name).read_text(encoding='utf-8'))
            elif path.startswith('/synthetic-proof/'):
                import base64
                state.setdefault('images',[]).append(path)
                route.fulfill(content_type='image/png',body=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='))
            elif path=='/api/orders/counts':
                route.fulfill(json=dict(orders=121,counts=dict(all=121,attention=0,progress=121,ready=0,complete=0)))
            elif path=='/api/orders/feed':
                body=route.request.post_data_json;state['requests'].append(body)
                if state['expired']:
                    route.fulfill(status=409,json=dict(code='orders_cursor_expired'));return
                if state['fail']:
                    route.fulfill(status=503,json=dict(code='orders_busy'));return
                payload=result(body)
                if state['hold_review'] and body.get('purpose')=='review' or state['hold'] and body['page']==1:state['pending'].append((route,payload))
                else:route.fulfill(json=payload)
            else:raise AssertionError('Unexpected fixture request: '+path)
        page.route('**/*',respond);page.goto('http://fixture.test/')
        page.evaluate("window.events=[];addEventListener('message',e=>{if(e.data.type==='streamlit:setComponentValue')events.push(e.data.value)})")
        frame=page.frames[1];frame.wait_for_function("typeof render==='function'")
        def send(value):page.evaluate("v=>document.querySelector('iframe').contentWindow.postMessage({type:'streamlit:render',args:v},location.origin)",value)
        send(args);expect(frame.locator('tbody tr')).to_have_count(50)
        try:yield page,frame,state,args,send,errors
        finally:browser.close()


@pytest.mark.parametrize('width',[1500,390])
def test_paged_navigation_prefetch_review_selection_retry_and_account_isolation(width):
    with fixture(width) as (page,frame,state,args,send,errors):
        if width<720:
            assert frame.evaluate("document.querySelector('table').scrollWidth>document.querySelector('.scroll').clientWidth")
            assert frame.evaluate('document.documentElement.scrollWidth<=innerWidth')
        frame.wait_for_function("!!ordersCache().get(ordersCacheScope(),'all',1)")
        state['hold']=True
        measured=frame.evaluate("""async()=>{
            const start=performance.now();document.getElementById('orders-next-page').click();
            const synchronous={page,elapsed:performance.now()-start,first:document.querySelector('tbody tr').dataset.unitId};
            await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
            return {...synchronous,observed:performance.now()-start};
        }""")
        assert measured['page']==1 and measured['first']=='allocation:51'
        expect(frame.locator('#orders-update-notice')).to_contain_text('Checking latest')
        frame.wait_for_function('ordersOptimistic===true')
        assert state['pending'],'Fresh navigation must revalidate after displaying cache'
        assert frame.evaluate('args.rows.every(r=>r.details_loaded===false)')
        # A stale parent acknowledgement cannot restore page zero.
        send(deepcopy(args));expect(frame.locator('tbody tr').first).to_have_attribute('data-unit-id','allocation:51')
        state['hold']=False
        for route,payload in state['pending']:route.fulfill(json=payload)
        state['pending'].clear();frame.wait_for_function('ordersOptimistic===false&&!feedRefreshing')
        frame.locator('tr[data-unit-id="allocation:60"] input').check()
        expect(frame.locator('.drawer')).to_be_visible()
        frame.wait_for_function("args.rows.find(r=>r.id==='allocation:60').details_loaded===true")
        assert any(r['opened']=='allocation:60' for r in state['requests'])
        frame.locator('.drawer .close').click();expect(frame.locator('.drawer')).to_have_count(0)
        frame.wait_for_function('!feedRefreshing')
        state['fail']=True;frame.evaluate('ordersInvalidatePages();ordersRequestPage(2,filter)')
        expect(frame.locator('#orders-update-notice')).to_contain_text('kept')
        expect(frame.locator('tr[data-unit-id="allocation:60"] input')).to_be_checked()
        state['fail']=False;frame.get_by_role('button',name='Retry',exact=True).click()
        expect(frame.locator('tbody tr')).to_have_count(21)
        expect(frame.locator('tbody tr').first).to_have_attribute('data-unit-id','allocation:101')
        assert frame.evaluate("selected.has('allocation:60')")
        # Real parent-message wiring clears another account's drawer/selection.
        incoming=deepcopy(args);incoming['feed']['scope']='different-synthetic-account';send(incoming)
        frame.wait_for_function("args.feed.scope==='different-synthetic-account'")
        assert frame.evaluate('selected.size===0&&opened===\'\'')
        assert not errors
        out=Path('.local/release-orders-20261207');out.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(out/f'orders-{width}.png'),full_page=True)
        (out/f'browser-{width}.json').write_text(json.dumps(dict(width=width,cache_navigation=measured,errors=errors),indent=2)+'\n')


def test_expired_page_has_a_working_latest_orders_recovery_control():
    with fixture(1500) as (_,frame,state,_,_,errors):
        state['expired']=True;frame.evaluate('ordersRequestPage(1,filter)')
        expect(frame.get_by_role('button',name='Latest orders',exact=True)).to_be_visible()
        state['expired']=False;frame.get_by_role('button',name='Latest orders',exact=True).click()
        frame.wait_for_function('page===0&&!feedRefreshing&&!ordersPageExpired')
        assert state['requests'][-1]['page']==0 and state['requests'][-1]['cursor'] is None
        assert not errors


def test_review_facts_appear_before_slow_details_without_enabling_actions():
    with fixture(1500) as (page, frame, state, args, send, errors):
        state['hold_review'] = True
        frame.locator('tr[data-unit-id="allocation:1"] .order-copy').click()
        expect(frame.locator('.drawer h3')).to_have_text(args['rows'][0]['cells']['product'])
        expect(frame.locator('.drawer .facts')).to_contain_text(args['rows'][0]['cells']['edition'])
        expect(frame.locator('.drawer')).to_contain_text('Loading edition details')
        expect(frame.locator('.drawer .drawer-actions a')).to_have_count(0)
        expect(frame.locator('.drawer').get_by_role('button', name='Reset', exact=True)).to_have_count(0)
        frame.wait_for_function('feedRefreshing')
        assert state['pending']
        assert state['requests'][-1]['purpose'] == 'review'
        assert len(state['requests'][-1]['known']) == 50
        for route, payload in state['pending']:
            route.fulfill(json=payload)
        state['pending'].clear()
        frame.wait_for_function("args.rows.find(r=>r.id==='allocation:1').details_loaded===true")
        assert not errors


@pytest.mark.parametrize('width',[1500,390])
def test_selected_preview_loads_while_full_review_is_pending(width):
    with fixture(width,with_preview=True) as (page,frame,state,args,send,errors):
        assert not state.get('images'), 'Never preload the entire listing'
        state['hold_review']=True
        frame.locator('tr[data-unit-id="allocation:1"] .order-copy').click()
        frame.wait_for_function("document.querySelector('.proof img')?.naturalWidth>0")
        assert state['images']==['/synthetic-proof/1.png']
        assert frame.evaluate("args.rows[0].details_loaded===false")
        assert not frame.get_by_role('heading',name='Edition checklist',exact=True).count()
        # The same decoded element survives the fresh QA response.
        frame.evaluate("window.syntheticProof=document.querySelector('.proof img')")
        for route,payload in state['pending']:route.fulfill(json=payload)
        state['pending'].clear()
        expect(frame.get_by_role('heading',name='Edition checklist',exact=True)).to_be_visible()
        assert frame.evaluate("document.querySelector('.proof img')===syntheticProof&&syntheticProof.complete&&syntheticProof.naturalWidth>0")
        assert state['images']==['/synthetic-proof/1.png']
        assert not errors
