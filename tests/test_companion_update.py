"""Synthetic version, idle gate and paired transport tests. Never open a browser."""
import json
import time
from types import SimpleNamespace

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

import companion_update as updates
import orders_runtime
import prodigi_preparation_api as api
import recovery_companion as server
import recovery_signals
from scripts.studio import recovery_fix as controller
from test_auto_editions_jobs import database
from test_prodigi_preparation import store


def test_paired_runtime_must_acknowledge_new_manifest_after_idle(store,monkeypatch):
    import product_upload_staff_queue as pairing
    import os_accounts
    token='x'*43
    with store() as c,c.cursor() as q:
        q.execute('CREATE TABLE product_upload_desktop(singleton boolean,token_hash text,actor_id text)')
        q.execute("INSERT INTO product_upload_desktop VALUES(true,%s,'fixture')",(pairing.digest(token),))
    monkeypatch.setattr(os_accounts,'DEFAULT_STORE',SimpleNamespace(get_user=lambda key:{'id':key}))
    monkeypatch.setattr(os_accounts,'can_access_page',lambda *_:True)
    for path in ['orders_automatic.kick','prodigi_submission.kick','prodigi_status_sync.kick',
                 'orders_runtime.record_poll','prodigi_preparation_api._kick_durable_recovery']:
        monkeypatch.setattr(path,lambda *_:None)
    async def nothing(*args):return None
    monkeypatch.setattr(api,'ready_handoff',nothing)
    feeds={k:dict(jobs=[],enabled=True,online=True) for k in recovery_signals.LANES}
    monkeypatch.setattr(server,'snapshot',lambda *_:feeds)
    orders=dict(waiting=True,jobs=[])
    monkeypatch.setattr('orders_companion_header.snapshot',lambda *_:orders)
    client=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])]))
    def poll(build):
        response=client.post('/tick',content='{}',headers={'Authorization':'Bearer '+token,
            'X-Sports-Cave-Orders-Version':build.split('+')[0],'X-Sports-Cave-Orders-Lease':'1',
            'X-Sports-Cave-Companion-Build':build})
        assert response.status_code==200
        return response.json()
    old='1.7.123'
    new=old+'+sc.'+'b'*32
    def check(i):
        return server.tick(store,dict(edge_target=new),i,int(time.time()))['edge_update']
    assert 'companion_update' not in poll(old)
    assert check(1)['status']=='Waiting for idle'
    assert 'companion_update' not in poll(old)
    orders.update(waiting=False)
    assert check(2)['status']=='Waiting for idle'
    assert poll(old)['companion_update']['target']==new
    assert 'companion_update' not in poll(new)
    assert check(3)['status']=='Verified'
    assert 'companion_update' not in poll(old)
    with store() as c,c.cursor() as q:
        q.execute("SELECT count(*) AS n FROM app_settings WHERE key LIKE 'prodigi_prepare:%'")
        assert q.fetchone()['n']==0


def test_stale_or_legacy_heartbeat_cannot_verify():
    target='1.7.123'
    state={}
    def status(**kw):
        return updates.status(state,target,kw,300)['status']
    assert status(version=target,build=target,seen=50)=='Waiting for heartbeat'
    assert status(version=target,build=target,seen=299)!='Verified'
    assert status(version='1.7.122',seen=300)=='First reload required'
    assert status(version=target,build=target,seen=300)=='Verified'
    assert not updates.valid('1.7.123+sc.remote')
    assert not updates.valid('1.7.123\n')


@pytest.mark.parametrize('ack',[True,False])
def test_manifest_last_and_same_version_patch_needs_exact_receipt(tmp_path,monkeypatch,ack):
    edge=tmp_path/'split'
    edge.mkdir()
    monkeypatch.setattr(controller,'EDGE',edge)
    monkeypatch.setattr(controller.time,'sleep',lambda _:None)
    manifest=edge/'manifest.json'
    old='1.7.123'
    manifest.write_text(json.dumps(dict(name='Sports Cave Companion',version=old,
        background=dict(service_worker='split-background.js'))))
    (edge/'split-background.js').write_text("importScripts('companion-update.js');")
    (edge/'companion-update.js').write_text('// fixture')
    script=edge/'group-design-queue.js'
    script.write_bytes(b'old')
    observations=[]
    def poll(check,edge_target):
        assert check=='fixture'
        assert controller.edge_build()==edge_target
        if edge_target!=old:assert script.read_bytes()==b'new'
        observations.append(edge_target)
        running=edge_target if ack and len(observations)>=3 else old
        return dict(revision='live',allowed=True,idle=True,edge_update=dict(
            target=edge_target,running=running,status='Verified',seen=300))
    monkeypatch.setattr(controller,'poll',poll)
    def install():
        return controller.install_and_verify(tmp_path,[(script,b'old',b'new')],tmp_path,
            'fixture','live','live',lambda gate:gate['idle'])
    if ack:
        assert install()=='live'
        assert json.loads((tmp_path/'edge.json').read_text())['build']==observations[-1]
    else:
        with pytest.raises(ValueError,match='No replay'):install()
        assert not (tmp_path/'edge.json').exists()
    assert len(set(observations))==2 and observations[1].startswith(old+'+sc.')
    assert (tmp_path/script.name).read_bytes()==b'old'
