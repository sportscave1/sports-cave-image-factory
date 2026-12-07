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
