#!/usr/bin/env python3
"""Holds every registered ware to a registration the release process can use.

For each entry in `ware_registry.py`: its name is a directory, its version file exists and reads
`X.Y.Z+snapshot` or exact `X.Y.Z`, and its source file pattern set exists. Both version shapes pass
because this holds on every branch kind; which shape a branch requires is
`check_snapshot_versions.py`'s on main.

Usage: python3 -m meta.scripts.releases.check_ware_registry
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

from meta.scripts.common.workspace import exit_status, workspace_root
from meta.scripts.path_classification.path_classification_pattern_sets import SETS
from meta.scripts.releases import versions
from meta.scripts.releases.ware_registry import WARES, Ware

_REGISTRY = "meta/scripts/releases/ware_registry.py"


def findings(root: Path, wares: Iterable[Ware], sets: Mapping[str, tuple[str, ...]]) -> list[str]:
    """One `path:line: message` per way a registration is unusable."""
    found = []
    seen: set[str] = set()
    for ware in wares:
        if ware.name in seen:
            found.append(f"{_REGISTRY}:1: ware `{ware.name}` is registered more than once")
        seen.add(ware.name)
        if not (root / ware.name).is_dir():
            found.append(
                f"{_REGISTRY}:1: ware `{ware.name}` is named for a directory that does not exist"
            )
        version = versions.read(root / ware.version_file)
        if isinstance(version, str):
            found.append(f"{ware.version_file}:1: ware `{ware.name}`'s version file {version}")
        if ware.source_set not in sets:
            found.append(
                f"{_REGISTRY}:1: ware `{ware.name}` names source file pattern set "
                f"`{ware.source_set}`, which does not exist"
            )
    return found


def main() -> int:
    found = findings(workspace_root(), WARES, SETS)
    for line in found:
        print(line)
    if not found:
        print(f"{len(WARES)} ware(s) registered, each with a version and a source file pattern set")
    return exit_status(len(found))


if __name__ == "__main__":
    sys.exit(main())
