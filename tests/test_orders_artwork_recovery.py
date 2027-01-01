"""Synthetic signed poll -> fenced recovery -> same-item API worker. No network."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import struct
import time
from scripts.studio import recovery_desktop as desktop
import recovery_companion as companion
from types import SimpleNamespace

from PIL import Image
import pytest

import auto_editions as ae
import orders_archive_colour as colour
import orders_artwork_recovery as repair
import prodigi_api_artwork as api
import prodigi_artwork as archive
import prodigi_browser as browser
import prodigi_preparation as prep
import orders_reconciliation as scheduler
from test_orders_psd_recovery import database, example, pipeline
from test_prodigi_api_artwork import Supplier, ASSET
from test_prodigi_preparation import value


def psd_bytes(mode=3, depth=8, resources=b''):
    return (b'8BPS\0\1'+bytes(6)+struct.pack('>HIIHHII',3,12,20,depth,mode,0,len(resources))
            +resources+bytes(16))


class Assets:
    def __init__(self, psd):
        self.psd = psd
        self.writes = []
        self.metadata = dict(id='id:fixture',rev='1',size=len(psd),content_hash='')
        self.closed = False

    def output_response(self, source):
        return self.metadata, SimpleNamespace(iter_content=lambda size:[self.psd],
            close=lambda: setattr(self,'closed',True))

    def publish_colour_copy(self, job, path):
        self.writes.append(path.read_bytes())
        return dict(identity=job['identity'],file_id='id:new',revision='3',sha256=ae.file_hash(path),
                    archive_status='TEST',path='new.jpg',bytes=path.stat().st_size)


@pytest.fixture
def setup(pipeline, monkeypatch, tmp_path):
    p = pipeline
    q = p.sql
    assets = Assets(psd_bytes())
    psd = tmp_path/'fixture.psd'
    psd.write_bytes(assets.psd)
    assets.metadata['content_hash'] = ae.file_hash(psd,dropbox=True)
    saved = value()
    snap = saved['snapshot']
    identity = deepcopy(p.saved['snapshot']['identity'])
    identity['source']['content_hash'] = assets.metadata['content_hash']
    job = dict(identity=identity,id=ae.fingerprint(identity),number=12,total=100,manifest=dict(source_dimensions=[20,12]))
    snap.update(job_id=job['id'],identity=identity,dimensions=[20,12],draft_preparation=True)
    provider = Supplier()
    auth = dict(enabled=True,actor='owner',changed_at=prep.now())
    saved.update(requester='owner',browser_requested=True,stage_durations=[dict(stage='API artwork uploading')],
        initial_artwork_permission=dict(policy='owner-first-import-v1',allocation_id=1,job_id=job['id'],
            actor='owner',changed_at=auth['changed_at'],identity_hash=prep.digest(identity)))
    q.execute("UPDATE app_settings SET value=%s::jsonb WHERE key='orders_submit_after_qa'",(json.dumps(auth),))
    q.execute("INSERT INTO app_settings(key,value) VALUES('orders_api_artwork:v1','{\"enabled\":true}')")
    monkeypatch.setattr(api,'Adapter',lambda:provider)
    monkeypatch.setattr(prep,'resolve',lambda _:deepcopy(snap))
    monkeypatch.setattr(repair.runtime,'job_for',lambda _:(job,assets))
    monkeypatch.delenv('AUTO_EDITIONS_COLOUR_POLICY_BACKEND',raising=False)
    monkeypatch.delenv('AUTO_EDITIONS_COLOUR_POLICIES_FILE',raising=False)
    def fetch(v,folder):
        path=Path(folder)/'archive.jpg'
        path.write_bytes(assets.writes[-1] if v['output'].get('file_id')=='id:new' else p.jpg)
        return path
    monkeypatch.setattr(archive,'fetch',fetch)
    def seed(kind):
        path=tmp_path/'archive.jpg'
        icc=colour.resolve(identity['source'])[0] if kind==repair.EMPTY else None
        Image.new('RGB',(20,12)).save(path,icc_profile=icc)
        p.jpg=path.read_bytes()
        snap['output']=dict(file_id='id:old',archive_status='TEST',identity=identity,
                            bytes=len(p.jpg),sha256=ae.file_hash(path))
        saved.update(fingerprint=prep.digest(snap),status='Needs review',message=kind,api_artwork=dict(recoveries=1))
        prep.record_failure(saved,'api.artwork',kind,'ValueError')
        if kind==repair.EMPTY:
            details=dict(reason='declared_size',http_status=200,content_type='image/jpeg',declared_bytes=0,
                         actual_bytes=None,expected_bytes=len(p.jpg),expected_sha256=ae.file_hash(path))
            now=datetime.now(timezone.utc)
            saved['api_artwork'].update(phase='ingest_intent',policy=api.POLICY,asset_id=ASSET.replace('12345678','87654321',1),
                before=deepcopy(provider.data),attempts=0,order_id='99',item_id='88',target_assets=[],
                name='fixture',source_sha256=ae.file_hash(path),
                original_read_mismatch=dict(observations=3,last_read=details),
                readback_history=[dict(details,kind='original',outcome='empty',at=(now-timedelta(seconds=i)).isoformat())
                                  for i in (180,60,0)])
            p.details=details
        result=dict(output=snap['output'],sha256=snap['output']['sha256'],test_only=True,
                    retained=True,print_ready=False,dimensions=[20,12],colour_profile='Unspecified')
        q.execute("""INSERT INTO auto_edition_jobs(id,payload,actor_id,status,result)
            VALUES(%s,%s::jsonb,'owner','Ready',%s::jsonb)""",(job['id'],json.dumps(job),json.dumps(result)))
        q.execute("UPDATE app_settings SET value=%s::jsonb,updated_at=now() WHERE key='prodigi_prepare:1'",(json.dumps(saved),))
        p.result=result
    # The Windows worker sends a bare check between full heartbeats.
    tick=companion.tick
    def signed_body(connect, body, stamp, now):
        if 'check' in body:
            body=dict(check=body['check'])
        return tick(connect,body,stamp,now)
    monkeypatch.setattr(companion,'tick',signed_body)
    monkeypatch.setattr(desktop,'PROJECT',tmp_path)
    poll=p.poll
    def dispatch():
        sent=poll()['dispatch']
        assert not p.repair()  # The launch check must beat recovery.
        assert poll(check=sent['incident'])['allowed']
        folder=tmp_path/sent['incident']
        folder.mkdir()
        desktop.save(folder/'report.json',sent)
        links=[]
        for _ in range(2):
            assert not desktop.scan(tmp_path,tmp_path,links.append,time.time())
        assert not links  # Only a confirmed Codex conversation can open.
        assert desktop.read(tmp_path/(sent['incident']+'.json'))['noticed_at']
        assert not p.repair()
        assert not poll()['dispatch']
        return sent
    p.dispatch=dispatch
    p.seed=seed
    p.assets,p.v,p.auth,p.provider,p.job=assets,saved,auth,provider,job
    p.repair=lambda:scheduler.execute(dict(value=dict(kind='artwork_repair'),config={}),dict(id='owner'))
    return p


@pytest.mark.parametrize('kind',[repair.COLOUR, repair.INVALID])
def test_historical_profile_failure_requeues_same_archive(setup,monkeypatch,kind):
    p=setup
    p.seed(kind)
    monkeypatch.setattr(archive,'issue',lambda _:'https://example.invalid')
    assert not repair.eligible(dict(p.v,api_artwork=dict(phase='ingest_intent')),p.result,p.auth)
    assert not p.repair()
    sent=p.dispatch()
    assert repair.LABELS[kind] in sent['sent']['evidence']
    assert p.repair() and not p.repair()
    current=prep.read(1)
    assert current['status']=='API artwork waiting' and 'last_failure' not in current
    assert not p.assets.writes and not p.assets.closed and not p.provider.writes
    p.sql.execute('SELECT result FROM auto_edition_jobs WHERE id=%s',(p.job['id'],))
    assert p.sql.fetchone()['result']==p.result
    assert current['snapshot']==p.v['snapshot'] and current['fingerprint']==p.v['fingerprint']
    assert not p.poll()['dispatch']
    p.provider.ingest=with_dimensions(p.provider.ingest)
    assert repair.worker.tick(), prep.read(1)['message']
    current=prep.read(1)
    assert p.provider.writes==['ingest','patch']
    assert current['status']=='Awaiting dashboard QA' and 'submission' not in current


def with_dimensions(ingest):
    def run(*args):
        row=ingest(*args)
        ingest.__self__.original['dimensions']=dict(widthPx=20,heightPx=12)
        return row
    return run


@pytest.mark.parametrize('read',['empty','matched','changed','unavailable'])
def test_empty_original_reconciles_first_and_only_once(setup,monkeypatch,read):
    p=setup
    p.seed(repair.EMPTY)
    assert 'Empty supplier original' in p.dispatch()['sent']['evidence']
    def verify(*args):
        if read=='matched':return {}
        if read=='unavailable':raise api.ReadUnavailable('wait')
        if read=='changed':raise browser.OriginalMismatch('changed',reason='different_bytes')
        raise browser.OriginalMismatch('empty',**p.details)
    original_verify=api.verify_asset
    monkeypatch.setattr(api,'verify_asset',verify)
    if read=='unavailable':
        with pytest.raises(api.ReadUnavailable):p.repair()
        assert not p.repair()  # No immediate second read.
        p.sql.execute("UPDATE app_settings SET updated_at=now()-interval '3 minutes' WHERE key LIKE 'orders_artwork_read:%%'")
        with pytest.raises(api.ReadUnavailable):p.repair()
    else:
        assert p.repair()==(read in ('matched','empty'))
    current=prep.read(1)
    assert not p.provider.writes and not p.assets.writes
    if read in ('unavailable','changed'):
        assert current==p.v
        return
    assert not p.repair()
    assert current['status']=='API artwork waiting' and current['snapshot']==p.v['snapshot']
    receipt=current['api_artwork']
    if read=='matched':
        assert receipt['asset_id']==p.v['api_artwork']['asset_id']
        return
    assert receipt['phase']=='prepared' and 'asset_id' not in receipt and receipt['attempts']==0
    p.sql.execute('SELECT value FROM app_settings WHERE key=%s',(receipt['prior_ingest_record'],))
    assert p.sql.fetchone()['value']==p.v
    again=deepcopy(p.v)
    again['api_artwork']['prior_ingest_record']=receipt['prior_ingest_record']
    assert not repair.eligible(again,p.result,p.auth)
    receipt.update(phase='ingest_intent')
    with pytest.raises(ValueError,match='acknowledgement'):
        api.run(current,p.provider,prep.resolve,lambda _:None,lambda _:None)
    assert not p.provider.writes
    # An accepted replacement with a lost response must be found by name.
    monkeypatch.setattr(api,'verify_asset',original_verify)
    current=prep.read(1)
    p.provider.lost='ingest'
    checkpoints=[]
    def resume():
        api.run(current,p.provider,prep.resolve,lambda _:'https://example.invalid',
                lambda value:checkpoints.append(deepcopy(value)))
    with pytest.raises(api.ReadUnavailable,match='Lost ingestion'):
        resume()
    current=checkpoints[-1]
    p.provider.original['dimensions']=dict(widthPx=20,heightPx=12)
    p.provider.lost=None
    resume()
    assert p.provider.writes==['ingest','patch']
    assert current['status']=='Awaiting dashboard QA' and 'submission' not in current


@pytest.mark.parametrize('change', ['verified', 'unverified', 'wrong_bytes', 'target_fit', 'shipping'])
def test_empty_original_after_another_item_saved(setup, monkeypatch, change):
    p = setup
    peer = dict(deepcopy(p.provider.data['items'][0]), id='89', merchantReference='457',
                sizing='fillPrintArea', assets=[dict(printArea='default', url='https://fixture/import')])
    p.provider.data['items'].append(peer)
    p.seed(repair.EMPTY)
    p.dispatch()
    peer.update(sizing='fitPrintArea', assets=[dict(printArea='default', url='https://example.blob.core.windows.net/saved')])
    snap = deepcopy(p.v['snapshot'])
    snap['identity']['line_id'] = '457'
    snap['allocation_id'] = 2
    snap['output']['sha256'] = 'a'*64
    sibling = dict(allocation_id=2, order_id='99', item_id='89', snapshot=snap,
                   api_artwork=dict(asset_id=ASSET), status='Awaiting dashboard QA')
    api.finish(sibling, p.provider.data, peer, snap, lambda _: None)
    if change == 'unverified':
        sibling['browser']['verified'] = False
    if change == 'target_fit':
        p.provider.data['items'][0]['sizing'] = 'fitPrintArea'
    if change == 'shipping':
        p.provider.data['shippingMethod'] = 'Express'
    with prep.connect() as conn, conn.cursor() as q:
        prep.save(q, sibling)
    monkeypatch.setattr(prep, 'resolve', lambda aid: snap if aid == 2 else p.v['snapshot'])
    p.provider.original = dict(id=ASSET, status='ready', url=peer['assets'][0]['url'])
    reads = []
    def verify(url, output):
        reads.append(output['sha256'])
        if change == 'wrong_bytes':
            raise browser.OriginalMismatch('changed', reason='different_bytes')
        return True
    monkeypatch.setattr(browser, 'verify_file', verify)
    def empty(*args):
        raise browser.OriginalMismatch('empty', **p.details)
    monkeypatch.setattr(api, 'verify_asset', empty)
    assert p.repair() == (change == 'verified')
    assert not p.provider.writes and prep.read(2) == sibling
    current = prep.read(1)
    if change != 'verified':
        assert current == p.v
        return
    assert reads == [snap['output']['sha256']]
    assert current['api_artwork']['verified_siblings'] == ['89']
    assert current['api_artwork']['phase'] == 'prepared'
    api.guard(current, p.provider, prep.resolve)
    peer['assets'][0]['url'] += '-changed'
    with pytest.raises(ValueError, match='draft changed'):
        api.guard(current, p.provider, prep.resolve)


def test_pause_submission_and_concurrent_change_win(setup,monkeypatch):
    p=setup
    p.seed(repair.COLOUR)
    p.dispatch()
    for key, body in [('recovery_fix:enabled',False),('prodigi_submit_order:99',{}),
                      ('inbox_companion_order:123',dict(blocking=True))]:
        p.sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(key,json.dumps(body)))
        assert not p.repair() and not p.assets.writes
        p.sql.execute('DELETE FROM app_settings WHERE key=%s',(key,))
    fetch=archive.fetch
    def race(*args):
        p.sql.execute("UPDATE app_settings SET updated_at=now() WHERE key='prodigi_prepare:1'")
        return fetch(*args)
    monkeypatch.setattr(archive,'fetch',race)
    assert not p.repair()
    assert prep.read(1)==p.v
    p.sql.execute('SELECT result FROM auto_edition_jobs WHERE id=%s',(p.job['id'],))
    assert p.sql.fetchone()['result']==p.result and not p.provider.writes


def test_unconfirmed_or_ambiguous_receipts_remain_held(setup):
    p=setup
    p.seed(repair.EMPTY)
    for key in ('browser','write_intent','dashboard_qa','submission','submission_intent','unit_split','merge_pending'):
        assert not repair.eligible(dict(p.v,**{key:True}),p.result,p.auth)
    for fields in (dict(attempts=1),dict(phase='patch_intent'),dict(patch_at='now'),dict(target_assets=[{}]),
                   dict(asset_id=''),dict(readback_history=[]),dict(source_sha256='changed')):
        assert not repair.eligible(dict(p.v,api_artwork=dict(p.v['api_artwork'],**fields)),p.result,p.auth)
    assert not repair.eligible(p.v,p.result,dict(p.auth,enabled=False))
    assert not repair.eligible(p.v,p.result,dict(p.auth,changed_at='other'))


@pytest.mark.parametrize('raw',[psd_bytes(mode=4),psd_bytes(depth=16),psd_bytes(resources=b'8BIM\x04\x0f'+bytes(6)),b'bad'])
def test_profile_refuses_invalid_source(raw,tmp_path):
    assets=Assets(raw)
    path=tmp_path/'original.psd'
    path.write_bytes(raw)
    assets.metadata['content_hash']=ae.file_hash(path,dropbox=True)
    job=dict(identity=dict(source=ae.source_identity('gid://shopify/Product/42',assets.metadata)),manifest=dict(source_dimensions=[20,12]))
    with pytest.raises(ValueError):
        colour.approved_profile(job,assets,tmp_path)
    assert not assets.writes and assets.closed


@pytest.mark.parametrize('legacy',[True,False])
def test_passive_supplier_check_does_not_hide_the_same_empty_original(setup,monkeypatch,legacy):
    p=setup
    p.seed(repair.EMPTY)
    p.dispatch()
    state,_=companion.read(prep.connect)
    watch=state['watches']['orders:1']
    if legacy:watch['sent'].pop('observed_failure',None)
    watch['sent_at']-=4*3600
    p.sql.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',(json.dumps(state),companion.STATE))
    saved=prep.read(1)
    saved['supplier_sync']={'next_at':prep.now()}
    with prep.connect() as conn,conn.cursor() as cur:prep.save(cur,saved)
    p.poll()
    monkeypatch.setattr(api,'verify_asset',lambda *args:{})
    assert p.repair() and not p.repair()
    assert prep.read(1)['api_artwork']['asset_id']==p.v['api_artwork']['asset_id']
    assert not p.provider.writes


def test_changed_failure_and_expired_signed_watch_cannot_recover():
    now=int(time.time())
    stamp=datetime.fromtimestamp(now-200,timezone.utc).isoformat()
    job=dict(id='1',state='failed',stage='Checking supplier original',updated='new',observed_failure=stamp,
             evidence=['Empty supplier original'])
    watch=dict(latest=job,sent=dict(job,updated=stamp),lane='orders',incident='id',diagnosis_checked='id',
               seen=now,online=True,sent_at=now-100)
    state={'watches':{'orders:1':watch}}
    assert repair.observations(state,now)
    watch['sent']['observed_failure']=prep.now()
    assert not repair.observations(state,now)
    watch['sent'].pop('observed_failure')
    watch['sent']['updated']=prep.now()
    assert not repair.observations(state,now)
    watch['sent']['updated']=stamp
    watch['sent_at']=now-86401
    assert not repair.observations(state,now)


def test_target_artwork_change_blocks_recovered_attachment(setup,monkeypatch):
    p=setup
    p.seed(repair.EMPTY)
    p.dispatch()
    monkeypatch.setattr(api,'verify_asset',lambda *args:{})
    assert p.repair()
    current=prep.read(1)
    p.provider.data['items'][0]['assets']=[dict(printArea='default',url='https://fixture/changed')]
    with pytest.raises(ValueError,match='draft changed'):
        api.run(current,p.provider,prep.resolve,lambda _:None,lambda _:None)
    assert not p.provider.writes


def test_selection_waits_only_for_blocked_artwork_on_its_own_draft(setup):
    p=setup
    p.seed(repair.EMPTY)
    peer=dict(allocation_id=2,order_id='99',item_id='89',status='Awaiting product selection')
    def read():
        with prep.connect() as conn,conn.cursor() as cur:prep.save(cur,peer)
        p.poll()
        state,_=companion.read(prep.connect)
        return state['watches'].get('orders:2',{}).get('latest',{}).get('state')
    assert read() in (None,'dependency')
    peer['order_id']='100'
    assert read()=='running'
