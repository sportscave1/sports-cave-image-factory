"""A display-only shipping suffix cannot invalidate an audited item binding."""
from copy import deepcopy
import pytest

import prodigi_preparation as prep
import prodigi_consolidation as merge
import prodigi_units as units
from test_auto_editions_jobs import database
from test_prodigi_preparation import store, offline
from test_prodigi_units import grouped, permitted_add, add_blank
from test_prodigi_consolidation import install


def separated(grouped):
    store, provider, sources = grouped
    _, plan = permitted_add(grouped)
    add_blank(provider)
    merge.finish(plan['key'], plan['token'], 'product-readback')
    units.advance(); units.advance(); units.advance()
    return store, provider, sources


def refreshed(source):
    result = deepcopy(source)
    result['shipping'] += ' | Synthetic address display'
    return result


def test_separated_item_continues_after_shipping_display_refresh(grouped):
    _, provider, sources = separated(grouped)
    saved = prep.read(2)
    original = deepcopy(saved)
    fresh = refreshed(sources[2])
    assert prep.source_matches(saved, fresh)
    result = prep.run(saved, provider, lambda aid: fresh, None, lambda v: None)
    assert result['status'] == 'Awaiting browser upload'
    assert result['snapshot'] == original['snapshot']
    assert result['consolidation_binding'] == original['consolidation_binding']
    assert provider.writes == [('88', {'quantity': 1})]


def test_normal_retry_preserves_the_original_bound_snapshot(grouped, monkeypatch):
    store, provider, sources = separated(grouped)
    saved = prep.read(2)
    saved.update(status='Needs review', message='Numbered supplier item binding changed.')
    with store() as c, c.cursor() as q: prep.save(q, saved)
    monkeypatch.setattr(prep, 'require_user', lambda user: None)
    fresh = refreshed(sources[2])
    monkeypatch.setattr(prep, 'preparation_snapshot', lambda user, aid: (fresh, False))
    retried = prep._request({'id': 'synthetic-admin'}, 2)
    assert retried['snapshot'] == saved['snapshot']
    assert retried['fingerprint'] == saved['fingerprint']
    assert retried['consolidation_binding'] == saved['consolidation_binding']
    assert prep.validate_order(provider.data, fresh, '99', '89',
                               binding=retried['consolidation_binding'])['id'] == '89'


def test_consolidated_item_keeps_its_original_binding_after_display_refresh(store, monkeypatch):
    _, provider, sources = install(store, monkeypatch)
    saved = prep.read(1)
    assert prep.validate_order(provider.order('98'), refreshed(sources[1]), '98', 'new-copy',
        binding=saved['consolidation_binding'])['sku'] == 'GLOBAL-CFP-A2'
    assert prep.read(1)['snapshot'] == saved['snapshot']
    assert not provider.cancels


@pytest.mark.parametrize('change', ['service', 'recipient', 'artwork', 'binding', 'fingerprint'])
def test_display_refresh_never_accepts_changed_business_source_or_proof(grouped, change):
    store, provider, sources = separated(grouped)
    saved = prep.read(2)
    fresh = refreshed(sources[2])
    binding = deepcopy(saved['consolidation_binding'])
    if change == 'service': fresh['shipping'] = 'Express | Synthetic address display'
    if change == 'recipient': fresh['recipient']['name'] = 'Other synthetic recipient'
    if change == 'artwork': fresh['output']['sha256'] = 'd' * 64
    if change == 'binding': binding['key'] = 'prodigi_merge:' + 'f' * 32
    if change == 'fingerprint':
        saved['fingerprint'] = '0' * 64
        with store() as c, c.cursor() as q: prep.save(q, saved)
    with pytest.raises(ValueError):
        prep.validate_order(provider.data, fresh, '99', '89', binding=binding)

