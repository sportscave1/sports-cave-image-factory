import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest
from unittest.mock import patch
import ads_posting_page as posting
import ads_posting_progress as progress


def completed_row():
    return {'submission_id': '11111111-1111-4111-8111-111111111111',
            'status': 'COMPLETE', 'campaign_name': 'Verified fixture campaign',
            'ad_results': [{'index': n, 'meta_ad_id': str(n),
                            'meta_ad_configured_status': 'PAUSED'} for n in (1, 2, 3)]}


class ProgressViewTests(unittest.TestCase):
    def test_cleanup_is_scoped_to_verified_owner_and_preserves_other_data(self):
        row = completed_row()
        for status, same_owner in [('COMPLETE', True), ('COMPLETE', False), ('FAILED', True), ('AMBIGUOUS', True)]:
            state = {progress.LAST_RESULT_KEY: {**row, 'status': status},
                     progress.NEW_CAMPAIGN_KEY: row['submission_id'],
                     posting.SUBMISSION_ID_KEY: row['submission_id'] if same_owner else 'new-draft',
                     posting.CSV_IMPORT_STATE_KEY: {'csv': b'original'},
                     posting.IMAGE_STATE_KEYS[0]: {'data': b'image'},
                     posting.posting_handoff.LOADED_KEY: {'source': 'fixture'},
                     'other_workflow': {'saved_package': 'permanent'}}
            with patch.object(progress.st, 'session_state', state), patch.object(progress.st, 'query_params', {}):
                progress.cleanup_completed()
            cleared = status == 'COMPLETE' and same_owner
            self.assertEqual(posting.CSV_IMPORT_STATE_KEY not in state, cleared)
            self.assertEqual(posting.IMAGE_STATE_KEYS[0] not in state, cleared)
            self.assertEqual(posting.posting_handoff.LOADED_KEY not in state, cleared)
            self.assertIn('other_workflow', state)

    def test_verified_success_names_and_links_all_ads(self):
        row = {**completed_row(), 'campaign_id': '10', 'adset_id': '11',
               'adset_name': 'Verified ad set'}
        for ad in row['ad_results']:
            ad['ad_name'] = f"Ad {ad['index']}"
        for ad_type, ads, selected in (
            (None, row['ad_results'], '1,2,3'),
            ('Instant Experience', [dict(row['ad_results'][0], expected_ad_count=1)], '1'),
            (posting.CAROUSEL_AD_TYPE, row['ad_results'][:1], '1'),
        ):
            with self.subTest(ad_type=ad_type), \
                 patch.object(progress, 'MetaPostingClient') as client, \
                 patch.object(progress.st, 'link_button') as button, \
                 patch.object(progress.st, 'write') as destination, \
                 patch.object(progress.st, 'text') as name:
                client.return_value.ad_account_id = 'act_123'
                progress._render_success({**row, 'ad_type': ad_type, 'ad_results': ads})
                self.assertEqual(button.call_args.args, (
                    'View created ads in Ads Manager',
                    'https://www.facebook.com/adsmanager/manage/ads?act=123'
                    f'&selected_campaign_ids=10&selected_adset_ids=11&selected_ad_ids={selected}',
                ))
                self.assertIn(row['adset_name'], destination.call_args.args[0])
                self.assertEqual([call.args[0] for call in name.call_args_list],
                                 [ad['ad_name'] for ad in ads])

    def test_incomplete_complete_record_is_not_success(self):
        row = completed_row()
        row['ad_results'][1]['meta_ad_configured_status'] = ''
        self.assertFalse(progress.verified_success(row))

    def test_late_status_response_cannot_restore_completed_run(self):
        row = completed_row()
        identity = row['submission_id']
        def late_response(_):
            progress.st.session_state.pop(progress.JOB_KEY, None)
            progress.st.session_state[posting.SUBMISSION_ID_KEY] = 'new-draft'
            return row
        app = AppTest.from_string('import ads_posting_progress as p; p.render_current()')
        app.session_state[progress.JOB_KEY] = identity
        with patch.object(progress.JOBS, 'snapshot', side_effect=late_response):
            app.run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state[posting.SUBMISSION_ID_KEY], 'new-draft')
        self.assertNotIn(progress.RECEIPT_KEY, app.session_state)

    def test_refresh_restores_failed_job_identity_before_form_defaults(self):
        fixture = Path(__file__).parent / 'fixtures/post_ad_compact_preview.py'
        app = AppTest.from_file(str(fixture), default_timeout=30)
        row = {**completed_row(), 'status': 'FAILED', 'needs_original_inputs': True}
        app.query_params[progress.QUERY_KEY] = row['submission_id']
        with patch.object(progress.JOBS, 'snapshot', return_value=row):
            app.run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state[posting.SUBMISSION_ID_KEY], row['submission_id'])
        app.button(key='posting_result_setup').click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state[posting.SUBMISSION_ID_KEY], row['submission_id'])

    def test_actual_form_stays_visible_and_success_resets_inputs(self):
        fixture = Path(__file__).parent / 'fixtures/post_ad_compact_preview.py'
        app = AppTest.from_file(str(fixture), default_timeout=30).run()
        app.text_area(key=posting.PRIMARY_TEXT_KEYS[0]).set_value('Unfinished copy').run()
        labels = [x.label for x in app.selectbox]
        row = completed_row()
        identity = app.session_state[posting.SUBMISSION_ID_KEY]
        row['submission_id'] = identity
        app.session_state[progress.JOB_KEY] = identity
        with patch.object(progress.JOBS, 'snapshot', return_value={**row, 'status': 'AD_CREATED', 'running_here': True}):
            app.run()
        self.assertFalse(app.exception)
        self.assertEqual(labels, [x.label for x in app.selectbox])
        self.assertEqual(app.text_area(key=posting.PRIMARY_TEXT_KEYS[0]).value, 'Unfinished copy')
        self.assertTrue(app.button(key=posting.STATE_PREFIX + 'create').disabled)
        with patch.object(progress.JOBS, 'snapshot', return_value=row):
            app.run()
        self.assertFalse(app.exception)
        self.assertNotEqual(app.session_state[posting.SUBMISSION_ID_KEY], identity)
        self.assertFalse(app.session_state[posting.PROCESSING_KEY])
        self.assertNotEqual(app.text_area(key=posting.PRIMARY_TEXT_KEYS[0]).value, 'Unfinished copy')
        self.assertNotIn(progress.QUERY_KEY, app.query_params)
        app.button(key='posting_success_close').click().run()
        self.assertFalse(app.exception)
        self.assertNotIn('Close', [b.label for b in app.button])
        self.assertNotEqual(app.session_state[posting.SUBMISSION_ID_KEY], identity)
        self.assertNotEqual(app.text_area(key=posting.PRIMARY_TEXT_KEYS[0]).value, 'Unfinished copy')
        self.assertEqual(app.session_state[posting.RUN_STATE_KEY], posting.RUN_STATE_DRAFT)
        self.assertEqual(app.session_state[posting.POSTING_MODE_KEY], 'New Campaign')
        self.assertEqual(app.session_state[progress.LAST_RESULT_KEY]['submission_id'], identity)

    def test_submission_immediate_progress_and_url_restoration(self):
        path = Path(__file__).with_name('meta_posting_progress_fixture.py')
        app = AppTest.from_file(str(path), default_timeout=20).run()
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertIn('Creating Meta Ads…', [item.value for item in app.subheader])
        identity = app.query_params['meta_posting_job']
        restored = AppTest.from_file(str(path), default_timeout=20)
        restored.query_params['meta_posting_job'] = identity
        restored.run()
        self.assertFalse(restored.exception)
        self.assertIn('Creating Meta Ads…', [item.value for item in restored.subheader])
        app.button[1].click().run()  # Release the test-only service gate.


    def test_close_clears_tracking_and_busy_without_changing_completed_campaign(self):
        row = completed_row()
        fixture = Path(__file__).parent / 'fixtures/post_ad_compact_preview.py'
        app = AppTest.from_file(str(fixture), default_timeout=30)
        app.session_state[progress.JOB_KEY] = row['submission_id']
        app.session_state[posting.SUBMISSION_ID_KEY] = row['submission_id']
        app.session_state[posting.PROCESSING_KEY] = True
        with patch.object(progress.JOBS, 'snapshot', return_value=row) as read, \
             patch.object(progress.JOBS, 'submit') as submit, patch.object(progress.JOBS, 'retry') as retry:
            app.run()
            self.assertFalse(app.session_state[posting.PROCESSING_KEY])
            app.button(key='posting_success_close').click().run()
            app.run()
            self.assertFalse(app.exception)
            self.assertNotIn(progress.JOB_KEY, app.session_state)
            self.assertNotIn(progress.RECEIPT_KEY, app.session_state)
            self.assertNotIn(progress.QUERY_KEY, app.query_params)
            self.assertEqual(app.session_state[progress.LAST_RESULT_KEY], row)
            self.assertNotEqual(app.session_state[posting.SUBMISSION_ID_KEY], row['submission_id'])
            self.assertNotIn('Dismiss', [b.label for b in app.button])
            self.assertEqual(read.call_count, 1)
            submit.assert_not_called()
            retry.assert_not_called()

    def test_late_error_cannot_pollute_a_new_draft(self):
        row = completed_row()
        def late_error(_):
            progress.clear()
            progress.st.session_state[posting.SUBMISSION_ID_KEY] = 'new-draft'
            raise TimeoutError('delayed previous job')
        app = AppTest.from_string('import ads_posting_progress as p; p.render_current()')
        app.session_state[progress.JOB_KEY] = row['submission_id']
        with patch.object(progress.JOBS, 'snapshot', side_effect=late_error):
            app.run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state[posting.SUBMISSION_ID_KEY], 'new-draft')
        self.assertNotIn('posting_status_failures', app.session_state)

    def test_navigation_preserves_draft_and_background_monitor(self):
        source = """
import streamlit as st
import ads_posting_page as posting
import ads_posting_progress as progress
progress.cleanup_completed()
page = st.radio('Page', ['Posting', 'Other'], key='fixture_route')
if page == 'Posting':
    st.text_area('Copy', key=posting.PRIMARY_TEXT_KEYS[0])
else:
    progress.preserve_draft_on_navigation()
    st.write('Other page remains usable')
progress.render_current()
"""
        app = AppTest.from_string(source).run()
        row = {**completed_row(), 'status': 'AD_CREATED', 'running_here': False, 'lease_active': True}
        app.session_state[posting.SUBMISSION_ID_KEY] = row['submission_id']
        app.session_state[progress.JOB_KEY] = row['submission_id']
        with patch.object(progress.JOBS, 'snapshot', return_value=row), patch.object(progress.JOBS, 'submit') as submit:
            app.text_area[0].set_value('Keep my original ad').run()
            app.radio[0].set_value('Other').run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state[posting.PRIMARY_TEXT_KEYS[0]], 'Keep my original ad')
            self.assertFalse(app.warning)
            self.assertTrue(app.expander)
            app.radio[0].set_value('Posting').run()
            self.assertEqual(app.text_area[0].value, 'Keep my original ad')
            submit.assert_not_called()

    def test_uncertain_job_preserves_draft_without_replay(self):
        app = AppTest.from_string('import ads_posting_progress as p; p.render_current()')
        row = {**completed_row(), 'status': 'AD_CREATED', 'running_here': False, 'lease_active': False}
        app.session_state[progress.JOB_KEY] = row['submission_id']
        app.session_state[posting.IMAGE_STATE_KEYS[0]] = {'data': b'original'}
        with patch.object(progress.JOBS, 'snapshot', return_value=row), patch.object(progress.JOBS, 'submit') as submit:
            app.run()
            self.assertFalse(app.exception)
            self.assertTrue(app.warning)
            self.assertEqual(app.session_state[posting.IMAGE_STATE_KEYS[0]], {'data': b'original'})
            self.assertNotIn(progress.NEW_CAMPAIGN_KEY, app.session_state)
            submit.assert_not_called()


if __name__ == '__main__': unittest.main()
