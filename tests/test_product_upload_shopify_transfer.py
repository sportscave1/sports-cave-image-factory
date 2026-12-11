"""Saved-byte transport and Shopify-only recovery; no live providers or writes."""
import base64
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from product_upload_shopify_transfer import manifest, pinned_bytes, prompt, payload, resume
from tests.test_product_upload_room_stages import handoff, setup_staged
from tests.test_product_upload_staff_mapping import database, env, ADMIN
from tests.test_product_upload_intake import digest

CHAT = 'https://chatgpt.com/g/g-p-6a387a17627081918e1700ec2783a12b-sc-mockups-uploads/c/01234567-0123-0123-0123-0123456789ab'


def saved_package(monkeypatch):
    result, output = handoff(monkeypatch)
    saved = result['staff_mapping']
    saved['room_stages'] = dict(protocol=result['room_stages'], completed=[
        deepcopy(x['metadata']) for x in output['files'] if x['metadata']['name'] in
        {'man-cave.webp', 'office.webp', 'living-room.webp'}])
    return saved


def test_transfer_replaces_one_section_without_changing_product_copy_or_workflow(monkeypatch):
    from product_upload_shopify_transfer import LEGACY_STATUS, STATUS
    result, _ = handoff(monkeypatch)
    old = result['prompt']
    new = prompt(old)
    assert new[:new.index('3. RETRIEVAL')] == old[:old.index('3. RETRIEVAL')]
    assert new[new.index('\n\n4. '):] == old[old.index('\n\n4. '):]
    assert prompt(new) == new
    assert new.count('3. RETRIEVAL AND SHOPIFY MEDIA TRANSFER') == 1
    recovered = prompt(old + '\n\n' + LEGACY_STATUS)
    assert STATUS in recovered and LEGACY_STATUS not in recovered
    assert 'end the response so its widget can finish' in new
    assert 'retain the two files already confirmed READY' in new
    with pytest.raises(ValueError):
        prompt('No recognised transfer section')


@pytest.mark.parametrize('change', ['missing-room', 'missing-core', 'duplicate-id', 'duplicate-name', 'wrong-order', 'oversize'])
def test_incomplete_or_ambiguous_package_cannot_generate_replacements(monkeypatch, change):
    saved = saved_package(monkeypatch)
    assert len(manifest(saved)) == 8
    if change == 'missing-room': saved['room_stages']['completed'].pop()
    elif change == 'missing-core': saved['originals'].pop('black-frame')
    elif change == 'duplicate-id': saved['originals']['oak-frame']['file_id'] = saved['originals']['black-frame']['file_id']
    elif change == 'duplicate-name': saved['files'][4]['filename'] = saved['files'][0]['filename']
    elif change == 'wrong-order': saved['files'].reverse()
    else: saved['originals']['black-frame']['size_bytes'] = 17 * 1024**2
    with pytest.raises(ValueError): manifest(saved)


def transport(data, *, meta_change=None, returned=None):
    item = dict(id='id:fixture', rev='r1', size=len(data), content_hash=digest(data), name='fixture.webp')
    response = Mock()
    response.iter_content.return_value = iter([data if returned is None else returned])
    api = Mock()
    api.get_psd_file_response.return_value = ({**item, **(meta_change or {})}, response)
    return SimpleNamespace(api=api, token='fixture'), item, response


def test_pinned_transfer_preserves_large_webp_bytes_and_closes_response():
    data = b'RIFF0000WEBP' + b'fixture' * 700000  # Exercises Dropbox's multi-block hash.
    provider, item, response = transport(data)
    result = pinned_bytes(provider, item)
    assert base64.b64decode(result['data']) == data
    assert result['type'] == 'image/webp' and result['size'] == len(data)
    provider.api.get_psd_file_response.assert_called_once_with('fixture', 'id:fixture', 'r1')
    response.close.assert_called_once()
    assert not any('upload' in str(call).lower() for call in provider.api.method_calls)


@pytest.mark.parametrize('change', ['revision', 'truncate', 'overflow', 'corrupt', 'not-webp'])
def test_bad_download_never_reaches_composer_and_closes_response(change):
    data = b'RIFF0000WEBPfixture'
    provider, item, response = transport(data,
        meta_change={'rev':'r2'} if change == 'revision' else None,
        returned=data[:-1] if change == 'truncate' else data + b'x' if change == 'overflow' else
                 data[:-1] + b'x' if change == 'corrupt' else b'x' * len(data) if change == 'not-webp' else None)
    with pytest.raises(ValueError): pinned_bytes(provider, item)
    response.close.assert_called_once()


def failed_shopify(env, monkeypatch):
    queue, token, job, key, result, output, verify = setup_staged(env, monkeypatch, legacy=True)
    store, sql, provider = env
    for index, stage in enumerate(result['room_stages']['stages'][:3]):
        meta = next(x['metadata'] for x in output['files'] if x['metadata']['name'] == stage['filename'])
        provider.files[meta['path_display']] = deepcopy(meta)
        queue.tick(token, dict(id=job, state='submitted', room_stage=dict(id=stage['id'], index=index, complete=True)))
    # Simulate the previous installed controller and completed chat, not a new image run.
    sql.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)', (queue.CHAT_KEY + job, __import__('json').dumps(CHAT)))
    queue.advance(job, ADMIN['id'], 7, 'ChatGPT reported an upload failure: SHOPIFY')
    sql.execute('SELECT * FROM product_upload_staff_jobs WHERE id=%s', (job,))
    failed = sql.fetchone()
    return queue, token, job, key, failed


def test_resume_retains_images_chat_dispatch_and_instructs_reuse_of_ready_files(env, monkeypatch):
    queue, token, job, key, failed = failed_shopify(env, monkeypatch)
    store, sql, provider = env
    before = deepcopy(store.read(key, ADMIN['id'])['data'])
    provider_before = deepcopy(provider.files)
    result = resume(job, ADMIN, failed['updated_at'].isoformat())
    assert result['stage'] == 5
    after = store.read(key, ADMIN['id'])['data']
    recovery = after['staff_mapping']['shopify_resume']
    expected = deepcopy(after); expected['staff_mapping'].pop('shopify_resume')
    assert expected == before
    assert recovery['chat_url'] == CHAT
    assert recovery['anchor'] == before['staff_mapping']['room_stages']['protocol']['stages'][0]['marker']
    assert 'reuse confirmed READY Shopify files' in recovery['prompt']
    assert 'retain the two files already confirmed READY' in recovery['prompt']
    assert 'Generate no images.' in recovery['prompt']
    assert len(payload(token, job, recovery['id'])['files']) == 8
    # The old blocked assistant response is not a failure of the new recovery.
    polled = queue.tick(token, dict(id=job, state='blocked', reason='old SHOPIFY blocker'))
    assert polled['job']['shopify_resume']['id'] == recovery['id']
    assert polled['job']['stage'] == 5
    assert provider.files == provider_before and not provider.calls
    sql.execute('SELECT dispatch_id FROM product_upload_staff_jobs WHERE id=%s', (job,))
    assert str(sql.fetchone()['dispatch_id'] or job) == job
    queue.tick(token, dict(id=job, state='blocked', reason='new SHOPIFY failure', shopify_resume=recovery['id']))
    assert queue.worker_job(job, ADMIN['id']) is None
    sql.execute('SELECT updated_at FROM product_upload_staff_jobs WHERE id=%s', (job,))
    resume(job, ADMIN, sql.fetchone()['updated_at'].isoformat())
    repeated = store.read(key, ADMIN['id'])['data']['staff_mapping']
    assert repeated['room_stages'] == after['staff_mapping']['room_stages']
    assert repeated['shopify_resume']['id'] != recovery['id']
    assert repeated['shopify_resume']['previous_markers'] == [recovery['marker'], recovery['previous_marker']]
    assert len(repeated['shopify_resume']['prompt']) == len(recovery['prompt'])


@pytest.mark.parametrize('change', ['stale', 'cancelled', 'wrong-source', 'missing-room', 'non-admin'])
def test_resume_rejects_invalid_state_without_resetting_images(env, monkeypatch, change):
    queue, token, job, key, failed = failed_shopify(env, monkeypatch)
    store, sql, provider = env
    user = ADMIN
    if change == 'stale':
        sql.execute("UPDATE product_upload_staff_jobs SET updated_at=updated_at+interval '1 second' WHERE id=%s", (job,))
    elif change == 'cancelled':
        sql.execute("INSERT INTO app_settings(key,value) VALUES(%s,'true'::jsonb)", (queue.CANCEL_KEY + job,))
    elif change in ('wrong-source', 'missing-room'):
        with store.locked(key, ADMIN['id']) as (row, cur):
            if change == 'wrong-source': row['data']['staff_mapping']['source'] = dict(id='other', rev='other')
            else: row['data']['staff_mapping']['room_stages']['completed'].pop()
    else: user = {'id':'other', 'role':'staff'}
    before = deepcopy(store.read(key, ADMIN['id'])['data'])
    with pytest.raises((ValueError, PermissionError)):
        resume(job, user, failed['updated_at'].isoformat())
    assert store.read(key, ADMIN['id'])['data'] == before
    assert not provider.calls


def test_file_payload_is_paired_stage_bound_and_stops_after_cancellation(env, monkeypatch):
    queue, token, job, key, failed = failed_shopify(env, monkeypatch)
    store, sql, provider = env
    resume(job, ADMIN, failed['updated_at'].isoformat())
    saved = store.read(key, ADMIN['id'])['data']['staff_mapping']
    stage = saved['shopify_resume']['id']
    with pytest.raises(PermissionError): payload('wrong-token', job, stage)
    with pytest.raises(PermissionError): payload(token, job, 'e' * 64)
    with pytest.raises(ValueError): payload(token, job, stage, 'not-a-role')
    item = manifest(saved)[0]
    data = b'RIFF0000WEBPfixture'
    item.update(size=len(data), content_hash=digest(data))
    with store.locked(key, ADMIN['id']) as (row, cur):
        row['data']['staff_mapping']['originals']['black-frame'].update(size_bytes=len(data), content_hash=digest(data))
    remote = Mock()
    response = Mock()
    def download(*args):
        sql.execute("INSERT INTO app_settings(key,value) VALUES(%s,'true'::jsonb)", (queue.CANCEL_KEY + job,))
        return item, response
    remote.api.get_psd_file_response.side_effect = download
    response.iter_content.return_value = iter([data])
    with pytest.raises(ValueError, match='cancelled'):
        payload(token, job, stage, 'black-frame', provider=remote)
    response.close.assert_called_once()


def test_attachment_route_requires_paired_bearer_and_never_caches_bytes(monkeypatch):
    from starlette.applications import Starlette
    from starlette.routing import Route
    from starlette.testclient import TestClient
    from product_upload_shopify_transfer import file_route
    handler = Mock(return_value={'files':[]})
    monkeypatch.setattr('product_upload_shopify_transfer.payload', handler)
    with TestClient(Starlette(routes=[Route('/files', file_route, methods=['POST'])])) as client:
        assert client.post('/files', json={}).status_code == 403
        assert client.post('/files', headers={'Authorization':'Bearer short'}, json={}).status_code == 403
        handler.assert_not_called()
        result = client.post('/files', headers={'Authorization':'Bearer ' + 'a' * 43},
                             json={'id':'fixture', 'stage':'b' * 64})
        assert result.status_code == 200
        assert result.json() == {'files':[]}
        assert 'no-store' in result.headers['cache-control']
        handler.assert_called_once_with('a' * 43, 'fixture', 'b' * 64, None)
