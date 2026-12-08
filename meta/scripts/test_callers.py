"""Every caller of a module under meta/scripts runs it by a module name that resolves.

A stale caller fails loudly, but only when its step runs, and several never run on the PR that
breaks them: renovate-derived-files.yml waits for a Renovate PR, renovate-run-after-automerge.yml
for an automerge, and devcontainer.yml's `publish` for a push to `main`. So this reads every place
a caller can live — workflow and composite-action `run:` text, pre-commit `entry:` and
`.vscode/tasks.json` — and holds each to a shape it recognises:

  - `python3 -m meta.scripts.<package>.<module>`, optionally behind `uv run [--frozen]`, in `run:`;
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
"""

import json
import re
import shlex
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple

import yaml
from meta.scripts.common.runfiles_root import RUNFILES_ROOT
from meta.scripts.common.workflows import action_yaml_files

_MENTION_RE = re.compile(r"meta[/.]scripts")
_BY_PATH_RE = re.compile(r"meta/scripts/\S*\.py\b")
_MAIN_GUARD_RE = re.compile(r"""^if __name__ == ["']__main__["']:""", re.M)

_RUN_INTERPRETERS = frozenset({"python3"})
_ENTRY_INTERPRETERS = frozenset({"python", "python3"})


class Found(NamedTuple):
    """The modules a source runs, each with where it was found, and what could not be read."""

    callers: list[tuple[str, str]]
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


def _is_operator(word: str, punctuation: str) -> bool:
    return set(word) <= set(punctuation)


def _runs_module(words: list[str], i: int, interpreters: frozenset[str], punctuation: str) -> bool:
    """Whether `words[i]` is the module of `<interpreter> -m <module>` at the start of a command,
    optionally behind `uv run [--frozen]`."""
    if i < 2 or words[i - 1] != "-m" or words[i - 2] not in interpreters:
        return False
    head = words[: i - 2]
    for prefix in (["uv", "run", "--frozen"], ["uv", "run"], []):
        if prefix and head[-len(prefix) :] != prefix:
            continue
        before = head[: len(head) - len(prefix)]
        if not before or _is_operator(before[-1], punctuation):
            return True
    return False


def shell_callers(script: str, where: str) -> Found:
    """The modules a `run:` script runs. Tokenised as `classify_changed_paths.invocations` does,
    so a shell operator ends a command and a `#` comment is dropped."""
    found = _NONE
    for line in script.replace("\\\n", " ").splitlines():
        if not _MENTION_RE.search(line):
            continue
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
        for i, word in enumerate(words):
            if not _MENTION_RE.search(word):
                continue
            if _runs_module(words, i, _RUN_INTERPRETERS, lexer.punctuation_chars):
                found += Found([(where, word)], [])
            else:
                found += Found([], [_unparsed(where, line.strip())])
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
        return Found([(where, words[2])], [])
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
            return Found([(where, args[n])], [])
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
    return _walk(yaml.safe_load(text), where, {"run": shell_callers})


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


class ShellCallersTest(unittest.TestCase):
    def test_the_two_run_shapes_are_callers(self):
        for script in (
            "python3 -m meta.scripts.a.b --flag",
            "uv run python3 -m meta.scripts.a.b",
            "uv run --frozen python3 -m meta.scripts.a.b",
            "state=$(python3 -m meta.scripts.a.b --check < in.md)",
            "done < <(python3 -m meta.scripts.a.b --what modules)",
            "gh api x | python3 -m meta.scripts.a.b",
            "python3 -m meta.scripts.a.b \\\n  --emit go",
        ):
            with self.subTest(script=script):
                self.assertEqual(shell_callers(script, "w"), Found([("w", "meta.scripts.a.b")], []))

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


class EntryCallersTest(unittest.TestCase):
    def test_either_interpreter_name(self):
        for entry in ("python -m meta.scripts.a.b", "python3 -m meta.scripts.a.b"):
            with self.subTest(entry=entry):
                self.assertEqual(entry_callers(entry, "w"), Found([("w", "meta.scripts.a.b")], []))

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
                self.assertEqual(task_callers(task, "w"), Found([("w", "meta.scripts.a.b")], []))

    def test_a_file_run_by_path_is_refused(self):
        task = {"command": "python3", "args": ["${workspaceFolder}/meta/scripts/a/b.py"]}
        self.assertIn("by path", task_callers(task, "w").problems[0])

    def test_a_task_naming_no_script_is_not_a_caller(self):
        self.assertEqual(task_callers({"command": "bazel", "args": ["test", "//..."]}, "w"), _NONE)

    def test_a_mention_outside_the_tasks_is_refused(self):
        text = json.dumps({"// note": "see meta/scripts/a/b.py", "tasks": []})
        self.assertEqual(len(tasks_callers(text, "w").problems), 1)


class WalkTest(unittest.TestCase):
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


class ThisRepoTest(unittest.TestCase):
    """Each source on its own, so one whose parsing broke cannot hide behind another's callers."""

    def _sources(self) -> dict[str, Found]:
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
        return {
            "workflows": workflows,
            "composite actions": actions,
            "pre-commit": precommit_callers(precommit.read_text(encoding="utf-8"), precommit.name),
            "tasks.json": tasks_callers(tasks.read_text(encoding="utf-8"), "tasks.json"),
        }

    def test_every_caller_is_in_a_recognised_shape(self):
        for source, found in self._sources().items():
            with self.subTest(source=source):
                self.assertEqual(found.problems, [])

    def test_every_caller_names_a_module_that_runs(self):
        for source, found in self._sources().items():
            for where, module in found.callers:
                with self.subTest(source=source, where=where):
                    self.assertIsNone(unresolved(module, RUNFILES_ROOT))

    def test_each_source_yields_a_caller(self):
        # Composite actions are exempt: none calls a script today. Their mentions are still held
        # to a recognised shape above.
        for source, found in self._sources().items():
            if source == "composite actions":
                continue
            with self.subTest(source=source):
                self.assertTrue(found.callers, f"no caller read out of {source}; parsing broke")


if __name__ == "__main__":
    unittest.main()
