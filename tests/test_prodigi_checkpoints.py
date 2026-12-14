"""Synthetic supplier receipts only. All supplier and billing traffic is mocked."""
import json
from types import SimpleNamespace
import pytest
import prodigi_checkpoints as proof
import prodigi_client as client
import prodigi_preparation as prep
import prodigi_status_sync as sync
import prodigi_submission as submission
from test_prodigi_download_guard import production
from test_prodigi_status_sync import submitted


def test_paid_held_and_failed_are_distinct_and_readback_is_idempotent(monkeypatch):
    value, order = production()
    order.update(status='on_hold', charges=[dict(chargeType='item',prodigiInvoiceNumber='fixture')])
    asset = order['items'][0]['assets'][0]
    asset.update(status='error',url='https://fixture/example?private-value')
    calls = []
    def request(method,url,**kwargs):
        assert method == 'GET' and url.endswith('/billing/invoices?limit=100')
        assert not kwargs['allow_redirects']
        calls.append(method)
        return SimpleNamespace(status_code=200, json=lambda:dict(data=[dict(invoiceNumber='fixture',status='paid')]))
    fake = client.Client(key='sandbox_test', mode='sandbox',transport=SimpleNamespace(request=request))
    monkeypatch.setattr(prep,'Client',lambda:fake)
    reader=proof.billing_reader()
    for _ in range(2):
        sync.refresh(value,order,lambda _:None,invoices=reader)
    assert calls==['GET']
    assert proof.display(value)==dict(submitted=True, payment='paid', matched=False, revision=1,retrieval='failed')
    assert value['status']=='Needs review' and not value['submission']['finalised']
    assert 'private-value' not in json.dumps(value['submission'])
    assert 'fixture' not in json.dumps(value['submission']['billing_checkpoint'])
    assert not value.get('certificate_url')


@pytest.mark.parametrize('case,expected',[
    ('empty','unknown'), ('partial','unverified'), ('missing','unverified'),
    ('refund','review'),('payment_required','review'),('paid','paid'),('error','review')])
def test_no_inferred_payment(case,expected):
    order=dict(charges=[dict(chargeType='item',prodigiInvoiceNumber='a'),dict(chargeType='shipping',prodigiInvoiceNumber='b')])
    invoices={'a':'paid','b':'paid'}
    if case=='empty':order['charges']=[]
    if case=='partial':invoices['b']='payment_pending'
    if case=='missing':del invoices['a']
    if case=='refund':order['charges'][0]['chargeType']='refund'
    if case=='payment_required':order['issues']=[dict(code='payment_required')]
    if case=='error':invoices['a']='error'
    assert proof.payment(order,lambda:invoices)==expected


def test_billing_outage_cannot_promote_or_interrupt_tracking(monkeypatch):
    value, order=production()
    order.update(charges=[dict(chargeType='item',prodigiInvoiceNumber='a')])
    def unavailable(*a,**kw):raise RuntimeError('private')
    monkeypatch.setattr(prep,'Client',unavailable)
    sync.refresh(value,order,lambda _:None,invoices=proof.billing_reader())
    assert proof.display(value)['payment']=='unverified'
    assert value['status']=='Submitted' and 'private' not in json.dumps(value['submission'])


def test_retrieval_progress_does_not_increment_revision_but_replacement_does():
    value, order=production()
    asset=order['items'][0]['assets'][0]
    for state in ('error','in_progress','complete'):
        asset['status']=state
        sync.refresh(value,order,lambda _:None)
        assert proof.display(value)['revision']==1
    assert proof.display(value)['matched'] and value['status']=='Submitted'
    original=value['submission']['assets_hash']
    asset['id']='a-new-record'
    for _ in range(2):
        sync.refresh(value,order,lambda _:None)
        assert proof.display(value)['revision']==2 and not proof.display(value)['matched']
        assert value['status']=='Needs review' and value['submission']['assets_hash']==original


def test_final_order_revision_change_with_same_url_blocks_certificate():
    value,p=submitted()
    value['dashboard_qa']['before']['items'][0]['assets'][0]['assetId']='original'
    p.data['items'][0]['assets'][0]['assetId']='replacement'
    submission.run(value,p,lambda _:None,lambda _:None,certificate=lambda _:pytest.fail('no upload'))
    assert not proof.display(value)['matched'] and not p.submits and not value.get('certificate_url')


def test_post_ingestion_failure_keeps_alert_through_pending_and_hold():
    value,p=submitted()
    value.update(status='Complete',certificate_url='preserved')
    asset=p.data['items'][0]['assets'][0]
    for stage, state in [('in_production','error'),('in_production','in_progress'),('on_hold','complete')]:
        p.data['status']=stage
        asset['status']=state
        sync.refresh(value,p.data,lambda _:None)
        assert value['status']=='Needs review' and value['supplier_sync']['artwork_issue']['active']
        assert value['certificate_url']=='preserved' and not p.submits
