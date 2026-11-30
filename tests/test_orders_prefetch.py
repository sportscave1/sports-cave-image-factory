import json
import pytest
import orders_prefetch as prefetch
import prodigi_preparation as prep
from test_auto_editions_jobs import database
from test_prodigi_preparation import store


@pytest.mark.parametrize('case',['ready','active','too_large','submitted'])
def test_prefetch_warms_only_one_bounded_waiting_original_without_supplier_actions(store,monkeypatch,case):
    calls=[]
    value=dict(status='Awaiting browser upload',browser_requested=True,snapshot={'output':{'sha256':'a'*64,'bytes':100}})
    if case=='active':value['browser']={'started':False}
    if case=='too_large':value['snapshot']['output']['bytes']=129*1024*1024
    if case=='submitted':value['submission']={'confirmed':True}
    with store() as c,c.cursor() as q:q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare:1',json.dumps(value)))
    monkeypatch.setattr('prodigi_artwork.fetch',lambda value,folder:calls.append(value['output']['sha256']))
    assert prefetch.run() is (case=='ready')
    assert calls==(['a'*64] if case=='ready' else [])


def test_browser_handoff_issues_capability_without_reading_and_hashing_the_large_original(monkeypatch):
    monkeypatch.setattr('prodigi_artwork.fetch',lambda *_:pytest.fail('The poll must not download an original'))
    monkeypatch.setattr('prodigi_artwork.issue',lambda _: 'https://fixture.invalid/capability')
    assert prep.browser_artwork_link({'output':{'bytes':50000000}})==('https://fixture.invalid/capability',None)
