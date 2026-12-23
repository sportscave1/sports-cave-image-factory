"""Synthetic drafts and mocked editor actions only. No transport or live I/O."""
from copy import deepcopy
from datetime import timedelta
import json
import os
from unittest.mock import Mock, patch
import uuid

import pytest

from crm_automation_definition import draft_email, new_flow, validate
from crm_automation_ui import add_email_controls
from crm_collector_images import ACCOUNT
from crm_flow_builder import edit_sequence
from crm_lifecycle_definition import expanded_flow
from crm_lifecycle_policy import preview
from reviews_submission import TRUSTPILOT_URL, MARKER
from scripts.post_checkout_media import prepare, DAY
from scripts.prepare_native_review_emails import prepare as native
from tests.test_crm_lifecycle_expansion import AT, CUSTOMER, order
from tests.test_reviews_journey import baseline


def checkout():
    flow = native(baseline())
    doc = flow['emails'][1]['document']
    doc['content'].update(cta_url=TRUSTPILOT_URL, cta_label='Write a review',
                          subject='How was your Sports Cave experience?')
    doc['custom_html'] = f'<a href="{TRUSTPILOT_URL}">Write a review</a>'
    doc['middle_sections'][0]['html'] = doc['custom_html']
    return flow


@pytest.mark.parametrize('trigger', ['welcome', 'win_back', 'post_purchase'])
@pytest.mark.parametrize('action', ['duplicate', 'add_copy', 'blank'])
def test_editor_actions_save_only_the_fresh_draft(trigger, action):
    flow = checkout() if trigger == 'post_purchase' else expanded_flow(trigger)
    index = 1 if action == 'duplicate' else len(flow['emails']) - 1
    source = flow['emails'][index]
    store = Mock(step_id=flow['emails'][1]['step_id'])
    row = dict(name='Current', config=dict(draft=flow, published_flow=deepcopy(flow),
                                          published_version=11, revision=12))
    original = deepcopy(row)
    store.flow.return_value = row
    store.save_flow.side_effect = lambda user, identity, name, draft, revision: {'config': {'draft': validate(draft, draft=True)}}
    editor = {'id':'flow', 'name':'Old'}
    with patch('crm_automation_ui.st') as ui, patch('crm_automation_ui.changed'), \
            patch('crm_campaign_recovery.flush_current', return_value=True) as flush:
        ui.session_state = {'automation_editor':editor}
        ui.button.return_value = action == 'duplicate'
        add, blank = Mock(), Mock()
        add.button.return_value = action == 'add_copy'
        blank.button.return_value = action == 'blank'
        ui.columns.return_value = add, blank
        add_email_controls(store, {}, editor, 'key')
        flush.assert_called_once_with(force=True)
        store.save_flow.assert_called_once()
        _, _, name, draft, revision = store.save_flow.call_args.args
        assert (name, revision) == ('Current', 12)
        added = draft['emails'].pop(index + 1)
        assert draft == flow and row == original
        assert added['step_id'] == ui.session_state['automation_step']
        assert added['step_id'] not in {s['step_id'] for s in flow['emails']}
        for field in ('anchor','requires_fulfilment','delay_seconds'):
            assert added.get(field) == source.get(field)
        assert 'review_request' not in added
        if action == 'blank' or source.get('review_request'):
            assert not added['document']['content']['subject']
            assert TRUSTPILOT_URL not in json.dumps(added)
        else:
            assert added['document'] == source['document']
            assert added['document']['content'] is not source['document']['content']
            assert added.get('enabled') == source.get('enabled')
        store.request_publish.assert_not_called()
        store.enqueue.assert_not_called()


def test_empty_and_non_lifecycle_defaults():
    for kind, anchor in [('welcome','subscription'), ('win_back','last_purchase'), ('post_purchase','payment')]:
        flow = expanded_flow(kind)
        flow['emails'] = []
        flow['emails'].append(draft_email(flow))
        assert validate(flow,draft=True)['emails'][0]['anchor'] == anchor
    for kind in ('abandoned','fulfilled','welcome','post_purchase','win_back'):
        flow = new_flow(kind)
        added = draft_email(flow, duplicate=True)
        assert added['delay_seconds'] == DAY
        assert not {'anchor','requires_fulfilment','pos_delay_seconds'} & added.keys()


def test_native_slot_or_html_invitation_never_cloned():
    flow = native(baseline())
    for index in range(1,4):
        original = flow['emails'][index]
        result = edit_sequence(flow,original['step_id'],'duplicate')
        added = result['emails'][index+1]
        assert added['pos_delay_seconds'] == (7 + 5 * (index-1)) * DAY
        assert added['requires_fulfilment'] and added['anchor'] == 'fulfilment'
        assert 'review_request' not in added and MARKER not in json.dumps(added)
        assert 'SC_REVIEW_' not in json.dumps(added)
        assert result['emails'][:index+1] + result['emails'][index+2:] == flow['emails']
    last = flow['emails'][-1]
    last['document']['custom_html'] = f'<a href="{TRUSTPILOT_URL}">Review</a>'
    assert TRUSTPILOT_URL not in json.dumps(draft_email(flow,duplicate=True))


def test_media_timing_and_safety():
    before = checkout()
    flow = prepare(before)
    assert flow['emails'][:2]+flow['emails'][3:] == before['emails']
    with pytest.raises(ValueError):prepare(flow)
    media = flow['emails'][2]
    assert 'review_request' not in media
    assert draft_email(flow, source=media, duplicate=True)['pos_delay_seconds'] == 9*DAY
    for source, offsets in [('web',[14,16,19,24]),('pos',[7,9,12,17])]:
        facts = order(3,sourceName=source,fulfilled_at=AT,review_products=['p'])
        stages = preview(flow,CUSTOMER,[facts],AT)['stages'][1:5]
        assert [s['due_at'] for s in stages] == [AT+timedelta(days=d) for d in offsets]
        assert [s['state'] for s in stages] == ['DRAFT','DRAFT','DISABLED','DISABLED']
        for customer, evidence, suppressed in [
            (CUSTOMER, {**facts,'fulfilled_at':None,'delivered_at':AT},False),
            (CUSTOMER, facts, True), ({'id':'unknown'}, facts,False),
            (CUSTOMER, {**facts,'cancelledAt':AT},False)]:
            stage = preview(flow,customer,[evidence],AT,suppressed=suppressed)['stages'][2]
            assert stage['state'] == 'HELD'
    for invalid in [dict(anchor='payment'),dict(requires_fulfilment=False),
                    dict(pos_delay_seconds=True),dict(pos_delay_seconds=-1),
                    dict(review_request=flow['emails'][1]['review_request'])]:
        broken = deepcopy(flow)
        broken['emails'][2].update(invalid)
        with pytest.raises(ValueError):validate(broken,draft=True)


def test_render_media_without_review_tokens_or_invitation():
    from crm_automation_publication import prepare as render_snapshot, approved
    from crm_automation_runtime import render
    from tests.test_crm_send_flow import CFG,LIVE,TEST_UNSUBSCRIBE_URL
    flow = approved(prepare(checkout()))
    store = Mock()
    store.render_settings.return_value = CFG
    with patch('crm_automation_readiness.require_ready'), patch('crm_automation_capabilities.require'), \
            patch.dict(os.environ,LIVE,clear=True), patch('reviews_submission.issue') as issue:
        _, bundles, _ = render_snapshot(store, uuid.uuid4(), flow, 12, 'Fixture', LIVE,
                                        step_id=flow['emails'][2]['step_id'])
        content = bundles[0][2]
        assert 'review_request' not in content
        message = render(content, {'id':str(uuid.uuid4()),'shopify_customer_id':CUSTOMER['id']},
                         TEST_UNSUBSCRIBE_URL, {'_customer':CUSTOMER,'_order':order()})
        for part in ('html','text'):
            assert ACCOUNT in message[part] and '30%' in message[part]
            assert 'trustpilot.com' not in message[part] and '/reviews/request/' not in message[part]
            assert 'SC_REVIEW_' not in message[part]
        issue.assert_not_called()


def test_reward_gates_and_terms_without_issuing():
    from reviews_reward_delivery import delivery_configured, discount_input
    from reviews_rewards import eligibility
    from tests.test_crm_send_flow import LIVE
    assert not delivery_configured({})
    assert not delivery_configured({'REVIEW_REWARDS_DELIVERY_ENABLED':'true'})
    assert delivery_configured({**LIVE,'REVIEW_REWARDS_DELIVERY_ENABLED':'true'})
    settings = dict(rewards_enabled=True,image_percent=30,video_percent=30)
    review = dict(source='sports_cave',status='PUBLISHED',verified_purchase=True,order_id='o',customer_id='c')
    for kind in ('image','video'):
        media = dict(kind=kind,consent=True,approved=True,status='COPIED')
        for rating in (1,5):
            assert eligibility(dict(review,rating=rating),[media],settings)['percent'] == 30
        for change in [dict(approved=False),dict(consent=False),dict(status='QUEUED')]:
            assert eligibility(review,[{**media,**change}],settings) is None
        assert eligibility(dict(review,source='trustpilot'),[media],settings) is None
    discount = discount_input(dict(customer_id='c',percent=30,code='fixture'),AT)
    assert discount['usageLimit'] == 1 and discount['appliesOncePerCustomer']
    assert discount['endsAt'] == (AT+timedelta(days=30)).isoformat()
    assert not any(discount['combinesWith'].values())
