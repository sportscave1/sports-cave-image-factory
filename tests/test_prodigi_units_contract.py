"""Regressions from the v5 item contract and the monitored grouped draft.

The documented OrderItemUpdateRequest has no merchantReference property:
https://www.prodigi.com/print-api/docs/#tag/orders/patch/orders/{orderId}/items/{itemId}
Supplier-created blank items already expose their own unique reference.
"""
from copy import deepcopy
import pytest

import prodigi_units as units
import prodigi_preparation as prep
import prodigi_consolidation as merge
import orders_delivery_recovery as delivery
import orders_reconciliation as reconciliation
from test_auto_editions_jobs import database
from test_prodigi_preparation import store, offline
from test_prodigi_units import grouped, job, save_job, put, permitted_add, add_blank


def copied(grouped):
    store, provider, sources = grouped
    key, plan = permitted_add(grouped)
    add_blank(provider)
    provider.data['items'][-1]['merchantReference'] = 'supplier-copy-89'
    merge.finish(plan['key'], plan['token'], 'product-readback')
    return store, provider, sources, key


def stopped_reference(grouped):
    store, provider, sources, key = copied(grouped)
    saved = job(store, key)
    saved.update(phase='Needs review', message='The quantity/reference edit is unconfirmed or the draft changed. The edit will not be repeated.',
                 edit=dict(item_id='89', body={'merchantReference': 'SC-unit-2'},
                           before=deepcopy(saved['current']), intent_at=prep.now()))
    save_job(store, key, saved)
    for aid in saved['unit_ids']:
        value = prep.read(aid)
        value.update(status='Needs review', last_failure={'stage': 'unit_split', 'code': 'unit_split.ValueError'})
        put(store, value)
    return store, provider, sources, key


def test_supplier_contract_permits_only_quantity_and_retains_native_references(grouped):
    store, provider, sources, key = copied(grouped)
    write = provider.separate_numbered_item
    def documented_update(oid, iid, body):
        assert body == {'quantity': 1}, 'Unsupported item reference PATCH reached the supplier adapter'
        write(oid, iid, body)
    provider.separate_numbered_item = documented_update
    for _ in range(3): units.advance()
    assert provider.writes == [('88', {'quantity': 1})]
    assert job(store, key)['phase'] == 'Complete'
    assert prep.read(2)['consolidation_binding']['item_reference'] == 'supplier-copy-89'
    assert prep.read(2)['snapshot'] == sources[2]


def test_current_dispatcher_retires_only_the_unchanged_unsupported_reference_intent(grouped):
    store, provider, _, key = stopped_reference(grouped)
    previous = deepcopy(job(store, key)['edit'])
    reconciliation.execute(dict(config={'capabilities': {'x-sports-cave-orders-merge': '1'}},
                                value={'kind': 'merge'}), {'id': 'owner'})
    current = job(store, key)
    assert current['phase'] == units.PHASE
    assert current['reference_edit_recovery_previous'] == previous
    assert current['reference_edit_recovery_policy'] == 'retain-supplier-copy-reference-v1'
    assert provider.writes == [('88', {'quantity': 1})]
    assert not any('merchantReference' in body for _, body in provider.writes)


@pytest.mark.parametrize('change', ['source', 'recipient', 'product', 'artwork', 'quantity', 'applied_reference',
                                  'quantity_intent', 'wrong_reference', 'reset', 'submission', 'hidden', 'hold'])
def test_reference_recovery_preserves_uncertain_writes_and_changed_drafts(grouped, monkeypatch, change):
    store, provider, sources, key = stopped_reference(grouped)
    if change == 'source': sources[2]['output']['sha256'] = 'd' * 64
    if change == 'recipient': provider.data['recipient']['name'] = 'Changed fixture recipient'
    if change == 'product': provider.data['items'][-1]['sku'] = 'GLOBAL-CFP-A1'
    if change == 'artwork': provider.data['items'][-1]['assets'] = [{'url': 'https://fixture/preserve'}]
    if change == 'quantity': provider.data['items'][0]['quantity'] = 1
    if change == 'applied_reference': provider.data['items'][-1]['merchantReference'] = 'SC-unit-2'
    if change in ('quantity_intent', 'wrong_reference'):
        saved = job(store, key)
        saved['edit']['body'] = {'quantity': 1} if change == 'quantity_intent' else {'merchantReference': 'other'}
        save_job(store, key, saved)
    if change in ('reset', 'submission', 'hidden'):
        value = prep.read(2)
        value[{'reset': 'reset_authorisation', 'submission': 'submission', 'hidden': 'hidden'}[change]] = True
        put(store, value)
    if change == 'hold':
        monkeypatch.setattr('inbox_companion.submission_guard', lambda _: (_ for _ in ()).throw(ValueError('Customer hold')))
    previous = job(store, key)
    assert delivery.recover_units() is False
    assert job(store, key) == previous and not provider.writes


@pytest.mark.parametrize('reference', [None, '', ' ' , '123-456'])
def test_a_copy_needs_its_own_existing_unique_reference_before_quantity_write(grouped, reference):
    store, provider, _, key = copied(grouped)
    if reference == '123-456': reference = provider.data['items'][0]['merchantReference']
    provider.data['items'][-1]['merchantReference'] = reference
    saved = job(store, key)
    saved['current'] = units.browser.business(provider.data, '')
    save_job(store, key, saved)
    units.advance()
    assert job(store, key)['phase'] == 'Needs review' and not provider.writes


def test_a_blocked_reference_recovery_cannot_starve_another_stopped_draft(grouped):
    store, provider, _, key = stopped_reference(grouped)
    blocked_key = 'prodigi_merge:' + 'f' * 32
    blocked = deepcopy(job(store, key))
    blocked['edit']['body'] = {'merchantReference': 'unrelated-intent'}
    save_job(store, blocked_key, blocked)
    with store() as c, c.cursor() as q:
        q.execute("UPDATE app_settings SET updated_at=now()-interval '1 day' WHERE key=%s", (blocked_key,))
    assert delivery.recover_units() is True
    assert job(store, blocked_key) == blocked
    assert job(store, key)['phase'] == units.PHASE and not provider.writes


def test_concurrent_reset_discards_reference_retirement_and_preserves_the_original_intent(grouped):
    store, provider, _, key = stopped_reference(grouped)
    previous = job(store, key)
    read = provider.order
    changed = []
    def reset(oid):
        answer = read(oid)
        if not changed:
            value = prep.read(2)
            value.update(status='Needs repair', reset_authorisation={'generation': 'new-owner-reset'})
            put(store, value)
            changed.append(True)
        return answer
    provider.order = reset
    assert delivery.recover_units() is False
    assert changed and job(store, key) == previous and not provider.writes
    assert prep.read(2)['status'] == 'Needs repair'
