"""Tests for classify_changed_paths.py.

Scoped to the script: the pure functions (is_branch_creation, event_base, listed_paths, select,
classify, format_outputs) carry all the non-I/O logic, and TestMain covers which source the paths
come from. git is stubbed there; the caller workflows run the real diff on PRs.
"""

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from meta.scripts.path_classification.classify_changed_paths import (
    classify,
    event_base,
    format_outputs,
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


# It carries two events' fields at once, so reading the wrong one shows.
_PAYLOAD = {"before": "previous-tip", "pull_request": {"base": {"sha": "base-tip"}}}


class TestEventBase(unittest.TestCase):
    """What each event that starts a workflow is diffed against."""

    def test_a_pull_request_diffs_its_base_branch(self):
        self.assertEqual(event_base("pull_request", _PAYLOAD), "base-tip")

    def test_a_push_diffs_the_previous_tip(self):
        self.assertEqual(event_base("push", _PAYLOAD), "previous-tip")

    def test_a_manual_run_has_no_base(self):
        self.assertIsNone(event_base("workflow_dispatch", _PAYLOAD))

    def test_any_other_event_is_refused(self):
        for name in ("schedule", "pull_request_target", ""):
            with self.subTest(event=name), self.assertRaises(SystemExit) as refused:
                event_base(name, _PAYLOAD)
            self.assertIn(repr(name), str(refused.exception))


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


class TestMain(unittest.TestCase):
    """Where the paths come from, and that what they classify as reaches $GITHUB_OUTPUT."""

    def emitted(
        self,
        *argv: str,
        stdin: str = "",
        diff: str = "",
        event: str = "",
        payload: dict | None = None,
    ) -> str:
        """What `main` writes for `--emit python --emit go`. `self.git` is the stub git's calls."""
        with tempfile.TemporaryDirectory() as tmp:
            output, event_file = Path(tmp) / "output", Path(tmp) / "event.json"
            event_file.write_text(json.dumps(payload or {}), encoding="utf-8")
            environ = {
                "GITHUB_OUTPUT": str(output),
                "GITHUB_EVENT_NAME": event,
                "GITHUB_EVENT_PATH": str(event_file),
            }
            with (
                mock.patch.dict("os.environ", environ),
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

    def test_the_events_base_is_diffed_from_the_merge_base(self):
        for event, payload in (
            ("pull_request", {"pull_request": {"base": {"sha": "abc123"}}}),
            ("push", {"before": "abc123"}),
        ):
            with self.subTest(event=event):
                emitted = self.emitted(
                    "--base-from-event", event=event, payload=payload, diff="go.work\n"
                )
                self.assertEqual(emitted, "python=false\ngo=true\n")
                self.assertIn("abc123...HEAD", self.git.call_args.args[0])

    def test_a_push_creating_a_branch_counts_as_changing_everything(self):
        emitted = self.emitted("--base-from-event", event="push", payload={"before": "0" * 40})
        self.assertEqual(emitted, "python=true\ngo=true\n")
        self.git.assert_not_called()

    def test_a_manual_run_counts_as_changing_everything(self):
        emitted = self.emitted("--base-from-event", event="workflow_dispatch")
        self.assertEqual(emitted, "python=true\ngo=true\n")
        self.git.assert_not_called()

    def test_an_event_whose_payload_names_no_base_fails(self):
        """A base read as empty would diff HEAD against itself and turn every gate off."""
        for event in ("pull_request", "push"):
            with self.subTest(event=event), self.assertRaises(KeyError):
                self.emitted("--base-from-event", event=event)


if __name__ == "__main__":
    unittest.main()
