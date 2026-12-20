"""Offline delayed-import recovery. No channel or supplier traffic."""
from copy import deepcopy
import json

import pytest
import orders_channel_sync as sync
import prodigi_preparation as prep
from test_orders_api_intake import fresh, imported, store, database, OWNER


def miss(fresh, count=4):
    _, supplier, connect, _ = fresh
    supplier.find = lambda _: []
    prep.request(OWNER, 1)
    for i in range(count):
        due(connect)
        saved = prep.tick(queued_only=True)
        assert saved['preflight_retry']['empty_checks'] == i+1
        if i < 3:
            assert not sync.claim()
    return saved


def due(connect):
    with connect() as conn, conn.cursor() as q:
        q.execute("""UPDATE app_settings SET value=value#-'{preflight_retry,retry_at}'
            WHERE key='prodigi_prepare:1'""")


def test_one_native_refresh_then_delayed_blank_import(fresh):
    _, supplier, connect, _ = fresh
    original = supplier.find
    miss(fresh)
    ticket = sync.claim()
    assert set(ticket)=={'nonce','expires'} and not sync.claim()
    assert prep.read(1)['channel_refresh']=='dispatched'
    due(connect)
    assert prep.tick(queued_only=True)['status']=='Queued'
    assert not sync.claim()
    supplier.find = original
    supplier.data['items'][0].update(sku='',assets=[])
    due(connect)
    result = prep.tick(queued_only=True)
    assert result['status']=='Awaiting product selection' and 'preflight_retry' not in result
    assert result['order_id']=='99' and result['item_id']=='88'
    assert not supplier.writes and not sync.claim()


@pytest.mark.parametrize('block',['matched','intent','paused','changed','sibling','expired','cooldown','spent','hold'])
def test_changed_or_spent_dispatch_cannot_refresh(fresh,block):
    _,supplier,connect,_ = fresh
    saved = miss(fresh)
    with connect() as conn, conn.cursor() as q:
        def put(key, data):
            q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(key,json.dumps(data)))
        if block=='paused': put('recovery_fix:enabled',False)
        elif block=='hold': put('inbox_companion_order:123',dict(blocking=True))
        elif block=='sibling': put('prodigi_prepare:2',dict(saved,submission={'phase':'posting'}))
        elif block=='expired':
            q.execute("UPDATE app_settings SET updated_at=now()-interval '2 minutes' WHERE key=%s",(sync.PENDING,))
        elif block=='cooldown': put(sync.GLOBAL,{})
        elif block=='spent': put(sync.PREFIX+'123',{})
        else:
            saved.update({'matched':dict(order_id='88'),'intent':dict(write_intent=True),
                'changed':dict(fingerprint='changed')}[block])
            prep.save(q,saved)
    assert not sync.claim() and not supplier.writes


def test_ambiguous_late_order_never_triggers_replay(fresh):
    _,supplier,connect,_=fresh
    miss(fresh)
    one=deepcopy(supplier.data)
    supplier.find=lambda _:[one,dict(one,id='100')]
    due(connect)
    assert prep.tick(queued_only=True)['status']=='Needs review'
    assert not sync.claim() and not supplier.writes


def test_paired_poll_advertises_refresh_only_to_idle_supported_client(fresh,monkeypatch):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    import prodigi_preparation_api as api
    miss(fresh)
    monkeypatch.setattr(api,'desktop',lambda _:OWNER)
    for name in ('orders_automatic.kick','prodigi_submission.kick','prodigi_status_sync.kick',
                 'orders_runtime.record_poll','orders_runtime.record_version','prodigi_preparation_api._kick_durable_recovery'):
        monkeypatch.setattr(name,lambda *_:None)
    handoff={}
    async def ready(*args):
        return handoff.get('plan')
    monkeypatch.setattr(api,'ready_handoff',ready)
    client=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])]))
    headers={'Authorization':'Bearer '+'x'*43,'X-Sports-Cave-Orders-Version':'1.7.122',
             'X-Sports-Cave-Orders-Lease':'1'}
    def poll():
        response=client.post('/tick',content='{}',headers=headers)
        assert response.status_code==200
        return response.json()
    assert 'channel_refresh' not in poll()
    headers['X-Sports-Cave-Orders-Channel-Sync']='1'
    headers['X-Sports-Cave-Orders-Signin-Waiting']='1'
    assert 'channel_refresh' not in poll()
    del headers['X-Sports-Cave-Orders-Signin-Waiting']
    handoff['plan']={'kind':'product'}
    assert 'channel_refresh' not in poll()
    handoff.clear()
    assert set(poll()['channel_refresh'])=={'nonce','expires'}
    assert 'channel_refresh' not in poll()


def test_outage_resets_empty_search_counter(fresh):
    from prodigi_client import ReadUnavailable
    _,supplier,connect,_=fresh
    miss(fresh,3)
    def outage(_):
        raise ReadUnavailable('Unavailable')
    supplier.find=outage
    due(connect)
    assert prep.tick(queued_only=True)['preflight_retry']['empty_checks']==0
    supplier.find=lambda _:[]
    due(connect)
    assert prep.tick(queued_only=True)['preflight_retry']['empty_checks']==1
    assert not sync.claim() and not supplier.writes
