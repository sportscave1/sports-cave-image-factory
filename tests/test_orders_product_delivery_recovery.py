"""Do not spend a product execution retry on an undelivered HTTP response."""
from datetime import datetime, timedelta, timezone
import json
import pytest
import prodigi_preparation as prep
import prodigi_product_browser as product
import prodigi_browser as browser
import orders_execution as execution
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_product_browser import blank, saved


@pytest.mark.parametrize('change', ['none', 'acknowledged', 'live', 'source', 'recipient', 'artwork', 'quantity', 'started', 'submission'])
def test_legacy_delivery_exhaustion_rearms_only_an_unreceived_unchanged_unused_selection(blank, monkeypatch, change):
    monkeypatch.setattr(prep, 'require_user', lambda _: None)
    plan = product.claim(lease_supported=True)
    value = saved()
    value['product_browser']['claimed_at'] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    value.update(status='Needs review', product_readback_recoveries=3,
                 product_readback_recovery_policy=product.READBACK_POLICY,
                 last_failure={'code': 'execution.product.RetryExhausted'})
    if change == 'started': value['product_browser']['started'] = True
    if change == 'submission': value['submission'] = {'confirmed': True}
    if change == 'recipient': blank.data['recipient'] = {'name': 'Changed synthetic recipient'}
    if change == 'artwork': blank.data['items'][0]['assets'] = [{'url': 'https://fixture.invalid/unexpected'}]
    if change == 'quantity': blank.data['items'][0]['quantity'] = 2
    if change == 'source':
        old = browser.context
        def changed(key):
            provider, resolver, transfer, sandbox = old(key)
            def resolve(aid):
                snap = resolver(aid); snap['number'] += 1
                return snap
            return provider, resolve, transfer, sandbox
        monkeypatch.setattr(browser, 'context', changed)
    with prep.connect() as c, c.cursor() as q:
        prep.save(q, value)
        if change in ('acknowledged', 'live'):
            lease = dict(policy=execution.POLICY, claim=prep.digest(plan['token']),
                lease_until=(datetime.now(timezone.utc) + timedelta(seconds=60 if change == 'live' else -60)).isoformat())
            q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                ('orders_execution:1:product', json.dumps(lease)))
    assert product.recover_readbacks({'id': 'fixture'}) == (1 if change == 'none' else 0)
    current = saved()
    if change == 'none':
        assert current['status'] == product.WAITING and not current.get('product_browser')
        assert current['product_execution_recoveries'] == 0
        assert current['product_readback_recoveries'] == 4
        new = product.claim(lease_supported=True)
        assert new['token'] != plan['token']
        with pytest.raises(PermissionError): product.permit(plan['key'], plan['token'], plan['sha256'])
    else:
        assert current.get('product_browser') and current['status'] == 'Needs review'
    assert not blank.writes


@pytest.mark.parametrize('change', ['none','pending','live','wrong_claim','started','submission','changed',
                                    'artwork','hidden','signed_out','later_change','later_permit','other_error','limit'])
def test_edge_window_failure_preserves_the_exact_unused_handoff(blank,monkeypatch,change):
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    plan=product.claim(lease_supported=True)
    now=datetime.now(timezone.utc)
    past=(now-timedelta(minutes=8)).isoformat()
    actor={'id':'fixture'}
    def save(value):
        with prep.connect() as c,c.cursor() as q:prep.save(q,value)
    if change=='limit':
        value=saved()
        value['product_window_recoveries']=len(product.WINDOW_DELAYS)
        save(value)
    lease=dict(policy=execution.POLICY,kind='product',claim=prep.digest(plan['token']),
               stage='received',lease_until=(now+timedelta(seconds=60)).isoformat())
    with prep.connect() as c,c.cursor() as q:
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)',
                  ('orders_execution:1:product',json.dumps(lease)))
    if change in ('pending','limit'):
        product.finish(plan['key'],plan['token'],'open',error='Prodigi worker window unavailable.')
        current=saved()
        if change=='limit':
            assert current['last_failure']['code']=='execution.window.RetryExhausted'
        else:
            assert current['status']==product.ACTIVE and not product.readback_due(current)
            product.finish(plan['key'],plan['token'],'open',error='Prodigi worker window unavailable.')
            assert saved()['product_readback_retry_at']==current['product_readback_retry_at']
            with pytest.raises(ValueError):product.permit(plan['key'],plan['token'],plan['sha256'])
        assert not product.recover_readbacks(actor) and not blank.writes
        if change=='pending':
            current['product_browser']['claimed_at']=past
            lease['lease_until']=past
            with prep.connect() as c,c.cursor() as q:
                q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',
                          (json.dumps(lease),'orders_execution:1:product'))
            save(current)
            assert not product.recover_readbacks(actor)  # Cooldown survives expired ownership.
            current['product_readback_retry_at']=past
            save(current)
            assert product.recover_readbacks(actor)==1
            assert saved()['product_execution_recoveries']==0 and saved()['product_window_recoveries']==1
            assert not blank.writes
        return
    # Reproduce the legacy initial attempt and three acknowledged open failures.
    value=saved()
    receipt=value['product_browser']
    receipt.update(client_stage='open',client_error='No current window',claimed_at=past)
    value.update(status='Needs review',product_readback_recoveries=3,product_execution_recoveries=3,
                 product_browser_history=[dict(receipt) for _ in range(3)],
                 product_delivery_retry_policy=product.DELIVERY_RETRY_POLICY,
                 product_readback_recovery_policy=product.READBACK_POLICY,
                 last_failure={'code':'execution.product.RetryExhausted'})
    if change=='other_error':receipt['client_error']='unrelated failure'
    if change=='changed':blank.data['recipient']={'name':'Changed'}
    if change=='artwork':blank.data['items'][0]['assets']=[{'url':'https://fixture.invalid/art'}]
    if change=='started':receipt['started']=True
    if change=='hidden':value['hidden']=True
    if change=='signed_out':value['signin_wait']={'state':'waiting'}
    if change=='submission':value['submission']={'confirmed':True}
    if change=='wrong_claim':lease['claim']='different'
    if change!='live':lease['lease_until']=past
    save(value)
    with prep.connect() as c,c.cursor() as q:
        q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',
                  (json.dumps(lease),'orders_execution:1:product'))
    recovered=change in ('none','later_change','later_permit')
    assert product.recover_readbacks(actor)==int(recovered)
    current=saved()
    if recovered:
        assert current['product_window_recoveries']==1 and current['product_execution_recoveries']==0
        assert current['status']==product.WAITING and len(current['product_browser_history'])==4
        assert not product.recover_readbacks(actor)
        with pytest.raises(PermissionError):product.permit(plan['key'],plan['token'],plan['sha256'])
        if change=='later_change':blank.data['recipient']={'name':'Changed after recovery'}
        fresh=product.claim(lease_supported=True)
        if change=='later_change':assert not fresh
        else:
            assert fresh['token']!=plan['token'] and fresh['item_id']==plan['item_id']
            execution.acknowledge(dict(key=fresh['key'],kind='product',token=fresh['token'],action='accept',
                worker_id='00000000-0000-4000-8000-000000000001',version='1.7.119',stage='received'))
            def permit():return product.permit(fresh['key'],fresh['token'],fresh['sha256'])
            if change=='later_permit':
                blank.data['recipient']={'name':'Changed before permit'}
                with pytest.raises(ValueError):permit()
            else:
                assert permit()=={'permitted':True}
                with pytest.raises(ValueError):permit()
    else:
        assert current.get('product_browser') and not product.claim()
    assert not blank.writes
