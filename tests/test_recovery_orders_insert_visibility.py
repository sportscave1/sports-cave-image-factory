"""Exercise the worker's grouped receipt checks entirely in memory."""
from contextlib import nullcontext
from copy import deepcopy
from unittest.mock import MagicMock

import pytest

import orders_diagnostics
import orders_reconciliation as jobs
import prodigi_dashboard_qa as qa
from test_prodigi_dashboard_qa import fixture


TIMEOUT = 'QA inserts: The expected Prodigi control did not finish loading.'


@pytest.fixture
def group(monkeypatch):
    a, source, supplier, _ = fixture()
    b = deepcopy(a)
    b['snapshot'].update(allocation_id=2, number=13)
    b['snapshot']['identity']['line_id'] = '457'
    b.update(allocation_id=2, item_id='89', fingerprint=qa.prep.digest(b['snapshot']),
             url_hash=qa.prep.digest('https://fixture/art2'))
    item = deepcopy(supplier.data['items'][0])
    item.update(id='89', merchantReference='457')
    item['assets'][0]['url'] = 'https://fixture/art2'
    supplier.data['items'].append(item)
    keys = [qa.prep.PREFIX + str(i) for i in (1, 2)]
    rows = dict(zip(keys, (a, b)))
    sources = {1: source, 2: deepcopy(b['snapshot'])}
    for unit in rows.values():
        unit.update(status=qa.ACTIVE, api_artwork=dict(phase='verified'),
                    qa_prepermit_recoveries=2, qa_prepermit_recovery_policy=qa.RECOVERY_POLICY,
                    qa_insert_close_recovered=True,
                    dashboard_qa_history=[dict(event='insert_close_recheck')],
                    dashboard_qa=dict(policy=qa.POLICY, claimed_at=qa.prep.now(),
                                      token_hash=qa.prep.digest('fixture'), lease_required=True,
                                      batch=[1, 2], started=False, item_only=False,
                                      before=deepcopy(supplier.data)))
    monkeypatch.setattr(qa.stages, 'edit', lambda lock: nullcontext(None))
    monkeypatch.setattr(qa.browser, 'context', lambda key: (supplier, sources.__getitem__, None, False))
    monkeypatch.setattr(qa.browser, 'read', lambda cur, key: deepcopy(rows[key]))

    def save(cur, key, value):
        for field in ('browser', 'api_artwork', 'url_hash', 'snapshot', 'fingerprint'):
            assert value[field] == rows[key][field]
        assert 'submission' not in value
        rows[key] = deepcopy(value)

    monkeypatch.setattr(qa.browser, 'save', save)
    monkeypatch.setattr(qa.prep, 'require_user', lambda actor: None)
    monkeypatch.setattr(qa, 'recover_colour_plans', lambda actor: 0)
    conn = MagicMock()
    # Even if both candidates are returned, every decision must survive the locked reread.
    conn.cursor.return_value.__enter__.return_value.fetchall.return_value = [dict(key=k) for k in keys]
    monkeypatch.setattr('companion_poll_transaction.connection', lambda connect: nullcontext(conn))

    def fail(message):
        assert qa.finish(keys[0], 'fixture', None, error=message)['status'] == 'Needs review'
        assert all(row['last_failure']['message'] == row['message'] == message for row in rows.values())

    yield rows, fail, supplier
    assert not supplier.writes


def poll(*flags):
    caps = {'x-sports-cave-orders-' + flag: '1' for flag in ('item-qa', *flags)}
    return jobs.execute(dict(config=dict(capabilities=caps), value=dict(kind='qa')), dict(id='fixture'))


@pytest.mark.parametrize('guard', ['eligible','started','spent','lease','fit','submission','upload','changed','token'])
def test_visibility_recheck_only_on_matching_capable_full_draft(group, guard):
    rows, fail, supplier = group
    fail(TIMEOUT)
    a,b = rows.values()
    for u in (a,b):
        u['qa_insert_wake_recovered'] = True
        u['dashboard_qa']['claimed_at'] = a['dashboard_qa']['claimed_at']
    if guard=='started': b['dashboard_qa']['started']=True
    if guard=='spent': b['qa_insert_visibility_recovered']=True
    if guard=='lease': b['dashboard_qa']['lease_required']=False
    if guard=='fit': b['browser']['full_image_fit_verified']=False
    if guard=='submission': b['submission']={}
    if guard=='upload': b['api_artwork']['phase']='pending'
    if guard=='changed': supplier.data['shippingMethod']='Express'
    if guard=='token': b['dashboard_qa']['token_hash']='other'
    before = deepcopy(rows)
    assert poll('insert-close','insert-wake')==poll('insert-visibility')==0
    flags = ('insert-close','insert-wake','insert-visibility')
    assert poll(*flags)==int(guard=='eligible')
    assert poll(*flags)==0
    if guard=='eligible':
        assert all(v['status']==qa.WAITING and v['qa_insert_visibility_recovered']
                   and v['qa_prepermit_recoveries']==2 and 'dashboard_qa' not in v for v in rows.values())
    else:
        assert rows==before


@pytest.mark.parametrize('wake_spent', [False, True])
def test_supplier_timeout_is_not_an_unused_close_recheck(group, wake_spent):
    rows, fail, _ = group
    fail(TIMEOUT)
    assert orders_diagnostics.INSERT_GUARDS[TIMEOUT] == 'Saved inserts supplier control timeout'
    if wake_spent:
        for row in rows.values():
            row['qa_insert_wake_recovered'] = True
    before = deepcopy(rows)
    assert poll() == poll('insert-close') == poll('insert-close', 'insert-wake') == 0
    assert rows == before


@pytest.mark.parametrize('guard', ['eligible', 'started', 'spent', 'token', 'fit', 'shipping'])
def test_only_exact_unused_close_recheck_can_migrate_once(group, guard):
    rows, fail, supplier = group
    fail(qa.INSERT_CLOSE)
    _, b = rows.values()
    if guard == 'started':
        b['dashboard_qa']['started'] = True
    if guard == 'spent':
        b['qa_insert_wake_recovered'] = True
    if guard == 'token':
        b['dashboard_qa']['token_hash'] = 'other'
    if guard == 'fit':
        b['browser']['full_image_fit_verified'] = False
    if guard == 'shipping':
        supplier.data['shippingMethod'] = 'Express'
    before = deepcopy(rows)
    assert poll('insert-close') == poll('insert-wake') == 0
    assert poll('insert-close', 'insert-wake') == int(guard == 'eligible')
    assert poll('insert-close', 'insert-wake') == 0
    if guard == 'eligible':
        assert all(v['status'] == qa.WAITING and v['qa_insert_wake_recovered']
                   and v['qa_prepermit_recoveries'] == 2 for v in rows.values())
    else:
        assert rows == before


@pytest.mark.parametrize('message', [TIMEOUT, qa.INSERT_CLOSE])
@pytest.mark.parametrize('guard', ['eligible', 'exhausted', 'started', 'changed', 'missing_batch', 'hidden', 'mismatch'])
def test_ordinary_timeout_budget_must_cover_the_whole_claim(group, guard, message):
    rows, fail, _ = group
    fail(message)
    for unit in rows.values():
        unit.pop('qa_insert_close_recovered')
        unit.pop('dashboard_qa_history')
        unit['qa_prepermit_recoveries'] = 1
    _, b = rows.values()
    if guard == 'exhausted':
        b['qa_prepermit_recoveries'] = 2
    if guard == 'started':
        b['dashboard_qa']['started'] = True
    if guard == 'changed':
        b['url_hash'] = 'changed'
    if guard == 'missing_batch':
        b['dashboard_qa'].pop('batch')
    if guard == 'hidden':
        b['hidden'] = True
    if guard == 'mismatch':
        b['last_failure']['message'] = 'other'
    before = deepcopy(rows)
    assert poll('insert-close', 'insert-wake') == int(guard == 'eligible')
    if guard == 'eligible':
        assert all(v['status'] == qa.WAITING and v['qa_prepermit_recoveries'] == 2
                   and 'dashboard_qa' not in v for v in rows.values())
    else:
        assert rows == before
