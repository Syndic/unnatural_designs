#!/usr/bin/env python3
"""Holds every registered ware's version file to a snapshot version, `X.Y.Z+snapshot`.

That is what a ware carries on main and on any branch cut from it other than a release branch
(root `CONTEXT.md`, "Snapshot version"). A release branch carries exact versions, so the workflow
does not run this there: see `branch_kinds.py`.

Usage: python3 -m meta.scripts.releases.check_snapshot_versions
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from pathlib import Path

from meta.scripts.common.workspace import exit_status, workspace_root
from meta.scripts.releases import versions
from meta.scripts.releases.ware_registry import WARES, Ware


def findings(root: Path, wares: Iterable[Ware]) -> list[str]:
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


def main() -> int:
    found = findings(workspace_root(), WARES)
    for line in found:
        print(line)
    if not found:
        print(f"{len(WARES)} ware(s), each at a snapshot version")
    return exit_status(len(found))


if __name__ == "__main__":
    sys.exit(main())
