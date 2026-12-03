"""Allocated-order source recovery, with synthetic assets and disposable SQL."""
from copy import deepcopy
import json
import pytest
import auto_editions as ae
import orders_source_recovery as recovery
from tests.test_auto_editions_api import ADMIN,VA
from tests.test_auto_editions_reset import design,selected
from tests.test_auto_editions_discovery import PID,asset,store,database,pglite_database


@pytest.fixture
def order(design):
    d,sql,_,old=design
    sql.execute('CREATE TABLE IF NOT EXISTS app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz DEFAULT now())')
    sql.execute('''CREATE TABLE edition_orders(id bigint PRIMARY KEY,shopify_product_gid text,status text,
        allocation_valid boolean,identity_enforced boolean,invalidated_at timestamptz,cancelled_at timestamptz,
        duplicate_allocation_warning boolean,shopify_order_id text,shopify_line_item_id text)''')
    sql.execute("INSERT INTO edition_orders VALUES(1,%s,'assigned',true,true,NULL,NULL,false,'order-1','line-1')",(PID,))
    sql.execute('UPDATE auto_edition_onboarding SET priority=0 WHERE product_gid=%s',(PID,))
    live=asset(rev='a2')
    sql.execute('UPDATE auto_edition_source_inventory SET metadata=%s::jsonb WHERE file_id=%s',(json.dumps(live),live['id']))
    return d,sql,old,live


def protected(sql):
    result={}
    for table in ('edition_orders','edition_allocations','synthetic_certificates','product_psd_mappings','app_settings',
                  'auto_edition_preparations','auto_edition_layouts'):
        sql.execute('SELECT * FROM '+table);result[table]=deepcopy(sql.fetchall())
    sql.execute('SELECT product_gid,priority FROM auto_edition_onboarding WHERE product_gid<>%s ORDER BY product_gid',(PID,))
    result['other_queue_rows']=deepcopy(sql.fetchall())
    return result


@pytest.mark.parametrize('content_changed',[False,True])
def test_deferred_design_with_an_active_order_queues_one_pinned_native_replacement(order,content_changed):
    d,sql,old,live=order
    if content_changed:
        live['content_hash']='b'*64
        sql.execute('UPDATE auto_edition_source_inventory SET metadata=%s::jsonb WHERE file_id=%s',(json.dumps(live),live['id']))
    before=protected(sql);old_row=selected(sql)
    assert recovery.request(d.connect,1,ADMIN,metadata_reader=lambda _:deepcopy(live))
    row=selected(sql);pending=row['replacement'];request_id=pending['id']
    assert row['priority']==10 and pending['stage']=='Queued'
    assert pending['source']==ae.source_identity(PID,live) and pending['updated_source']==pending['source']
    for key in ('source','preparation_hash','status','file_id'):
        assert row[key]==old_row[key] # Never approve or replace the old generation early.
    assert recovery.request(d.connect,1,ADMIN,metadata_reader=lambda _:deepcopy(live))
    claim=d.queue.claim('native-host')
    assert claim['replacement']['id']==request_id and claim['source']==pending['source']
    assert recovery.request(d.connect,1,ADMIN,metadata_reader=lambda _:deepcopy(live))
    assert selected(sql)['replacement']['id']==request_id
    assert d.queue.claim('another-host') is None
    sql.execute("SELECT count(*) AS n FROM auto_edition_onboarding_audit WHERE product_gid=%s AND event='reset_queued'",(PID,))
    assert sql.fetchone()['n']==1 and protected(sql)==before


@pytest.mark.parametrize('change',['invalid','unenforced','invalidated','cancelled','duplicate','fulfilled',
    'wrong_file','unapproved_location','unchanged_source','stale_inventory','owned','manual','cancelling',
    'other_pending_source','missing_source','frame','supplier_preparation'])
def test_changed_or_ineligible_work_never_promotes_or_replaces_a_design(order,change):
    d,sql,_,live=order
    if change=='invalid':sql.execute('UPDATE edition_orders SET allocation_valid=false')
    if change=='unenforced':sql.execute('UPDATE edition_orders SET identity_enforced=false')
    if change=='invalidated':sql.execute('UPDATE edition_orders SET invalidated_at=now()')
    if change=='cancelled':sql.execute('UPDATE edition_orders SET cancelled_at=now()')
    if change=='duplicate':sql.execute('UPDATE edition_orders SET duplicate_allocation_warning=true')
    if change=='fulfilled':sql.execute("UPDATE edition_orders SET status='fulfilled'")
    if change=='wrong_file':live['id']='id:other'
    if change=='unapproved_location':live['path_display']='/Unapproved/New Art.psd'
    if change=='unchanged_source':live.update(asset())
    if change=='stale_inventory':sql.execute('UPDATE auto_edition_source_inventory SET metadata=%s::jsonb',(json.dumps(asset()),))
    if change=='owned':sql.execute("UPDATE auto_edition_onboarding SET lease_until=now()+interval '45 minutes' WHERE product_gid=%s",(PID,))
    if change=='manual':sql.execute('UPDATE auto_edition_onboarding SET replacement=%s::jsonb WHERE product_gid=%s',(json.dumps({'manual_required':True}),PID))
    if change=='cancelling':sql.execute('UPDATE auto_edition_onboarding SET reset_cancellation=%s::jsonb WHERE product_gid=%s',(json.dumps({'stage':'Cancelling'}),PID))
    if change=='other_pending_source':sql.execute('UPDATE auto_edition_onboarding SET replacement=%s::jsonb WHERE product_gid=%s',(json.dumps({'stage':'Queued','updated_source':ae.source_identity(PID,asset(rev='a3'))}),PID))
    if change=='missing_source':sql.execute('UPDATE auto_edition_onboarding SET source=NULL WHERE product_gid=%s',(PID,))
    if change=='frame':sql.execute("INSERT INTO app_settings(key,value) VALUES('certificate_frame_unit:42','{\"shopify_order_id\":\"order-1\",\"shopify_line_item_id\":\"line-1\"}')")
    if change=='supplier_preparation':sql.execute("INSERT INTO app_settings(key,value) VALUES('prodigi_prepare:1','{\"status\":\"Submitted\"}')")
    before=deepcopy(selected(sql));kept=protected(sql)
    assert recovery.request(d.connect,1,ADMIN,metadata_reader=lambda _:deepcopy(live)) is False
    assert selected(sql)==before and protected(sql)==kept


@pytest.mark.parametrize('change',['mapping','allocation','hold'])
def test_metadata_lookup_race_cannot_change_the_selected_order_or_source(order,change):
    d,sql,_,live=order
    def read(_):
        if change=='mapping':sql.execute("UPDATE product_psd_mappings SET dropbox_file_id='id:changed'")
        if change=='allocation':sql.execute('UPDATE edition_orders SET cancelled_at=now()')
        if change=='hold':
            sql.execute('CREATE TABLE product_upload_mapping_holds(product_gid text,file_id text)')
            sql.execute('INSERT INTO product_upload_mapping_holds VALUES(%s,%s)',(PID,live['id']))
        return deepcopy(live)
    before=deepcopy(selected(sql))
    assert recovery.request(d.connect,1,ADMIN,metadata_reader=read) is False
    assert selected(sql)==before


@pytest.mark.parametrize('actor',[None,VA])
def test_source_recovery_requires_existing_administrator_authority(order,actor):
    d,sql,_,_=order;before=deepcopy(selected(sql))
    with pytest.raises(PermissionError):
        recovery.request(d.connect,1,actor,metadata_reader=lambda _:pytest.fail('No source read without authority.'))
    assert selected(sql)==before
