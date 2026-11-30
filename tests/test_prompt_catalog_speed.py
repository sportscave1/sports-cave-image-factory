"""Freshness, isolation and failure recovery of repeated prompt catalogue reads."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import prompt_library as library


class CatalogReadTests(unittest.TestCase):
    def setUp(self):
        library._catalog_entries.cache_clear()
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.path = self.root / 'ads_page.py'
        self.text = 'Synthetic collector instructions — café ' * 12
        self.source = 'PROMPT = ' + repr(self.text) + '\n'
        self.path.write_text(self.source, encoding='utf-8')

    def read(self):
        return library.catalog(self.root)

    def test_same_size_edit_with_restored_timestamp_is_immediately_visible(self):
        self.assertEqual(self.read()[0].text, self.text)
        stamp = self.path.stat()
        self.path.write_text(self.source.replace('collector', 'COLLECTOR'), encoding='utf-8')
        os.utime(self.path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(self.read()[0].text, self.text.replace('collector', 'COLLECTOR'))

    def test_delete_recreate_and_alternate_roots_do_not_serve_stale_text(self):
        self.read()
        self.path.unlink()
        self.assertEqual(self.read(), [])
        self.path.write_text(self.source.replace('collector', 'COLLECTOR'), encoding='utf-8')
        self.assertEqual(self.read()[0].text, self.text.replace('collector', 'COLLECTOR'))
        other = self.root / 'other'
        other.mkdir()
        (other / self.path.name).write_text(self.source, encoding='utf-8')
        self.assertEqual(library.catalog(other)[0].text, self.text)

    def test_syntax_and_read_failures_propagate_and_recover(self):
        self.read()
        self.path.write_text('PROMPT = (', encoding='utf-8')
        with self.assertRaises(SyntaxError):
            self.read()
        self.path.write_text(self.source, encoding='utf-8')
        with patch.object(Path, 'read_text', side_effect=PermissionError('synthetic')):
            with self.assertRaises(PermissionError):
                self.read()
        self.assertEqual(self.read()[0].text, self.text)

    def test_fresh_return_lists_and_concurrent_readers(self):
        expected = self.read()
        self.read().clear()
        with ThreadPoolExecutor(max_workers=3) as executor:
            self.assertTrue(all(value == expected for value in executor.map(lambda _: self.read(), range(30))))
        self.assertIsNot(self.read(), expected)

    def test_text_files_are_fresh_and_extraction_remains_bounded(self):
        template = self.root / 'design_review_instructions.md'
        template.write_text('Original', encoding='utf-8')
        self.assertTrue(any(p.text == 'Original' for p in self.read()))
        template.write_text('Updated!', encoding='utf-8')
        self.assertTrue(any(p.text == 'Updated!' for p in self.read()))
        for n in range(80):
            self.path.write_text(self.source + f'OTHER = {n}\n', encoding='utf-8')
            self.read()
        self.assertLessEqual(library._catalog_entries.cache_info().currsize, 32)

    def test_interpolation_filtering_and_stale_release_validation_survive(self):
        source = 'PROMPT = f' + repr(self.text + '{product!r}') + '\nSTYLE_CSS = ' + repr(self.text) + '\n'
        self.path.write_text(source, encoding='utf-8')
        prompt, = self.read()
        self.assertTrue(prompt.text.endswith('⟪slot:0⟫'))
        self.path.write_text(source.replace('collector', 'COLLECTOR'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'changed in Git'):
            library.replace_source(prompt, self.path.read_text(encoding='utf-8'), library.digest(prompt.text), prompt.text)
        self.assertIn('COLLECTOR', self.read()[0].text)
