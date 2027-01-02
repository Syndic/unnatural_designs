"""Every caller of a module under meta/scripts runs it by a module name that resolves, on an
interpreter that has the packages it imports.

A stale caller fails loudly, but only when its step runs, and several never run on the PR that
breaks them: renovate-derived-files.yml waits for a Renovate PR, renovate-run-after-automerge.yml
for an automerge, and devcontainer.yml's `publish` for a push to `main`. So this reads every place
a caller can live — workflow and composite-action `run:` text, the `runCmd` a workflow gives
`devcontainers/ci`, pre-commit `entry:` and `.vscode/tasks.json` — and holds each to a shape it
recognises:

  - `python3 -m meta.scripts.<package>.<module>`, optionally behind `uv run [--frozen]`, in `run:`
    and `runCmd`;
  - `python[3] -m meta.scripts.<package>.<module>` as a pre-commit `entry:`;
  - a task whose `command` is `python3` with `-m <module>` as its args, or `uv` with
    `run [--frozen] python3 -m <module>`.

Any other string in those files that mentions `meta/scripts` or `meta.scripts` fails, so a caller
in a shape nobody listed is reported rather than skipped. A shell comment is not a caller, and is
dropped by the tokeniser before it is read. Running a file by path fails with its own message:
without the repository root on `sys.path` it cannot import the tree.

Each name has to resolve to a file with a `__main__` guard in the runfiles tree, which holds only
what the packages' `srcs` filegroups export — so a module that exists in the checkout but in no
filegroup fails too, rather than resolving against nothing.

A caller on a bare `python3` also has every import followed, through the repository's own modules
and into function bodies. Reaching a third-party package fails, and so does reaching a repository
module that is not in the runfiles tree, since what it imports is unknown. An imported name whose
top-level directory is not in that tree counts as a package. A name computed at run time
(`importlib.import_module`) is not followed. `uv run` passes whether or not the module needs it.
"""

import ast
import json
import re
import shlex
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import yaml
from meta.scripts.common import shell
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.workflows import action_yaml_files

_MENTION_RE = re.compile(r"meta[/.]scripts")
_BY_PATH_RE = re.compile(r"meta/scripts/\S*\.py\b")
_MAIN_GUARD_RE = re.compile(r"""^if __name__ == ["']__main__["']:""", re.M)

_RUN_INTERPRETERS = frozenset({"python3"})
_ENTRY_INTERPRETERS = frozenset({"python", "python3"})


class Caller(NamedTuple):
    """A module run from `where`, and whether `uv run` is what runs it."""

    where: str
    module: str
    uses_uv: bool


class Found(NamedTuple):
    """The callers in a source, and what could not be read."""

    callers: list[Caller]
    problems: list[str]

    def __add__(self, other):
        return Found(self.callers + other.callers, self.problems + other.problems)


_NONE = Found([], [])


def _unparsed(where: str, text: str) -> str:
    if _BY_PATH_RE.search(text):
        return (
            f"{where}: runs a meta/scripts file by path, which cannot import the tree; run it "
            f"as `python3 -m meta.scripts.<package>.<module>`: {text!r}"
        )
    return f"{where}: mentions meta/scripts in a shape this test does not parse: {text!r}"


def _run_prefix(words: list[str], i: int, interpreters: frozenset[str]) -> list[str] | None:
    """The `uv run [--frozen]`, or nothing, ahead of `<interpreter> -m <module>` at the start of a
    command, where `words[i]` is the module. None if `words[i]` is not run that way."""
    if i < 2 or words[i - 1] != "-m" or words[i - 2] not in interpreters:
        return None
    head = words[: i - 2]
    for prefix in (["uv", "run", "--frozen"], ["uv", "run"], []):
        if prefix and head[-len(prefix) :] != prefix:
            continue
        before = head[: len(head) - len(prefix)]
        if not before or shell.is_operator(before[-1]):
            return prefix
    return None


def shell_callers(script: str, where: str) -> Found:
    """The modules a `run:` script runs, read by `shell.tokenised_lines`, so a shell operator ends a
    command and a `#` comment is dropped."""
    found = _NONE
    for line, words in shell.tokenised_lines(script, _MENTION_RE.search):
        for i, word in enumerate(words):
            if not _MENTION_RE.search(word):
                continue
            prefix = _run_prefix(words, i, _RUN_INTERPRETERS)
            if prefix is None:
                found += Found([], [_unparsed(where, line.strip())])
            else:
                found += Found([Caller(where, word, uses_uv=bool(prefix))], [])
    return found


def entry_callers(entry: str, where: str) -> Found:
    """The module a pre-commit `entry:` runs; pre-commit appends the filenames after it."""
    if not _MENTION_RE.search(entry):
        return _NONE
    words = shlex.split(entry)
    if (
        len(words) >= 3
        and words[0] in _ENTRY_INTERPRETERS
        and words[1] == "-m"
        and not any(_MENTION_RE.search(w) for w in words[3:])
    ):
        return Found([Caller(where, words[2], uses_uv=False)], [])
    return Found([], [_unparsed(where, entry)])


def task_callers(task: dict, where: str) -> Found:
    """The module a VS Code task runs, from its `command` and `args`."""
    mentions = [s for s in _strings(task) if _MENTION_RE.search(s)]
    if not mentions:
        return _NONE
    command, args = task.get("command"), task.get("args") or []
    shapes = {
        "python3": [["-m"]],
        "uv": [["run", "--frozen", "python3", "-m"], ["run", "python3", "-m"]],
    }
    for prefix in shapes.get(command, []):
        n = len(prefix)
        if args[:n] == prefix and len(args) > n and mentions == [args[n]]:
            return Found([Caller(where, args[n], uses_uv=command == "uv")], [])
    return Found([], [_unparsed(where, m) for m in mentions])


def _strings(node):
    """Every string in a loaded document, keys included."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _strings(item)


def _walk(node, where: str, parse: dict) -> Found:
    """Every mention in a loaded YAML document: a string under one of `parse`'s keys goes to that
    key's parser, and any other mention is unparsed."""
    found = _NONE
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{where}.{key}"
            if isinstance(key, str) and _MENTION_RE.search(key):
                found += Found([], [_unparsed(here, key)])
            if isinstance(value, str) and key in parse:
                found += parse[key](value, here)
            else:
                found += _walk(value, here, parse)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            found += _walk(item, f"{where}[{index}]", parse)
    elif isinstance(node, str) and _MENTION_RE.search(node):
        found += Found([], [_unparsed(where, node)])
    return found


def workflow_callers(text: str, where: str) -> Found:
    return _walk(yaml.safe_load(text), where, {"run": shell_callers, "runCmd": shell_callers})


def precommit_callers(text: str, where: str) -> Found:
    return _walk(yaml.safe_load(text), where, {"entry": entry_callers})


def tasks_callers(text: str, where: str) -> Found:
    document = json.loads(text)
    tasks = document.get("tasks") or []
    found = _NONE
    for index, task in enumerate(tasks):
        found += task_callers(task, f"{where}.tasks[{index}]")
    rest = {key: value for key, value in document.items() if key != "tasks"}
    return found + _walk(rest, where, {})


def unresolved(module: str, root: Path) -> str | None:
    """Why `python3 -m <module>` from `root` would not run its main, or None if it would."""
    path = root.joinpath(*module.split(".")).with_suffix(".py")
    if not path.is_file():
        return f"{module}: no {path.relative_to(root)} (is it in its package's `srcs` filegroup?)"
    if not _MAIN_GUARD_RE.search(path.read_text(encoding="utf-8")):
        return f"{module}: {path.relative_to(root)} has no `__main__` guard, so -m runs nothing"
    return None


def _files_run(module: str, root: Path) -> list[Path] | None:
    """The files under `root` that importing `module` runs, or None if it is not there. A directory
    with no `__init__.py` is a package that runs nothing."""
    parts = module.split(".")
    path = root.joinpath(*parts)
    own = path.with_suffix(".py")
    if not own.is_file() and not path.is_dir():
        return None
    inits = [root.joinpath(*parts[:n], "__init__.py") for n in range(1, len(parts) + 1)]
    return [file for file in (own, *inits) if file.is_file()]


def _imported_modules(file: Path, root: Path) -> Iterator[str]:
    """Every module `file` imports, at any depth in it."""
    package = file.relative_to(root).parent.parts
    for node in ast.walk(ast.parse(file.read_bytes(), str(file))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else ()
            source = ".".join((*base, *filter(None, [node.module])))
            # What a `from` takes out of a directory is a module; out of a file, an attribute.
            if root.joinpath(*source.split(".")).is_dir():
                yield from (f"{source}.{alias.name}" for alias in node.names)
            else:
                yield source


def missing_from_bare_python(module: str, root: Path) -> list[str]:
    """Each thing `module`'s imports reach that a bare `python3` may not have."""
    missing = []
    seen = set()
    queue = [(module, module)]
    for name, importer in queue:
        top = name.partition(".")[0]
        if top in sys.stdlib_module_names:
            continue
        in_repo = (root / top).is_dir()
        key = name if in_repo else top
        if key in seen:
            continue
        seen.add(key)
        if not in_repo:
            missing.append(
                f"the third-party package `{top}`, which {importer} imports; run it under "
                "`uv run --frozen`"
            )
        elif (files := _files_run(name, root)) is None:
            missing.append(
                f"{name}, which {importer} imports and this test cannot find, so what it needs is "
                "unknown (is it in this test's `data`?)"
            )
        else:
            queue += [(found, name) for file in files for found in _imported_modules(file, root)]
    return missing


def interpreter_problems(caller: Caller, root: Path) -> list[str]:
    """Why `caller` may run its module on an interpreter that lacks a package the module imports."""
    if caller.uses_uv:
        return []
    return [
        f"{caller.where}: runs {caller.module} on a bare `python3`, but its imports reach {what}"
        for what in missing_from_bare_python(caller.module, root)
    ]


class ShellCallersTest(unittest.TestCase):
    def test_the_two_run_shapes_are_callers(self):
        for script, uses_uv in (
            ("python3 -m meta.scripts.a.b --flag", False),
            ("uv run python3 -m meta.scripts.a.b", True),
            ("uv run --frozen python3 -m meta.scripts.a.b", True),
            ("state=$(python3 -m meta.scripts.a.b --check < in.md)", False),
            ("state=$(uv run --frozen python3 -m meta.scripts.a.b)", True),
            ("done < <(python3 -m meta.scripts.a.b --what modules)", False),
            ("gh api x | python3 -m meta.scripts.a.b", False),
            ("uv run true && python3 -m meta.scripts.a.b", False),
            ("python3 -m meta.scripts.a.b \\\n  --emit go", False),
        ):
            with self.subTest(script=script):
                expected = Found([Caller("w", "meta.scripts.a.b", uses_uv)], [])
                self.assertEqual(shell_callers(script, "w"), expected)

    def test_a_file_run_by_path_is_refused(self):
        found = shell_callers("python3 meta/scripts/a/b.py", "w")
        self.assertEqual(found.callers, [])
        self.assertIn("by path", found.problems[0])

    def test_an_unlisted_shape_is_refused_rather_than_skipped(self):
        for script in (
            "python -m meta.scripts.a.b",
            "bazel run //meta/scripts/a:b",
            "uv run --with x python3 -m meta.scripts.a.b",
            "echo meta.scripts.a.b",
        ):
            with self.subTest(script=script):
                found = shell_callers(script, "w")
                self.assertEqual(found.callers, [])
                self.assertEqual(len(found.problems), 1)

    def test_a_comment_is_not_a_caller(self):
        self.assertEqual(shell_callers("# see meta/scripts/a/b.py\necho hi", "w"), _NONE)

    def test_a_hash_inside_a_word_does_not_hide_a_later_caller(self):
        found = shell_callers("echo a#b && python3 -m meta.scripts.a.b", "w")
        self.assertEqual(found, Found([Caller("w", "meta.scripts.a.b", uses_uv=False)], []))


class EntryCallersTest(unittest.TestCase):
    def test_either_interpreter_name(self):
        for entry in ("python -m meta.scripts.a.b", "python3 -m meta.scripts.a.b"):
            with self.subTest(entry=entry):
                expected = Found([Caller("w", "meta.scripts.a.b", uses_uv=False)], [])
                self.assertEqual(entry_callers(entry, "w"), expected)

    def test_a_file_run_by_path_is_refused(self):
        self.assertIn("by path", entry_callers("python3 meta/scripts/a/b.py", "w").problems[0])

    def test_an_entry_naming_no_script_is_not_a_caller(self):
        self.assertEqual(entry_callers("bazel mod tidy", "w"), _NONE)


class TaskCallersTest(unittest.TestCase):
    def test_both_task_shapes(self):
        for task in (
            {"command": "python3", "args": ["-m", "meta.scripts.a.b"]},
            {"command": "uv", "args": ["run", "--frozen", "python3", "-m", "meta.scripts.a.b"]},
            {"command": "uv", "args": ["run", "python3", "-m", "meta.scripts.a.b"]},
        ):
            with self.subTest(task=task):
                expected = Found([Caller("w", "meta.scripts.a.b", task["command"] == "uv")], [])
                self.assertEqual(task_callers(task, "w"), expected)

    def test_a_file_run_by_path_is_refused(self):
        task = {"command": "python3", "args": ["${workspaceFolder}/meta/scripts/a/b.py"]}
        self.assertIn("by path", task_callers(task, "w").problems[0])

    def test_a_task_naming_no_script_is_not_a_caller(self):
        self.assertEqual(task_callers({"command": "bazel", "args": ["test", "//..."]}, "w"), _NONE)

    def test_a_mention_outside_the_tasks_is_refused(self):
        text = json.dumps({"// note": "see meta/scripts/a/b.py", "tasks": []})
        self.assertEqual(len(tasks_callers(text, "w").problems), 1)


class WalkTest(unittest.TestCase):
    def test_a_run_cmd_is_read_as_a_run_is(self):
        text = "jobs: {j: {steps: [{with: {runCmd: python3 -m meta.scripts.a.b}}]}}"
        (caller,) = workflow_callers(text, "w").callers
        self.assertEqual((caller.module, caller.uses_uv), ("meta.scripts.a.b", False))

    def test_a_mention_outside_run_is_refused(self):
        text = "jobs:\n  j:\n    steps:\n      - name: meta.scripts.a.b\n        run: echo\n"
        found = workflow_callers(text, "w")
        self.assertEqual(found.callers, [])
        self.assertEqual(len(found.problems), 1)


class UnresolvedTest(unittest.TestCase):
    def test_a_module_resolves_only_to_a_file_with_a_main_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / "meta/scripts/a"
            package.mkdir(parents=True)
            (package / "runs.py").write_text('if __name__ == "__main__":\n    main()\n')
            (package / "library.py").write_text("X = 1\n")
            self.assertIsNone(unresolved("meta.scripts.a.runs", root))
            self.assertIn("no `__main__` guard", unresolved("meta.scripts.a.library", root) or "")
            self.assertIn("filegroup", unresolved("meta.scripts.a.missing", root) or "")


class InterpreterProblemsTest(unittest.TestCase):
    def problems(self, files: dict[str, str], uses_uv: bool = False) -> list[str]:
        """What is wrong with running `meta.scripts.a.runs` in a tree holding `files`."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, text in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return interpreter_problems(Caller("w", "meta.scripts.a.runs", uses_uv), root)

    def assert_reaches(self, what: str, files: dict[str, str]) -> None:
        """One problem, naming the caller, the module it runs and `what` that reaches."""
        problems = self.problems(files)
        self.assertEqual(len(problems), 1, problems)
        for part in ("w: ", "runs meta.scripts.a.runs ", what):
            self.assertIn(part, problems[0])

    def test_a_package_imported_directly(self):
        for line in ("import yaml", "import yaml.nodes", "from yaml import nodes"):
            with self.subTest(line=line):
                self.assert_reaches("`yaml`", {"meta/scripts/a/runs.py": line})

    def test_a_package_imported_inside_a_function(self):
        text = "def main():\n    if True:\n        import yaml\n"
        self.assert_reaches("`yaml`", {"meta/scripts/a/runs.py": text})

    def test_a_package_imported_through_another_module(self):
        for line in (
            "import meta.ware.reads",
            "from meta.ware import reads",
            "from meta.ware.reads import load",
            "from ...ware import reads",
        ):
            with self.subTest(line=line):
                files = {"meta/scripts/a/runs.py": line, "meta/ware/reads.py": "import yaml"}
                self.assert_reaches("`yaml`, which meta.ware.reads imports", files)

    def test_a_package_imported_by_a_parent_packages_init(self):
        files = {
            "meta/scripts/a/runs.py": "from meta.ware import plain",
            "meta/ware/__init__.py": "import yaml",
            "meta/ware/plain.py": "",
        }
        self.assert_reaches("`yaml`", files)

    def test_the_standard_library_alone_is_fine_on_a_bare_python(self):
        files = {
            "meta/scripts/a/runs.py": "from __future__ import annotations\n"
            "import os.path\nfrom meta.scripts.a import library\n",
            # Imports back, so a walk that forgot where it had been would not end.
            "meta/scripts/a/library.py": "import json\nimport meta.scripts.a.runs\n",
        }
        self.assertEqual(self.problems(files), [])

    def test_a_repository_module_that_is_not_found(self):
        for line in (
            "import meta.ware.absent",
            "from meta.ware import absent",
            "from meta.ware.absent import load",
        ):
            with self.subTest(line=line):
                files = {"meta/scripts/a/runs.py": line, "meta/ware/present.py": ""}
                self.assert_reaches("meta.ware.absent, which", files)

    def test_uv_run_is_accepted_whatever_the_module_imports(self):
        for line in ("import yaml", "import json"):
            with self.subTest(line=line):
                self.assertEqual(self.problems({"meta/scripts/a/runs.py": line}, uses_uv=True), [])


class ThisRepoTest(unittest.TestCase):
    """Each source on its own, so one whose parsing broke cannot hide behind another's callers."""

    @classmethod
    def setUpClass(cls):
        workflows = _NONE
        actions = _NONE
        for path in action_yaml_files(RUNFILES_ROOT):
            where = str(path.relative_to(RUNFILES_ROOT))
            found = workflow_callers(path.read_text(encoding="utf-8"), where)
            if path.is_relative_to(RUNFILES_ROOT / ".github/actions"):
                actions += found
            else:
                workflows += found
        precommit = RUNFILES_ROOT / ".pre-commit-config.yaml"
        tasks = RUNFILES_ROOT / ".vscode/tasks.json"
        cls.sources = {
            "workflows": workflows,
            "composite actions": actions,
            "pre-commit": precommit_callers(precommit.read_text(encoding="utf-8"), precommit.name),
            "tasks.json": tasks_callers(tasks.read_text(encoding="utf-8"), "tasks.json"),
        }

    def test_every_caller_is_in_a_recognised_shape(self):
        for source, found in self.sources.items():
            with self.subTest(source=source):
                self.assertEqual(found.problems, [])

    def test_every_caller_names_a_module_that_runs(self):
        for source, found in self.sources.items():
            for caller in found.callers:
                with self.subTest(source=source, where=caller.where):
                    self.assertIsNone(unresolved(caller.module, RUNFILES_ROOT))

    def test_every_caller_has_the_packages_its_module_imports(self):
        for source, found in self.sources.items():
            for caller in found.callers:
                with self.subTest(source=source, where=caller.where):
                    self.assertEqual(interpreter_problems(caller, RUNFILES_ROOT), [])

    def test_each_source_yields_a_caller(self):
        for source, found in self.sources.items():
            with self.subTest(source=source):
                self.assertTrue(found.callers, f"no caller read out of {source}; parsing broke")


if __name__ == "__main__":
    unittest.main()
