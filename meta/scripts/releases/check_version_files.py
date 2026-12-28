#!/usr/bin/env python3
"""Holds every registered ware's version file to the version its branch calls for.

The rule is chosen by the kind of branch the run answers for (`branch_kinds.py`), so the check
runs, under one name, on every branch:

- On any branch that is no release branch, each version file reads a snapshot version,
  `X.Y.Z+snapshot` (root `CONTEXT.md`, "Snapshot version").
- A release branch and an EBF release branch carry exact versions. This module has no rule for
  either kind, and a kind with no rule fails: a version nothing checked is not a pass.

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
                f"{ware.version_file}:1: ware `{ware.name}` reads exact `{version}`; off a release "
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
