"""Offline gallery paging checks using the real Streamlit widgets and synthetic sources."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

import design_review_page as gallery
from product_upload_dropbox import REVIEW


def design(i):
    name = f'Design {i}.psd'
    entry = {'.tag': 'file', 'id': f'id:item{i}', 'rev': 'R1', 'name': name,
             'path_display': f'{REVIEW}/{name}'}
    files = gallery._Files((dict(id=f'id:meta{i}', rev='R1', size=10),), False)
    return entry, files, '', i == 16


@pytest.fixture
def paged(monkeypatch):
    items = [design(i) for i in range(17)]
    folder = Mock(return_value=(items, datetime.now(timezone.utc)))
    details = Mock(side_effect=lambda actor, entry, files: (
        dict(design_name=entry['name'], sport='Cricket' if entry['id']=='id:item16' else 'Golf'), ''))
    def resolve(actor, item):
        entry, files, _, editing = item
        return entry, *details(actor, entry, files.sidecars), editing
    resolver = Mock(side_effect=resolve)
    rows = Mock(return_value={})
    warm = Mock()
    monkeypatch.setattr(gallery, '_folder', folder)
    monkeypatch.setattr(gallery, '_resolve', resolver)
    monkeypatch.setattr(gallery, '_details', details)
    monkeypatch.setattr(gallery, '_prefetch', warm)
    monkeypatch.setattr(gallery, 'Intakes', lambda _: SimpleNamespace(read_review_gallery=rows))
    monkeypatch.setattr('os_accounts.can_delete_files', lambda _: True)
    monkeypatch.setattr('os_accounts.can_access_page', lambda *_: True)
    ui = AppTest.from_string("""
import design_review_page as gallery
gallery._gallery(None, {'id': 'test-reviewer'})
""").run()
    assert not ui.exception
    return SimpleNamespace(**locals())


def test_only_visible_records_are_resolved_and_queried(paged):
    ui = paged.ui
    assert len(ui.checkbox) == 8 and paged.resolver.call_count == 8
    assert len(paged.rows.call_args.args[1]) == 8
    paged.warm.assert_called_once_with('test-reviewer', paged.items[8:16])
    assert ui.button(key='review-prev-top').disabled
    ui.button(key='review-next-top').click().run()
    assert not ui.exception and len(ui.checkbox) == 8
    assert [v['id'] for v in paged.rows.call_args.args[1].values()] == [f'id:item{i}' for i in range(8,16)]
    ui.button(key='review-next-bottom').click().run()
    assert not ui.exception and len(ui.checkbox) == 1
    assert ui.button(key='review-next-top').disabled
    assert paged.resolver.call_count == 17
    ui.button(key='review-prev-top').click().run()
    assert paged.resolver.call_count == 17
    paged.folder.return_value = (paged.items[:5], datetime.now(timezone.utc))
    next(b for b in ui.button if b.label == 'Refresh').click().run()
    assert not ui.exception and len(ui.checkbox) == 5
    assert ui.session_state['_review_page'] == 0


def test_cross_page_selection_rechecks_and_queues_exact_revisions(paged, monkeypatch):
    ui = paged.ui
    queued = Mock(return_value=([(paged.items[i][0], 'job') for i in (0,8)], []))
    monkeypatch.setattr(gallery, '_enqueue_selected', queued)
    ui.checkbox[0].check().run()
    assert paged.rows.call_count == 1 and paged.folder.call_count == 1
    ui.button(key='review-next-top').click().run()
    ui.checkbox[0].check().run()
    ui.button(key='review-prev-top').click().run()
    assert ui.checkbox[0].value and '2 selected' in [c.value for c in ui.caption]
    ui.button(key='design-review-enqueue').click().run()
    assert not ui.exception and not ui.checkbox[0].value
    assert [entry['id'] for entry, _ in queued.call_args.args[1]] == ['id:item0', 'id:item8']
    assert not ui.session_state['_review_selected']


def test_refresh_drops_changed_off_page_revision(paged):
    ui = paged.ui
    ui.checkbox[0].check().run()
    ui.button(key='review-next-top').click().run()
    changed = design(0)
    changed[0]['rev'] = 'R2'
    paged.folder.return_value = ([changed, *paged.items[1:]], datetime.now(timezone.utc))
    next(b for b in ui.button if b.label == 'Refresh').click().run()
    assert not ui.exception and ui.button(key='design-review-enqueue').disabled
    assert not ui.session_state['_review_selected']


def test_filter_reaches_last_page_and_only_repairs_visible_items(paged):
    ui = paged.ui
    ui.button(key='review-next-top').click().run()
    paged.resolver.reset_mock()
    ui.selectbox[0].select('Cricket').run()
    assert not ui.exception and len(ui.checkbox) == 1
    assert ui.session_state['_review_page'] == 0
    paged.resolver.assert_called_once_with('test-reviewer', paged.items[16])
    assert len(paged.rows.call_args.args[1]) == 1


def test_prefetch_is_read_only_and_bounded(monkeypatch):
    details = Mock(return_value=({}, ''))
    monkeypatch.setattr(gallery, '_details', details)
    monkeypatch.setattr(gallery, '_resolve', Mock(side_effect=AssertionError('unexpected repair')))
    submitted = Mock()
    monkeypatch.setattr(gallery, '_PREFETCH', SimpleNamespace(submit=submitted))
    gallery._prefetch('actor', [design(1), design(2)])
    gallery._prefetch('actor', [design(3)])
    submitted.assert_called_once()
    submitted.call_args.args[0]()
    assert [c.args[1]['id'] for c in details.call_args_list] == ['id:item1', 'id:item2']


def test_warmup_is_optional_nonblocking_and_reuses_validated_context(monkeypatch):
    from threading import Event
    import files_upload_api as files
    import product_upload_services as services
    import dropbox_integration as dbx

    started, release = Event(), Event()
    def auth():
        started.set()
        assert release.wait(3)
        return {'access_token': 'fixture'}
    connect = Mock(side_effect=auth)
    monkeypatch.setattr(files, '_DROPBOX_CONTEXT', {})
    monkeypatch.setattr(dbx, 'resolve_server_auth', connect)
    monkeypatch.setattr(dbx, 'find_team_folder', lambda _: '/fixture')
    monkeypatch.setenv('PRODUCT_UPLOAD_AUTOMATIC_ENABLED', 'false')
    services.warm_review_connection()
    connect.assert_not_called()
    monkeypatch.setenv('PRODUCT_UPLOAD_AUTOMATIC_ENABLED', 'true')
    try:
        services.warm_review_connection()
        assert started.wait(1)
        assert not files._DROPBOX_CONTEXT
    finally:
        release.set()
    assert services.Dropbox().context['root_path'] == '/fixture'
    connect.assert_called_once_with()


def test_warmup_failure_is_nonfatal_and_redacted(monkeypatch, caplog):
    import product_upload_services as services
    monkeypatch.setenv('PRODUCT_UPLOAD_AUTOMATIC_ENABLED', 'true')
    monkeypatch.setattr(services, 'Dropbox', Mock(side_effect=RuntimeError('sensitive-fixture')))
    monkeypatch.setattr('threading.Thread', lambda **kw: SimpleNamespace(start=kw['target']))
    services.warm_review_connection()
    assert 'warmup failed: RuntimeError' in caplog.text and 'sensitive-fixture' not in caplog.text
