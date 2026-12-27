#!/usr/bin/env python3
"""Holds every tracked file to belonging somewhere: to a ware, or to the common file pattern set.

A file matching no ware's source file pattern set and not the common set is one nobody has decided
about, and a change to it would count toward no ware's version without anyone having said it
should not. A file matching both the common set and a ware's is claimed twice, and the common set
is what says "this changes no ware". Two wares' sets may share a file; that is what a shared build
input is.

Usage: python3 -m meta.scripts.releases.check_file_classification
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterable, Mapping

from meta.scripts.common.workspace import exit_status, workspace_root
from meta.scripts.path_classification.common_file_pattern_set import COMMON
from meta.scripts.path_classification.path_classification_pattern_sets import SETS
from meta.scripts.releases.sources import matches, source_patterns
from meta.scripts.releases.ware_registry import WARES, Ware


def findings(
    files: Iterable[str],
    wares: Iterable[Ware],
    sets: Mapping[str, tuple[str, ...]],
    common: tuple[str, ...],
) -> list[str]:
    """One `path:line: message` per file that is unclassified, or both common and a ware's."""
    by_ware = {ware.name: source_patterns(ware, sets) for ware in wares}
    found = []
    for path in files:
        owners = [name for name, patterns in by_ware.items() if matches(path, patterns)]
        in_common = matches(path, common)
        if not owners and not in_common:
            found.append(
                f"{path}:1: matches no ware's source file pattern set and not the common file "
                "pattern set. Add it to the set of the ware it is built into, or to `COMMON`."
            )
        elif owners and in_common:
            found.append(
                f"{path}:1: matches the common file pattern set and the source file pattern set "
                f"of {', '.join(f'`{name}`' for name in owners)}. Take it out of one."
            )
    return found


def tracked_files() -> list[str]:
    """Every path git tracks, relative to the repository root."""
    result = subprocess.run(
        ["git", "ls-files", "-z"], capture_output=True, text=True, check=True, cwd=workspace_root()
    )
    return [path for path in result.stdout.split("\0") if path]


def main() -> int:
    files = tracked_files()
    found = findings(files, WARES, SETS, COMMON)
    for line in found:
        print(line)
    if not found:
        print(f"{len(files)} tracked file(s), each a ware's or common and none both")
    return exit_status(len(found))


if __name__ == "__main__":
    sys.exit(main())
