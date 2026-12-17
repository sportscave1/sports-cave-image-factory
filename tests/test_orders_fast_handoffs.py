"""Offline scheduling checks; these never contact a supplier or submit an order."""
import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient
import prodigi_preparation as prep
import prodigi_preparation_api as api
from prodigi_preparation_api import _prepare_waiting_orders as prepare_existing_queue


@pytest.fixture(autouse=True)
def no_background_provider_io(monkeypatch):
    monkeypatch.setattr(api,'_prepare_waiting_orders',lambda:None)
    monkeypatch.setattr('orders_runtime.record_poll',lambda *_:None)


def test_execution_capability_is_negotiated_for_each_supported_browser_stage(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    seen=[]
    for name in ('prodigi_browser.claim','prodigi_dashboard_qa.claim','prodigi_product_browser.claim'):
        monkeypatch.setattr(name,lambda **kw:seen.append(kw))
    request=SimpleNamespace(headers={'x-sports-cave-orders-lease':'1','x-sports-cave-orders-browser':'1',
        'x-sports-cave-orders-qa':'1','x-sports-cave-orders-products':'1','x-sports-cave-orders-preserve-editor':'1'})
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','true')
    assert asyncio.run(api.ready_handoff(request,False)) is None
    assert len(seen)==3 and all(v['lease_supported'] is True for v in seen)
    assert sum(v.get('preserve_editor_supported') is True for v in seen)==1


def test_continuous_ready_handoffs_admit_older_orders_only_after_response(monkeypatch):
    calls=[];sent=[]
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(api,'desktop',lambda _,**kw:None)
    monkeypatch.setattr('orders_automatic.kick',lambda:None)
    monkeypatch.setattr('prodigi_submission.kick',lambda:None)
    monkeypatch.setattr('prodigi_status_sync.kick',lambda:None)
    async def ready(*_):return {'key':'existing-ready-handoff'}
    monkeypatch.setattr(api,'ready_handoff',ready)
    def prepare():
        assert sent and sent[-1]['type']=='http.response.body'
        calls.append('queued-admission')
    monkeypatch.setattr(api,'_prepare_waiting_orders',prepare)
    app=Starlette(routes=[Route('/tick',api.tick,methods=['POST'])])
    async def observe(scope,receive,send):
        async def capture(message):sent.append(message);await send(message)
        await app(scope,receive,capture)
    client=TestClient(observe)
    for _ in range(3):
        response=client.post('/tick',content='{}',headers={'Authorization':'Bearer '+'x'*43})
        assert response.status_code==200 and response.json()['browser']['key']=='existing-ready-handoff'
    assert calls==['queued-admission']*3


def test_current_companion_receives_handoff_while_reconciliation_is_blocked(monkeypatch):
    from threading import Event
    entered,released,finished=Event(),Event(),Event()
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(api,'desktop',lambda _,**kw:{'id':'fixture'})
    for name in ['orders_automatic.kick','prodigi_submission.kick','prodigi_status_sync.kick']:
        monkeypatch.setattr(name,lambda:None)
    monkeypatch.setattr(api,'_record_runtime_version',lambda _:None)
    async def ready(*_):return {'key':'ready-fixture'}
    monkeypatch.setattr(api,'ready_handoff',ready)
    def blocked(*_):
        entered.set()
        try:assert released.wait(5)
        finally:finished.set()
    monkeypatch.setattr(api,'_recover_waiting_orders',blocked)
    try:
        response=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])])).post('/tick',content='{}',
            headers={'Authorization':'Bearer '+'x'*43,'X-Sports-Cave-Orders-Version':'1.7.67'})
        assert response.status_code==200 and response.json()['browser']=={'key':'ready-fixture'}
        assert entered.wait(1) and not finished.is_set()
        assert api._kick_recovery({'id':'fixture'},{},False) is False
    finally:
        released.set();assert finished.wait(2)


def test_current_idle_poll_never_issues_a_late_handoff_after_slow_preparation(monkeypatch):
    calls=[]
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(api,'desktop',lambda _,**kw:{'id':'fixture'})
    for name in ['orders_automatic.kick','prodigi_submission.kick','prodigi_status_sync.kick']:
        monkeypatch.setattr(name,lambda:None)
    monkeypatch.setattr(api,'_record_runtime_version',lambda _:None)
    async def ready(*_):
        calls.append('claim')
        return {'key':'prepared-fixture'} if 'prepare' in calls else None
    monkeypatch.setattr(api,'ready_handoff',ready)
    def kickoff(actor,capabilities,idle):
        calls.append('recover')
        assert capabilities.get('x-sports-cave-orders-preserve-editor')=='1'
        if idle:calls.append('prepare')
    monkeypatch.setattr(api,'_kick_recovery',kickoff)
    client=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])]))
    headers={'Authorization':'Bearer '+'x'*43,'X-Sports-Cave-Orders-Version':'1.7.67','X-Sports-Cave-Orders-Preserve-Editor':'1'}
    first=client.post('/tick',content='{}',headers=headers)
    assert first.status_code==200 and first.json()['browser'] is None
    assert calls==['claim','recover','prepare']
    second=client.post('/tick',content='{}',headers=headers)
    assert second.json()['browser']=={'key':'prepared-fixture'}
    assert calls==['claim','recover','prepare','claim','recover']


def test_background_reconciliation_failure_releases_its_single_flight_slot(monkeypatch,caplog):
    class InlineThread:
        def __init__(self,target,**_):self.target=target
        def start(self):self.target()
    monkeypatch.setattr(api,'Thread',InlineThread)
    def unavailable(*_):raise TimeoutError('private-provider-url')
    monkeypatch.setattr(api,'_recover_waiting_orders',unavailable)
    for _ in range(2):assert api._kick_recovery({'id':'fixture'},{},False) is True
    assert 'kind=TimeoutError' in caplog.text and 'private-provider-url' not in caplog.text

def test_unavailable_permit_logs_phase_and_error_type_without_private_values(monkeypatch,caplog):
    monkeypatch.setattr(api,'desktop',lambda _,**kw:None)
    def unavailable(*args):raise TimeoutError('private-provider-url-and-customer-data')
    monkeypatch.setattr('prodigi_product_browser.permit',unavailable)
    client=TestClient(Starlette(routes=[Route('/browser/permit',api.browser_action,methods=['POST'])]))
    response=client.post('/browser/permit',json=dict(key='product:prodigi_prepare:1',token='a'*43,sha256='b'*64),headers={'Authorization':'Bearer '+'x'*43})
    assert response.status_code==503
    assert 'stage=product.permit kind=TimeoutError' in caplog.text
    for secret in ['private-provider-url','customer-data','a'*43,'x'*43]:assert secret not in caplog.text


def test_critical_qa_auth_is_not_blocked_by_the_poll_auth_slot(monkeypatch):
    seen=[]
    def authenticate(token,*,slots):
        assert slots is not api._orders_auth_slots
        assert slots.acquire(blocking=False)
        slots.release();seen.append(token)
    monkeypatch.setattr(api,'desktop',authenticate)
    monkeypatch.setattr('prodigi_dashboard_qa.permit',lambda *a:{'permitted':True})
    client=TestClient(Starlette(routes=[Route('/qa/permit',api.dashboard_qa_action,methods=['POST'])]))
    assert api._orders_auth_slots.acquire(blocking=False)
    try:
        response=client.post('/qa/permit',json=dict(key='prodigi_prepare:1',token='a'*43,evidence={}),headers={'Authorization':'Bearer '+'x'*43})
        assert response.status_code==200 and response.json()['permitted'] and seen==['x'*43]
    finally:api._orders_auth_slots.release()

def test_product_finish_keeps_the_native_preselect_error(monkeypatch):
    calls=[]
    monkeypatch.setattr(api,'desktop',lambda _,**kw:None)
    monkeypatch.setattr('prodigi_product_browser.finish',lambda key,token,stage,**kw:(calls.append((stage,kw)) or {'status':'Needs review'}))
    client=TestClient(Starlette(routes=[Route('/browser/finish',api.browser_action,methods=['POST'])]))
    response=client.post('/browser/finish',json=dict(key='product:prodigi_prepare:1',token='a'*43,stage='product-select',error='Catalogue changed'),headers={'Authorization':'Bearer '+'x'*43})
    assert response.status_code==200 and calls==[('product-select',{'error':'Catalogue changed'})]


@pytest.mark.parametrize('status,wake',[
    ('Awaiting browser upload',True),('Needs review',False),('Handoff unavailable',False),('Selecting product',False)])
def test_product_finish_wakes_only_verified_line_and_keeps_receipt_if_busy(monkeypatch,status,wake):
    calls=[]
    monkeypatch.setattr(api,'desktop',lambda _,**kw:None)
    def finish(*args,**kwargs):
        calls.append('checked')
        return {'status':status}
    def kick(*,draft_key):
        calls.append(draft_key)
        raise RuntimeError('Scheduler unavailable')
    monkeypatch.setattr('prodigi_product_browser.finish',finish)
    monkeypatch.setattr('orders_api_artwork.kick',kick)
    client=TestClient(Starlette(routes=[Route('/browser/finish',api.browser_action,methods=['POST'])]))
    response=client.post('/browser/finish',json=dict(key='product:prodigi_prepare:2',token='a'*43,stage='product-readback'),headers={'Authorization':'Bearer '+'x'*43})
    assert response.status_code==200 and response.json()=={'status':status}
    assert calls==(['checked','prodigi_prepare:2'] if wake else ['checked'])


@pytest.mark.parametrize('qa_plan',[None,dict(kind='qa',key='fixture')])
def test_ready_qa_precedes_another_artwork_transfer(monkeypatch,qa_plan):
    calls=[]
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_BROWSER_ACCEPTED','true')
    monkeypatch.setattr(api,'desktop',lambda _,**kw:None)
    monkeypatch.setattr('orders_automatic.kick',lambda:None)
    monkeypatch.setattr(prep,'tick',lambda:pytest.fail('A ready handoff must not wait for preparation'))
    monkeypatch.setattr('prodigi_submission.kick',lambda:None)
    monkeypatch.setattr('prodigi_dashboard_qa.claim',lambda **_:(calls.append('qa') or qa_plan))
    monkeypatch.setattr('prodigi_product_browser.claim',lambda:(calls.append('product') or None))
    monkeypatch.setattr('prodigi_browser.claim',lambda **_:(calls.append('upload') or dict(key='upload-fixture')))
    client=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])]))
    response=client.post('/tick',content='{}',headers={'Authorization':'Bearer '+'x'*43,
        'X-Sports-Cave-Orders-QA':'1','X-Sports-Cave-Orders-Browser':'1','X-Sports-Cave-Orders-Products':'1'})
    assert response.status_code==200
    assert calls==(['qa'] if qa_plan else ['qa','upload'])
    assert response.json()['browser']==(qa_plan or dict(key='upload-fixture'))


def test_idle_poll_prepares_once_then_claims_the_new_handoff(monkeypatch):
    calls=[]
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(api,'desktop',lambda _,**kw:None)
    monkeypatch.setattr('orders_automatic.kick',lambda:None)
    monkeypatch.setattr('prodigi_submission.kick',lambda:None)
    monkeypatch.setattr('prodigi_status_sync.kick',lambda:None)
    async def ready(*_):
        calls.append('claim')
        return dict(key='new-plan') if 'prepare' in calls else None
    monkeypatch.setattr(api,'ready_handoff',ready)
    monkeypatch.setattr(prep,'tick',lambda:(calls.append('prepare') or dict(allocation_id=1,status='Awaiting browser upload')))
    client=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])]))
    response=client.post('/tick',content='{}',headers={'Authorization':'Bearer '+'x'*43})
    assert response.status_code==200 and response.json()['browser']==dict(key='new-plan')
    assert calls==['claim','prepare','claim']

@pytest.mark.parametrize('hint,expected',[('99',{'preferred_order':'99'}),('not/a/detail',{})])
def test_continuation_hint_only_changes_priority_of_existing_guarded_claim(monkeypatch,hint,expected):
    calls=[]
    monkeypatch.setattr('prodigi_browser.claim',lambda **kw:calls.append(kw) or {'key':'fixture'})
    request=type('Request',(),{'headers':{'x-sports-cave-orders-browser':'1','x-sports-cave-orders-continue':hint}})()
    import asyncio
    result=asyncio.run(api.ready_handoff(request,False))
    assert result=={'key':'fixture'} and calls==[dict(exact_item_supported=False,reset_supported=False,**expected)]

@pytest.mark.parametrize('capable',[False,True])
def test_only_fixed_companion_can_recover_known_empty_editor_failure(monkeypatch,capable):
    calls=[];actor={'id':'fixture'}
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(api,'desktop',lambda _,**kw:actor)
    monkeypatch.setattr('orders_automatic.kick',lambda:None)
    monkeypatch.setattr('prodigi_submission.kick',lambda:None)
    monkeypatch.setattr('prodigi_status_sync.kick',lambda:None)
    monkeypatch.setattr('prodigi_browser.recover_selected_empty_editors',lambda user:calls.append(user))
    monkeypatch.setattr('prodigi_product_browser.recover_readbacks',lambda user:0)
    async def ready(*_):return {'key':'fixture'}
    monkeypatch.setattr(api,'ready_handoff',ready)
    headers={'Authorization':'Bearer '+'x'*43}
    if capable:headers['X-Sports-Cave-Orders-Empty-Editor']='1'
    response=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])])).post('/tick',content='{}',headers=headers)
    assert response.status_code==200 and calls==([actor] if capable else [])

@pytest.mark.parametrize('capable',[False,True])
def test_only_item_qa_companion_can_recover_the_old_shared_control_wait(monkeypatch,capable):
    calls=[];actor={'id':'fixture'}
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(api,'desktop',lambda _,**kw:actor)
    monkeypatch.setattr('orders_automatic.kick',lambda:None)
    monkeypatch.setattr('prodigi_submission.kick',lambda:None)
    monkeypatch.setattr('prodigi_status_sync.kick',lambda:None)
    monkeypatch.setattr('prodigi_dashboard_qa.recover_waiting_item_qa',lambda user:calls.append(user))
    async def ready(*_):return {'key':'fixture'}
    monkeypatch.setattr(api,'ready_handoff',ready)
    headers={'Authorization':'Bearer '+'x'*43}
    if capable:headers['X-Sports-Cave-Orders-Item-QA']='1'
    response=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])])).post('/tick',content='{}',headers=headers)
    assert response.status_code==200 and calls==([actor] if capable else [])


@pytest.mark.parametrize('status',['Ready for manual payment','Needs QA','Needs review','Handoff unavailable'])
def test_only_successful_qa_completion_wakes_existing_guarded_submission_worker(monkeypatch,status):
    calls=[]
    monkeypatch.setattr(api,'desktop',lambda _,**kw:None)
    monkeypatch.setattr('prodigi_dashboard_qa.finish',lambda *args:dict(status=status))
    monkeypatch.setattr('prodigi_dashboard_qa.permit',lambda *args:dict(permitted=True))
    monkeypatch.setattr('prodigi_submission.kick',lambda:calls.append('guarded-submit-worker'))
    client=TestClient(Starlette(routes=[Route('/qa/finish',api.dashboard_qa_action,methods=['POST']),Route('/qa/permit',api.dashboard_qa_action,methods=['POST'])]))
    body=dict(key='prodigi_prepare:1',token='a'*43,evidence={})
    headers={'Authorization':'Bearer '+'x'*43}
    assert client.post('/qa/permit',json=body,headers=headers).status_code==200 and not calls
    assert client.post('/qa/finish',json=body,headers=headers).status_code==200
    assert calls==(['guarded-submit-worker'] if status=='Ready for manual payment' else [])



def test_fixed_page_ready_capability_reaches_qa_recovery(monkeypatch):
    calls=[];actor={'id':'fixture'}
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(api,'desktop',lambda _,**kw:actor)
    monkeypatch.setattr('orders_automatic.kick',lambda:None)
    monkeypatch.setattr('prodigi_submission.kick',lambda:None)
    monkeypatch.setattr('prodigi_status_sync.kick',lambda:None)
    monkeypatch.setattr('prodigi_dashboard_qa.recover_waiting_item_qa',lambda user,**kw:calls.append((user,kw)))
    async def ready(*_):return {'key':'fixture'}
    monkeypatch.setattr(api,'ready_handoff',ready)
    headers={'Authorization':'Bearer '+'x'*43,'X-Sports-Cave-Orders-Item-QA':'1','X-Sports-Cave-Orders-Fresh-Page':'1'}
    response=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])])).post('/tick',content='{}',headers=headers)
    assert response.status_code==200 and calls==[(actor,dict(page_supported=True))]


@pytest.mark.parametrize('capable',[False,True])
def test_processing_recovery_only_admitted_by_fixed_upload_worker(monkeypatch,capable):
    calls=[];actor={'id':'fixture'}
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr(api,'desktop',lambda _,**kw:actor)
    for name in ['orders_automatic.kick','prodigi_submission.kick','prodigi_status_sync.kick','prodigi_product_browser.recover_readbacks']:
        monkeypatch.setattr(name,lambda *a:None)
    monkeypatch.setattr('prodigi_browser.recover_selected_empty_editors',lambda user,**kw:calls.append((user,kw)))
    async def ready(*_):return {'key':'fixture'}
    monkeypatch.setattr(api,'ready_handoff',ready)
    headers={'Authorization':'Bearer '+'x'*43,'X-Sports-Cave-Orders-Empty-Editor':'1','X-Sports-Cave-Orders-Fresh-Page':'1'}
    if capable:headers['X-Sports-Cave-Orders-Upload-Ready']='1'
    response=TestClient(Starlette(routes=[Route('/tick',api.tick,methods=['POST'])])).post('/tick',content='{}',headers=headers)
    assert response.status_code==200
    assert calls==[(actor,dict(page_supported=True,**({'processing_supported':True} if capable else {})))]
@pytest.mark.parametrize('authorised',[False,True])
def test_server_admission_advances_existing_queue_without_browser_poll_or_new_rows(monkeypatch,authorised):
    import orders_automatic as automatic
    import certificate_frame_fulfilment as frames
    calls=[]
    monkeypatch.setattr(api,'_prepare_waiting_orders',prepare_existing_queue)
    monkeypatch.setattr(automatic,'_last',0)
    monkeypatch.setattr(automatic.time,'monotonic',lambda:100)
    monkeypatch.setattr(prep,'enabled',lambda:True)
    monkeypatch.setattr('prodigi_submission.setting',lambda:{})
    monkeypatch.setattr(automatic,'owner',lambda _:({'id':'synthetic-admin'} if authorised else None))
    monkeypatch.setattr(prep,'tick',lambda **kw:calls.append(kw))
    monkeypatch.setattr('orders_dependency_recovery.recover',lambda _:None)
    monkeypatch.setattr(frames,'reconcile_paid',lambda *a:None)
    monkeypatch.setattr(frames,'admit',lambda *a:0)
    monkeypatch.setattr('order_allocator.load_hybrid_orders_snapshot',lambda **kw:{'rows':[]})
    assert automatic.admit()==0
    assert calls==([{'queued_only':True}] if authorised else [])
