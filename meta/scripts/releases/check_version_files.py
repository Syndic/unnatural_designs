#!/usr/bin/env python3
"""Holds every registered ware's version file to the version its target branch calls for.

A version file reads an exact version, `X.Y.Z`, or a snapshot version, `X.Y.Z+snapshot` (root
`CONTEXT.md`, "Snapshot version"). Which one each ware reads depends on the kind of the run's
target branch (`branch_kinds.py`):

- On a release branch, the wares that read an exact version are the ones the branch releases.
  There is at least one, each exact version is higher than any that ware has released, and every
  other ware reads a snapshot version.
- On an EBF release branch, the ware its name gives reads the exact version its name gives, the
  next patch on that minor line. Every other ware's version file is as the release tag the branch
  was cut from left it, so a ware released alongside that one still reads an exact version.
- On every other branch, every ware reads a snapshot version. On a pull request into one, each
  snapshot names the ware's highest release, or `0.0.0` if it has none.

This module checks the last of these, and only that each version is a snapshot, not which release
it names. It has no rule for a release branch or an EBF release branch, and a target branch of a
kind with no rule fails the check: a version nothing checked is not a pass. The rule is chosen
inside the check, so it runs under one name on every branch.

Usage: python3 -m meta.scripts.releases.check_version_files
  Reads GITHUB_BASE_REF and GITHUB_REF for the branch. With neither set, as in a local run, the
  kind is `other` and the snapshot rule applies.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterable
from pathlib import Path

from meta.scripts.common.workspace import exit_status, workspace_root
from meta.scripts.releases import versions
from meta.scripts.releases.branch_kinds import OTHER, branch_kind, target_branch
from meta.scripts.releases.ware_registry import WARES, Ware


def snapshot_findings(root: Path, wares: Iterable[Ware]) -> list[str]:
    """One `path:line: message` per version file that does not read a snapshot version.

    A version file that cannot be read or parsed is a finding here too, though
    `check_ware_registry.py` reports it as well: a version this could not read is not a snapshot.
    """
    found = []
    for ware in wares:
        version = versions.read(root / ware.version_file)
        if isinstance(version, str):
            found.append(f"{ware.version_file}:1: ware `{ware.name}`'s version file {version}")
        elif not version.snapshot:
            found.append(
                f"{ware.version_file}:1: ware `{ware.name}` reads exact `{version}`; on this "
                f"branch it has to read `{version}+snapshot`"
            )
    return found


RULES: dict[str, Callable[[Path, Iterable[Ware]], list[str]]] = {OTHER: snapshot_findings}


def findings(root: Path, wares: Iterable[Ware], kind: str) -> list[str]:
    """The findings of the rule for a branch of `kind`, or one finding if no rule covers it."""
    rule = RULES.get(kind)
    if rule is None:
        return [f"no version file rule covers a branch of kind `{kind}`, so nothing was checked"]
    return rule(root, wares)


def main() -> int:
    branch = target_branch(os.environ.get("GITHUB_BASE_REF", ""), os.environ.get("GITHUB_REF", ""))
    kind = branch_kind(branch)
    print(f"target branch: {branch or '(none)'}; kind: {kind}")
    found = findings(workspace_root(), WARES, kind)
    for line in found:
        print(line)
    if not found:
        print(f"{len(WARES)} ware(s), each at the version a branch of kind `{kind}` calls for")
    return exit_status(len(found))


if __name__ == "__main__":
    sys.exit(main())
