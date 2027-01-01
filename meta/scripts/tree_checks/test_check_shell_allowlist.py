"""Tests for check_shell_allowlist.py.

Each detector is held to the form that fails and the nearest form that passes. Python fixtures are
source text, never literals, so the check does not find this file.
"""

import io
import json
import re
import shlex
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from meta.scripts.tree_checks import check_shell_allowlist as csa
from meta.scripts.tree_checks.shell_allowlist import PENDING, PERMANENT

_WORKFLOW = ".github/workflows/w.yml"
_ACTION = ".github/actions/a/action.yml"


class TreeTest(unittest.TestCase):
    """Runs the check's reading half over a tree written file by file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, files: dict[str, str]) -> None:
        for path, text in files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")
        tracked = patch.object(csa, "tracked_files", return_value=list(files))
        tracked.start()
        self.addCleanup(tracked.stop)

    def find(self, path: str, text: str) -> list[csa.Finding]:
        self.write({path: text})
        return csa.find(self.root)

    def sites(self, path: str, text: str) -> list[tuple[int, str | None]]:
        return [(f.line, f.where) for f in self.find(path, text)]


class ScriptTest(TreeTest):
    def test_a_shell_extension_or_shebang_is_found(self):
        for path, text in (
            ("x/new.sh", "echo hi\n"),
            ("x/new.bash", ""),
            ("x/new.bats", ""),
            ("x/new.zsh", ""),
            ("x/new.ksh", ""),
            ("bin/tool", "#!/bin/sh\nexit 0\n"),
            ("bin/tool", "#! /bin/bash -eu\n"),
            ("bin/tool", "#!/usr/bin/env bash\n"),
            ("bin/tool", "#!/usr/bin/env -S FOO=1 bash -eu\n"),
            ("bin/tool", "#!/usr/bin/env bats\n"),
        ):
            with self.subTest(path=path, text=text):
                self.assertEqual(self.sites(path, text), [(1, "shell script")])

    def test_other_files_pass(self):
        for path, text in (
            ("bin/tool", "#!/usr/bin/env python3\n"),
            ("bin/tool", "no shebang\n#!/bin/sh\n"),
            ("docs/bash.md", "# bash\n"),
            ("x/new.sh.txt", "echo hi\n"),
        ):
            with self.subTest(path=path, text=text):
                self.assertEqual(self.find(path, text), [])


class StepTest(TreeTest):
    """The step detectors, over a workflow and a composite action alike."""

    # Each file's text before its steps, which both indent by six, and what holds them.
    _KINDS = (
        (_WORKFLOW, "jobs:\n  job:\n    steps:\n", "job"),
        (_ACTION, "runs:\n  using: composite\n  steps:\n", "runs"),
    )

    def each(self, step: str):
        """`(job, sites)` for `step` in a file of each kind."""
        for path, head, job in self._KINDS:
            with self.subTest(path=path, step=step):
                yield job, self.sites(path, f"{head}{step}")

    def test_a_run_of_more_than_one_command_is_found(self):
        for run in (
            "|\n          one\n          two",
            "|\n          # why\n          one",
            "a && b",
        ):
            for job, sites in self.each(f"      - name: N\n        run: {run}\n"):
                self.assertEqual(sites, [(5, f"{job} / N")])

    def test_a_run_of_one_command_passes(self):
        for run in (
            "one --flag",
            "|\n          one \\\n            --flag",
            'echo "a=b" >> "$GITHUB_OUTPUT"',
            "bash script.sh",
        ):
            for _, sites in self.each(f"      - name: N\n        run: {run}\n"):
                self.assertEqual(sites, [])

    def test_a_run_that_hands_a_script_to_a_shell_is_found(self):
        for run in (
            "bash -c 'a'",
            "docker run --rm image bash -c 'a && b'",
            "docker run --rm --entrypoint bash image -c 'a && b'",
            "bash <<< 'a; b'",
            "eval 'a && b'",
        ):
            for job, sites in self.each(f"      - name: N\n        run: {run}\n"):
                self.assertEqual(sites, [(5, f"{job} / N")])

    def test_a_run_that_hands_a_shell_a_file_passes(self):
        for run in (
            "docker run --rm image bash script.sh",
            "docker run --rm --entrypoint bash image script.sh",
            "bash script.sh <<< 'a; b'",
        ):
            for _, sites in self.each(f"      - name: N\n        run: {run}\n"):
                self.assertEqual(sites, [])

    def _run_cmd(
        self, command: str, uses: str = "devcontainers/ci@abc", key: str = "runCmd"
    ) -> str:
        return f"      - name: N\n        uses: {uses}\n        with:\n          {key}: {command}\n"

    def test_a_run_cmd_is_held_to_the_same_rule(self):
        for command in ("|\n            one\n            two", "a && b", "bash -c 'a'"):
            for job, sites in self.each(self._run_cmd(command)):
                self.assertEqual(sites, [(7, f"{job} / N")])
        for _, sites in self.each(self._run_cmd("python3 -m smoke")):
            self.assertEqual(sites, [])

    def test_github_ignores_the_case_of_the_action_and_the_input(self):
        for job, sites in self.each(self._run_cmd("a && b", "DevContainers/CI@abc", "RUNCMD")):
            self.assertEqual(sites, [(7, f"{job} / N")])

    def test_another_actions_input_passes(self):
        for _, sites in self.each(self._run_cmd("a && b", "some/action@abc")):
            self.assertEqual(sites, [])

    def test_inline_python_is_held_to_the_same_rule(self):
        for job, sites in self.each(
            "      - name: N\n        run: |\n          import a\n          a.b()\n"
            "        shell: python\n"
        ):
            self.assertEqual(sites, [(5, f"{job} / N")])

    def test_a_step_is_known_by_its_id_when_it_has_no_name(self):
        for job, sites in self.each("      - id: i\n        run: a && b\n"):
            self.assertEqual(sites, [(5, f"{job} / i")])

    def test_a_step_with_neither_can_be_admitted_by_no_entry(self):
        for _, sites in self.each("      - run: a && b\n"):
            self.assertEqual(sites, [(4, None)])

    def test_a_command_that_is_not_a_string_is_found(self):
        for _, sites in self.each("      - run: [a, b]\n"):
            self.assertEqual(sites, [(4, None)])

    def test_a_file_that_does_not_parse_is_found(self):
        for path in (_WORKFLOW, _ACTION):
            with self.subTest(path=path):
                (finding,) = self.find(path, "jobs:\n  a: [\n")
                self.assertIsNone(finding.where)
                self.assertIn("could not be parsed", finding.message)

    def test_an_action_is_read_wherever_it_is(self):
        text = "runs:\n  steps:\n    - {id: i, run: a && b}\n"
        for path in ("action.yml", "tools/x/action.yaml"):
            with self.subTest(path=path):
                self.assertEqual(self.sites(path, text), [(3, "runs / i")])


class LifecycleTest(TreeTest):
    def lifecycle(self, value: object) -> list[tuple[int, str | None]]:
        text = (
            '{\n  // "postCreateCommand": a comment\n'
            f'  "postCreateCommand": {json.dumps(value)},\n}}\n'
        )
        return self.sites(".devcontainer/devcontainer.json", text)

    def test_a_string_of_more_than_one_command_is_found(self):
        for command in ("a && b", "a; b", "a\nb", "echo $(date)", "bash -c a"):
            with self.subTest(command=command):
                self.assertEqual(self.lifecycle(command), [(3, "postCreateCommand")])

    def test_one_command_passes(self):
        for command in (".devcontainer/hook", "tool > log 2>&1", ["uv", "run", "a && b"]):
            with self.subTest(command=command):
                self.assertEqual(self.lifecycle(command), [])

    def test_an_argv_that_runs_a_shell_is_found(self):
        # Split from a string, since an argv literal here would be a finding in this file.
        self.assertEqual(self.lifecycle(shlex.split("bash -c a")), [(3, "postCreateCommand")])

    def test_the_object_form_is_read_per_command(self):
        self.assertEqual(
            self.lifecycle({"ok": ["a", "&&"], "bad": "a && b"}), [(3, "postCreateCommand.bad")]
        )

    def test_every_lifecycle_command_is_read_wherever_the_file_is(self):
        for path in (".devcontainer.json", ".devcontainer/x/devcontainer.json"):
            for key in (
                "initializeCommand",
                "onCreateCommand",
                "updateContentCommand",
                "postCreateCommand",
                "postStartCommand",
                "postAttachCommand",
            ):
                with self.subTest(path=path, key=key):
                    self.assertEqual(self.sites(path, f'{{"{key}": "a && b"}}'), [(1, key)])

    def test_a_file_that_does_not_parse_is_found(self):
        self.assertEqual(self.sites(".devcontainer/devcontainer.json", "{\n"), [(2, None)])


class HookTest(TreeTest):
    def hook(self, body: str) -> list[tuple[int, str | None]]:
        text = f"repos:\n  - repo: local\n    hooks:\n      - id: h\n        {body}\n"
        return self.sites(".pre-commit-config.yaml", text)

    def test_an_entry_that_runs_a_shell_is_found(self):
        for body in ("entry: bash -c 'a && b'", "entry: bash\n        args: [-c, a]"):
            with self.subTest(body=body):
                self.assertEqual(self.hook(body), [(5, "hook h")])

    def test_an_entry_that_runs_anything_else_passes(self):
        for body in ("entry: bazel mod tidy", "entry: bash hook.sh", "entry: tool a && b"):
            with self.subTest(body=body):
                self.assertEqual(self.hook(body), [])

    def test_an_entry_that_cannot_be_read_is_found(self):
        self.assertEqual(self.hook("entry: it's"), [(5, None)])
        self.assertEqual(self.hook("entry: [a]"), [(5, None)])


class PythonTest(TreeTest):
    def test_shell_is_found(self):
        for source in (
            "subprocess.run('a && b', shell=True)",
            'subprocess.run(["bash", "-c", "a"])',
            'subprocess.run(("/bin/sh", "-ec", cmd))',
            'subprocess.run(["docker", "run", image, "bash", "-c", cmd])',
            'subprocess.run(["bash", "--norc", "-eo", "pipefail", "-c", cmd])',
            'subprocess.run([shutil.which("bash"), "-c", cmd])',
            'subprocess.run([shutil.which("bash") or "/bin/bash", "-c", cmd])',
            'subprocess.run(["docker", "run", "--entrypoint", "bash", image, "-c", cmd])',
            'asyncio.create_subprocess_exec("bash", "-c", cmd)',
            "import os; os.system('a')",
            "import os; os.popen('a')",
            "import subprocess as sp; sp.getoutput('a')",
            "import subprocess; subprocess.getstatusoutput('a')",
            "import asyncio; asyncio.create_subprocess_shell('a')",
            "from os import system",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.sites("x.py", source), [(1, "module level")])

    def test_a_shell_held_in_a_variable_is_found(self):
        for value in ('"/bin/bash"', 'shutil.which("bash")', 'shutil.which("bash") or "bash"'):
            with self.subTest(value=value):
                source = f'def f():\n    sh = {value}\n    run([sh, "-c", cmd])\n'
                self.assertEqual(self.sites("x.py", source), [(3, "f")])

    def test_a_shell_held_in_an_attribute_is_found(self):
        source = 'def f(self):\n    self.sh = "bash"\n    run([self.sh, "-c", cmd])\n'
        self.assertEqual(self.sites("x.py", source), [(3, "f")])

    def test_the_nearest_forms_without_a_shell_pass(self):
        for source in (
            "subprocess.run(['ls', '-l'], shell=False)",
            'subprocess.run(["bash", "script.sh", "-c"])',
            'asyncio.create_subprocess_exec("bash", "script.sh")',
            'subprocess.run([sys.executable, "-c", code])',
            'subprocess.run([shutil.which("python3"), "-c", code])',
            'note = "shell=True and [\\"bash\\", \\"-c\\"]"',
            'SHELLS = ("bash", "sh")',
            "import platform; platform.system()",
            "from os import path",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.find("x.py", source), [])

    def test_an_occurrence_is_named_by_what_it_is_in(self):
        source = "class C:\n    def m(self):\n        run('a', shell=True)\n"
        self.assertEqual(self.sites("x.py", source), [(3, "C.m")])

    def test_a_script_without_the_extension_is_read(self):
        source = "#!/usr/bin/env python3\nrun('a', shell=True)\n"
        self.assertEqual(self.sites("bin/tool", source), [(2, "module level")])

    def test_a_file_that_does_not_parse_is_found(self):
        (finding,) = self.find("x.py", "def (\n")
        self.assertIsNone(finding.where)
        self.assertIn("could not be parsed", finding.message)


class CheckTest(TreeTest):
    """The findings against an allowlist, and what is printed."""

    _STEP = "      - name: N\n        run: a && b\n"
    _WORKFLOW_HEAD = "jobs:\n  job:\n    steps:\n"

    def check(self, files: dict[str, str], permanent=None, pending=None) -> list[str]:
        permanent, pending = permanent or {}, pending or {}
        self.write(files)
        source = f"PERMANENT = {json.dumps(permanent)}\nPENDING = {json.dumps(pending)}\n"
        (self.root / csa.ALLOWLIST).parent.mkdir(parents=True, exist_ok=True)
        (self.root / csa.ALLOWLIST).write_text(source, encoding="utf-8")
        with (
            patch.object(csa, "PERMANENT", permanent),
            patch.object(csa, "PENDING", pending),
        ):
            return csa.check(self.root)

    def test_unlisted_shell_is_printed_with_its_place_and_where_it_goes_instead(self):
        problems = self.check({"a.sh": "", "x.py": "run('a', shell=True)", _WORKFLOW: "jobs: {}"})
        self.assertEqual(len(problems), 2)
        for problem in problems:
            self.assertRegex(problem, r"^\S+:1: .+ in Python\b.+CLAUDE\.md")

    def test_an_entry_in_either_half_admits_its_occurrence(self):
        entries = {"a.sh": {"shell script": "why"}}
        for half in ("permanent", "pending"):
            with self.subTest(half=half):
                self.assertEqual(self.check({"a.sh": ""}, **{half: entries}), [])

    def test_an_entry_admits_only_its_own_file(self):
        problems = self.check({"a.sh": "", "b.sh": ""}, {"a.sh": {"shell script": "why"}})
        self.assertEqual([p.split(":")[0] for p in problems], ["b.sh"])

    def test_a_second_occurrence_of_a_listed_one_fails(self):
        text = self._WORKFLOW_HEAD + self._STEP + self._STEP
        (problem,) = self.check({_WORKFLOW: text}, {_WORKFLOW: {"job / N": "why"}})
        self.assertTrue(problem.startswith(f"{_WORKFLOW}:7: "), problem)
        self.assertIn("admits one occurrence", problem)

    def test_what_no_entry_can_name_fails_beside_a_listed_occurrence(self):
        listed = self._WORKFLOW_HEAD + self._STEP
        for path, text, line in (
            (_WORKFLOW, f"{listed}      - run: c && d\n", 6),
            ("x.py", "def (\n", 1),
        ):
            with self.subTest(path=path):
                files = {_WORKFLOW: listed, path: text}
                (problem,) = self.check(files, {_WORKFLOW: {"job / N": "why"}})
                self.assertTrue(problem.startswith(f"{path}:{line}: "), problem)

    def test_an_entry_that_matches_nothing_fails_at_its_own_line(self):
        files = {_WORKFLOW: self._WORKFLOW_HEAD + self._STEP}
        listed = {_WORKFLOW: {"job / N": "why"}}
        for stale in ({_WORKFLOW: {"job / gone": "#1"}}, {"gone.sh": {"shell script": "#1"}}):
            with self.subTest(stale=stale):
                (problem,) = self.check(files, listed, stale)
                self.assertTrue(problem.startswith(f"{csa.ALLOWLIST}:2: "), problem)
                self.assertIn("delete this entry", problem)

    def test_main_reports_each_problem_and_fails(self):
        self.write({"a.sh": ""})
        with (
            patch.object(csa, "workspace_root", return_value=self.root),
            patch.object(csa, "PERMANENT", {}),
            patch.object(csa, "PENDING", {}),
            redirect_stdout(io.StringIO()) as out,
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(csa.main(), 1)
        self.assertTrue(out.getvalue().startswith("a.sh:1: "))

    def test_main_passes_a_tree_with_no_shell(self):
        self.write({"a.md": ""})
        with (
            patch.object(csa, "workspace_root", return_value=self.root),
            patch.object(csa, "PERMANENT", {}),
            patch.object(csa, "PENDING", {}),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(csa.main(), 0)


class AllowlistTest(unittest.TestCase):
    """The allowlist itself. That it matches the tree is the CI job's to say."""

    def test_every_permanent_entry_gives_a_reason(self):
        for path, entries in PERMANENT.items():
            for where, reason in entries.items():
                with self.subTest(path=path, where=where):
                    self.assertGreater(len(reason.split()), 3)

    def test_every_pending_entry_names_its_issue(self):
        for path, entries in PENDING.items():
            for where, issue in entries.items():
                with self.subTest(path=path, where=where):
                    self.assertIsNotNone(re.fullmatch(r"#\d+", issue))

    def test_nothing_is_both(self):
        for path in PERMANENT.keys() & PENDING.keys():
            with self.subTest(path=path):
                self.assertEqual(PERMANENT[path].keys() & PENDING[path].keys(), set())


if __name__ == "__main__":
    unittest.main()
