"""Tests for jsonc.py."""

import json
import unittest

from meta.scripts.common.jsonc import strip_jsonc


class TestJsoncReader(unittest.TestCase):
    """The reader config assertions stand on; a lenient one would make them vacuous."""

    def test_line_comment_is_dropped(self):
        self.assertEqual(json.loads(strip_jsonc('{\n// note\n"a": 1\n}')), {"a": 1})

    def test_block_comment_is_dropped(self):
        self.assertEqual(json.loads(strip_jsonc('{/* note */"a": 1}')), {"a": 1})

    def test_double_slash_inside_a_string_survives(self):
        # The failure this prevents: eating the rest of the line from a URL or an image
        # reference, which turns a real assertion into a parse error or a missing key.
        self.assertEqual(
            json.loads(strip_jsonc('{"a": "https://example.test/x", "b": 1}')),
            {"a": "https://example.test/x", "b": 1},
        )

    def test_lines_keep_their_numbers(self):
        self.assertEqual(strip_jsonc('{\n/* a\nb */\n// c\n"a": 1}').count("\n"), 4)

    def test_trailing_comma_is_dropped(self):
        self.assertEqual(json.loads(strip_jsonc('{"a": [1, 2,],}')), {"a": [1, 2]})

    def test_comma_inside_a_string_before_a_brace_survives(self):
        self.assertEqual(json.loads(strip_jsonc('{"a": "x,}"}')), {"a": "x,}"})

    def test_escaped_quote_does_not_end_the_string(self):
        self.assertEqual(
            json.loads(strip_jsonc(r'{"a": "he said \"//\"", "b": 2}')),
            {"a": 'he said "//"', "b": 2},
        )


if __name__ == "__main__":
    unittest.main()
