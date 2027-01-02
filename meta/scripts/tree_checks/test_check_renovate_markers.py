"""Tests for check_renovate_markers.py."""

import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from meta.scripts.tree_checks import check_renovate_markers
from meta.scripts.tree_checks.check_renovate_markers import main, problems, run

MARKER = "# renovate: datasource=pypi depName=ty"


def manager(files: str | list[str], matches: str | list[str]) -> dict:
    return {
        "customType": "regex",
        "managerFilePatterns": [files] if isinstance(files, str) else files,
        "matchStrings": [matches] if isinstance(matches, str) else matches,
    }


WORKFLOWS = manager(
    "/^ci/.*\\.yml$/",
    "#\\s*renovate:\\s*datasource=(?<datasource>\\S+) depName=(?<depName>\\S+)\\s*\\n"
    '\\s*[A-Za-z0-9_-]+:\\s*"(?<currentValue>[^"]+)"',
)
TRACKED = {"ci/a.yml": f'{MARKER}\nTY_VERSION: "1.0"\n'}


def config(*managers: dict) -> str:
    return json.dumps({"customManagers": managers}, indent=2)


class Case(unittest.TestCase):
    def assert_problems(self, found: list[str], *expected: tuple[str, str]):
        """`found` is exactly `expected`, each given as its location and part of its message."""
        self.assertEqual([p.split(": ", 1)[0] for p in found], [where for where, _ in expected])
        for problem, (_, message) in zip(found, expected, strict=True):
            self.assertIn(message, problem)

    def location(self, source: str, pattern: str, occurrence: int = 0) -> str:
        """Where renovate.json's text `source` has `pattern`, as a diagnostic spells it."""
        quoted = json.dumps(pattern)
        lines = [(n, line) for n, line in enumerate(source.splitlines(), 1) if quoted in line]
        number, line = lines[occurrence]
        start = line.index(quoted) + 1
        return f"renovate.json:{number}:{start}-{start + len(quoted)}"


class TestUnreadMarkers(Case):
    def test_a_marker_whose_pin_is_read_passes(self):
        self.assertEqual(problems(config(WORKFLOWS), TRACKED), [])

    def test_a_key_the_pattern_cannot_match(self):
        # The old workflow clause: no SCREAMING_SNAKE key fits it.
        narrow = manager(
            "/^ci/.*\\.yml$/",
            '#\\s*renovate:.*\\n\\s*[A-Za-z_-]*[Vv]ersion:\\s*"(?<currentValue>[^"]+)"',
        )
        text = f'{MARKER}\nversion: "1.0"\n{MARKER}\nTY_VERSION: "1.0"\n'
        self.assert_problems(
            problems(config(narrow), {"ci/a.yml": text}),
            ("ci/a.yml:3:1-12", "no matchStrings entry"),
        )

    def test_a_marker_separated_from_its_pin(self):
        files = TRACKED | {"ci/b.yml": f'  {MARKER}\n  # why\n  TY_VERSION: "1.0"\n'}
        self.assert_problems(
            problems(config(WORKFLOWS), files), ("ci/b.yml:1:3-14", "no matchStrings entry")
        )

    def test_a_marker_after_its_pin_in_a_file_that_is_read(self):
        files = TRACKED | {"ci/b.yml": f'TY_VERSION: "1.0" {MARKER}\n'}
        self.assert_problems(
            problems(config(WORKFLOWS), files), ("ci/b.yml:1:19-30", "no matchStrings entry")
        )

    def test_the_marker_is_recognised_however_it_is_written(self):
        for marker in ("#renovate:", "#  Renovate:", "// renovate:"):
            with self.subTest(marker):
                files = TRACKED | {"ci/b.yml": f"{marker} datasource=pypi\n"}
                self.assert_problems(
                    problems(config(WORKFLOWS), files),
                    (f"ci/b.yml:1:1-{1 + len(marker)}", "no matchStrings entry"),
                )

    def test_a_marker_in_a_file_no_manager_reads(self):
        files = TRACKED | {"tool.sh": f"\n  {MARKER}\nTY=1.0\n"}
        self.assert_problems(
            problems(config(WORKFLOWS), files), ("tool.sh:2:3-14", "no custom manager")
        )

    def test_prose_about_markers_in_a_file_no_manager_reads(self):
        files = TRACKED | {"README.md": f"`{MARKER}`\n", "test.py": f'text = "{MARKER}"\n'}
        self.assertEqual(problems(config(WORKFLOWS), files), [])

    def test_an_example_in_a_markdown_code_block(self):
        files = TRACKED | {"docs/pins.md": f"```\n{MARKER}\nARG TY_VERSION=1.0\n```\n"}
        self.assertEqual(problems(config(WORKFLOWS), files), [])

    def test_a_comment_that_mentions_markers_in_a_file_that_is_read(self):
        prose = "  # The `# renovate: datasource` comment above each pin is load-bearing.\n"
        files = TRACKED | {"ci/b.yml": prose, "tool.sh": prose}
        self.assertEqual(problems(config(WORKFLOWS), files), [])


class TestIdlePatterns(Case):
    def test_a_match_string_that_finds_nothing(self):
        # The old `python.toolchain` pattern: it wanted the version as the first argument.
        pattern = 'python\\.toolchain\\(\\s*python_version = "(?<currentValue>[^"]+)"'
        source = config(manager("/^MODULE\\.bazel$/", pattern))
        text = 'python.toolchain(\n    is_default = True,\n    python_version = "3.14",\n)\n'
        self.assert_problems(
            problems(source, {"MODULE.bazel": text}),
            (self.location(source, pattern), "finds no pin in any file this manager selects"),
        )

    def test_one_idle_match_string_beside_a_working_one(self):
        source = config(manager("/^a$/", ["v=(?<currentValue>\\d)", "w=(?<currentValue>\\d)"]))
        self.assert_problems(
            problems(source, {"a": "v=1"}),
            (self.location(source, "w=(?<currentValue>\\d)"), "finds no pin"),
        )

    def test_a_file_pattern_that_finds_nothing_beside_a_working_one(self):
        # `^` is the start of the file, where a go.mod has its `module` line.
        source = config(
            manager(["/^go\\.work$/", "/(^|/)go\\.mod$/"], "^go (?<currentValue>[\\d.]+)")
        )
        files = {"go.work": "go 1.27.5\n", "tools/a/go.mod": "module a\n\ngo 1.26.1\n"}
        self.assert_problems(
            problems(source, files),
            (self.location(source, "/(^|/)go\\.mod$/"), "finds no pin in any file this selects"),
        )

    def test_a_file_pattern_that_selects_nothing(self):
        # The manager's matchStrings aren't reported too: nothing was there for them to find.
        source = config(WORKFLOWS, manager("/^gone$/", "v=(?<currentValue>\\d)"))
        self.assert_problems(
            problems(source, TRACKED),
            (self.location(source, "/^gone$/"), "selects no tracked file"),
        )

    def test_one_file_without_a_pin_is_fine(self):
        self.assertEqual(problems(config(WORKFLOWS), TRACKED | {"ci/b.yml": "on: push\n"}), [])

    def test_a_repeated_pattern_is_reported_where_it_is_idle(self):
        pin = "v=(?<currentValue>\\d)"
        source = config(manager("/^a$/", pin), manager("/^b$/", pin))
        self.assert_problems(
            problems(source, {"a": "v=1", "b": ""}), (self.location(source, pin, 1), "finds no pin")
        )


class TestMisreadPins(Case):
    PATTERN = 'go_sdk\\.download\\([^)]*?version\\s*=\\s*"(?<currentValue>[^"]+)"'

    def found(self, text: str) -> list[str]:
        return problems(config(manager("/^MODULE\\.bazel$/", self.PATTERN)), {"MODULE.bazel": text})

    def test_a_comment_that_quotes_a_pin(self):
        # The old `go_sdk` pattern matched this comment and nothing else.
        self.assert_problems(
            self.found('# A go_sdk.download(version="X") tag\n'),
            ("MODULE.bazel:1:30-31", "reads this comment as a pin"),
        )

    def test_a_commented_argument_of_a_real_pin(self):
        self.assert_problems(
            self.found('go_sdk.download(\n    # version = "1.0",\n    version = "1.1",\n)\n'),
            ("MODULE.bazel:2:18-21", "reads this comment as a pin"),
        )

    def test_a_pin_with_a_comment_after_it(self):
        self.assertEqual(self.found('go_sdk.download(version = "1.1")  # why\n'), [])

    def test_a_url_or_label_before_a_pin_is_not_a_comment(self):
        source = config(manager("/^a$/", 'v="(?<currentValue>[^"]+)"'))
        text = 'f("https://x.test", v="1")\nf("//pkg:x", v="1")\n'
        self.assertEqual(problems(source, {"a": text}), [])

    def test_a_marker_that_holds_the_version_itself(self):
        pattern = (
            "# renovate: digestVersion=(?<currentValue>\\S+)\\nARG \\w+=(?<currentDigest>\\w+)"
        )
        text = "# renovate: digestVersion=v1\nARG SHA=abc\n"
        self.assertEqual(problems(config(manager("/^a$/", pattern)), {"a": text}), [])

    def test_a_value_that_cannot_be_a_version(self):
        source = config(manager("/^a$/", "# renovate:.*\\n\\w+=(?<currentValue>\\S+)"))
        for value in ('"v0.25.0"', "'1.0'", "${V1}", "$V1", "latest"):
            with self.subTest(value):
                text = f"# renovate: depName=gopls\nV={value}\n"
                self.assert_problems(
                    problems(source, {"a": text}),
                    (f"a:2:3-{3 + len(value)}", "reads this as a version, and it isn't one"),
                )

    def test_every_format_a_version_comes_in(self):
        source = config(manager("/^a$/", "v=(?<currentValue>\\S+)"))
        for value in ("3", "3.15", "v1.27.5", "0.0.1a25", "1.0.0-rc.1+b2", "tool/v2.0", "1!2.0"):
            with self.subTest(value):
                self.assertEqual(problems(source, {"a": f"v={value}"}), [])

    def test_a_match_with_no_version_is_placed_by_where_it_starts(self):
        source = config(manager("/^a$/", "pin\\n(?<currentDigest>\\w+)"))
        self.assertEqual(problems(source, {"a": "pin\nabc"}), [])
        self.assert_problems(
            problems(source, {"a": "# pin\nabc"}), ("a:1:3-6", "reads this comment as a pin")
        )


class TestRun(unittest.TestCase):
    """Over a real git tree, since which files are tracked is git's answer."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.write("renovate.json", config(WORKFLOWS))
        for path, text in TRACKED.items():
            self.write(path, text)
        self.git("init", "--quiet")
        self.git("add", "--all")

    def git(self, *args: str):
        subprocess.run(["git", *args], cwd=self.root, check=True)

    def write(self, path: str, text: str):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text, encoding="utf-8")

    def output(self) -> tuple[int, str]:
        with redirect_stdout(StringIO()) as out:
            count = run(self.root)
        return count, out.getvalue()

    def test_a_clean_tree(self):
        count, out = self.output()
        self.assertEqual(count, 0)
        self.assertIn("Every Renovate marker is read", out)

    def test_each_problem_is_printed_and_counted(self):
        self.write("a.sh", f"{MARKER}\n")
        self.write("b.sh", f"{MARKER}\n")
        self.git("add", "--all")
        count, out = self.output()
        self.assertEqual(count, 2)
        self.assertEqual([line.split(":")[0] for line in out.splitlines()], ["a.sh", "b.sh"])

    def test_an_untracked_file_is_ignored(self):
        self.write("a.sh", f"{MARKER}\n")
        self.assertEqual(self.output()[0], 0)

    def test_a_binary_or_deleted_file_is_survived(self):
        (self.root / "logo.png").write_bytes(b"\x89PNG\xff\x00")
        self.write("gone.txt", "")
        self.git("add", "--all")
        (self.root / "gone.txt").unlink()
        self.assertEqual(self.output()[0], 0)

    def test_main_reports_pass_or_fail(self):
        with (
            patch.object(check_renovate_markers, "workspace_root", return_value=self.root),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(main(), 0)
            self.write("ci/a.yml", "on: push\n")
            self.assertEqual(main(), 1)


if __name__ == "__main__":
    unittest.main()
