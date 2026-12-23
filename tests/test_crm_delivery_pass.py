"""Offline worker recovery and image-only invitation regression tests."""
from copy import deepcopy
import os
import re
import uuid
from unittest.mock import Mock, patch

import pytest

from crm_engine import Engine, WorkerStopping
from crm_resend import Config
from crm_shopify import Shopify, CapabilityUnavailable
from tests.test_crm_send_flow import CFG, LIVE, TEST_UNSUBSCRIBE_URL


def test_delivery_is_bounded_and_maintenance_cannot_report_progress():
    store = Mock()
    engine = Engine(store, Mock(), config=Config(LIVE))
    engine.refresh_automation_capabilities = Mock()
    engine.advance_due = Mock()
    engine.send_one = Mock(return_value=True)
    with patch('crm_campaign_schedule.schedule_gate'), patch('crm_campaign_schedule.activate_due'), patch('crm_campaign_dispatch.dispatch'):
        engine.maintenance_only = True
        engine.owner = 'maintenance'
        engine.delivery_checkpoint(force=True)
        engine.send_one.assert_not_called()
        store.set_state.assert_not_called()
        engine.maintenance_only = False
        assert engine.delivery_pass('delivery')
        engine.send_one.assert_called_once()
        assert store.set_state.call_args.args[0] == 'automation_delivery_health'
        store.release.assert_called_once_with('delivery')
        store.set_state.reset_mock()
        engine.send_one.side_effect = WorkerStopping()
        with pytest.raises(WorkerStopping):engine.delivery_pass('delivery')
        store.set_state.assert_not_called()
        assert engine.owner is None
        store.lease.return_value = False
        assert not engine.delivery_pass('other')
        assert store.release.call_count == 2


@pytest.mark.skipif(os.getenv('CRM_TEST_POSTGRES')!='1',reason='Disposable PostgreSQL only')
def test_only_current_owner_can_publish_and_paused_claim_yields():
    from tests.test_crm_postgres import PostgresTests
    from crm_store import Store
    fixture=PostgresTests()
    fixture.setUp()
    store=fixture.store
    maintenance=Store(store.connect)
    maintenance.lease_key='crm_maintenance_lease'
    assert store.lease('old') and maintenance.lease('maintenance')
    assert not store.lease('new')
    store.set_state('worker_lease',{'owner':'old','until':0})
    assert store.lease('new')
    store.release('old')
    for db,owner in ((store,'old'),(maintenance,'maintenance')):
        with pytest.raises(ValueError):db.record_delivery_health(owner,{'status':'ok'})
    assert not store.state('automation_delivery_health')
    store.record_delivery_health('new',{'status':'ok'})
    assert store.state('automation_delivery_health')['status']=='ok'
    store.release('new')
    maintenance.release('maintenance')
    fixture.queue()
    claim=store.claim_send()
    store.release_paused_send(dict(claim,_lifecycle=True))
    assert store.claim_send() is None
    assert not store.begin_send(claim,'hash',claim['recipient_hash'])
    assert not fixture.provider.sent


def test_campaign_wakeup_and_independent_automation_completion():
    from crm_worker import preparation_run
    from threading import Event
    stop=Mock()
    stop.is_set.side_effect=[False,True]
    wake=Event()
    with patch('crm_worker._prepare_campaign',return_value=True):
        preparation_run(Mock(),Mock(),stop,wake)
    assert wake.is_set()
    engine=Engine(Mock(),Mock(),config=Config(LIVE))
    engine.automation_only=True
    engine.advance_due=Mock()
    engine.send_one=Mock(return_value=True)
    engine.refresh_automation_capabilities=Mock()
    with patch('crm_campaign_dispatch.dispatch',side_effect=AssertionError('shared lane')),patch('crm_campaign_schedule.schedule_gate') as schedule:
        assert engine.delivery_pass('shared-owner')
        schedule.assert_not_called()
        engine.store.release.assert_not_called()
        engine.store.set_state.assert_called_once()
        assert engine.store.set_state.call_args.args[0]=='automation_delivery_health'


def test_budget_limits_shopify_and_resets_after_error():
    shop = Shopify(Mock())
    with shop.delivery_budget(0),pytest.raises(CapabilityUnavailable):
        shop.customer(1,fresh=True)
    shop.transport.assert_not_called()
    assert shop.delivery_deadline is None


def banner_flow():
    from scripts.prepare_native_review_emails import prepare
    from tests.test_reviews_journey import baseline
    from reviews_submission import TRUSTPILOT_URL,MARKER
    flow=prepare(baseline())
    step=flow['emails'][2]
    doc=step['document']
    doc['content'].update(cta_url=TRUSTPILOT_URL,cta_label='Write a review',
                          subject='25% OFF! Show us your cave and unlock savings')
    url=step['review_request']['base_url']+'/reviews/request/'+MARKER
    html=f'<a href="{url}"><img src="https://cdn.shopify.com/glass-25.jpg" alt="The Garden’s Crown. Approved photo or video gets 25% off."></a>'
    doc['custom_html']=html
    doc['middle_sections']=[dict(id=str(uuid.uuid4()),html=html,type='html',visible=True,css_version=1,html_number=1)]
    return flow


def render_invitation(flow):
    from crm_automation_publication import prepare
    from crm_automation_runtime import render
    from reviews_submission import prepare_email
    from tests.test_reviews_journey import line
    step=flow['emails'][2]
    original=deepcopy(step)
    customer={'id':'gid://shopify/Customer/42','firstName':'Test'}
    order={'id':'gid://shopify/Order/45','customer':customer,'displayFulfillmentStatus':'FULFILLED',
           'lineItems':{'nodes':[line(1,30),line(2,20)],'pageInfo':{}}}
    shop=Mock()
    shop.order.return_value=order
    store=Mock()
    store.render_settings.return_value=CFG
    store.match_product.return_value={'title':'Fixture'}
    row={'id':str(uuid.uuid4()),'shopify_customer_id':customer['id']}
    enrollment={**row,'trigger_shopify_id':order['id']}
    base=step['review_request']['base_url']
    with patch('crm_automation_readiness.require_ready'),patch('crm_automation_capabilities.require'),patch.dict(os.environ,{**LIVE,'REVIEWS_PUBLIC_BASE_URL':base},clear=True):
        _,bundles,_=prepare(store,uuid.uuid4(),flow,9,'Post Checkout',LIVE,step_id=step['step_id'])
        content=prepare_email(bundles[0][2],row,enrollment,shop,store)
        message=render(content,row,TEST_UNSUBSCRIBE_URL,{'_customer':customer,'_order':order})
    assert original==step
    assert 'trustpilot.com' not in str(message).lower() and 'SC_REVIEW_' not in str(message)
    link=content['document']['content']['cta_url']
    assert re.fullmatch(re.escape(base)+'/reviews/request/[a-f0-9]{64}',link)
    assert 'href="'+link+'"' in message['html']
    assert link in message['text']
    assert '25%' in message['subject'] and 'glass-25.jpg' in message['html']
    assert 'recovery_discount' not in content['document']
    assert store.q.call_args.args[1][1:4]==(order['id'],customer['id'],'gid://shopify/Product/2')


def test_day_19_native_invitation():
    render_invitation(banner_flow())


def test_native_banner_comparison_tracks_visible_edits_not_legacy_cta():
    from crm_automation_publish_state import effective
    from reviews_submission import review_destination
    draft=banner_flow()
    saved=deepcopy(draft)
    step=saved['emails'][2]
    doc=step['document']
    doc['content']['cta_url']=review_destination(doc,step['review_request'])
    assert effective(draft)==effective(saved)
    doc['middle_sections'][0]['html']=doc['middle_sections'][0]['html'].replace('25%','20%')
    assert effective(draft)!=effective(saved)


def test_mixed_visible_destinations_are_rejected():
    from reviews_submission import review_destination,TRUSTPILOT_URL
    step=banner_flow()['emails'][2]
    step['document']['middle_sections'][0]['html']+=f'<a href="{TRUSTPILOT_URL}">Review</a>'
    with pytest.raises(ValueError):review_destination(step['document'],step['review_request'])
