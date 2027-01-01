"""Tests for classifier_invocations.py."""

import unittest

from meta.scripts.path_classification.classifier_invocations import (
    MODULE,
    emitted_sets,
    invocations,
)


class TestInvocations(unittest.TestCase):
    def test_continued_lines_are_one_command(self):
        script = (
            f'python3 -m {MODULE} \\\n  --base "$base" \\\n  --emit changed \\\n  --emit base\n'
        )
        self.assertEqual(
            invocations(script), [["--base", "$base", "--emit", "changed", "--emit", "base"]]
        )

    def test_quotes_are_removed_as_the_shell_removes_them(self):
        argv = invocations(f'python3 -m {MODULE} --base b --emit "base"')
        self.assertEqual(argv, [["--base", "b", "--emit", "base"]])

    def test_a_file_merely_containing_the_name_is_not_an_invocation(self):
        script = "pytest meta/scripts/path_classification/test_classify_changed_paths.py"
        self.assertEqual(invocations(script), [])

    def test_a_module_merely_containing_the_name_is_not_an_invocation(self):
        script = "python3 -m meta.scripts.path_classification.test_classify_changed_paths"
        self.assertEqual(invocations(script), [])

    def test_another_command_on_the_line_keeps_its_own_arguments(self):
        script = f"python3 -m {MODULE} --base b --emit go && other --emit y  # it's"
        self.assertEqual(invocations(script), [["--base", "b", "--emit", "go"]])

    def test_a_redirect_is_not_an_argument(self):
        for script in (
            f"python3 -m {MODULE} --base b --emit go 2>&1",
            f"python3 -m {MODULE} --base b --emit go > out.txt",
        ):
            with self.subTest(script=script):
                self.assertEqual(invocations(script), [["--base", "b", "--emit", "go"]])

    def test_an_unbalanced_quote_on_another_line_does_not_matter(self):
        script = f"echo don't\npython3 -m {MODULE} --base b --emit go\n"
        self.assertEqual(invocations(script), [["--base", "b", "--emit", "go"]])


class TestEmittedSets(unittest.TestCase):
    def test_both_argparse_spellings(self):
        self.assertEqual(
            emitted_sets(["--base", "b", "--emit=python", "--emit", "go"]), ["python", "go"]
        )

    def test_either_source_of_paths(self):
        self.assertEqual(emitted_sets(["--paths-from-stdin", "--emit", "go"]), ["go"])

    def test_arguments_the_step_would_refuse_raise(self):
        # Argparse exits, exactly as the step would.
        for argv in (
            ["--base", "b"],
            ["--emit", "go"],
            ["--base", "b", "--paths-from-stdin", "--emit", "go"],
        ):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                emitted_sets(argv)


if __name__ == "__main__":
    unittest.main()
