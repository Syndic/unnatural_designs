#!/usr/bin/env python3
"""Holds every registered ware to a registration the release process can use.

For each entry in `ware_registry.py`: an `import` statement can name every segment of its name, its
name is a directory, its version file exists and reads `X.Y.Z+snapshot` or exact `X.Y.Z`, and its
source file pattern set exists. Both version shapes pass because this holds on every branch kind;
which shape a branch requires is `check_version_files.py`'s.

Names are judged first, and a bad one is reported alone: loading the pattern sets imports a module
from every ware's directory, which fails on such a name.

Usage: python3 -m meta.scripts.releases.check_ware_registry
"""

from __future__ import annotations

import keyword
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

from meta.scripts.common.workspace import exit_status, workspace_root
from meta.scripts.releases import versions
from meta.scripts.releases.ware_registry import REGISTRY, WARES, Ware


def name_findings(wares: Iterable[Ware]) -> list[str]:
    """One `path:line: message` per segment of a ware's name that an `import` cannot name."""
    return [
        f"{REGISTRY}:1: ware `{ware.name}` has the segment {segment!r} in its name, which an "
        "`import` statement cannot name: it has to be a Python identifier, and not a keyword"
        for ware in wares
        for segment in ware.name.split("/")
        if not segment.isidentifier() or keyword.iskeyword(segment)
    ]


def findings(root: Path, wares: Iterable[Ware], sets: Mapping[str, tuple[str, ...]]) -> list[str]:
    """One `path:line: message` per way a registration is unusable, its name's spelling aside."""
    found = []
    seen: set[str] = set()
    for ware in wares:
        if ware.name in seen:
            found.append(f"{REGISTRY}:1: ware `{ware.name}` is registered more than once")
        seen.add(ware.name)
        if not (root / ware.name).is_dir():
            found.append(
                f"{REGISTRY}:1: ware `{ware.name}` is named for a directory that does not exist"
            )
        version = versions.read(root / ware.version_file)
        if isinstance(version, str):
            found.append(f"{ware.version_file}:1: ware `{ware.name}`'s version file {version}")
        if ware.source_set not in sets:
            found.append(
                f"{REGISTRY}:1: ware `{ware.name}` names source file pattern set "
                f"`{ware.source_set}`, which does not exist"
            )
    return found


def main() -> int:
    found = name_findings(WARES)
    if not found:
        # Not at module level: a name found above makes this import fail.
        from meta.scripts.releases.sources import SOURCE_SETS

        found = findings(workspace_root(), WARES, SOURCE_SETS)
    for line in found:
        print(line)
    if not found:
        print(f"{len(WARES)} ware(s) registered, each with a version and a source file pattern set")
    return exit_status(len(found))


if __name__ == "__main__":
    sys.exit(main())
