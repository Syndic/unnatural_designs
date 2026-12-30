#!/usr/bin/env python3
"""Re-derive the Go workspace's files: `go mod tidy` in each module, then `go work sync`.

The regenerate-derived-files action runs this when a go.mod or go.work changed.
`changed_derived_files.py` takes the files this may rewrite from `derived_files`. Both come from
go.work's `use` directives (registered_modules) — the same source check_go_work.py holds
authoritative — so a module added to the workspace is picked up here without a second edit.

go.sum and go.work.sum are DERIVED (Renovate's `go get` leaves them stale and Renovate runs
neither tidy nor sync here). go.mod is in the file list too because `go mod tidy` can prune the
indirect block that `go get` left behind.

Usage:
  python3 -m meta.scripts.derived_files.go_derived_files
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from meta.scripts.common.workspace import registered_modules, workspace_root


def module_dirs(modules: Iterable[Path]) -> list[str]:
    """Sorted, workspace-relative module directories — where `go mod tidy` runs."""
    return sorted(m.as_posix() for m in modules)


def derived_files(modules: Iterable[Path]) -> list[str]:
    """Derived Go files a tidy+sync may rewrite: each module's go.mod/go.sum, then go.work.sum.

    Modules are sorted; paths are workspace-relative POSIX strings, matching what the commit
    action and `git diff` expect. go.work.sum is the workspace-level artifact of `go work sync`
    and always comes last — present even with zero members, since a sync can still touch it.
    """
    files: list[str] = []
    for m in sorted(modules, key=lambda p: p.as_posix()):
        files.append(f"{m.as_posix()}/go.mod")
        files.append(f"{m.as_posix()}/go.sum")
    files.append("go.work.sum")
    return files


def main() -> int:
    root = workspace_root()
    for module in module_dirs(registered_modules(root)):
        # Flushed, so the log keeps the group line ahead of what the command under it prints.
        print(f"::group::go mod tidy ({module})", flush=True)
        subprocess.run(["go", "mod", "tidy"], cwd=root / module, check=True)
        print("::endgroup::", flush=True)
    subprocess.run(["go", "work", "sync"], cwd=root, check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
