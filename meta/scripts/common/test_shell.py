"""Covers `shell`, which every reader of a `run:` script's commands goes through."""

import unittest

from meta.scripts.common.shell import (
    hands_script_to_shell,
    is_compound,
    is_operator,
    runs_inline_script,
    tokenised_lines,
)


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
        self.assertEqual(words, ["a", "&&", "b", ">&", "1", "|", "c"])

    def test_only_a_number_that_names_a_file_descriptor_is_dropped(self):
        for line, expected in (
            ("run x 2> out", ["run", "x", ">", "out"]),
            ("run x 2>&1 10<in", ["run", "x", ">&", "1", "<", "in"]),
            ("run x;2>out y", ["run", "x", ";", ">", "out", "y"]),
            ("run x 2>&1>out y", ["run", "x", ">&", "1", ">", "out", "y"]),
            ("run x 2>& 1>out y", ["run", "x", ">&", "1", ">", "out", "y"]),
            ("run --timeout 15 > out", ["run", "--timeout", "15", ">", "out"]),
            ("run x2> out", ["run", "x2", ">", "out"]),
            ("run '2'> out", ["run", "2", ">", "out"]),
            ("run \\2> out", ["run", "2", ">", "out"]),
            ("run '2> out'", ["run", "2> out"]),
            ("run 2<(x)", ["run", "2", "<(", "x", ")"]),
        ):
            with self.subTest(line=line):
                ((_, words),) = tokenised_lines(line, lambda line: True)
                self.assertEqual(words, expected)


class IsOperatorTest(unittest.TestCase):
    def test_operators_and_words(self):
        for word in ("&&", "|", ";", ">&", "<", "(", ")"):
            with self.subTest(word=word):
                self.assertTrue(is_operator(word))
        for word in ("x", "--emit", "2", "a&b", ""):
            with self.subTest(word=word):
                self.assertFalse(is_operator(word))


class IsCompoundTest(unittest.TestCase):
    def test_more_than_one_command(self):
        for script in (
            "a && b",
            "a || b",
            "a; b",
            "a | b",
            "a |& b",
            "a &",
            "a > log 2>&1 &",
            "a\nb",
            "# why\na",
            "a\n# why",
            "echo $(date)",
            'echo "v=$(date)" >> out',
            "echo `date`",
            'echo "`date`"',
            "mapfile -t x < <(a)",
            "a > >(b)",
            "(a)",
            "echo a#b; c",
            "echo \\' ; b \\'",
            "echo a \\\\\nb",
            "echo 'never closed",
        ):
            with self.subTest(script=script):
                self.assertTrue(is_compound(script))

    def test_one_command(self):
        for script in (
            "pytest -v\n",
            "a \\\n  --b \\\n  --c\n",
            'echo "x" >> "$OUT"',
            "a > log 2>&1",
            "a &> log",
            "a &>> log",
            "a >| log",
            'a <<< "$X"',
            "grep -E 'a|b;c' file",
            'echo "a; (b) && c"',
            "echo '$(x)' '`y`'",
            'echo "\\$5; \\"b\\""',
            "echo a\\;b",
            "a  # then; it's (b)",
            "a ${{ x || 'y' }} ${{ needs.b.result && (c) }}",
            "a ${{ x\n  && y }}",
        ):
            with self.subTest(script=script):
                self.assertFalse(is_compound(script))


class HandsScriptToShellTest(unittest.TestCase):
    def test_a_shell_given_a_script(self):
        for command in (
            "bash -c 'a && b'",
            "/bin/sh -ec a",
            "env FOO=1 bash -c a",
            "docker run --rm image bash -c a",
            "bash -e -c a",
            "bash -o pipefail -c a",
            "bash --noprofile --norc -eo pipefail -c a",
            "bash --rcfile x -c a",
            "zsh +x -c a",
            "bash 2> log -c a",
            "bash 2>&1>log -c a",
            "docker run --rm --entrypoint bash img -c 'a && b'",
            "docker run --rm --entrypoint=/bin/bash img -c 'a && b'",
            "docker run --entrypoint bash -v a:b img -ec a",
        ):
            with self.subTest(command=command):
                self.assertTrue(hands_script_to_shell(command))

    def test_a_shell_given_a_here_string(self):
        for command in (
            "bash <<< 'a; b'",
            "bash<<<a",
            "<<< 'a; b' bash",
            "bash -eu 2> log <<< 'a; b'",
            "bash -s one <<< 'a; b'",
            "docker run -i image bash <<< 'a; b'",
            "docker run -i --entrypoint bash image <<< 'a; b'",
        ):
            with self.subTest(command=command):
                self.assertTrue(hands_script_to_shell(command))

    def test_an_eval(self):
        for command in ("eval 'a && b'", 'X=1 eval "$Y"', "command eval a"):
            with self.subTest(command=command):
                self.assertTrue(hands_script_to_shell(command))

    def test_anything_else(self):
        for command in (
            "bash script.sh",
            "bash script.sh -c a",
            "docker run --rm image bash script.sh",
            "python3 -c a",
            "echo 'bash -c a'",
            "bash --norc",
            "bash < script.sh",
            "bash script.sh <<< 'a; b'",
            "cat <<< 'a; b'",
            "docker run --entrypoint bash img script.sh",
            "docker run --entrypoint=python3 img -c a",
            "env SHELL=bash tool -c a",
            "yq eval '.a' file",
        ):
            with self.subTest(command=command):
                self.assertFalse(hands_script_to_shell(command))


class RunsInlineScriptTest(unittest.TestCase):
    def test_an_entrypoint_is_found_past_an_image_that_is_not_known(self):
        argv = ["docker", "run", "--entrypoint", "bash", None]
        self.assertTrue(runs_inline_script([*argv, "-c", "a"]))
        self.assertFalse(runs_inline_script([*argv, "script.sh"]))

    def test_an_unknown_word_is_neither_a_shell_nor_a_flag(self):
        self.assertFalse(runs_inline_script([None, *["-c", "a"]]))
        self.assertFalse(runs_inline_script(["bash", None, *["-c", "a"]]))
        self.assertTrue(runs_inline_script(["bash", *["-o"], None, *["-c", "a"]]))


if __name__ == "__main__":
    unittest.main()
