"""Synthetic Orders poll -> leased recovery -> QA. No network or supplier tools."""
from copy import deepcopy
from types import SimpleNamespace
import json
import time

import pytest
import requests

import orders_psd_recovery as recovery
import orders_diagnostics as diagnostics
import orders_companion_header as header
import orders_reconciliation as scheduler
import prodigi_preparation as prep
import prodigi_browser
import recovery_companion as companion
import recovery_signals
from test_auto_editions_jobs import database
from test_orders_auto_jpg import tables
from test_prodigi_preparation import value, order


@pytest.fixture
def example(monkeypatch):
    import inbox_companion
    monkeypatch.setattr(requests.sessions.Session, 'request', lambda *a, **k: pytest.fail('network'))
    monkeypatch.setattr(inbox_companion,'submission_guard',lambda _: None)
    saved = value()
    saved.update(checks=dict(product_option=True, size=True, frame=True, edition_number=True))
    old = saved['snapshot']
    source = dict(file_id='id:fixture', revision='1', product_gid='gid://shopify/Product/555', content_hash='c'*64)
    old['identity'].update(source=source, preparation='1'*64, number=12, total=100, variant_id='3', allocation_id=1)
    old['job_id'] = recovery.ae.fingerprint(old['identity'])
    saved['fingerprint'] = prep.digest(old)
    remote = order()
    item = remote['items'][0]
    saved['api_artwork'] = dict(policy=recovery.artwork.POLICY, order_id='99', item_id='88', asset_id='proof',
                                source_sha256=old['output']['sha256'], before=deepcopy(remote))
    url = 'https://example.blob.core.windows.net/synthetic'
    item.update(sizing='fitPrintArea',assets=[dict(printArea='default',url=url)])
    recovery.artwork.finish(saved,remote,item,old,lambda _: None)
    saved.update(status='Needs review', message=recovery.SOURCE_CHANGED_MESSAGE)
    prep.record_failure(saved,'dashboard_qa',saved['message'])
    fresh = deepcopy(old)
    fresh['identity'].update(source=dict(source,revision='2'),preparation='2'*64)
    fresh['job_id'] = recovery.ae.fingerprint(fresh['identity'])
    fresh['output']['path'] = 'refreshed.jpg'
    job = dict(identity=deepcopy(fresh['identity']),id=fresh['job_id'],number=12,total=100)
    calls = []
    result = dict(status='Queued')
    def enqueue(payload, actor):
        calls.append(('enqueue',payload['id'],actor))
        return result
    def quality(v,s,p):
        calls.append(('quality',s['job_id']))
        v['api_artwork']['quality'] = dict(job_id=s['job_id'])
    def verify(url, output):
        calls.append(('verify',output['sha256']))
        return True
    provider = SimpleNamespace(order=lambda _: deepcopy(remote),
        asset=lambda aid: dict(id=aid,status='ready',url=url))
    mockjobs = SimpleNamespace(enqueue=enqueue,read=lambda key: result)
    monkeypatch.setattr(recovery.runtime,'stores',lambda:(None,mockjobs))
    monkeypatch.setattr(recovery.runtime,'job_for',lambda aid:(job,None))
    monkeypatch.setattr(recovery.runtime,'start_worker',lambda: None)
    monkeypatch.setattr(prep,'Client',lambda: provider)
    monkeypatch.setattr(prep,'resolve',lambda _:fresh)
    monkeypatch.setattr(prodigi_browser,'verify_file',verify)
    monkeypatch.setattr(recovery.artwork,'ensure_quality',quality)
    progress = dict(failure_at=saved['last_failure']['at'],target='2'*64,started_at=prep.now())
    return SimpleNamespace(saved=saved,fresh=fresh,remote=remote,calls=calls,job=job,source=fresh['identity']['source'],
                           result=result,progress=progress,provider=provider)


@pytest.fixture
def pipeline(example,database,monkeypatch):
    jobs,sql = database
    tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    sql.execute('CREATE TABLE auto_edition_onboarding_audit(id int,product_gid text,event text,created_at timestamptz,detail jsonb)')
    sql.execute('ALTER TABLE edition_orders ADD shopify_order_id text, ADD shopify_line_item_id text, ADD edition_number int')
    sql.execute("UPDATE edition_orders SET shopify_product_gid=%s, shopify_order_id='123',shopify_line_item_id='456',edition_number=12",
                (example.source['product_gid'],))
    sql.execute("INSERT INTO shopify_orders VALUES('123','#SC123','paid',NULL,'{}')")
    sql.execute('ALTER TABLE auto_edition_onboarding ADD file_id text, ADD source jsonb, ADD preparation_hash text, ADD replacement jsonb, ADD reset_cancellation jsonb')
    sql.execute('UPDATE auto_edition_onboarding SET product_gid=%s,file_id=%s,source=%s::jsonb,preparation_hash=%s',
                (example.source['product_gid'],example.source['file_id'],json.dumps(example.source),'2'*64))
    sql.execute('CREATE TABLE product_psd_mappings(shopify_product_gid text,dropbox_file_id text)')
    sql.execute('INSERT INTO product_psd_mappings VALUES(%s,%s)',(example.source['product_gid'],example.source['file_id']))
    sql.execute("INSERT INTO app_settings(key,value) VALUES('orders_submit_after_qa',%s::jsonb),('prodigi_prepare:1',%s::jsonb)",
                (json.dumps(dict(enabled=True)),json.dumps(example.saved)))
    monkeypatch.setattr(prep,'connect',jobs.connect)
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    for module, attr in [(prep,'enabled'),(recovery.runtime,'enabled'),(recovery.full,'live_enabled')]:
        monkeypatch.setattr(module,attr,lambda:True)
    def feeds(connect,tracked):
        feed = diagnostics.feed(connect,tracked['orders'])
        feed['jobs'] = [recovery_signals.checkpoint('orders',j) for j in feed['jobs']]
        return {k: feed if k=='orders' else dict(enabled=True, online=True, jobs=[]) for k in companion.LANES}
    monkeypatch.setattr(companion,'snapshot',feeds)
    counter = iter(range(int(time.time()),int(time.time())+100))
    def poll(**kwargs):
        stamp = next(counter)
        return companion.tick(jobs.connect,dict(order_diagnostics=True,ready=True,**kwargs),stamp,stamp)
    example.poll = poll
    example.sql = sql
    example.header = lambda:header.snapshot(jobs.connect)['jobs'][0]
    example.run = lambda:scheduler.execute(dict(value=dict(kind='psd'),config={}),dict(id='owner'))
    return example


def test_signed_observation_refreshes_once_then_yields_to_real_qa(pipeline):
    p = pipeline
    assert not p.run()
    sent = p.poll()['dispatch']
    assert sent['lane']=='orders' and 'Dropbox revision changed' in sent['sent']['evidence']
    assert p.run()
    assert not p.run() # Exact journal version has already been consumed.
    assert p.header()['label']==diagnostics.PSD_STEPS['Queued'] and not p.header()['can_restart']
    p.poll(result=dict(incident=sent['incident'],ok=False))
    p.result['status']='Generating'
    assert p.run()
    assert p.header()['label']==diagnostics.PSD_STEPS['Generating']
    assert not p.poll()['dispatch']
    p.result['status']='Ready'
    assert p.run()
    assert p.header()['label']==diagnostics.PSD_STEPS['Verifying']
    assert not p.poll()['dispatch']
    assert p.run()
    v = prep.read(1)
    assert v['status']=='Awaiting dashboard QA' and v['snapshot']==p.fresh and prep.source_matches(v,p.fresh)
    assert not v['checks'] and not v.get('dashboard_qa') and not v.get('last_failure')
    assert v['history'][-1]['previous_job']==p.saved['snapshot']['job_id']
    assert v['browser']==p.saved['browser'] and v['api_artwork']['asset_id']=='proof'
    assert p.calls==[('enqueue',p.job['id'],'owner'), ('verify','a'*64), ('quality',p.job['id'])]
    assert p.poll()['incidents']==0 and not p.run()
    assert p.header()['percent']==65 and p.header()['state']=='waiting'


def test_blocked_repair_reports_new_evidence_to_codex_once(pipeline):
    p=pipeline
    first=p.poll()['dispatch']
    p.result.update(status='Ready')
    assert p.run()
    p.poll(result=dict(incident=first['incident'],ok=False))
    p.fresh['output']['sha256']='b'*64
    assert p.run()
    failure=p.poll()['dispatch']
    assert failure['incident']!=first['incident'] and failure['sent']['stage']=='PSD recovery'
    assert diagnostics.PSD_FAILURES['snapshot'] in failure['sent']['evidence']
    assert p.header()['state']=='failed' and not p.header()['can_restart']
    p.poll(result=dict(incident=failure['incident'],ok=False))
    assert not p.poll()['dispatch'] and not p.run()
    assert prep.read(1)['snapshot']==p.saved['snapshot'] and len(p.calls)==1


def test_existing_pauses_and_submission_intents_win_even_during_read(pipeline):
    p=pipeline
    p.poll()
    for key, v in [(companion.CONTROL,False),('prodigi_submit_order:99',{}),
                   ('inbox_companion_order:123',dict(blocking=True))]:
        p.sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(key,json.dumps(v)))
        assert not p.run()
        p.sql.execute('DELETE FROM app_settings WHERE key=%s',(key,))
    p.sql.execute("UPDATE edition_orders SET status='completed'")
    assert not p.run()
    p.sql.execute("UPDATE edition_orders SET status='assigned'")
    p.sql.execute("UPDATE auto_edition_onboarding SET replacement=jsonb_build_object('manual_required',true)")
    assert not p.run()
    p.sql.execute("UPDATE auto_edition_onboarding SET replacement=NULL")
    assert not p.calls
    p.result.update(status='Ready')
    assert p.run()
    p.poll()
    def race(*args):
        p.sql.execute("UPDATE app_settings SET value=value||jsonb_build_object('submission',true) WHERE key='prodigi_prepare:1'")
    p.provider.asset=lambda aid: (race() or dict(id=aid,status='ready',url=p.remote['items'][0]['assets'][0]['url']))
    assert not p.run()
    assert prep.read(1)['submission'] and prep.read(1)['snapshot']==p.saved['snapshot']


@pytest.mark.parametrize('change', [dict(hidden=True),dict(submission={}),dict(document_write_intent=True),
    dict(dashboard_qa={'started':True}),dict(merge_pending=True),dict(checks={'final_check':True}),
    dict(fingerprint='wrong'),dict(status='Submitted'),dict(browser={}),dict(write_intent=False)])
def test_no_repair_of_unproven_or_submitted_receipts(example,change):
    assert recovery.eligible(example.saved)
    assert not recovery.eligible(dict(example.saved,**change))


@pytest.mark.parametrize('change', [dict(content_hash='a'*64),dict(file_id='id:replacement'),
                                    dict(product_gid='gid://shopify/Product/333'),dict(revision='1')])
def test_revision_only(example,change):
    example.job['identity']['source'].update(change)
    example.job['id']=recovery.ae.fingerprint(example.job['identity'])
    assert not recovery.same_master(example.saved['snapshot'],example.job)


@pytest.mark.parametrize('change',[dict(status='submitted'),dict(status='paused'),dict(charges=[{}]),dict(issues=['error']),
                                  dict(shipments=[{}]),dict(items=[]),dict(statusHistory=[dict(status='submitted')])])
def test_no_refresh_for_supplier_risk(example,change):
    example.remote.update(change)
    result=recovery.advance(example.saved,example.progress,example.source,None,dict(id='owner'))
    assert result['psd_recovery']['reason']=='supplier' and not example.calls


def test_supplier_checksum_mismatch_and_bounded_backoff(example,monkeypatch):
    p=example
    p.progress.update(job_id=p.job['id'],state='Verifying')
    p.result.update(status='Ready')
    def advance():
        return recovery.advance(p.saved,p.progress,p.source,None,dict(id='owner'))
    monkeypatch.setattr(prodigi_browser,'verify_file',lambda *_:None)
    assert advance()['psd_recovery']['reason']=='supplier'
    monkeypatch.setattr(prodigi_browser,'verify_file',lambda *_:False)
    for i in range(2):
        p.progress=advance()['psd_recovery']
        assert p.progress['state']=='Retry' and p.progress['failures']==i+1
    assert advance()['psd_recovery']['reason']=='read' and not p.calls


def test_psd_failure_and_activity_follow_matching_edition_without_free_text(database):
    jobs,sql = database
    tables(sql)
    sql.execute("INSERT INTO app_settings(key,value) VALUES('orders_auto_jpg:1',%s::jsonb)",
                (json.dumps(dict(allocation_id=1,status='Repairing')),))
    def signal(**fields):
        edition=dict(id='p',detail='Conflicting retained layout. Private data.',**fields)
        return diagnostics.feed(jobs.connect, [], editions=dict(jobs=[edition]))['jobs'][0]
    assert signal(state='running')['stage']=='Preparing PSD'
    assert signal(state='waiting')['stage']=='PSD repair queued'
    failed=signal(state='failed')
    assert failed['state']=='failed' and 'Conflicting retained layout' in failed['order_evidence']
    assert 'Private' not in str(failed)
    for status in ('Needs attention','PSD repair','Needs PSD Repair','Blocked'):
        sql.execute("UPDATE app_settings SET value=jsonb_set(value,'{status}',%s::jsonb)",(json.dumps(status),))
        assert diagnostics.feed(jobs.connect,[])['jobs'][0]['state']=='failed'


def test_offline_desktop_and_unchanged_worker_checkpoints_are_skipped(pipeline):
    p=pipeline
    p.poll()
    p.sql.execute("UPDATE app_settings SET updated_at=now()-interval '3 minutes' WHERE key=%s",(companion.STATE,))
    assert not p.run()
    p.poll()
    assert p.run()
    p.poll()
    p.sql.execute("INSERT INTO auto_edition_jobs(id,payload,actor_id,status) VALUES(%s,'{}','fixture','Queued')",(p.job['id'],))
    p.result.update(status='Ready')
    assert not p.run()
    p.sql.execute("UPDATE auto_edition_jobs SET status='Ready'")
    assert p.run()


def test_only_pre_submission_import_with_exact_secured_hold(example):
    from prodigi_numbered_hold import history
    p=example
    p.remote['status']='paused'
    p.saved['api_artwork']['before']['status']='paused'
    hold=dict(phase='secured', order_id='99', reference='#SC123',lines=['456'],history=history(p.remote))
    assert recovery.supplier(p.saved,p.provider,hold)['id']=='88'
    for change in [dict(phase='ready'),dict(emergency=True),dict(history='old'),dict(lines=['789'])]:
        with pytest.raises(ValueError):
            recovery.supplier(p.saved,p.provider,dict(hold,**change))
