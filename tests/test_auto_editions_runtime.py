from unittest.mock import Mock,patch
import pytest
import auto_editions_runtime as runtime


@pytest.mark.parametrize('failed_stage',['artwork','fulfilment'])
def test_admission_stage_failure_keeps_independent_existing_work_running(failed_stage,caplog):
    import sys
    from types import SimpleNamespace
    events=[]
    def run(stage):
        events.append(stage)
        if stage==failed_stage:raise RuntimeError('private-provider-detail')
    modules={
        'orders_auto_jpg':SimpleNamespace(admit=lambda connect:run('artwork')),
        'orders_automatic':SimpleNamespace(admit=lambda:run('fulfilment')),
        'prodigi_submission':SimpleNamespace(kick=lambda:run('submission')),
    }
    with patch.dict(sys.modules,modules):runtime.admit_orders(Mock())
    assert events==['artwork','fulfilment','submission']
    assert 'stage='+failed_stage in caplog.text and 'kind=RuntimeError' in caplog.text
    assert 'private-provider-detail' not in caplog.text


def test_background_admission_recovers_fulfilment_when_jpg_store_is_unavailable(monkeypatch):
    import orders_automatic as automatic
    from types import SimpleNamespace
    admit=Mock();wake=Mock()
    monkeypatch.setattr(runtime,'enabled',lambda:True)
    monkeypatch.setattr(runtime,'stores',Mock(side_effect=RuntimeError('synthetic store outage')))
    monkeypatch.setattr(runtime,'start_worker',wake)
    monkeypatch.setattr(automatic,'admit',admit)
    monkeypatch.setattr(automatic.threading,'Thread',lambda target,**kwargs:SimpleNamespace(start=target))
    automatic.kick()
    admit.assert_called_once_with();wake.assert_called_once_with()
    assert not automatic._gate.locked()


def test_links_match_shopify_gid_and_numeric_representations_only_for_approved_variant():
    registry=Mock();registry.index.return_value={('gid://shopify/Product/123','gid://shopify/ProductVariant/456')}
    rows=[dict(edition_order_id=7,shopify_product_id=123,variant_id=456),
          dict(edition_order_id=8,shopify_product_id=123,variant_id=999)]
    with patch.object(runtime,'enabled',return_value=True),patch.object(runtime,'stores',return_value=(registry,None)):
        assert runtime.download_links(rows)=={'7':'/auto-editions/download?allocation_id=7#Download JPG'}


def test_changed_source_after_render_blocks_and_discards_unapproved_output():
    jobs=Mock();jobs.claim.return_value=dict(id='first',lease_token='lease',attempts=1,payload={'identity':{'allocation_id':7}})
    assets=Mock();resolver=Mock(side_effect=[({'id':'first','identity':{'allocation_id':7}},assets),({'id':'changed'},assets)])
    with patch.object(runtime,'execute',return_value={'output':{'file_id':'generated'}}):
        assert runtime.run_one(jobs,resolver)
    jobs.finish.assert_called_once_with('first','lease',error_code='source_changed')
    assets.discard_cache.assert_called_once_with('first',{'file_id':'generated'})


def test_output_size_failure_is_not_reported_as_changed_source():
    jobs=Mock();jobs.claim.return_value=dict(id='first',lease_token='lease',attempts=1,payload={'identity':{'allocation_id':7}})
    resolver=Mock(return_value=({'id':'first'},Mock()))
    with patch.object(runtime,'execute',side_effect=runtime.PreparationBlocked('Too large',code='output_too_large')):
        assert runtime.run_one(jobs,resolver)
    jobs.finish.assert_called_once_with('first','lease',error_code='output_too_large')
    jobs.retry.assert_not_called()


def test_preparation_failure_keeps_its_own_error_category():
    jobs=Mock();jobs.claim.return_value=dict(id='first',lease_token='lease',attempts=1,payload={'identity':{'allocation_id':7}})
    with patch.object(runtime,'execute',side_effect=runtime.PreparationBlocked('Review required')):
        runtime.run_one(jobs,Mock(return_value=({'id':'first'},Mock())))
    jobs.finish.assert_called_once_with('first','lease',error_code='preparation_blocked')


def test_scoped_rollout_links_only_verified_units():
    registry=Mock();registry.index.return_value={('gid://shopify/Product/123','gid://shopify/ProductVariant/456'):[7]}
    rows=[dict(edition_order_id=i,shopify_product_id=123,variant_id=456) for i in (7,8)]
    with patch.object(runtime,'enabled',return_value=True),patch.object(runtime,'stores',return_value=(registry,None)):
        assert set(runtime.download_links(rows))=={'7'}


def test_archived_order_listing_does_not_scan_dropbox():
    registry=Mock();registry.index.return_value={('gid://shopify/Product/123','456'):[7]}
    jobs=Mock();jobs.summaries.return_value={'7':{'id':'a'*64,'status':'Ready'}}
    with patch.object(runtime,'enabled',return_value=True),patch.object(runtime,'stores',return_value=(registry,jobs)),patch.object(runtime,'storage') as storage:
        links=runtime.download_links([dict(edition_order_id=7,shopify_product_id=123,variant_id=456)])
        assert links['7'].endswith('#Open JPG') and 'inline=1' in links['7']
        storage.assert_not_called()
