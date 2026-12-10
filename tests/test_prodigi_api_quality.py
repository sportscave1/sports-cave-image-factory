"""API image quality comes from archived print proofs, never a browser claim."""
from copy import deepcopy
import pytest
import prodigi_api_artwork as api
import prodigi_dashboard_qa as qa
import prodigi_preparation as prep
from test_prodigi_dashboard_qa import fixture
from test_prodigi_preparation import store,offline
from test_auto_editions_jobs import database


def approved_api():
    value,snap,provider,evidence=fixture()
    value['browser'].update(api_artwork=True,original_sha256=snap['output']['sha256'])
    proof=dict(policy=api.QUALITY_POLICY,print_ready=True,blockers=[],job_id=snap['job_id'],sha256=snap['output']['sha256'],
        sku=snap['mapping']['prodigi_code'],dimensions=snap['dimensions'],number=snap['number'],total=snap['total'],
        layout_pixel_proofs_verified=True,number_verified=True,icc_sha256='c'*64,source_ppi=[171,171],required_ppi=300,physical_mm=[297,420],resolution_basis='final-print-jpg')
    value['api_artwork']=dict(phase='verified',source_sha256=snap['output']['sha256'],quality=proof)
    evidence['quality']=api.QUALITY_EVIDENCE
    return value,snap,provider,evidence


@pytest.mark.parametrize('change',[None,'sha','job','number','native','export','colour','proof','dpi','nan','not_ready'])
def test_api_quality_requires_bound_original_and_final_print_resolution(change):
    value,snap,provider,evidence=approved_api();proof=value['api_artwork']['quality']
    if change=='sha':proof['sha256']='f'*64
    if change=='job':proof['job_id']='wrong'
    if change=='number':proof['number']+=1
    if change=='native':proof['source_ppi'][0]=0
    if change=='export':proof['physical_mm']=[840,1188]
    if change=='colour':proof['icc_sha256']=None
    if change=='proof':proof['layout_pixel_proofs_verified']=False
    if change=='dpi':proof['required_ppi']=0
    if change=='nan':proof['source_ppi'][0]=float('nan')
    if change=='not_ready':proof['print_ready']=False
    checks=qa.item_checks(value,snap,provider.data,provider.data['items'][0],evidence,identity_verified=True)
    assert checks['image_quality'] is (change is None)
    assert checks['artwork_upload'] and checks['edition_number']


def test_quality_signal_cannot_cross_legacy_and_api_receipts():
    value,snap,provider,evidence=approved_api()
    evidence['quality']='Excellent'
    assert not qa.item_checks(value,snap,provider.data,provider.data['items'][0],evidence,identity_verified=True)['image_quality']
    value['browser'].pop('api_artwork');evidence['quality']=api.QUALITY_EVIDENCE
    assert not qa.item_checks(value,snap,provider.data,provider.data['items'][0],evidence,identity_verified=True)['image_quality']


def test_independent_number_identity_is_still_required_after_api_quality_passes():
    value,snap,provider,evidence=approved_api()
    checks=qa.item_checks(value,snap,provider.data,provider.data['items'][0],evidence,identity_verified=False)
    assert checks['image_quality'] and not checks['edition_number'] and not checks['artwork_upload']


def test_only_api_capable_clients_receive_the_qa_plan(store,monkeypatch):
    value,snap,provider,_=approved_api()
    monkeypatch.setattr(prep,'connect',store)
    monkeypatch.setattr('prodigi_browser.context',lambda _:(provider,lambda _:deepcopy(snap),None,False))
    with store() as conn,conn.cursor() as q:prep.save(q,value)
    assert qa.claim(exact_item_supported=True) is None
    assert prep.read(1)['status']==qa.WAITING
    plan=qa.claim(exact_item_supported=True,api_quality_supported=True)
    assert plan['api_quality_verified'] is True and plan['kind']=='qa'


def test_own_quality_proof_does_not_manufacture_supplier_validation(monkeypatch):
    value,snap,provider,_=approved_api();local=deepcopy(value['api_artwork'].pop('quality'))
    local['policy']='original-local-policy'
    calls=[]
    def original(*args,**kwargs):
        calls.append(kwargs);return local
    monkeypatch.setattr('prodigi_full_qa.approve_original',original)
    api.ensure_quality(value,snap,provider)
    assert api.quality_matches(value,snap)
    assert 'supplier_asset_validated' not in value['api_artwork']['quality']
    assert calls==[{'require_native':False}]


def test_strict_old_proof_is_recomputed_and_native_advisory_does_not_block_export(monkeypatch):
    value,snap,provider,_=approved_api()
    local=deepcopy(value['api_artwork']['quality'])
    local['advisories']=['Native source is 171 PPI; export meets print dimensions.']
    value['api_artwork']['quality'].update(policy='api-original-print-quality-v1',print_ready=False,blockers=['Native PPI'])
    monkeypatch.setattr('prodigi_full_qa.approve_original',lambda *_,**kwargs:local)
    api.ensure_quality(value,snap,provider)
    assert api.quality_matches(value,snap)
    assert value['api_artwork']['quality']['advisories']
