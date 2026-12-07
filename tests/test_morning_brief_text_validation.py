"""Character validation must preserve archived and newly submitted brief rules."""
import unittest

from home_sports_morning_brief import _text


class BriefTextValidation(unittest.TestCase):
    def test_every_unicode_code_point_matches_existing_rule(self):
        # Include a non-whitespace prefix/suffix so strip cannot hide a control.
        for code in range(0x110000):
            char = chr(code)
            value = 'a' + char + 'z'
            rejected = (code < 32 and char not in '\n\r\t') or 0xD800 <= code <= 0xDFFF
            try:
                actual = _text(value, 3, 'Story')
            except ValueError:
                if not rejected:
                    self.fail(f'Unexpected rejection at U+{code:04X}')
            else:
                if rejected or actual != value:
                    self.fail(f'Changed validation at U+{code:04X}')

    def test_type_length_strip_and_error_messages(self):
        for value in (None, 42, [], '', ' \t\n', 'four'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '^Story must contain 1 to 3 characters.$'):
                _text(value, 3, 'Story')
        self.assertEqual(_text(' \t abc \r\n', 3, 'Story'), 'abc')
        self.assertEqual(_text('a\n\r\tz', 5, 'Story'), 'a\n\r\tz')
        for value in ('a\x00z', 'a\x1fz', 'a\ud800z', 'a\udfffz'):
            with self.assertRaisesRegex(ValueError, '^Story contains an unsupported character.$'):
                _text(value, 3, 'Story')

    def test_full_length_boundary_and_invalid_character_positions(self):
        text = 'Synthetic sports news. ' * 2000
        self.assertEqual(_text(text, 50000, 'Brief'), text.strip())
        # Existing strip semantics remove whitespace controls at the edges.
        self.assertEqual(_text('\x0b' + text + '\x0b', 50000, 'Brief'), text.strip())
        for position in (1, len(text) // 2, len(text) - 2):
            for invalid in ('\x00', '\x0b', '\ud800'):
                value = text[:position] + invalid + text[position:]
                with self.assertRaises(ValueError):
                    _text(value, 50000, 'Brief')


if __name__ == '__main__':
    unittest.main()
