"""Expired MV3 claims: revoke unused tokens; consumed Select is readback-only."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import pytest
import prodigi_preparation as prep
import prodigi_product_browser as product
from test_prodigi_product_browser import blank, saved, store, database, KEY


def expire():
    value=saved();value['product_browser']['claimed_at']=(datetime.now(timezone.utc)-timedelta(minutes=16)).isoformat()
    with prep.connect() as conn,conn.cursor() as cur:prep.save(cur,value)
    return value


def test_expired_unpermitted_blank_claim_gets_fresh_token_and_old_token_cannot_select(blank,monkeypatch):
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    old=product.claim();expire()
    assert product.recover_readbacks({'id':'owner'})==1
    value=saved();assert value['status']==product.WAITING and 'product_browser' not in value
    assert value['product_browser_history'][-1]['started'] is False
    with pytest.raises((ValueError,PermissionError)):product.permit(old['key'],old['token'],old['sha256'])
    new=product.claim();assert new['token']!=old['token']
    with pytest.raises(PermissionError):product.permit(old['key'],old['token'],old['sha256'])
    assert product.permit(new['key'],new['token'],new['sha256'])=={'permitted':True}
    assert not blank.writes


@pytest.mark.parametrize('selected',[True,False])
def test_expired_consumed_select_is_only_read_back_and_never_replayed(blank,monkeypatch,selected):
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    plan=product.claim();product.permit(plan['key'],plan['token'],plan['sha256']);expire()
    if selected:blank.data['items'][0].update(sku=plan['sku'],attributes={'color':'natural'})
    assert product.recover_readbacks({'id':'owner'})==int(selected)
    value=saved();assert value['product_browser']['started'] is True
    assert bool(value['product_browser'].get('verified')) is selected
    assert value['status']==('Awaiting browser upload' if selected else 'Needs review')
    assert product.claim() is None and not blank.writes


@pytest.mark.parametrize('change',['address','quantity','artwork','mapped_elsewhere','source','charged'])
def test_unused_expiry_never_requeues_a_changed_supplier_draft_or_source(blank,monkeypatch,change):
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    product.claim();expire()
    if change=='address':blank.data['recipient']={'name':'Changed fixture'}
    if change=='quantity':blank.data['items'][0]['quantity']=2
    if change=='artwork':blank.data['items'][0]['assets']=[{'url':'https://fixture/unknown'}]
    if change=='mapped_elsewhere':blank.data['items'][0].update(sku='GLOBAL-CFP-A2',attributes={'color':'natural'})
    if change=='source':monkeypatch.setattr(product,'checked',lambda *a:(_ for _ in ()).throw(ValueError('Changed source')))
    if change=='charged':blank.data['charges']=[{'id':'paid-fixture'}]
    assert product.recover_readbacks({'id':'owner'})==0
    assert saved()['status']=='Needs review' and saved()['product_browser']['started'] is False
    assert product.claim() is None and not blank.writes


@pytest.mark.parametrize('change',['fresh','submission','write_intent','browser','signin','hidden','customer_hold'])
def test_active_or_reserved_work_and_customer_holds_are_not_reclaimed(blank,monkeypatch,change):
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    product.claim();value=expire()
    if change=='fresh':value['product_browser']['claimed_at']=prep.now()
    if change in ('submission','write_intent','browser'):value[change]={'fixture':True}
    if change=='signin':value['signin_wait']={'state':'waiting'}
    if change=='hidden':value['hidden']=True
    if change=='customer_hold':monkeypatch.setattr('inbox_companion.submission_guard',lambda _:(_ for _ in ()).throw(ValueError('Customer hold')))
    with prep.connect() as conn,conn.cursor() as cur:prep.save(cur,value)
    original=deepcopy(saved())
    assert product.recover_readbacks({'id':'owner'})==0
    assert saved()==original and not blank.writes
