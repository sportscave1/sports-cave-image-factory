"""Synthetic archived exports and durable failures, without external I/O."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from PIL import Image, ImageCms

import auto_editions as editions
import orders_diagnostics as diagnostics
import prodigi_api_artwork as api
import prodigi_full_qa as qa
import orders_artwork_recovery as recovery
import prodigi_preparation as prep
from recovery_signals import checkpoint
from test_auto_editions import package
from test_prodigi_api_artwork import prepared
from test_prodigi_preparation import offline


@pytest.mark.parametrize('profile', ['missing', 'invalid', 'valid'])
def test_draft_checks_exact_archive_before_ingest(prepared, tmp_path, monkeypatch, profile):
    value, supplier, _, persist = prepared
    path = tmp_path / 'numbered.jpg'
    if profile == 'missing':
        export = editions.render_jpg(package(tmp_path), tmp_path, 2, path)
        assert export['icc_sha256'] is None and export['colour_profile'] == 'Unspecified'
    else:
        data = (ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
                if profile == 'valid' else b'broken')
        Image.new('RGB', (200, 100)).save(path, icc_profile=data)
    snap = value['snapshot']
    snap.update(draft_preparation=True, dimensions=[200, 100])
    snap['output'].update(sha256=editions.file_hash(path), bytes=path.stat().st_size)
    value['fingerprint'] = prep.digest(snap)
    monkeypatch.setattr('prodigi_artwork.fetch', lambda source, _: path if source['output'] == snap['output'] else None)
    link = MagicMock(side_effect=RuntimeError('stop before capability issuance'))
    with pytest.raises(RuntimeError, match='stop before'):
        api.run(value, supplier, lambda _: deepcopy(snap), link, persist)
    link.assert_called_once_with(snap)
    assert supplier.writes == [] and editions.file_hash(path) == snap['output']['sha256']
    assert 'submission' not in value and not value.get('write_intent')
    assert value['api_artwork']['phase'] == 'prepared'


def test_non_jpeg_draft_still_rejected(prepared, tmp_path, monkeypatch):
    value, supplier, _, persist = prepared
    path = tmp_path / 'wrong.png'
    Image.new('RGB', (200, 100)).save(path)
    snap = value['snapshot']
    snap['draft_preparation'] = True
    value['fingerprint'] = prep.digest(snap)
    monkeypatch.setattr('prodigi_artwork.fetch', lambda *_: path)
    with pytest.raises(ValueError, match='Expected a numbered JPEG'):
        api.run(value, supplier, lambda _: deepcopy(snap), None, persist)
    assert not supplier.writes and not value.get('api_artwork')


@pytest.mark.parametrize('phase', ['prepared', 'ingest_intent', 'verified'])
def test_restart_preserves_existing_intent_and_verification(prepared, monkeypatch, phase):
    value, supplier, _, persist = prepared
    snap = value['snapshot']
    snap['draft_preparation'] = True
    value['fingerprint'] = prep.digest(snap)
    receipt = dict(policy=api.POLICY, phase=phase, source_sha256=snap['output']['sha256'],
                   order_id=value['order_id'], item_id=value['item_id'], before=deepcopy(supplier.data),
                   name='fixture', attempts=0)
    value['api_artwork'] = receipt
    check = MagicMock(side_effect=ValueError('blocked'))
    monkeypatch.setattr(qa, 'check_draft_jpeg', check)
    link = MagicMock(side_effect=AssertionError('unexpected link'))
    def run():
        api.run(value, supplier, lambda _: deepcopy(snap), link, persist)
    if phase == 'verified':
        run()
        check.assert_not_called()
    else:
        if phase == 'ingest_intent':
            with pytest.raises(api.ReadUnavailable):
                run()
            check.assert_not_called()
            assert receipt['phase'] == phase
            receipt['ingest_absent']['at'] = '2020-01-01T00:00:00+00:00'
        with pytest.raises(ValueError, match='blocked'):
            run()
        check.assert_called_once_with(snap)
    assert not supplier.writes and not link.called


def report(monkeypatch, value):
    receipt = value['api_artwork']
    failure = value['last_failure']
    current = failure['message'] if failure['message'] == value['message'] else None
    row = dict(unit='1', status='Needs review', precedence=2, signin=False, repair=None,
               supplier=None, verified=receipt.get('phase') == 'verified', lookup=None,
               lookup_message=None, updated_at=datetime.now(timezone.utc),
               stage=failure['stage'], failure_at=failure['at'], api_phase=receipt.get('phase'),
               diagnostic=' '.join([failure['code'], value['message'], failure['message']]),
               qa_failure=current if failure['stage'] == 'dashboard_qa' else None,
               api_failure=current if failure['stage'] == 'api.artwork' else None)
    for kind in ('original', 'saved'):
        mismatch = receipt.get(kind + '_read_mismatch', {})
        row[kind + '_reads'] = mismatch.get('observations')
        row[kind + '_reason'] = mismatch.get('last_read', {}).get('reason')
    cursor = MagicMock()
    cursor.fetchall.return_value = [row]
    conn = MagicMock()
    conn.cursor.return_value = nullcontext(cursor)
    monkeypatch.setattr(diagnostics, 'read_connection', lambda _: nullcontext(conn))
    monkeypatch.setattr(prep, 'enabled', lambda: True)
    job, = diagnostics.feed(None, [])['jobs']
    result = checkpoint('orders', job)
    assert not result['recoverable'] and not result['attempts'] and not result['dispatch']
    assert 'private-fixture' not in str(result)
    return result, cursor.execute.call_args.args[0]


@pytest.mark.parametrize('icc, label', [(b'', 'Missing embedded ICC'), (b'bad', 'Invalid embedded ICC')])
def test_current_qa_blocker_only(monkeypatch, icc, label):
    blocker = recovery.INVALID if icc else recovery.COLOUR
    monkeypatch.setattr(qa, 'approve_original', lambda *a, **kw: dict(blockers=[blocker]))
    value = dict(status='Needs review', api_artwork=dict(phase='verified', source_sha256='a'))
    with pytest.raises(ValueError) as stop:
        api.ensure_quality(value, dict(output=dict(sha256='a')), None)
    value['message'] = str(stop.value)
    prep.record_failure(value, 'dashboard_qa', value['message'])
    result, sql = report(monkeypatch, value)
    assert result['evidence'] == ['Verification failed', 'Colour profile check', label, 'Supplier original verified']
    assert result['percent'] == 65 and result['state'] == 'failed'
    assert "value#>>'{last_failure,message}'=value->>'message'" in sql.split('AS qa_failure')[0]
    value['message'] = 'private-fixture'
    assert label not in report(monkeypatch, value)[0]['evidence']
