from unittest.mock import Mock
from types import SimpleNamespace
import product_upload_edition_navigation as navigation


def test_existing_picker_selects_id_and_reports_missing_without_attachment(monkeypatch):
    import edition_ops as ops
    row={'shopify_product_gid':'gid://shopify/Product/123','product_title':'Tempted','handle':'tempted'}
    state={}
    def picker(label,options,**kwargs):
        assert label=='Find product'
        return state.get(kwargs['key'], options[0])
    st=SimpleNamespace(session_state=state,query_params={'edition_product':'123','edition_search':'wrong title'},selectbox=picker,info=Mock())
    monkeypatch.setattr(ops,'st',st)
    visible,selected=ops._editor_visible_rows([row])
    assert visible==[row] and selected==ops._stable_row_key(row)
    st.info.assert_not_called()
    st.query_params={'edition_handle':'tempted'}
    similar={'shopify_product_gid':'gid://shopify/Product/777','product_title':'Tempted','handle':'tempted-v2'}
    assert ops._editor_visible_rows([similar, row]) == ([row], selected)
    st.query_params={'edition_product':'456','edition_search':'Tempted'}
    ops._editor_visible_rows([row])
    assert 'pending / not found' in st.info.call_args.args[0]
    assert navigation.selection([row], '456', 'Tempted')==[]


def test_title_hint_is_only_used_without_stable_id():
    rows=[{'product_title':'Tempted — Conquering Everest','shopify_product_gid':'123'}]
    assert navigation.selection(rows,title='Conquering Everest')==rows
    assert navigation.selection(rows,'456','Conquering Everest')==[]


def test_upload_handoff_finds_exact_product_missing_from_cached_catalogue(monkeypatch):
    import edition_ops as ops

    existing = {'shopify_product_gid': 'gid://shopify/Product/456', 'product_title': 'Same title'}
    uploaded = {'id': 100, 'shopify_product_id': '123', 'product_title': 'Same title', 'shopify_handle': 'new-art'}
    collections = (ops.ROWS_KEY, ops.ORIGINAL_ROWS_KEY, ops.EDITOR_ROWS_KEY)
    state = {key: [existing.copy()] for key in collections}
    params = {'edition_upload': '1', 'edition_product': 'gid://shopify/Product/123', 'edition_search': 'Same title'}
    st = SimpleNamespace(session_state=state, query_params=params, info=Mock())
    monkeypatch.setattr(ops, 'st', st)
    backend = SimpleNamespace(list_edition_products_read_only=Mock(return_value=[uploaded]))

    ops._load_missing_upload_product(backend)
    ops._load_missing_upload_product(backend)
    backend.list_edition_products_read_only.assert_called_once_with(product_ids=[params['edition_product']], limit=2)
    visible, selected = ops._editor_visible_rows(state[ops.ROWS_KEY])
    assert selected == 'edition_product:100'
    assert [row['shopify_product_gid'] for row in visible] == ['123']
    for key in collections:
        assert state[key] == [existing, visible[0]]
    st.info.assert_not_called()
