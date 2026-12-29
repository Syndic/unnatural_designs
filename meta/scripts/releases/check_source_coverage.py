#!/usr/bin/env python3
"""Holds each ware's source file pattern set to covering what its publishing target is built from.

A ware's minimum bump counts the PRs that touched its source file pattern set, so a build input
outside the set can change the ware without counting. This asks Bazel for the checked-in files the
publishing target depends on, source files and the BUILD and `.bzl` files that define the targets
between, and fails any the set does not match.

Only this repository's files are asked about, and the query says so itself. An input from another
repository (`@...`) is not a tracked file, and what selects it is tracked: MODULE.bazel, which a
set covers or not like any other path.

Usage: python3 -m meta.scripts.releases.check_source_coverage [-- <bazel flags>]
"""

from __future__ import annotations

import sys
from collections.abc import Iterable

from meta.scripts.common.workspace import exit_status
from meta.scripts.releases.bazel_query import bazel_flags, query
from meta.scripts.releases.sources import matches, source_patterns
from meta.scripts.releases.ware_registry import WARES, Ware

_MAIN_REPOSITORY = "//"


def query_for(ware: Ware) -> str:
    deps = f"deps({ware.publishing_target})"
    # `filter` matches each label as printed: this repository's begin `//`, and every other
    # repository's `@`.
    return f'filter("^{_MAIN_REPOSITORY}", kind("source file", {deps}) union buildfiles({deps}))'


def tracked_path(label: str) -> str:
    """The repository-relative path a file label of this repository names."""
    if not label.startswith(_MAIN_REPOSITORY):
        raise SystemExit(
            f"`{label}` is not a label of this repository, and the query asks for no others"
        )
    package, _, name = label.removeprefix(_MAIN_REPOSITORY).partition(":")
    return f"{package}/{name}" if package else name


def tracked_paths(labels: Iterable[str]) -> list[str]:
    """The distinct paths `labels` name, sorted."""
    return sorted({tracked_path(label) for label in labels})


def findings(ware: Ware, paths: Iterable[str], patterns: tuple[str, ...]) -> list[str]:
    """One `path:line: message` per build input of `ware` its source file pattern set misses."""
    return [
        f"{path}:1: is a build input of `{ware.publishing_target}` and outside `{ware.name}`'s "
        f"source file pattern set `{ware.source_set}`, so changing it would not count toward the "
        "ware's version. Add it to the set."
        for path in paths
        if not matches(path, patterns)
    ]


def main(argv: list[str]) -> int:
    flags = bazel_flags(argv)
    errors = 0
    for ware in WARES:
        paths = tracked_paths(query(query_for(ware), flags))
        found = findings(ware, paths, source_patterns(ware))
        for line in found:
            print(line)
        if not found:
            print(f"`{ware.name}`: {len(paths)} checked-in build input(s), each in its set")
        errors += len(found)
    return exit_status(errors)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
