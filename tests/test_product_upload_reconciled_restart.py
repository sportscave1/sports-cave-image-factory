"""Repaired publication can resume only against the current source and eight files."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

import product_upload_staff_mapping as mapping
import product_upload_services
from product_upload_package import ORDER


@pytest.fixture
def handoff(monkeypatch):
    source = dict(id='id:master', rev='r1', content_hash='b' * 64)
    saved = dict(job='delivery', source=source, mode='LIVE', version='a' * 64,
                 ready_tag='sc-companion-ready-' + 'a' * 32, folder='/Fixture/WEBP', originals={},
                 files=[dict(role=role, filename=role + '.webp') for role in ORDER])
    files = {}
    for item in saved['files']:
        path = saved['folder'] + '/' + item['filename']
        info = dict(id='id:' + item['role'], rev='r1', content_hash='c' * 64,
                    size=42, path_display=path)
        files[path] = info
        if item['role'] in {'black-frame', 'oak-frame', 'white-frame', 'unframed', 'size-guide'}:
            saved['originals'][item['role']] = dict(file_id=info['id'], revision=info['rev'],
                content_hash=info['content_hash'], size_bytes=info['size'])
    row = dict(id='intake', mode='LIVE', data=dict(source=deepcopy(source), staff_mapping=saved))
    job = dict(id='delivery', intake_id='intake', worker_actor='owner', source_id='id:master', source_rev='r1')
    monkeypatch.setattr(mapping.Intakes, 'read', lambda *args: row)
    monkeypatch.setattr(mapping, 'published_product', lambda *args: True)
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: SimpleNamespace(metadata_if_present=files.get))
    return row, job, saved, files


def test_complete_reconciled_package_returns_its_stable_version(handoff):
    row, job, saved, files = handoff
    before = deepcopy(row)
    assert mapping.reconciled_version(None, job) == saved['version']
    assert row == before  # This preflight is read-only, not a verification receipt.


@pytest.mark.parametrize('fault', ['delivery', 'source', 'mode', 'tag', 'roles', 'core', 'publication', 'missing'])
def test_incomplete_or_unrelated_evidence_cannot_resume(handoff, monkeypatch, fault):
    row, job, saved, files = handoff
    if fault == 'delivery': saved['job'] = 'retired-delivery'
    if fault == 'source': row['data']['source']['rev'] = 'changed'
    if fault == 'mode': row['mode'] = 'UPDATE'
    if fault == 'tag': saved['ready_tag'] = 'another-package'
    if fault == 'roles': saved['files'].pop()
    if fault == 'core': saved['originals'].pop('white-frame')
    if fault == 'publication': monkeypatch.setattr(mapping, 'published_product', lambda *args: None)
    if fault == 'missing': files.pop(saved['folder'] + '/office.webp')
    assert mapping.reconciled_version(None, job) is None


def test_changed_core_file_fails_closed(handoff):
    row, job, saved, files = handoff
    files[saved['folder'] + '/black-frame.webp']['content_hash'] = 'changed'
    with pytest.raises(ValueError, match='changed after approval'):
        mapping.reconciled_version(None, job)


def test_provider_outage_is_not_a_full_restart(handoff, monkeypatch):
    monkeypatch.setattr(mapping, 'published_product', lambda *args: (_ for _ in ()).throw(ConnectionError('offline')))
    with pytest.raises(ConnectionError, match='offline'):
        mapping.reconciled_version(None, handoff[1])
