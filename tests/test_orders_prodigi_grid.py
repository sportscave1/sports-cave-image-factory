from copy import deepcopy
import pytest
import orders_prodigi_grid as grid


def test_passed_item_waiting_for_siblings_is_not_a_failed_product():
    saved={'status':'Waiting for order','checks':{'image_quality':True,'final_check':False},
        'message':'Item QA passed. Waiting for other items.'}
    for summary in (False,True):
        view=grid.review(saved,{'edition_order_id':'1'},'',summary=summary)
        assert view['status']=='Waiting for order' and not view['has_error'] and not view['can_restart']
    state=grid.action_state(saved)
    assert state['label']=='Waiting for other items' and state['tone']=='pending'


def test_framed_certificate_is_clickable_before_supplier_completion():
    aid='4755579388464993'
    raw=dict(edition_order_id=aid, source_kind='framed_certificate',prodigi='Pending')
    rows=grid.payload_rows([raw],[raw],{aid:dict(status='Queued')},allowed=False)
    row=rows[0]
    assert row['certificate_complete'] is True
    assert row['certificate'].endswith('/api/orders/certificate?allocation_id='+aid)
    assert row['cells']['prodigi']=='Pending'
    assert row['review']['status']=='Queued'
    ordinary=grid.payload_rows([dict(edition_order_id='1',prodigi='Pending')],[{}],{},allowed=False)[0]
    assert not ordinary.get('certificate_complete')


def test_certificate_complete_and_live_production_are_independent(screen):
    _,_,view,_=screen
    saved={'status':'Complete','certificate_url':'https://cdn.shopify.com/cert.pdf',
           'submission':{'supplier_status':'in_production','checked_at':'2026-11-22T05:00:00Z'}}
    grid.render([{'edition_order_id':1,'prodigi':'Complete'}],[{'prodigi':'Complete'}],
                grid_key='selection',selected=[],actor={'id':'staff'},statuses={'1':saved})
    row=view['rows'][0]
    assert row['cells']['prodigi']=='Complete' and row['certificate'].endswith('allocation_id=1')
    assert row['review']['supplier_status']=='in_production' and view['active'] is True


def test_uncertain_submission_keeps_warning_but_never_offers_full_reset():
    saved=dict(status='Submission uncertain',submission={'intent_at':'recorded'})
    result=grid.review(saved,{'edition_order_id':1},'')
    assert result['submission_recorded'] is True
    assert result['can_restart'] is False and result['can_reset'] is False
    saved.pop('submission');saved['status']='Needs review'
    assert grid.review(saved,{'edition_order_id':1},'')['can_reset'] is True


@pytest.fixture
def screen(monkeypatch):
    from types import SimpleNamespace
    import streamlit.runtime.scriptrunner as runner
    import streamlit as st
    import streamlit.components.v1 as components
    import prodigi_preparation as queue
    import os_accounts
    state={};calls=[];view={};reply={}
    monkeypatch.setattr(runner,'get_script_run_ctx',lambda **_:SimpleNamespace(fragment_ids_this_run=['orders-fixture']))
    monkeypatch.setattr(st,'session_state',state)
    monkeypatch.setattr(st,'rerun',lambda **kw:calls.append(('rerun',kw)))
    monkeypatch.setattr(st,'toast',lambda *_:None)
    monkeypatch.setattr(st,'error',lambda *_:None)
    def component(**args):view.update(args);return reply.get('event')
    monkeypatch.setattr(components,'declare_component',lambda *a,**k:component)
    monkeypatch.setattr(queue,'enabled',lambda:True)
    monkeypatch.setattr(queue,'request',lambda user,aid:calls.append(('prepare',aid)))
    monkeypatch.setattr(os_accounts,'is_admin',lambda _:True)
    monkeypatch.setattr(os_accounts,'can_access_page',lambda *a:True)
    monkeypatch.setattr(grid,'batch_status',lambda _: {})
    return state,calls,view,reply


def test_send_uses_current_exact_unit_and_replay_is_ignored(screen):
    state,calls,view,reply=screen
    rows=[{'edition_order_id':2},{'edition_order_id':1}]
    reply['event']={'event':'nonce','type':'send','id':grid.row_identity(rows[1])}
    for _ in range(2):grid.render(rows,[{},{}],grid_key='selection',selected=[],actor={'id':'staff'})
    assert [c for c in calls if c[0]=='prepare']==[('prepare',1)]
    assert view['rows'][1]['state']['label']=='Send'


def test_stale_or_unlisted_unit_cannot_be_sent(screen):
    state,calls,view,reply=screen
    reply['event']={'event':'nonce','type':'send','id':'allocation:1'}
    grid.render([{'edition_order_id':2}],[{}],grid_key='selection',selected=[],actor={'id':'staff'})
    assert not calls


def test_selection_survives_reordering_by_stable_unit_identity(screen):
    state,calls,view,reply=screen
    state['orders-prodigi-review']='allocation:2'
    rows=[{'edition_order_id':2},{'edition_order_id':1}]
    reply['event']={'event':'nonce','type':'select','ids':['allocation:1']}
    grid.render(rows,[{},{}],grid_key='selection',selected=[],actor={'id':'staff'})
    assert state['orders-grid-selected-ids']==['allocation:1'] and state['selection']['selection']['rows']==[1]
    assert 'orders-prodigi-review' not in state
    assert grid.row_identity({'shopify_order_id':'a','shopify_line_item_id':'one'})!=grid.row_identity({'shopify_order_id':'a','shopify_line_item_id':'two'})


def test_no_supplier_io_or_writes_when_table_refreshes(screen):
    state,calls,view,reply=screen
    reply['event']={'event':'nonce','type':'refresh'}
    grid.render([{'edition_order_id':2}],[{'product':'Untrusted <script>text</script>'}],grid_key='selection',selected=[],actor={'id':'staff'})
    assert not [c for c in calls if c[0]=='prepare'] and view['rows'][0]['cells']['product']=='Untrusted <script>text</script>'


def test_complete_order_is_not_sendable_even_with_a_stale_send_event(screen,monkeypatch):
    state,calls,view,reply=screen
    row={'edition_order_id':2,'prodigi':'Complete'}
    monkeypatch.setattr(grid,'batch_status',lambda _: {'2':{'status':'Ready for manual payment','order_id':'existing'}})
    reply['event']={'event':'nonce','type':'send','id':grid.row_identity(row)}
    grid.render([row],[{'prodigi':'Complete','shipping':'Express','print_jpg':'/auto-editions/open#Open'}],grid_key='selection',selected=[],actor={'id':'staff'})
    item=view['rows'][0]
    assert item['state']['label']=='✓ Complete' and not item['state']['action'] and not item['state']['url']
    assert item['cells']['prodigi']=='Complete' and item['cells']['shipping']=='Express shipping'
    assert item['jpg_label']=='Open JPG' and not calls


def test_checkbox_selection_only_reruns_orders_fragment(screen):
    state,calls,view,reply=screen
    reply['event']={'event':'selection','type':'select','ids':['allocation:2']}
    grid.render([{'edition_order_id':2}],[{}],grid_key='selection',selected=[],actor={'id':'staff'})
    assert calls==[('rerun',{'scope':'fragment'})]


def test_selection_uses_snapshot_without_reloading_statuses(screen,monkeypatch):
    state,calls,view,reply=screen
    monkeypatch.setattr(grid,'batch_status',lambda _:pytest.fail('Checkbox must not read the database'))
    reply['event']={'event':'selection','type':'select','ids':['allocation:2']}
    grid.render([{'edition_order_id':2}],[{}],grid_key='selection',selected=[],actor={'id':'staff'},statuses={})
    assert calls==[('rerun',{'scope':'fragment'})]


def test_old_preflight_quality_block_offers_send_but_uploaded_qa_failure_does_not():
    saved={'status':'Needs QA','last_failure':{'stage':'preflight','error_type':'ArtworkQuality'}}
    assert grid.action_state(saved)['action']=='send'
    saved['browser']={'verified':True}
    assert grid.action_state(saved)['action']=='review'
    saved.pop('browser');saved['last_failure']['stage']='QA'
    assert grid.action_state(saved)['action']=='review'
