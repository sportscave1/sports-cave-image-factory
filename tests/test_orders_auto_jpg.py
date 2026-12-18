import json
import pytest
from types import SimpleNamespace
from test_auto_editions_jobs import database
import orders_auto_jpg as auto
import auto_editions_runtime as runtime


def tables(sql):
    sql.execute('CREATE TABLE app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now())')
    sql.execute('CREATE TABLE prodigi_dispatch_rows(row_id text,shopify_order_id text,shopify_line_item_id text,edition_number int,prodigi_status text)')
    sql.execute('CREATE TABLE shopify_orders(shopify_order_id text,order_name text,financial_status text,cancelled_at text,raw_json jsonb)')
    sql.execute('CREATE TABLE edition_products(shopify_product_gid text,product_title text)')
    sql.execute('CREATE TABLE auto_edition_onboarding(product_gid text,status text)')
    sql.execute('CREATE TABLE edition_orders(id bigint,shopify_product_gid text,shopify_order_name text,status text,allocation_valid bool,identity_enforced bool,invalidated_at timestamptz,assigned_at timestamptz)')
    sql.execute("INSERT INTO edition_products VALUES('p','Synthetic artwork')")
    sql.execute("INSERT INTO auto_edition_onboarding VALUES('p','Cloud Ready')")
    sql.execute("INSERT INTO edition_orders VALUES(1,'p','#TEST1','assigned',true,true,NULL,now()-interval '1 day')")


def test_only_new_valid_orders_are_automatically_admitted_in_small_batches(database,monkeypatch):
    jobs,sql=database;tables(sql);calls=[]
    mockjobs=SimpleNamespace(enqueue=lambda job,actor:(calls.append((job['id'],actor)) or {'status':'Queued'}))
    monkeypatch.setattr(runtime,'stores',lambda:(None,mockjobs))
    monkeypatch.setattr(runtime,'job_for',lambda allocation:({'id':'job-'+str(allocation)},None))
    assert auto.admit(jobs.connect)==0 # Historical orders are not silently regenerated.
    sql.execute("INSERT INTO edition_orders VALUES(2,'p','#TEST2','assigned',true,true,NULL,now()+interval '1 second'),(3,'p','#TEST3','assigned',false,true,NULL,now()+interval '1 second')")
    assert auto.admit(jobs.connect)==1
    assert calls==[('job-2','orders-auto-jpg')]
    assert auto.admit(jobs.connect)==0 # Thirty-second durable admission throttle.
    sql.execute("SELECT value FROM app_settings WHERE key='orders_auto_jpg:2'")
    assert sql.fetchone()['value']['status']=='Queued'


def test_changed_source_queues_guarded_native_recovery_instead_of_a_terminal_repair(database,monkeypatch):
    import sys
    import orders_automatic as automatic
    from auto_editions_cloud import PreparationBlocked
    jobs,sql=database;tables(sql);calls=[]
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    monkeypatch.setattr(runtime,'stores',lambda:(None,None))
    monkeypatch.setattr(runtime,'job_for',lambda _:(_ for _ in ()).throw(PreparationBlocked('changed',code='source_changed')))
    monkeypatch.setattr(automatic,'owner',lambda:{'id':'admin'})
    monkeypatch.setitem(sys.modules,'orders_source_recovery',SimpleNamespace(request=lambda connect,aid,actor:calls.append((aid,actor['id'])) or True))
    assert auto.admit(jobs.connect)==1
    sql.execute("SELECT value FROM app_settings WHERE key='orders_auto_jpg:1'")
    journal=sql.fetchone()['value']
    assert calls==[(1,'admin')] and journal['status']=='Repairing' and journal['error_code']=='source_changed'


def test_legacy_source_revision_failure_is_rechecked_without_reopening_other_repairs(database,monkeypatch):
    import sys
    import orders_automatic as automatic
    from auto_editions_cloud import PreparationBlocked
    jobs,sql=database;tables(sql)
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    sql.execute("INSERT INTO app_settings(key,value,updated_at) VALUES('orders_auto_jpg:1','{\"status\":\"Repair\"}',now()-interval '1 minute')")
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare_failure:1',json.dumps(dict(active=True,message='Mapping or Dropbox revision changed; prepare and approve again.',last_failure={'error_type':'PreparationBlocked'}))))
    monkeypatch.setattr(runtime,'stores',lambda:(None,None))
    monkeypatch.setattr(runtime,'job_for',lambda _:(_ for _ in ()).throw(PreparationBlocked('changed',code='source_changed')))
    monkeypatch.setattr(automatic,'owner',lambda:{'id':'admin'})
    monkeypatch.setitem(sys.modules,'orders_source_recovery',SimpleNamespace(request=lambda *_:True))
    assert auto.admit(jobs.connect)==1
    sql.execute("SELECT value FROM app_settings WHERE key='orders_auto_jpg:1'")
    assert sql.fetchone()['value']['status']=='Repairing'


def test_blocked_preparation_uses_existing_repair_queue_and_never_sends_to_supplier(database,monkeypatch):
    jobs,sql=database;tables(sql)
    monkeypatch.setattr(runtime,'stores',lambda:(None,None))
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    sql.execute("UPDATE auto_edition_onboarding SET status='Blocked'")
    assert auto.admit(jobs.connect)==1
    sql.execute("SELECT value FROM app_settings WHERE key='orders_auto_jpg:1'")
    assert sql.fetchone()['value']['status']=='Repairing'


@pytest.mark.parametrize('failure',[None,
    dict(active=False,message=auto.SOURCE_CHANGED_MESSAGE,last_failure={'error_type':'PreparationBlocked'}),
    dict(active=True,message='Different failure',last_failure={'error_type':'PreparationBlocked'}),
    dict(active=True,message=auto.SOURCE_CHANGED_MESSAGE,last_failure={'error_type':'ValueError'})])
def test_legacy_repair_does_not_reopen_without_the_exact_active_source_failure(database,monkeypatch,failure):
    jobs,sql=database;tables(sql)
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    sql.execute("INSERT INTO app_settings(key,value,updated_at) VALUES('orders_auto_jpg:1','{\"status\":\"Repair\"}',now()-interval '1 minute')")
    if failure:sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare_failure:1',json.dumps(failure)))
    monkeypatch.setattr(runtime,'stores',lambda:(None,None))
    monkeypatch.setattr(runtime,'job_for',lambda _:pytest.fail('Unrelated repairs must remain stopped.'))
    assert auto.admit(jobs.connect)==0


def test_source_change_requires_the_existing_admin_owner(database,monkeypatch):
    import orders_automatic as automatic
    from auto_editions_cloud import PreparationBlocked
    jobs,sql=database;tables(sql)
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    monkeypatch.setattr(runtime,'stores',lambda:(None,None))
    monkeypatch.setattr(runtime,'job_for',lambda _:(_ for _ in ()).throw(PreparationBlocked('changed',code='source_changed')))
    monkeypatch.setattr(automatic,'owner',lambda:None)
    assert auto.admit(jobs.connect)==1
    sql.execute("SELECT value FROM app_settings WHERE key='orders_auto_jpg:1'")
    assert sql.fetchone()['value']['status']=='Needs review'


def test_orders_header_is_bounded_local_and_exposes_real_status(database,monkeypatch):
    import prodigi_preparation as prep
    from orders_companion_header import snapshot
    jobs,sql=database;tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    sql.execute('INSERT INTO product_upload_desktop VALUES(true,now())')
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare:1',json.dumps(dict(allocation_id=1,status='Checking dashboard QA',snapshot={'order_reference':'#TEST1','product':'Artwork'}))))
    monkeypatch.setattr(prep,'enabled',lambda:True)
    value=snapshot(jobs.connect)
    assert not value.get('unavailable') and value['online']
    assert value['jobs'][0]['state']=='running' and value['jobs'][0]['percent']==75
    assert value['jobs'][0]['title']=='#TEST1 · Artwork'


def test_manual_production_header_tracks_the_exact_item_and_yields_to_shipping(database):
    from orders_companion_header import snapshot
    jobs,sql=database;tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    v=dict(allocation_id=1,status='Needs review',order_id='x',item_id='y',
        production_review=dict(manual_status='in_production',manual_order_id='x',manual_item_id='y',
            manual_handoff='Complete',support_contacted=True),
        submission=dict(confirmed=True,supplier_status='on_hold',artwork_checkpoint=dict(retrieval='failed')),
        supplier_sync=dict(artwork_issue=dict(active=True,kind='artwork_download')))
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare:1',json.dumps(v)))
    job=snapshot(jobs.connect)['jobs'][0]
    assert job['label']=='In production · manually confirmed'
    assert job['state']=='complete' and not job['can_restart']
    v.update(status='Submitted',supplier_sync={})
    v['submission']['supplier_status']='shipped'
    sql.execute("UPDATE app_settings SET value=%s::jsonb WHERE key='prodigi_prepare:1'",(json.dumps(v),))
    assert snapshot(jobs.connect)['jobs'][0]['label']=='Shipped'


def test_orders_header_preserves_production_and_warning(database):
    from orders_companion_header import snapshot
    jobs,sql=database;tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    v=dict(allocation_id=1,status='Submission uncertain',submission=dict(supplier_status='in_production'),supplier_sync=dict(delayed=True))
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',('prodigi_prepare:1',json.dumps(v)))
    job=snapshot(jobs.connect)['jobs'][0]
    assert job['label']=='In production · verify artwork · sync delayed'
    assert job['state']=='failed' and not job['can_restart']


def test_fresh_ready_jpg_bypasses_waiting_cooldown_and_queues_only_once(database,monkeypatch):
    import prodigi_preparation as prep,orders_automatic as automatic
    jobs,sql=database;tables(sql);calls=[]
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    # A just-observed queued file becomes Ready before its 30-second cooldown.
    sql.execute("INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)",(auto.PREFIX+'1',json.dumps(dict(status='Queued'))))
    import auto_editions as ae
    identity=dict(allocation_id=1)
    jobs.enqueue(dict(id=ae.fingerprint(identity),identity=identity),'fixture')
    sql.execute("UPDATE auto_edition_jobs SET status='Ready'")
    monkeypatch.setattr(runtime,'stores',lambda:(None,jobs))
    monkeypatch.setattr(automatic,'owner',lambda:{'id':'owner'})
    monkeypatch.setattr(prep,'request',lambda user,aid:calls.append(aid))
    assert auto.admit(jobs.connect)==1 and calls==[1]
    assert auto.admit(jobs.connect)==0 and calls==[1]

def test_submitted_orders_are_not_waiting_and_obsolete_journal_cannot_override_submission(database,monkeypatch):
    import prodigi_preparation as prep
    from orders_companion_header import snapshot
    jobs,sql=database;tables(sql)
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    for key,value in [('prodigi_prepare:1',dict(allocation_id=1,status='Submitted',snapshot={'order_reference':'#TEST1'})),
                      ('orders_auto_jpg:1',dict(allocation_id=1,status='Repair'))]:
        sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(key,json.dumps(value)))
    monkeypatch.setattr(prep,'enabled',lambda:True)
    value=snapshot(jobs.connect)
    assert not value.get('unavailable') and value['waiting']==0
    assert value['jobs'][0]['label']=='Submitted' and value['jobs'][0]['state']=='complete' and not value['jobs'][0]['can_restart']


def test_legacy_certificate_artwork_journal_is_not_admitted_or_displayed_as_waiting(database,monkeypatch):
    import prodigi_preparation as prep
    from orders_companion_header import snapshot
    jobs,sql=database;tables(sql)
    sql.execute('ALTER TABLE edition_orders ADD COLUMN shopify_order_id text,ADD COLUMN shopify_line_item_id text')
    sql.execute("UPDATE edition_orders SET shopify_order_id='gid://shopify/Order/123',shopify_line_item_id='456'")
    sql.execute('CREATE TABLE product_upload_desktop(singleton bool,seen_at timestamptz)')
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    frame=dict(id=4503599627370497,source_kind='framed_certificate',shopify_order_id='gid://shopify/Order/123',shopify_line_item_id='gid://shopify/LineItem/456')
    for key,value in [('certificate_frame_unit:'+str(frame['id']),frame),('orders_auto_jpg:1',dict(allocation_id=1,status='Waiting'))]:
        sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',(key,json.dumps(value)))
    monkeypatch.setattr(runtime,'stores',lambda:(None,None))
    monkeypatch.setattr(prep,'enabled',lambda:True)
    assert auto.admit(jobs.connect)==0
    view=snapshot(jobs.connect)
    assert not view.get('unavailable') and view['waiting']==0 and view['jobs']==[]

def test_provider_failure_rotates_one_unit_and_admits_other_paid_units(database,monkeypatch,caplog):
    jobs,sql=database;tables(sql);calls=[]
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    sql.execute("INSERT INTO edition_orders SELECT n,'p','#TEST'||n,'assigned',true,true,NULL,now() FROM generate_series(2,4) n")
    def resolve(aid):
        if aid==1:raise RuntimeError('private-provider-detail')
        return {'id':'job-'+str(aid)},None
    monkeypatch.setattr(runtime,'job_for',resolve)
    monkeypatch.setattr(runtime,'stores',lambda:(None,SimpleNamespace(enqueue=lambda job,actor:(calls.append(job['id']) or {'status':'Queued'}))))
    assert auto.admit(jobs.connect)==3
    assert calls==['job-2','job-3']
    sql.execute("SELECT value FROM app_settings WHERE key='orders_auto_jpg:1'")
    retry=sql.fetchone()['value']
    assert retry['status']=='Retrying' and retry['error_type']=='RuntimeError'
    assert 'private-provider-detail' not in caplog.text and 'private-provider-detail' not in json.dumps(retry)
    assert auto.admit(jobs.connect)==1 and calls==['job-2','job-3','job-4']


def test_fulfilment_dependency_failure_does_not_block_next_artwork(database,monkeypatch):
    import prodigi_preparation as prep,orders_automatic as automatic,auto_editions as ae
    jobs,sql=database;tables(sql);calls=[]
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,to_jsonb(%s::text))',(auto.SINCE,'2020-01-01T00:00:00Z'))
    sql.execute("INSERT INTO edition_orders VALUES(2,'p','#TEST2','assigned',true,true,NULL,now())")
    identity={'allocation_id':1}
    jobs.enqueue({'id':ae.fingerprint(identity),'identity':identity},'fixture')
    sql.execute("UPDATE auto_edition_jobs SET status='Ready'")
    monkeypatch.setattr(runtime,'stores',lambda:(None,SimpleNamespace(enqueue=lambda job,actor:(calls.append(job['id']) or {'status':'Queued'}))))
    monkeypatch.setattr(runtime,'job_for',lambda aid:({'id':'job-'+str(aid)},None))
    monkeypatch.setattr(automatic,'owner',lambda:{'id':'fixture'})
    monkeypatch.setattr(prep,'request',lambda *args:(_ for _ in ()).throw(ConnectionError('synthetic outage')))
    assert auto.admit(jobs.connect)==2 and calls==['job-2']
    sql.execute("SELECT value FROM app_settings WHERE key='orders_auto_jpg:1'")
    assert sql.fetchone()['value']['status']=='Retrying'
