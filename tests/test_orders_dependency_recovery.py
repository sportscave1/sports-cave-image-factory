from copy import deepcopy
import pytest
import prodigi_preparation as prep
from orders_dependency_recovery import unchanged_source_candidate,SOURCE_MESSAGE


def fixture():
    fresh={'allocation_id':1,'identity':{'number':8},'recipient':{'address':{'line2':'Synthetic company'}},'output':{'sha256':'a'*64}}
    value={'snapshot':deepcopy(fresh),'fingerprint':prep.digest(fresh),'status':'Needs review',
        'last_failure':{'stage':'supplier_match','message':SOURCE_MESSAGE}}
    return value,fresh


def test_restored_complete_source_can_resume():
    value,fresh=fixture();assert unchanged_source_candidate(value,fresh)


@pytest.mark.parametrize('field',['browser','product_browser','write_intent','document_write_intent','submission','hidden','reset_authorisation'])
def test_effects_or_existing_authority_never_resumes(field):
    value,fresh=fixture();value[field]={'started':False};assert not unchanged_source_candidate(value,fresh)


def test_real_address_artwork_and_edition_changes_remain_stopped():
    value,fresh=fixture()
    for change in ({'recipient':{'address':{'line2':None}}},{'output':{'sha256':'b'*64}},{'identity':{'number':9}}):
        assert not unchanged_source_candidate(value,{**fresh,**change})


def test_legacy_sizes_use_only_registered_reference_dimensions():
    import ast,re
    from pathlib import Path
    tree=ast.parse(Path('os_pages.py').read_text(encoding='utf-8'))
    selected=[]
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(getattr(t,'id','')=='PRODIGI_REFERENCE_MAPPINGS' for t in node.targets):selected.append(node)
        if isinstance(node,ast.FunctionDef) and node.name in ('_prodigi_clean','_prodigi_normalise_variant','_prodigi_size_from_variant'):selected.append(node)
    ns={'re':re};exec(compile(ast.Module(body=selected,type_ignores=[]),'reference-test','exec'),ns)
    size=ns['_prodigi_size_from_variant']
    assert size('Unframed / 62 \u00d7 87 cm')=='XL'
    assert size('Black / 30 \u00d7 45 cm')=='M'
    assert size('Black / 30 \u00d7 42 cm')==''
    assert size('Black / 162 \u00d7 87 cm')==''


from test_prodigi_preparation import store,value,Provider,snapshot
from test_auto_editions_jobs import database


def test_resume_requires_fresh_supplier_and_original_edition(store,monkeypatch):
    import orders_dependency_recovery as recovery
    import prodigi_browser as browser
    record=value();record.update(status='Needs review',last_failure={'stage':'supplier_match','message':SOURCE_MESSAGE})
    provider=Provider()
    monkeypatch.setattr(browser,'context',lambda key:(provider,lambda aid:snapshot(),None,False))
    with store() as c,c.cursor() as q:prep.save(q,record)
    assert recovery.resume_source('prodigi_prepare:1')
    saved=prep.read(1)
    assert saved['status']=='Queued' and saved['snapshot']==record['snapshot']
    assert saved['history'][-1]['previous_failure']==record['last_failure']
    assert not provider.writes and not saved.get('browser')


def test_failed_dependency_check_rotates_without_clearing_failure(store,monkeypatch):
    import orders_dependency_recovery as recovery
    import prodigi_browser as browser
    record=value();record.update(status='Needs review',last_failure={'stage':'supplier_match','message':SOURCE_MESSAGE})
    def unavailable(aid):raise ValueError('Synthetic source temporarily unavailable')
    monkeypatch.setattr(browser,'context',lambda key:(Provider(),unavailable,None,False))
    with store() as c,c.cursor() as q:prep.save(q,record)
    assert not recovery.resume_source('prodigi_prepare:1')
    saved=prep.read(1)
    assert saved['dependency_checked_at'] and saved['last_failure']==record['last_failure']
    assert saved['status']=='Needs review'
