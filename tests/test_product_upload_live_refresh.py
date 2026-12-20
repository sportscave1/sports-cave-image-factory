from uuid import uuid4
from unittest.mock import Mock
import pytest

from test_product_upload_staff_queue import store, database
from product_upload_live_refresh import checked_product, queue_update, check_master
from product_upload_intake import Intakes
from product_upload_staff_mapping import arm, handoff_snapshot, package
import product_upload_staff_queue as queue
from psd_directory import ROOT

PID = 'gid://shopify/Product/123'
SOURCE = {'.tag':'file','id':'id:master','rev':'abcdef','name':'Test.psd',
          'content_hash':'a'*64,'size':450,'path_display':ROOT+'/Test.psd'}
PRODUCT = dict(images=[dict(url='old')],shopify_product_id=PID, title='Test', tags=['SC_SPORT_GOLF'],
               online_store_url='https://shop.invalid/test', status='ACTIVE')


@pytest.mark.parametrize('changes', [dict(status='DRAFT'), dict(shopify_product_id='wrong'),
                                    dict(tags=[]),dict(tags=['SC_SPORT_GOLF','SC_SPORT_NBA'])])
def test_unsafe_target(changes):
    with pytest.raises(ValueError):
        checked_product(SOURCE, PID, dict(PRODUCT, **changes))


def test_changed_master():
    provider = Mock()
    provider.metadata_if_present.return_value = dict(SOURCE, rev='bbbb')
    with pytest.raises(ValueError):
        check_master(provider, dict(source=SOURCE))


@pytest.mark.parametrize('size',[450,1270550304,2**31])
def test_update_reuses_desktop_queue_and_pins_target(store,monkeypatch,size):
    provider = Mock()
    provider.metadata_if_present.return_value=dict(SOURCE,size=size)
    monkeypatch.setattr('product_upload_services.Dropbox',lambda:provider)
    monkeypatch.setattr('shopify_sync.fetch_product_by_shopify_id',lambda pid:PRODUCT)
    monkeypatch.setattr('os_accounts.is_admin',lambda user:True)
    monkeypatch.setattr('os_accounts.can_access_page',lambda user,page:True)
    with store() as conn, conn.cursor() as cur:
        cur.execute('CREATE TABLE product_upload_intakes(id uuid PRIMARY KEY,actor_id text,mode text,data jsonb,updated_at timestamptz DEFAULT now())')
        cur.execute('CREATE TABLE IF NOT EXISTS product_psd_mappings(shopify_product_gid text,dropbox_file_id text,file_path text)')
        cur.execute('INSERT INTO product_psd_mappings(shopify_product_gid,dropbox_file_id,file_path) VALUES(%s,%s,%s)',(PID,SOURCE['id'],SOURCE['path_display']))
        cur.execute('INSERT INTO product_upload_staff_jobs(id,stage,source_id,source_rev,title) VALUES(%s,6,%s,%s,%s)',(uuid4(),SOURCE['id'],SOURCE['rev'],'Old'))
    token=queue.pair(dict(id='desktop'))
    def submit():
        return queue_update(dict(id='requester'),SOURCE['id'],SOURCE['rev'],str(uuid4()))
    first=submit()
    assert first['job']==submit()['job']
    job=queue.desktop_tick(token)
    assert str(job['id'])==first['job'] and job['sport']=='Golf'
    row=Intakes(store).read(str(job['intake_id']),'desktop')
    assert row['data']['source']['size']==size
    assert row['mode']=='UPDATE' and row['data']['metadata']['shopify_product_id']==PID
    assert row['data']['design_review']['decision']=='approved'
    receipt=package(job['id'],row,dict(export_fingerprint='a'),dict(folder_path='/out',files=[]),{})
    assert arm(store,str(row['id']),'desktop',receipt)
    assert handoff_snapshot(store,job)[1]['target']==PID
    assert queue.list_jobs('requester')['jobs'][0]['stage']==1
    from product_upload_identity import tag
    product = dict(PRODUCT,tags=[tag(row['id']),receipt['ready_tag']])
    monkeypatch.setattr('shopify_sync.fetch_catalog_page',lambda **kw:dict(products=[product]))
    monkeypatch.setattr('product_upload_mapping.read_edition',lambda *args:True)
    monkeypatch.setattr('os_accounts.DEFAULT_STORE.get_user',lambda uid:dict(id=uid))
    monkeypatch.setattr('os_accounts.can_attach_missing_psd',lambda actor:True)
    monkeypatch.setattr('product_upload_mapping.Mapping.map',lambda *a,**kw:pytest.fail('No remapping'))
    queue.advance(job['id'],'desktop',5)
    queue.verify(job)
    assert queue.list_jobs('requester')['jobs'][0]['stage']==5
    product['images']=[dict(url='new')]
    queue.verify(job)
    assert queue.list_jobs('requester')['jobs'][0]['label']=='Product images updated'


@pytest.mark.parametrize('size',[None,'500',39,2**31+1])
def test_refresh_rejects_invalid_or_oversized_master(monkeypatch,size):
    provider=Mock()
    provider.metadata_if_present.return_value=dict(SOURCE,size=size)
    monkeypatch.setattr('product_upload_services.Dropbox',lambda:provider)
    monkeypatch.setattr('os_accounts.is_admin',lambda user:True)
    monkeypatch.setattr('os_accounts.can_access_page',lambda user,page:True)
    with pytest.raises(ValueError,match='2 GiB'):
        queue_update(dict(id='requester'),SOURCE['id'],SOURCE['rev'],str(uuid4()))
