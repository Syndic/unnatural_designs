"""Tests for check_go_version.py."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.tree_checks import check_go_version as cgv

PIN = "1.26.6"

GO_WORK = f"go {PIN}\n\nuse ./tools/foo\n"

# `version` on another call, and the call named in a comment, are both there to be passed over.
MODULE_BAZEL = f"""\
bazel_dep(name = "rules_go", version = "0.66.0")
go_sdk = use_extension("@rules_go//go:extensions.bzl", "go_sdk")
# go_sdk.download(version = "1.0.0")
go_sdk.download(
    goarch = "amd64",
    goos = "linux",
    version = "{PIN}",
)
go_sdk.download(version = "{PIN}", goos = "darwin", goarch = "arm64")
"""

# Another feature's `version` and a commented-out one come first; neither is the Go pin.
DEVCONTAINER = f"""\
{{
  "features": {{
    "ghcr.io/devcontainers/features/node:1.0.0": {{
      "version": "22.0.0"
    }},
    // "ghcr.io/devcontainers/features/go:1.4.1": {{ "version": "1.0.0" }}
    "ghcr.io/devcontainers/features/go:1.4.1": {{
      // "version": "1.0.0"
      "version": "{PIN}",
    }},
  }},
}}
"""

GO_MOD = "module example.com/foo\n\ngo 1.26.1\n"


class GoVersionTest(unittest.TestCase):
    """A tree whose four sites agree, for each test to drift one of."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write("go.work", GO_WORK)
        self.write("MODULE.bazel", MODULE_BAZEL)
        self.write(".devcontainer/devcontainer.json", DEVCONTAINER)
        self.write("tools/foo/go.mod", GO_MOD)

    def write(self, rel: Path | str, content: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def assert_only_problem(self, location: str, *fragments: str) -> None:
        problems = cgv.check(self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith(f"{location}: "), problems[0])
        for fragment in fragments:
            self.assertIn(fragment, problems[0])


class TestAgreement(GoVersionTest):
    def test_agreeing_sites_pass(self):
        self.assertEqual(cgv.check(self.root), [])


class TestPin(GoVersionTest):
    def test_drifted_go_work_disagrees_with_every_copy(self):
        self.write("go.work", "\ngo 1.26.5\n")
        problems = cgv.check(self.root)
        self.assertEqual(len(problems), 3, problems)
        for problem in problems:
            self.assertIn("expected '1.26.5' to match go.work:2", problem)

    def test_missing_go_line(self):
        self.write("go.work", "use ./tools/foo\n")
        self.assert_only_problem("go.work:1:1-2", "no `go` line")

    def test_a_pin_without_a_patch_is_refused(self):
        """Equal copies of `1.27` can still resolve to different patches."""
        self.write("go.work", "go 1.27\n")
        self.assert_only_problem("go.work:1:4-8", "'1.27'")

    def test_toolchain_line_naming_another_release(self):
        self.write("go.work", f"go {PIN}\ntoolchain go1.27.0\n")
        self.assert_only_problem("go.work:2:11-19", "'go1.27.0'", f"'go{PIN}'")

    def test_toolchain_line_naming_the_pin_passes(self):
        self.write("go.work", f"go {PIN}\ntoolchain go{PIN}\n")
        self.assertEqual(cgv.check(self.root), [])


class TestModuleBazel(GoVersionTest):
    def test_each_call_is_checked(self):
        block, one_line = (f'    version = "{PIN}"', f'(version = "{PIN}"')
        for old, location in ((block, "MODULE.bazel:7:16-22"), (one_line, "MODULE.bazel:9:28-34")):
            with self.subTest(location=location):
                self.write("MODULE.bazel", MODULE_BAZEL.replace(old, old.replace(PIN, "1.27.0")))
                self.assert_only_problem(location, "'1.27.0'", "go.work:1")

    def test_a_call_with_no_literal_version(self):
        for argument in ("", "version = GO_VERSION"):
            with self.subTest(argument=argument):
                self.write("MODULE.bazel", f"go_sdk.download({argument})\n")
                self.assert_only_problem("MODULE.bazel:1:1-16", "no literal version")

    def test_no_calls_at_all(self):
        self.write("MODULE.bazel", 'bazel_dep(name = "rules_go", version = "0.66.0")\n')
        self.assert_only_problem("MODULE.bazel:1:1-2", "no go_sdk.download call")


class TestDevcontainer(GoVersionTest):
    def write_go_feature(self, options: str) -> None:
        self.write(
            ".devcontainer/devcontainer.json",
            f'{{"features": {{\n"ghcr.io/devcontainers/features/go:1.4.1": {options}\n}}}}\n',
        )

    def test_drift_is_located_in_the_go_feature(self):
        """#276's state: the devcontainer left at 1.27.0 while everything else is at 1.26.6."""
        self.write(".devcontainer/devcontainer.json", DEVCONTAINER.replace(PIN, "1.27.0"))
        self.assert_only_problem(
            ".devcontainer/devcontainer.json:9:19-25", "'1.27.0'", f"'{PIN}'", "go.work:1"
        )

    def test_every_go_feature_is_checked(self):
        """The tag is part of the key, so two versions of the feature can both be listed."""
        go = "ghcr.io/devcontainers/features/go"
        self.write(
            ".devcontainer/devcontainer.json",
            f'''{{"features": {{
  "{go}:1.4.1": {{"version": "{PIN}"}},
  "{go}:1": {{"version": "1.20.0"}}
}}}}
''',
        )
        self.assert_only_problem(".devcontainer/devcontainer.json:3:55-61", "'1.20.0'")

    def test_a_feature_that_sets_no_version(self):
        for options in ("{}", f'"{PIN}"'):
            with self.subTest(options=options):
                self.write_go_feature(options)
                self.assert_only_problem(
                    ".devcontainer/devcontainer.json:2:2-41", "sets no `version` option"
                )

    def test_no_go_feature(self):
        self.write(".devcontainer/devcontainer.json", "{}\n")
        self.assert_only_problem(".devcontainer/devcontainer.json:1:1-2", "no ghcr.io")


class TestGoMod(GoVersionTest):
    def write_minimum(self, version: str) -> None:
        self.write("tools/foo/go.mod", f"module example.com/foo\n\ngo {version}\n")

    def test_a_minimum_at_or_below_the_pin_passes(self):
        # 1.9.9 is below only as numbers; 1.26 is a language version, which precedes 1.26.0.
        for version in ("1.9.9", "1.26", "1.26.5", PIN):
            with self.subTest(version=version):
                self.write_minimum(version)
                self.assertEqual(cgv.check(self.root), [])

    def test_a_minimum_above_the_pin_fails(self):
        for version in ("1.26.10", "1.27", "1.27.0", "2.0"):
            with self.subTest(version=version):
                self.write_minimum(version)
                self.assert_only_problem(
                    f"tools/foo/go.mod:3:4-{4 + len(version)}", version, PIN, "go.work:1"
                )

    def test_a_minimum_that_cannot_be_compared(self):
        self.write_minimum("1.26rc1")
        self.assert_only_problem("tools/foo/go.mod:3:4-11", "cannot compare")

    def test_no_go_line(self):
        self.write("tools/foo/go.mod", "module example.com/foo\n")
        self.assert_only_problem("tools/foo/go.mod:1:1-2", "no `go` line")


class TestMain(GoVersionTest):
    def run_main(self) -> tuple[int, str]:
        output = io.StringIO()
        with (
            patch.object(cgv, "workspace_root", return_value=self.root),
            contextlib.redirect_stdout(output),
        ):
            return cgv.main(), output.getvalue()

    def test_clean_tree_exits_zero(self):
        self.assertEqual(
            self.run_main(), (0, "Every Go version declaration agrees with go.work.\n")
        )

    def test_problems_are_printed_and_exit_nonzero(self):
        self.write("tools/foo/go.mod", "module example.com/foo\n\ngo 1.27.0\n")
        status, output = self.run_main()
        self.assertEqual(status, 1)
        self.assertIn("tools/foo/go.mod:3:", output)


class TestAgainstThisRepo(GoVersionTest):
    """The repo's own files, whose layout the fixtures above only imitate."""

    def setUp(self):
        super().setUp()
        for rel in (cgv.GO_WORK, cgv.MODULE_BAZEL, cgv.DEVCONTAINER):
            self.write(rel, (RUNFILES_ROOT / rel).read_text())

    def test_the_sites_agree(self):
        self.assertEqual(cgv.check(self.root), [])

    def test_drift_in_either_copy_is_located(self):
        pin, _ = cgv.read_pin(self.root)
        assert pin is not None
        for rel in (cgv.MODULE_BAZEL, cgv.DEVCONTAINER):
            original = (self.root / rel).read_text()
            self.write(rel, original.replace(f'"{pin.version}"', '"1.0.0"'))
            drifted = [
                lineno
                for lineno, line in enumerate(original.splitlines(), start=1)
                if f'"{pin.version}"' in line
            ]
            with self.subTest(file=str(rel)):
                self.assertTrue(drifted, "nothing was drifted, so this test is vacuous")
                self.assertEqual(
                    [problem.split(":")[:2] for problem in cgv.check(self.root)],
                    [[str(rel), str(lineno)] for lineno in drifted],
                )
            self.write(rel, original)


if __name__ == "__main__":
    unittest.main()
