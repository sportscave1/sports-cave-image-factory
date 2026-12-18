"""Unattended destination recovery with synthetic folders and no provider writes."""
import ast
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

import product_upload_sport as selector


def folders(*sports):
    return {sport: dict(id='id:'+str(i), name=sport+' Wall Art', sport=sport)
            for i, sport in enumerate(sports)}


@pytest.mark.parametrize('sport', ['IndyCar', 'Rally', 'Road Racing', 'Motocross'])
def test_missing_discipline_uses_verified_motorsport_folder(sport):
    options = folders('Formula One', 'Motorsport', 'Ice Hockey')
    assert selector.suggested_category(options, sport) == options['Motorsport']['id']


def test_exact_discipline_wins_and_siblings_ambiguity_or_unrelated_sports_never_fallback():
    options = folders('Motorsport', 'IndyCar')
    assert selector.suggested_category(options, 'IndyCar') == options['IndyCar']['id']
    assert selector.suggested_category(folders('Formula One', 'MotoGP'), 'IndyCar') is None
    assert selector.suggested_category(options, 'Swimming') is None
    assert selector.suggested_category(options, '') is None
    options['duplicate'] = dict(options['IndyCar'], id='id:duplicate')
    assert selector.suggested_category(options, 'IndyCar') is None


def test_actual_indycar_selector_recovers_without_overriding_manual_choice(monkeypatch):
    root = '/Fixture'
    options = [dict(**{'.tag':'folder'}, id='id:'+name, name=name+' Wall Art',
                    path_display=root+'/04_OUTPUT/product-images/'+name+' Wall Art')
               for name in ('Motorsport', 'Formula One', 'Ice Hockey')]
    api = SimpleNamespace(normalize_dropbox_path=lambda path:path,
        path_is_within_root=lambda path, base:path.startswith(base+'/'),
        list_folder_page=lambda *a, **k:dict(entries=options, has_more=False),
        get_metadata_if_exists=lambda token, key:next((f for f in options if f['id']==key), None))
    app = SimpleNamespace(dropbox_integration=api,
        os_accounts=SimpleNamespace(can_access_page=lambda *a:True),
        _files_access_token=lambda:'fixture', _files_team_root=lambda token:root)
    monkeypatch.setattr(selector, '_recovery_fixture', app, raising=False)
    ui = AppTest.from_string("""
import product_upload_sport as selector
selector.render_selector(selector._recovery_fixture, 'fixture', {'id':'fixture'}, suggested_sport='IndyCar')
""").run()
    assert not ui.exception and not ui.error
    assert ui.selectbox[0].value == 'id:Motorsport'
    assert ui.session_state['product-upload-category-fixture-resolved']['path'].endswith('/Motorsport Wall Art')
    ui.selectbox[0].select('id:Ice Hockey').run()
    assert ui.selectbox[0].value == 'id:Ice Hockey'
    assert not ui.exception and not ui.error


def function(name, scope):
    tree = ast.parse((Path(__file__).parents[1]/'product_upload_mockups_ui.py').read_text(encoding='utf-8'))
    fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
    fn.decorator_list = []
    exec(compile(ast.Module(body=[fn], type_ignores=[]), 'upload-ui', 'exec'), scope)
    return scope[name]


def test_missing_destination_releases_only_unstarted_staff_job_with_actionable_reason(monkeypatch):
    import product_upload_jobs as jobs
    import product_upload_staff_queue as queue
    monkeypatch.setattr(jobs.JOBS, 'snapshot', lambda *a:None)
    monkeypatch.setattr(selector, 'render_selector', lambda *a, **k:None)
    advance = Mock()
    monkeypatch.setattr(queue, 'advance', advance)
    st = SimpleNamespace(session_state={'_product_upload_active':'intake'}, subheader=Mock(),
        container=lambda **k:nullcontext(), text_input=lambda *a, **k:k['value'], error=Mock())
    app = SimpleNamespace(_mockups_result=lambda:None)
    row = dict(id='intake', data=dict(name='Original.psd', smart_upload=True, metadata={'sport':'Swimming'}))
    function('render_design', dict(st=st, Path=Path))(app, row, {'id':'actor'}, staff_job='dispatch')
    assert advance.call_args.args[:3] == ('dispatch', 'actor', 7)
    assert advance.call_args.kwargs == {'allowed':[1]}
    assert 'Swimming' in advance.call_args.args[3] and 'restart' in advance.call_args.args[3]
    st.error.assert_called_once()
    assert row['data']['metadata']['sport'] == 'Swimming'


def test_verified_progress_is_reported_without_manufacturing_a_heartbeat(monkeypatch):
    import product_upload_jobs as jobs
    import product_upload_staff_queue as queue
    advance = Mock()
    monkeypatch.setattr(queue, 'advance', advance)
    monkeypatch.setattr(jobs.JOBS, 'snapshot', lambda key, actor, op:
        dict(state='Running', stage='Generating mockups', completed=2, total=5) if op=='generate' else None)
    progress = function('desktop_progress', dict(st=SimpleNamespace(session_state={})))
    progress('dispatch', 'intake', 'actor')
    assert advance.call_args.args == ('dispatch', 'actor', 2, 'Generating mockups · 2 of 5')
    assert advance.call_args.kwargs == {'allowed':[1, 2, 3]}
    progress('dispatch', 'intake', 'actor')
    assert advance.call_count == 1
    progress('next-dispatch', 'intake', 'actor')
    assert advance.call_count == 2
