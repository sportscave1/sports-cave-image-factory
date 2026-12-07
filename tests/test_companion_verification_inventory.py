"""Phase-4 provider boundaries: synthetic bytes, no live Dropbox calls."""
import importlib.util
from pathlib import Path
from unittest.mock import Mock
import pytest
import auto_editions as ae
import auto_editions_bulk as bulk
import auto_editions_asset_cache as cache
from auto_editions_cloud import DropboxAssets
from tests.companion_phase4_fixture import Provider,preparation


@pytest.fixture
def setup(tmp_path,monkeypatch):
    spec=importlib.util.spec_from_file_location('isolated_dropbox',Path(__file__).parents[1]/'dropbox_integration.py')
    integration=importlib.util.module_from_spec(spec);spec.loader.exec_module(integration)
    provider=Provider();adapter=provider.integration(integration)
    storage=DropboxAssets('synthetic',adapter);record=preparation(tmp_path,count=5)
    monkeypatch.setattr(cache,'prepared_assets',cache.AssetCache())
    monkeypatch.setattr(bulk,'_verified_files',bulk.OrderedDict())
    return record,storage,provider,integration,tmp_path


def publish(setup):
    record,storage,provider,integration,root=setup
    record['receipts']=storage.publish_preparation(record['manifest'],root)
    return record,storage,provider,integration,root


def test_publication_and_verification_remove_duplicate_requests_without_changing_bytes(setup):
    record,storage,p,_,root=publish(setup)
    assert p.calls=={'listing':1,'upload':6} and p.peak<=3
    before={path.name:ae.file_hash(path) for path in root.glob('*.png')}
    bulk.validate_files(record,storage)
    assert p.calls=={'listing':2,'upload':6} # no metadata or re-download
    assert {path.name:ae.file_hash(path) for path in root.glob('*.png')}==before
    for name in before:assert p.data[storage.path(record['hash'],name)]==(root/name).read_bytes()
    storage.publish_preparation(record['manifest'],root)
    assert p.calls['upload']==6 and p.calls['metadata']==0


def test_cold_cache_still_downloads_and_validates_every_asset(setup,monkeypatch):
    record,storage,p,_,_=publish(setup)
    monkeypatch.setattr(cache,'prepared_assets',cache.AssetCache())
    bulk.validate_files(record,storage)
    assert p.calls['download']==6 and p.calls['metadata']==0 and p.calls['listing']==2
    bulk.validate_files(record,storage)
    assert p.calls['download']==6 and p.calls['listing']==3


def test_partial_listing_falls_back_only_for_missing_entries(setup):
    record,storage,p,_,_=publish(setup);p.partial=True
    bulk.validate_files(record,storage)
    assert p.calls['metadata']==5 and p.calls['download']==0


@pytest.mark.parametrize('fault',['revision','id','size','hash','path','missing','duplicate'])
def test_fresh_inventory_rejects_changed_receipts_even_with_warm_cache(setup,fault):
    record,storage,p,_,_=publish(setup);bulk.validate_files(record,storage)
    path=storage.path(record['hash'],'number-2.png');meta=p.records[path]
    if fault=='revision':meta['rev']='changed'
    if fault=='id':meta['id']='id:changed'
    if fault=='size':meta['size']+=1
    if fault=='hash':meta['content_hash']='0'*64
    if fault=='path':meta['path_display']='/wrong/place.png'
    if fault=='missing':del p.records[path]
    if fault=='duplicate':
        listing=storage.integration.list_folder_page
        storage.integration.list_folder_page=lambda *a,**kw:{**listing(*a,**kw),'entries':list(p.records.values())+[meta]}
    with pytest.raises(ValueError):bulk.validate_files(record,storage)


def test_inventory_outage_does_not_trust_cached_receipts(setup):
    record,storage,p,_,_=publish(setup);bulk.validate_files(record,storage)
    storage.integration.list_folder_page=Mock(side_effect=TimeoutError('synthetic outage'))
    with pytest.raises(TimeoutError):bulk.validate_files(record,storage)


def test_corrupt_disposable_cache_is_discarded_and_refetched(setup):
    record,storage,p,_,_=publish(setup)
    digest=record['manifest']['master']['sha256'];cache.prepared_assets.entries[digest].write_bytes(b'corrupt')
    bulk.validate_files(record,storage)
    assert p.calls['download']==1
