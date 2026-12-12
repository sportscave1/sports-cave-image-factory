"""Offline lost-response and slow-planning regressions for all Orders handoffs."""
from copy import deepcopy
from datetime import timedelta
from threading import Event, Thread
import time

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

import orders_handoff_delivery as delivery
import orders_execution as execution
import prodigi_preparation as prep
import prodigi_preparation_api as api
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_product_browser import blank, saved
from test_prodigi_browser import handoff, offline
from test_prodigi_upload_recovery import waiting, write, KEY as ARTWORK_KEY
import prodigi_product_browser as product
from test_orders_api_artwork import ready as api_ready

TOKEN = 't' * 43


def test_every_inline_handoff_capability_is_preserved_by_durable_delivery():
    import inspect,re
    required=set(re.findall(r"['\"](x-sports-cave-orders-[a-z-]+)['\"]",inspect.getsource(api._ready_handoff_inline)))
    assert required<=set(delivery.HEADERS)


def test_api_original_fallback_reaches_single_save_through_real_durable_delivery(api_ready,monkeypatch):
    import prodigi_api_artwork as artwork
    import prodigi_browser as browser
    import orders_api_artwork as worker
    _,supplier=api_ready;supplier.mode='live'
    supplier.data.update(status='on_hold',allowedActions=['update','resume'])
    def rejected(*_):
        supplier.writes.append('rejected_patch');raise artwork.ItemUpdateRejected('Rejected')
    supplier.attach=rejected
    assert worker.tick()
    saved=prep.read(1);snap=saved['snapshot']
    monkeypatch.setattr(browser,'context',lambda _:(supplier,lambda _:deepcopy(snap),lambda _:('https://fixture.invalid/source','a'*32),False))
    monkeypatch.setattr(api,'desktop',lambda *a,**k:{'id':'fixture'})
    tasks=[];monkeypatch.setattr(delivery,'launch',lambda *args:tasks.append(args))
    headers={'x-sports-cave-orders-version':'1.7.82','x-sports-cave-orders-lease':'1',
        'x-sports-cave-orders-browser':'1','x-sports-cave-orders-products':'1',
        'x-sports-cave-orders-retained-original':'1','x-sports-cave-orders-api-original-fallback':'1','x-sports-cave-orders-artwork-hold':'1'}
    assert delivery.poll(TOKEN,headers) is None
    delivery.prepare(*tasks[-1])
    plan=delivery.poll(TOKEN,headers)
    assert plan['hold_required'] and delivery.poll(TOKEN,{k:v for k,v in headers.items() if not k.endswith('artwork-hold')}) is None
    assert plan['api_original_fallback'] and plan['library_asset_id']==saved['api_artwork']['asset_id']
    legacy={k:v for k,v in headers.items() if k!='x-sports-cave-orders-api-original-fallback'}
    assert delivery.poll(TOKEN,legacy) is None
    assert delivery.poll(TOKEN,headers)==plan
    assert execution.acknowledge(dict(key=plan['key'],kind='artwork',token=plan['token'],action='accept',
        worker_id='00000000-0000-4000-8000-000000000001',version='1.7.82',stage='received'))['status']=='accepted'
    assert browser.permit(plan['key'],plan['token'],plan['sha256'],plan['library_asset_id'],held_order=plan['order_id'])=={'permitted':True}
    with pytest.raises(ValueError):browser.permit(plan['key'],plan['token'],plan['sha256'],plan['library_asset_id'])
    assert supplier.writes==['ingest','rejected_patch'] and not prep.read(1).get('submission')
def test_api_quality_capability_survives_the_real_durable_qa_outbox(store,monkeypatch):
    from test_prodigi_api_quality import approved_api
    import prodigi_browser as browser
    value,snap,provider,_=approved_api()
    monkeypatch.setattr(prep,'connect',store)
    monkeypatch.setattr(browser,'context',lambda _:(provider,lambda _:deepcopy(snap),None,False))
    monkeypatch.setattr(api,'desktop',lambda *a,**k:{'id':'fixture'})
    with store() as conn,conn.cursor() as q:prep.save(q,value)
    tasks=[];monkeypatch.setattr(delivery,'launch',lambda *args:tasks.append(args))
    headers={'x-sports-cave-orders-version':'1.7.78','x-sports-cave-orders-lease':'1',
        'x-sports-cave-orders-qa':'1','x-sports-cave-orders-products':'1','x-sports-cave-orders-api-quality':'1'}
    assert delivery.poll(TOKEN,headers) is None
    delivery.prepare(*tasks[-1])
    plan=delivery.poll(TOKEN,headers)
    assert plan['kind']=='qa' and plan['api_quality_verified'] is True
    legacy={k:v for k,v in headers.items() if k!='x-sports-cave-orders-api-quality'}
    assert delivery.poll(TOKEN,legacy) is None


HEADERS = {'x-sports-cave-orders-version': '1.7.70', 'x-sports-cave-orders-lease': '1',
           'x-sports-cave-orders-products': '1'}


@pytest.mark.parametrize('supported', [False, True])
def test_original_retention_is_enforced_through_real_durable_artwork_delivery(waiting, monkeypatch, supported):
    import prodigi_browser as browser
    from test_prodigi_original_retention import asset, ASSET
    db, provider, old, _ = waiting
    saved = prep.read(1); saved.pop('browser'); saved['status'] = browser.WAITING; write(db, saved)
    tasks = []
    monkeypatch.setattr(api, 'desktop', lambda *a, **k: {'id':'fixture'})
    monkeypatch.setattr(delivery, 'launch', lambda *args: tasks.append(args))
    headers = {**HEADERS, 'x-sports-cave-orders-version':'1.7.75', 'x-sports-cave-orders-browser':'1'}
    if supported: headers['x-sports-cave-orders-retained-original'] = '1'
    assert delivery.poll(TOKEN, headers) is None
    delivery.prepare(*tasks[-1])
    assert state()['state'] == 'ready'
    plan = delivery.poll(TOKEN, headers)
    receipt = prep.read(1)['browser']
    assert bool(plan.get('retain_original')) is supported
    assert bool(receipt.get('retained_original_required')) is supported
    assert delivery.poll(TOKEN, headers) == plan and plan['sha256'] == old['sha256']
    if supported:
        legacy = {k:v for k,v in headers.items() if k != 'x-sports-cave-orders-retained-original'}
        assert delivery.poll(TOKEN, legacy) is None and state()['plan'] == plan
        assert execution.acknowledge(dict(key=plan['key'], kind='artwork', token=plan['token'], action='accept',
            worker_id='00000000-0000-4000-8000-000000000001', version='1.7.75', stage='received'))['status']=='accepted'
        with pytest.raises(ValueError, match='not retained'):
            browser.permit(plan['key'], plan['token'], plan['sha256'])
        assert prep.read(1)['browser']['started'] is False
        provider.asset = lambda _: asset(saved['snapshot'], plan['filename'])
        monkeypatch.setattr(browser, 'verify_file', lambda *_: True)
        assert browser.permit(plan['key'], plan['token'], plan['sha256'], asset_id=ASSET) == {'permitted':True}
        assert prep.read(1)['browser']['retained_asset_id'] == ASSET
    assert not provider.writes


@pytest.mark.parametrize('supported',[False,True])
def test_preserving_editor_capability_reaches_real_recovery_through_durable_queue(waiting,monkeypatch,supported):
    import prodigi_browser as browser
    import prodigi_upload_recovery as recovery
    store,provider,old,_=waiting;value=prep.read(1)
    value['browser'].update(last_stage='page',client_error=recovery.PAGE_EDITOR_ERROR)
    write(store,value)
    assert recovery.recover({'id':'owner'},preserve_editor_supported=True)==1
    tasks=[]
    monkeypatch.setattr(api,'desktop',lambda *a,**k:{'id':'fixture'})
    monkeypatch.setattr(delivery,'launch',lambda *args:tasks.append(args))
    headers={**HEADERS,'x-sports-cave-orders-version':'1.7.73',
        'x-sports-cave-orders-browser':'1','x-sports-cave-orders-upload-recovery':'1'}
    if supported:headers['x-sports-cave-orders-preserve-editor']='1'
    assert delivery.poll(TOKEN,headers) is None
    delivery.prepare(*tasks[-1])
    if not supported:
        assert state()['state']=='idle' and not prep.read(1).get('browser')
        assert not provider.writes
        return
    assert state()['state']=='ready'
    plan=delivery.poll(TOKEN,headers)
    assert plan['preserve_existing_editor'] is True and plan['fresh_empty_item'] is True
    assert plan['item_id']==old['item_id'] and plan['sha256']==old['sha256']
    assert delivery.poll(TOKEN,headers)==plan # Lost HTTP response retains this exact claim.
    legacy={k:v for k,v in headers.items() if k!='x-sports-cave-orders-preserve-editor'}
    assert delivery.poll(TOKEN,legacy) is None and state()['plan']==plan
    with pytest.raises(PermissionError):browser.permit(ARTWORK_KEY,plan['token'],plan['sha256'])
    assert execution.acknowledge(dict(key=plan['key'],kind='artwork',token=plan['token'],action='accept',
        worker_id='00000000-0000-4000-8000-000000000001',version='1.7.73',stage='received'))['status']=='accepted'
    assert browser.permit(ARTWORK_KEY,plan['token'],plan['sha256'])=={'permitted':True}
    with pytest.raises(ValueError):browser.permit(ARTWORK_KEY,plan['token'],plan['sha256'])
    assert not provider.writes


def test_general_delivery_plans_qa_once_without_a_nested_delivery_lease(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    import prodigi_dashboard_qa as qa
    import orders_qa_delivery as qa_delivery
    plan = {'kind': 'qa', 'key': 'prodigi_prepare:1'}
    seen = []
    def claim(**options):
        seen.append(options)
        return plan
    monkeypatch.setattr(qa, 'claim', claim)
    monkeypatch.setattr(qa_delivery, 'poll', lambda *_: pytest.fail('The general outbox must not nest another delivery lease'))
    request = SimpleNamespace(headers={**HEADERS, 'authorization': 'Bearer ' + TOKEN,
        'x-sports-cave-orders-qa': '1', 'x-sports-cave-orders-tax': '1',
        'x-sports-cave-orders-qa-batch': '1', 'x-sports-cave-orders-sequential': '1',
        'x-sports-cave-orders-item-qa': '1'})
    assert asyncio.run(api._ready_handoff_inline(request, False)) == plan
    assert seen == [dict(tax_supported=True, exact_item_supported=True, batch_supported=True,
                         sequential_supported=True, item_qa_supported=True, lease_supported=True)]


def test_leased_qa_http_poll_still_uses_the_general_durable_delivery(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    plan = {'kind': 'qa', 'key': 'prodigi_prepare:1'}
    seen = []
    def poll(token, headers):
        seen.append((token, headers))
        return plan
    monkeypatch.setattr(delivery, 'poll', poll)
    monkeypatch.setattr(api, '_ready_handoff_inline', lambda *_: pytest.fail('Slow QA planning reached the HTTP poll'))
    headers = {**HEADERS, 'authorization': 'Bearer ' + TOKEN, 'x-sports-cave-orders-qa': '1'}
    assert asyncio.run(api.ready_handoff(SimpleNamespace(headers=headers), False)) == plan
    assert seen == [(TOKEN, headers)]


@pytest.fixture
def queued(blank, monkeypatch):
    tasks = []
    monkeypatch.setattr(api, 'desktop', lambda *a, **k: {'id': 'fixture'})
    monkeypatch.setattr(delivery, 'launch', lambda *args: tasks.append(args))

    async def claim(request, merge):
        return product.claim(lease_supported=True)

    monkeypatch.setattr(api, '_ready_handoff_inline', claim)
    return blank, tasks


def state():
    with prep.connect() as c, c.cursor() as q:
        return delivery.read(q)


def ready(queued):
    assert delivery.poll(TOKEN, HEADERS) is None
    delivery.prepare(*queued[1][-1])
    assert state()['state'] == 'ready'
    return delivery.poll(TOKEN, HEADERS)


def test_response_loss_redelivers_the_exact_product_claim_without_select_or_save(queued):
    plan = ready(queued)
    for _ in range(4):
        assert delivery.poll(TOKEN, HEADERS) == plan
    assert len(queued[1]) == 1
    assert saved()['product_browser']['started'] is False and not queued[0].writes
    with pytest.raises(PermissionError):
        product.permit(plan['key'], plan['token'], plan['sha256'])
    assert execution.acknowledge(dict(key=plan['key'], kind='product', token=plan['token'],
        action='accept', worker_id='00000000-0000-4000-8000-000000000001',
        version='1.7.70', stage='received'))['status'] == 'accepted'
    assert delivery.poll(TOKEN, HEADERS) is None
    assert 'plan' not in state()
    assert product.permit(plan['key'], plan['token'], plan['sha256']) == {'permitted': True}
    with pytest.raises(ValueError):
        product.permit(plan['key'], plan['token'], plan['sha256'])


@pytest.mark.parametrize('change', ['reset', 'submitted', 'signin', 'hidden', 'consumed', 'order', 'item', 'expired'])
def test_retired_changed_or_consumed_handoff_is_never_redelivered(queued, change):
    ready(queued)
    with prep.connect() as c, c.cursor() as q:
        value = saved()
        if change == 'reset':
            value.pop('product_browser'); value['status'] = 'Queued'
        elif change == 'submitted': value['submission'] = {'confirmed': True}
        elif change == 'signin': value['signin_wait'] = {'state': 'waiting'}
        elif change == 'hidden': value['hidden'] = True
        elif change == 'consumed': value['product_browser']['started'] = True
        elif change == 'order': value['order_id'] = 'another'
        elif change == 'item': value['item_id'] = 'another'
        elif change == 'expired':
            value['product_browser']['claimed_at'] = (delivery.stamp() - timedelta(seconds=81)).isoformat()
        prep.save(q, value)
    assert delivery.poll(TOKEN, HEADERS) is None
    assert 'plan' not in state() and not queued[0].writes


@pytest.mark.parametrize('change', ['credential', 'capability'])
def test_different_desktop_scope_cannot_read_or_discard_a_live_handoff(queued, change):
    plan = ready(queued)
    headers = deepcopy(HEADERS)
    token = TOKEN
    if change == 'credential': token = 'x' * 43
    else: headers['x-sports-cave-orders-reset'] = '1'
    assert delivery.poll(token, headers) is None
    assert delivery.poll(TOKEN, HEADERS) == plan and len(queued[1]) == 1
    assert TOKEN not in str(state())


def test_replaced_planning_owner_cannot_publish_a_late_claim(queued):
    delivery.poll(TOKEN, HEADERS)
    first = queued[1][-1]
    with prep.connect() as c, c.cursor() as q:
        value = delivery.read(q)
        value['lease_until'] = (delivery.stamp() - timedelta(seconds=1)).isoformat()
        delivery.save(q, value)
    delivery.poll(TOKEN, HEADERS)
    second = queued[1][-1]
    delivery.prepare(*first)
    assert state()['owner'] == second[0]['owner']
    assert not saved().get('product_browser')
    delivery.prepare(*second)
    assert delivery.poll(TOKEN, HEADERS)['kind'] == 'product'


def test_revoked_pairing_cannot_create_a_claim_or_log_credentials(queued, monkeypatch, caplog):
    delivery.poll(TOKEN, HEADERS)
    monkeypatch.setattr(api, 'desktop', lambda *a, **k: (_ for _ in ()).throw(PermissionError('private-data')))
    delivery.prepare(*queued[1][-1])
    assert state()['error_type'] == 'PermissionError' and state()['state'] == 'idle'
    assert not saved().get('product_browser')
    assert 'private-data' not in caplog.text and TOKEN not in caplog.text


def test_changed_source_still_stops_the_original_permit_after_durable_delivery(queued, monkeypatch):
    from test_prodigi_preparation import snapshot
    import prodigi_browser as browser
    plan = ready(queued)
    execution.acknowledge(dict(key=plan['key'], kind='product', token=plan['token'], action='accept',
        worker_id='00000000-0000-4000-8000-000000000001', version='1.7.70', stage='received'))
    changed = snapshot(); changed['number'] += 1
    monkeypatch.setattr(browser, 'context', lambda _: (queued[0], lambda _: changed, None, False))
    with pytest.raises(ValueError): product.permit(plan['key'], plan['token'], plan['sha256'])
    assert saved()['product_browser']['started'] is False and not queued[0].writes


@pytest.mark.parametrize('kind', ['artwork', 'certificate', 'merge-add', 'merge-hold', 'split'])
def test_existing_write_receipt_fences_redelivery_for_every_other_handoff(store, kind):
    claim = 'c' * 43
    receipt = dict(token_hash=prep.digest(claim), started=False, claimed_at=prep.now())
    if kind in ('merge-add', 'merge-hold', 'split'):
        raw = 'prodigi_merge:' + 'f' * 32
        holding = kind == 'merge-hold'
        field = 'hold' if holding else 'add'
        value = dict(phase='Holding duplicate' if holding else 'Separating numbered copies' if kind == 'split' else 'Adding',
                     kind='unit-split' if kind == 'split' else 'consolidation',
                     order_id='99', target_order_id='99', source_order_id='99', **{field: receipt})
        plan = dict(kind='merge-hold' if holding else 'merge-add',
                    key=('mergehold:' if holding else 'merge:') + raw, token=claim, order_id='99')
    else:
        raw = 'prodigi_prepare:1'
        field = 'document_browser' if kind == 'certificate' else 'browser'
        value = dict(allocation_id=1, order_id='99', item_id='88',
                     status='Certificate browser uploading' if kind == 'certificate' else 'Browser uploading',
                     **{field: receipt})
        plan = dict(key=('document:' if kind == 'certificate' else '') + raw,
                    token=claim, order_id='99', item_id='88')
        if kind == 'certificate': plan['kind'] = kind
    with store() as c, c.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)', (raw, __import__('json').dumps(value)))
        assert delivery.usable(q, plan)
        value[field]['started'] = True
        q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s', (__import__('json').dumps(value), raw))
        assert not delivery.usable(q, plan)


def test_http_poll_finishes_before_slow_product_planning_and_recovers_its_result(queued, monkeypatch):
    entered, released, finished = Event(), Event(), Event()
    original = api._ready_handoff_inline

    async def slow(*args):
        entered.set(); assert released.wait(5)
        return await original(*args)

    def launch(*args):
        def run():
            try: delivery.prepare(*args)
            finally: finished.set()
        Thread(target=run, daemon=True).start()

    monkeypatch.setattr(delivery, 'launch', launch)
    monkeypatch.setattr(api, '_ready_handoff_inline', slow)
    for name in ('orders_automatic.kick', 'prodigi_submission.kick', 'prodigi_status_sync.kick', 'orders_runtime.record_poll'):
        monkeypatch.setattr(name, lambda *a, **k: None)
    monkeypatch.setattr(api, '_record_runtime_version', lambda *_: None)
    monkeypatch.setattr(api, '_kick_durable_recovery', lambda *a: None)
    client = TestClient(Starlette(routes=[Route('/tick', api.tick, methods=['POST'])]))
    try:
        started = time.monotonic()
        response = client.post('/tick', content='{}', headers={'Authorization': 'Bearer ' + TOKEN, **HEADERS})
        elapsed = time.monotonic() - started
        assert response.status_code == 200 and response.json()['browser'] is None
        assert elapsed < 1 and entered.wait(1) and not finished.is_set()
        assert client.post('/tick', content='{}', headers={'Authorization': 'Bearer ' + TOKEN, **HEADERS}).json()['browser'] is None
    finally:
        released.set(); assert finished.wait(5)
    plan = delivery.poll(TOKEN, HEADERS)
    assert plan and plan['kind'] == 'product' and not queued[0].writes
    print('HANDOFF_BENCH poll_ms=' + str(round(elapsed * 1000, 2)))
