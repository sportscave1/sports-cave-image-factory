"""Files metadata keeps labels, source identity and path access boundaries."""
import unittest
from unittest.mock import patch
import files_upload_api as api


class FilesMetadataTests(unittest.TestCase):
    def test_display_and_tooltip_share_work_without_changing_timezone_rules(self):
        cases = [('2026-11-29T01:02:03Z', 'Asia/Manila', '29 Nov 2026, 9:02 AM', 'PHT'),
                 ('2026-04-04T16:30:00Z', 'Australia/Sydney', '5 Apr 2026, 2:30 AM', 'AEST'),
                 ('2026-04-04T15:30:00Z', 'Australia/Sydney', '5 Apr 2026, 2:30 AM', 'AEDT'),
                 ('2026-11-29T01:02:03Z', 'invalid-zone', '29 Nov 2026, 1:02 AM', 'UTC')]
        for value, zone, label, suffix in cases:
            with self.subTest(zone=zone, value=value):
                self.assertEqual(api._files_timestamp_labels(value, zone), (label, label+' '+suffix))
                self.assertEqual(api._format_files_timestamp(value, zone), label)
                self.assertEqual(api._format_files_timestamp(value, zone, include_zone=True), label+' '+suffix)
        for value in ('', None, 'invalid'):
            self.assertEqual(api._files_timestamp_labels(value, 'UTC'), ('-', '-'))

    def test_one_suffix_and_one_modified_label_pair_per_file(self):
        entry = {'.tag': 'file', 'name': 'Art.JPG', 'path_display': '/Team/Art.JPG',
                 'id': 'id:one', 'rev': 'r1', 'server_modified': '2026-11-29T01:02:03Z'}
        with patch.object(api, 'PurePosixPath', wraps=api.PurePosixPath) as path, \
             patch.object(api, '_files_timestamp_labels', wraps=api._files_timestamp_labels) as labels:
            item = api._public_file_item(entry, '/Team', timezone_name='Asia/Manila')
        self.assertEqual(path.call_count, 1)
        self.assertEqual(labels.call_count, 2)  # Modified pair plus empty folder activity.
        self.assertEqual(item['modified_tooltip_label'], item['modified_label']+' PHT')
        self.assertEqual((item['kind'], item['type'], item['tooltip_type']), ('image', 'JPEG image', 'JPG File'))
        self.assertEqual((item['id'], item['revision']), ('id:one', 'r1'))
        self.assertEqual(entry['name'], 'Art.JPG')

    def test_unicode_suffix_labels_preserve_original_uppercase(self):
        item = api._public_file_item({'name':'Art.\u0130', 'path_display':'/Team/Art.\u0130'}, '/Team')
        self.assertEqual(item['type'], '\u0130 file')
        self.assertEqual(item['tooltip_type'], '\u0130 File')

    def test_path_escape_remains_denied_and_folders_keep_activity(self):
        for path in ('/Other/Art.jpg', '/Team2/Art.jpg', ''):
            self.assertIsNone(api._public_file_item({'path_display':path}, '/Team'))
        with self.assertRaises(ValueError):
            api._public_file_item({'path_display':'/Team/../secret.jpg'}, '/Team')
        item = api._public_file_item({'.tag':'folder', 'name':'Team', 'path_display':'/Team',
            'latest_activity':'2026-11-29T01:02:03Z'}, '/Team', timezone_name='Asia/Manila')
        self.assertTrue(item['protected'])
        self.assertEqual(item['modified_label'], '-')
        self.assertEqual(item['latest_activity_tooltip_label'], '29 Nov 2026, 9:02 AM PHT')


if __name__ == '__main__':
    unittest.main()
