"""Synthetic incidents: unfinished delivery stays available to backend diagnostics without duplicating work."""
from unittest.mock import Mock

import design_review_page as gallery
import morning_design_queue as queue
from tests.test_design_execution_flow import prompts, RECEIPT


def test_every_design_workflow_includes_single_use_transfer_and_honest_closeout():
    for prompt in prompts():
        assert 'sports-cave-design-master.zip' in prompt
        assert 'A changed revision requires fresh retrieval' in prompt
        assert 'including HEAD, Range and preview requests' in prompt
        assert 'stream one GET to disk' in prompt
        assert 'exact byte count and the 8BPS signature' in prompt
        assert 'one fresh link for one bounded retry' in prompt
        assert 'without regenerating completed artwork' in prompt
        assert 'SC_DESIGN_BLOCKED:' in prompt
        assert 'UNREGISTERED_FILE_REFERENCE' in prompt
        assert 'absolute path of the completed local PSD or JSON' in prompt
        assert 'registered downloadable file attachments' in prompt


def test_old_snapshot_gets_transfer_recovery_without_changing_receipts():
    current = prompts()[-1]
    legacy = current.replace(current[current.index('**Master transfer and delivery checkpoints**'):current.index('Display references/artwork')], '')
    job = dict(id=RECEIPT, title='Collector', prompt=legacy)
    upgraded = queue._waiting_prompt(job)
    assert 'stream one GET to disk' in upgraded
    assert queue._output_key(job) == queue._output_key(dict(job, prompt=upgraded))
    assert queue._receipt(job) == queue._receipt(dict(job, prompt=upgraded))
    assert queue._waiting_prompt(dict(job, prompt=upgraded)) == upgraded


def test_backend_separates_missing_delivery_from_delivered_artwork_and_user_deferral(monkeypatch):
    jobs = [dict(id='blocked', title='Missing PSD', stage=5, file_path='', cancelled=False,
                 label='Delivery incomplete · needs attention', detail='Master PSD download failed.'),
            dict(id='delivered', stage=5, file_path='/Review/Final.psd', label='Uploaded · needs review'),
            dict(id='deferred', stage=5, file_path='', label='Deferred · queue continues'),
            dict(id='cancelled', stage=5, file_path='', cancelled=True, label='Cancelled'),
            dict(id='published', stage=5, file_path='', label='Completed · uploaded'),
            dict(id='waiting', stage=0, file_path='', label='Pending')]
    listing = Mock(return_value=jobs)
    monkeypatch.setattr(queue, 'list_jobs', listing)
    assert queue.incomplete_deliveries() == [jobs[0]]
    listing.assert_called_once_with(display_only=True)


def test_gallery_skips_delivery_diagnostics_but_retains_folder_errors(monkeypatch):
    from datetime import datetime, timezone
    from streamlit.testing.v1 import AppTest

    listing = Mock(side_effect=AssertionError('Gallery queried delivery history'))
    monkeypatch.setattr(queue, 'list_jobs', listing)
    folder = Mock(return_value=([], datetime.now(timezone.utc)))
    monkeypatch.setattr(gallery, '_folder', folder)
    ui = AppTest.from_string("import design_review_page as g; g._gallery(None, {'id':'test'})").run()
    assert not ui.exception and not ui.warning and not ui.expander
    assert ui.info[0].value == 'No PSDs match this view.'
    folder.side_effect = RuntimeError('Dropbox unavailable')
    ui.button[0].click().run()
    assert not ui.exception and not ui.expander
    assert ui.warning[0].value == 'Review folder sync failed. Select Refresh to try again.'
    listing.assert_not_called()
