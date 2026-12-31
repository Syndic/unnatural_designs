"""Tests for classify_changed_paths.py.

Scoped to the script: the pure functions (is_branch_creation, listed_paths, select, classify,
format_outputs, invocations, emitted_sets) carry all the non-I/O logic, and TestMain covers which
source the paths come from. git is stubbed there; the caller workflows run the real diff on PRs.
"""

import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from meta.scripts.path_classification import classify_changed_paths
from meta.scripts.path_classification.classify_changed_paths import (
    MODULE,
    classify,
    emitted_sets,
    format_outputs,
    invocations,
    is_branch_creation,
    listed_paths,
    main,
    select,
)
from meta.scripts.path_classification.path_classification_pattern_sets import SETS

# Three sets, one overlapping path, so an independence bug shows up as a wrong pairing rather than
# a wrong single flag. `beta` carries two patterns, since a set holding more than one is the normal
# case.
_SETS = {"alpha": (r"^a/",), "beta": (r"^b/", r"^shared$"), "gamma": (r"^shared$",)}


class TestIsBranchCreation(unittest.TestCase):
    def test_all_zeros_short(self):
        self.assertTrue(is_branch_creation("0000000"))

    def test_all_zeros_full_sha(self):
        self.assertTrue(is_branch_creation("0" * 40))

    def test_real_sha(self):
        self.assertFalse(is_branch_creation("1bc92be0000"))

    def test_branch_ref(self):
        self.assertFalse(is_branch_creation("origin/main"))

    def test_empty(self):
        # An empty base is not a branch-creation sentinel; let the diff surface the error.
        self.assertFalse(is_branch_creation(""))


class TestListedPaths(unittest.TestCase):
    def test_blank_lines_are_not_paths(self):
        self.assertEqual(listed_paths("\na/x\n\n  \nb/y z\n"), ["a/x", "b/y z"])

    def test_nothing_listed(self):
        self.assertEqual(listed_paths("\n"), [])


class TestClassify(unittest.TestCase):
    def test_every_set_is_reported_not_just_the_hits(self):
        # The callers read `steps.<id>.outputs.<name>`, so a set that did not fire has to be
        # present and false rather than absent.
        self.assertEqual(classify(["a/x"], _SETS), {"alpha": True, "beta": False, "gamma": False})

    def test_sets_are_independent(self):
        self.assertEqual(classify(["shared"], _SETS), {"alpha": False, "beta": True, "gamma": True})

    def test_any_matching_file_is_enough(self):
        self.assertEqual(
            classify(["README.md", "b/y"], _SETS),
            {"alpha": False, "beta": True, "gamma": False},
        )

    def test_no_files(self):
        self.assertEqual(classify([], _SETS), {"alpha": False, "beta": False, "gamma": False})

    def test_no_sets(self):
        self.assertEqual(classify(["a/x"], {}), {})

    def test_patterns_self_anchor(self):
        # `re.search`, so an unanchored pattern matches anywhere; the anchoring belongs to the
        # pattern, not to this function.
        self.assertEqual(classify(["deep/a/x"], {"alpha": (r"^a/",)}), {"alpha": False})
        self.assertEqual(classify(["deep/a/x"], {"alpha": (r"a/",)}), {"alpha": True})


class TestSelect(unittest.TestCase):
    """`select` is the fail-closed guard on `--emit`, so its refusal is the thing under test.

    Unlike the rest of this suite it uses the real `SETS`, because what it does is resolve a
    caller's name against them. It reads the shared sets but asserts nothing about their contents;
    that is `test_path_classification_pattern_sets.py`'s job.
    """

    def test_returns_the_named_sets_in_the_order_asked_for(self):
        # The order reaches $GITHUB_OUTPUT, which keeps a run's log readable against the workflow
        # that produced it.
        self.assertEqual(list(select(["changed", "base"])), ["changed", "base"])

    def test_the_patterns_are_the_shared_ones(self):
        self.assertEqual(select(["base"])["base"], SETS["base"])

    def test_an_unknown_name_is_refused(self):
        # Not an empty set. A caller naming a set that does not exist would otherwise emit
        # `name=false` on every run and gate its steps off forever — the base image would quietly
        # stop being published and every check would stay green. Simplifying this to a
        # `SETS.get(name, ())` would pass every other test in the repo.
        with self.assertRaises(SystemExit):
            select(["base", "nope"])

    def test_the_refusal_names_every_missing_set_not_just_the_first(self):
        # The message is the whole diagnosis: the caller is a workflow, so nobody is at a REPL to
        # go looking. Fixture names must not be substrings of one another — an earlier pair
        # ("nope"/"alsonope") let a first-only message satisfy both assertions, so this test passed
        # on exactly the regression it exists to catch.
        with self.assertRaises(SystemExit) as caught:
            select(["ghost", "base", "phantom"])
        self.assertIn("ghost", str(caught.exception))
        self.assertIn("phantom", str(caught.exception))

    def test_no_names_selects_nothing(self):
        self.assertEqual(select([]), {})


class TestFormatOutputs(unittest.TestCase):
    def test_render(self):
        self.assertEqual(
            format_outputs({"python": True, "bazel": False}), "python=true\nbazel=false\n"
        )

    def test_order_follows_the_mapping(self):
        # The caller's `--emit` order reaches $GITHUB_OUTPUT unchanged, which keeps a run's log
        # readable against the workflow that produced it.
        self.assertEqual(format_outputs({"b": False, "a": False}), "b=false\na=false\n")

    def test_empty(self):
        self.assertEqual(format_outputs({}), "")


class TestInvocations(unittest.TestCase):
    """Reading a caller's command line back, the way the per-workflow tests need to."""

    def test_the_module_name_is_the_one_callers_run(self):
        self.assertEqual(MODULE, classify_changed_paths.__name__)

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


class TestMain(unittest.TestCase):
    """Where the paths come from, and that what they classify as reaches $GITHUB_OUTPUT."""

    def emitted(self, *argv: str, stdin: str = "", diff: str = "") -> str:
        """What `main` writes for `--emit python --emit go`. `self.git` is the stub git's calls."""
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            with (
                mock.patch.dict("os.environ", {"GITHUB_OUTPUT": str(output)}),
                mock.patch("sys.stdin", io.StringIO(stdin)),
                mock.patch.object(
                    subprocess, "run", return_value=mock.Mock(stdout=diff)
                ) as self.git,
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(main([*argv, "--emit", "python", "--emit", "go"]), 0)
            return output.read_text(encoding="utf-8")

    def test_paths_on_stdin_are_classified_without_asking_git(self):
        emitted = self.emitted("--paths-from-stdin", stdin="README.md\n\npyproject.toml\n")
        self.assertEqual(emitted, "python=true\ngo=false\n")
        self.git.assert_not_called()

    def test_an_empty_list_on_stdin_is_refused(self):
        for stdin in ("", "\n", " \n\n"):
            with self.subTest(stdin=stdin), self.assertRaises(SystemExit) as refused:
                self.emitted("--paths-from-stdin", stdin=stdin)
            self.assertIn("no changed paths", str(refused.exception))

    def test_an_empty_diff_classifies_as_nothing(self):
        self.assertEqual(self.emitted("--base", "origin/main"), "python=false\ngo=false\n")

    def test_a_base_is_diffed_from_the_merge_base(self):
        # Three dots: with two, whatever landed on the base since the branch was cut counts too.
        emitted = self.emitted("--base", "origin/main", stdin="pyproject.toml\n", diff="go.work\n")
        self.assertEqual(emitted, "python=false\ngo=true\n")
        self.assertIn("origin/main...HEAD", self.git.call_args.args[0])

    def test_a_new_branch_counts_as_changing_everything(self):
        self.assertEqual(self.emitted("--base", "0" * 40), "python=true\ngo=true\n")
        self.git.assert_not_called()


if __name__ == "__main__":
    unittest.main()
