"""Holds renovate-derived-files.yml to what it refreshes, when, and in what order.

MODULE.bazel.lock's `facts` record what the Go module files resolve to, so its refresh has to run
when they moved, and after the step that settles them. The base-image pin is re-derived after the
refresh in turn, so the image is built against the settled lock. A Python change re-resolves
uv.lock and stops there: pip.parse reads uv.lock itself, so nothing about it is in the Bazel lock.
The workflow runs only on Renovate's PRs, so breaking any of that shows up on none of ours.

Conditions are evaluated against the outputs a kind of PR produces rather than compared as text, so
rewording one is free and changing what it means is not.
"""

import ast
import unittest

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.workflows import job_condition

_WORKFLOW = RUNFILES_ROOT / ".github/workflows/renovate-derived-files.yml"

# Each step by the one thing that makes it that step: a fragment of its `uses:` or `run:`.
_SETUP_UV = "astral-sh/setup-uv@"
_UV_LOCK = "uv lock"
_SETUP_GO = "actions/setup-go@"
_GO_TIDY = "go mod tidy"
_GO_SYNC = "go work sync"
_SETUP_BAZEL = "bazel-contrib/setup-bazel@"
_LOCK_REFRESH = "bazel mod deps --lockfile_mode=update"
_IMAGE_PIN = "meta.scripts.derived_files.sync_base_image_pin"
_COMMIT = "actions/commit-file-via-app"

# What the steps read, for each kind of PR. An output that is absent reads as empty, as on GitHub.
_GO_ONLY = {"steps.changed.outputs.go": "true"}
_BAZEL_ONLY = {"steps.changed.outputs.bazel": "true"}
_PYTHON_ONLY = {"steps.changed.outputs.python": "true"}


def find(steps: list[dict], fragment: str) -> int:
    """The position of the one step whose `uses:` or `run:` contains `fragment`."""
    found = [
        index
        for index, step in enumerate(steps)
        if fragment in step.get("uses", "") or fragment in step.get("run", "")
    ]
    if len(found) != 1:
        raise AssertionError(f"{len(found)} steps in {_WORKFLOW.name} contain {fragment!r}, not 1")
    return found[0]


def holds(condition: str, outputs: dict[str, str]) -> bool:
    """Whether an `if:` is true given `outputs`, for the operators these conditions use.

    Python's grammar already gives `and`, `or`, `==` and parentheses the precedence GitHub gives
    them, so it does the parsing. Anything else raises, rather than being guessed at.
    """

    def value(node: ast.expr) -> str | bool:
        match node:
            case ast.BoolOp(op=ast.And(), values=values):
                return all([value(each) for each in values])
            case ast.BoolOp(op=ast.Or(), values=values):
                return any([value(each) for each in values])
            case ast.Compare(left=left, ops=[ast.Eq()], comparators=[right]):
                return value(left) == value(right)
            case ast.Constant(value=str(text)):
                return text
            case ast.Attribute():
                return outputs.get(ast.unparse(node), "")
        raise AssertionError(f"cannot evaluate {ast.unparse(node)!r} in `if: {condition}`")

    python = condition.replace("&&", " and ").replace("||", " or ")
    return bool(value(ast.parse(python.strip(), mode="eval").body))


class TestHolds(unittest.TestCase):
    """The evaluator, since every condition below is read through it."""

    def test_and_binds_tighter_than_or(self):
        outputs = {"a.x": "true", "a.z": "set"}
        self.assertTrue(holds("a.x == 'true' || a.y == 'true' && a.z == ''", outputs))
        self.assertFalse(holds("(a.x == 'true' || a.y == 'true') && a.z == ''", outputs))

    def test_an_absent_output_is_empty(self):
        self.assertTrue(holds("a.x == ''", {}))

    def test_an_operator_it_does_not_know_is_refused(self):
        with self.assertRaises(AssertionError):
            holds("a.x != 'true'", {})


class TestDerivedFileRefreshes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
        cls.steps = cls.workflow["jobs"]["re-derive"]["steps"]

    def runs(self, fragment: str, outputs: dict[str, str]) -> bool:
        condition = job_condition(self.steps[find(self.steps, fragment)])
        return condition is None or holds(condition, outputs)

    def assert_order(self, *fragments: str):
        positions = [find(self.steps, fragment) for fragment in fragments]
        self.assertEqual(positions, sorted(positions), f"out of order: {fragments}")

    def test_go_manifests_trigger_the_workflow(self):
        # `True` is what YAML 1.1 reads a bare `on:` key as.
        paths = self.workflow[True]["pull_request"]["paths"]
        self.assertLessEqual({"**/go.mod", "go.work"}, set(paths))

    def test_every_input_that_restales_the_lock_refreshes_it(self):
        for name, outputs in {"go": _GO_ONLY, "bazel": _BAZEL_ONLY}.items():
            for step in (_SETUP_BAZEL, _LOCK_REFRESH):
                with self.subTest(changed=name, step=step):
                    self.assertTrue(self.runs(step, outputs))

    def test_a_python_change_does_not_refresh_the_bazel_lock(self):
        for step in (_SETUP_BAZEL, _LOCK_REFRESH):
            with self.subTest(step=step):
                self.assertFalse(self.runs(step, _PYTHON_ONLY))

    def test_a_python_change_upgrades_uv_lock(self):
        for step in (_SETUP_UV, _UV_LOCK):
            with self.subTest(step=step):
                self.assertTrue(self.runs(step, _PYTHON_ONLY))
        # `--upgrade` is what brings the transitive set along; a plain `uv lock` keeps every
        # version the manifest still allows.
        command = self.steps[find(self.steps, _UV_LOCK)]["run"].split()
        self.assertEqual(command, ["uv", "lock", "--upgrade"])

    def test_only_a_python_change_touches_uv_lock(self):
        for name, outputs in {"go": _GO_ONLY, "bazel": _BAZEL_ONLY}.items():
            with self.subTest(changed=name):
                self.assertFalse(self.runs(_UV_LOCK, outputs))

    def test_python_manifests_trigger_the_workflow(self):
        paths = self.workflow[True]["pull_request"]["paths"]
        self.assertLessEqual({"pyproject.toml", "uv.lock"}, set(paths))

    def test_a_go_change_is_tidied(self):
        for step in (_SETUP_GO, _GO_TIDY):
            with self.subTest(step=step):
                self.assertTrue(self.runs(step, _GO_ONLY))

    def test_the_image_pin_follows_the_bazel_manifests_only(self):
        # Go and Python cannot move the image, and its publish gate does not fire for them.
        self.assertTrue(self.runs(_IMAGE_PIN, _BAZEL_ONLY))
        for name, outputs in {"go": _GO_ONLY, "python": _PYTHON_ONLY}.items():
            with self.subTest(changed=name):
                self.assertFalse(self.runs(_IMAGE_PIN, outputs))

    def test_the_commit_is_unconditional(self):
        # Every refresh step gates itself, and the action skips a path with no diff. A condition
        # here could only drop a refresh that ran. A step that fails still stops the job before
        # this one, which is how a bump uv cannot resolve commits nothing.
        self.assertIsNone(job_condition(self.steps[find(self.steps, _COMMIT)]))

    def test_the_refresh_follows_what_it_reads(self):
        self.assert_order(_SETUP_GO, _GO_TIDY, _GO_SYNC, _SETUP_BAZEL, _LOCK_REFRESH)

    def test_the_image_pin_follows_the_refresh(self):
        self.assert_order(_LOCK_REFRESH, _IMAGE_PIN)

    def test_the_refreshed_locks_are_committed(self):
        self.assert_order(_SETUP_UV, _UV_LOCK, _COMMIT)
        self.assert_order(_LOCK_REFRESH, _IMAGE_PIN, _COMMIT)
        committed = self.steps[find(self.steps, _COMMIT)]["with"]["file-paths"].split()
        for path in ("uv.lock", "MODULE.bazel.lock"):
            with self.subTest(path=path):
                self.assertIn(path, committed)


if __name__ == "__main__":
    unittest.main()
