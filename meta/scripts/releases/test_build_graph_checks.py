"""Tests for the two checks that ask the build graph: publishing targets and source coverage.

Both take `bazel query`'s answer as a list of labels, so the fixtures are label lists; running the
query is CI's.
"""

import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from meta.scripts.releases import bazel_query, check_publishing_targets, check_source_coverage
from meta.scripts.releases.bazel_query import bazel_flags
from meta.scripts.releases.check_publishing_targets import PUBLISHING_KINDS, QUERY
from meta.scripts.releases.ware_registry import Ware

_IMAGE = Ware("images/base", "images/base/VERSION", "image", "//images/base:push")
_TOOL = Ware("tools/thing", "tools/thing/pyproject.toml", "tool", "//tools/thing:push")
_PATTERNS = (r"^images/base/", r"^MODULE\.bazel$")


class TestPublishingTargetsCheck(unittest.TestCase):
    def findings(self, *labels: str) -> list[str]:
        return check_publishing_targets.findings(labels, (_IMAGE, _TOOL))

    def test_every_publishing_target_registered_passes(self):
        self.assertEqual(self.findings("//images/base:push", "//tools/thing:push"), [])

    def test_an_oci_push_outside_every_registered_ware_fails(self):
        (finding,) = self.findings("//images/base:push", "//tools/thing:push", "//apps/new:push")
        self.assertIn("`//apps/new:push` is a publishing target and no registered ware's", finding)

    def test_a_second_push_beside_a_registered_one_fails(self):
        # Same package as a ware is not the same as being the ware's publishing target.
        (finding,) = self.findings(
            "//images/base:push", "//tools/thing:push", "//images/base:push2"
        )
        self.assertIn("`//images/base:push2`", finding)

    def test_a_registered_target_the_build_does_not_have_fails(self):
        (finding,) = self.findings("//images/base:push")
        self.assertIn("ware `tools/thing` names publishing target `//tools/thing:push`", finding)

    def test_the_query_asks_for_exactly_the_publishing_kinds(self):
        self.assertIn("oci_push", PUBLISHING_KINDS)
        self.assertEqual(QUERY, 'kind("^(oci_push) rule$", //...)')


class TestBazelFlags(unittest.TestCase):
    def test_flags_follow_a_double_dash(self):
        self.assertEqual(bazel_flags([]), [])
        self.assertEqual(bazel_flags(["--", "--config=ci"]), ["--config=ci"])

    def test_anything_else_is_refused(self):
        with self.assertRaises(SystemExit):
            bazel_flags(["--config=ci"])


class TestSourceCoverageCheck(unittest.TestCase):
    def findings(self, *labels: str) -> list[str]:
        paths = check_source_coverage.tracked_paths(labels)
        return check_source_coverage.findings(_IMAGE, paths, _PATTERNS)

    def test_inputs_inside_the_set_pass(self):
        self.assertEqual(
            self.findings(
                "//images/base:scripts/a.sh", "//images/base:BUILD.bazel", "//:MODULE.bazel"
            ),
            [],
        )

    def test_an_input_outside_the_set_fails(self):
        (finding,) = self.findings("//images/base:scripts/a.sh", "//libs/shared:helper.sh")
        self.assertTrue(finding.startswith("libs/shared/helper.sh:1: is a build input of "))
        self.assertIn("`image`", finding)

    def test_a_root_package_input_outside_the_set_fails(self):
        (finding,) = self.findings("//:.bazelrc")
        self.assertTrue(finding.startswith(".bazelrc:1: "))

    def test_another_repositorys_label_is_refused(self):
        for label in (
            "@rules_oci//oci:defs.bzl",
            "@@rules_pkg+//pkg:tar.bzl",
            "@devcontainers_base_debian_linux_amd64//:blobs/sha256/abc",
        ):
            with self.subTest(label=label):
                with self.assertRaises(SystemExit) as raised:
                    self.findings(label)
                self.assertIn(label, str(raised.exception))

    def test_an_input_reported_twice_is_one_finding(self):
        self.assertEqual(len(self.findings("//libs/shared:a.sh", "//libs/shared:a.sh")), 1)

    def test_the_query_asks_for_this_repositorys_sources_and_the_files_that_define_targets(self):
        self.assertEqual(
            check_source_coverage.query_for(_IMAGE),
            'filter("^//", kind("source file", deps(//images/base:push)) '
            "union buildfiles(deps(//images/base:push)))",
        )

    def test_label_to_path(self):
        for label, path in (
            ("//a/b:c/d.sh", "a/b/c/d.sh"),
            ("//:README.md", "README.md"),
        ):
            with self.subTest(label=label):
                self.assertEqual(check_source_coverage.tracked_path(label), path)


class TestQuery(unittest.TestCase):
    def run_query(self, returncode: int, stdout: str = "", stderr: str = ""):
        result = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)
        with (
            patch.object(bazel_query, "workspace_root", return_value=Path("/repo")),
            patch.object(bazel_query.subprocess, "run", return_value=result) as run,
        ):
            return bazel_query.query("//...", ["--config=ci"]), run

    def test_it_returns_the_labels_bazel_printed(self):
        labels, run = self.run_query(0, "//a:b\n\n//c:d\n")
        self.assertEqual(labels, ["//a:b", "//c:d"])
        self.assertEqual(
            run.call_args.args[0], ["bazel", "query", "--config=ci", "//...", "--output=label"]
        )

    def test_a_failed_query_is_not_an_empty_answer(self):
        with self.assertRaises(SystemExit) as raised:
            self.run_query(7, stderr="no such package")
        self.assertIn("no such package", str(raised.exception))


class TestExitStatus(unittest.TestCase):
    """Each `main` asks its query with the flags it was given and fails on a finding."""

    def status(self, module, labels: list[str]) -> int:
        with (
            patch.object(module, "WARES", (_IMAGE,)),
            patch.object(module, "query", return_value=labels) as query,
            patch.object(module, "source_patterns", return_value=_PATTERNS, create=True),
        ):
            status = module.main(["--", "--config=ci"])
        self.assertEqual(query.call_args.args[1], ["--config=ci"])
        return status

    def test_the_publishing_target_check(self):
        self.assertEqual(self.status(check_publishing_targets, ["//images/base:push"]), 0)
        self.assertEqual(
            self.status(check_publishing_targets, ["//images/base:push", "//apps/new:push"]), 1
        )

    def test_the_source_coverage_check(self):
        self.assertEqual(self.status(check_source_coverage, ["//images/base:a.sh"]), 0)
        self.assertEqual(self.status(check_source_coverage, ["//libs/shared:a.sh"]), 1)


if __name__ == "__main__":
    unittest.main()
