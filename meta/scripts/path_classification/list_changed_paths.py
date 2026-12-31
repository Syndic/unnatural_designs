#!/usr/bin/env python3
"""List the files a branch changed, as the step output `paths`.

For a caller that hands the list on, as renovate-derived-files.yml does to the
regenerate-derived-files action. One that only needs to know which kinds of file changed runs
`classify_changed_paths`, which reads the same diff.

Usage:
  python3 -m meta.scripts.path_classification.list_changed_paths --base <ref-or-sha>
"""

from __future__ import annotations

import argparse
import sys

from meta.scripts.common import step_outputs
from meta.scripts.path_classification.classify_changed_paths import git_changed_files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Base ref or SHA to diff HEAD against.")
    args = parser.parse_args(argv)

    changed = git_changed_files(args.base)
    print(f"Changed vs {args.base}:", *(changed or ["(none)"]), sep="\n")
    step_outputs.emit(step_outputs.list_output("paths", changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
