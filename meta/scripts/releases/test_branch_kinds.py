"""Tests for branch_kinds.py, and for the workflow steps that read it."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.releases import branch_kinds
from meta.scripts.releases.branch_kinds import EBF, OTHER, RELEASE, branch_kind, target_branch

_CI = RUNFILES_ROOT / ".github/workflows/ci.yml"
_SNAPSHOT_JOB = "snapshot-version-check"
_SNAPSHOT_MODULE = "meta.scripts.releases.check_snapshot_versions"


class TestBranchKind(unittest.TestCase):
    def test_kinds_by_prefix(self):
        for branch, kind in (
            ("release/20261205T1830Z", RELEASE),
            ("ebf/meta/devcontainer-base/v1.2.4", EBF),
            ("main", OTHER),
            ("feature/release/x", OTHER),
            ("release", OTHER),
            ("releases/x", OTHER),
            ("ebf-fix", OTHER),
            ("", OTHER),
        ):
            with self.subTest(branch=branch):
                self.assertEqual(branch_kind(branch), kind)


class TestTargetBranch(unittest.TestCase):
    def test_a_pull_request_answers_for_its_base(self):
        self.assertEqual(target_branch("ebf/x/v1.2.4", "refs/pull/7/merge"), "ebf/x/v1.2.4")

    def test_a_push_answers_for_the_branch_pushed(self):
        self.assertEqual(target_branch("", "refs/heads/release/2026"), "release/2026")

    def test_a_ref_that_is_no_branch_is_no_release_branch(self):
        for ref in ("refs/tags/release/x", "refs/pull/7/merge", ""):
            with self.subTest(ref=ref):
                self.assertEqual(branch_kind(target_branch("", ref)), OTHER)


class TestMain(unittest.TestCase):
    """The four cases the snapshot check's applicability is specified over."""

    def emitted(self, base_ref: str, ref: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            env = {"GITHUB_BASE_REF": base_ref, "GITHUB_REF": ref, "GITHUB_OUTPUT": str(output)}
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual(branch_kinds.main(), 0)
            return output.read_text(encoding="utf-8")

    def test_a_run_outside_actions_prints_and_writes_nothing(self):
        with patch.dict(os.environ, {"GITHUB_REF": "refs/heads/main"}, clear=True):
            self.assertEqual(branch_kinds.main(), 0)

    def test_a_push_to_main_applies(self):
        self.assertEqual(self.emitted("", "refs/heads/main"), "kind=other\n")

    def test_a_pull_request_into_main_applies(self):
        self.assertEqual(self.emitted("main", "refs/pull/7/merge"), "kind=other\n")

    def test_a_push_to_a_release_branch_does_not(self):
        self.assertEqual(self.emitted("", "refs/heads/release/20261205T1830Z"), "kind=release\n")

    def test_a_pull_request_into_an_ebf_release_branch_does_not(self):
        self.assertEqual(self.emitted("ebf/x/v1.2.4", "refs/pull/7/merge"), "kind=ebf\n")


class TestSnapshotJobReadsIt(unittest.TestCase):
    """The step conditions are the other half of the decision, and nothing else evaluates them.

    The check step's condition is written as "not a release branch" so that an output this module
    failed to write runs the check; the "not applicable" step's is its exact complement.
    """

    def setUp(self):
        workflow = yaml.safe_load(_CI.read_text(encoding="utf-8"))
        self.job = workflow["jobs"][_SNAPSHOT_JOB]
        self.steps = self.job["steps"]

    def step_index(self, predicate) -> int:
        found = [i for i, step in enumerate(self.steps) if predicate(step)]
        self.assertEqual(len(found), 1, f"expected exactly one such step, found {len(found)}")
        return found[0]

    def test_the_job_itself_is_unconditional(self):
        self.assertNotIn("if", self.job)

    def test_the_kind_is_computed_before_it_is_read(self):
        kind = self.step_index(lambda s: s.get("id") == "branch")
        self.assertIn("meta.scripts.releases.branch_kinds", self.steps[kind]["run"])
        self.assertNotIn("if", self.steps[kind])
        check = self.step_index(lambda s: _SNAPSHOT_MODULE in (s.get("run") or ""))
        self.assertLess(kind, check)

    def test_the_check_runs_unless_the_branch_is_a_release_branch(self):
        check = self.step_index(lambda s: _SNAPSHOT_MODULE in (s.get("run") or ""))
        self.assertEqual(
            self.steps[check]["if"],
            "steps.branch.outputs.kind != 'release' && steps.branch.outputs.kind != 'ebf'",
        )

    def test_not_applicable_is_reported_on_exactly_the_other_runs(self):
        skip = self.step_index(lambda s: "not applicable" in (s.get("run") or "").lower())
        self.assertEqual(
            self.steps[skip]["if"],
            "steps.branch.outputs.kind == 'release' || steps.branch.outputs.kind == 'ebf'",
        )
        self.assertIn("GITHUB_STEP_SUMMARY", self.steps[skip]["run"])

    def test_the_conditions_name_the_kinds_this_module_emits(self):
        self.assertEqual((RELEASE, EBF), ("release", "ebf"))


if __name__ == "__main__":
    unittest.main()
