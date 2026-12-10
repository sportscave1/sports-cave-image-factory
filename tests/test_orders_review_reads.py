"""Independent review inputs overlap; no app, provider, or database is started."""
import threading,time
import pytest
import orders_display_reads as reads


def test_four_independent_reads_overlap_and_full_panel_uses_fresh_qa(monkeypatch):
    import supabase_backend as db,orders_page,orders_prodigi_grid as grid
    barrier=threading.Barrier(4)
    completed=[]
    def ready(name,value):
        barrier.wait(timeout=3)
        completed.append(name)
        return value
    monkeypatch.setattr(reads,'review_row',lambda row:row)
    monkeypatch.setattr(reads,'_review_state',lambda *a:ready('qa',({'1':{'checks':'fresh'}},{'flag':{'blocking':True}})))
    monkeypatch.setattr(reads,'payload',lambda *a,**k:ready('siblings',[{'id':'allocation:2','details_loaded':False}]))
    monkeypatch.setattr(reads,'download_links',lambda *a:ready('jpg',{'1':'/proof'}))
    monkeypatch.setattr(db,'_run_read_operation',lambda *a: (ready('mapping',{'product':'current'}),{}))
    seen=[]
    def display(rows,**kwargs):
        if 'resources' in kwargs:seen.append(kwargs['resources'])
        return rows
    monkeypatch.setattr(orders_page,'_display_rows',display)
    def present(rows,display,statuses,**kwargs):
        assert statuses=={'1':{'checks':'fresh'}}
        assert kwargs['inbox_flags']=={'flag':{'blocking':True}}
        return [{'id':'allocation:1','review':{'items':['fresh QA']}}]
    monkeypatch.setattr(grid,'payload_rows',present)
    result=reads.review_group([{'edition_order_id':1},{'edition_order_id':2}],
        'allocation:1',permitted=True)
    assert set(completed)=={'qa','siblings','jpg','mapping'}
    assert seen==[({'product':'current'},{'1':'/proof'})]
    assert result[0]['details_loaded'] is True and result[0]['review']['items']==['fresh QA']
    assert result[1]['details_loaded'] is False


def test_resource_failure_drains_every_job_before_return(monkeypatch):
    import supabase_backend as db,orders_page,orders_prodigi_grid as grid
    done=threading.Event()
    monkeypatch.setattr(reads,'review_row',lambda row:row)
    monkeypatch.setattr(reads,'_review_state',lambda *a:({},{}))
    monkeypatch.setattr(orders_page,'_display_rows',lambda rows,**kw:rows)
    def failed(*a):raise RuntimeError('Synthetic mapping failure')
    monkeypatch.setattr(db,'_run_read_operation',failed)
    def links(*a):
        time.sleep(.02);done.set();return {}
    monkeypatch.setattr(reads,'download_links',links)
    monkeypatch.setattr(grid,'payload_rows',lambda *a,**kw:[{'id':'allocation:1','details_loaded':False,'review':{}}])
    result=reads.review_group([{'edition_order_id':1}],'allocation:1',permitted=True)
    assert done.is_set()
    assert result[0]['details_loaded'] is False and result[0]['details_error']
    assert not result[0]['review'].get('items')


def test_thumbnail_uses_exact_revision_and_closes_stream(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from auto_editions_cloud import DropboxAssets,PreparationBlocked
    output={'file_id':'id:synthetic','revision':'abc','bytes':40000000}
    actual={'id':'id:synthetic','rev':'abc','size':40000000,
        'path_display':'/Sportscave Team Folder/03_ASSETS/Auto Editions/Generated JPGs/synthetic.jpg'}
    stream=Mock();stream.iter_content.return_value=[b'small-thumbnail']
    client=Mock();client.files_get_thumbnail.return_value=(actual,stream)
    sdk=SimpleNamespace(files=SimpleNamespace(ThumbnailFormat=str,ThumbnailSize=str,ThumbnailMode=str))
    integration=SimpleNamespace(_dropbox_sdk=lambda:sdk,team_space_client=lambda _:client,_metadata_to_dict=lambda value:value)
    assets=DropboxAssets('synthetic',integration)
    monkeypatch.setattr(assets,'verify_output',lambda _:pytest.fail('Thumbnail metadata already verifies the archive'))
    assert assets.output_preview(output)==b'small-thumbnail'
    client.files_get_thumbnail.assert_called_once_with('id:synthetic',format='jpeg',size='w1024h768',mode='bestfit')
    client.files_download.assert_not_called()
    stream.close.assert_called_once()
    actual['rev']='changed'
    with pytest.raises(PreparationBlocked,match='unavailable or changed'):assets.output_preview(output)
    assert stream.close.call_count==2


def test_thumbnail_rejects_oversized_content_and_changed_archive(monkeypatch):
    from unittest.mock import Mock
    from auto_editions_cloud import DropboxAssets,PreparationBlocked
    import dropbox_integration
    assets=DropboxAssets('synthetic',dropbox_integration)
    output={'file_id':'id:synthetic','revision':'abc','bytes':40000000,'dropbox_content_hash':'expected'}
    stream=Mock();stream.iter_content.return_value=[b'x'*(4*1024*1024+1)]
    metadata={'id':'id:synthetic','rev':'abc','size':40000000,'content_hash':'expected',
        'path_display':'/Sportscave Team Folder/03_ASSETS/Auto Editions/Generated JPGs/synthetic.jpg'}
    client=Mock();client.files_get_thumbnail.return_value=(metadata,stream)
    monkeypatch.setattr(assets,'verify_output',lambda _: {'id':'id:synthetic'})
    monkeypatch.setattr(dropbox_integration,'team_space_client',lambda _:client)
    monkeypatch.setattr(dropbox_integration,'_metadata_to_dict',lambda value:value)
    with pytest.raises(PreparationBlocked,match='transfer limit'):assets.output_preview(output)
    stream.close.assert_called_once()
    for field,value in [('rev','changed'),('size',1),('content_hash','changed'),('path_display','/outside/synthetic.jpg')]:
        original=metadata[field];metadata[field]=value
        with pytest.raises(PreparationBlocked):assets.output_preview(output)
        metadata[field]=original
    assert stream.close.call_count==5



def test_preview_route_never_downloads_original_and_rechecks_access(tmp_path,monkeypatch):
    import asyncio,io
    from unittest.mock import AsyncMock,Mock
    from starlette.requests import Request
    from PIL import Image
    import auto_editions_api as api,orders_preview
    from auto_editions_cloud import DropboxAssets
    image=io.BytesIO();Image.new('RGB',(800,600),'red').save(image,format='JPEG')
    assets=DropboxAssets('synthetic',None)
    reader=Mock(return_value=image.getvalue());monkeypatch.setattr(assets,'output_preview',reader)
    monkeypatch.setattr(assets,'output_response',lambda *_:pytest.fail('No original transfer for preview'))
    monkeypatch.setattr(orders_preview.tempfile,'gettempdir',lambda:str(tmp_path))
    row={'status':'Ready','result':{'retained':True,'output':{'sha256':'a'*64}}}
    current=AsyncMock(side_effect=[({'id':'synthetic'},{'id':'a'*64},assets,row),({'id':'a'*64},assets,row)])
    monkeypatch.setattr(api,'stored_current',current)
    monkeypatch.setattr(api.runtime,'stores',lambda:(None,Mock()))
    request=Request({'type':'http','method':'GET','path':'/file','scheme':'https',
        'query_string':b'preview=1&allocation_id=1&job_id='+b'a'*64,'headers':[]})
    response=asyncio.run(api.download(request))
    assert response.status_code==200 and current.await_count==2
    assert 'orders_preview' in response.headers['server-timing']
    with Image.open(response.path) as small:assert max(small.size)<=1000
    # Cached pixels do not allow a revoked account through the initial fence.
    denied=AsyncMock(side_effect=PermissionError('Access revoked'))
    monkeypatch.setattr(api,'stored_current',denied);reader.reset_mock()
    assert asyncio.run(api.download(request)).status_code==403
    reader.assert_not_called()


def test_preview_does_not_serve_pixels_if_access_is_revoked_during_transfer(tmp_path,monkeypatch):
    import asyncio,io
    from unittest.mock import AsyncMock,Mock
    from starlette.requests import Request
    from PIL import Image
    import auto_editions_api as api,orders_preview
    from auto_editions_cloud import DropboxAssets
    image=io.BytesIO();Image.new('RGB',(50,50),'red').save(image,format='JPEG')
    assets=DropboxAssets('synthetic',None)
    monkeypatch.setattr(assets,'output_preview',Mock(return_value=image.getvalue()))
    monkeypatch.setattr(orders_preview.tempfile,'gettempdir',lambda:str(tmp_path))
    row={'status':'Ready','result':{'retained':True,'output':{'sha256':'b'*64}}}
    monkeypatch.setattr(api,'stored_current',AsyncMock(side_effect=[({'id':'synthetic'},{'id':'a'*64},assets,row),PermissionError('Access revoked')]))
    monkeypatch.setattr(api.runtime,'stores',lambda:(None,Mock()))
    request=Request({'type':'http','method':'GET','path':'/file','scheme':'https',
        'query_string':b'preview=1&allocation_id=1&job_id='+b'a'*64,'headers':[]})
    assert asyncio.run(api.download(request)).status_code==403
    assert not orders_preview.cached('b'*64).is_file()


def test_review_has_bounded_admission_even_when_listing_slots_are_busy(monkeypatch):
    import orders_feed as feed
    listings=threading.BoundedSemaphore(2);reviews=threading.BoundedSemaphore(1)
    monkeypatch.setattr(feed,'_page_builders',listings)
    monkeypatch.setattr(feed,'_review_builders',reviews)
    monkeypatch.setattr(feed,'_read_page_window',lambda *a,**kw:kw.get('purpose','refresh'))
    assert listings.acquire(False) and listings.acquire(False)
    with pytest.raises(feed.OrdersBusy):feed.page_window({},'')
    assert feed.page_window({},'',purpose='review')=='review'
    # Independent admission is bounded, and both success/failure release it.
    assert reviews.acquire(False)
    with pytest.raises(feed.OrdersBusy):feed.page_window({},'',purpose='review')
    reviews.release()
    def failed(*a,**kw):raise ValueError('Synthetic failed read')
    monkeypatch.setattr(feed,'_read_page_window',failed)
    with pytest.raises(ValueError):feed.page_window({},'',purpose='review')
    assert reviews.acquire(False)
    reviews.release();listings.release();listings.release()


def test_identical_inflight_review_reads_share_work_but_never_cache_completed_state(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import orders_feed as feed
    started=threading.Event();release=threading.Event();joined=threading.Event();calls=[]
    class ObservedFuture(feed.Future):
        def result(self,*a,**kw):
            joined.set();return super().result(*a,**kw)
    monkeypatch.setattr(feed,'Future',ObservedFuture)
    def read(*a,**kw):
        calls.append(a);started.set();assert release.wait(3)
        return {'rows':[{'status':len(calls)}]}
    monkeypatch.setattr(feed,'_read_page_window',read)
    monkeypatch.setattr(feed,'_review_builders',threading.BoundedSemaphore(2))
    monkeypatch.setattr(feed,'_review_pending',{})
    with ThreadPoolExecutor(3) as pool:
        first=pool.submit(feed.page_window,{'id':'synthetic'},'',purpose='review')
        assert started.wait(3)
        second=pool.submit(feed.page_window,{'id':'synthetic'},'',purpose='review')
        assert joined.wait(3)
        release.set();one=first.result(3);two=second.result(3)
    assert len(calls)==1 and one==two
    one['rows'][0]['status']='mutated'
    assert two['rows'][0]['status']==1
    assert not feed._review_pending
    assert feed.page_window({'id':'synthetic'},'',purpose='review')['rows'][0]['status']==2
