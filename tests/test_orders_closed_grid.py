"""Closed order history must take precedence over obsolete preparation errors."""
from copy import deepcopy

import pytest
import order_completion
import order_action_state
import orders_feed
import orders_prodigi_grid as grid


@pytest.mark.parametrize('evidence,label', [
    ({'financial_status':'REFUNDED'}, 'Refunded'),
    ({'_orders_refund':{'closed':True,'blocked':True,'status':'Refunded'}}, 'Refunded'),
    ({'cancelled_at':'2026-12-07T00:00:00Z'}, 'Cancelled'),
    ({'order_raw_json':{'_orders_refund':{'cancelled_at':'2026-12-07T00:00:00Z'}}}, 'Cancelled'),
])
@pytest.mark.parametrize('old_status', ['Needs review','Submitted','Complete'])
def test_closed_history_overrides_old_errors_repairs_holds_and_completion(evidence,label,old_status):
    raw=dict(edition_order_id=1,order='#SYN-CLOSED',**evidence)
    raw['prodigi']=order_action_state.final_fulfilment_status(raw)
    assert raw['prodigi']==label
    saved=dict(status=old_status,last_failure={'error_type':'OldFailure'},
        _inbox={'blocking':True},_artwork={'active':True,'repairable':True},
        certificate_url='https://fixture.test/certificate.pdf')
    before=deepcopy(saved)
    row,=grid.payload_rows([raw],[raw],{'1':saved},allowed=False)
    assert row['cells']['prodigi']==label
    assert row['state']['tone']=='complete' and row['state']['action']==''
    assert row['review']['status']==label and row['review']['crossed_out']
    assert orders_feed.category(row)=='complete'
    for flag in ('has_error','can_restart','can_reset','can_merge_restart','customer_hold'):
        assert row['review'][flag] is False
    assert row['review']['artwork']=={}
    assert order_action_state.fulfilment_step_is_complete(raw)
    assert not order_action_state.row_requires_action(raw)
    assert saved==before


@pytest.mark.parametrize('refund', [
    {'closed':False,'status':'Partially Refunded'},
    {'closed':False,'blocked':True,'status':'Refund Pending'},
])
def test_partial_and_pending_refunds_do_not_become_closed_history(refund):
    raw=dict(edition_order_id=2,financial_status='PARTIALLY_REFUNDED',_orders_refund=refund)
    assert order_completion.completion_label(raw)==''
    assert grid.review({'status':'Needs review'},raw,'')['can_restart']
    assert order_completion.completion_label({**raw,'prodigi':'Refunded'})==''


def test_unrelated_paid_order_is_still_counted_and_not_mistaken_for_refunded_order():
    paid=dict(edition_order_id=3,shopify_order_id='synthetic-paid',financial_status='PAID',prodigi_status='')
    refunded=dict(edition_order_id=1,shopify_order_id='synthetic-refund',financial_status='REFUNDED')
    assert order_action_state.order_ids_requiring_action([paid,refunded])=={'synthetic-paid'}
    assert orders_feed.category({'cells':{'prodigi':'Refunded'},
        'review':{'status':'Needs review','can_restart':True,'customer_hold':True,'artwork':{'repairable':True}}})=='complete'
