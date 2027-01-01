#!/usr/bin/env python3
"""Fails on shell that `shell_allowlist.py` does not name, and on an entry whose shell is gone.

The rule, and where logic goes instead of shell, is .claude/CLAUDE.md's "New logic is Python, not
shell". What counts as shell here:

  - a tracked file with a shell extension or a shell shebang;
  - a workflow or composite action's `run:`, or a `runCmd` input to `devcontainers/ci`, that holds
    more than one command or is one that hands a script to a shell (`<shell> -c`, whatever runs it,
    a here-string to a shell, or `eval`);
  - a `devcontainer.json` lifecycle command that does either;
  - a pre-commit `entry:` that runs `<shell> -c`;
  - in tracked Python, `shell=True`, an argv that runs `<shell> -c`, or a call that always goes
    through a shell.

Each entry admits one occurrence, so porting one has to delete its entry. A file this cannot parse
is a finding.

Known limits:

  - A listed occurrence can still grow: this stops new shell, not edits to old shell.
  - A shell is seen only where it is a word of the command. One that another program starts on a
    string, as `ssh host '…'`, `su -c '…'` and `env -S '…'` do, is not.
  - In Python, an argv is read only where it is written out as one list, one tuple or one call's
    arguments, not where it is added together or unpacked. A shell in it is known from a literal,
    `which("bash")`, or a variable or attribute that the same file assigns either.
  - Not scanned: Dockerfile `RUN` lines, which are image configuration, and Starlark `cmd`s, Go's
    `exec.Command` and `.vscode/tasks.json`, none of which holds shell logic today.

Usage: python3 -m meta.scripts.tree_checks.check_shell_allowlist
"""

import ast
import json
import re
import shlex
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path, PurePosixPath
from typing import Final, NamedTuple

import yaml
from meta.scripts.common import shell
from meta.scripts.common.jsonc import strip_jsonc
from meta.scripts.common.workflows import action_steps, precommit_hooks, run_steps
from meta.scripts.common.workspace import exit_status, tracked_files, workspace_root
from meta.scripts.tree_checks.shell_allowlist import PENDING, PERMANENT

ALLOWLIST: Final = "meta/scripts/tree_checks/shell_allowlist.py"

_RULE = 'see .claude/CLAUDE.md "New logic is Python, not shell".'
_INSTEAD = (
    f"Put the logic in Python, for CI a module under meta/scripts run as one command; {_RULE}"
)
_INSTEAD_IN_PYTHON = f"Do the logic in Python and run each program from an argv list; {_RULE}"

# The `where` of an entry for a whole file.
_SCRIPT = "shell script"

_SCRIPT_EXTENSIONS = frozenset({".sh", ".bash", ".bats", ".zsh", ".ksh"})
_SCRIPT_INTERPRETERS = shell.SHELLS | {"bats"}

_LIFECYCLE_COMMANDS = (
    "initializeCommand",
    "onCreateCommand",
    "updateContentCommand",
    "postCreateCommand",
    "postStartCommand",
    "postAttachCommand",
)

# Python calls that hand their argument to a shell.
_SHELL_CALLS = frozenset(
    {
        ("os", "system"),
        ("os", "popen"),
        ("subprocess", "getoutput"),
        ("subprocess", "getstatusoutput"),
        ("asyncio", "create_subprocess_shell"),
    }
)


class Finding(NamedTuple):
    """One occurrence of shell, or a file that could not be read for it.

    `where` names the occurrence within its file, as an allowlist entry does. None is one no entry
    can admit: an unparsed file, or a step with neither name nor id.
    """

    path: str
    line: int
    where: str | None
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


# A file's findings, from its repo-relative path and its place on disk.
Detector = Callable[[str, Path], list[Finding]]


def _command_problem(command: object) -> str | None:
    """What makes a command line, or an argv list, more shell than a single command, or None."""
    if isinstance(command, str) and shell.is_compound(command):
        return "holds more than one command"
    if (isinstance(command, str) and shell.hands_script_to_shell(command)) or (
        isinstance(command, list) and shell.runs_inline_script(command)
    ):
        return "hands a script to a shell"
    return None


def _shebang(file: Path) -> list[str]:
    """The names of the programs and arguments on a file's `#!` line; empty without one."""
    with file.open("rb") as f:
        first = f.readline(512)
    if not first.startswith(b"#!"):
        return []
    return [PurePosixPath(word).name for word in first[2:].decode(errors="replace").split()]


def script_findings(path: str, file: Path) -> list[Finding]:
    """A shell extension, or a shell anywhere on the `#!` line, which covers every form of `env`."""
    if PurePosixPath(path).suffix in _SCRIPT_EXTENSIONS or _SCRIPT_INTERPRETERS & {*_shebang(file)}:
        return [Finding(path, 1, _SCRIPT, f"shell script. {_INSTEAD}")]
    return []


def step_findings(path: str, file: Path) -> list[Finding]:
    """A `run:` or `runCmd` in a workflow or composite action that is more than a single command."""
    runs, problems = run_steps(file)
    commands = [
        (
            "run:",
            s.job,
            s.name,
            s.line,
            s.value.value if isinstance(s.value, yaml.ScalarNode) else None,
        )
        for s in runs
    ]
    # GitHub reads an action's name and its inputs' names without regard to case.
    commands += [
        ("runCmd", s.job, s.name, line, value)
        for s in action_steps(file)[0]
        if (s.uses or "").lower().startswith("devcontainers/ci@")
        for name, (value, line) in s.inputs.items()
        if name.lower() == "runcmd"
    ]
    found = [Finding(path, line, None, problem) for line, problem in problems.items()]
    for kind, job, name, line, command in commands:
        if command is None:
            found.append(Finding(path, line, None, f"`{kind}` in `{job}` is not a plain string"))
        elif problem := _command_problem(command):
            where = f"{job} / {name}" if name else None
            subject = (
                f"`{kind}` of step `{where}`" if where else f"unnamed `{kind}` step in `{job}`"
            )
            found.append(Finding(path, line, where, f"{subject} {problem}. {_INSTEAD}"))
    return found


def lifecycle_findings(path: str, file: Path) -> list[Finding]:
    """A lifecycle command that is more than a single command, in any of its three forms: a string a
    shell reads, an argv list, or an object holding several of either."""
    text = strip_jsonc(file.read_text(encoding="utf-8"))
    try:
        config = json.loads(text)
    except json.JSONDecodeError as exc:
        return [Finding(path, exc.lineno, None, f"could not be parsed as JSON ({exc.msg})")]
    found = []
    for key in _LIFECYCLE_COMMANDS:
        value = config.get(key)
        named = value.items() if isinstance(value, dict) else [(None, value)]
        for name, command in named:
            if problem := _command_problem(command):
                where = key if name is None else f"{key}.{name}"
                declared = re.search(rf'"{key}"\s*:', text)
                line = text.count("\n", 0, declared.start()) + 1 if declared else 1
                found.append(Finding(path, line, where, f"`{where}` {problem}. {_INSTEAD}"))
    return found


def hook_findings(path: str, file: Path) -> list[Finding]:
    """A pre-commit hook whose `entry:`, with its `args:`, runs `<shell> -c`. pre-commit splits an
    `entry:` into an argv itself, so an operator in one reaches no shell."""
    hooks, problems = precommit_hooks(file)
    found = [Finding(path, line, None, problem) for line, problem in problems.items()]
    for hook in hooks:
        try:
            argv = [*shlex.split(hook.entry), *hook.args]
        except ValueError as exc:
            message = f"`entry:` of hook `{hook.id}` cannot be split into words ({exc})"
            found.append(Finding(path, hook.line, None, message))
            continue
        if shell.runs_inline_script(argv):
            message = f"`entry:` of hook `{hook.id}` hands a script to a shell. {_INSTEAD}"
            where = f"hook {hook.id}" if hook.id else None
            found.append(Finding(path, hook.line, where, message))
    return found


def _with_scope(node: ast.AST, scope: str = "") -> Iterator[tuple[ast.AST, str]]:
    """Every node below `node`, with the dotted name of the class or function it is in."""
    for child in ast.iter_child_nodes(node):
        yield child, scope
        inner = scope
        if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            inner = f"{scope}.{child.name}" if scope else child.name
        yield from _with_scope(child, inner)


def _word(node: ast.AST | None, known: Mapping[str, str]) -> str | None:
    """The string an argv element is, as far as the source says: a literal, `which("bash")`, a
    variable or attribute assigned either, or the first of those in an `or`."""
    match node:
        case ast.Constant(value=str(value)):
            return value
        case ast.Call(
            func=ast.Name(id="which") | ast.Attribute(attr="which"),
            args=[ast.Constant(value=str(value)), *_],
        ):
            return value
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return known.get(name)
        case ast.BoolOp(op=ast.Or(), values=values):
            return next((word for v in values if (word := _word(v, known)) is not None), None)
    return None


def _shell_variables(tree: ast.AST) -> dict[str, str]:
    """Each variable or attribute the file assigns a shell to, by name alone, in any scope."""
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign | ast.AnnAssign):
            word = _word(node.value, {})
            if word is not None and PurePosixPath(word).name in shell.SHELLS:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        found[target.id] = word
                    elif isinstance(target, ast.Attribute):
                        found[target.attr] = word
    return found


def _imported_modules(tree: ast.AST) -> dict[str, str]:
    """`{local name: module}` for every `import` in the file."""
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                found[alias.asname or top] = alias.name if alias.asname else top
    return found


def python_findings(path: str, file: Path) -> list[Finding]:
    """`shell=True`, an argv running `<shell> -c`, or a call, or from-import, of a function that
    always goes through a shell. Named by the function or class it is in."""
    try:
        tree = ast.parse(file.read_bytes(), filename=path)
    except SyntaxError as exc:
        return [Finding(path, exc.lineno or 1, None, f"could not be parsed as Python ({exc.msg})")]
    variables, modules = _shell_variables(tree), _imported_modules(tree)
    found = []
    for node, scope in _with_scope(tree):
        match node:
            case ast.keyword(arg="shell", value=ast.Constant(value=True)):
                problem = "`shell=True` runs a string through a shell"
            case ast.List(elts=words) | ast.Tuple(elts=words) | ast.Call(args=words) if (
                shell.runs_inline_script(_word(w, variables) for w in words)
            ):
                problem = "an argv hands a script to a shell"
            case ast.Call(func=ast.Attribute(value=ast.Name(id=name), attr=attr)) if (
                modules.get(name),
                attr,
            ) in _SHELL_CALLS:
                problem = f"`{modules[name]}.{attr}` runs its argument through a shell"
            case ast.ImportFrom(module=module, names=names) if any(
                (module, alias.name) in _SHELL_CALLS for alias in names
            ):
                problem = f"imports a `{module}` function that runs its argument through a shell"
            case _:
                continue
        where = scope or "module level"
        message = f"{problem}, in `{where}`. {_INSTEAD_IN_PYTHON}"
        found.append(Finding(path, node.lineno, where, message))
    return found


def detectors(path: str, file: Path) -> Iterator[Detector]:
    """What to read one tracked file for."""
    name, suffix = PurePosixPath(path).name, PurePosixPath(path).suffix
    yield script_findings
    # An action's file name is fixed but its directory is not, so it is found by name.
    if name in ("action.yml", "action.yaml") or (
        PurePosixPath(path).parent == PurePosixPath(".github/workflows")
        and suffix in (".yml", ".yaml")
    ):
        yield step_findings
    if name in ("devcontainer.json", ".devcontainer.json"):
        yield lifecycle_findings
    if name == ".pre-commit-config.yaml":
        yield hook_findings
    if suffix == ".py" or any(word.startswith("python") for word in _shebang(file)):
        yield python_findings


def find(root: Path) -> list[Finding]:
    """Every occurrence of shell in the tracked tree."""
    return [
        finding
        for path in tracked_files(root)
        if (root / path).is_file()
        for detector in detectors(path, root / path)
        for finding in detector(path, root / path)
    ]


# `{path: {where: why it is listed}}`, the shape of both halves of the allowlist.
Entries = Mapping[str, Mapping[str, str]]


def compare(
    found: Iterable[Finding], *allowlists: Entries
) -> tuple[list[Finding], list[tuple[str, str]]]:
    """The findings no entry admits, and the `(path, where)` of each entry that admits none."""
    unused = {
        (path, where) for entries in allowlists for path in entries for where in entries[path]
    }
    listed = frozenset(unused)
    refused = []
    for finding in found:
        if finding.where is None:
            refused.append(finding)
            continue
        site = (finding.path, finding.where)
        if site in unused:
            unused.remove(site)
        elif site in listed:
            extra = f"{finding.message} The allowlist entry for it admits one occurrence."
            refused.append(finding._replace(message=extra))
        else:
            refused.append(finding)
    return refused, sorted(unused)


def entry_lines(source: str) -> dict[tuple[str, str], int]:
    """`{(path, where): line}` for every entry in the allowlist module's source."""
    return {
        (path, where): key.lineno
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Dict)
        for outer, inner in zip(node.keys, node.values, strict=True)
        if (path := _word(outer, {})) is not None and isinstance(inner, ast.Dict)
        for key in inner.keys
        if key is not None and (where := _word(key, {})) is not None
    }


def check(root: Path) -> list[str]:
    refused, stale = compare(find(root), PERMANENT, PENDING)
    problems = [str(finding) for finding in refused]
    if stale:
        lines = entry_lines((root / ALLOWLIST).read_text(encoding="utf-8"))
        problems += [
            f"{ALLOWLIST}:{lines.get((path, where), 1)}: no shell in {path} matches `{where}`, so "
            "delete this entry"
            for path, where in stale
        ]
    return problems


def main() -> int:
    problems = check(workspace_root())
    for problem in problems:
        print(problem)
    if problems:
        print(f"\n{len(problems)} problem(s) with shell in the tree.", file=sys.stderr)
    else:
        print("All shell in the tree is on the allowlist, and every entry matches some.")
    return exit_status(len(problems))


if __name__ == "__main__":
    sys.exit(main())
