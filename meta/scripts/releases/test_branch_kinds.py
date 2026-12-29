"""Tests for branch_kinds.py."""

import unittest

from meta.scripts.releases.branch_kinds import EBF, OTHER, RELEASE, branch_kind, target_branch


class TestBranchKind(unittest.TestCase):
    def test_kinds_by_prefix(self):
        for branch, kind in (
            ("release/20261205T1830Z", RELEASE),
            ("ebf/meta/devcontainer_base/v1.2.4", EBF),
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


if __name__ == "__main__":
    unittest.main()
