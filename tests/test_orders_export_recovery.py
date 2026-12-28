from copy import deepcopy
from types import SimpleNamespace
import pytest
import auto_editions as ae
import auto_editions_cloud as cloud
import auto_editions_final_export as export
import orders_export_recovery as recovery
from test_auto_editions_cloud import prepared
from test_auto_editions_jobs import database
from test_prodigi_preparation import store


@pytest.fixture
def failed(store,tmp_path,monkeypatch):
    monkeypatch.setattr('auto_editions_resolution.supplier_reference',lambda *a:dict(sku='TEST-SKU',printable_mm=[20,10],recommended_ppi=300))
    monkeypatch.setattr('auto_editions_preparation_geometry.quality_references',lambda:{})
    base=cloud.confirmed_job(*prepared(tmp_path));job=export.bind(base,{'variant_title':'Black / XL'})
    value=dict(allocation_id=42,status='Needs review',message=recovery.MESSAGE,
        snapshot=dict(job_id=base['id'],identity=base['identity'],number=2,total=2,output=dict(sha256='a'*64)),
        browser=dict(verified=True),api_artwork=dict(phase='verified',quality=dict(blockers=['Final print JPG resolution is below the supplier recommendation.'])))
    record=dict(status='Queued',result=None);calls=[]
    jobs=SimpleNamespace(enqueue=lambda j,actor:calls.append((deepcopy(j),actor)) or record)
    monkeypatch.setattr(recovery.prep,'connect',store)
    monkeypatch.setattr(recovery.prep,'require_user',lambda _:None)
    monkeypatch.setattr('auto_editions_runtime.job_for',lambda _:(job,None))
    monkeypatch.setattr('auto_editions_runtime.stores',lambda:(None,jobs))
    resets=[];monkeypatch.setattr('prodigi_reset.reset_order',lambda *a,expected_export:resets.append((a,expected_export)))
    return value,job,record,calls,resets


def test_recovery_waits_for_new_verified_export_then_uses_existing_guarded_reset(failed):
    value,job,record,calls,resets=failed
    assert recovery.recover(value,{'id':'owner'})['state']=='Queued' and not resets
    record.update(status='Ready',result=dict(dimensions=job['final_export']['dimensions']))
    assert recovery.recover(value,{'id':'owner'})['state']=='Replacement queued'
    assert resets==[(({'id':'owner'},42),(value,job['id']))]
    assert all(j['number']==2 and j['total']==2 and j['preparation_hash']==job['preparation_hash'] for j,_ in calls)


@pytest.mark.parametrize('changed',['submitted','unverified','source','number','other_quality','size'])
def test_recovery_never_overwrites_submitted_unknown_or_changed_artwork(failed,changed):
    value,job,record,calls,resets=failed
    if changed=='submitted':value['submission']={'confirmed':True}
    if changed=='unverified':value['browser']['verified']=False
    if changed=='source':job['identity']['source']['revision']='changed'
    if changed=='number':job['number']=1
    if changed=='other_quality':value['api_artwork']['quality']['blockers'].append('Colour profile missing')
    if changed=='size':record.update(status='Ready',result=dict(dimensions=[1,1]))
    with pytest.raises(ValueError):recovery.recover(value,{'id':'owner'})
    assert not resets
