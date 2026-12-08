"""Remounted upload components retain only the exact account-owned selection."""
import sys
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import product_upload_mockups_ui as ui


@pytest.mark.parametrize('active,available', [(None, False), ('selected-upload', True), ('selected-upload', False)])
def test_navigation_rehydrates_exact_selection_without_latest_upload_fallback(monkeypatch, tmp_path, active, available):
    for name in ('mockups_page.css', 'product_upload_page.css'):
        (tmp_path/name).write_text('')
    state={'_product_upload_visit': 'existing-visit'}
    if active:
        state['_product_upload_active']=active
    st=SimpleNamespace(session_state=state, query_params={}, html=Mock(), error=Mock())
    monkeypatch.setattr(ui, 'st', st)
    row={'id': active, 'mode': 'DRAFT', 'data': {}} if available else None
    read=Mock(return_value=row)
    store=Mock(return_value=SimpleNamespace(read=read))
    monkeypatch.setitem(sys.modules, 'product_upload_api', SimpleNamespace(connect=object()))
    monkeypatch.setitem(sys.modules, 'product_upload_intake', SimpleNamespace(Intakes=store))
    component=Mock(return_value=None)
    app=SimpleNamespace(BASE_DIR=tmp_path, current_os_user=lambda:{'id':'fixture-account'},
        get_components_module=lambda:SimpleNamespace(declare_component=Mock(return_value=component)))
    ui.render_page(app)
    args=component.call_args.kwargs
    if available:
        assert (args['id'],args['mode'])==('selected-upload','DRAFT')
    else:
        assert 'id' not in args
    assert state.get('_product_upload_active')==active
    assert all(call.args==(active,'fixture-account') for call in read.call_args_list)
    if not active:
        read.assert_not_called()


@pytest.mark.parametrize('navigation', ['set_current_page', 'get_current_page'])
def test_navigation_keeps_prepared_workflow_and_generated_result(navigation):
    source=(Path(__file__).resolve().parents[1]/'app.py').read_text(encoding='utf-8')
    function=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name==navigation)
    prepared={'_product_upload_active':'selected-upload','_product_upload_visit':'same-visit',
              '_product_upload_event':'last-event','_product_upload_manual':False,
              '_product_upload_mockups_result':{'artifact':'preserved'},
              'product-upload-category-selected-upload-id':'football'}
    state={**prepared,'current':'Task Recorder'}
    namespace=dict(st=SimpleNamespace(session_state=state),normalise_app_page=lambda value:value,
        page_query_param_value=lambda:'product_uploads',page_from_query_params=lambda:'Product Uploads',
        page_query_value=lambda value:'product_uploads',_begin_navigation_transition=Mock(),
        _store_current_page=lambda route,**kw:state.update(current=route),sync_current_page_to_query_params=Mock(),
        CURRENT_PAGE_STATE_KEY='current',CURRENT_PAGE_QUERY_STATE_KEY='last-query',
        LEGACY_PAGE_STATE_KEY='legacy',NAVIGATION_CLIENT_ROUTE_STATE_KEY='client',
        NAVIGATION_HISTORY_ROUTE_STATE_KEY='history',
        navigation_runtime=SimpleNamespace(resolve_route=lambda **kw:('Product Uploads','history')),
        os_accounts=SimpleNamespace(crm_navigation=SimpleNamespace(navigation_allowed=lambda *a,**kw:True)))
    exec(compile(ast.Module(body=[function],type_ignores=[]),'app.py','exec'),namespace)
    result=namespace[navigation](*(['Product Uploads'] if navigation=='set_current_page' else []))
    assert result=='Product Uploads'
    assert all(state[key]==value for key,value in prepared.items())

@pytest.mark.parametrize('initial_event', [None, {'id':None,'nonce':'startup'}, {'id':'other-upload','nonce':'stale'}])
@pytest.mark.parametrize('persistent_url', [False, True])
def test_recovery_waits_for_exact_component_acknowledgement(monkeypatch,tmp_path,initial_event,persistent_url):
    key='a4564de4-8da7-49a8-abcf-f191bb82c748'
    for name in ('mockups_page.css','product_upload_page.css'):
        (tmp_path/name).write_text('')
    state={'_product_upload_visit':'visit'}
    query={'upload':key}
    if persistent_url:query['sync_map']='1'
    st=SimpleNamespace(session_state=state,query_params=query,html=Mock(),error=Mock())
    monkeypatch.setattr(ui,'st',st)
    row={'id':key,'mode':'DRAFT','data':{}}
    read=Mock(return_value=row)
    monkeypatch.setitem(sys.modules,'product_upload_api',SimpleNamespace(connect=object()))
    monkeypatch.setitem(sys.modules,'product_upload_intake',SimpleNamespace(Intakes=lambda _:SimpleNamespace(read=read)))
    cleanup=Mock()
    monkeypatch.setitem(sys.modules,'product_upload_sport',SimpleNamespace(clear_selection=cleanup))
    monkeypatch.setitem(sys.modules,'product_upload_gallery',SimpleNamespace(revoke=cleanup))
    monkeypatch.setitem(sys.modules,'product_upload_jobs',SimpleNamespace(JOBS=SimpleNamespace(cancel=cleanup)))
    monkeypatch.setitem(sys.modules,'product_upload_mockups',SimpleNamespace(release_transient=cleanup))
    component=Mock(return_value=initial_event)
    app=SimpleNamespace(BASE_DIR=tmp_path,current_os_user=lambda:{'id':'owner'},
        get_components_module=lambda:SimpleNamespace(declare_component=lambda *a,**kw:component))
    for _ in range(2):
        ui.render_page(app)
        assert query['upload']==key
        assert '_product_upload_resume_seen' not in state
        assert '_product_upload_active' not in state
        assert component.call_args.kwargs['id']==key
    cleanup.assert_not_called()
    assert read.call_args_list==[call(key,'owner')]*2
    component.return_value={'id':key,'nonce':'ack','mode':'DRAFT'}
    ui.render_page(app)
    assert state['_product_upload_active']==key
    assert state['_product_upload_resume_seen']==key
    assert ('upload' in query)==persistent_url


@pytest.mark.parametrize('requested', ['not-a-uuid','a4564de4-8da7-49a8-abcf-f191bb82c748'])
def test_unavailable_recovery_never_falls_back_to_another_preparation(monkeypatch,tmp_path,requested):
    for name in ('mockups_page.css','product_upload_page.css'):
        (tmp_path/name).write_text('')
    state={'_product_upload_visit':'visit','_product_upload_active':'other-upload'}
    st=SimpleNamespace(session_state=state,query_params={'upload':requested},html=Mock(),error=Mock())
    monkeypatch.setattr(ui,'st',st)
    read=Mock(return_value=None)
    monkeypatch.setitem(sys.modules,'product_upload_api',SimpleNamespace(connect=object()))
    monkeypatch.setitem(sys.modules,'product_upload_intake',SimpleNamespace(Intakes=lambda _:SimpleNamespace(read=read)))
    component=Mock()
    app=SimpleNamespace(BASE_DIR=tmp_path,current_os_user=lambda:{'id':'owner'},
        get_components_module=lambda:SimpleNamespace(declare_component=lambda *a,**kw:component))
    ui.render_page(app)
    component.assert_not_called()
    st.error.assert_called_once()
    assert state['_product_upload_active']=='other-upload'
    assert '_product_upload_resume_seen' not in state
    assert all(c.args[0]!='other-upload' for c in read.call_args_list)
