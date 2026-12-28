"""Offline restart/lost-acknowledgement proof for existing-item API artwork."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
import requests
import prodigi_api_artwork as api
from test_prodigi_preparation import snapshot,order,value,offline

ASSET='12345678-1234-4234-8234-123456789abc'
URL='https://imagelibraryimagessalive.blob.core.windows.net/artwork/'+ASSET+'.jpg?sig=synthetic'


def test_upload_rate_limit_keeps_the_supplier_retry_after():
    from prodigi_client import Client
    calls=[]
    def request(*args,**kwargs):
        calls.append(args)
        return SimpleNamespace(status_code=429,headers={'Retry-After':'1200'})
    adapter=api.Adapter(Client(key='synthetic',transport=SimpleNamespace(request=request)))
    with pytest.raises(api.ReadUnavailable) as error:adapter.attach('99','88',ASSET)
    assert error.value.retry_after==1200 and len(calls)==1


class Supplier:
    def __init__(self):
        self.data=order();self.original=None;self.writes=[];self.lost=None
    def order(self,_):return deepcopy(self.data)
    def assets(self):return [deepcopy(self.original)] if self.original else []
    def asset(self,_):return deepcopy(self.original)
    def ingest(self,url,name):
        self.writes.append('ingest')
        self.original=dict(id=ASSET,name=name,status='ready',mimeType='image/jpeg',
            dimensions=dict(widthPx=4200,heightPx=5940),url=URL)
        if self.lost=='ingest':raise api.ReadUnavailable('Lost ingestion response')
        return deepcopy(self.original)
    def attach(self,oid,iid,aid):
        assert (oid,iid,aid)==('99','88',ASSET)
        self.writes.append('patch')
        self.data['items'][0].update(sizing='fitPrintArea',assets=[dict(printArea='default',url=URL,status='complete')])
        if self.lost=='patch':raise api.ReadUnavailable('Lost PATCH response')


@pytest.fixture
def prepared(monkeypatch):
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    monkeypatch.setattr('prodigi_browser.verify_file',lambda *_:True)
    saved=value();supplier=Supplier();checkpoints=[]
    def persist(current):checkpoints.append(deepcopy(current))
    return saved,supplier,checkpoints,persist


@pytest.mark.parametrize('lost',[None,'ingest','patch'])
def test_same_existing_order_completes_after_process_restart_without_repeated_writes(prepared,lost):
    saved,supplier,checkpoints,persist=prepared;supplier.lost=lost
    def run():return api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/numbered.jpg',persist)
    if lost:
        with pytest.raises(api.ReadUnavailable):run()
        saved.clear();saved.update(deepcopy(checkpoints[-1])) # durable state after a process restart
        supplier.lost=None
    run()
    assert saved['api_artwork']['phase']=='verified'
    assert saved['browser']['original_sha256']==snapshot()['output']['sha256']
    assert saved['status']=='Awaiting dashboard QA'
    assert supplier.writes==['ingest','patch']
    run();assert supplier.writes==['ingest','patch']
    assert saved['order_id']=='99' and saved['item_id']=='88' and not saved.get('submission')
    assert any(x['api_artwork']['phase']=='ingest_intent' and not x['api_artwork'].get('asset_id') for x in checkpoints)
    assert any(x['api_artwork']['phase']=='patch_intent' and not x.get('browser') for x in checkpoints)


@pytest.mark.parametrize('state,actions',[('draft',['update']),('paused',['update','resume']),('paused',['resume']),('on_hold',['update','resume'])])
def test_existing_unpaid_edit_window_uses_the_same_gate_as_admission(prepared,state,actions):
    saved,supplier,_,persist=prepared
    supplier.data.update(status=state,allowedActions=actions)
    saved['api_artwork']={'recoveries':1,'retry_at':'2020-01-01T00:00:00+00:00'}
    api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    assert saved['api_artwork']['phase']=='verified' and saved['api_artwork']['recoveries']==1
    assert saved['api_artwork']['editable_state']['status']==state
    assert saved['api_artwork']['editable_state']['actions']==actions
    assert supplier.writes==['ingest','patch'] and not saved.get('submission')


@pytest.mark.parametrize('block,after_ingest',[(block,after) for block in
    ['production','history','issues','charges','shipments','no_actions','real_hold','incomplete_receipt']
    for after in [False,True] if not (after and block=='incomplete_receipt')])
def test_edit_window_fix_preserves_supplier_and_checkpoint_blocks(prepared,block,after_ingest):
    saved,supplier,_,persist=prepared
    supplier.data.update(status='paused',allowedActions=['update','resume'])
    def change():
        if block=='production':supplier.data['status']='in_production'
        if block=='history':supplier.data['statusHistory']=[{'fromStatus':'in_production','toStatus':'paused'}]
        if block=='issues':supplier.data['issues']=[{'code':'payment_required'}]
        if block=='charges':supplier.data['charges']=[{'amount':'1'}]
        if block=='shipments':supplier.data['shipments']=[{'id':'shipment'}]
        if block=='no_actions':supplier.data['allowedActions']=[]
        if block=='real_hold':supplier.data.update(status='on_hold',allowedActions=['update'])
        if block=='incomplete_receipt':saved['api_artwork']={'asset_id':ASSET}
    if after_ingest:
        ingest=supplier.ingest
        def altered(*args):
            result=ingest(*args);change();return result
        supplier.ingest=altered
    else:change()
    with pytest.raises(ValueError):
        api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    assert supplier.writes==(['ingest'] if after_ingest else [])
    assert not saved.get('browser') and not saved.get('submission')


@pytest.mark.parametrize('changed',['source','recipient','sku','quantity','charges','submitted','target','checksum'])
def test_changes_after_an_uncertain_update_never_authorise_another_write(prepared,monkeypatch,changed):
    saved,supplier,checkpoints,persist=prepared;supplier.lost='patch'
    with pytest.raises(api.ReadUnavailable):api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    supplier.lost=None;snap=snapshot()
    if changed=='source':snap['output']['sha256']='b'*64
    if changed=='recipient':supplier.data['recipient']={'name':'Changed synthetic recipient'}
    if changed=='sku':supplier.data['items'][0]['sku']='wrong'
    if changed=='quantity':supplier.data['items'][0]['quantity']=2
    if changed=='charges':supplier.data['charges']=[{'amount':'1'}]
    if changed=='submitted':saved['submission']={'intent_at':'synthetic'}
    if changed=='target':supplier.data['items'][0]['assets']=[dict(printArea='default',url='https://elsewhere.invalid/other.jpg')]
    if changed=='checksum':monkeypatch.setattr('prodigi_browser.verify_file',lambda *_:False)
    with pytest.raises(ValueError):api.run(saved,supplier,lambda _:snap,lambda _:pytest.fail('No new link'),persist)
    assert supplier.writes==['ingest','patch'] and not saved.get('browser')


def test_independent_sibling_artwork_progress_does_not_form_a_verification_cycle(prepared):
    saved,supplier,_,persist=prepared
    supplier.data['items'].append({**deepcopy(supplier.data['items'][0]),'id':'89','merchantReference':'457'})
    original=supplier.ingest
    def ingest(*args):
        result=original(*args);supplier.data['items'][1]['assets']=[dict(url='https://synthetic.example/sibling.jpg')];return result
    supplier.ingest=ingest
    api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    assert saved['browser']['verified'] and supplier.writes==['ingest','patch']


@pytest.mark.parametrize('changed',[None,'permission','history','actor','source'])
def test_fresh_owner_authority_covers_only_the_original_numbered_line_in_a_group(prepared,monkeypatch,changed):
    saved,supplier,_,persist=prepared
    saved.update(browser_requested=True,requester='owner',history=[dict(event='requested',actor='owner')])
    supplier.data['items'][0]['assets']=[dict(printArea='default',url='https://synthetic.example/original-preview.jpg')]
    other={**deepcopy(supplier.data['items'][0]),'id':'89','merchantReference':'457'}
    supplier.data['items'].append(deepcopy(other))
    monkeypatch.setattr('prodigi_initial_artwork.current_permission',lambda *_:changed!='permission')
    if changed=='history':saved['history'].append(dict(event='previous_failed_save'))
    if changed=='actor':saved['history'][0]['actor']='another'
    snap=snapshot()
    if changed=='source':snap['output']['sha256']='b'*64
    if changed is None:
        api.run(saved,supplier,lambda _:snap,lambda _:'https://archive.example/exact',persist)
        assert supplier.data['items'][1]==other
        assert saved['browser']['verified'] and supplier.writes==['ingest','patch']
    else:
        with pytest.raises(ValueError):api.run(saved,supplier,lambda _:snap,lambda _:'https://archive.example/exact',persist)
        assert not supplier.writes


def test_ingestion_stays_reconcilable_when_library_visibility_is_delayed(prepared):
    saved,supplier,_,persist=prepared;supplier.lost='ingest'
    with pytest.raises(api.ReadUnavailable):api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    supplier.assets=lambda:[]
    with pytest.raises(api.ReadUnavailable):api.run(saved,supplier,lambda _:snapshot(),lambda _:pytest.fail('No regeneration'),persist)
    assert supplier.writes==['ingest']


@pytest.mark.parametrize('case',['one_empty','two_empty','persistent','wrong_digest','wrong_size',
                                 'rate_limit','changed_asset','charged','changed_peer','saved_empty'])
def test_empty_ready_jpeg_only_rechecks_the_pinned_original(monkeypatch,case):
    import hashlib
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    data=b'synthetic numbered artwork'
    saved=value();supplier=Supplier();waits=[];gets=[];observations=[];asset_reads=[]
    output=saved['snapshot']['output']
    output.update(bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
    saved['fingerprint']=api.prep.digest(saved['snapshot'])
    sibling=deepcopy(supplier.data['items'][0]);sibling.update(id='89',merchantReference='457')
    supplier.data['items'].append(sibling)
    def lookup(asset):
        asset_reads.append(asset)
        row=deepcopy(supplier.original)
        if case=='changed_asset' and len(asset_reads)>1:row['id']='different'
        return row
    supplier.asset=lookup
    class Response:
        def __init__(self,body,code=200):
            self.status_code=code;self.body=body
            self.headers={'Content-Type':'image/jpeg','Content-Length':str(len(body))}
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def iter_content(self,_):
            assert self.body, 'Empty declared files should stop at the headers'
            return [self.body]
    def get(url,**kwargs):
        assert url==URL and not kwargs['allow_redirects'] and kwargs['stream']
        gets.append(url)
        if case=='saved_empty':return Response(data if len(gets)==1 else b'')
        if case=='wrong_size':return Response(data[:-1])
        if len(gets)==1 or case=='persistent' or case=='two_empty' and len(gets)==2:return Response(b'')
        if case=='rate_limit':return Response(b'',429)
        if case=='wrong_digest':return Response(b'x'*len(data))
        return Response(data)
    def wait(delay):
        assert supplier.writes==['ingest']
        assert observations[-1]['api_artwork']['asset_id']==ASSET
        assert not observations[-1].get('browser')
        waits.append(delay)
        if case=='charged':supplier.data['charges']=[{'amount':1}]
        if case=='changed_peer':sibling['quantity']=2
    monkeypatch.setattr(requests,'get',get)
    monkeypatch.setattr(api,'time',SimpleNamespace(sleep=wait))
    def run():
        return api.run(saved,supplier,lambda _:deepcopy(saved['snapshot']),lambda _:'https://archive.example/one',
                       lambda state:observations.append(deepcopy(state)))
    if case in ('one_empty','two_empty'):
        run()
        assert saved['browser']['verified'] and saved['browser']['original_sha256']==output['sha256']
        history=saved['api_artwork']['readback_history']
        assert [r['outcome'] for r in history]==['empty']*len(waits)+['matched']
        assert 'sig=' not in str(history) and len(gets)==len(waits)+2
    else:
        with pytest.raises(ValueError if case in ('changed_asset','charged','changed_peer') else api.ReadUnavailable):
            run()
        assert not saved.get('browser') and not saved.get('submission')
        if case=='persistent':
            assert len(gets)==3
            with pytest.raises(api.ReadUnavailable):run()
            assert len(gets)==4  # no second fast window on a later scheduler pass
    assert waits==([] if case in ('wrong_size','saved_empty') else [2,5] if case in ('two_empty','persistent') else [2])
    assert set(asset_reads)=={ASSET}
    assert supplier.writes==(['ingest','patch'] if case in ('one_empty','two_empty','saved_empty') else ['ingest'])


@pytest.mark.parametrize('stage',['original','saved'])
def test_ready_original_early_mismatch_recovers_without_another_ingestion_or_patch(prepared,monkeypatch,stage):
    from prodigi_browser import OriginalMismatch
    saved,supplier,checkpoints,persist=prepared;calls=[]
    def verify(*_):
        calls.append(1)
        if len(calls)==(1 if stage=='original' else 2):raise OriginalMismatch('Early bytes differ')
        return True
    monkeypatch.setattr('prodigi_browser.verify_file',verify)
    run=lambda:api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    with pytest.raises(api.ReadUnavailable,match='settling'):run()
    assert not saved.get('browser') and saved['api_artwork']['asset_id']==ASSET
    run()
    assert saved['browser']['verified'] and supplier.writes==['ingest','patch']


def test_persistent_original_mismatch_stops_before_patch(prepared,monkeypatch):
    from prodigi_browser import OriginalMismatch
    saved,supplier,_,persist=prepared
    def mismatch(*_):raise OriginalMismatch('Wrong original')
    monkeypatch.setattr('prodigi_browser.verify_file',mismatch)
    run=lambda:api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    for _ in range(2):
        with pytest.raises(api.ReadUnavailable):run()
    saved['api_artwork']['original_read_mismatch']['first_at']='2020-01-01T00:00:00+00:00'
    with pytest.raises(ValueError,match='automatic writes stopped'):run()
    assert supplier.writes==['ingest'] and not saved.get('browser')


def test_recovery_retains_redacted_first_read_evidence_after_success(prepared,monkeypatch):
    from prodigi_browser import OriginalMismatch
    saved,supplier,_,persist=prepared;calls=[]
    def read(*_):
        calls.append(1)
        if len(calls)==1:raise OriginalMismatch('Mismatch',reason='short_body',http_status=200,
            actual_bytes=25,expected_bytes=100,actual_sha256='b'*64,url='https://private.invalid/?access_token=secret')
        return True
    monkeypatch.setattr('prodigi_browser.verify_file',read)
    run=lambda:api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    with pytest.raises(api.ReadUnavailable):run()
    run()
    history=saved['api_artwork']['readback_history']
    assert history[0]['reason']=='short_body' and history[0]['actual_bytes']==25
    assert history[-1]['outcome']=='matched' and 'original_read_mismatch' not in saved['api_artwork']
    assert 'access_token' not in str(history) and 'private.invalid' not in str(history)
    assert supplier.writes==['ingest','patch']


@pytest.mark.parametrize('body,declared,reason',[(b'ab',None,'short_body'),(b'xxxx',None,'different_bytes'),(b'abcd',2,'declared_size'),(b'abcdef',None,'oversized_body')])
def test_original_read_reports_size_and_digest_without_sensitive_transport_data(monkeypatch,body,declared,reason):
    import hashlib
    import prodigi_browser as browser
    calls=[]
    class Response:
        status_code=200
        headers={'Content-Type':'image/jpeg','ETag':'private-etag',**({'Content-Length':str(declared)} if declared is not None else {})}
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def iter_content(self,_):return [body]
    def get(*args,**kwargs):calls.append(kwargs);return Response()
    monkeypatch.setattr(requests,'get',get)
    with pytest.raises(browser.OriginalMismatch) as error:browser.verify_file(URL,dict(bytes=4,sha256=hashlib.sha256(b'abcd').hexdigest()))
    proof=error.value.read_diagnostics
    assert proof['reason']==reason and proof['expected_bytes']==4 and proof['http_status']==200
    if reason in ('short_body','different_bytes'):assert proof['actual_sha256']==hashlib.sha256(body).hexdigest()
    assert calls[0]['headers']['Cache-Control']=='no-cache'
    assert 'sig=' not in str(proof) and 'private-etag' not in str(proof)


def test_null_optional_asset_size_still_requires_complete_byte_verification(prepared,monkeypatch):
    saved,supplier,_,_=prepared;supplier.ingest('https://archive.example/a','synthetic');supplier.original['sizeBytes']=None
    reads=[];monkeypatch.setattr('prodigi_browser.verify_file',lambda *args:reads.append(args) or True)
    assert api.verify_asset(supplier,ASSET,saved['snapshot'])['id']==ASSET and len(reads)==1


def test_saved_original_can_use_a_different_signed_download_wrapper(prepared,monkeypatch):
    saved,supplier,_,persist=prepared
    original=supplier.attach
    actual='https://imagelibraryimagessalive.blob.core.windows.net/original/'+ASSET+'.jpg?sig=order-link'
    reads=[]
    monkeypatch.setattr('prodigi_browser.verify_file',lambda url,output:reads.append((url,output['sha256'])) or True)
    def attach(*args):
        original(*args);supplier.data['items'][0]['assets'][0]['url']=actual
    supplier.attach=attach
    api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    assert reads==[(URL,snapshot()['output']['sha256']),(actual,snapshot()['output']['sha256'])]
    assert saved['browser']['verified'] and supplier.writes==['ingest','patch']


def test_api_ingest_without_dimension_metadata_requires_dimensions_from_original_bytes(prepared,monkeypatch):
    saved,supplier,_,_=prepared
    supplier.ingest('https://archive.example/a','synthetic')
    supplier.original.pop('dimensions');reads=[]
    monkeypatch.setattr('prodigi_browser.verify_file',lambda url,output:reads.append(deepcopy(output)) or True)
    api.verify_asset(supplier,ASSET,saved['snapshot'])
    assert reads==[{**saved['snapshot']['output'],'expected_dimensions':saved['snapshot']['dimensions']}]


@pytest.mark.parametrize('wrong',[None,'dimensions','checksum'])
def test_stream_verification_checks_real_jpeg_header_and_entire_file(monkeypatch,wrong):
    import io,hashlib
    from PIL import Image
    import prodigi_browser as browser
    output=io.BytesIO();Image.new('RGB',(8,5)).save(output,format='JPEG');data=output.getvalue()
    class Response:
        status_code=200
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def iter_content(self,_):return (data[n:n+37] for n in range(0,len(data),37))
    monkeypatch.setattr(browser.requests if hasattr(browser,'requests') else requests,'get',lambda *_,**__:Response())
    expected=dict(bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),expected_dimensions=[9,5] if wrong=='dimensions' else [8,5])
    if wrong=='checksum':expected['sha256']='f'*64
    if wrong:
        with pytest.raises(ValueError):browser.verify_file(URL,expected)
    else:assert browser.verify_file(URL,expected) is True


@pytest.mark.parametrize('kind',['ingest','patch'])
def test_request_that_never_arrived_recovers_only_after_two_stable_absence_reads(prepared,kind):
    saved,supplier,_,persist=prepared
    actual=getattr(supplier,'ingest' if kind=='ingest' else 'attach')
    def lost_before(*args):raise api.ReadUnavailable('Request never reached supplier')
    setattr(supplier,'ingest' if kind=='ingest' else 'attach',lost_before)
    def run():return api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    with pytest.raises(api.ReadUnavailable):run()
    setattr(supplier,'ingest' if kind=='ingest' else 'attach',actual)
    with pytest.raises(api.ReadUnavailable):run()
    before=list(supplier.writes)
    with pytest.raises(api.ReadUnavailable):run()
    assert supplier.writes==before
    saved['api_artwork'][kind+'_absent']['at']='2020-01-01T00:00:00+00:00'
    run()
    assert supplier.writes==['ingest','patch'] and saved['browser']['verified']


@pytest.mark.parametrize('status',[429,500,503])
def test_transport_never_blindly_retries_writes(status):
    calls=[]
    def request(*args,**kwargs):calls.append((args,kwargs));return SimpleNamespace(status_code=status)
    adapter=api.Adapter(SimpleNamespace(transport=SimpleNamespace(request=request),key='synthetic'))
    with pytest.raises(api.ReadUnavailable):adapter.attach('99','88',ASSET)
    assert len(calls)==1
    assert calls[0][0][0]=='PATCH' and calls[0][0][1].endswith('/orders/99/items/88')
    assert calls[0][1]['json']==dict(sizing='fitPrintArea',assets=[dict(printArea='default',assetId=ASSET)])


@pytest.mark.parametrize('state',['paused','on_hold'])
def test_explicit_item_rejection_retains_original_for_single_browser_save(prepared,state):
    saved,supplier,_,persist=prepared
    supplier.data.update(status=state,allowedActions=['update','resume'])
    def rejected(*_):
        supplier.writes.append('rejected_patch')
        raise api.ItemUpdateRejected('Supplier artwork update rejected (HTTP 409).')
    supplier.attach=rejected
    api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    assert saved['status']==api.FALLBACK_WAITING
    assert saved['api_artwork']['phase']=='browser_fallback'
    assert saved['api_artwork']['browser_fallback']['asset_id']==ASSET
    assert supplier.writes==['ingest','rejected_patch'] and not saved.get('submission')


@pytest.mark.parametrize('error',[api.ReadUnavailable('Lost response'),api.ProdigiError('HTTP 401'),api.ProdigiError('HTTP 400')])
def test_uncertain_or_unrelated_api_errors_never_acquire_browser_fallback(prepared,error):
    saved,supplier,_,persist=prepared
    supplier.data.update(status='on_hold',allowedActions=['update','resume'])
    def rejected(*_):raise error
    supplier.attach=rejected
    with pytest.raises(type(error)):
        api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    assert not saved['api_artwork'].get('browser_fallback')


@pytest.mark.parametrize('block',['production','issue','target','source'])
def test_rejected_patch_with_changed_business_or_source_never_falls_back(prepared,block):
    saved,supplier,_,persist=prepared;snap=snapshot()
    supplier.data.update(status='on_hold',allowedActions=['update','resume'])
    def rejected(*_):
        if block=='production':supplier.data['status']='in_production'
        if block=='issue':supplier.data['issues']=[{'code':'payment_required'}]
        if block=='target':supplier.data['items'][0]['assets']=[dict(printArea='default',url='https://untrusted.invalid/other')]
        if block=='source':snap['output']['sha256']='b'*64
        raise api.ItemUpdateRejected('Rejected')
    supplier.attach=rejected
    with pytest.raises(ValueError):api.run(saved,supplier,lambda _:deepcopy(snap),lambda _:'https://archive.example/a',persist)
    assert not saved['api_artwork'].get('browser_fallback') and not saved.get('browser')


def test_only_explicit_item_patch_conflict_is_classified_as_fallback_candidate():
    adapter=api.Adapter(SimpleNamespace(transport=SimpleNamespace(request=lambda *a,**k:SimpleNamespace(status_code=409)),key='synthetic'))
    with pytest.raises(api.ItemUpdateRejected):adapter.attach('99','88',ASSET)
    with pytest.raises(api.ProdigiError) as error:adapter.ingest('https://archive.example/a','synthetic')
    assert not isinstance(error.value,api.ItemUpdateRejected)


def test_rejected_patch_remains_read_only_when_fallback_readback_is_interrupted(prepared,monkeypatch):
    saved,supplier,_,persist=prepared
    supplier.data.update(status='on_hold',allowedActions=['update','resume'])
    def rejected(*_):
        supplier.writes.append('rejected_patch');raise api.ItemUpdateRejected('Rejected')
    supplier.attach=rejected
    original=api.prepare_browser_fallback
    monkeypatch.setattr(api,'prepare_browser_fallback',lambda *_:(_ for _ in ()).throw(api.ReadUnavailable('Read interrupted')))
    with pytest.raises(api.ReadUnavailable):api.run(saved,supplier,lambda _:snapshot(),lambda _:'https://archive.example/a',persist)
    assert saved['api_artwork']['item_update_rejected']==409
    saved['last_failure']={'code':'api.artwork.ReadUnavailable','message':'Read interrupted'}
    monkeypatch.setattr(api,'prepare_browser_fallback',original)
    api.run(saved,supplier,lambda _:snapshot(),lambda _:pytest.fail('No new upload'),persist)
    assert saved['api_artwork']['phase']=='browser_fallback'
    assert supplier.writes==['ingest','rejected_patch']


def test_zero_byte_read_uses_extended_bounded_backoff_only_before_attachment():
    from datetime import datetime,timedelta,timezone
    from prodigi_browser import OriginalMismatch
    receipt=dict(phase='ingest_intent',asset_id=ASSET,attempts=0)
    def empty():
        raise OriginalMismatch('empty',reason='declared_size',http_status=200,content_type='image/jpeg',
                               declared_bytes=0,actual_bytes=None,expected_bytes=123)
    def run(seconds):
        receipt['original_read_mismatch']=dict(first_at=(datetime.now(timezone.utc)-timedelta(seconds=seconds)).isoformat(),
                                                observations=2)
        receipt['readback_history']=[dict(kind='original',outcome='empty')]*2
        api.stable_read(dict(api_artwork=receipt),'original',empty,lambda _:None)
    with pytest.raises(api.ReadUnavailable):run(150)
    with pytest.raises(ValueError,match='writes stopped'):run(610)
    receipt.update(phase='patch_intent',attempts=1)
    with pytest.raises(ValueError,match='writes stopped'):run(150)
