"""Historical delivery reconciliation uses synthetic records and provider data."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
import morning_design_queue as queue
from tests.test_morning_design_queue import store, publish, VERIFY_OUTPUTS  # noqa: F401
from tests.test_auto_editions_jobs import database  # noqa: F401


def test_old_receipt_recovers_without_reopening_cancelled_or_deferred_jobs(store, monkeypatch):
    sql, token = store
    publish(sql, count=3)
    queue.discover(sql)
    sql.execute('SELECT id FROM morning_design_jobs ORDER BY title')
    keys = [str(row['id']) for row in sql.fetchall()]
    for key, message in zip(keys, ['Old delivery timed out.', 'Cancelled by user.', 'Moved to pending by user.']):
        sql.execute("UPDATE morning_design_jobs SET stage=5,message=%s,updated_at=now()-interval '30 days' WHERE id=%s", (message, key))
    queue.settings(False)
    seen = []
    def outputs(jobs):
        seen.extend(str(job['id']) for job in jobs)
        return {keys[0]: dict(stage=5, message='Verified late delivery; inspect artwork.',
                             source=dict(id='id:recovered', rev='verified', path_display='/Review/Recovered.psd'))}
    monkeypatch.setattr(queue, 'poll_outputs', outputs)
    assert queue.tick(token, [])['jobs'] == []
    assert seen == keys[:1]
    sql.execute('SELECT id,file_path,stage FROM morning_design_jobs ORDER BY title')
    rows = sql.fetchall()
    assert rows[0]['file_path'] == '/Review/Recovered.psd'
    assert all(row['stage'] == 5 for row in rows)
    assert [row['file_path'] for row in rows[1:]] == ['', '']


def test_two_edits_of_same_psd_require_an_exact_edit_receipt(monkeypatch):
    import design_review_page as gallery
    import design_review_metadata as metadata
    from psd_directory import REVIEW_FOLDER, REVIEW_METADATA_FOLDER
    jobs = [dict(id=str(uuid4()), section='edit', file_id='id:canonical', file_rev=rev, prompt='saved')
            for rev in ('first', 'second')]
    source = dict(id='id:canonical', rev='new', name='Selected.psd', path_display=REVIEW_FOLDER+'/Selected.psd', size=100, **{'.tag':'file'})
    sidecar = dict(id='id:json', rev='json', name='Selected.upload.json', path_display=REVIEW_METADATA_FOLDER+'/Selected.upload.json')
    value = dict(dropbox_file_id=source['id'], dropbox_revision=source['rev'], dropbox_path=source['path_display'])
    monkeypatch.setattr('product_upload_services.Dropbox', lambda: SimpleNamespace(metadata_if_present=lambda _: source))
    monkeypatch.setattr(gallery, '_folder_entries', lambda *_: [sidecar])
    monkeypatch.setattr(metadata, '_read_sidecar', lambda *_: (value, sidecar))
    monkeypatch.setattr(metadata, '_handoff_details', lambda *_: dict(review_status='ready_for_review'))
    assert VERIFY_OUTPUTS(jobs) == VERIFY_OUTPUTS(jobs[::-1]) == {}
    value.update(review_edit_job_id=jobs[1]['id'], review_edit_source_id='id:canonical', review_edit_source_revision='second')
    assert list(VERIFY_OUTPUTS(jobs)) == [jobs[1]['id']]
    assert list(VERIFY_OUTPUTS(jobs[::-1])) == [jobs[1]['id']]
    value['review_edit_source_revision'] = 'wrong'
    assert VERIFY_OUTPUTS(jobs) == {}
    value['review_edit_job_id'] = str(uuid4())
    assert VERIFY_OUTPUTS(jobs) == {}


def test_sidecar_cache_is_revision_and_path_bound_and_does_not_cache_failures(monkeypatch):
    import design_review_metadata as metadata
    queue._sidecar_cache.clear()
    row = dict(id='id:cache-test', rev='r1', path_display='/Review/JSON/Final.upload.json', size=20)
    read = Mock(side_effect=lambda _, meta: (dict(value=meta['rev']), deepcopy(meta)))
    monkeypatch.setattr(metadata, '_read_sidecar', read)
    first = queue._receipt_sidecar(None, row)
    first[0]['value'] = 'caller mutation'
    assert queue._receipt_sidecar(None, row)[0] == dict(value='r1')
    assert read.call_count == 1
    queue._receipt_sidecar(None, dict(row, rev='r2'))
    queue._receipt_sidecar(None, dict(row, path_display='/Review/JSON/Renamed.upload.json'))
    assert read.call_count == 3
    failed = dict(row, rev='error')
    read.side_effect = ValueError('transient')
    for _ in range(2):
        with pytest.raises(ValueError, match='transient'):
            queue._receipt_sidecar(None, failed)
    assert read.call_count == 5
    queue._sidecar_cache.clear()
