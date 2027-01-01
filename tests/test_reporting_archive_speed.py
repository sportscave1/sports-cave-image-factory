"""Reporting archive executable safety contracts."""
from contextlib import ExitStack
from copy import deepcopy
import os
import unittest
from unittest.mock import MagicMock, patch

import reporting_store as store


USER = {'id': 'synthetic', 'email': 'synthetic@example.invalid', 'role': 'admin',
        'is_active': True, 'page_permissions': ['reporting']}


class ArchiveDownloadTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {'SPORTS_CAVE_REPORTING_OWNER_EMAIL':USER['email']}))
        self.backend=MagicMock();self.conn=self.backend.connect.return_value.__enter__.return_value
        self.cur=self.conn.cursor.return_value.__enter__.return_value
        self.stack.enter_context(patch.object(store,'_backend',return_value=self.backend))
        self.schema=self.stack.enter_context(patch.object(store,'require_schema',return_value={'ready':True}))

    def test_csv_bytes_filename_and_fallbacks(self):
        for row,expected in [({'csv_filename':'report.csv','csv_content':'Action,Detail\r\nWin,Café 🏆\r\n'},
                              {'filename':'report.csv','content':'Action,Detail\r\nWin,Café 🏆\r\n'.encode('utf-8-sig')}),
                             ({'csv_filename':None,'csv_content':None},
                              {'filename':'sports-cave-report.csv','content':b'\xef\xbb\xbf'})]:
            self.cur.fetchone.return_value=deepcopy(row)
            self.assertEqual(store.archive_csv(USER,'archive-id'),expected)
            self.schema.assert_called_with(read_only=True)

    def test_access_denied_before_database_read_for_both_helpers(self):
        for user in (None,{**USER,'is_active':False},{**USER,'account_status':'removed'},
                     {**USER,'role':'staff'},{**USER,'page_permissions':[]},
                     {**USER,'email':'different@example.invalid'}):
            for helper in (store.get_archive,store.archive_csv):
                with self.assertRaises(PermissionError):helper(user,'archive-id')
        self.backend.connect.assert_not_called();self.schema.assert_not_called()

    def test_missing_archive_keeps_failure(self):
        self.cur.fetchone.return_value=None
        self.assertEqual(store.get_archive(USER,'missing'),{})
        with self.assertRaisesRegex(store.ReportingStoreError,'The archived report was not found.'):
            store.archive_csv(USER,'missing')

    def test_storage_failure_is_not_empty_success(self):
        self.cur.execute.side_effect=RuntimeError('synthetic storage failure')
        with self.assertRaisesRegex(RuntimeError,'synthetic storage failure'):store.archive_csv(USER,'archive-id')
        self.cur.fetchone.assert_not_called()

    def test_schema_failure_prevents_query(self):
        self.schema.side_effect=store.ReportingStoreError('synthetic missing schema')
        with self.assertRaises(store.ReportingStoreError):store.archive_csv(USER,'archive-id')
        self.backend.connect.assert_not_called()

    def test_parameterised_lookup_freshness_and_narrow_payload(self):
        identity="not-an-id' OR 1=1 --"
        self.cur.fetchone.side_effect=[{'csv_filename':'a.csv','csv_content':'old'},
                                      {'csv_filename':'b.csv','csv_content':'new'}]
        self.assertEqual(store.archive_csv(USER,identity)['content'],b'\xef\xbb\xbfold')
        self.assertEqual(store.archive_csv(USER,identity)['content'],b'\xef\xbb\xbfnew')
        self.assertEqual(self.cur.execute.call_count,2)
        for call in self.cur.execute.call_args_list:
            sql,args=call.args
            self.assertNotIn(identity,sql);self.assertEqual(args,(identity,))
            self.assertIn('WHERE id=%s',sql);self.assertIn('LIMIT 1',sql)
            self.assertNotIn('SELECT *',sql)
        self.conn.commit.assert_not_called()

    def test_download_reuses_only_the_authorized_selection(self):
        self.cur.fetchone.return_value = dict(id='archive-id', csv_content='a,β', csv_filename='a.csv')
        archive = store.get_archive(USER, 'archive-id')
        actual = store.csv_from_archive(archive)
        self.assertEqual(self.cur.execute.call_count, 1)
        self.assertEqual(actual, store.archive_csv(USER, 'archive-id'))
        self.assertEqual(actual['content'], 'a,β'.encode('utf-8-sig'))
        with self.assertRaises(store.ReportingStoreError):
            store.csv_from_archive({})

    def test_full_archive_remains_normalised_and_complete(self):
        row={'id':24,'delivery_id':25,'staff_summaries':'[{"id":"synthetic"}]',
             'report_summary':'{"total_actions":12}','html_snapshot':'<p>Whole report</p>',
             'csv_content':'whole csv','csv_filename':'whole.csv'}
        self.cur.fetchone.return_value=row
        archive=store.get_archive(USER,'archive-id')
        self.assertEqual(archive['id'],'24');self.assertEqual(archive['staff_summaries'],[{'id':'synthetic'}])
        self.assertEqual(archive['html_snapshot'],'<p>Whole report</p>')
        self.assertEqual(archive['report_summary'],{'total_actions':12})
        self.assertEqual(archive['daily_execution_summary'],{})
