"""Direct numbered originals on supplier drafts. All I/O is synthetic."""
from copy import deepcopy
import hashlib
import json

import pytest
import requests

import prodigi_dashboard_qa as qa
import prodigi_preparation as prep
import prodigi_submission as submit
import prodigi_status_sync as sync
from test_auto_editions_jobs import database
from test_prodigi_preparation import store, offline
from test_prodigi_print_transport import pending_draft, Response


def drafts(count, monkeypatch):
    template, _, provider, auth = pending_draft()
    item = provider.data['items'].pop()
    originals, rows, reads = {}, [], []
    for aid in range(1, count+1):
        row, unit = deepcopy(template), deepcopy(item)
        url = unit['assets'][0]['url'] + str(aid)
        originals[url] = bytes([aid])*100
        sha = hashlib.sha256(originals[url]).hexdigest()
        unit['assets'][0]['url'] = url
        unit.update(id=str(87+aid), merchantReference=str(455+aid))
        provider.data['items'].append(unit)
        snap = row['snapshot']
        snap.update(allocation_id=aid, number=aid, rendered_number=aid)
        snap['identity']['line_id'] = unit['merchantReference']
        snap['output']['sha256'] = sha
        row.update(allocation_id=aid, item_id=unit['id'], fingerprint=prep.digest(snap),
                   url_hash=prep.digest(url))
        row['browser'].update(original_asset_id=str(aid), original_sha256=sha)
        row['api_artwork'].update(asset_id=str(aid), source_sha256=sha)
        rows.append(row)
    pinned = qa.pinned_order(provider.data)
    pinned['shippingMethod'] = provider.data.get('shippingMethod')
    for row in rows:
        row['dashboard_qa'].update(before=deepcopy(provider.data), validated_order_hash=prep.digest(pinned))
    def get(url, **kwargs):
        reads.append(url)
        return Response(originals[url])
    monkeypatch.setattr(requests, 'get', get)
    monkeypatch.setattr(prep, 'Client', lambda: provider)
    monkeypatch.setattr(prep, 'resolve', lambda aid: deepcopy(rows[aid-1]['snapshot']))
    return rows, provider, auth, reads, originals


def seed(rows, auth):
    with prep.connect() as c, c.cursor() as q:
        for row in rows:
            prep.save(q, row)
        q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)', (submit.SETTING,json.dumps(auth)))


@pytest.mark.parametrize('count', [2, 5, 12])
def test_pending_group_one_post_two_independent_reads_per_print(store, monkeypatch, count):
    rows, p, auth, reads, originals = drafts(count, monkeypatch)
    if count == 5:
        p.data['items'][2]['assets'][0]['status'] = 'Complete'
    seed(rows, auth)
    submit.tick()
    assert p.submits == ['99']
    assert sorted(reads) == sorted(list(originals)*2)
    submit.tick()
    for aid in range(1, count+1):
        value = prep.read(aid)
        receipt = value['submission']
        assert value['status'] == 'Submitted' and receipt['attempted_at']
        assert receipt['download_pending'] and not receipt.get('confirmed')
        assert not value.get('certificate_url')
        sync.refresh(value, p.data, lambda _: None)
        assert value['status'] == 'Submitted' and not receipt.get('confirmed')
    p.data['status'] = 'in_production'
    for item in p.data['items']:
        item['assets'][0]['status'] = 'Downloaded'
    for aid in range(1, count+1):
        value = prep.read(aid)
        sync.refresh(value, p.data, lambda _: None)
        assert value['status'] == 'Certificate pending' and value['submission']['finalised']
        assert not value['submission'].get('download_pending')
    assert p.submits == ['99']


@pytest.mark.parametrize('failure', ['wrong_bytes','fallback','asset_id','regression','missing','in_progress',
                                     'failed','held','issue','changed_last_read','swap','interrupted'])
def test_no_proof_can_cover_another_print(monkeypatch, failure):
    import prodigi_stage
    rows, p, auth, reads, originals = drafts(3, monkeypatch)
    monkeypatch.setattr(prodigi_stage, 'group_rows', lambda *_: [dict(value=v) for v in rows])
    target = rows[-1]
    asset = p.data['items'][-1]['assets'][0]
    if failure == 'wrong_bytes': originals[asset['url']] = bytes([1])*100
    if failure == 'fallback': target['api_artwork']['browser_fallback'] = {'policy':'other'}
    if failure == 'asset_id': target['api_artwork']['asset_id'] = '1'
    if failure == 'regression': target['dashboard_qa']['before']['items'][-1]['assets'][0]['status'] = 'Complete'
    if failure == 'missing': p.data['items'].pop()
    if failure == 'in_progress': asset['status'] = 'InProgress'
    if failure == 'failed': asset['status'] = 'FailedToDownload'
    if failure == 'held': p.data['status'] = 'on_hold'
    if failure == 'issue': p.data['issues'] = ['supplier problem']
    if failure == 'interrupted':
        def interrupted(*args, **kwargs): raise requests.Timeout()
        monkeypatch.setattr(requests, 'get', interrupted)
    if failure in ('changed_last_read', 'swap'):
        read = p.order
        def changed(key):
            result = read(key)
            if failure == 'swap': asset['url'] = p.data['items'][0]['assets'][0]['url']
            else: asset['status'] = 'FailedToDownload'
            return result
        p.order = changed
    rows[0]['submission'] = {'intent_at': prep.now()}
    submit.run(rows[0], p, prep.resolve, lambda _: None, may_post=True, authorisation=auth)
    assert not p.submits and not rows[0]['submission'].get('confirmed')
    if failure in ('changed_last_read', 'swap'): assert len(reads) == 3


def test_full_qa_capacity_checks_each_slot_independently(monkeypatch):
    import prodigi_stage
    rows, p, auth, reads, originals = drafts(100, monkeypatch)
    monkeypatch.setattr(prodigi_stage, 'group_rows', lambda *_: [dict(value=v) for v in reversed(rows)])
    proofs = set()
    submit.checked(rows[-1], p, prep.resolve, auth, proofs=proofs)
    assert len(proofs) == 100 and sorted(reads) == sorted(originals)
    assert not p.submits


def test_group_read_timeout_can_retry_without_spending_permit(store, monkeypatch):
    rows, p, auth, reads, originals = drafts(3, monkeypatch)
    seed(rows, auth)
    get = requests.get
    def interrupted(url, **kwargs):
        if url.endswith('3'): raise requests.Timeout()
        return get(url, **kwargs)
    monkeypatch.setattr(requests, 'get', interrupted)
    submit.tick()
    assert not p.submits and not any(prep.read(i).get('submission') for i in (1,2,3))
    monkeypatch.setattr(requests, 'get', get)
    submit.tick()
    assert p.submits == ['99']


def test_pending_sibling_does_not_conceal_a_failed_print(store, monkeypatch):
    rows, p, auth, _, _ = drafts(2, monkeypatch)
    seed(rows, auth)
    submit.tick()
    p.data['items'][-1]['assets'][0]['status'] = 'FailedToDownload'
    value = prep.read(1)
    sync.refresh(value, p.data, lambda _: None)
    assert value['status'] == 'Submission uncertain'
    assert not value['submission'].get('confirmed') and p.submits == ['99']


@pytest.mark.parametrize('count,state', [(1,'on_hold'), (2,'paused'), (2,'on_hold')])
def test_protected_save_tracks_pending_until_manual_release(store, monkeypatch, count, state):
    rows, p, auth, _, _ = drafts(count, monkeypatch)
    p.data.update(status=state, allowedActions=['resume','update'])
    p.resume = lambda *_: pytest.fail('Never release a protected order')
    rows[0]['browser']['hold_verified_at'] = prep.now()
    for item in p.data['items']:
        item['sizing'] = 'fillPrintArea'
    pinned = qa.pinned_order(p.data)
    pinned['shippingMethod'] = p.data.get('shippingMethod')
    for row in rows:
        row['dashboard_qa'].update(before=deepcopy(p.data), validated_order_hash=prep.digest(pinned))
    seed(rows, auth)
    submit.tick()
    submit.tick()
    assert not p.submits
    for row in rows:
        v = prep.read(row['allocation_id'])
        assert v['status'] == 'Submitted' and 'manual release' in v['message']
        rec = v['submission']
        assert rec['protected_save'] and rec['adopted_paused'] and rec['download_pending']
        assert not rec.get('attempted_at') and not rec.get('confirmed')
        current = deepcopy(p.data)
        current['status'] = 'in_production'
        sync.refresh(v, current, lambda _: None)
        assert v['status'] == 'Submitted' and not rec.get('finalised')
        for item in current['items']:
            item['assets'][0]['status'] = 'Downloaded'
        sync.refresh(v, current, lambda _: None)
        assert v['status'] == 'Certificate pending' and rec['finalised']
