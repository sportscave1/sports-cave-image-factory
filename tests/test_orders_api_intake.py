"""Fresh automatic requests reach API upload without a browser Save or Reset."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
from types import SimpleNamespace
import pytest
import orders_api_artwork as worker
import prodigi_preparation as prep
import prodigi_api_artwork as api
import prodigi_browser as browser
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_initial_artwork import imported,OWNER
from test_prodigi_api_artwork import Supplier


@pytest.fixture
def fresh(imported,store,monkeypatch):
    source,original,authority=imported
    supplier=Supplier();supplier.data=deepcopy(original.data)
    supplier.find=lambda _:[deepcopy(supplier.data)]
    monkeypatch.setattr(prep,'Client',lambda:supplier)
    monkeypatch.setattr(api,'Adapter',lambda:supplier)
    monkeypatch.setattr('prodigi_artwork.issue',lambda _:'https://archive.example/exact.jpg')
    monkeypatch.setattr(browser,'verify_file',lambda *_:True)
    monkeypatch.setattr('inbox_companion.submission_guard',lambda _:None)
    with store() as conn,conn.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(worker.SETTING,json.dumps(dict(enabled=True))))
    return source,supplier,store,authority


@pytest.mark.parametrize('grouped',[False,True])
@pytest.mark.parametrize('generating',[False,True])
def test_new_request_matches_existing_import_and_automatically_uses_api(fresh,monkeypatch,grouped,generating):
    source,supplier,db,_=fresh
    if grouped:
        other=deepcopy(supplier.data['items'][0]);other.update(id='89',merchantReference='457')
        supplier.data['items'].append(other)
    if generating:
        monkeypatch.setattr(prep,'preparation_snapshot',lambda *_:(deepcopy(source),True))
        monkeypatch.setattr('auto_editions_runtime.stores',lambda:(None,SimpleNamespace(read=lambda _:dict(status='Ready'))))
        monkeypatch.setattr('auto_editions_runtime.start_worker',lambda:None)
    prep.request(OWNER,1)
    assert prep.tick(queued_only=True)['status']=='API artwork waiting'
    assert browser.claim(exact_item_supported=True,reset_supported=True) is None
    assert not supplier.writes
    assert worker.tick()
    saved=prep.read(1)
    assert saved['browser']['api_artwork'] and saved['browser']['verified']
    assert saved['api_artwork']['attempts']==1 and supplier.writes==['ingest','patch']
    assert (saved['order_id'],saved['item_id'])==('99','88') and not saved.get('submission')
    assert not worker.tick() and supplier.writes==['ingest','patch']


@pytest.mark.parametrize('failure',['network','missing_import','missing_line'])
def test_temporary_preflight_failure_retries_without_reset_or_new_owner_scope(fresh,monkeypatch,failure):
    source,supplier,db,_=fresh
    find=supplier.find
    if failure=='network':
        def unavailable(_):raise api.ReadUnavailable('Temporary supplier outage')
        supplier.find=unavailable
    elif failure=='missing_import':supplier.find=lambda _:[]
    else:
        original=deepcopy(supplier.data['items']);supplier.data['items']=[]
    prep.request(OWNER,1)
    result=prep.tick(queued_only=True)
    assert result['status']=='Queued' and result['preflight_retry']['failures']==1
    assert not supplier.writes and not result.get('browser')
    assert prep.tick(queued_only=True) is None # Durable backoff; no busy loop.
    assert [x['event'] for x in result['history']]==['requested']
    with db() as conn,conn.cursor() as q:
        q.execute("UPDATE app_settings SET value=jsonb_set(value,'{preflight_retry,retry_at}',%s::jsonb) WHERE key='prodigi_prepare:1'",(json.dumps('2020-01-01T00:00:00+00:00'),))
    supplier.find=find
    if failure=='missing_line':supplier.data['items']=original
    assert prep.tick(queued_only=True)['status']=='API artwork waiting'
    assert 'preflight_retry' not in prep.read(1)
    assert worker.tick() and supplier.writes==['ingest','patch']


def test_ambiguous_import_is_never_treated_as_a_temporary_empty_lookup(fresh):
    _,supplier,_,_=fresh
    other=deepcopy(supplier.data);other['id']='100'
    supplier.find=lambda _:[deepcopy(supplier.data),other]
    prep.request(OWNER,1)
    assert prep.tick(queued_only=True)['status']=='Needs review'
    assert not worker.tick() and not supplier.writes


@pytest.mark.parametrize('hint',[1200,3600,'nan',-1,None])
def test_upload_retry_respects_longer_supplier_cooldown(hint):
    error=api.ReadUnavailable('Rate limited');error.retry_after=hint
    assert worker.retry_delay(error,1)==(hint if hint in (1200,3600) else 30)


def test_preflight_rate_limit_preserves_supplier_cooldown(fresh):
    _,supplier,_,_=fresh
    error=api.ReadUnavailable('Rate limited');error.retry_after=1200
    def limited(_):raise error
    supplier.find=limited;prep.request(OWNER,1)
    result=prep.tick(queued_only=True)
    assert datetime.fromisoformat(result['preflight_retry']['retry_at'])>=datetime.now(timezone.utc)+timedelta(seconds=1190)
    assert not supplier.writes


def test_api_intake_cannot_fall_back_to_a_browser_upload_after_configuration_changes(fresh):
    _,supplier,db,_=fresh
    prep.request(OWNER,1)
    assert prep.tick(queued_only=True)['status']=='API artwork waiting'
    with db() as conn,conn.cursor() as q:
        q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',(json.dumps(dict(enabled=False)),worker.SETTING))
    assert browser.claim(exact_item_supported=True,reset_supported=True) is None
    assert not worker.tick() and not supplier.writes
