#!/usr/bin/env python3
"""
Verifies that every Go version declaration in the repo agrees with go.work's `go` line.

go.work is the canonical pin: CI's setup-go steps read it. A `toolchain` line there, which is
optional, must name the same release, because setup-go installs it in preference to the `go` line.
Three other sites cannot read go.work, and carry their own version:

  - MODULE.bazel `go_sdk.download`   -- the SDK Bazel builds with, once per platform. Must equal
                                        the pin.
  - .devcontainer/devcontainer.json  -- the `go` feature's `version` option: the Go on the
                                        container's PATH, which `go` commands run there use. Must
                                        equal the pin.
  - each module's go.mod `go` line   -- the oldest Go the module supports, so it may trail the pin
                                        but never pass it.

Nothing else reports most drift between them. A newer toolchain satisfies an older `go` line, so
CI, Bazel and the devcontainer can each run a different Go with every check green.

A site whose version cannot be read is a problem, not a pass. A file that is missing or does not
parse raises.

Usage: python3 -m meta.scripts.tree_checks.check_go_version
"""

import ast
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

from meta.scripts.common.jsonc import strip_jsonc
from meta.scripts.common.workspace import (
    col_range,
    diagnostic,
    exit_status,
    find_go_modules,
    workspace_root,
)

GO_WORK = Path("go.work")
MODULE_BAZEL = Path("MODULE.bazel")
DEVCONTAINER = Path(".devcontainer/devcontainer.json")

_GO_FEATURE = "ghcr.io/devcontainers/features/go"

# The pin names one release. `1.27` would let each site resolve its own patch.
_PIN_RE = re.compile(r"\d+\.\d+\.\d+")
_MINIMUM_RE = re.compile(r"\d+\.\d+(\.\d+)?")


class Declaration(NamedTuple):
    """A version as one file spells it, and the 1-based line it is on."""

    version: str
    line: int


def _directive(path: Path, keyword: str) -> Declaration | None:
    """The argument of a go.work or go.mod file's top-level `keyword` line, if it has one."""
    for lineno, line in enumerate(path.read_text().splitlines(), start=1):
        match = re.match(rf"{keyword}\s+(\S+)", line)
        if match:
            return Declaration(match.group(1), lineno)
    return None


def _at(root: Path, rel: Path, line: int, needle: str, message: str) -> str:
    """A diagnostic on `needle` where it sits on `line` of `rel`."""
    return diagnostic(rel, line, col_range(root / rel, line, needle), message)


def _expected(pin: Declaration) -> str:
    return f"expected {pin.version!r} to match {GO_WORK}:{pin.line}"


def read_pin(root: Path) -> tuple[Declaration | None, list[str]]:
    """go.work's `go` version, or None and the problem with it."""
    pin = _directive(root / GO_WORK, "go")
    if pin is None:
        return None, [
            diagnostic(GO_WORK, 1, (1, 2), "no `go` line: the canonical Go version lives here")
        ]
    if not _PIN_RE.fullmatch(pin.version):
        message = f"expected a full release such as 1.27.5, got {pin.version!r}"
        return None, [_at(root, GO_WORK, pin.line, pin.version, message)]
    return pin, []


def check_toolchain(root: Path, pin: Declaration) -> list[str]:
    """A `toolchain` line in go.work must name the pin, since setup-go prefers it to `go`."""
    toolchain = _directive(root / GO_WORK, "toolchain")
    if toolchain is None or toolchain.version == f"go{pin.version}":
        return []
    message = (
        f"toolchain is {toolchain.version!r}, expected 'go{pin.version}' to match "
        f"{GO_WORK}:{pin.line}; setup-go installs the toolchain line's version"
    )
    return [_at(root, GO_WORK, toolchain.line, toolchain.version, message)]


def check_module_bazel(root: Path, pin: Declaration) -> list[str]:
    """Every `go_sdk.download` call must equal the pin, and there must be at least one.

    Read with Python's parser, whose grammar covers MODULE.bazel's Starlark: `version` is an
    argument that most calls in the file take, so only the call it sits in says whose it is.
    """
    downloads = [
        node
        for node in ast.walk(ast.parse((root / MODULE_BAZEL).read_text()))
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "go_sdk.download"
    ]
    if not downloads:
        return [diagnostic(MODULE_BAZEL, 1, (1, 2), "no go_sdk.download call to check")]

    problems = []
    for call in downloads:
        value = next((kw.value for kw in call.keywords if kw.arg == "version"), None)
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            message = f"go_sdk.download has no literal version, {_expected(pin)}"
            problems.append(_at(root, MODULE_BAZEL, call.lineno, "go_sdk.download", message))
        elif value.value != pin.version:
            message = f"go_sdk.download version is {value.value!r}, {_expected(pin)}"
            problems.append(_at(root, MODULE_BAZEL, value.lineno, value.value, message))
    return problems


def check_devcontainer(root: Path, pin: Declaration) -> list[str]:
    """Every `go` feature must set `version` to the pin, and there must be at least one.

    More than one can be there, since a feature's key carries its tag.
    """
    text = strip_jsonc((root / DEVCONTAINER).read_text())
    features = json.loads(text).get("features", {})
    references = [ref for ref in features if re.split("[:@]", ref)[0] == _GO_FEATURE]
    if not references:
        return [diagnostic(DEVCONTAINER, 1, (1, 2), f"no {_GO_FEATURE} feature to check")]

    # json.loads keeps no positions. strip_jsonc keeps line numbers, and its output has no comment
    # to mistake for a key.
    lines = list(enumerate(text.splitlines(), start=1))
    problems = []
    for reference in references:
        feature_line = next(n for n, line in lines if f'"{reference}"' in line)
        options = features[reference]
        if not isinstance(options, dict) or "version" not in options:
            message = f"the go feature sets no `version` option, {_expected(pin)}"
            problems.append(_at(root, DEVCONTAINER, feature_line, reference, message))
        elif (version := str(options["version"])) != pin.version:
            version_line = next(n for n, line in lines if n >= feature_line and '"version"' in line)
            message = f"the go feature's version is {version!r}, {_expected(pin)}"
            problems.append(_at(root, DEVCONTAINER, version_line, version, message))
    return problems


def _release(version: str) -> tuple[int, ...]:
    """`version` as a tuple that orders as Go orders releases: 1.27 before 1.27.0."""
    return tuple(int(part) for part in version.split("."))


def check_go_mods(root: Path, pin: Declaration) -> list[str]:
    """No module may require a newer Go than the pin. An older minimum is fine."""
    problems = []
    for module in sorted(find_go_modules(root)):
        rel = module / "go.mod"
        minimum = _directive(root / rel, "go")
        if minimum is None:
            problems.append(diagnostic(rel, 1, (1, 2), "no `go` line, so no minimum to check"))
        elif not _MINIMUM_RE.fullmatch(minimum.version):
            message = f"cannot compare go {minimum.version} to the pin; use a release, like 1.27.5"
            problems.append(_at(root, rel, minimum.line, minimum.version, message))
        elif _release(minimum.version) > _release(pin.version):
            message = (
                f"requires go {minimum.version}, newer than the {pin.version} pinned at "
                f"{GO_WORK}:{pin.line}"
            )
            problems.append(_at(root, rel, minimum.line, minimum.version, message))
    return problems


def check(root: Path) -> list[str]:
    """Every problem in the tree at `root`. Without a readable pin, only the pin's own."""
    pin, problems = read_pin(root)
    if pin is None:
        return problems
    return [
        *check_toolchain(root, pin),
        *check_module_bazel(root, pin),
        *check_devcontainer(root, pin),
        *check_go_mods(root, pin),
    ]


def main() -> int:
    problems = check(workspace_root())
    for problem in problems:
        print(problem)
    if not problems:
        print(f"Every Go version declaration agrees with {GO_WORK}.")
    return exit_status(len(problems))


if __name__ == "__main__":
    sys.exit(main())
