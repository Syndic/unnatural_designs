#!/usr/bin/env python3
"""Prevents files other than secrets/secrets.md from being committed to //secrets.

Two entry points over one allowlist:
  - given filenames (pre-commit): checks exactly the staged paths it is handed
  - given none (CI): enumerates the tracked contents of secrets/ itself, so the gate still
    fires on a commit made with the hooks bypassed or never installed

Usage: python3 -m meta.scripts.tree_checks.check_secrets_dir             # every tracked file
       python3 -m meta.scripts.tree_checks.check_secrets_dir <file> ...  # the named files
"""

import subprocess
import sys
from pathlib import Path

from meta.scripts.common.workspace import exit_status, workspace_root

_SECRETS_DIR = "secrets"

_ALLOWED = frozenset([Path("secrets/secrets.md")])


def tracked_files() -> list[Path]:
    """Every path git tracks under secrets/, relative to the workspace root.

    Tracked rather than on-disk: `.gitignore` carries `secrets/*`, so the directory holds a
    developer's real secrets locally and a filesystem walk would report those as violations.
    """
    result = subprocess.run(
        ["git", "ls-files", "--", _SECRETS_DIR],
        capture_output=True,
        text=True,
        check=True,
        cwd=workspace_root(),
    )
    return [Path(line) for line in result.stdout.splitlines() if line]


def run(files: list[Path]) -> int:
    violations = [f for f in files if f not in _ALLOWED]
    for f in violations:
        print(f"ERROR: {f} must not be committed to //secrets")
    return len(violations)


def main() -> int:
    args = sys.argv[1:]
    files = [Path(a) for a in args] if args else tracked_files()
    return exit_status(run(files))


if __name__ == "__main__":
    sys.exit(main())
