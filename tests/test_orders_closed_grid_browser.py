"""Real Orders component with synthetic rows and intercepted HTTP only."""
from copy import deepcopy
import re

from playwright.sync_api import expect
from test_orders_feed_browser import fixture, row
import orders_prodigi_grid as grid


def test_closed_rows_are_complete_crossed_out_and_cannot_be_reopened_by_polling():
    with fixture() as (page,frame,_,_,send,errors):
        rows=[]
        for number,label in ((1,'Refunded'),(2,'Cancelled')):
            item=row(number)
            item['cells'].update(order='#SYN-'+label.upper(),prodigi=label)
            item['review']=grid.review({'status':'Needs review'},
                {'edition_order_id':number,'prodigi':label},'')
            item['state']=grid.action_state(None,label)
            rows.append(item)
        active=row(3)
        active['review']['status']='Submitted'
        rows.append(active)
        send(dict(rows=deepcopy(rows),selected=[],active=False))
        expect(frame.locator('tbody tr')).to_have_count(3)
        expect(frame.locator('[data-filter-id="attention"] .count')).to_have_text('0')
        expect(frame.locator('[data-filter-id="complete"] .count')).to_have_text('2')
        expect(frame.locator('[data-filter-id="ready"] .count')).to_have_text('1')
        for number,label in ((1,'Refunded'),(2,'Cancelled')):
            selected=frame.locator(f'tr[data-unit-id="allocation:{number}"]')
            expect(selected.locator('.order-copy')).to_have_css('text-decoration-line','line-through')
            expect(selected.locator('button.badge')).to_have_text(label)
            selected.locator('.order-copy').click()
            expect(frame.locator('.drawer').get_by_role('button',name=re.compile('Reset|Repair|Send'))).to_have_count(0)
        requested=[]
        def status(route):
            requested.append(route.request.url)
            route.fulfill(json={'orders':{
                '1':{'status':'Needs review','has_error':True,'can_restart':True},
                '2':{'status':'Needs review','has_error':True,'can_restart':True},
                '3':{'status':'Submitted','has_error':False,'can_restart':False}}})
        page.route('**/api/orders-companion/status?*',status)
        frame.evaluate('inView=true;refreshing=false;refreshProgress()')
        assert requested and requested[-1].endswith('allocations=3')
        expect(frame.locator('tr[data-unit-id="allocation:1"] button.badge')).to_have_text('Refunded')
        expect(frame.locator('[data-filter-id="attention"] .count')).to_have_text('0')
        frame.locator('[data-filter-id="attention"]').click()
        expect(frame.locator('tbody tr')).to_have_count(0)
        frame.locator('[data-filter-id="complete"]').click()
        expect(frame.locator('tbody tr')).to_have_count(2)
        assert not errors
