"""Covers `shell`, which the classifier and `test_callers` both read `run:` scripts with."""

import unittest

from meta.scripts.common.shell import is_operator, tokenised_lines


class TokenisedLinesTest(unittest.TestCase):
    def test_only_kept_lines_are_tokenised(self):
        script = "echo 'unbalanced\nrun x --flag 'a b'\n"
        self.assertEqual(
            list(tokenised_lines(script, lambda line: "run" in line)),
            [("run x --flag 'a b'", ["run", "x", "--flag", "a b"])],
        )

    def test_a_continuation_joins_its_lines(self):
        ((_, words),) = tokenised_lines("run x \\\n  --emit go", lambda line: True)
        self.assertEqual(words, ["run", "x", "--emit", "go"])

    def test_a_comment_is_dropped(self):
        ((_, words),) = tokenised_lines("run x  # --emit go", lambda line: True)
        self.assertEqual(words, ["run", "x"])

    def test_a_quote_inside_a_comment_is_not_read(self):
        ((_, words),) = tokenised_lines("run x  # it's", lambda line: True)
        self.assertEqual(words, ["run", "x"])

    def test_a_comment_can_follow_an_operator(self):
        ((_, words),) = tokenised_lines("run x;# --emit go", lambda line: True)
        self.assertEqual(words, ["run", "x", ";"])

    def test_a_hash_that_does_not_start_a_word_is_text(self):
        for line, expected in (
            ("echo a#b && run x", ["echo", "a#b", "&&", "run", "x"]),
            ("echo ${v#p} && run x", ["echo", "${v#p}", "&&", "run", "x"]),
            ('echo "# not" && run x', ["echo", "# not", "&&", "run", "x"]),
            ("echo '#' && run x", ["echo", "#", "&&", "run", "x"]),
            ("echo \\# && run x", ["echo", "#", "&&", "run", "x"]),
        ):
            with self.subTest(line=line):
                ((_, words),) = tokenised_lines(line, lambda line: True)
                self.assertEqual(words, expected)

    def test_an_operator_is_a_word_of_its_own(self):
        ((_, words),) = tokenised_lines("a&&b 2>&1|c", lambda line: True)
        self.assertEqual(words, ["a", "&&", "b", "2", ">&", "1", "|", "c"])


class IsOperatorTest(unittest.TestCase):
    def test_operators_and_words(self):
        for word in ("&&", "|", ";", ">&", "<", "(", ")"):
            with self.subTest(word=word):
                self.assertTrue(is_operator(word))
        for word in ("x", "--emit", "2", "a&b"):
            with self.subTest(word=word):
                self.assertFalse(is_operator(word))


if __name__ == "__main__":
    unittest.main()
