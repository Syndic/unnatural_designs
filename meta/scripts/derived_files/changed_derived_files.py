#!/usr/bin/env python3
"""List the derived files that differ from the git index, as the step output `files`.

The regenerate-derived-files action's last step. It asks about every derived file, whichever steps
ran: git says which of them moved.

Usage:
  python3 -m meta.scripts.derived_files.changed_derived_files
"""

from __future__ import annotations

import subprocess
import sys

from meta.scripts.common import step_outputs
from meta.scripts.common.workspace import registered_modules, workspace_root
from meta.scripts.derived_files.go_derived_files import derived_files

# What the action re-derives besides the Go files, which depend on go.work.
OTHER_DERIVED_FILES = (
    "uv.lock",
    "MODULE.bazel.lock",
    ".devcontainer/Dockerfile",
    ".devcontainer/devcontainer-lock.json",
)


def main() -> int:
    root = workspace_root()
    candidates = [*derived_files(registered_modules(root)), *OTHER_DERIVED_FILES]
    changed = subprocess.run(
        ["git", "diff", "--name-only", "--", *candidates],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    print("Derived files that changed:", *(changed or ["(none)"]), sep="\n")
    step_outputs.emit(step_outputs.list_output("files", changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
