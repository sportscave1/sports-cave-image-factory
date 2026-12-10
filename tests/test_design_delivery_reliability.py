"""Synthetic incidents: unfinished delivery must stay visible without duplicating work."""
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


def test_gallery_separates_missing_delivery_from_delivered_artwork_and_user_deferral(monkeypatch):
    jobs = [dict(id='blocked', title='Missing PSD', stage=5, file_path='', cancelled=False,
                 label='Delivery incomplete · needs attention', detail='Master PSD download failed.'),
            dict(id='delivered', stage=5, file_path='/Review/Final.psd', label='Uploaded · needs review'),
            dict(id='deferred', stage=5, file_path='', label='Deferred · queue continues'),
            dict(id='cancelled', stage=5, file_path='', cancelled=True, label='Cancelled'),
            dict(id='published', stage=5, file_path='', label='Completed · uploaded'),
            dict(id='waiting', stage=0, file_path='', label='Pending')]
    listing = Mock(return_value=jobs)
    monkeypatch.setattr(queue, 'list_jobs', listing)
    assert gallery._incomplete_deliveries.__wrapped__() == [jobs[0]]
    listing.assert_called_once_with(display_only=True)


def test_gallery_explains_why_successful_folder_sync_has_no_new_design(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(gallery, '_incomplete_deliveries', lambda: [dict(
        id='fixture', title='Collector', detail='Master PSD download failed.',
        chat_url='https://chatgpt.com/g/g-p-6a1e449948e881919c1e345006d63654/c/00000000-0000-0000-0000-000000000001')])
    ui = AppTest.from_string('import design_review_page as g; g._delivery_alerts()').run()
    assert not ui.exception
    assert 'stopped before a verified Review PSD arrived' in ui.warning[0].value
    assert any('Master PSD download failed.' in item.value for item in ui.caption)
    link = ui.get('link_button')[0].proto
    assert link.label == 'Open saved design conversation'
    assert link.url.endswith('/00000000-0000-0000-0000-000000000001')
